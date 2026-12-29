"""Learning router: remember how each model behaves on *your* work (calls that worked, and how the others failed)
so models that keep failing drop in the ranking. Counts decay with a 7-day half-life.

Plan 22: also whole-turn outcomes. A turn is good when the user does not /undo or /rollback it, does not correct it
in the next message and the auto-check passes; bad otherwise. With enough outcomes they count for half of the
reliability, so models that do good work rise again, not only models that fail drop."""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .config import HOME_DIR, log

STATS_FILE = HOME_DIR / "model_stats.json"
HALF_LIFE = 7 * 86400.0
MIN_CALLS = 8               # reliability is only used after this many (decayed) calls
_SLACK = 0.05               # calls made minutes apart have already decayed a tiny bit
MIN_OUTCOMES = 5            # turn outcomes needed before they count
OUTCOME_SHARE = 0.5         # weight of turn outcomes in reliability (the rest: call-level ok / failures)
MAX_PENALTY = 150.0         # ranking points at <= 50% reliability
FULL_AT, GOOD_AT = 0.5, 0.9

KINDS = ("timeout", "rate_limit", "bad_tool_call", "edit_miss", "empty", "loop")
NOT_QUALITY = {"rate_limit"}  # the provider's limits, not the model's fault
LABELS = {"timeout": "often times out", "rate_limit": "often rate-limited", "bad_tool_call": "often breaks tool calls",
          "edit_miss": "edits often miss", "empty": "often answers empty", "loop": "often repeats itself"}

_lock = threading.Lock()
_data: Optional[Dict[str, Dict[str, Any]]] = None  # model key -> {"t", "ok", "fail": {kind: n}, "tasks": {...},
#                                                   "outcomes": {task or "*": {"good": n, "bad": n}}}


def _load() -> Dict[str, Dict[str, Any]]:
    """All models' stats (read from model_stats.json once). Call with _lock held."""
    global _data
    if _data is None:
        _data = {}
        try:
            raw = json.loads(STATS_FILE.read_text(encoding="utf-8"))
            models = raw.get("models") if isinstance(raw, dict) else None
            if isinstance(models, dict):
                for key, e in models.items():
                    if isinstance(e, dict):
                        _data[str(key)] = _clean(e)
        except FileNotFoundError:
            pass
        except Exception as e:
            log(f"model_stats.json unreadable, starting from zero: {e}")
            _data = {}
    return _data


def _num(v: Any) -> float:
    try:
        return max(0.0, float(v or 0))
    except (TypeError, ValueError):
        return 0.0


def _clean(e: Dict[str, Any]) -> Dict[str, Any]:
    fail = e.get("fail") if isinstance(e.get("fail"), dict) else {}
    tasks = e.get("tasks") if isinstance(e.get("tasks"), dict) else {}
    outs = e.get("outcomes") if isinstance(e.get("outcomes"), dict) else {}
    return {"t": _num(e.get("t")) or time.time(), "ok": _num(e.get("ok")),
            "fail": {k: _num(v) for k, v in fail.items() if k in KINDS},
            "tasks": {str(t): {"ok": _num(v.get("ok")), "fail": _num(v.get("fail"))}
                      for t, v in tasks.items() if isinstance(v, dict)},
            "outcomes": {str(t): {"good": _num(v.get("good")), "bad": _num(v.get("bad"))}
                         for t, v in outs.items() if isinstance(v, dict)}}


def _save(data: Dict[str, Dict[str, Any]]) -> None:
    try:
        STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "models": data}, indent=1), encoding="utf-8")
        tmp.replace(STATS_FILE)
    except Exception as e:
        log(f"could not save model_stats.json: {e}")


def decay_factor(age_seconds: float) -> float:
    return 0.5 ** (max(0.0, age_seconds) / HALF_LIFE)


def _decayed(e: Dict[str, Any], now: float) -> Dict[str, Any]:
    f = decay_factor(now - e["t"])
    return {"t": now, "ok": e["ok"] * f, "fail": {k: v * f for k, v in e["fail"].items()},
            "tasks": {t: {"ok": v["ok"] * f, "fail": v["fail"] * f} for t, v in e["tasks"].items()},
            "outcomes": {t: {"good": v["good"] * f, "bad": v["bad"] * f}
                         for t, v in e.get("outcomes", {}).items()}}


def _update(key: str, task: Optional[str], ok: float, kind: Optional[str], fail: float) -> None:
    now = time.time()
    with _lock:
        data = _load()
        e = _decayed(data.get(key) or {"t": now, "ok": 0.0, "fail": {}, "tasks": {}, "outcomes": {}}, now)
        e["ok"] = max(0.0, e["ok"] + ok)
        if kind:
            e["fail"][kind] = e["fail"].get(kind, 0.0) + fail
        if task and kind not in NOT_QUALITY:
            ts = e["tasks"].setdefault(task, {"ok": 0.0, "fail": 0.0})
            ts["ok"] = max(0.0, ts["ok"] + ok)
            if kind:
                ts["fail"] += fail
        data[key] = e
        _save(data)


def record_ok(key: str, task: Optional[str] = None) -> None:
    _update(key, task, 1.0, None, 0.0)


def record_fail(key: str, kind: str, task: Optional[str] = None) -> None:
    if kind in KINDS:
        _update(key, task, 0.0, kind, 1.0)


