import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

import re
for f in ("pricing.py", "cart.py", "main.py"):
    need(not re.search(r"\bcalc\b", read(f)), f"{f} still mentions calc")
need("def calculate_total(" in read("pricing.py"), "pricing.py should define calculate_total")
r = python("main.py")
need(r.returncode == 0, "main.py failed: " + r.stderr[-300:])
need(r.stdout.strip().splitlines() == ["cart: 27.0", "no tax: 9.0"], "output changed: " + r.stdout)
ok()
