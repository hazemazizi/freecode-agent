import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

original = (Path(__file__).parent / "start" / "util.js").read_text(encoding="utf-8")
need(read("util.js") == original, "util.js must not be changed")
missing = keywords(output(), [["debounc"], ["last", "latest", "final", "only once", "only after", "stops? "],
                              ["wait", "delay", "pause", "timer", "milliseconds", r"\bms\b"]])
need(not missing, "the explanation misses: " + ", ".join(missing))
ok()
