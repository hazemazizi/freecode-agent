import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

m = load("models.py")
need(m.User("Ana", 30).greeting() == "Hi Ana!", "a valid user should still work")
m.User("Bo", 0)
m.User("Cy", 150)
for name, age in (("", 3), ("   ", 3), ("Ana", -1), ("Ana", 151), ("Ana", "30"), ("Ana", 2.5)):
    try:
        m.User(name, age)
    except ValueError:
        continue
    fail(f"User({name!r}, {age!r}) should raise ValueError")
ok()
