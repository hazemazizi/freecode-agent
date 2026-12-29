import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

src = (Path(__file__).parent / "start" / "generate.py").read_text(encoding="utf-8")
need(read("generate.py") == src, "generate.py must not be changed")
want = python(str(Path(__file__).parent / "start" / "generate.py")).stdout.split()
need(read("result.txt").split() == want, "result.txt does not match the output of generate.py")
ok()
