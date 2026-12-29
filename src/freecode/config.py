"""Paths, settings and API-key storage."""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

IS_WINDOWS = os.name == "nt"

HOME_DIR = Path(os.environ.get("FREECODE_HOME") or (Path.home() / ".freecode"))
INSTALL_DIR = Path(__file__).resolve().parents[2]  # <install>/src/freecode/config.py
ENV_FILE = HOME_DIR / ".env"
CONFIG_FILE = HOME_DIR / "config.json"
SESSIONS_DIR = HOME_DIR / "sessions"
CACHE_FILE = HOME_DIR / "models_cache.json"
STATE_FILE = HOME_DIR / "provider_state.json"  # retired models, providers that stopped being free
HISTORY_FILE = HOME_DIR / "history.txt"
TMP_DIR = HOME_DIR / "tmp"
GLOBAL_MEMORY = HOME_DIR / "FREECODE.md"
GLOBAL_COMMANDS = HOME_DIR / "commands"
LOG_FILE = HOME_DIR / "freecode.log"

DEFAULT_CONFIG: Dict[str, Any] = {
    # "auto" picks the best free model it can find. Or pin one: "nvidia:moonshotai/kimi-k3"
    "model": "auto",
    # automatically switch to the next model when one is rate limited / down
    "fallback": True,
    # default (ask before edits + commands) | accept-edits (edit files freely, ask before commands) | yolo | plan
    "mode": "accept-edits",
    # context budget sent to the model (tokens). Smaller = faster + fewer rate limits.
    "max_context_tokens": 110000,
    "max_output_tokens": 16384,
    "temperature": None,
    # auto | bash | powershell | cmd | <path to a shell executable>
    "shell": "auto",
    "shell_timeout": 180,
    "show_thinking": False,
    # at startup, quietly ping the top models and skip the ones that are down or overloaded
    "health_check": True,
    # ring the terminal bell when a task that took longer than this many seconds finishes (0 = never)
    "bell_after_seconds": 60,
    # per-task model choice: suggest (ask before switching) | auto | off
    "routing": "suggest",
    # how the task type is guessed: keywords | auto (ask a fast model when the keywords are unsure) | model
    "routing_classifier": "auto",
    "paid_price_per_million": {"input": 3.0, "output": 15.0},  # USD, reference paid model for the "saved" estimate
    "daily_limits": {},  # e.g. {"openrouter": 1000} after buying credits
    # after a turn that changed files, run the project's check: "auto" (detect it) | "off" | a command
    "auto_check": "auto",
    # project map (files + main functions/classes) in the system prompt: token budget, 0 = off
    "repo_map_tokens": 1500,
    # web_fetch / web_search tools (the GitHub Action turns them off)
    "web_tools": True,
    # secrets in your files (API keys, passwords, private keys) sent to cloud models: "redact" (replace them with
    # [SECRET:kind:n] placeholders) | "ask" (confirm first) | "off". Local models (Ollama, localhost) see them.
    "secret_guard": "redact",
    # in a git repo, every turn that changes files leaves a hidden checkpoint (refs/freecode/checkpoints/<n>);
    # /checkpoints lists them, /rollback <n> restores. Never touches your branch, staging area or history.
    "git_checkpoints": True,
    # planner + worker: a strong model plans (read-only), a fast model does the work, the planner reviews the diff
    # once. "off" | "auto" (big coding/web/data tasks) | "on"; /team switches, /plan-do <task> uses it once.
    "planner_worker": "off",
    "planner_review": True,
    # at start-up (at most once a day) check GitHub for a newer FreeCode and say "/update"
    "update_check": True,
    # prompt/settings variant from src/freecode/prompt_variants/ ("" = the normal prompt); `freecode tune` compares them
    "prompt_variant": "",
    # per-model tweaks, e.g. {"nvidia:some/model": {"text_tools": true, "temperature": 0.2, "variant": "plan-first"}}
    "model_overrides": {},
    # log failures (kinds only, no prompts or code) to ~/.freecode/events.jsonl for `freecode report`
    "events_log": True,
    # look for new free models / refresh benchmark ratings while FreeCode is open
    "scout": True,
    "scout_interval_hours": 6,
    "scout_windows_notifications": True,
    "max_steps_per_turn": 80,
    # seconds to wait for the first token (then fall back to another model), and between streamed chunks
    "first_token_timeout": 90,
    "request_timeout": 150,
    # total seconds one model answer may take (a model that streams forever is stopped, then FreeCode falls back)
    "max_response_seconds": 600,
    # providers are tried in this order when scores tie; also used as a priority bonus
    "provider_order": ["nvidia", "gemini", "zai", "openrouter", "groq", "ollama"],
    # per-provider overrides, e.g. {"ollama": {"base_url": "http://192.168.1.5:11434/v1"}}
    # custom OpenAI-compatible providers: {"lmstudio": {"base_url": "http://localhost:1234/v1", "api_key": "x"}}
    "providers": {},
    # extra models to always consider, e.g. ["nvidia:qwen/qwen3-coder-480b-a35b-instruct"]
    "extra_models": [],
    # models to never use, e.g. ["nvidia:meta/llama-3.1-8b-instruct"]
    "blocked_models": [],
}


