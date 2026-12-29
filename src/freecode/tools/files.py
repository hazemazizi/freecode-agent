"""File tools: read_file, write_file, edit_file, multi_edit, list_dir."""
from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .base import (IGNORED_DIRS, Tool, ToolError, ToolResult, is_inside, read_text_file, rel, resolve_path,
                   write_text_file)

MAX_LINE = 2000


def make_diff(old: str, new: str, path: str, context: int = 3) -> str:
    return "\n".join(difflib.unified_diff(old.split("\n"), new.split("\n"), fromfile=f"a/{path}",
                                          tofile=f"b/{path}", lineterm="", n=context))


def diff_stats(old: str, new: str) -> Tuple[int, int]:
    add = rem = 0
    for line in difflib.unified_diff(old.split("\n"), new.split("\n"), lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++"):
            add += 1
        elif line.startswith("-") and not line.startswith("---"):
            rem += 1
    return add, rem


# ----------------------------------------------------------------------------- read

class ReadFile(Tool):
    name = "read_file"
    category = "read"
    description = (
        "Read a text file. Returns lines prefixed with their line number and a tab (the prefix is NOT part of "
        "the file - never include it in edit_file old_string). Reads up to 2000 lines by default; use "
        "offset/limit for large files. Always read a file before editing it."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File path (relative to the project root or absolute)"},
            "offset": {"type": "integer", "description": "1-based line number to start from (optional)"},
            "limit": {"type": "integer", "description": "Max number of lines to return (optional, default 2000)"},
        },
        "required": ["path"],
    }

    def title(self, args):
        extra = ""
        if args.get("offset") or args.get("limit"):
            extra = f", lines {args.get('offset') or 1}+"
        return f"Read({args.get('path', '?')}{extra})"

    def run(self, args, ctx):
        path = resolve_path(ctx, args.get("path"))
        if path.is_dir():
            return ListDir().run({"path": str(path)}, ctx)
        text = read_text_file(ctx, path)
        ctx.known_files.add(str(path))
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines = lines[:-1]
        total = len(lines)
        if total == 0:
            return ToolResult("(empty file)", summary="Empty file")
        try:
            offset = max(1, int(args.get("offset") or 1))
            limit = max(1, int(args.get("limit") or 2000))
        except (TypeError, ValueError):
            raise ToolError("offset and limit must be integers")
        if offset > total:
            raise ToolError(f"offset {offset} is past the end of the file ({total} lines)")
        chunk = lines[offset - 1: offset - 1 + limit]
        out = []
        for i, line in enumerate(chunk, start=offset):
            if len(line) > MAX_LINE:
                line = line[:MAX_LINE] + " ... [line truncated]"
            out.append(f"{i:>6}\t{line}")
        end = offset + len(chunk) - 1
        if end < total or offset > 1:
            out.append(f"\n(showing lines {offset}-{end} of {total}; use offset/limit to read more)")
        return ToolResult("\n".join(out), summary=f"Read {len(chunk)} lines" + (f" of {total}" if end < total else ""))


# ----------------------------------------------------------------------------- write

class WriteFile(Tool):
    name = "write_file"
    category = "edit"
    description = (
        "Create a new file or completely overwrite an existing one with the given content. Parent directories "
        "are created automatically. For changes to existing files prefer edit_file (you must read_file an "
        "existing file before overwriting it). Write complete, working file contents - never placeholders."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File path"},
            "content": {"type": "string", "description": "Full file content"},
        },
        "required": ["path", "content"],
    }

    def title(self, args):
        return f"Write({args.get('path', '?')})"

    def touches_outside(self, args, ctx):
        try:
            return not is_inside(ctx, resolve_path(ctx, args.get("path")))
        except ToolError:
            return False

    def _plan(self, args, ctx):
        path = resolve_path(ctx, args.get("path"))
        content = args.get("content")
        if content is None:
            raise ToolError("'content' is required")
        if not isinstance(content, str):
            content = str(content)
        if path.is_dir():
            raise ToolError(f"{rel(ctx, path)} is a directory")
        old = None
        if path.exists():
            old = read_text_file(ctx, path)
        return path, old, content

    def preview(self, args, ctx):
        path, old, new = self._plan(args, ctx)
        if old is None:
            lines = new.split("\n")
            body = "\n".join(lines[:40]) + (f"\n... (+{len(lines) - 40} more lines)" if len(lines) > 40 else "")
            return ("new", rel(ctx, path), body)
        return ("diff", rel(ctx, path), make_diff(old, new, rel(ctx, path)))

    def run(self, args, ctx):
        path, old, new = self._plan(args, ctx)
        if old is not None and str(path) not in ctx.known_files:
            raise ToolError(f"{rel(ctx, path)} already exists and you have not read it in this session. "
                            "Read it first (read_file) and then use edit_file or write_file, so no existing "
                            "content is lost.")
        write_text_file(ctx, path, new)
        n = len(new.rstrip("\n").split("\n")) if new else 0
        if old is None:
            return ToolResult(f"Created {rel(ctx, path)} ({n} lines).", summary=f"Created ({n} lines)",
                              display=("new", rel(ctx, path), new))
        a, r = diff_stats(old, new)
        return ToolResult(f"Wrote {rel(ctx, path)} ({n} lines, +{a} -{r}).", summary=f"Rewrote (+{a} -{r})",
                          display=("diff", rel(ctx, path), make_diff(old, new, rel(ctx, path))))


