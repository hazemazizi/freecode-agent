"""Tests for the "money saved" estimate (savings.py).
Run: python tests/test_savings.py   (no network needed)"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-savings-")
os.environ["FREECODE_HOME"] = TMP_HOME  # before importing freecode (paths are computed at import)

from freecode import savings  # noqa: E402
from freecode.config import DEFAULT_CONFIG  # noqa: E402

PASS = [0]


def ok(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def test_cost():
    cfg = {"paid_price_per_million": DEFAULT_CONFIG["paid_price_per_million"]}
    ok(abs(savings.cost_usd(1_000_000, 0, cfg) - 3.0) < 1e-9, "1M input tokens = $3.00")
    ok(abs(savings.cost_usd(0, 1_000_000, cfg) - 15.0) < 1e-9, "1M output tokens = $15.00")
    ok(abs(savings.cost_usd(1_000_000, 1_000_000, {}) - 18.0) < 1e-9, "missing setting falls back to 3 / 15")
    ok(savings.cost_usd(1_000_000, 0, {"paid_price_per_million": {"input": 1.0, "output": 2.0}}) == 1.0,
       "custom prices are used")


def test_format():
    ok(savings.format_usd(0.004) == "<$0.01", "tiny amounts")
    ok(savings.format_usd(12.4) == "$12.40", "two decimals")
    ok(savings.format_usd(0.01) == "$0.01", "one cent")


def test_totals():
    savings.USAGE_FILE.unlink(missing_ok=True)
    t = savings.load_totals()
    ok((t["prompt"], t["completion"], t["requests"]) == (0, 0, 0), "missing file loads as zeros")
    savings.add_to_totals(100, 20, 1)
    t = savings.add_to_totals(50, 5, 2)
    ok((t["prompt"], t["completion"], t["requests"]) == (150, 25, 3), "two calls add up")
    t2 = savings.load_totals()
    ok(t2 == t, "totals are saved to usage.json")
    savings.USAGE_FILE.write_text("{not json", encoding="utf-8")
    t = savings.load_totals()
    ok((t["prompt"], t["completion"], t["requests"]) == (0, 0, 0), "broken usage.json loads as zeros")
    ok(len(t["since"]) == 10, "since is a date")


if __name__ == "__main__":
    fails = 0
    for t in (test_cost, test_format, test_totals):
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
