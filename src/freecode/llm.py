"""OpenAI-compatible streaming chat client (stdlib only) with error classification."""
from __future__ import annotations

import json
import queue
import random
import re
import socket
import ssl
import string
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from .providers import ProviderSpec, USER_AGENT


class LLMError(Exception):
    """kind: auth | not_found | retired | rate_limit | context_length | tools_unsupported | max_tokens |
    bad_request | payment | server | network | timeout | too_large | empty | cancelled

    retired = the model reached its end of life (HTTP 410): the key is fine, only this model is gone.
    payment = the provider wants a paid plan / credits: it is no longer free."""

    def __init__(self, kind: str, message: str, status: Optional[int] = None,
                 retry_after: Optional[float] = None, partial: bool = False):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status
        self.retry_after = retry_after
        self.partial = partial
        self.cand = None  # set by the router: the model that produced this error

    def short(self) -> str:
        s = f" {self.status}" if self.status else ""
        msg = re.sub(r"\s+", " ", self.message)[:180]
        return f"{self.kind}{s}: {msg}"


class Cancelled(Exception):
    pass


def context_limit_from_error(message: str) -> Optional[int]:
    """Extract the model's real context size from an error like 'maximum context length is 32768 tokens'."""
    low = message.lower()
    m = re.search(r"(?:maximum context length|context length|context window|max(?:imum)? (?:input )?tokens?|"
                  r"model's maximum)[^\d]{0,40}(\d[\d,]{3,9})", low)
    if not m:
        m = re.search(r"(?:limit of|> ?|maximum of|max of)\s*(\d[\d,]{3,9})\s*(?:tokens?|maximum)?", low)
    if m:
        try:
            v = int(m.group(1).replace(",", ""))
            if 2000 <= v <= 10_000_000:
                return v
        except ValueError:
            return None
    return None


def new_call_id() -> str:
    # 9 alphanumeric chars works with every provider (Mistral is the strictest)
    return "".join(random.choices(string.ascii_letters + string.digits, k=9))


# ----------------------------------------------------------------------------- errors

def _extract_message(body: str) -> str:
    try:
        data = json.loads(body)
    except ValueError:
        return body.strip()[:800]
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict):
        err = data.get("error", data)
        if isinstance(err, dict):
            msg = err.get("message") or err.get("detail") or err.get("msg") or json.dumps(err)[:800]
            meta = err.get("metadata")
            if isinstance(meta, dict) and meta.get("raw"):
                msg = f"{msg} ({str(meta.get('raw'))[:300]})"
            return str(msg)
        if isinstance(err, str):
            return err
        if data.get("detail"):
            return str(data["detail"])[:800]
    return body.strip()[:800]


# "plan / payment required" answers (Cerebras asks for credits, Mistral for a paid plan, OpenRouter 402)
PAYMENT_WORDS = ("payment required", "paid plan", "requires payment", "require payment", "insufficient credit",
                 "insufficient balance", "insufficient funds", "purchase credits", "buy credits", "add credits",
                 "out of credits", "no credits", "credit balance", "payment method", "upgrade your plan",
                 "upgrade to a paid", "subscription required", "requires a subscription", "billing is not",
                 "billing required", "not available on the free", "free tier is no longer", "free plan is no longer")
RETIRED_WORDS = ("end of life", "end-of-life", "has been retired", "is retired", "was retired", "decommissioned",
                 "has been deprecated and removed", "no longer available", "no longer supported", "sunset")


def is_payment_message(text: str) -> bool:
    low = (text or "").lower()
    return any(w in low for w in PAYMENT_WORDS)


