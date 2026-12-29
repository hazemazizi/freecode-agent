"""Tool framework shared by all tools."""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ..config import IS_WINDOWS

IGNORED_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", ".env", "env", "dist", "build", ".next",
    ".nuxt", "target", ".idea", ".mypy_cache", ".pytest_cache", ".gradle", "coverage", ".cache",
    ".turbo", ".parcel-cache", ".svelte-kit", ".angular", ".tox", ".eggs", "site-packages", ".expo",
    "Pods", "DerivedData", ".dart_tool", "bower_components", ".sass-cache", ".terraform", ".ruff_cache",
}

MAX_TOOL_OUTPUT = 30000


class ToolError(Exception):
    """Raised by tools for expected failures; message is sent back to the model."""


@dataclass
class ToolResult:
    output: str
    is_error: bool = False
    summary: str = ""          # one line shown in the UI under the tool call
    display: Any = None        # optional rich renderable (e.g. a diff) to show the user


class Checkpoints:
    """Remembers original file contents so /undo can revert the agent's edits turn by turn."""

    def __init__(self) -> None:
        self.stack: List[Dict[str, Any]] = []

    def begin_turn(self, label: str) -> None:
        if self.stack and not self.stack[-1]["files"]:
            self.stack.pop()
        self.stack.append({"label": label[:80], "files": {}})

    def record(self, path: Path) -> None:
        if not self.stack:
            self.begin_turn("(start)")
        files = self.stack[-1]["files"]
        key = str(path)
        if key in files:
            return
        try:
            files[key] = path.read_bytes() if path.is_file() else None
        except OSError:
            files[key] = None

    def undo(self) -> Tuple[Optional[str], List[str]]:
        while self.stack:
            entry = self.stack.pop()
            if not entry["files"]:
                continue
            restored = []
            for p, data in entry["files"].items():
                path = Path(p)
                try:
                    if data is None:
                        if path.exists():
                            path.unlink()
                            restored.append(f"deleted {p}")
                    else:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(data)
                        restored.append(f"restored {p}")
                except OSError as e:
                    restored.append(f"FAILED {p}: {e}")
            return entry["label"], restored
        return None, []


@dataclass
class ToolContext:
    cwd: Path
    cfg: Dict[str, Any]
    shell: Any = None
    ui: Any = None
    agent: Any = None
    checkpoints: Checkpoints = field(default_factory=Checkpoints)
    known_files: Set[str] = field(default_factory=set)
    file_meta: Dict[str, Tuple[str, str, bool]] = field(default_factory=dict)  # enc, newline, bom
    todos: List[Dict[str, str]] = field(default_factory=list)
    cancel: threading.Event = field(default_factory=threading.Event)