def ensure_dirs() -> None:
    for d in (HOME_DIR, SESSIONS_DIR, TMP_DIR, GLOBAL_COMMANDS):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


# ----------------------------------------------------------------------------- env / keys

def _parse_env(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:]
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        if k:
            out[k] = v
    return out


def load_env_files() -> None:
    """Load API keys from ~/.freecode/.env and <install>/.env without overriding real env vars."""
    for f in (ENV_FILE, INSTALL_DIR / ".env"):
        try:
            if f.is_file():
                for k, v in _parse_env(f.read_text(encoding="utf-8", errors="replace")).items():
                    if v and not os.environ.get(k):
                        os.environ[k] = v
        except OSError:
            pass


def save_env_key(key: str, value: str) -> None:
    ensure_dirs()
    lines = []
    found = False
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if stripped.startswith(key + "=") or stripped.startswith("export " + key + "="):
                if value:
                    lines.append(f"{key}={value}")
                found = True
            else:
                lines.append(line)
    if not found and value:
        lines.append(f"{key}={value}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if value:
        os.environ[key] = value
    else:
        os.environ.pop(key, None)


# ----------------------------------------------------------------------------- config

def _deep_merge(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _user_overrides() -> Dict[str, Any]:
    """Settings the user actually changed (config.json only stores overrides, so new defaults apply)."""
    if not CONFIG_FILE.is_file():
        return {}
    try:
        user = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"[freecode] warning: could not parse {CONFIG_FILE}: {e}", file=sys.stderr)
        return {}
    if not isinstance(user, dict):
        return {}
    # early versions wrote a full copy of the defaults; drop keys that just repeat an old default
    legacy_defaults = {"mode": "default", "max_output_tokens": 8192, "request_timeout": 240}
    looks_generated = all(k in user for k in ("fallback", "shell", "max_steps_per_turn", "provider_order"))
    for k in list(user):
        if looks_generated and k in legacy_defaults and user[k] == legacy_defaults[k]:
            user.pop(k)
        elif k in DEFAULT_CONFIG and user[k] == DEFAULT_CONFIG[k]:
            user.pop(k)
    return user


def load_config() -> Dict[str, Any]:
    ensure_dirs()
    return _deep_merge(copy.deepcopy(DEFAULT_CONFIG), _user_overrides())


def save_config(overrides: Dict[str, Any]) -> None:
    ensure_dirs()
    try:
        CONFIG_FILE.write_text(json.dumps(overrides, indent=2), encoding="utf-8")
    except OSError:
        pass


def update_config(key: str, value: Any) -> None:
    """Persist a single top-level setting (reads the file fresh so we don't clobber manual edits)."""
    cfg = _user_overrides()
    if key in DEFAULT_CONFIG and DEFAULT_CONFIG[key] == value:
        cfg.pop(key, None)
    else:
        cfg[key] = value
    save_config(cfg)


_logger = None


def log(msg: str) -> None:
    """Append a diagnostic line to ~/.freecode/freecode.log (never contains prompts or keys)."""
    global _logger
    try:
        if _logger is None:
            import logging
            from logging.handlers import RotatingFileHandler
            ensure_dirs()
            lg = logging.getLogger("freecode")
            lg.setLevel(logging.INFO)
            lg.propagate = False
            h = RotatingFileHandler(str(LOG_FILE), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
            h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            lg.addHandler(h)
            _logger = lg
        _logger.info(msg)
    except Exception:
        pass