def classify_http_error(status: int, body: str, headers: Any) -> LLMError:
    msg = _extract_message(body) or f"HTTP {status}"
    low = msg.lower()
    retry_after = None
    try:
        ra = headers.get("retry-after") if headers is not None else None
        if ra:
            retry_after = float(ra)
    except (TypeError, ValueError):
        retry_after = None
    if retry_after is None:
        m = re.search(r"retry (?:in|after) ([\d.]+)\s*(ms|s|sec|seconds)?", low)
        if m:
            retry_after = float(m.group(1)) / (1000.0 if m.group(2) == "ms" else 1.0)

    if status == 410 or (status in (400, 404) and any(w in low for w in RETIRED_WORDS)):
        return LLMError("retired", msg, status)  # the model is gone; never a key problem
    if status == 402 or (status in (401, 403) and is_payment_message(low)
                         and "quota" not in low and "rate limit" not in low):
        return LLMError("payment", msg, status)
    ctx_words = ("context length", "context_length", "maximum context", "context window", "too many tokens",
                 "prompt is too long", "reduce the length", "input is too long", "tokens exceed",
                 "exceeds the maximum", "input tokens exceed", "request too large", "prompt too long")
    if status == 413 or any(w in low for w in ctx_words):
        if "per minute" in low or "tpm" in low or "rate limit" in low:
            m = re.search(r"limit\D{0,5}(\d+)\D+requested\D{0,5}(\d+)", low)
            if m and int(m.group(2)) > int(m.group(1)):
                # a single request bigger than the provider's per-minute token budget: can never succeed
                return LLMError("too_large", msg, status)
            return LLMError("rate_limit", msg, status, retry_after or 60)
        return LLMError("context_length", msg, status)
    if status == 429 or "rate limit" in low or "too many requests" in low or "quota" in low:
        return LLMError("rate_limit", msg, status, retry_after)
    if status in (401, 403):
        if "quota" in low or "rate" in low:
            return LLMError("rate_limit", msg, status, retry_after)
        if "not have access" in low or "not authorized to access" in low or "model" in low and "access" in low:
            return LLMError("not_found", msg, status)
        return LLMError("auth", msg, status)
    if status == 402:
        return LLMError("payment", msg, status)
    if status in (400, 404, 422) and ("support tool" in low or "tool use" in low and "no endpoints" in low
                                      or "does not support tools" in low or "tools are not supported" in low
                                      or "function calling is not" in low or "tool calling is not" in low):
        return LLMError("tools_unsupported", msg, status)
    if status == 404:
        return LLMError("not_found", msg, status)
    if status in (400, 422):
        if "api key" in low and ("invalid" in low or "not valid" in low):
            return LLMError("auth", msg, status)
        tool_words = ("tool", "function")
        unsupported = ("not support", "unsupported", "enable-auto-tool-choice", "tool-call-parser",
                       "does not support", "not enabled", "tool_choice", "no endpoints found that support tool")
        if any(t in low for t in tool_words) and any(u in low for u in unsupported):
            return LLMError("tools_unsupported", msg, status)
        if ("max_tokens" in low or "max_completion_tokens" in low or "max_new_tokens" in low
                or "maximum allowed" in low or "max tokens" in low):
            return LLMError("max_tokens", msg, status)
        if "model" in low and any(w in low for w in ("not found", "does not exist", "not available", "unknown",
                                                     "invalid model", "no endpoints", "not supported",
                                                     "decommissioned", "deprecated", "no longer")):
            return LLMError("not_found", msg, status)
        return LLMError("bad_request", msg, status)
    if status >= 500:
        return LLMError("server", msg, status, retry_after)
    return LLMError("bad_request", msg, status)


# ----------------------------------------------------------------------------- rate pacing

_last_request: Dict[str, float] = {}
_pace_lock = threading.Lock()


def pace(spec: ProviderSpec, cancel: Optional[threading.Event] = None) -> None:
    if not spec.rpm:
        return
    interval = 60.0 / float(spec.rpm)
    with _pace_lock:
        last = _last_request.get(spec.name, 0.0)
        wait = last + interval - time.time()
        _last_request[spec.name] = max(time.time(), last + interval)
    while wait > 0:
        if cancel is not None and cancel.is_set():
            return
        time.sleep(min(wait, 0.2))
        wait -= 0.2


