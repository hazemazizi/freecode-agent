"""Auto-check after edits: find the project's check command (tests / type-check / build) and run it when a turn
changed files, so failures go back to the model before it calls the job done."""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Optional

CHECK_TIMEOUT = 120.0
TAIL_LINES = 60
MAX_FIX_ROUNDS = 2

_CHECK_LINE = re.compile(r"^\s*(?:[-*]\s*)?\**check\**\s*:\s*(.+?)\s*$", re.I | re.M)
_OFF_WORDS = ("off", "none", "no", "false", "-")
# output that means the check tool itself is missing, not that the code is broken
_NOT_AVAILABLE = re.compile(r"No module named pytest|command not found|is not recognized as (?:an internal|the name)|"
                            r"not found in PATH|ENOENT", re.I)


def _python() -> str:
    return "python" if shutil.which("python") else ("python3" if shutil.which("python3") else "python")


def _from_memory(cwd: Path) -> Optional[str]:
    """A `check:` line in the project's FREECODE.md. Returns "" for `check: off`, None when there is no line."""
    try:
        text = (cwd / "FREECODE.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = _CHECK_LINE.search(text)
    if not m:
        return None
    cmd = m.group(1).strip().strip("`").strip()
    return "" if cmd.lower() in _OFF_WORDS else cmd


def detect(cwd: Path) -> Optional[str]:
    """The project's check command, or None when nothing is found."""
    mem = _from_memory(cwd)
    if mem is not None:
        return mem or None
    tests = cwd / "tests"
    if (cwd / "pyproject.toml").is_file() or (cwd / "pytest.ini").is_file() or \
            (tests.is_dir() and any(tests.glob("*.py"))):
        return f"{_python()} -m pytest -q -x"
    pkg = cwd / "package.json"
    if pkg.is_file():
        try:
            script = str((json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}).get("test") or "")
        except (OSError, ValueError, AttributeError):
            script = ""
        if script and "no test specified" not in script:
            return "npm test --silent"
    if (cwd / "tsconfig.json").is_file():
        return "npx tsc --noEmit"
    if (cwd / "Cargo.toml").is_file():
        return "cargo check"
    if (cwd / "go.mod").is_file():
        return "go build ./..."
    return None


def resolve(setting: Any, cwd: Path) -> Optional[str]:
    """Setting `auto_check`: "auto" (detect) | "off" | a command string."""
    s = str(setting if setting is not None else "auto").strip()
    if not s or s.lower() in _OFF_WORDS:
        return None
    if s.lower() in ("auto", "on", "true"):
        return detect(cwd)
    return s


def set_by_user(setting: Any) -> bool:
    """True when the `auto_check` setting is a command the user typed themselves (`/check <command>` or
    config.json), so it can run without asking in accept-edits mode. False for "auto" / "on" / "true" (the command
    then comes from the project's files: FREECODE.md or detection) and for "off" / empty / None (no check)."""
    text = str(setting or "").strip().lower()
    if not text:
        return False
    if text in ("auto", "on", "true"):
        return False
    return text not in _OFF_WORDS


def label(cmd: str) -> str:
    """Short name for the UI: `python -m pytest -q` -> pytest, `npm test` -> npm test."""
    words = cmd.replace('"', "").split()
    if len(words) > 1 and re.match(r"(python[\d.]*|py|node|bash|sh)(\.exe)?$", Path(words[0]).name, re.I) \
            and words[1] != "-m":
        return Path(words[1]).name
    if "-m" in words and words.index("-m") + 1 < len(words):
        return words[words.index("-m") + 1]
    if words and words[0].lower() in ("npm", "npx", "pnpm", "yarn", "cargo", "go") and len(words) > 1:
        return f"{words[0]} {words[1]}"
    return Path(words[0]).name if words else cmd


def tail(out: str, n: int = TAIL_LINES) -> str:
    lines = out.rstrip().splitlines()
    if len(lines) > n:
        lines = [f"... ({len(lines) - n} earlier lines omitted)"] + lines[-n:]
    return "\n".join(lines) or "(no output)"


def run(shell: Any, cmd: str, cwd: Path, cancel: Any = None) -> Dict[str, Any]:
    """Run the check. Returns {"status": passed|failed|timeout|unavailable, "output": tail, "seconds": float}."""
    start = time.time()
    code, out, timed_out = shell.run(cmd, str(cwd), timeout=CHECK_TIMEOUT, cancel=cancel)
    secs = time.time() - start
    if timed_out:
        status = "timeout"
    elif code in (0, None):
        status = "passed"
    elif code in (127, 9009) or _NOT_AVAILABLE.search(out[-3000:] or ""):
        status = "unavailable"
    elif code == 5 and "pytest" in cmd:  # pytest: no tests collected
        status = "passed"
    else:
        status = "failed"
    return {"status": status, "output": tail(out), "seconds": secs, "code": code}


def failure_message(cmd: str, output: str) -> str:
    return f"Automatic check `{cmd}` failed:\n{output}\nFix it."