def downgrade(key: str, kind: str, task: Optional[str] = None) -> None:
    """A call the router counted as ok turned out bad (broken tool call, missed edit, loop, empty answer)."""
    if kind in KINDS:
        _update(key, task, -1.0, kind, 1.0)


def record_outcome(key: str, task: Optional[str], good: bool) -> None:
    """A whole turn by this model ended well (kept, not corrected, check passed) or badly."""
    now = time.time()
    field_ = "good" if good else "bad"
    with _lock:
        data = _load()
        e = _decayed(data.get(key) or {"t": now, "ok": 0.0, "fail": {}, "tasks": {}, "outcomes": {}}, now)
        for t in {"*", task or "*"}:
            o = e["outcomes"].setdefault(t, {"good": 0.0, "bad": 0.0})
            o[field_] += 1.0
        data[key] = e
        _save(data)


def outcome_rate(e: Dict[str, Any], task: Optional[str] = None) -> Optional[Tuple[float, float]]:
    """(share of good turns, number of turns) for the task when it has enough, else over all tasks; None below
    MIN_OUTCOMES."""
    outs = e.get("outcomes") or {}
    for t in ([task] if task else []) + ["*"]:
        o = outs.get(t)
        if o and o["good"] + o["bad"] >= MIN_OUTCOMES - _SLACK:
            n = o["good"] + o["bad"]
            return o["good"] / n, n
    return None


def reset() -> None:
    global _data
    with _lock:
        _data = {}
        _save(_data)


def get(key: str) -> Optional[Dict[str, Any]]:
    """The model's decayed counts, or None if it was never used."""
    with _lock:
        e = _load().get(key)
        return _decayed(e, time.time()) if e else None


def quality_fails(e: Dict[str, Any]) -> float:
    return sum(v for k, v in e["fail"].items() if k not in NOT_QUALITY)


def calls(e: Dict[str, Any]) -> float:
    return e["ok"] + sum(e["fail"].values())


def reliability(key: str, task: Optional[str] = None) -> Optional[float]:
    """ok / (ok + quality failures); for a task when it has enough calls itself. None below MIN_CALLS."""
    e = get(key)
    if not e:
        return None
    calls_rel = _call_reliability(e, task)
    out = outcome_rate(e, task)
    if out is None:
        return calls_rel
    if calls_rel is None:
        return out[0]
    return (1.0 - OUTCOME_SHARE) * calls_rel + OUTCOME_SHARE * out[0]


def _call_reliability(e: Dict[str, Any], task: Optional[str]) -> Optional[float]:
    t = e["tasks"].get(task) if task else None
    if t and t["ok"] + t["fail"] >= MIN_CALLS - _SLACK:
        return t["ok"] / (t["ok"] + t["fail"])
    n = e["ok"] + quality_fails(e)
    if n < MIN_CALLS - _SLACK:
        return None
    return e["ok"] / n


def penalty_for(rel: Optional[float]) -> float:
    """Ranking points to subtract: 0 at >= 90% reliability, rising linearly to MAX_PENALTY at <= 50%."""
    if rel is None or rel >= GOOD_AT:
        return 0.0
    return MAX_PENALTY * min(1.0, (GOOD_AT - rel) / (GOOD_AT - FULL_AT))


def penalty(key: str, task: Optional[str] = None) -> float:
    return penalty_for(reliability(key, task))


def top_failure(key: str, quality_only: bool = True) -> Optional[str]:
    e = get(key)
    if not e:
        return None
    fails = [(v, k) for k, v in e["fail"].items() if v >= 0.5 and not (quality_only and k in NOT_QUALITY)]
    return max(fails)[1] if fails else None


def describe(key: str, task: Optional[str] = None) -> Optional[str]:
    """"reliability on your tasks: 62% (often breaks tool calls)", or None without enough data."""
    rel = reliability(key, task)
    if rel is None:
        return None
    text = f"reliability on your tasks: {rel:.0%}"
    e = get(key)
    out = outcome_rate(e, task) if e else None
    if out is not None:
        text += f" · {out[0]:.0%} of {out[1]:.0f} turns kept"
    top = top_failure(key)
    if top and rel < GOOD_AT:
        text += f" ({LABELS[top]})"
    return text


def table() -> List[Tuple[str, int, str, str, str]]:
    """Rows for /stats: model key · calls · reliability · top failure · turns kept, most used first."""
    with _lock:
        keys = list(_load())
    rows = []
    for key in keys:
        e = get(key)
        if not e or (calls(e) < 0.5 and not e.get("outcomes")):
            continue
        rel = reliability(key)
        top = top_failure(key, quality_only=False)
        o = (e.get("outcomes") or {}).get("*")
        n_out = (o["good"] + o["bad"]) if o else 0.0
        kept = f"{o['good'] / n_out:.0%} of {n_out:.0f}" if o and n_out >= 0.5 else "-"
        rows.append((key, int(round(calls(e))), f"{rel:.0%}" if rel is not None else f"- (< {MIN_CALLS} calls)",
                     f"{top} ({e['fail'][top]:.0f})" if top else "-", kept))
    rows.sort(key=lambda r: -r[1])
    return rows


def auto_order(cands: List[Any], task: Optional[str] = None) -> List[Any]:
    """Re-sort FreeCode's built-in model order (score ~0-100) with the reliability penalty (scaled to /10)."""
    pens = {c.key: penalty(c.key, task) for c in cands}
    if not any(pens.values()):
        return cands
    return sorted(cands, key=lambda c: -(c.score - pens[c.key] / 10.0))  # stable: ties keep provider order
