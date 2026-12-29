"""First-run API key wizard and the `doctor` connectivity check."""
from __future__ import annotations

import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from rich.table import Table
from rich.text import Text

from . import llm
from .config import ENV_FILE, save_env_key
from .providers import (PROVIDERS, SPEEDY, USER_AGENT, ProviderSpec, clear_not_free, custom_provider_specs,
                        discover, fetch_models, get_api_key, is_paid, mark_not_free, models_request,
                        provider_enabled, retired_models, score_model)

# free providers, best first. Cerebras and Mistral are paid now (no free API access), so setup skips them.
SETUP_ORDER = ["nvidia", "gemini", "openrouter", "zai", "groq"]
PAID_PROVIDERS = [n for n, s in PROVIDERS.items() if not s.free]

# prefixes of the providers' API keys: nvapi- (NVIDIA), AIza (Google), sk-or- / sk- (OpenRouter, OpenAI style),
# gsk_ (Groq), csk- (Cerebras), hf_ (Hugging Face), ghp_ / github_pat_ (GitHub)
KEY_PREFIXES = re.compile(r"^(nvapi-|aiza|sk-|gsk_|csk-|hf_|ghp_|gho_|github_pat_|xai-|pplx-|r8_)", re.I)


def looks_like_api_key(text: str) -> bool:
    """True for something that looks like a pasted API key rather than a name (used by the project picker)."""
    t = (text or "").strip().strip('"').strip("'")
    if not t or " " in t or "/" in t or "\\" in t:
        return False
    if KEY_PREFIXES.match(t) and len(t) >= 30 and re.search(r"\d", t):  # real keys are 39-70+ characters
        return True
    # a long random token: letters and digits mixed, few word breaks (e.g. a 32-char hex/base64 key)
    if len(t) >= 28 and re.fullmatch(r"[A-Za-z0-9_\-.=]+", t) and re.search(r"\d", t) and re.search(r"[A-Za-z]", t):
        return len(re.findall(r"[-_.]", t)) <= max(2, len(t) // 16)
    return False


def mask(key: Optional[str]) -> str:
    if not key:
        return "not set"
    return key[:6] + "..." + key[-4:] if len(key) > 12 else "***"


def _http_status_check(req: urllib.request.Request) -> Tuple[bool, str]:
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return True, "key accepted"
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        err = llm.classify_http_error(e.code, body, e.headers)
        if err.kind == "payment":
            return False, f"this provider asks for payment - it is not free ({err.message[:120]})"
        if e.code in (401, 403) or err.kind == "auth":
            return False, f"rejected (HTTP {e.code}): {err.message[:120]}"
        return True, f"could not fully verify (HTTP {e.code}); saved"


def _nvidia_test_models(spec: ProviderSpec) -> List[str]:
    """Live chat models from NVIDIA's public model list, small/fast ones first (never a hard-coded old one)."""
    try:
        ids = [m["id"] for m in fetch_models(spec, None, timeout=15)]
    except Exception:
        ids = list(spec.static_models)
    retired = retired_models()
    ids = [i for i in ids if score_model(spec.name, i) is not None and f"{spec.name}:{i}" not in retired]
    ids.sort(key=lambda i: (0 if SPEEDY.search(i) else 1, -(score_model(spec.name, i) or 0)))
    return ids[:4]


def validate_key(spec: ProviderSpec, key: str) -> Tuple[bool, str]:
    """Cheap check that a key works. Returns (ok, message). ok=False only when the key is really rejected
    (or the provider wants payment); a retired test model or a busy server never makes a key look bad."""
    try:
        if spec.name == "openrouter":
            req = urllib.request.Request("https://openrouter.ai/api/v1/key",
                                         headers={"Authorization": f"Bearer {key}", "User-Agent": USER_AGENT})
            return _http_status_check(req)
        if spec.models_need_key or spec.key_header:
            # the model list needs the key: a 200 proves it (Gemini: native list with x-goog-api-key)
            return _http_status_check(models_request(spec, key))
        # NVIDIA lists models without a key, so ask one live model for a single token
        notes = []
        for mid in _nvidia_test_models(spec):
            try:
                llm.chat(spec, key, mid, [{"role": "user", "content": "Say OK"}], None, 5, None, 30,
                         lambda k, v: None, first_byte_timeout=30, total_timeout=40)
                return True, "key accepted"
            except llm.LLMError as e:
                if e.kind == "auth":
                    return False, f"rejected: {e.message[:120]}"
                if e.kind == "payment":
                    mark_not_free(spec.name, e.short())
                    return False, f"this provider asks for payment - it is not free ({e.message[:120]})"
                if e.kind in ("rate_limit", "max_tokens", "context_length", "tools_unsupported", "bad_request"):
                    return True, f"key accepted ({e.kind} on test model {mid})"
                notes.append(f"{mid.split('/')[-1]}: {e.kind}")  # retired / not_found / busy: try the next one
        return True, "could not fully verify (" + ("; ".join(notes) or "no test model") + "); saved"
    except urllib.error.URLError as e:
        return True, f"could not verify (network: {getattr(e, 'reason', e)}); saved anyway"
    except (OSError, ValueError) as e:
        return True, f"could not verify ({type(e).__name__}); saved anyway"


def run_setup(ui: Any, cfg: Dict[str, Any], first_run: bool = False) -> None:
    c = ui.console
    c.print()
    intro = Text()
    intro.append("FreeCode setup - free API keys\n", style="bold bright_cyan")
    intro.append("All of these providers have free tiers (no credit card). You need at least ONE key;\n"
                 "adding several gives automatic fallback when one is rate-limited.\n"
                 "Recommended: NVIDIA NIM (best free coding models), plus Gemini as a backup.\n"
                 "OpenRouter is optional: FreeCode only uses its free (:free) models there, never paid ones.\n",
                 style="default")
    intro.append(f"Keys are stored locally in {ENV_FILE}\n", style="dim")
    intro.append("For each provider: paste the key and press Enter (it is hidden while you type), press Enter "
                 "to skip/keep, or type - to remove.", style="dim")
    c.print(intro)
    for name in SETUP_ORDER:
        spec = PROVIDERS[name]
        current = get_api_key(spec, cfg)
        c.print()
        t = Text()
        t.append(f"{spec.label}", style="bold")
        t.append(f"   [{mask(current)}]\n", style="green" if current else "dim")
        t.append(f"  {spec.note}\n", style="default")
        t.append(f"  Get a key: {spec.signup_url}", style="cyan")
        c.print(t)
        try:
            val = ui.ask_secret(f"  {spec.key_envs[0]} > ").strip().strip('"').strip("'")
        except (EOFError, KeyboardInterrupt):
            c.print("\n  setup cancelled")
            break
        if not val:
            continue
        if val == "-":
            save_env_key(spec.key_envs[0], "")
            c.print(Text("  removed", style="yellow"))
            continue
        try:
            with ui.spinner("  checking key..."):
                ok, msg = validate_key(spec, val)
        except (KeyboardInterrupt, llm.Cancelled):
            c.print(Text("\n  check cancelled - key not saved; setup cancelled", style="yellow"))
            break
        if ok:
            save_env_key(spec.key_envs[0], val)
            clear_not_free(spec.name)
            c.print(Text(f"  saved - {msg}", style="green"))
        else:
            c.print(Text(f"  {msg}", style="red"))
            try:
                again = c.input("  Save it anyway? [y/N] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                again = "n"
            if again == "y":
                save_env_key(spec.key_envs[0], val)
    c.print()
    paid = ", ".join(PROVIDERS[n].label.split(" (")[0] for n in PAID_PROVIDERS)
    if paid:
        c.print(Text(f"Not in this list: {paid} - they no longer offer free API access (paid). FreeCode does not "
                     "use them unless you turn one on in config.json (providers.<name>.enabled = true).",
                     style="dim"))
    c.print(Text("Optional: local offline models with Ollama (https://ollama.com). On a laptop without a GPU use a "
                 "small model, e.g. `ollama pull qwen2.5-coder:7b`. FreeCode detects a running Ollama automatically.",
                 style="dim"))
    c.print()


def run_doctor(ui: Any, cfg: Dict[str, Any]) -> None:
    """Test every provider's best model. Ctrl+C cancels and returns to the prompt (with what was tested so far)."""
    c = ui.console
    table = Table(title="FreeCode doctor", header_style="bold")
    for col in ("provider", "key", "models", "best model", "chat", "tools", "latency"):
        table.add_column(col)
    try:
        with ui.spinner("Discovering models from all providers..."):
            cands, status = discover(cfg, refresh=True)
        specs = custom_provider_specs(cfg)
        for name, spec in specs.items():
            key = get_api_key(spec, cfg)
            if spec.needs_key and not key:
                table.add_row(name, "not set", "-", "-", "-", "-", "-")
                continue
            if is_paid(spec) and not provider_enabled(spec, cfg):
                table.add_row(name, mask(key), "paid - not used", "-", "-", "-", "-")
                continue
            st = status.get(name, "not checked")
            best = next((m for m in cands if m.provider == name), None)
            if best is None:
                table.add_row(name, mask(key) if key else "(none needed)", st, "-", "-", "-", "-")
                continue
            chat_ok, tools_ok, lat = _probe(spec, key, best.id, ui)
            table.add_row(name, mask(key) if key else "(none needed)", st, best.id, chat_ok, tools_ok, lat)
    except (KeyboardInterrupt, llm.Cancelled):
        if table.row_count:
            c.print(table)
        c.print(Text("doctor cancelled", style="yellow"))
        return
    c.print(table)
    if cands:
        c.print(Text("Auto-selected model order (top 5): " + ", ".join(m.key for m in cands[:5]), style="dim"))
    else:
        c.print(Text("No usable models. Run `freecode setup` (or /keys) to add a free API key.", style="red"))


PROBE_SECONDS = 60          # total time limit per probe request (a thinking model can stream for minutes)
PROBE_REASONING_CHARS = 3000  # stop a model that is still thinking after this much: it is alive


def _probe_call(spec: ProviderSpec, key: Optional[str], model: str, prompt: str,
                tools: Optional[List[Dict[str, Any]]], max_tokens: int) -> Tuple[Optional[Dict[str, Any]], bool]:
    """One probe request with a total time limit and capped reasoning. Returns (result, stopped_while_thinking).
    Raises LLMError, or Cancelled when the user pressed Ctrl+C."""
    stop = threading.Event()
    thought = [0, False]

    def on_event(kind: str, payload: Any) -> None:
        if kind == "reasoning":
            thought[0] += len(payload)
            if thought[0] > PROBE_REASONING_CHARS:
                thought[1] = True
                stop.set()

    try:
        out = llm.chat(spec, key, model, [{"role": "user", "content": prompt}], tools, max_tokens, None,
                       PROBE_SECONDS, on_event, stop, first_byte_timeout=PROBE_SECONDS,
                       total_timeout=PROBE_SECONDS)
        return out, False
    except llm.Cancelled:
        if thought[1]:
            return None, True
        raise


def _probe(spec: ProviderSpec, key: Optional[str], model: str, ui: Any) -> Tuple[str, str, str]:
    t0 = time.time()
    try:
        with ui.spinner(f"testing {spec.name}:{model} (up to {PROBE_SECONDS}s, Ctrl+C to cancel) ..."):
            out, thinking = _probe_call(spec, key, model, "Reply with exactly: OK", None, 400)
        lat = f"{time.time() - t0:.1f}s"
        chat_ok = "ok (thinks long)" if thinking else ("ok" if out and out.get("content") is not None else "?")
    except llm.LLMError as e:
        if e.kind == "timeout":  # partial: it was streaming (thinking) but gave no answer in time
            return ("too slow (no answer)" if e.partial else "not responding"), "-", f"{time.time() - t0:.0f}s+"
        if e.kind == "retired":
            return "retired (410)", "-", "-"
        return f"FAIL {e.kind}", "-", "-"
    try:
        with ui.spinner(f"testing tool calling on {model} ..."):
            out, thinking = _probe_call(spec, key, model, "What's the weather in Paris? Use the tool.", BENCH_TOOLS,
                                        600)
        if thinking or out is None:
            tools_ok = "no call (still thinking)"
        else:
            tools_ok = "native" if out.get("tool_calls") else (
                "text" if "<tool_call>" in out.get("content", "") else "no call")
    except llm.LLMError as e:
        tools_ok = ("text mode" if e.kind in ("tools_unsupported", "bad_request") else
                    "not responding" if e.kind == "timeout" else f"FAIL {e.kind}")
    return chat_ok, tools_ok, lat


BENCH_TOOLS = [{"type": "function", "function": {
    "name": "get_weather", "description": "Get the current weather for a city",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}]


def run_bench(ui: Any, mm: Any, n: int = 8, timeout: float = 60.0) -> List[Tuple[Any, bool, float, str, str]]:
    """Test the top-N models in parallel: does it answer, how fast, does it call tools natively?"""
    import threading
    from .textproto import has_tool_markup

    cands = [c for c in mm.chain() if c.key not in mm.dead][:n]
    results: Dict[str, Tuple[Any, bool, float, str, str]] = {}

    def work(c: Any) -> None:
        spec = mm.specs[c.provider]
        key = get_api_key(spec, mm.cfg)
        t0 = time.time()
        try:
            out = llm.chat(spec, key, c.id, [{"role": "user", "content": "What's the weather in Paris? Use the tool."}],
                           BENCH_TOOLS, 800, None, timeout, lambda k, v: None, first_byte_timeout=timeout,
                           total_timeout=timeout)
            dt = time.time() - t0
            if out.get("tool_calls"):
                tools = "native"
            elif has_tool_markup(out.get("content", "")):
                tools = "as text"
            else:
                tools = "no call"
            results[c.key] = (c, True, dt, tools, "")
        except llm.LLMError as e:
            if e.kind == "tools_unsupported":
                results[c.key] = (c, True, time.time() - t0, "text mode", "")
            else:
                results[c.key] = (c, False, time.time() - t0, "-", e.short()[:60])
        except Exception as e:  # pragma: no cover
            results[c.key] = (c, False, time.time() - t0, "-", f"{type(e).__name__}: {e}"[:60])

    threads = [threading.Thread(target=work, args=(c,), daemon=True) for c in cands]
    with ui.spinner(f"Testing {len(cands)} models (up to {int(timeout)}s)..."):
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout + 15)
    rows = [results.get(c.key, (c, False, timeout, "-", "no answer")) for c in cands]
    table = Table(title="Model check (tool-calling test)", header_style="bold")
    for col in ("#", "model", "provider", "result", "time", "tools", "note"):
        table.add_column(col)
    for i, (c, ok, dt, tools, note) in enumerate(rows, 1):
        table.add_row(str(i), c.id, c.provider, "[green]ok[/green]" if ok else "[red]fail[/red]",
                      f"{dt:.1f}s", tools, note)
    ui.console.print(table)
    return rows
