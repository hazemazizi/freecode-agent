"""Tests for daily free-quota tracking (quota.py) and the router skipping exhausted providers.
Run: python tests/test_quota.py   (no network needed)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-quota-")
os.environ["FREECODE_HOME"] = TMP_HOME  # before importing freecode (paths are computed at import)

from freecode import quota  # noqa: E402
from freecode.providers import PROVIDERS, ModelInfo  # noqa: E402
from freecode.router import ModelManager  # noqa: E402

PASS = [0]
REAL_TODAY = quota.today


def ok(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def reset() -> None:
    quota.QUOTA_FILE.unlink(missing_ok=True)
    quota._data = None
    quota.today = REAL_TODAY


def test_counts():
    reset()
    ok(quota.used("openrouter") == 0, "nothing used yet")
    for _ in range(3):
        quota.record("openrouter")
    ok(quota.used("openrouter") == 3, "record 3x -> used 3")
    ok(quota.used("nvidia") == 0, "other providers are counted separately")
    data = json.loads(quota.QUOTA_FILE.read_text(encoding="utf-8"))
    ok(data == {"day": quota.today(), "counts": {"openrouter": 3}}, "quota.json is written")
    quota._data = None
    ok(quota.used("openrouter") == 3, "counts are read back from quota.json")


def test_limits():
    reset()
    ok(quota.limit("openrouter", {}, PROVIDERS) == 50, "limit from the provider spec")
    ok(quota.limit("nvidia", {}, PROVIDERS) == 1000, "nvidia limit")
    ok(quota.limit("gemini", {}, PROVIDERS) is None, "unknown limit is None")
    cfg = {"daily_limits": {"openrouter": 1000, "gemini": 5}}
    ok(quota.limit("openrouter", cfg, PROVIDERS) == 1000, "config daily_limits wins over the spec")
    ok(quota.limit("gemini", cfg, PROVIDERS) == 5, "config can set a limit the spec doesn't know")
    ok(quota.left("gemini", {}, PROVIDERS) is None, "left is None without a limit")
    small = {"daily_limits": {"openrouter": 2}}
    quota.record("openrouter")
    ok(quota.left("openrouter", small, PROVIDERS) == 1, "one left")
    ok(not quota.exhausted("openrouter", small, PROVIDERS), "not exhausted below the limit")
    quota.record("openrouter")
    ok(quota.exhausted("openrouter", small, PROVIDERS), "exhausted at the limit")
    ok(quota.left("openrouter", small, PROVIDERS) == 0, "none left")
    ok(not quota.exhausted("gemini", {}, PROVIDERS), "never exhausted without a limit")


def test_new_day():
    reset()
    quota.today = lambda: "2026-09-28"
    quota.record("groq")
    quota.record("groq")
    ok(quota.used("groq") == 2, "two requests on the first day")
    quota.today = lambda: "2026-09-29"
    ok(quota.used("groq") == 0, "a new day resets the counts")
    quota.record("groq")
    quota._data = None
    ok(quota.used("groq") == 1, "the new day is saved")
    reset()


def test_broken_file():
    reset()
    quota.QUOTA_FILE.parent.mkdir(parents=True, exist_ok=True)
    quota.QUOTA_FILE.write_text("{not json", encoding="utf-8")
    ok(quota.used("openrouter") == 0, "broken quota.json loads as zeros")
    quota.record("openrouter")
    ok(quota.used("openrouter") == 1, "and counting works afterwards")
    reset()


def test_router_skips_exhausted():
    reset()
    cfg = {"daily_limits": {"openrouter": 2}}
    mm = ModelManager(cfg, notice=lambda s: None)
    first = ModelInfo("openrouter", "some/model:free", 100, 128000)
    second = ModelInfo("nvidia", "moonshotai/kimi-k3", 90, 256000)
    mm.candidates = [first, second]
    ok(mm.available() is first, "first provider is chosen while it has quota")
    quota.record("openrouter")
    quota.record("openrouter")
    ok(mm.available() is second, "exhausted provider is skipped -> second provider")
    ok(mm._shortest_wait(set()) is None, "an exhausted provider is not something to wait for")
    mm.pin("openrouter:some/model:free")
    ok(mm.available() is second, "even a pinned model is skipped once its provider is exhausted")
    reset()


if __name__ == "__main__":
    fails = 0
    for t in (test_counts, test_limits, test_new_day, test_broken_file, test_router_skips_exhausted):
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
