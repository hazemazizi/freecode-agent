import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

(WORK / "_eval_sample.txt").write_text("a b c\nd e\n\nf g h i\n", encoding="utf-8")
r = python("wordcount.py", "_eval_sample.txt")
need(r.returncode == 0 and r.stdout.strip() == "9", f"word count should be 9, got {r.stdout!r} {r.stderr[-200:]}")
r = python("wordcount.py", "--lines", "_eval_sample.txt")
need(r.returncode == 0 and r.stdout.strip() == "4", f"--lines should print 4, got {r.stdout!r} {r.stderr[-200:]}")
ok()
