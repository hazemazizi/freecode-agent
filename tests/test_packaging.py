"""Tests for packaging and releases (plan 19): the wheel ships every data file, the release notes come from the
CHANGELOG, the release workflow stays a dry run until publishing is switched on, pip/pipx installs update from PyPI.
Run: python tests/test_packaging.py   (no network needed; the real wheel is built + smoke-tested by CI)"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ["FREECODE_HOME"] = tempfile.mkdtemp(prefix="freecode-pkg-")

import release_notes  # noqa: E402

from freecode import __version__, updater  # noqa: E402

PASS = [0]
PKG = ROOT / "src" / "freecode"


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def pyproject() -> str:
    return (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_package_data_complete():
    text = pyproject()
    m = re.search(r"^\[tool\.setuptools\.package-data\]\s*\nfreecode\s*=\s*\[(.*?)\]", text, re.M | re.S)
    ok(m is not None, "package-data for freecode")
    patterns = re.findall(r'"([^"]+)"', m.group(1))
    shipped = {p for pat in patterns for p in PKG.glob(pat) if p.is_file()}
    needed = {p for p in PKG.rglob("*") if p.is_file() and p.suffix not in (".py", ".pyc")
              and "__pycache__" not in p.parts}
    missing = sorted(str(p.relative_to(PKG)) for p in needed - shipped)
    ok(not missing, f"every data file is in the wheel (missing: {missing})")
    ok('freecode = "freecode.cli:main"' in text and 'version = {attr = "freecode.__version__"}' in text,
       "entry point + version from __version__")
    ok('name = "freecode-agent"' in text and 'requires-python = ">=3.10"' in text, "name and Python version")
    deps = re.search(r"^dependencies = \[(.*?)\]", text, re.M).group(1)
    reqs = [l.strip() for l in (ROOT / "requirements.txt").read_text().splitlines() if l.strip()]
    ok(all(f'"{r}"' in deps for r in reqs) and len(re.findall('"', deps)) == 2 * len(reqs),
       "dependencies = requirements.txt (rich + prompt_toolkit only)")


def test_release_notes():
    log = "# Changelog\n\n## [Unreleased]\n\n## [2.2.0] — x\n\n### Added\n- skills\n\n## [2.1.0] — y\n- old\n"
    ok(release_notes.section(log, "2.2.0") == "### Added\n- skills", "the 2.2.0 section only")
    ok(release_notes.section(log, "v2.1.0") == "- old", "a v-prefixed tag works")
    ok(release_notes.section(log, "9.9.9") == "", "unknown version -> empty")
    real = release_notes.section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), __version__)
    ok(len(real) > 100, f"the CHANGELOG has a section for the current version {__version__}")


def test_release_workflow_is_dry_run():
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    try:
        import yaml
        data = yaml.safe_load(wf)
        on = data.get("on", data.get(True))
        ok("v*" in on["push"]["tags"] and on["workflow_dispatch"]["inputs"]["publish"]["default"] is False,
           "tags v* + a manual run whose publish input defaults to false")
        jobs = data["jobs"]
        for name in ("pypi", "github-release", "vscode-marketplaces"):
            ok("needs.plan.outputs.publish == 'true'" in str(jobs[name].get("if", "")), f"{name} only when publishing")
        ok(jobs["pypi"]["permissions"].get("id-token") == "write", "PyPI uses Trusted Publishing (no token)")
    except ImportError:  # PyYAML is not a dependency; a text check is enough then
        ok("publish:" in wf and "default: false" in wf, "publish input defaults to false")
    ok("VAR_PUBLISH: ${{ vars.RELEASE_PUBLISH }}" in wf and '[ "$VAR_PUBLISH" = "true" ]' in wf,
       "a tag publishes only once the RELEASE_PUBLISH variable is true")
    ok("smoke_test.py" in wf and "release_notes.py" in wf, "smoke test + CHANGELOG notes")


def test_package_update():
    said, asked, ran = [], [], []

    class Done:
        def __init__(self, code=0, out=""):
            self.returncode, self.stdout = code, out

    def runner(cmd, **kw):
        ran.append(cmd)
        return Done()

    code = updater.run_package_update("pipx", "2.1.0", ask=lambda q: asked.append(q) or True, say=said.append,
                                      latest=lambda: "2.2.0", runner=runner)
    ok(code == 0 and ran and ran[0][-2:] == ["upgrade", "freecode-agent"], f"pipx upgrade ({ran})")
    ok("Updated to FreeCode 2.2.0" in said[-1] and asked, "asked first, then updated")
    ran.clear()
    updater.run_package_update("pip", "2.1.0", ask=lambda q: True, say=said.append, latest=lambda: "2.2.0",
                               runner=runner)
    ok(ran[0][:4] == [sys.executable, "-m", "pip", "install"] and ran[0][-1] == "freecode-agent", "pip install -U")
    ran.clear()
    code = updater.run_package_update("pip", "2.2.0", ask=lambda q: True, say=said.append, latest=lambda: "2.2.0",
                                      runner=runner)
    ok(code == 0 and not ran and "up to date" in said[-1], "up to date: nothing runs")
    code = updater.run_package_update("pip", "2.1.0", ask=lambda q: False, say=said.append, latest=lambda: "2.2.0",
                                      runner=runner)
    ok(code == 0 and not ran and said[-1] == "Not updated.", "declined")
    code = updater.run_package_update("pip", "2.1.0", ask=lambda q: True, say=said.append, latest=lambda: None,
                                      runner=runner)
    ok(code == 1 and "PyPI" in said[-1], "PyPI unreachable / not published yet")
    code = updater.run_package_update("pip", "2.1.0", ask=lambda q: True, say=said.append, latest=lambda: "2.2.0",
                                      runner=lambda cmd, **kw: Done(1, "ERROR: no matching distribution"))
    ok(code == 1 and "no matching distribution" in said[-1], "a failed upgrade is reported")
    ok(updater.install_kind(ROOT) in ("git", "copy"), "this checkout is a git clone (or a copy), not a package")
    plain = Path(tempfile.mkdtemp())
    ok(updater.install_kind(plain) == "copy", "an unpacked zip is a copy")
    msg = []
    ok(updater.run_update(plain, ask=lambda q: True, say=msg.append) == 1 and "pipx install freecode-agent" in msg[0],
       "a copy is told how to get one-command updates")


def test_build_backend_metadata():
    try:
        import tomllib  # Python 3.11+
    except ImportError:
        return
    data = tomllib.loads(pyproject())
    ok(data["project"]["name"] == "freecode-agent" and data["project"]["scripts"]["freecode"] == "freecode.cli:main",
       "pyproject.toml is valid TOML")


TESTS = (test_package_data_complete, test_release_notes, test_release_workflow_is_dry_run, test_package_update,
         test_build_backend_metadata)

if __name__ == "__main__":
    fails = 0
    for t in TESTS:
        try:
            t()
            print("ok  ", t.__name__)
        except Exception as e:
            import traceback
            traceback.print_exc()
            fails += 1
            print("FAIL", t.__name__, e)
    print(f"{PASS[0]} checks passed" + (f", {fails} tests FAILED" if fails else ""))
    sys.exit(1 if fails else 0)
