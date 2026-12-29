import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

original = (Path(__file__).parent / "start" / "title.js").read_text(encoding="utf-8")
need(read("title.js") == original, "title.js must not be changed")
read("title.test.js")
r = node("--test", "title.test.js")
need(r.returncode == 0, "the tests should pass on the real titleCase: " + (r.stdout + r.stderr)[-500:])
need("# tests 0" not in r.stdout, "no tests were found")
mutants = {
    "no lower-casing": original.replace("w.slice(1).toLowerCase()", "w.slice(1)"),
    "no trim/space handling": original.replace(".trim()\n", "\n").replace("/\\s+/", '" "').replace(".filter(Boolean)", ""),
    "no capitalising": original.replace("w[0].toUpperCase()", "w[0]"),
}
for what, src in mutants.items():
    need(src != original, f"internal: mutant '{what}' did not apply")
    (WORK / "title.js").write_text(src, encoding="utf-8")
    r = node("--test", "title.test.js")
    need(r.returncode != 0, f"the tests do not catch a broken titleCase ({what})")
(WORK / "title.js").write_text(original, encoding="utf-8")
ok()
