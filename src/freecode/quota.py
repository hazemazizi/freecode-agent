"""Daily free-quota tracking: requests per provider per day (UTC), so a provider that used up its free day is
skipped instead of failing."""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Dict, Optional

from .config import HOME_DIR, log

QUOTA_FILE = HOME_DIR / "quota.json"
_lock = threading.Lock()
_data: Optional[Dict[str, Any]] = None  # {"day": "2026-09-28", "counts": {"openrouter": 12}}


def today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _load() -> Dict[str, Any]:
    """The current day's counts (read from quota.json once, then kept in memory). Call with _lock held."""
    global _data
    if _data is None:
        _data = {"day": today(), "counts": {}}
        try:
            raw = json.loads(QUOTA_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("counts"), dict) and isinstance(raw.get("day"), str):
                _data = {"day": raw["day"],
                         "counts": {str(k): max(0, int(v or 0)) for k, v in raw["counts"].items()}}
        except FileNotFoundError:
            pass
        except Exception as e:
            log(f"quota.json unreadable, starting from zero: {e}")
    if _data["day"] != today():
        _data = {"day": today(), "counts": {}}
    return _data


def _save(data: Dict[str, Any]) -> None:
    try:
        QUOTA_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = QUOTA_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(QUOTA_FILE)
    except Exception as e:
        log(f"could not save quota.json: {e}")


def record(provider: str) -> None:
    with _lock:
        data = _load()
        data["counts"][provider] = data["counts"].get(provider, 0) + 1
        _save(data)


def used(provider: str) -> int:
    with _lock:
        return int(_load()["counts"].get(provider, 0))


def limit(provider: str, cfg: Dict[str, Any], specs: Dict[str, Any]) -> Optional[int]:
    """Config `daily_limits` wins over the provider's built-in `daily_limit`."""
    over = (cfg.get("daily_limits") or {}) if isinstance(cfg.get("daily_limits"), dict) else {}
    if provider in over:
        try:
            return int(over[provider]) if over[provider] is not None else None
        except (TypeError, ValueError):
            log(f"daily_limits[{provider!r}] is not a number: {over[provider]!r}")
    spec = specs.get(provider)
    return getattr(spec, "daily_limit", None)


def left(provider: str, cfg: Dict[str, Any], specs: Dict[str, Any]) -> Optional[int]:
    lim = limit(provider, cfg, specs)
    if lim is None:
        return None
    return max(0, lim - used(provider))


def exhausted(provider: str, cfg: Dict[str, Any], specs: Dict[str, Any]) -> bool:
    lim = limit(provider, cfg, specs)
    return lim is not None and used(provider) >= lim