# ----------------------------------------------------------------------------- edit

_LINE_NO_PREFIX = re.compile(r"^\s*\d+\t", re.M)


def _leading_ws(s: str) -> str:
    return s[: len(s) - len(s.lstrip())]


def _find_lines(tlines: List[str], olines: List[str], norm) -> List[int]:
    key = [norm(l) for l in olines]
    n = len(olines)
    if n == 0:
        return []
    first = key[0]
    hits = []
    for i in range(0, len(tlines) - n + 1):
        if norm(tlines[i]) != first:
            continue
        if all(norm(tlines[i + j]) == key[j] for j in range(1, n)):
            hits.append(i)
            if len(hits) > 1:
                break
    return hits


def apply_edit(text: str, old: str, new: str, replace_all: bool = False) -> Tuple[str, int, str]:
    """Return (new_text, replacements, note). Raises ToolError with helpful hints."""
    if old == new:
        raise ToolError("old_string and new_string are identical - nothing to change.")
    if old == "":
        if text.strip() == "":
            return new, 1, ""
        raise ToolError("old_string is empty. To create or overwrite a whole file use write_file.")
    old = old.replace("\r\n", "\n")
    new = new.replace("\r\n", "\n")
    count = text.count(old)
    if count == 1 or (count > 1 and replace_all):
        return (text.replace(old, new) if replace_all else text.replace(old, new, 1)), count, ""
    if count > 1:
        raise ToolError(f"old_string matches {count} locations. Add more surrounding lines to make it unique, "
                        "or set replace_all=true to change every occurrence.")

    # ---- fuzzy fallbacks (whole-line based)
    tlines = text.split("\n")
    candidates = [old]
    stripped_numbers = _LINE_NO_PREFIX.sub("", old)
    if stripped_numbers != old:
        candidates.append(stripped_numbers)
    for cand in candidates:
        o = cand.strip("\n")
        n_ = new.strip("\n") if cand is old else _LINE_NO_PREFIX.sub("", new).strip("\n")
        olines = o.split("\n")
        if not o.strip():
            continue
        for mode, norm in (("trailing whitespace", lambda s: s.rstrip()), ("indentation", lambda s: s.strip())):
            hits = _find_lines(tlines, olines, norm)
            if len(hits) == 1:
                i = hits[0]
                new_lines = n_.split("\n") if n_ != "" else []
                if mode == "indentation":
                    first_idx = next((k for k, l in enumerate(olines) if l.strip()), 0)
                    model_ind = _leading_ws(olines[first_idx])
                    file_ind = _leading_ws(tlines[i + first_idx])
                    fixed = []
                    for l in new_lines:
                        if l.startswith(model_ind):
                            fixed.append(file_ind + l[len(model_ind):])
                        else:
                            fixed.append(l)
                    new_lines = fixed
                result = "\n".join(tlines[:i] + new_lines + tlines[i + len(olines):])
                return result, 1, f"(matched after normalizing {mode})"
            if len(hits) > 1:
                raise ToolError("old_string (ignoring whitespace) matches several locations; include more "
                                "context to make it unique.")

    # ---- not found: show the closest region to help the model retry
    first = next((l.strip() for l in old.split("\n") if l.strip()), "")
    hint = ""
    if first:
        stripped = [l.strip() for l in tlines]
        close = difflib.get_close_matches(first, stripped, n=1, cutoff=0.5)
        if close:
            idx = stripped.index(close[0])
            lo, hi = max(0, idx - 3), min(len(tlines), idx + len(old.split("\n")) + 3)
            snippet = "\n".join(f"{k + 1:>6}\t{tlines[k]}" for k in range(lo, hi))
            hint = f"\nThe closest matching region in the file is:\n{snippet}"
    raise ToolError("old_string was not found in the file. It must match the file exactly (including "
                    "whitespace/indentation, without line-number prefixes). Re-read the file if unsure." + hint)


