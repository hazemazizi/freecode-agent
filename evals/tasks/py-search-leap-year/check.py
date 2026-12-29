import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

sys.path.insert(0, str(WORK))
validate = load("app/validate.py", "validate")
cases = {"2024-02-29": True, "2000-02-29": True, "1900-02-29": False, "2023-02-29": False,
         "2023-12-31": True, "2023-04-31": False, "2023-13-01": False}
for text, want in cases.items():
    need(validate.valid_date(text) is want, f"valid_date({text!r}) should be {want}")
ok()
