"""Tests for the learning router (modelstats.py): decay, threshold, penalty curve, ranking, corrupt file.
Run: python tests/test_modelstats.py   (no network needed)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-stats-")
os.environ["FREECODE_HOME"] = TMP_HOME  # before importing freecode (paths are computed at import)

from freecode import modelstats as ms  # noqa: E402
from freecode.providers import ModelInfo  # noqa: E402
from freecode.ratings import Ratings, rank_models  # noqa: E402
from freecode.router import ModelManager  # noqa: E402

PASS = [0]
GOOD, BAD = "nvidia:good/model-a", "nvidia:bad/model-b"


def ok(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def reset() -> None:
    ms.STATS_FILE.unlink(missing_ok=True)
    ms._data = None


def calls(key: str, n_ok: int, fails: dict, task: str = "coding") -> None:
    for _ in range(n_ok):
        ms.record_ok(key, task)
    for kind, n in fails.items():
        for _ in range(n):
            ms.record_ok(key, task)      # the router counted the call ...
            ms.downgrade(key, kind, task)  # ... then the agent saw it fail


def test_decay():
    reset()
    ok(abs(ms.decay_factor(0) - 1.0) < 1e-9, "no decay at age 0")
    ok(abs(ms.decay_factor(7 * 86400) - 0.5) < 1e-9, "half after 7 days")
    ok(abs(ms.decay_factor(14 * 86400) - 0.25) < 1e-9, "quarter after 14 days")
    calls(GOOD, 10, {})
    ms._data[GOOD]["t"] -= 7 * 86400  # pretend the calls were a week ago
    e = ms.get(GOOD)
    ok(abs(e["ok"] - 5.0) < 0.01, f"counts halve after a week: {e['ok']:.2f}")
    ms.record_ok(GOOD)
    ok(abs(ms.get(GOOD)["ok"] - 6.0) < 0.01, "new call adds to the decayed count")


def test_threshold_and_penalty():
    reset()
    calls(BAD, 3, {"bad_tool_call": 4})
    ok(ms.reliability(BAD) is None and ms.penalty(BAD) == 0, "no verdict below 8 calls")
    calls(BAD, 0, {"bad_tool_call": 1})
    ok(abs(ms.reliability(BAD) - 3 / 8) < 1e-6, "reliability after 8 calls")
    ok(ms.penalty(BAD) == ms.MAX_PENALTY, "<= 50% -> full penalty")
    ok(ms.top_failure(BAD) == "bad_tool_call", "top failure")
    d = ms.describe(BAD) or ""
    ok(d.startswith("reliability on your tasks: 3") and d.endswith("% (often breaks tool calls)"), d)
    ok(ms.penalty_for(None) == 0 and ms.penalty_for(0.95) == 0 and ms.penalty_for(0.9) == 0, "0 at >= 90%")
    ok(abs(ms.penalty_for(0.7) - 75) < 1e-6, "linear: 70% -> 75 points")
    ok(ms.penalty_for(0.5) == 150 and ms.penalty_for(0.1) == 150, "capped at 150")
    # rate limits are the provider's fault: they don't count against quality
    calls(GOOD, 9, {})
    for _ in range(20):
        ms.record_fail(GOOD, "rate_limit", "coding")
    ok(ms.reliability(GOOD) == 1.0 and ms.penalty(GOOD) == 0, "rate limits ignored for reliability")
    ok(ms.describe(GOOD) == "reliability on your tasks: 100%", "no failure note when reliable")
    # per-task: bad at writing, fine at coding
    reset()
    calls(BAD, 10, {}, task="coding")
    calls(BAD, 2, {"edit_miss": 8}, task="writing")
    ok(ms.reliability(BAD, "coding") == 1.0, "coding record is clean")
    ok(abs(ms.reliability(BAD, "writing") - 0.2) < 1e-6, "writing record is bad")
    ok(abs(ms.reliability(BAD, "math") - 12 / 20) < 1e-6, "unknown task -> overall reliability")


def test_ranking():
    reset()
    ratings = Ratings({"fetched": "2026-10-01", "boards": {"coding": {"total": 3, "rows": [
        ["model-b", 1500, 1, 1000], ["model-a", 1480, 2, 1000], ["other", 1300, 3, 1000]]}}})
    a = ModelInfo("nvidia", "good/model-a", 90, 128000)
    b = ModelInfo("nvidia", "bad/model-b", 92, 128000)
    ranked = rank_models([a, b], ratings, "coding")
    ok(ranked[0].cand is b, "without stats the better-rated model wins")
    calls(BAD, 2, {"bad_tool_call": 8})
    calls(GOOD, 10, {})
    ranked = rank_models([a, b], ratings, "coding")
    ok(ranked[0].cand is a and ranked[1].penalty == 150, "failing model drops below")
    # FreeCode's own auto order (router chain) uses the same penalty, scaled to its 0-100 score
    # the routing card / /why mention it
    from types import SimpleNamespace
    from freecode.ratings import recommend
    from freecode.routing import TaskRouter
    router = TaskRouter(SimpleNamespace(cfg={}, ratings=ratings))
    card = router.details(recommend([a, b], ratings, "coding", b)).plain
    ok("reliability on your tasks: 20% (often breaks tool calls) · -150 points" in card, card)
    mm = ModelManager({"fallback": True, "provider_order": ["nvidia"]}, notice=lambda s: None)
    mm.candidates = [b, a]
    ok([c.key for c in mm.chain()] == [GOOD, BAD], "auto order demotes the failing model")
    mm.pinned = b
    ok(mm.chain()[0] is b, "a pinned model stays first")
    rows = ms.table()
    ok(rows[0][0] in (GOOD, BAD) and any(r[0] == BAD and r[2] == "20%" and r[3].startswith("bad_tool_call")
                                         for r in rows), f"/stats rows: {rows}")


def test_persistence_and_corruption():
    reset()
    calls(GOOD, 3, {"timeout": 1})
    ok(ms.STATS_FILE.is_file(), "stats saved to model_stats.json")
    saved = json.loads(ms.STATS_FILE.read_text(encoding="utf-8"))
    ok(saved["models"][GOOD]["fail"]["timeout"] == 1, "file content")
    ms._data = None
    ok(abs(ms.get(GOOD)["ok"] - 3) < 0.01, "reloaded from disk")
    ms.STATS_FILE.write_text("{not json", encoding="utf-8")
    ms._data = None
    ok(ms.get(GOOD) is None and ms.table() == [], "corrupt file -> empty stats")
    ms.record_ok(GOOD)
    ok(json.loads(ms.STATS_FILE.read_text(encoding="utf-8"))["models"][GOOD]["ok"] == 1, "file rewritten")
    ms.STATS_FILE.write_text(json.dumps({"models": {GOOD: {"ok": "x", "fail": {"weird": 3, "loop": 2}},
                                                    BAD: "nope"}}), encoding="utf-8")
    ms._data = None
    e = ms.get(GOOD)
    ok(e is not None and e["ok"] == 0 and list(e["fail"]) == ["loop"] and ms.get(BAD) is None, "bad entries cleaned")
    ms.reset()
    ok(ms.table() == [] and json.loads(ms.STATS_FILE.read_text())["models"] == {}, "/stats reset")
    ok(time.time() > 0, "done")


if __name__ == "__main__":
    fails = 0
    for t in (test_decay, test_threshold_and_penalty, test_ranking, test_persistence_and_corruption):
        try:
            t()
            print("ok  ", t.__name__)
        except Exception as e:
            import traceback
            traceback.print_exc()
            fails += 1
            print("FAIL", t.__name__, e)
    print(f"{PASS[0]} checks passed" + (f", {fails} tests FAILED" if fails else ""))
    sys.exit(1 if fails else 0)