# ----------------------------------------------------------------------------- think-tag filter

class ThinkFilter:
    """Routes <think>...</think> text (inline reasoning used by some models) away from the answer."""

    def __init__(self) -> None:
        self.state = "start"  # start | think | answer
        self.buf = ""

    def feed(self, text: str):
        out = []  # list of (kind, text)
        self.buf += text
        while self.buf:
            if self.state == "start":
                stripped = self.buf.lstrip()
                if not stripped:
                    return out
                if stripped.startswith("<think>"):
                    self.buf = stripped[len("<think>"):]
                    self.state = "think"
                elif "<think>".startswith(stripped):
                    return out  # need more data
                else:
                    self.state = "answer"
            elif self.state == "think":
                idx = self.buf.find("</think>")
                if idx >= 0:
                    if idx:
                        out.append(("reasoning", self.buf[:idx]))
                    self.buf = self.buf[idx + len("</think>"):].lstrip("\n")
                    self.state = "answer"
                else:
                    # keep a tail in case the closing tag is split across chunks
                    keep = 8
                    if len(self.buf) > keep:
                        out.append(("reasoning", self.buf[:-keep]))
                        self.buf = self.buf[-keep:]
                    return out
            else:
                out.append(("text", self.buf))
                self.buf = ""
        return out

    def flush(self):
        if not self.buf:
            return []
        kind = "reasoning" if self.state == "think" else "text"
        b, self.buf = self.buf, ""
        return [(kind, b)]


# ----------------------------------------------------------------------------- streaming call

