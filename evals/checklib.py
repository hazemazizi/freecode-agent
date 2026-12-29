"""Helpers for the eval tasks' check.py files. A check runs as `python check.py <workdir> <output.txt>` with the
work folder as current directory; exit 0 = pass, 1 = fail, 3 = skipped (a needed tool such as node is missing)."""
from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

WORK = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd()
OUTPUT = Path(sys.argv[2]) if len(sys.argv) > 2 else None


def fail(msg: str) -> None:
    print("FAIL:", msg)
    sys.exit(1)


def ok(msg: str = "all checks passed") -> None:
    print("PASS:", msg)
    sys.exit(0)


def need(cond: object, msg: str) -> None:
    if not cond:
        fail(msg)


def read(rel: str) -> str:
    p = WORK / rel
    if not p.is_file():
        fail(f"{rel} is missing")
    return p.read_text(encoding="utf-8", errors="replace")


def output() -> str:
    """What FreeCode printed (its final answer is in here)."""
    return OUTPUT.read_text(encoding="utf-8", errors="replace") if OUTPUT and OUTPUT.is_file() else ""


def load(rel: str, name: Optional[str] = None):
    """Import a Python file from the work folder (registered under its name, so the task's own imports of it
    get the same module)."""
    path = WORK / rel
    if not path.is_file():
        fail(f"{rel} is missing")
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name or path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as e:  # noqa: BLE001 - any error in the candidate's code is a failed check
        fail(f"importing {rel} failed: {type(e).__name__}: {e}")
    return mod


def run(cmd: List[str], timeout: int = 60, stdin: str = "") -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, cwd=str(WORK), input=stdin, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        fail(f"timed out: {' '.join(cmd)}")
    raise AssertionError  # unreachable


def python(*args: str, **kw) -> subprocess.CompletedProcess:
    return run([sys.executable, *args], **kw)


def node(*args: str, **kw) -> subprocess.CompletedProcess:
    exe = shutil.which("node")
    if not exe:
        print("SKIP: node is not installed")
        sys.exit(3)
    return run([exe, *args], **kw)


def keywords(text: str, groups: List[List[str]]) -> List[str]:
    """Return the keyword groups (shown as 'a|b') with no match in text (case-insensitive)."""
    low = text.lower()
    return ["|".join(g) for g in groups if not any(re.search(k, low) for k in g)]
