"""Tests for auto-update (updater.py): version comparison, "local changes" refusal, update, rollback, daily check.
Uses temporary git repositories (a bare "GitHub" remote + a clone as the install). Run: python tests/test_update.py"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-update-")
os.environ["FREECODE_HOME"] = TMP_HOME  # before importing freecode (paths are computed at import)

from freecode import updater  # noqa: E402

PASS = [0]
GIT_ID = ["-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
          "-c", "init.defaultBranch=main", "-c", "core.autocrlf=false"]


def ok(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def run_git(cwd: Path, *args: str) -> str:
    p = subprocess.run(["git", *GIT_ID, *args], cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stdout}")
    return p.stdout.strip()


CHANGELOG = "# Changelog\n\n## [Unreleased]\n\n{new}## [1.4.0] - old\n- old stuff\n"


def write_release(repo: Path, version: str, notes: str = "") -> None:
    (repo / "src" / "freecode").mkdir(parents=True, exist_ok=True)
    (repo / updater.VERSION_FILE).write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(CHANGELOG.format(new=notes), encoding="utf-8")
    (repo / "requirements.txt").write_text("", encoding="utf-8")


def make_repos(td: Path):
    """origin.git (the GitHub repo) at 1.4.0, an install cloned from it, and a dev clone that pushes 1.5.0."""
    dev = td / "dev"
    dev.mkdir()
    run_git(dev, "init", "-q")
    write_release(dev, "1.4.0")
    run_git(dev, "add", "-A")
    run_git(dev, "commit", "-q", "-m", "1.4.0")
    run_git(td, "clone", "-q", "--bare", str(dev), "origin.git")
    run_git(dev, "remote", "add", "origin", str(td / "origin.git"))
    run_git(dev, "fetch", "-q", "origin")
    run_git(dev, "branch", "-q", "--set-upstream-to=origin/main")
    run_git(td, "clone", "-q", str(td / "origin.git"), "install")
    return dev, td / "install"


def push_release(dev: Path, version: str) -> None:
    write_release(dev, version, f"## [{version}] - new\n- shiny feature\n\n")
    run_git(dev, "commit", "-q", "-am", version)
    run_git(dev, "push", "-q", "origin", "main")


def collect():
    said = []
    return said, said.append


def test_versions():
    ok(updater.parse_version("v1.4.0") == (1, 4, 0), "v prefix")
    ok(updater.parse_version("1.5") == (1, 5, 0), "short version padded")
    ok(updater.parse_version("1.5.0-rc1") == (1, 5, 0), "suffix ignored")
    ok(updater.parse_version("main") == (), "not a version")
    ok(updater.is_newer("1.10.0", "1.9.3"), "1.10 > 1.9 (numeric, not text)")
    ok(updater.is_newer("v2.0.0", "1.99.99"), "major wins")
    ok(not updater.is_newer("1.4.0", "1.4.0"), "same version is not newer")
    ok(not updater.is_newer("1.3.9", "1.4.0"), "older is not newer")
    ok(not updater.is_newer(None, "1.4.0") and not updater.is_newer("junk", "1.4.0"), "missing/junk is not newer")
    ok(updater.version_in('x = 1\n__version__ = "1.5.0"\n') == "1.5.0", "version read from __init__.py")
    text = CHANGELOG.format(new="## [1.6.0] - a\n- six\n\n## [1.5.0] - b\n- five\n\n")
    notes = updater.changelog_since(text, "1.4.0")
    ok("1.6.0" in notes and "- five" in notes and "old stuff" not in notes and "Unreleased" not in notes,
       "changelog: only the newer releases")
    ok(updater.changelog_since(text, "1.6.0") == "", "nothing newer -> empty")


def test_not_a_clone(td: Path):
    plain = td / "plain"
    plain.mkdir()
    said, say = collect()
    ok(updater.run_update(plain, ask=lambda q: True, say=say) == 1, "not a git clone -> refused")
    ok("not a git clone" in said[0], "tells the user to reinstall")
    ok(updater.self_check(plain, sys.executable)[0], "self-check without tests/test_tools.py is skipped")
    (plain / "tests").mkdir()
    (plain / "tests" / "test_tools.py").write_text("import sys\nprint('boom')\nsys.exit(1)\n")
    passed, out = updater.self_check(plain, sys.executable)
    ok(not passed and "boom" in out, "failing self-check reports its output")


def test_up_to_date_and_refusal(td: Path):
    dev, inst = make_repos(td)
    said, say = collect()
    ok(updater.run_update(inst, ask=lambda q: True, say=say, check=lambda r, p: (True, "")) == 0, "up to date -> 0")
    ok("up to date" in said[-1], "says it is up to date")
    push_release(dev, "1.5.0")
    (inst / "CHANGELOG.md").write_text("my edit\n", encoding="utf-8")
    (inst / "notes.txt").write_text("untracked files don't matter\n", encoding="utf-8")
    said, say = collect()
    asked = []
    code = updater.run_update(inst, ask=lambda q: asked.append(q) or True, say=say)
    ok(code == 1 and not asked, "local changes -> refused without asking")
    ok("local changes" in said[0] and "CHANGELOG.md" in said[0] and "notes.txt" not in said[0],
       "names the changed tracked file")
    ok(updater.local_version(inst) == "1.4.0", "nothing pulled")
    run_git(inst, "checkout", "-q", "--", "CHANGELOG.md")
    return dev, inst


def test_update_and_decline(dev: Path, inst: Path):
    said, say = collect()
    ok(updater.run_update(inst, ask=lambda q: False, say=say) == 0, "declined -> 0")
    ok("1.5.0 is available" in said[0] and "shiny feature" in said[0], "shows the new version + CHANGELOG entries")
    ok(updater.local_version(inst) == "1.4.0", "declined -> not updated")
    checked = []
    said, say = collect()
    code = updater.run_update(inst, ask=lambda q: True, say=say,
                              check=lambda r, p: (checked.append(p) or True, "130 checks passed"))
    ok(code == 0 and checked, "update ran the self-check")
    ok(updater.local_version(inst) == "1.5.0", "fast-forwarded to 1.5.0")
    ok("Updated to FreeCode 1.5.0" in said[-1], "tells the user to restart")


def test_rollback(dev: Path, inst: Path):
    push_release(dev, "1.6.0")
    old = run_git(inst, "rev-parse", "HEAD")
    said, say = collect()
    code = updater.run_update(inst, ask=lambda q: True, say=say, check=lambda r, p: (False, "FAIL test_edit"))
    ok(code == 1, "failing self-check -> 1")
    ok(run_git(inst, "rev-parse", "HEAD") == old and updater.local_version(inst) == "1.5.0", "rolled back")
    ok("rollback done" in said[-1] and "FAIL test_edit" in said[-1], "explains why, with the check output")
    ok(not updater.local_changes(inst), "work tree clean after the rollback")


def test_diverged(dev: Path, inst: Path):
    (inst / "mine.txt").write_text("x\n", encoding="utf-8")
    run_git(inst, "add", "mine.txt")
    run_git(inst, "commit", "-q", "-m", "local commit")
    said, say = collect()
    code = updater.run_update(inst, ask=lambda q: True, say=say, check=lambda r, p: (True, ""))
    ok(code == 1 and "can't fast-forward" in said[-1], "local commits -> no merge, clear message")
    run_git(inst, "reset", "-q", "--hard", "HEAD~1")


def test_daily_check(dev: Path, inst: Path):
    updater.STATE_FILE.unlink(missing_ok=True)
    ok(updater.check_for_update(inst, "1.5.0") == "1.6.0", "check finds 1.6.0")
    ok(updater.STATE_FILE.is_file(), "check time saved")
    push_release(dev, "1.7.0")
    ok(updater.check_for_update(inst, "1.5.0") == "1.6.0", "within a day: no new fetch, cached answer")
    ok(updater.check_for_update(inst, "1.6.0") is None, "cached answer not newer -> nothing")
    ok(updater.check_for_update(inst, "1.5.0", force=True) == "1.7.0", "forced check fetches again")
    run_git(dev, "tag", "v1.8.0")
    run_git(dev, "push", "-q", "origin", "v1.8.0")
    ok(updater.check_for_update(inst, "1.5.0", force=True) == "1.8.0", "a newer version tag counts too")
    ok(updater.check_for_update(td_plain(), "1.5.0", force=True) is None, "not a clone -> None")


def td_plain() -> Path:
    return Path(tempfile.mkdtemp(prefix="freecode-plain-"))


if __name__ == "__main__":
    if not shutil.which("git"):
        print("git not found - skipped")
        sys.exit(0)
    fails = 0
    td = Path(tempfile.mkdtemp(prefix="freecode-upd-"))
    state = {}

    def step(fn, *a):
        global fails
        try:
            r = fn(*a)
            print("ok  ", fn.__name__)
            return r
        except Exception as e:
            import traceback
            traceback.print_exc()
            fails += 1
            print("FAIL", fn.__name__, e)

    step(test_versions)
    step(test_not_a_clone, td)
    repos = step(test_up_to_date_and_refusal, td)
    if repos:
        for t in (test_update_and_decline, test_rollback, test_diverged, test_daily_check):
            step(t, *repos)
    shutil.rmtree(td, ignore_errors=True)
    shutil.rmtree(TMP_HOME, ignore_errors=True)
    print(f"{PASS[0]} checks passed" + (f", {fails} tests FAILED" if fails else ""))
    sys.exit(1 if fails else 0)
