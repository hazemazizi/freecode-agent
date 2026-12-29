import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

r = node("main.js")
need(r.returncode == 0 and r.stdout.strip() == "loaded 3 rows", f"expected 'loaded 3 rows', got {r.stdout!r} {r.stderr[-300:]}")
ok()
