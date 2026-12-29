"""Model selection with automatic fallback across free providers."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from . import events, llm, modelstats, quota, variants
from .config import log
from .llm import Cancelled, LLMError
from .providers import (ModelInfo, custom_provider_specs, discover, get_api_key, guess_context,
                        is_vision_model, mark_not_free, mark_retired, parse_model_ref)
from .textproto import extract_text_tool_calls, has_tool_markup


class NoModelAvailable(Exception):
    pass


STORM_SWITCHES = 3  # this many model switches for one request is logged as a fallback storm


class ModelManager:
    def __init__(self, cfg: Dict[str, Any], notice: Callable[[str], None] = print):
        self.cfg = cfg
        self.specs = custom_provider_specs(cfg)
        self.candidates: List[ModelInfo] = []
        self.status: Dict[str, str] = {}
        self.pinned: Optional[ModelInfo] = None
        self.dead: Set[str] = set()
        self.cooldown: Dict[str, float] = {}
        self.cooldown_why: Dict[str, str] = {}   # model key -> why it is cooling down (shown when it is skipped)
        self.text_mode: Set[str] = set()
        self.max_tokens: Dict[str, int] = {}
        self.no_stream_usage: Set[str] = set()   # providers that rejected stream_options
        self.no_reasoning_passback: Set[str] = set()  # providers that rejected reasoning_content in history
        self.notice = notice
        self.guard: Any = None  # secrets_guard.SecretGuard: redacts what is sent to cloud providers (plan 15)
        self.last_used: Optional[ModelInfo] = None
        self.usage = {"prompt": 0, "completion": 0, "requests": 0}
        self.requests_by_model: Dict[str, int] = {}  # model key -> answered requests (planner/worker summary)
        self.task: Optional[str] = None  # current task type (taskclass), for the learning router's stats
        self._switches = 0  # model switches during the current call (failure reports: fallback storms)

    # ------------------------------------------------------------------ discovery / selection
    def refresh(self, force: bool = False) -> None:
        self.specs = custom_provider_specs(self.cfg)
        self.candidates, self.status = discover(self.cfg, refresh=force)
        log(f"discovery: {self.status} top={[c.key for c in self.candidates[:6]]}")
        ref = (self.cfg.get("model") or "auto").strip()
        if ref and ref != "auto":
            try:
                self.pin(ref)
            except ValueError as e:
                self.notice(f"Configured model '{ref}' not available ({e}); using auto selection.")
                self.pinned = None

    def find(self, ref: str) -> Optional[ModelInfo]:
        provider, mid = parse_model_ref(ref.strip(), self.specs)
        mid_l = mid.lower()
        pool = [c for c in self.candidates if provider is None or c.provider == provider]
        for c in pool:
            if c.id.lower() == mid_l:
                return c
        for c in pool:  # suffix match: "kimi-k3" -> "moonshotai/kimi-k3"
            if c.id.lower().endswith("/" + mid_l):
                return c
        for c in pool:  # substring
            if mid_l in c.id.lower():
                return c
        if provider is not None and provider in self.specs:
            return ModelInfo(provider, mid, 0, guess_context(provider, mid), None)
        return None

    def pin(self, ref: str) -> ModelInfo:
        if ref in ("auto", ""):
            self.pinned = None
            return self.current()  # type: ignore
        m = self.find(ref)
        if m is None:
            raise ValueError("no matching model among discovered models; use provider:model_id")
        self.pinned = m
        self.dead.discard(m.key)
        self.cooldown.pop(m.key, None)
        return m

    def chain(self) -> List[ModelInfo]:
        base = modelstats.auto_order(list(self.candidates), self.task)
        if self.pinned:
            base = [self.pinned] + [c for c in base if c.key != self.pinned.key]
        if not self.cfg.get("fallback", True) and base:
            base = base[:1]
        return base

    def available(self, exclude: Optional[Set[str]] = None, vision: bool = False) -> Optional[ModelInfo]:
        exclude = exclude or set()
        now = time.time()
        for c in self.chain():
            if c.key in self.dead or c.key in exclude:
                continue
            if vision and not is_vision_model(c.id):
                continue
            if self.cooldown.get(c.key, 0) > now or self.cooldown.get("provider:" + c.provider, 0) > now:
                continue
            if quota.exhausted(c.provider, self.cfg, self.specs):
                continue
            return c
        return None

    def current(self) -> Optional[ModelInfo]:
        c = self.available()
        if c is not None:
            return c
        ch = [c for c in self.chain() if c.key not in self.dead]
        return ch[0] if ch else None

    def usable(self, c: ModelInfo) -> bool:
        """Can this model be asked right now? (not dead, not cooling down, daily quota left)"""
        now = time.time()
        if c.key in self.dead:
            return False
        if self.cooldown.get(c.key, 0) > now or self.cooldown.get("provider:" + c.provider, 0) > now:
            return False
        return not quota.exhausted(c.provider, self.cfg, self.specs)

    def why_unusable(self, c: ModelInfo) -> str:
        now = time.time()
        if c.key in self.dead:
            return "unavailable"
        until = max(self.cooldown.get(c.key, 0), self.cooldown.get("provider:" + c.provider, 0))
        if until > now:
            why = self.cooldown_why.get(c.key)
            return f"{why}; paused for {int(until - now)}s" if why else f"paused for {int(until - now)}s"
        if quota.exhausted(c.provider, self.cfg, self.specs):
            return "daily free limit reached"
        return "not usable for this request"

    def set_cooldown(self, c: ModelInfo, seconds: float, why: str) -> None:
        self.cooldown[c.key] = time.time() + seconds
        self.cooldown_why[c.key] = why

    def has_vision(self) -> bool:
        return any(is_vision_model(c.id) for c in self.chain() if c.key not in self.dead)

    def _shortest_wait(self, exclude: Set[str], vision: bool = False) -> Optional[float]:
        now = time.time()
        waits = []
        for c in self.chain():
            if c.key in self.dead or c.key in exclude:
                continue
            if vision and not is_vision_model(c.id):
                continue
            if quota.exhausted(c.provider, self.cfg, self.specs):
                continue
            until = max(self.cooldown.get(c.key, 0), self.cooldown.get("provider:" + c.provider, 0))
            if until > now:
                waits.append(until - now)
        return min(waits) if waits else None

    # ------------------------------------------------------------------ calling
    def call(self, build_messages: Callable[[ModelInfo, bool], List[Dict[str, Any]]],
             tools: Optional[List[Dict[str, Any]]], tool_names: List[str],
             on_event: Callable[[str, Any], None], cancel: threading.Event,
             max_tokens: Optional[int] = None, vision: bool = False) -> Tuple[Dict[str, Any], ModelInfo]:
        if not self.candidates and self.pinned is None:
            raise NoModelAvailable("No models available. Add a free API key with /keys (or run `freecode setup`).")
        failed: Set[str] = set()
        retries: Dict[str, int] = {}
        waited = 0.0
        last_err: Optional[LLMError] = None
        default_max = int(max_tokens or self.cfg.get("max_output_tokens") or 16384)
        self._switches = 0
        first = True
        while True:
            if cancel.is_set():
                raise Cancelled()
            cand = self.available(exclude=failed, vision=vision)
            if cand is None:
                wait = self._shortest_wait(failed, vision=vision)
                if wait is not None and waited + wait <= 90:
                    self.notice(f"All models are rate-limited; waiting {wait:.0f}s ...")
                    _sleep(wait + 0.5, cancel)
                    waited += wait
                    continue
                detail = last_err.short() if last_err else "no usable model"
                if self._switches >= STORM_SWITCHES:
                    events.log_event("fallback_storm", switches=self._switches, outcome="no model",
                                     error=last_err.kind if last_err else None)
                raise NoModelAvailable(f"No model could answer. Last error: {detail}")
            if first:
                self._skip_notice(cand, vision)
                first = False
            spec = self.specs[cand.provider]
            key = get_api_key(spec, self.cfg)
            over = variants.model_override(self.cfg, cand)  # per-model tweaks (plan 13), proposed by `freecode tune`
            if over.get("text_tools"):
                self.text_mode.add(cand.key)
            temperature = over["temperature"] if "temperature" in over else self.cfg.get("temperature")
            text_mode = cand.key in self.text_mode or not tools
            messages = build_messages(cand, cand.key in self.text_mode)
            if self.guard is not None and self.guard.applies_to(spec):
                messages = self.guard.redact_messages(messages)
            mt = self.max_tokens.get(cand.key, default_max)
            if spec.max_output_cap:
                mt = min(mt, spec.max_output_cap)
            on_event("model", cand)
            t_start = time.time()
            try:
                res = llm.chat(spec, key, cand.id, messages, None if text_mode else tools, mt,
                               temperature, float(self.cfg.get("request_timeout") or 150),
                               on_event, cancel,
                               stream_usage=spec.stream_usage and cand.provider not in self.no_stream_usage,
                               first_byte_timeout=float(self.cfg.get("first_token_timeout") or 90),
                               total_timeout=float(self.cfg.get("max_response_seconds") or 600))
            except Cancelled:
                raise
            except LLMError as e:
                last_err = e
                log(f"FAIL {cand.key} {time.time() - t_start:.1f}s text_mode={text_mode} max_tokens={mt} "
                    f"-> {e.short()}")
                if e.partial:
                    on_event("reset", e)
                n = retries.get(cand.key, 0)
                retries[cand.key] = n + 1
                k = e.kind
                if k == "tools_unsupported" and not text_mode:
                    self.text_mode.add(cand.key)
                    self.notice(f"{cand.id} has no native tool calling here; using text tool protocol.")
                    continue
                if k == "max_tokens" and mt > 2048:
                    self.max_tokens[cand.key] = max(2048, mt // 2)
                    continue
                if k == "context_length":
                    real = llm.context_limit_from_error(e.message)
                    if real:
                        cand.context = min(cand.context, real)
                    # "prompt + max_tokens > context": shrink the completion budget first and retry right away
                    if real and mt > real // 4 and n < 2 and ("completion" in e.message.lower()
                                                               or "max_tokens" in e.message.lower()):
                        self.max_tokens[cand.key] = max(1024, real // 4)
                        continue
                    e.cand = cand
                    raise
                if k == "too_large":
                    self.dead.add(cand.key)
                    self._switch_notice(cand, "request exceeds this provider's free token budget", failed | {cand.key})
                    continue
                if k in ("rate_limit", "timeout", "empty"):
                    modelstats.record_fail(cand.key, k, self.task)
                if k == "rate_limit":
                    ra = e.retry_after
                    daily = any(w in e.message.lower() for w in ("per day", "daily", "rpd", "free-models-per-day"))
                    if not daily and n < 2 and (ra is None or ra <= 20):
                        _sleep((ra if ra is not None else 4.0 * (n + 1)) + 0.5, cancel)
                        continue
                    cool = 3600.0 if daily else max(ra or 60.0, 30.0)
                    self.set_cooldown(cand, cool, "rate limited")
                    self._switch_notice(cand, f"rate limited ({int(cool)}s cooldown)", failed | {cand.key})
                    continue
                if k == "timeout":
                    failed.add(cand.key)
                    self.set_cooldown(cand, 300, "not responding")
                    self._switch_notice(cand, e.short(), failed)
                    continue
                if k in ("network", "server", "empty"):
                    if n < 1:
                        _sleep(2.0, cancel)
                        continue
                    failed.add(cand.key)
                    self.set_cooldown(cand, 120, f"failing ({k} error)")
                    self._switch_notice(cand, e.short(), failed)
                    continue
                if k == "auth":
                    for c in self.candidates:
                        if c.provider == cand.provider:
                            self.dead.add(c.key)
                    if self.pinned and self.pinned.provider == cand.provider:
                        self.dead.add(self.pinned.key)
                    self.notice(f"API key for {cand.provider} was rejected ({e.short()}). Fix it with /keys.")
                    continue
                if k in ("not_found", "retired"):
                    self.dead.add(cand.key)
                    mark_retired(cand.key, e.short())  # stale model data: skip it on the next starts too
                    why = "model retired by the provider (end of life)" if k == "retired" else e.short()
                    self._switch_notice(cand, why, failed | {cand.key})
                    continue
                if k == "payment":
                    self.provider_not_free(cand.provider, e)
                    self._switch_notice(cand, "the provider now asks for payment", failed | {cand.key})
                    continue
                if k == "bad_request" and cand.provider not in self.no_reasoning_passback and \
                        any(m.get("reasoning_content") for m in messages if isinstance(m, dict)):
                    self.no_reasoning_passback.add(cand.provider)  # retry without sending reasoning back
                    continue
                if k == "bad_request" and spec.stream_usage and cand.provider not in self.no_stream_usage:
                    self.no_stream_usage.add(cand.provider)   # maybe it dislikes stream_options: retry without
                    continue
                if k == "bad_request" and tools and not text_mode and n < 2:
                    # some endpoints choke on tool schemas: retry this model with the text protocol
                    self.text_mode.add(cand.key)
                    self.notice(f"{cand.id} rejected the request ({e.short()}); retrying with text tool protocol.")
                    continue
                failed.add(cand.key)
                self._switch_notice(cand, e.short(), failed)
                continue

            # success
            self.last_used = cand
            if self._switches >= STORM_SWITCHES:
                events.log_event("fallback_storm", switches=self._switches, outcome="answered", model=cand.key)
            u = res.get("usage") or {}
            log(f"OK   {cand.key} {time.time() - t_start:.1f}s text_mode={text_mode} "
                f"tool_calls={len(res.get('tool_calls') or [])} finish={res.get('finish_reason')} "
                f"tokens={u.get('prompt_tokens', '?')}/{u.get('completion_tokens', '?')}")
            self.usage["requests"] += 1
            self.requests_by_model[cand.key] = self.requests_by_model.get(cand.key, 0) + 1
            quota.record(cand.provider)
            modelstats.record_ok(cand.key, self.task)
            if quota.exhausted(cand.provider, self.cfg, self.specs):
                lim = quota.limit(cand.provider, self.cfg, self.specs)
                self.notice(f"{cand.provider}: daily free limit reached ({quota.used(cand.provider)}/{lim}) - "
                            "using other providers until tomorrow")
            self.usage["prompt"] += int(u.get("prompt_tokens") or 0)
            self.usage["completion"] += int(u.get("completion_tokens") or 0)
            if tools and (text_mode or (not res["tool_calls"] and has_tool_markup(res["content"]))):
                clean, calls = extract_text_tool_calls(res["content"], tool_names)
                if calls:
                    res["content"] = clean
                    res["tool_calls"] = calls
            return res, cand

    def provider_not_free(self, provider: str, e: LLMError) -> None:
        """The provider answered 'plan / payment required': stop using it (remembered) and say so."""
        mark_not_free(provider, e.short())
        for c in self.candidates:
            if c.provider == provider:
                self.dead.add(c.key)
        if self.pinned and self.pinned.provider == provider:
            self.dead.add(self.pinned.key)
        self.notice(f"{provider} is no longer free ({e.short()[:120]}). FreeCode stopped using it; "
                    f"to use it anyway (paid), set providers.{provider}.enabled to true in config.json.")

    # ------------------------------------------------------------------ background health check
    def health_check(self, n: int = 4, timeout: float = 30.0) -> List[str]:
        """Ping the top-n auto candidates in parallel (one tiny request each) and sideline the ones that are
        down, overloaded or rejecting the key, so 'auto' starts on a model that actually answers.
        Returns human-readable notes about what was sidelined."""
        if self.pinned is not None:
            return []
        cands: List[ModelInfo] = []
        seen_ids = set()
        for c in self.chain():
            if c.key in self.dead or c.id in seen_ids:
                continue
            seen_ids.add(c.id)
            cands.append(c)
            if len(cands) >= n:
                break
        notes: List[str] = []
        lock = threading.Lock()

        def ping(c: ModelInfo) -> None:
            spec = self.specs[c.provider]
            key = get_api_key(spec, self.cfg)
            cancel = threading.Event()

            def on_event(kind: str, payload: Any) -> None:
                if kind in ("text", "reasoning", "tool_start"):
                    cancel.set()  # first token arrived: the model is alive, stop generating

            try:
                llm.chat(spec, key, c.id, [{"role": "user", "content": "Reply with the single word OK."}], None, 256,
                         None, timeout, on_event, cancel, first_byte_timeout=timeout,
                         stream_usage=False, total_timeout=timeout)
            except Cancelled:
                return  # alive
            except LLMError as e:
                with lock:
                    if e.kind == "auth":
                        for x in self.candidates:
                            if x.provider == c.provider:
                                self.dead.add(x.key)
                        notes.append(f"{c.provider} key was rejected ({e.short()[:80]})")
                    elif e.kind == "payment":
                        mark_not_free(c.provider, e.short())
                        for x in self.candidates:
                            if x.provider == c.provider:
                                self.dead.add(x.key)
                        notes.append(f"{c.provider} is no longer free (it asks for payment) - not using it")
                    elif e.kind in ("not_found", "retired"):
                        self.dead.add(c.key)
                        mark_retired(c.key, e.short())
                        notes.append(f"{c.id} is no longer offered ({'retired' if e.kind == 'retired' else e.kind})"
                                     " - dropped")
                    elif e.kind == "too_large":
                        self.dead.add(c.key)
                        notes.append(f"{c.id} is unavailable ({e.kind})")
                    elif e.kind == "rate_limit":
                        self.set_cooldown(c, max(e.retry_after or 60, 60), "rate limited")
                        notes.append(f"{c.id} is rate-limited right now")
                    elif e.kind in ("timeout", "network", "server"):
                        self.set_cooldown(c, 600, "not responding (start-up check)")
                        notes.append(f"{c.id} did not respond ({e.kind})")
            except Exception:
                return

        threads = [threading.Thread(target=ping, args=(c,), daemon=True) for c in cands]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout + 10)
        return notes

    def _skip_notice(self, cand: ModelInfo, vision: bool) -> None:
        """The model about to answer is not the one the user expects (pinned, or the one that answered last):
        say which one answers and why, so a switch is never silent."""
        expected = self.pinned or self.last_used
        if expected is None or expected.key == cand.key:
            return
        if self.pinned is None:
            if self.usable(expected) and not (vision and not is_vision_model(expected.id)):
                return  # auto mode simply ranked another model first (task routing): not a fallback
            why = self.why_unusable(expected)
        elif vision and not is_vision_model(expected.id):
            why = "cannot read images"
        else:
            why = self.why_unusable(expected)
        self.notice(f"{expected.provider}:{expected.id} is {why} -> using {cand.provider}:{cand.id}")

    def _switch_notice(self, cand: ModelInfo, why: str, exclude: Set[str]) -> None:
        self._switches += 1
        nxt = self.available(exclude=exclude)
        to = f" -> switching to {nxt.provider}:{nxt.id}" if nxt else ""
        self.notice(f"{cand.provider}:{cand.id} failed: {why}{to}")


def _sleep(seconds: float, cancel: threading.Event) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if cancel.is_set():
            raise Cancelled()
        time.sleep(min(0.2, max(0.0, end - time.time())))
