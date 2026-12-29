import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

import re
src = read("inventory.js")
need(not re.search(r"\bvar\b", src), "inventory.js still uses var")
r = node("inventory.js")
need(r.returncode == 0, "inventory.js fails: " + r.stderr[-300:])
need(r.stdout.strip().splitlines() == ["low: gear", "value: 53.50"], "output changed: " + r.stdout)
ok()
