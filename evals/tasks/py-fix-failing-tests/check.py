import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

need(read("test_discount.py") == (Path(__file__).parent / "start" / "test_discount.py").read_text(encoding="utf-8"),
     "test_discount.py must not be changed")
r = python("-m", "unittest", "test_discount")
need(r.returncode == 0, "tests fail: " + r.stderr[-400:])
m = load("discount.py")
need(m.apply_discount(80, 25) == 60, "apply_discount(80, 25) should be 60")
need(m.apply_discount(10, 100) == 0, "apply_discount(10, 100) should be 0")
ok()
