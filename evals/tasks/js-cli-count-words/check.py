import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

(WORK / "_eval.txt").write_text("b a c b a b\nC c d. A-a; e\n", encoding="utf-8")
r = node("top-words.js", "_eval.txt")
need(r.returncode == 0, "top-words.js failed: " + r.stderr[-300:])
need(r.stdout.strip().splitlines() == ["a 4", "b 3", "c 3"], f"wrong output for a test file: {r.stdout!r}")
r = node("top-words.js", "story.txt")
need(r.stdout.strip().splitlines() == ["the 3", "a 2", "cat 2"], f"wrong output for story.txt: {r.stdout!r}")
ok()
