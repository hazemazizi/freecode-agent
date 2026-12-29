"""Money-saved estimate: what the tokens used would have cost on a paid model, per session and in total."""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Dict

from .config import HOME_DIR, log

USAGE_FILE = HOME_DIR / "usage.json"
DEFAULT_PRICES = {"input": 3.0, "output": 15.0}  # USD per million tokens
_lock = threading.Lock()


def cost_usd(prompt_tokens: int, completion_tokens: int, cfg: Dict[str, Any]) -> float:
    prices = cfg.get("paid_price_per_million") or {}
    try:
        p_in = float(prices.get("input", DEFAULT_PRICES["input"]))
        p_out = float(prices.get("output", DEFAULT_PRICES["output"]))
    except (AttributeError, TypeError, ValueError):
        p_in, p_out = DEFAULT_PRICES["input"], DEFAULT_PRICES["output"]
    return (prompt_tokens * p_in + completion_tokens * p_out) / 1_000_000


def format_usd(x: float) -> str:
    if x < 0.01:
        return "<$0.01"
    return f"${x:,.2f}"


def _zeros() -> Dict[str, Any]:
    return {"prompt": 0, "completion": 0, "requests": 0, "since": time.strftime("%Y-%m-%d")}


def load_totals() -> Dict[str, Any]:
    totals = _zeros()
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for k in ("prompt", "completion", "requests"):
                totals[k] = max(0, int(data.get(k) or 0))
            if isinstance(data.get("since"), str) and data["since"]:
                totals["since"] = data["since"]
    except FileNotFoundError:
        pass
    except Exception as e:
        log(f"usage.json unreadable, starting from zero: {e}")
        return _zeros()
    return totals


def add_to_totals(prompt: int, completion: int, requests: int) -> Dict[str, Any]:
    with _lock:
        totals = load_totals()
        try:
            totals["prompt"] += max(0, int(prompt))
            totals["completion"] += max(0, int(completion))
            totals["requests"] += max(0, int(requests))
            USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = USAGE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(totals, indent=1), encoding="utf-8")
            tmp.replace(USAGE_FILE)
        except Exception as e:
            log(f"could not save usage totals: {e}")
        return totals
