import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

r = node("cart.js")
need(r.returncode == 0 and r.stdout.strip() == "total: 15.05", f"expected 'total: 15.05', got {r.stdout!r} {r.stderr[-300:]}")
r = node("-e", "const {total}=require('./cart.js');console.log(total([]), total(['1', 2, '0.5']))")
need(r.stdout.split() == ["0", "3.5"], f"total([]) / mixed input wrong: {r.stdout!r} {r.stderr[-300:]}")
ok()
