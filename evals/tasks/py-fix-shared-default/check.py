import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

m = load("tags.py")
need(m.add_tag("a") == ["a"], "first call should return ['a']")
need(m.add_tag("b") == ["b"], "second call without a list should return ['b']")
mine = ["x"]
res = m.add_tag("y", mine)
need(res == ["x", "y"] and mine == ["x", "y"], "passing a list should still add to that list")
need(m.add_tag("x", ["x"]) == ["x"], "duplicates should not be added")
ok()
