import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

m = load("report.py")
need(m.average([]) == 0.0, "average([]) should be 0.0")
need(m.average([1, 2]) == 1.5, "average([1, 2]) should be 1.5")
r = python("report.py")
need(r.returncode == 0, "report.py crashed: " + r.stderr[-300:])
need("blue: 0.0" in r.stdout and "red: 6.0" in r.stdout, "report output wrong: " + r.stdout)
ok()