def _merge_extra(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge_extra(dst[k], v)
        else:
            dst[k] = v


def chat(spec: ProviderSpec, api_key: Optional[str], model: str, messages: List[Dict[str, Any]],
         tools: Optional[List[Dict[str, Any]]], max_tokens: int, temperature: Optional[float],
         timeout: float, on_event: Callable[[str, Any], None],
         cancel: Optional[threading.Event] = None, stream: bool = True,
         stream_usage: Optional[bool] = None, first_byte_timeout: Optional[float] = None,
         total_timeout: Optional[float] = None) -> Dict[str, Any]:
    """Stream one chat completion. Calls on_event('text'|'reasoning'|'tool_start', payload).

    timeouts: first_byte_timeout = wait for the first token, timeout = longest gap between chunks,
    total_timeout = the whole answer (a model that keeps streaming - e.g. thinking forever - is stopped).

    Returns {"content", "reasoning", "tool_calls", "finish_reason", "usage"}.
    Raises LLMError / Cancelled.
    """
    cancel = cancel or threading.Event()
    body: Dict[str, Any] = {"model": model, "messages": messages, "stream": stream}
    if max_tokens:
        body["max_tokens"] = max_tokens
    if temperature is not None:
        body["temperature"] = temperature
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if stream and (spec.stream_usage if stream_usage is None else stream_usage):
        body["stream_options"] = {"include_usage": True}

    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT,
               "Accept": "text/event-stream" if stream else "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    headers.update(spec.extra_headers)
    url = spec.base_url.rstrip("/") + "/chat/completions"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")

    pace(spec, cancel)
    if cancel.is_set():
        raise Cancelled()

    q: "queue.Queue[tuple]" = queue.Queue()
    holder: Dict[str, Any] = {}
    stop = threading.Event()  # set when we give up on this answer (total time limit)

    def worker() -> None:
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            try:
                txt = e.read().decode("utf-8", errors="replace")
            except Exception:
                txt = ""
            q.put(("error", classify_http_error(e.code, txt, e.headers)))
            return
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError, OSError) as e:
            reason = getattr(e, "reason", e)
            q.put(("error", LLMError("network", f"{type(e).__name__}: {reason}")))
            return
        holder["resp"] = resp
        ctype = (resp.headers.get("Content-Type") or "").lower()
        q.put(("open", ctype))
        try:
            if "event-stream" in ctype or (stream and "json" not in ctype):
                for raw in resp:
                    if cancel.is_set() or stop.is_set():
                        break
                    q.put(("line", raw))
            else:
                q.put(("json", resp.read()))
            q.put(("eof", None))
        except Exception as e:  # connection dropped mid-stream
            q.put(("error", LLMError("network", f"stream interrupted: {type(e).__name__}: {e}", partial=True)))
        finally:
            try:
                resp.close()
            except Exception:
                pass

    th = threading.Thread(target=worker, daemon=True)
    th.start()

    content_parts: List[str] = []
    reasoning_parts: List[str] = []
    calls: Dict[int, Dict[str, Any]] = {}
    finish_reason: Optional[str] = None
    usage: Dict[str, Any] = {}
    think = ThinkFilter()
    data_lines: List[str] = []
    got_any = False

    def emit(kind: str, text: str) -> None:
        if not text:
            return
        if kind == "text":
            content_parts.append(text)
        else:
            reasoning_parts.append(text)
        on_event(kind, text)

    def handle_delta(delta: Dict[str, Any]) -> None:
        nonlocal got_any
        c = delta.get("content")
        if isinstance(c, list):  # some servers send content parts
            c = "".join(p.get("text", "") for p in c if isinstance(p, dict))
        if c:
            got_any = True
            for kind, txt in think.feed(c):
                emit(kind, txt)
        rc = delta.get("reasoning_content") or delta.get("reasoning")
        if isinstance(rc, str) and rc:
            got_any = True
            emit("reasoning", rc)
        for tc in delta.get("tool_calls") or []:
            got_any = True
            idx = tc.get("index")
            if not isinstance(idx, int):
                idx = None
                if tc.get("id"):
                    for i, slot in calls.items():
                        if slot.get("id") == tc["id"]:
                            idx = i
                            break
                    if idx is None:
                        idx = len(calls)
                elif (tc.get("function") or {}).get("name") or not calls:
                    idx = len(calls)
                else:  # continuation chunk without index/id: belongs to the latest call
                    idx = max(calls)
            slot = calls.get(idx)
            if slot is None:
                slot = {"id": None, "name": "", "arguments": "", "extra": {}}
                calls[idx] = slot
            if tc.get("id"):
                slot["id"] = tc["id"]
            fn = tc.get("function") or {}
            name = fn.get("name")
            if name:
                if not slot["name"]:
                    slot["name"] = name
                    on_event("tool_start", name)
                elif name != slot["name"]:
                    slot["name"] = name if len(name) >= len(slot["name"]) else slot["name"] + name
            args = fn.get("arguments")
            if args is not None:
                if isinstance(args, (dict, list)):
                    slot["arguments"] = json.dumps(args)
                else:
                    slot["arguments"] += str(args)
                if slot["name"]:
                    on_event("tool_delta", (slot["name"], len(slot["arguments"])))
            for k, v in tc.items():
                if k not in ("index", "id", "type", "function"):
                    if isinstance(v, dict):
                        _merge_extra(slot["extra"].setdefault(k, {}), v)
                    else:
                        slot["extra"][k] = v

    def handle_chunk(obj: Dict[str, Any]) -> None:
        nonlocal finish_reason, usage
        if not isinstance(obj, dict):
            return
        if obj.get("error"):
            code = obj["error"].get("code") if isinstance(obj["error"], dict) else None
            status = code if isinstance(code, int) else 500
            err = classify_http_error(status, json.dumps(obj), None)
            err.partial = got_any
            raise err
        if obj.get("usage"):
            usage = obj["usage"] or usage
        for ch in obj.get("choices") or []:
            delta = ch.get("delta")
            if delta is None:
                delta = ch.get("message") or {}
            handle_delta(delta)
            if ch.get("finish_reason"):
                finish_reason = ch["finish_reason"]

    def dispatch_event() -> bool:
        """Process accumulated SSE data lines. Returns True when [DONE]."""
        if not data_lines:
            return False
        payload = "\n".join(data_lines)
        data_lines.clear()
        if payload.strip() == "[DONE]":
            return True
        try:
            obj = json.loads(payload)
        except ValueError:
            return False
        handle_chunk(obj)
        return False

    done = False
    first_wait = min(timeout, first_byte_timeout) if first_byte_timeout else timeout
    started = time.time()
    stall_deadline = started + first_wait + 5
    total_deadline = started + total_timeout if total_timeout else None
    try:
        while not done:
            if cancel.is_set():
                raise Cancelled()
            if total_deadline is not None and time.time() > total_deadline:
                stop.set()  # stops the worker thread; the connection is closed below
                raise LLMError("timeout", f"not responding: no complete answer within {int(total_timeout or 0)}s",
                               partial=got_any)
            try:
                kind, payload = q.get(timeout=0.1)
            except queue.Empty:
                if time.time() > stall_deadline:
                    waited = int(first_wait if not got_any else timeout)
                    raise LLMError("timeout", f"no response for {waited}s (model busy or overloaded)",
                                   partial=got_any)
                continue
            # before the first token arrives we only wait first_byte_timeout; afterwards `timeout` between chunks.
            # SSE keep-alive comments and blank lines are not progress: they never extend the wait.
            if not (kind == "line" and (not payload.strip() or payload.lstrip().startswith(b":"))):
                stall_deadline = time.time() + (timeout if got_any else first_wait) + 5
            if kind == "error":
                raise payload
            if kind == "open":
                continue
            if kind == "json":
                try:
                    obj = json.loads(payload.decode("utf-8", errors="replace"))
                except ValueError:
                    raise LLMError("server", "invalid JSON response: " + payload[:300].decode("utf-8", "replace"))
                handle_chunk(obj)
                done = True
            elif kind == "line":
                line = payload.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line.strip():
                    done = dispatch_event()
                elif line.startswith(":"):
                    continue  # SSE comment / keep-alive
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
                    # most servers send one JSON object per data line; dispatch eagerly when complete
                    if data_lines[-1].startswith("{") and data_lines[-1].endswith("}") and len(data_lines) == 1:
                        done = dispatch_event()
                    elif data_lines[-1] == "[DONE]":
                        done = True
                elif line.startswith("{"):
                    # non-SSE JSON lines
                    try:
                        handle_chunk(json.loads(line))
                    except ValueError:
                        pass
            elif kind == "eof":
                dispatch_event()
                done = True
    except KeyboardInterrupt:
        cancel.set()
        raise Cancelled()
    finally:
        if cancel.is_set() or stop.is_set():
            resp = holder.get("resp")
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass

    for kind, txt in think.flush():
        emit(kind, txt)

    tool_calls = []
    for idx in sorted(calls):
        slot = calls[idx]
        if not slot["name"]:
            continue
        tc: Dict[str, Any] = {"id": new_call_id(), "type": "function",
                              "function": {"name": slot["name"].strip(), "arguments": slot["arguments"] or "{}"}}
        for k, v in slot["extra"].items():
            tc[k] = v
        tool_calls.append(tc)

    content = "".join(content_parts)
    if not content.strip() and not tool_calls and not reasoning_parts:
        raise LLMError("empty", "model returned an empty response")
    if not content.strip() and not tool_calls and finish_reason not in ("length",):
        # only reasoning, no answer: treat as empty so we retry / fall back
        raise LLMError("empty", "model returned only reasoning and no answer")
    return {
        "content": content,
        "reasoning": "".join(reasoning_parts),
        "tool_calls": tool_calls,
        "finish_reason": finish_reason,
        "usage": usage or {},
    }


def simple_chat(spec: ProviderSpec, api_key: Optional[str], model: str, prompt: str,
                max_tokens: int = 64, timeout: float = 60) -> str:
    res = chat(spec, api_key, model, [{"role": "user", "content": prompt}], None, max_tokens, None,
               timeout, lambda k, v: None)
    return res["content"]
