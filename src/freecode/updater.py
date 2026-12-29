"""Auto-update (`freecode update`, `/update`): pull the newest FreeCode into a git-clone install, safely.

pip / pipx installs (plan 19) are updated from PyPI instead: `pipx upgrade freecode-agent` or
`python -m pip install --upgrade freecode-agent`, after asking; the daily check reads the newest version on PyPI.

Refuses when tracked files have local changes, shows the new CHANGELOG entries and asks first, fast-forwards
only, reinstalls the requirements in the install's venv, runs the quick self-check (tests/test_tools.py) and
rolls back (`git reset --keep <old>`) if it fails. Uses the user's own git credentials (works with the private
repo). A background check (at most once a day, setting `update_check`) announces newer versions at start-up.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request
import sys
import time
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from .config import HOME_DIR, INSTALL_DIR, IS_WINDOWS, log

STATE_FILE = HOME_DIR / "update_state.json"
CHECK_EVERY = 24 * 3600
VERSION_FILE = "src/freecode/__init__.py"
PYPI_NAME = "freecode-agent"
PYPI_URL = f"https://pypi.org/pypi/{PYPI_NAME}/json"
# never let git stop and ask for a password in the background (GitHub's credential manager included)
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "LC_ALL": "C"}


def parse_version(text: Optional[str]) -> Tuple[int, ...]:
    """'v1.4.0' / '1.4' / '1.5.0-rc1' -> (1, 4, 0) / (1, 4, 0) / (1, 5, 0); unparsable -> ()."""
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", text or "")
    if not m:
        return ()
    parts = [int(p) for p in m.group(1).split(".")][:3]
    return tuple(parts + [0] * (3 - len(parts)))


def is_newer(candidate: Optional[str], current: Optional[str]) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return bool(a) and a > b


def git(root: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    env = dict(os.environ, **GIT_ENV)
    return subprocess.run(["git", *args], cwd=str(root), env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


def _ok(root: Path, *args: str, timeout: int = 60) -> Optional[str]:
    """stdout of a git command, or None if it failed (or git is missing)."""
    try:
        p = git(root, *args, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def is_git_install(root: Path) -> bool:
    return (root / ".git").exists() and _ok(root, "rev-parse", "--is-inside-work-tree") == "true"


def local_changes(root: Path) -> List[str]:
    """Tracked files changed locally (untracked files like .venv/ or notes don't block an update)."""
    try:
        out = git(root, "status", "--porcelain", "--untracked-files=no").stdout  # not stripped: " M file"
    except (OSError, subprocess.SubprocessError):
        return []
    return [line[3:] for line in out.splitlines() if line.strip()]


def upstream(root: Path) -> str:
    return _ok(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}") or "origin/main"


def version_in(text: str) -> Optional[str]:
    m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", text or "")
    return m.group(1) if m else None


def local_version(root: Path) -> Optional[str]:
    try:
        return version_in((root / VERSION_FILE).read_text(encoding="utf-8"))
    except OSError:
        return None


def remote_version(root: Path, ref: str) -> Optional[str]:
    """Newest version on the remote: the branch `git pull` would bring, or a newer `v*` tag."""
    best = version_in(_ok(root, "show", f"{ref}:{VERSION_FILE}") or "")
    for tag in (_ok(root, "tag", "--list", "v*") or "").split():
        if is_newer(tag, best) and parse_version(tag)[0] < 100:
            best = tag.lstrip("v")
    return best


def fetch(root: Path, timeout: int = 60) -> Optional[str]:
    """git fetch (with tags). Returns an error message, or None when it worked."""
    try:
        p = git(root, "fetch", "--quiet", "--tags", timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return f"git fetch failed: {type(e).__name__}: {e}"
    if p.returncode != 0:
        return "git fetch failed: " + ((p.stderr or p.stdout).strip().splitlines() or ["unknown error"])[-1]
    return None


def changelog_since(text: str, current: Optional[str]) -> str:
    """CHANGELOG sections (`## [x.y.z] ...`) newer than `current`, newest first."""
    out: List[str] = []
    keep = False
    for line in (text or "").splitlines():
        m = re.match(r"##\s*\[([^\]]+)\]", line)
        if m:
            keep = is_newer(m.group(1), current)
        if keep:
            out.append(line)
    return "\n".join(out).strip()


def venv_python(root: Path) -> Optional[Path]:
    exe = root / ".venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
    return exe if exe.is_file() else None


def self_check(root: Path, python: str) -> Tuple[bool, str]:
    """The quick self-check: tests/test_tools.py with the install's Python."""
    test = root / "tests" / "test_tools.py"
    if not test.is_file():
        return True, "no tests/test_tools.py - self-check skipped"
    env = dict(os.environ, PYTHONUTF8="1")
    try:
        p = subprocess.run([python, str(test)], cwd=str(root), env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                           errors="replace", timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"{type(e).__name__}: {e}"
    return p.returncode == 0, "\n".join(p.stdout.strip().splitlines()[-15:])


# ----------------------------------------------------------------------------- pip / pipx installs

def install_kind(root: Path = INSTALL_DIR) -> str:
    """"git" (a clone, updated with git) | "pipx" | "pip" (installed from PyPI / a wheel) | "copy" (an unpacked zip)."""
    if is_git_install(root):
        return "git"
    here = Path(__file__).resolve()
    if any(p in ("site-packages", "dist-packages") for p in here.parts) and not (root / "src" / "freecode").is_dir():
        prefix = Path(sys.prefix).resolve().parts
        return "pipx" if "pipx" in prefix else "pip"  # pipx venvs live in .../pipx/venvs/<name>
    return "copy"


def pypi_version(timeout: float = 10.0) -> Optional[str]:
    """The newest FreeCode on PyPI, or None (offline, or not published yet)."""
    try:
        req = urllib.request.Request(PYPI_URL, headers={"User-Agent": "freecode-agent", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return str(json.loads(r.read().decode("utf-8")).get("info", {}).get("version") or "") or None
    except Exception as e:  # network, 404 before the first release, bad JSON
        log(f"update check (PyPI): {type(e).__name__}: {e}")
        return None


def upgrade_command(kind: str) -> List[str]:
    if kind == "pipx":
        pipx = shutil.which("pipx")
        return [pipx, "upgrade", PYPI_NAME] if pipx else [sys.executable, "-m", "pipx", "upgrade", PYPI_NAME]
    return [sys.executable, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", PYPI_NAME]


def run_package_update(kind: str, current: Optional[str], ask: Callable[[str], bool], say: Callable[[str], None],
                       latest: Callable[[], Optional[str]] = pypi_version,
                       runner: Callable[..., Any] = subprocess.run) -> int:
    """Update a pip / pipx install from PyPI. Returns 0 (updated, up to date or declined) or 1 (failed)."""
    new = latest()
    if not new:
        say(f"Can't reach PyPI (or {PYPI_NAME} is not published yet), so there is nothing to update from.")
        return 1
    if not is_newer(new, current):
        say(f"FreeCode {current} is up to date.")
        return 0
    cmd = upgrade_command(kind)
    say(f"FreeCode {new} is available (you have {current}). What's new: "
        "https://github.com/hazemazizi/freecode-agent/blob/main/CHANGELOG.md")
    if not ask(f"Update now? (runs: {' '.join(Path(cmd[0]).name if i == 0 else c for i, c in enumerate(cmd))})"):
        say("Not updated.")
        return 0
    try:
        p = runner(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                   errors="replace", timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        say(f"Not updated: {type(e).__name__}: {e}")
        return 1
    if p.returncode != 0:
        say("Not updated: " + ((p.stdout or "").strip().splitlines() or ["the upgrade command failed"])[-1])
        return 1
    state = _load_state()
    state.update({"last_check": time.time(), "latest": new})
    _save_state(state)
    say(f"Updated to FreeCode {new}. Restart FreeCode to use it.")
    return 0


# ----------------------------------------------------------------------------- daily background check

def _load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(state: dict) -> None:
    try:
        STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


def check_for_update(root: Path = INSTALL_DIR, current: Optional[str] = None, force: bool = False) -> Optional[str]:
    """A newer version than `current` on the remote (fetches at most once a day), or None."""
    current = current or local_version(root)
    state = _load_state()
    if not force and time.time() - float(state.get("last_check") or 0) < CHECK_EVERY:
        latest = state.get("latest")
        return latest if is_newer(latest, current) else None
    if not is_git_install(root):
        if install_kind(root) not in ("pip", "pipx"):
            return None
        state["last_check"] = time.time()
        state["latest"] = pypi_version(timeout=10) or state.get("latest")
        _save_state(state)
        return state["latest"] if is_newer(state["latest"], current) else None
    err = fetch(root, timeout=30)
    state["last_check"] = time.time()
    if err:
        log(f"update check: {err}")
        _save_state(state)
        return None
    state["latest"] = remote_version(root, upstream(root))
    _save_state(state)
    return state["latest"] if is_newer(state["latest"], current) else None


# ----------------------------------------------------------------------------- freecode update

def run_update(root: Path, ask: Callable[[str], bool], say: Callable[[str], None],
               check: Callable[[Path, str], Tuple[bool, str]] = self_check,
               reinstall: bool = True, kind: Optional[str] = None) -> int:
    """Update a git-clone install (or a pip / pipx install from PyPI). Returns 0 (updated or already up to date /
    declined) or 1 (refused/failed)."""
    kind = kind or install_kind(root)
    if kind in ("pip", "pipx"):
        from . import __version__
        return run_package_update(kind, __version__, ask, say)
    if not is_git_install(root):
        say(f"{root} is not a git clone, so FreeCode can't update itself. Download the new version from GitHub "
            f"and run the installer again, or install it with `pipx install {PYPI_NAME}` to update with one command.")
        return 1
    changed = local_changes(root)
    if changed:
        say("Not updating: these files have local changes - commit, stash or undo them first "
            "(`git stash`, then `freecode update`, then `git stash pop`):\n  " + "\n  ".join(changed[:20]))
        return 1
    err = fetch(root)
    if err:
        say(err + " (check your internet connection and that git can reach GitHub with your credentials)")
        return 1
    up = upstream(root)
    behind = _ok(root, "rev-list", "--count", f"HEAD..{up}")
    current = local_version(root)
    if behind is None:
        say(f"Can't compare with {up} - is this branch tracking the GitHub repository?")
        return 1
    if behind == "0":
        say(f"FreeCode {current} is up to date.")
        return 0
    new = remote_version(root, up) or "?"
    notes = changelog_since(_ok(root, "show", f"{up}:CHANGELOG.md") or "", current)
    say(f"FreeCode {new} is available (you have {current}, {behind} new commit{'s' if behind != '1' else ''})."
        + (f"\n\n{notes}\n" if notes else ""))
    if not ask("Update now?"):
        say("Not updated.")
        return 0
    old = _ok(root, "rev-parse", "HEAD")
    p = git(root, "merge", "--ff-only", up, timeout=120)
    if p.returncode != 0:
        detail = ((p.stderr or p.stdout).strip().splitlines() or [""])[-1]
        say("Not updated: your copy has commits that aren't on GitHub, so it can't fast-forward"
            + (f" ({detail})" if detail else "") + ". Push or reset them first.")
        return 1
    py = venv_python(root)
    if reinstall and py:
        say("Reinstalling requirements in .venv ...")
        r = subprocess.run([str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r",
                            str(root / "requirements.txt")], cwd=str(root), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        if r.returncode != 0:
            say("warning: pip install failed - " + (r.stdout.strip().splitlines() or ["?"])[-1])
    say("Running the quick self-check ...")
    passed, output = check(root, str(py or sys.executable))
    if not passed:
        back = git(root, "reset", "--keep", old or "HEAD@{1}")
        say("The self-check failed after updating, so FreeCode went back to " + (current or "the old version")
            + (" (rollback done)." if back.returncode == 0 else f" - rollback FAILED: {back.stderr.strip()}")
            + "\nSelf-check output:\n" + output)
        return 1
    state = _load_state()
    state.update({"last_check": time.time(), "latest": new})
    _save_state(state)
    say(f"Updated to FreeCode {local_version(root)}. Restart FreeCode to use it.")
    return 0
