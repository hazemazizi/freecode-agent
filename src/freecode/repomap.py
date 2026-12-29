"""Repo map: a compact outline of the project (files + their main functions/classes) for the system prompt.

Helps the model find the right code in fewer steps (like Aider's repo map). Pure Python: files come from
`git ls-files` (or a walk with the tools' ignore rules), symbols from one regex list per language.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .tools.base import IGNORED_DIRS, is_binary_bytes, walk_files

DEFAULT_TOKENS = 1500
MAX_FILE_BYTES = 200_000
HUGE_REPO = 5000          # more files -> top-level folders + ranked files only
MAX_WALK = 20_000         # stop walking (e.g. FreeCode opened in the home folder)
RECENT = 10               # recently modified files ranked right after the mentioned ones
MAX_SYMBOLS = 40          # per file
MAX_SIG = 120             # characters per signature

_MODS = r"(?:(?:public|private|protected|internal|static|final|abstract|sealed|override|virtual|async|" \
        r"synchronized|partial|readonly|extern|unsafe|new)\s+)"

_PY = [re.compile(r"^(\s*)(?:async\s+)?def\s+\w+"), re.compile(r"^(\s*)class\s+\w+")]
_JS = [re.compile(r"^(\s*)(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*\w+"),
       re.compile(r"^(\s*)(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+\w+"),
       re.compile(r"^()export\s+(?:const|let|var)\s+\w+"),
       re.compile(r"^()(?:export\s+)?(?:interface|type|enum)\s+\w+")]
_GO = [re.compile(r"^()func\s+"), re.compile(r"^()type\s+\w+\s+\w+")]
_RUST = [re.compile(r"^(\s*)(?:pub(?:\([^)]*\))?\s+)?(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+\w+"),
         re.compile(r"^()(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|type)\s+\w+"),
         re.compile(r"^()impl\b")]
_CLASS = re.compile(r"^(\s*)(?:(?:public|private|protected|internal|static|final|abstract|sealed|partial|"
                    r"readonly|data|open|inner|value|enum|annotation)\s+)*"
                    r"(?:class|interface|enum|record|struct|object)\s+\w+")
_METHOD = re.compile(r"^(\s+)" + _MODS + r"+(?!return\b|new\b)[\w<>\[\],.?]+(?:\s*<[^>]*>)?\s+\w+\s*\([^;=]*$")
_KOTLIN_FUN = re.compile(r"^(\s*)(?:(?:public|private|protected|internal|override|suspend|inline|open|"
                         r"operator|infix|tailrec)\s+)*fun\s+")
_PHP = [re.compile(r"^(\s*)(?:(?:public|private|protected|static|abstract|final)\s+)*function\s+&?\w+"),
        re.compile(r"^(\s*)(?:abstract\s+|final\s+|readonly\s+)*(?:class|interface|trait|enum)\s+\w+")]

PATTERNS: Dict[str, List["re.Pattern[str]"]] = {
    ".py": _PY, ".pyw": _PY,
    ".js": _JS, ".jsx": _JS, ".mjs": _JS, ".cjs": _JS, ".ts": _JS, ".tsx": _JS, ".mts": _JS, ".cts": _JS,
    ".go": _GO,
    ".rs": _RUST,
    ".java": [_CLASS, _METHOD], ".cs": [_CLASS, _METHOD],
    ".kt": [_CLASS, _KOTLIN_FUN], ".kts": [_CLASS, _KOTLIN_FUN],
    ".php": _PHP,
}

_cache: Dict[str, Tuple[float, int, List[str]]] = {}  # path -> (mtime, size, symbol lines)


def estimate_tokens(text: str) -> int:
    return len(text) // 4


def _ignored(rel: str) -> bool:
    return any(part in IGNORED_DIRS for part in rel.split("/")[:-1])


def list_files(root: Path) -> List[str]:
    """Project files relative to root (forward slashes): git's view when it's a repo, else a pruned walk."""
    from .prompts import _run  # late import: prompts is the module that uses the map
    out = _run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], root, timeout=10)
    files: List[str] = []
    if out is not None:
        files = [l.strip().strip('"') for l in out.splitlines() if l.strip()]
    else:
        for p in walk_files(root):
            try:
                files.append(p.relative_to(root).as_posix())
            except ValueError:
                continue
            if len(files) >= MAX_WALK:
                break
    return sorted({f for f in files if not _ignored(f)})


def signature(line: str) -> str:
    s = re.sub(r"\s+", " ", line.strip())
    m = re.match(r"((?:export )?(?:const|let|var) [\w$]+)(?: ?:[^=]*)? ?= ?(.*)$", s)
    if m:  # keep arrow-function parameters, drop plain values
        arrow = re.match(r"((?:async )?(?:\([^)]*\)|[\w$]+) ?=>)", m.group(2))
        s = m.group(1) + (" = " + arrow.group(1) if arrow else "")
    s = re.sub(r"\s*\{\s*\}?$", "", s)
    s = re.sub(r"\s*[:=]$", "", s)
    if "(" in s and ")" not in s:
        s += "...)"
    return s if len(s) <= MAX_SIG else s[:MAX_SIG - 3] + "..."


def symbols(path: Path) -> List[str]:
    """Main symbols of a source file, one signature per line (methods indented). Cached by mtime."""
    pats = PATTERNS.get(path.suffix.lower())
    if not pats:
        return []
    try:
        st = path.stat()
    except OSError:
        return []
    key = str(path)
    hit = _cache.get(key)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    out: List[str] = []
    if st.st_size <= MAX_FILE_BYTES:
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
        if data and not is_binary_bytes(data):
            in_doc = False
            for line in data.decode("utf-8", "replace").splitlines():
                if pats is _PY and line.count('"""') + line.count("'''") == 1:
                    in_doc = not in_doc
                    continue
                if in_doc:
                    continue
                for p in pats:
                    m = p.match(line)
                    if not m:
                        continue
                    indent = len(m.group(1).expandtabs(4))
                    if pats is _PY and indent > 4:
                        break  # nested helpers are noise
                    out.append(("  " if indent else "") + signature(line))
                    break
                if len(out) >= MAX_SYMBOLS:
                    out.append("  ...")
                    break
    _cache[key] = (st.st_mtime, st.st_size, out)
    return out


