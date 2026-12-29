import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

import re
for f in ("lib/users.js", "lib/greet.js", "app.js"):
    need(not re.search(r"\bgetUser\b", read(f)), f"{f} still uses getUser")
r = node("app.js")
need(r.returncode == 0, "app.js fails: " + r.stderr[-300:])
need(r.stdout.strip().splitlines() == ["Hello, Ana!", "Hello, stranger!", "Bo"], "output changed: " + r.stdout)
r = node("-e", "console.log(typeof require('./lib/users').findUser)")
need(r.stdout.strip() == "function", "lib/users.js should export findUser")
ok()
