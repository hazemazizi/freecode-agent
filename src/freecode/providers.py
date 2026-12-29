"""Free LLM providers, live model discovery and ranking.

Free model catalogs change every few weeks, so instead of hard-coding model IDs we ask each
provider for its current model list (/v1/models) and rank what we find with the patterns below.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import CACHE_FILE, STATE_FILE, ensure_dirs

USER_AGENT = "freecode-agent/1.0"


@dataclass
class ProviderSpec:
    name: str
    label: str
    base_url: str
    key_envs: List[str]
    signup_url: str
    needs_key: bool = True
    rpm: Optional[int] = None                      # client-side request pacing
    weight: int = 0                                # priority bonus/penalty in auto ranking
    free_filter: Optional[Callable[[str], bool]] = None
    static_models: List[str] = field(default_factory=list)
    stream_usage: bool = False                     # accepts stream_options.include_usage
    extra_headers: Dict[str, str] = field(default_factory=dict)
    default_context: int = 128000
    max_output_cap: Optional[int] = None
    models_need_key: bool = True
    note: str = ""
    daily_limit: Optional[int] = None              # free requests per day (None = unknown)
    free: bool = True                              # False: no free API access any more (used only if enabled)
    models_url: Optional[str] = None               # model list endpoint when it is not <base_url>/models
    key_header: Optional[str] = None               # header for the key on models_url (default: Bearer)


def _or_free(mid: str) -> bool:
    return mid.endswith(":free") or mid == "openrouter/free"


def _zai_free(mid: str) -> bool:
    return "flash" in mid.lower()


PROVIDERS: Dict[str, ProviderSpec] = {
    "nvidia": ProviderSpec(
        name="nvidia", label="NVIDIA NIM (build.nvidia.com)",
        base_url="https://integrate.api.nvidia.com/v1",
        key_envs=["NVIDIA_API_KEY", "NVIDIA_NIM_API_KEY", "NGC_API_KEY"],
        signup_url="https://build.nvidia.com  ->  sign in  ->  'Get API Key' (starts with nvapi-)",
        rpm=38, weight=8, stream_usage=True, models_need_key=False, daily_limit=1000,
        static_models=[
            "moonshotai/kimi-k3", "z-ai/glm-5.3", "deepseek-ai/deepseek-v4.1-flash",
            "z-ai/glm-5.3-flash", "nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3-super-120b-a12b",
            "mistralai/mistral-large-2-instruct", "openai/gpt-oss-20b",
        ],
        note="Best free option: 100+ models, ~40 requests/min, no credit card.",
    ),
    "gemini": ProviderSpec(
        name="gemini", label="Google Gemini (AI Studio)",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        key_envs=["GEMINI_API_KEY", "GOOGLE_API_KEY"],
        signup_url="https://aistudio.google.com/apikey",
        rpm=10, weight=2, default_context=1000000,
        # the native model list with the x-goog-api-key header (the OpenAI-compatible /models answered HTTP 400)
        models_url="https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
        key_header="x-goog-api-key",
        static_models=["gemini-2.5-flash", "gemini-2.5-flash-lite"],
        note="Fast, 1M context. Free tier has daily request caps.",
    ),
    "cerebras": ProviderSpec(
        name="cerebras", label="Cerebras (paid - no free API access any more)", free=False,
        base_url="https://api.cerebras.ai/v1",
        key_envs=["CEREBRAS_API_KEY"],
        signup_url="https://cloud.cerebras.ai  ->  API Keys",
        rpm=28, weight=3, default_context=60000, stream_usage=True,
        static_models=["gpt-oss-120b", "zai-glm-4.7", "qwen-3-235b-a22b-instruct-2507"],
        note="Paid: Cerebras now asks for credits. Used only if you turn it on (providers.cerebras.enabled).",
    ),
    "mistral": ProviderSpec(
        name="mistral", label="Mistral (paid - API keys need a paid plan)", free=False,
        base_url="https://api.mistral.ai/v1",
        key_envs=["MISTRAL_API_KEY"],
        signup_url="https://console.mistral.ai/api-keys",
        rpm=50, weight=2, default_context=128000,
        static_models=["devstral-medium-latest", "mistral-large-latest", "devstral-small-latest"],
        note="Paid: creating API keys needs a paid plan. Used only if you turn it on (providers.mistral.enabled).",
    ),
    "zai": ProviderSpec(
        name="zai", label="Z.ai GLM Flash (free models)",
        base_url="https://api.z.ai/api/paas/v4",
        key_envs=["ZAI_API_KEY", "ZHIPU_API_KEY"],
        signup_url="https://z.ai/manage-apikey/apikey-list",
        rpm=20, weight=0, free_filter=_zai_free, default_context=128000,
        static_models=["glm-4.7-flash", "glm-4.5-flash"],
        note="GLM *-flash models are free.",
    ),
    "openrouter": ProviderSpec(
        name="openrouter", label="OpenRouter (optional, :free models only)",
        base_url="https://openrouter.ai/api/v1",
        key_envs=["OPENROUTER_API_KEY"],
        signup_url="https://openrouter.ai/keys",
        rpm=18, weight=-6, free_filter=_or_free, stream_usage=True, models_need_key=False, daily_limit=50,
        extra_headers={"HTTP-Referer": "https://github.com/freecode-agent", "X-Title": "FreeCode Agent"},
        static_models=["openrouter/free"],
        note="Optional. FreeCode only ever calls ':free' models here, never paid ones (no credit is spent). "
             "Free accounts get a small daily request cap.",
    ),
    "groq": ProviderSpec(
        name="groq", label="Groq (fast, small token limits)",
        base_url="https://api.groq.com/openai/v1",
        key_envs=["GROQ_API_KEY"],
        signup_url="https://console.groq.com/keys",
        rpm=28, weight=-15, stream_usage=True, default_context=24000, daily_limit=1000,
        static_models=["openai/gpt-oss-120b", "moonshotai/kimi-k2-instruct-0905", "llama-3.3-70b-versatile"],
        note="Very fast but the free tier allows only a few thousand tokens/min: last-resort fallback.",
    ),
    "ollama": ProviderSpec(
        name="ollama", label="Ollama (local, offline)",
        base_url="http://localhost:11434/v1",
        key_envs=["OLLAMA_API_KEY"], needs_key=False, models_need_key=False,
        signup_url="https://ollama.com/download  then:  ollama pull qwen2.5-coder:7b",
        weight=-45, default_context=16000,
        note="Runs on your own CPU/GPU. Slow on laptops without a GPU, but works offline.",
    ),
}


# ----------------------------------------------------------------------------- ranking

# (regex, score). First match wins. Higher = better at agentic coding with tool calls.
MODEL_SCORES: List[Tuple[str, int]] = [
    (r"kimi-k3", 100),
    (r"glm-?5(\.|-)?[1-9][\w.\-]*flash", 94),
    (r"glm-?5(\.|-)?[1-9]", 97),
    (r"deepseek-v4[\w.\-]*pro", 96),
    (r"kimi-k2[.\-]?[5-9]", 94),
    (r"glm-?5", 95),
    (r"minimax-m3", 93),
    (r"qwen-?3[\w.\-]*coder[\w.\-]*480b", 93),
    (r"deepseek-v4", 92),
    (r"nemotron-3-ultra", 91),
    (r"gemini-3[\w.\-]*pro", 70),
    (r"gemini-3[\w.\-]*flash(?!-lite)", 90),
    (r"kimi-k2", 90),
    (r"minimax-m2", 90),
    (r"qwen-?3[\w.\-]*coder-plus", 90),
    (r"inkling(?!-small)", 88),
    (r"devstral-2|devstral-medium|devstral-latest", 88),
    (r"deepseek-v3\.[1-9]", 87),
    (r"glm-?4\.[6-9](?![\w.\-]*flash)", 86),
    (r"qwen-?3[\w.\-]*coder", 85),
    (r"gpt-oss-120b", 84),
    (r"mistral-large", 83),
    (r"qwen-?3[\w.\-]*vl", 70),
    (r"qwen-?3[\w.\-]*235b", 82),
    (r"nemotron-3-super", 82),
    (r"gemini-2\.5-flash(?!-lite)", 81),
    (r"deepseek-v3", 80),
    (r"qwen-?3[\w.\-]*next", 80),
    (r"glm-?4\.5(?![\w.\-]*flash)", 80),
    (r"inkling", 78),
    (r"qwen-?3\.\d+", 78),
    (r"laguna-s", 76),
    (r"glm-?4\.[5-9][\w.\-]*flash", 74),
    (r"devstral", 74),
    (r"north[\w.\-]*code", 72),
    (r"llama-4-maverick", 72),
    (r"mistral-nemotron", 74),
    (r"nemotron-ultra-253b", 72),
    (r"qwen-?3-?32b|qwen-?3-?30b", 72),
    (r"qwen2\.5-coder-32b", 70),
    (r"gemma-?4", 70),
    (r"nex-n", 70),
    (r"nemotron-3", 68),
    (r"llama-3\.3-70b|llama-3\.3-nemotron", 68),
    (r"gemini-2\.0-flash(?!-lite)", 68),
    (r"gpt-oss-20b", 66),
    (r"llama-3\.1-405b", 66),
    (r"gemini-2\.5-pro", 64),
    (r"codestral", 64),
    (r"gemini[\w.\-]*flash-lite", 62),
    (r"openrouter/free", 60),
    (r"deepseek-r1(?!.*distill)", 58),
    (r"llama-3\.1-8b|llama-3\.2", 40),
]

EXCLUDE = re.compile(
    r"embed|rerank|guard|safety|reward|whisper|tts|\basr\b|ocr|parse|clip|retriev|image|flux|sdxl|"
    r"stable-diffusion|diffusion|audio|speech|translat|pii|detect|vila|neva|kosmos|paligemma|deplot|"
    r"fuyu|cosmos|riva|bge|chatqa|calibration|topic-control|jailbreak|moderation|distill|"
    r"native-audio|live|robotics|computer-use|veo|imagen|lyria|aqa|learnlm|-base\b|content-safety|"
    r"nano-omni|embedding|nv-|-fin:|-sante:",
    re.I,
)

VISION = re.compile(
    r"kimi-k3|gemini|llama-4|vision|-vl\b|-vl-|qwen[\w.\-]*vl|gemma-?3|gemma-?4|pixtral|mistral-medium|"
    r"mistral-small-3|mistral-large-3|nemotron[\w.\-]*vl|minimax-m3|glm-?4\.\dv|glm-?5v|inkling|gpt-4o|gpt-4\.1|"
    r"gpt-5|claude|phi-4-multimodal|llava|moondream|glm-?5\.3-flash|kimi-k2\.[5-9]|kimi-vl",
    re.I,
)


def is_vision_model(model_id: str) -> bool:
    return bool(VISION.search(model_id))


SPEEDY = re.compile(r"flash|gpt-oss|lightning|nano|mini|small|fast|turbo", re.I)


def score_model(provider: str, model_id: str) -> Optional[int]:
    mid = model_id.lower()
    if EXCLUDE.search(mid):
        return None
    for pat, score in MODEL_SCORES:
        if re.search(pat, mid):
            return score
    if provider in ("ollama",) or provider not in PROVIDERS:
        # local / custom endpoints: accept anything chat-like
        return 55 + (10 if "coder" in mid or "code" in mid else 0)
    return None


def guess_context(provider: str, model_id: str) -> int:
    spec = PROVIDERS.get(provider)
    default = spec.default_context if spec else 32000
    mid = model_id.lower()
    table = [
        (r"gemini", 1000000), (r"kimi", 256000), (r"glm-?5", 200000), (r"glm-?4\.[6-9]", 200000),
        (r"deepseek-v4", 1000000), (r"deepseek", 128000), (r"qwen-?3[\w.\-]*coder", 256000),
        (r"nemotron-3", 1000000), (r"minimax", 200000), (r"devstral", 256000), (r"gpt-oss", 131000),
        (r"llama-4", 1000000), (r"llama-3", 128000), (r"mistral-large", 128000),
    ]
    ctx = default
    for pat, c in table:
        if re.search(pat, mid):
            ctx = c
            break
    if provider in ("cerebras", "groq", "ollama"):
        ctx = min(ctx, default)  # free tiers / local servers are capped much lower
    return ctx


@dataclass
class ModelInfo:
    provider: str
    id: str
    score: int
    context: int
    tools: Optional[bool] = None   # None = unknown

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.id}"


# ----------------------------------------------------------------------------- keys / endpoints

def custom_provider_specs(cfg: Dict[str, Any]) -> Dict[str, ProviderSpec]:
    """Merge built-in specs with per-provider overrides and custom providers from config."""
    specs = dict(PROVIDERS)
    for name, over in (cfg.get("providers") or {}).items():
        if not isinstance(over, dict):
            continue
        if name in specs:
            base = specs[name]
            fields = dict(base.__dict__)
            if over.get("base_url") and "models_url" not in over:  # a proxy / mirror: list models there too
                fields.update(models_url=None, key_header=None)
            specs[name] = ProviderSpec(**{**fields, **{k: v for k, v in over.items()
                                                       if k in base.__dict__ and k != "name"}})
        elif over.get("base_url"):
            specs[name] = ProviderSpec(
                name=name, label=over.get("label", name), base_url=over["base_url"].rstrip("/"),
                key_envs=over.get("key_envs", []), signup_url="(custom)",
                needs_key=bool(over.get("key_envs") or over.get("api_key")),
                weight=int(over.get("weight", 0)), static_models=list(over.get("models", [])),
                default_context=int(over.get("context", 32000)), rpm=over.get("rpm"),
            )
    return specs


def get_api_key(spec: ProviderSpec, cfg: Optional[Dict[str, Any]] = None) -> Optional[str]:
    if cfg:
        over = (cfg.get("providers") or {}).get(spec.name) or {}
        if isinstance(over, dict) and over.get("api_key"):
            return str(over["api_key"])
    for env in spec.key_envs:
        v = os.environ.get(env)
        if v and v.strip():
            return v.strip()
    return None


# ----------------------------------------------------------------------------- remembered provider state
# Retired models (HTTP 410 / "end of life" / not found) and providers that answered "payment required" are
# remembered across runs, so FreeCode stops trying them at every start.

RETIRED_DAYS = 14
NOT_FREE_DAYS = 30
_state_lock = threading.Lock()


def load_state() -> Dict[str, Any]:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _update_state(fn: Callable[[Dict[str, Any]], None]) -> None:
    with _state_lock:
        state = load_state()
        fn(state)
        ensure_dirs()
        try:
            STATE_FILE.write_text(json.dumps(state, indent=1), encoding="utf-8")
        except OSError:
            pass


def mark_retired(key: str, why: str = "") -> None:
    """provider:model no longer answers (retired / not found): skip it for RETIRED_DAYS."""
    def fn(state: Dict[str, Any]) -> None:
        state.setdefault("retired", {})[key] = {"ts": time.time(), "why": why[:200]}
    _update_state(fn)


def retired_models() -> Dict[str, Any]:
    now = time.time()
    return {k: v for k, v in (load_state().get("retired") or {}).items()
            if isinstance(v, dict) and now - float(v.get("ts", 0)) < RETIRED_DAYS * 86400}


def mark_not_free(provider: str, why: str = "") -> None:
    """The provider answered 'payment / paid plan required': stop using it."""
    def fn(state: Dict[str, Any]) -> None:
        state.setdefault("not_free", {})[provider] = {"ts": time.time(), "why": why[:200]}
    _update_state(fn)


def clear_not_free(provider: str) -> None:
    def fn(state: Dict[str, Any]) -> None:
        (state.get("not_free") or {}).pop(provider, None)
    _update_state(fn)


def not_free_providers() -> Dict[str, Any]:
    now = time.time()
    return {k: v for k, v in (load_state().get("not_free") or {}).items()
            if isinstance(v, dict) and now - float(v.get("ts", 0)) < NOT_FREE_DAYS * 86400}


def is_paid(spec: ProviderSpec) -> bool:
    """Not free: marked paid in PROVIDERS, or it answered 'payment required' recently."""
    return not spec.free or spec.name in not_free_providers()


def provider_enabled(spec: ProviderSpec, cfg: Dict[str, Any]) -> bool:
    over = (cfg.get("providers") or {}).get(spec.name) or {}
    if isinstance(over, dict) and over.get("enabled") is False:
        return False
    if is_paid(spec) and not (isinstance(over, dict) and over.get("enabled") is True):
        return False  # FreeCode is free-only: a paid provider is used only when turned on explicitly
    if spec.needs_key:
        return get_api_key(spec, cfg) is not None
    return True


def _headers(spec: ProviderSpec, key: Optional[str]) -> Dict[str, str]:
    h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    h.update(spec.extra_headers)
    return h


def models_request(spec: ProviderSpec, key: Optional[str]) -> urllib.request.Request:
    """GET request for the provider's model list (with the key in the header the provider expects)."""
    url = spec.models_url or spec.base_url.rstrip("/") + "/models"
    if spec.key_header:
        h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if key:
            h[spec.key_header] = key
        return urllib.request.Request(url, headers=h)
    return urllib.request.Request(url, headers=_headers(spec, key))


