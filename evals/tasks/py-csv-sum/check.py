import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

(WORK / "_eval.csv").write_text('name,amount,note\na,10.5,"x, y"\nb,2.25,z\nc,-1,\n', encoding="utf-8")
r = python("csv_sum.py", "_eval.csv", "amount")
need(r.returncode == 0 and r.stdout.strip() == "11.75", f"expected 11.75, got {r.stdout!r} {r.stderr[-300:]}")
r = python("csv_sum.py", "sales.csv", "price")
need(r.returncode == 0 and r.stdout.strip() == "19.75", f"expected 19.75, got {r.stdout!r}")
r = python("csv_sum.py", "_eval.csv", "nope")
need(r.returncode == 1, f"a missing column should exit with code 1, got {r.returncode}")
need(r.stderr.strip(), "a missing column should print an error to stderr")
ok()
