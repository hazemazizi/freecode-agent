import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

import inspect
m = load("accounts.py")
need(hasattr(m, "normalize_email"), "normalize_email() is missing")
need(m.normalize_email("  Ana@GoogleMail.com ") == "ana@gmail.com", "normalize_email gives the wrong result")
need(m.normalize_email("x@Example.org") == "x@example.org", "normalize_email gives the wrong result")
for fn in (m.register, m.login):
    src = inspect.getsource(fn)
    need("normalize_email(" in src, f"{fn.__name__}() should call normalize_email()")
    need("googlemail" not in src, f"{fn.__name__}() still has its own copy of the cleaning code")
need(m.register(" Bo@googlemail.com", "pw") == "bo@gmail.com", "register() result changed")
need(m.login("BO@gmail.com ", "pw") and not m.login("bo@gmail.com", "nope"), "login() behaviour changed")
try:
    m.register("bo@gmail.com", "x")
    fail("registering twice should still raise ValueError")
except ValueError:
    pass
ok()