def fetch_models(spec: ProviderSpec, key: Optional[str], timeout: float = 10.0) -> List[Dict[str, Any]]:
    req = models_request(spec, key if (key or spec.models_need_key) else None)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    items = data.get("data") if isinstance(data, dict) else data
    if items is None and isinstance(data, dict):
        items = data.get("models", [])
    out = []
    for m in items or []:
        if isinstance(m, str):
            out.append({"id": m})
        elif isinstance(m, dict):
            methods = m.get("supportedGenerationMethods")
            if isinstance(methods, list) and "generateContent" not in methods:
                continue  # Gemini's native list: embedding / other non-chat models
            mid = m.get("id") or m.get("name") or m.get("model")
            if mid:
                if isinstance(mid, str) and mid.startswith("models/"):
                    mid = mid[len("models/"):]
                entry = {"id": mid}
                if m.get("context_length") or m.get("inputTokenLimit"):
                    entry["context"] = m.get("context_length") or m.get("inputTokenLimit")
                sp = m.get("supported_parameters")
                if isinstance(sp, list):
                    entry["tools"] = "tools" in sp
                out.append(entry)
    return out


def _load_cache() -> Dict[str, Any]:
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_cache(cache: Dict[str, Any]) -> None:
    ensure_dirs()
    try:
        CACHE_FILE.write_text(json.dumps(cache), encoding="utf-8")
    except OSError:
        pass