class Tool:
    name: str = ""
    description: str = ""
    parameters: Dict[str, Any] = {"type": "object", "properties": {}}
    category: str = "read"   # read | edit | shell | web | meta

    def schema(self) -> Dict[str, Any]:
        return {"type": "function",
                "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}

    def title(self, args: Dict[str, Any]) -> str:
        return self.name

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:  # pragma: no cover
        raise NotImplementedError

    def preview(self, args: Dict[str, Any], ctx: ToolContext) -> Any:
        """Renderable/str shown when asking the user for permission."""
        return None

    def touches_outside(self, args: Dict[str, Any], ctx: ToolContext) -> bool:
        return False


# ----------------------------------------------------------------------------- helpers

_MSYS_DRIVE = re.compile(r"^/([a-zA-Z])(/|$)")


def resolve_path(ctx: ToolContext, p: Any) -> Path:
    if p is None or str(p).strip() == "":
        raise ToolError("A 'path' argument is required.")
    s = str(p).strip().strip('"').strip("'")
    if IS_WINDOWS:
        m = _MSYS_DRIVE.match(s)
        if m:  # /c/Users/... (Git Bash style) -> C:/Users/...
            s = f"{m.group(1).upper()}:/" + s[m.end():]
    s = os.path.expandvars(os.path.expanduser(s))
    path = Path(s)
    if not path.is_absolute():
        path = ctx.cwd / path
    try:
        return Path(os.path.normpath(str(path)))
    except (OSError, ValueError) as e:
        raise ToolError(f"Invalid path {p!r}: {e}")


def rel(ctx: ToolContext, path: Path) -> str:
    try:
        r = os.path.relpath(str(path), str(ctx.cwd))
        if not r.startswith(".."):
            return r.replace("\\", "/")
    except ValueError:
        pass
    return str(path)


def is_inside(ctx: ToolContext, path: Path) -> bool:
    try:
        path.resolve().relative_to(ctx.cwd.resolve())
        return True
    except (ValueError, OSError):
        return False


def is_binary_bytes(data: bytes) -> bool:
    if not data:
        return False
    sample = data[:8192]
    if b"\x00" in sample:
        return True
    return False


def decode_text(data: bytes) -> Tuple[str, str, bool]:
    """Returns (text, encoding, had_bom)."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace"), "utf-8", True
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16", errors="replace"), "utf-16", True
    try:
        return data.decode("utf-8"), "utf-8", False
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252", False


def read_text_file(ctx: ToolContext, path: Path) -> str:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise ToolError(f"File not found: {rel(ctx, path)}")
    except IsADirectoryError:
        raise ToolError(f"{rel(ctx, path)} is a directory, not a file.")
    except PermissionError:
        raise ToolError(f"Permission denied: {rel(ctx, path)}")
    except OSError as e:
        raise ToolError(f"Cannot read {rel(ctx, path)}: {e}")
    if is_binary_bytes(data):
        raise ToolError(f"{rel(ctx, path)} looks like a binary file ({len(data)} bytes); not showing it.")
    text, enc, bom = decode_text(data)
    newline = "\r\n" if "\r\n" in text else "\n"
    ctx.file_meta[str(path)] = (enc, newline, bom)
    return text.replace("\r\n", "\n")


def write_text_file(ctx: ToolContext, path: Path, text: str) -> None:
    enc, newline, bom = ctx.file_meta.get(str(path), ("utf-8", "\n", False))
    if newline == "\r\n":
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    data = text.encode(enc if enc != "utf-16" else "utf-16", errors="replace")
    if bom and enc == "utf-8":
        data = b"\xef\xbb\xbf" + data
    path.parent.mkdir(parents=True, exist_ok=True)
    ctx.checkpoints.record(path)
    tmp = path.with_name(path.name + ".freecode-tmp")
    try:
        tmp.write_bytes(data)
        os.replace(str(tmp), str(path))
    except OSError:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        path.write_bytes(data)
    ctx.known_files.add(str(path))


def walk_files(root: Path, include_hidden: bool = False):
    """Yield files under root, pruning ignored/heavy directories."""
    if root.is_file():
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS
                             and (include_hidden or not d.startswith(".") or d in (".github",)))
        for fn in sorted(filenames):
            yield Path(dirpath) / fn


def glob_to_regex(pattern: str) -> "re.Pattern[str]":
    pattern = pattern.replace("\\", "/")
    i, n, out = 0, len(pattern), []
    while i < n:
        c = pattern[i]
        if c == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                i += 2
                if i < n and pattern[i] == "/":
                    i += 1
                    out.append("(?:.*/)?")
                else:
                    out.append(".*")
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                body = pattern[i + 1:j].replace("!", "^", 1) if pattern[i + 1:i + 2] == "!" else pattern[i + 1:j]
                out.append("[" + body + "]")
                i = j
        elif c == "{":
            j = pattern.find("}", i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                alts = pattern[i + 1:j].split(",")
                out.append("(?:" + "|".join(glob_to_regex(a).pattern[4:-3] for a in alts) + ")")
                i = j
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("(?s:" + "".join(out) + r")\Z", re.I if IS_WINDOWS else 0)
