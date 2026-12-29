import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

m = load("stats.py")
cases = [([3, 1, 2], 2), ([4, 1, 3, 2], 2.5), ([7], 7), ([10, 2, 38, 23, 38, 23, 21], 23), ([1, 2], 1.5)]
for xs, want in cases:
    got = m.median(list(xs))
    need(got == want, f"median({xs}) = {got!r}, expected {want}")
need(m.mean([1, 2, 3]) == 2, "mean() still works")
ok()