def discover(cfg: Dict[str, Any], refresh: bool = False, max_age: float = 6 * 3600,
             log: Optional[Callable[[str], None]] = None) -> Tuple[List[ModelInfo], Dict[str, str]]:
    """Return ranked candidate models across all usable providers, plus per-provider status text."""
    specs = custom_provider_specs(cfg)
    cache = _load_cache()
    status: Dict[str, str] = {}
    raw: Dict[str, List[Dict[str, Any]]] = {}
    lock = threading.Lock()

    usable = [s for s in specs.values() if provider_enabled(s, cfg)]

    def work(spec: ProviderSpec) -> None:
        key = get_api_key(spec, cfg)
        entry = cache.get(spec.name) or {}
        fresh = entry and (time.time() - entry.get("ts", 0) < max_age) and entry.get("url") == spec.base_url
        if fresh and not refresh:
            with lock:
                raw[spec.name] = entry.get("models", [])
                status[spec.name] = f"{len(raw[spec.name])} models (cached)"
            return
        try:
            models = fetch_models(spec, key, timeout=4.0 if spec.name == "ollama" else 10.0)
            with lock:
                raw[spec.name] = models
                status[spec.name] = f"{len(models)} models"
                cache[spec.name] = {"ts": time.time(), "url": spec.base_url, "models": models}
        except urllib.error.HTTPError as e:
            with lock:
                if e.code in (401, 403):
                    status[spec.name] = f"key rejected (HTTP {e.code})"
                    raw[spec.name] = []
                else:
                    status[spec.name] = f"model list failed (HTTP {e.code}); using defaults"
                    raw[spec.name] = entry.get("models") or [{"id": m} for m in spec.static_models]
        except Exception as e:  # network error, timeout, bad json
            with lock:
                if spec.name == "ollama" and not spec.static_models:
                    status[spec.name] = "not running"
                    raw[spec.name] = []
                else:
                    status[spec.name] = f"offline? ({type(e).__name__}); using defaults"
                    raw[spec.name] = entry.get("models") or [{"id": m} for m in spec.static_models]

    threads = [threading.Thread(target=work, args=(s,), daemon=True) for s in usable]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    _save_cache(cache)

    order = cfg.get("provider_order") or []
    blocked = set(cfg.get("blocked_models") or []) | set(retired_models())
    prefer_speed = cfg.get("prefer") == "speed"
    cands: List[ModelInfo] = []
    seen = set()
    for spec in usable:
        for m in raw.get(spec.name, []):
            mid = m["id"]
            if spec.free_filter and not spec.free_filter(mid):
                continue
            key = f"{spec.name}:{mid}"
            if key in blocked or key in seen:
                continue
            sc = score_model(spec.name, mid)
            if sc is None:
                continue
            tools = m.get("tools")
            eff = sc + spec.weight
            if tools is False:
                eff -= 10
            if prefer_speed and SPEEDY.search(mid):
                eff += 12
            if prefer_speed and spec.name in ("cerebras", "groq"):
                eff += 15
            ctx = int(m.get("context") or guess_context(spec.name, mid))
            if spec.name in ("cerebras", "groq", "ollama"):
                ctx = min(ctx, spec.default_context)
            seen.add(key)
            cands.append(ModelInfo(spec.name, mid, eff, ctx, tools))

    # user-listed extra models always included near the top
    for i, full in enumerate(cfg.get("extra_models") or []):
        if ":" in full:
            p, mid = full.split(":", 1)
            if p in specs and f"{p}:{mid}" not in seen and provider_enabled(specs[p], cfg):
                cands.append(ModelInfo(p, mid, 150 - i, guess_context(p, mid), None))
                seen.add(f"{p}:{mid}")

    def sort_key(c: ModelInfo):
        prov_rank = order.index(c.provider) if c.provider in order else len(order)
        return (-c.score, prov_rank, _version_key(c.id))

    cands.sort(key=sort_key)
    return cands, status


def _version_key(mid: str):
    # prefer higher version numbers when scores tie: negate numbers found in the id
    nums = [int(x) for x in re.findall(r"\d+", mid)[:4]]
    return [-n for n in nums]


def parse_model_ref(ref: str, specs: Dict[str, ProviderSpec]) -> Tuple[Optional[str], str]:
    """'nvidia:moonshotai/kimi-k3' -> ('nvidia', 'moonshotai/kimi-k3'); 'kimi-k3' -> (None, 'kimi-k3')."""
    if ":" in ref:
        p, mid = ref.split(":", 1)
        if p in specs:
            return p, mid
    return None, ref
