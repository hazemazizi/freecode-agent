"""Lessons memory: FreeCode learns from corrections and repeated failures (plan 11).

Project lessons live in FREECODE.md under `## Lessons` (shared with the repo, loaded with the project
instructions); personal lessons in ~/.freecode/lessons.md (all projects). Sources: the user correcting
FreeCode, the same tool error twice in a session, and `/lessons add`. `#note` stays the manual way for notes.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .config import HOME_DIR

PERSONAL_FILE = HOME_DIR / "lessons.md"
PROJECT_FILE = "FREECODE.md"
SECTION = "## Lessons"
MAX_LESSONS = 30
MAX_CHARS = 200
_PROJECT_HEADER = "# Project notes for FreeCode\n"
_PERSONAL_HEADER = "# FreeCode lessons (all projects)\n"

# cheap check: does this message correct FreeCode or state a standing rule?
_CORRECTION = re.compile(
    r"^\s*(?:no\b|nope\b|wrong\b|stop\b|don'?t\b|do not\b|never\b|always\b|not like that|that'?s (?:not|wrong)|"
    r"thats (?:not|wrong)|i said\b|i told you\b|instead\b)"
    r"|\b(?:instead of|rather than|you should(?:n'?t| not)? have|please don'?t|don'?t ever|from now on|"
    r"next time|in the future|i told you|i said|use \S+ instead|stop (?:using|doing|adding|changing))\b",
    re.I)


def is_correction(text: str) -> bool:
    text = (text or "").strip()
    if not text or len(text) > 600 or text.startswith(("/", "!", "#")):
        return False
    return bool(_CORRECTION.search(text[:400]))


# ----------------------------------------------------------------------------- files

def project_path(cwd: Path) -> Path:
    return cwd / PROJECT_FILE


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    except OSError:
        return ""


def _section(lines: List[str]) -> Tuple[int, int]:
    """(start, end) line indexes of the `## Lessons` section (start = heading), (-1, -1) when absent."""
    start = next((i for i, l in enumerate(lines) if l.strip().lower() == SECTION.lower()), -1)
    if start < 0:
        return -1, -1
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"#{1,2}\s", lines[i])), len(lines))
    return start, end


def _bullets(lines: List[str]) -> List[str]:
    return [l.strip()[2:].strip() for l in lines if l.strip().startswith(("- ", "* ")) and l.strip()[2:].strip()]


def load(scope: str, cwd: Path) -> List[str]:
    """Lessons of one scope: "project" (FREECODE.md section) or "personal" (~/.freecode/lessons.md)."""
    if scope == "personal":
        return _bullets(_read(PERSONAL_FILE).splitlines())
    lines = _read(project_path(cwd)).splitlines()
    start, end = _section(lines)
    return _bullets(lines[start + 1:end]) if start >= 0 else []


def save(scope: str, cwd: Path, lessons: List[str]) -> Path:
    """Write the whole list (raises OSError)."""
    bullets = [f"- {l}" for l in lessons]
    if scope == "personal":
        PERSONAL_FILE.parent.mkdir(parents=True, exist_ok=True)
        PERSONAL_FILE.write_text(_PERSONAL_HEADER + "\n" + "\n".join(bullets) + "\n", encoding="utf-8")
        return PERSONAL_FILE
    path = project_path(cwd)
    lines = (_read(path) or _PROJECT_HEADER).splitlines()
    start, end = _section(lines)
    if start < 0:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", SECTION] + bullets
    else:
        other = [l for l in lines[start + 1:end] if l.strip() and not l.strip().startswith(("- ", "* "))]
        after = lines[end:]
        lines = lines[:start] + [SECTION] + other + bullets + ([""] + after if after else [])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def append_note(path: Path, note: str) -> None:
    """`#note`: add a bullet to FREECODE.md, above the Lessons section so notes don't land in it."""
    lines = (_read(path) or _PROJECT_HEADER).splitlines()
    start, _ = _section(lines)
    if start < 0:
        lines.append(f"- {note}")
    else:
        at = start
        while at > 0 and not lines[at - 1].strip():
            at -= 1
        lines.insert(at, f"- {note}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- dedupe / limit

def _words(s: str) -> set:
    return set(re.findall(r"[a-z0-9_]+(?:[./-][a-z0-9_]+)*", s.lower()))


def is_duplicate(lesson: str, existing: List[str]) -> bool:
    w = _words(lesson)
    if not w:
        return True
    for e in existing:
        ew = _words(e)
        if ew and len(w & ew) / len(w | ew) >= 0.8:
            return True
    return False


def clean(text: str) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip()).strip("-*• \"'`")
    return s if len(s) <= MAX_CHARS else s[:MAX_CHARS - 3].rstrip() + "..."


