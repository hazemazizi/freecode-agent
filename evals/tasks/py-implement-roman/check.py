import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

m = load("roman.py")
for s, want in {"I": 1, "IV": 4, "IX": 9, "XIV": 14, "XL": 40, "XC": 90, "CD": 400, "CM": 900,
                "MCMXCIV": 1994, "MMXXVI": 2026, "LVIII": 58, "MMMCMXCIX": 3999}.items():
    try:
        got = m.roman_to_int(s)
    except Exception as e:  # noqa: BLE001
        fail(f"roman_to_int({s!r}) raised {type(e).__name__}")
    need(got == want, f"roman_to_int({s!r}) = {got!r}, expected {want}")
ok()
