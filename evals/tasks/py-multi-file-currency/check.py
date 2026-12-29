import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

config = load("config.py", "config")
money = load("money.py", "money")
invoice = load("invoice.py", "invoice")
need(config.SETTINGS.get("currency") == "USD", "SETTINGS['currency'] should default to 'USD'")
for cur, want in (("USD", "$12.50"), ("EUR", "12.50 €"), ("GBP", "£12.50")):
    config.SETTINGS["currency"] = cur
    need(money.format_price(12.5) == want, f"format_price(12.5) with {cur}: {money.format_price(12.5)!r}, expected {want!r}")
config.SETTINGS["currency"] = "EUR"
text = invoice.render([("a", 1.0), ("b", 2.5)])
need("$" not in text, "invoice still shows $ with EUR:\n" + text)
need("3.50 €" in text and "2.50 €" in text, "invoice total/lines not in EUR:\n" + text)
r = python("invoice.py")
need(r.returncode == 0 and "$7.75" in r.stdout, "python invoice.py should still print the USD invoice: " + r.stdout + r.stderr[-300:])
ok()