def mentioned(files: Sequence[str], text: str) -> List[str]:
    """Files named in the prompt (full relative path, or a file name such as `app.py`)."""
    if not text:
        return []
    tokens = set()
    for t in text.split():
        t = t.strip(".,;:!?'\"`()[]<>").replace("\\", "/").lstrip("@")
        while t.startswith("./"):
            t = t[2:]
        if t:
            tokens.add(t)
    names = {t.rsplit("/", 1)[-1] for t in tokens if "." in t.rsplit("/", 1)[-1]}
    out = []
    for f in files:
        if f in tokens or f.rsplit("/", 1)[-1] in names or any(t.endswith("/" + f) for t in tokens if "/" in t):
            out.append(f)
    return out


def rank(root: Path, files: Sequence[str], text: str = "") -> List[str]:
    """Mentioned files first, then the most recently modified, then the rest in path order."""
    first = mentioned(files, text)
    seen = set(first)
    times = []
    for f in files:
        if f in seen:
            continue
        try:
            times.append(((root / f).stat().st_mtime, f))
        except OSError:
            continue
    recent = [f for _, f in sorted(times, reverse=True)[:RECENT]]
    seen.update(recent)
    return first + recent + sorted(f for _, f in times if f not in seen)


def _top_dirs(files: Sequence[str]) -> str:
    counts: Dict[str, int] = {}
    for f in files:
        top = f.split("/", 1)[0] + ("/" if "/" in f else "")
        counts[top] = counts.get(top, 0) + 1
    dirs = sorted((k for k in counts if k.endswith("/")), key=lambda k: -counts[k])
    return "Top-level folders: " + ", ".join(f"{d} ({counts[d]} files)" for d in dirs[:25])


def build(root: Path, text: str = "", budget_tokens: int = DEFAULT_TOKENS,
          files: Optional[List[str]] = None) -> str:
    """The map as plain text, trimmed to about budget_tokens. Empty when off or there's nothing to map."""
    if budget_tokens <= 0:
        return ""
    files = list_files(root) if files is None else files
    if not files:
        return ""
    budget = budget_tokens * 4
    lines: List[str] = []
    used = 0
    ordered = rank(root, files, text)
    if len(files) > HUGE_REPO:
        head = _top_dirs(files) + f"\n(large repository: {len(files)} files - only the most relevant are shown)"
        lines.append(head)
        used += len(head) + 1
        ordered = ordered[:len(mentioned(files, text)) + RECENT * 3]
    shown = 0
    for f in ordered:
        block = [f] + symbols(root / f)
        size = sum(len(l) + 1 for l in block)
        if used + size > budget:
            block = [f]
            size = len(f) + 1
            if used + size > budget:
                break
        lines += block
        used += size
        shown += 1
    rest = len(files) - shown
    if rest > 0:
        lines.append(f"... and {rest} more files (use glob/grep to find them)")
    return "\n".join(lines)
