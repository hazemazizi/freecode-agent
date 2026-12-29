import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

original = (Path(__file__).parent / "start" / "mystery.py").read_text(encoding="utf-8")
need(read("mystery.py") == original, "mystery.py must not be changed")
missing = keywords(output(), [["prime"], ["sieve", "eratosthenes", "multiples"], [r"\bn\b", "up to", "less than", "below"]])
need(not missing, "the explanation misses: " + ", ".join(missing))
ok()