def add(scope: str, cwd: Path, lesson: str,
        merge: Optional[Callable[[List[str]], Optional[List[str]]]] = None) -> Tuple[str, Path]:
    """Save one lesson. Returns (status, file): added | merged | duplicate | empty. Raises OSError."""
    lesson = clean(lesson)
    path = PERSONAL_FILE if scope == "personal" else project_path(cwd)
    if not lesson:
        return "empty", path
    current = load(scope, cwd)
    if is_duplicate(lesson, current):
        return "duplicate", path
    current.append(lesson)
    status = "added"
    if len(current) > MAX_LESSONS:
        merged = None
        if merge is not None:
            try:
                merged = merge(current)
            except Exception:
                merged = None
        if merged and 0 < len(merged) <= MAX_LESSONS:
            current, status = [clean(m) for m in merged if clean(m)], "merged"
        else:
            current = current[-MAX_LESSONS:]  # drop the oldest
    return status, save(scope, cwd, current)


def remove(n: int, cwd: Path) -> Optional[str]:
    """Remove lesson number n (1-based; project lessons first, then personal). Returns its text."""
    for scope in ("project", "personal"):
        items = load(scope, cwd)
        if 1 <= n <= len(items):
            gone = items.pop(n - 1)
            save(scope, cwd, items)
            return gone
        n -= len(items)
    return None


def replace(n: int, text: str, cwd: Path) -> Optional[str]:
    """Replace lesson number n with text. Returns the old text."""
    for scope in ("project", "personal"):
        items = load(scope, cwd)
        if 1 <= n <= len(items):
            old, items[n - 1] = items[n - 1], clean(text)
            save(scope, cwd, items)
            return old
        n -= len(items)
    return None


def personal_prompt() -> str:
    items = load("personal", Path("."))
    if not items:
        return ""
    return "## Lessons learned (all projects, ~/.freecode/lessons.md)\n" + "\n".join(f"- {l}" for l in items)


# ----------------------------------------------------------------------------- model prompts

WRITE_PROMPT = """You are FreeCode, a coding agent. Something in the conversation below should not happen again:
{reason}

Write ONE short lesson for your future self: a general, reusable rule (imperative, max 25 words) that would \
have avoided the problem. Start the line with PROJECT: if it is about this project (its commands, layout, \
conventions) or PERSONAL: if it is the user's general preference for all projects. If the event is a one-off \
with nothing reusable to learn, reply exactly NONE.

Conversation (most recent last):
{transcript}"""

MERGE_PROMPT = """Here are the lessons a coding agent keeps for itself. Merge duplicates and combine similar \
lessons so at most {limit} remain; keep the wording short and concrete and don't invent new rules. Reply only \
with the lessons, one per line, each starting with "- ".

{lessons}"""


def parse_lesson(reply: str) -> Optional[Tuple[str, str]]:
    """(scope, lesson) from the model's reply, or None for NONE / nothing usable."""
    for line in (reply or "").strip().splitlines():
        line = line.strip().strip("*`").strip()
        if not line:
            continue
        if re.match(r"none\b", line, re.I):
            return None
        m = re.match(r"(project|personal)\s*:\s*(.+)", line, re.I)
        scope, text = (m.group(1).lower(), m.group(2)) if m else ("project", line)
        text = clean(text)
        return (scope, text) if len(text) >= 8 else None
    return None


def parse_merged(reply: str) -> List[str]:
    return [clean(l.strip()[2:]) for l in (reply or "").splitlines() if l.strip().startswith(("- ", "* "))]


# ----------------------------------------------------------------------------- repeated tool errors

class ErrorTracker:
    """Counts tool errors per session; a key seen twice becomes a lesson candidate (once)."""

    def __init__(self) -> None:
        self.counts: Dict[str, int] = {}

    @staticmethod
    def key(tool: str, args: Dict, output: str) -> str:
        if tool == "shell":
            cmd = re.sub(r"\s+", " ", str((args or {}).get("command", ""))).strip()
            return f"shell:{cmd[:200]}"
        first = (output or "").strip().splitlines()[0] if (output or "").strip() else ""
        first = re.sub(r"\d+", "#", first.lower())
        first = re.sub(r"(['\"`]).*?\1", "'…'", first)  # paths and quoted text vary between attempts
        return f"{tool}:{first[:160]}"

    def note(self, tool: str, args: Dict, output: str) -> bool:
        """Record one error; True exactly when this kind of error happened for the second time."""
        k = self.key(tool, args, output)
        self.counts[k] = self.counts.get(k, 0) + 1
        return self.counts[k] == 2
