import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

original = (Path(__file__).parent / "start" / "slugify.py").read_text(encoding="utf-8")
need(read("slugify.py") == original, "slugify.py must not be changed")
read("test_slugify.py")
r = python("-m", "unittest", "test_slugify")
need(r.returncode == 0, "the tests should pass on the real slugify: " + r.stderr[-400:])
need("Ran 0 tests" not in r.stderr, "no tests were found")
# the tests must catch broken versions
mutants = {
    "no lower-casing": original.replace("text = text.lower()", "pass"),
    "no strip": original.replace('return text.strip("-")', "return text"),
    "keeps punctuation": original.replace('r"[^a-z0-9]+"', 'r"\\s+"'),
}
for what, src in mutants.items():
    (WORK / "slugify.py").write_text(src, encoding="utf-8")
    r = python("-m", "unittest", "test_slugify")
    need(r.returncode != 0, f"the tests do not catch a broken slugify ({what})")
(WORK / "slugify.py").write_text(original, encoding="utf-8")
ok()