class EditFile(Tool):
    name = "edit_file"
    category = "edit"
    description = (
        "Edit an existing file by replacing an exact string. old_string must match the file exactly "
        "(including indentation) and be unique unless replace_all is true - include a few surrounding lines "
        "for uniqueness. Read the file first. For several changes to one file, use multi_edit."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File path"},
            "old_string": {"type": "string", "description": "Exact text to replace"},
            "new_string": {"type": "string", "description": "Replacement text"},
            "replace_all": {"type": "boolean", "description": "Replace every occurrence (default false)"},
        },
        "required": ["path", "old_string", "new_string"],
    }

    def title(self, args):
        return f"Edit({args.get('path', '?')})"

    def touches_outside(self, args, ctx):
        try:
            return not is_inside(ctx, resolve_path(ctx, args.get("path")))
        except ToolError:
            return False

    def _edits(self, args) -> List[Dict[str, Any]]:
        return [{"old_string": args.get("old_string"), "new_string": args.get("new_string"),
                 "replace_all": args.get("replace_all", False)}]

    def _plan(self, args, ctx):
        path = resolve_path(ctx, args.get("path"))
        edits = self._edits(args)
        if not path.exists():
            if len(edits) == 1 and not (edits[0].get("old_string") or ""):
                return path, "", edits[0].get("new_string") or "", []
            raise ToolError(f"File not found: {rel(ctx, path)}. Use write_file to create it.")
        text = read_text_file(ctx, path)
        new_text = text
        notes = []
        for i, e in enumerate(edits, 1):
            old_s, new_s = e.get("old_string"), e.get("new_string")
            if old_s is None or new_s is None:
                raise ToolError(f"edit #{i}: old_string and new_string are required")
            try:
                new_text, _, note = apply_edit(new_text, str(old_s), str(new_s), bool(e.get("replace_all")))
            except ToolError as err:
                prefix = f"edit #{i} failed: " if len(edits) > 1 else ""
                raise ToolError(prefix + str(err) + ("\nNo edits were applied." if len(edits) > 1 else ""))
            if note:
                notes.append(note)
        return path, text, new_text, notes

    def preview(self, args, ctx):
        path, old, new, _ = self._plan(args, ctx)
        return ("diff", rel(ctx, path), make_diff(old, new, rel(ctx, path)))

    def run(self, args, ctx):
        path, old, new, notes = self._plan(args, ctx)
        write_text_file(ctx, path, new)
        a, r = diff_stats(old, new)
        note = (" " + " ".join(notes)) if notes else ""
        return ToolResult(f"Edited {rel(ctx, path)} (+{a} -{r}).{note}", summary=f"Updated (+{a} -{r})",
                          display=("diff", rel(ctx, path), make_diff(old, new, rel(ctx, path))))


class MultiEdit(EditFile):
    name = "multi_edit"
    description = (
        "Apply several exact-string edits to ONE file atomically (all succeed or none are applied). Edits are "
        "applied in order, each on the result of the previous one. Same matching rules as edit_file."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File path"},
            "edits": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "old_string": {"type": "string"},
                        "new_string": {"type": "string"},
                        "replace_all": {"type": "boolean"},
                    },
                    "required": ["old_string", "new_string"],
                },
            },
        },
        "required": ["path", "edits"],
    }

    def title(self, args):
        n = len(args.get("edits") or [])
        return f"MultiEdit({args.get('path', '?')}, {n} edits)"

    def _edits(self, args):
        edits = args.get("edits")
        if isinstance(edits, str):
            import json
            try:
                edits = json.loads(edits)
            except ValueError:
                raise ToolError("'edits' must be an array of {old_string, new_string} objects")
        if not isinstance(edits, list) or not edits:
            raise ToolError("'edits' must be a non-empty array")
        return edits


# ----------------------------------------------------------------------------- list

class ListDir(Tool):
    name = "list_dir"
    category = "read"
    description = ("List files and folders as a tree (skips node_modules, .git, venvs, build output). "
                   "Use depth to control recursion (default 2).")
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Directory (default: project root)"},
            "depth": {"type": "integer", "description": "Recursion depth, 1-5 (default 2)"},
        },
    }

    def title(self, args):
        return f"List({args.get('path') or '.'})"

    def run(self, args, ctx):
        path = resolve_path(ctx, args.get("path") or ".")
        if not path.exists():
            raise ToolError(f"Directory not found: {rel(ctx, path)}")
        if path.is_file():
            return ToolResult(f"{rel(ctx, path)} is a file ({path.stat().st_size} bytes)")
        try:
            depth = max(1, min(5, int(args.get("depth") or 2)))
        except (TypeError, ValueError):
            depth = 2
        lines: List[str] = []
        count = [0]
        limit = 400

        def walk(d: Path, prefix: str, level: int) -> None:
            try:
                entries = sorted(d.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except OSError as e:
                lines.append(f"{prefix}(cannot list: {e})")
                return
            for e in entries:
                if count[0] >= limit:
                    return
                count[0] += 1
                if e.is_dir():
                    if e.name in IGNORED_DIRS:
                        lines.append(f"{prefix}{e.name}/ (skipped)")
                        continue
                    lines.append(f"{prefix}{e.name}/")
                    if level < depth:
                        walk(e, prefix + "  ", level + 1)
                else:
                    try:
                        size = e.stat().st_size
                    except OSError:
                        size = 0
                    lines.append(f"{prefix}{e.name}" + (f"  ({_human(size)})" if size > 50_000 else ""))

        walk(path, "", 1)
        if count[0] >= limit:
            lines.append(f"... (truncated at {limit} entries; list a subdirectory for more)")
        header = f"{rel(ctx, path) if rel(ctx, path) != '.' else str(path)}/"
        return ToolResult(header + "\n" + ("\n".join(lines) if lines else "(empty directory)"),
                          summary=f"{count[0]} entries")


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024  # type: ignore
    return f"{n:.1f}TB"
