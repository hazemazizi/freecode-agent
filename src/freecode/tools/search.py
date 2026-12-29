"""Search tools: glob and grep (uses ripgrep when installed, pure Python otherwise)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import List

from ..config import IS_WINDOWS
from .base import (Tool, ToolError, ToolResult, glob_to_regex, is_binary_bytes, rel, resolve_path,
                   walk_files)

CREATE_NO_WINDOW = 0x08000000


class Glob(Tool):
    name = "glob"
    category = "read"
    description = ("Find files by name pattern, e.g. '**/*.py', 'src/**/*.{ts,tsx}', '*.json'. A pattern "
                   "without '/' matches file names at any depth. Results are sorted by modification time "
                   "(newest first). Skips node_modules/.git/venvs.")
    parameters = {
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Glob pattern"},
            "path": {"type": "string", "description": "Directory to search (default: project root)"},
        },
        "required": ["pattern"],
    }

    def title(self, args):
        return f"Glob({args.get('pattern', '?')})"

    def run(self, args, ctx):
        pattern = str(args.get("pattern") or "").strip()
        if not pattern:
            raise ToolError("pattern is required")
        root = resolve_path(ctx, args.get("path") or ".")
        if not root.is_dir():
            raise ToolError(f"Not a directory: {rel(ctx, root)}")
        pattern = pattern.replace("\\", "/")
        if pattern.startswith("./"):
            pattern = pattern[2:]
        basename_only = "/" not in pattern
        rx = glob_to_regex(pattern)
        include_hidden = "/." in "/" + pattern
        matches = []
        for f in walk_files(root, include_hidden=include_hidden):
            relp = os.path.relpath(str(f), str(root)).replace("\\", "/")
            target = f.name if basename_only else relp
            if rx.match(target):
                try:
                    mtime = f.stat().st_mtime
                except OSError:
                    mtime = 0
                matches.append((mtime, f))
                if len(matches) > 5000:
                    break
        matches.sort(key=lambda t: -t[0])
        shown = [rel(ctx, f) for _, f in matches[:250]]
        if not shown:
            return ToolResult("No files found.", summary="0 files")
        more = f"\n... and {len(matches) - 250} more" if len(matches) > 250 else ""
        return ToolResult("\n".join(shown) + more, summary=f"{len(matches)} files")


class Grep(Tool):
    name = "grep"
    category = "read"
    description = ("Search file contents with a regular expression (ripgrep syntax). output_mode: "
                   "'files_with_matches' (default, list files), 'content' (matching lines with line numbers), "
                   "or 'count'. Filter files with glob (e.g. '*.py' or '**/*.{ts,tsx}').")
    parameters = {
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Regular expression to search for"},
            "path": {"type": "string", "description": "File or directory (default: project root)"},
            "glob": {"type": "string", "description": "Only search files matching this glob"},
            "output_mode": {"type": "string", "enum": ["files_with_matches", "content", "count"]},
            "case_insensitive": {"type": "boolean"},
            "context": {"type": "integer", "description": "Lines of context around matches (content mode)"},
            "head_limit": {"type": "integer", "description": "Max result lines (default 200)"},
        },
        "required": ["pattern"],
    }

    def title(self, args):
        extra = f", {args['glob']}" if args.get("glob") else ""
        return f"Grep({args.get('pattern', '?')}{extra})"

    def run(self, args, ctx):
        pattern = args.get("pattern")
        if not pattern:
            raise ToolError("pattern is required")
        root = resolve_path(ctx, args.get("path") or ".")
        if not root.exists():
            raise ToolError(f"Path not found: {rel(ctx, root)}")
        mode = args.get("output_mode") or "files_with_matches"
        if mode not in ("files_with_matches", "content", "count"):
            mode = "files_with_matches"
        ci = bool(args.get("case_insensitive"))
        try:
            context = max(0, min(10, int(args.get("context") or 0)))
            limit = max(1, int(args.get("head_limit") or 200))
        except (TypeError, ValueError):
            context, limit = 0, 200
        glob = args.get("glob")
        rg = shutil.which("rg")
        if rg:
            try:
                lines = self._rg(rg, pattern, root, mode, ci, context, glob, ctx)
                return self._finish(lines, limit, mode)
            except ToolError:
                raise
            except Exception:
                pass  # fall back to python
        lines = self._py(pattern, root, mode, ci, context, glob, ctx)
        return self._finish(lines, limit, mode)

    @staticmethod
    def _finish(lines: List[str], limit: int, mode: str) -> ToolResult:
        if not lines:
            return ToolResult("No matches found.", summary="0 matches")
        total = len(lines)
        out = lines[:limit]
        if total > limit:
            out.append(f"... ({total - limit} more lines; narrow the search or raise head_limit)")
        unit = "files" if mode == "files_with_matches" else "lines"
        return ToolResult("\n".join(out), summary=f"{total} {unit}")

    def _rg(self, rg, pattern, root, mode, ci, context, glob, ctx) -> List[str]:
        cmd = [rg, "--no-heading", "--with-filename", "--color", "never", "--no-messages"]
        if ci:
            cmd.append("-i")
        if mode == "files_with_matches":
            cmd.append("-l")
        elif mode == "count":
            cmd.append("-c")
        else:
            cmd.append("-n")
            if context:
                cmd += ["-C", str(context)]
        if glob:
            cmd += ["--glob", glob]
        if root.is_dir():
            cwd, target = root, "."
        else:
            cwd, target = root.parent, root.name
        base = rel(ctx, cwd)
        prefix = "" if base in (".", "") else base.rstrip("/") + "/"
        cmd += ["-e", pattern, "--", target]
        kw = {}
        if IS_WINDOWS:
            kw["creationflags"] = CREATE_NO_WINDOW
        p = subprocess.run(cmd, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60, **kw)
        if p.returncode == 2 and not p.stdout:
            err = p.stderr.decode("utf-8", "replace").strip()
            if "regex" in err.lower() or "error parsing" in err.lower():
                raise ToolError(f"Invalid regex: {err[:400]}")
            raise RuntimeError(err)
        text = p.stdout.decode("utf-8", "replace")
        out = []
        for line in text.splitlines():
            if mode == "files_with_matches":
                path_part, rest = line, ""
            else:
                m = re.match(r"^(.*?)([:\-]\d+[:\-]|:\d+$)", line)
                if m:
                    path_part, rest = m.group(1), line[len(m.group(1)):]
                else:
                    path_part, rest = line, ""
            path_part = path_part.replace("\\", "/")
            if path_part.startswith("./"):
                path_part = path_part[2:]
            out.append(prefix + path_part + rest)
        return out

    def _py(self, pattern, root, mode, ci, context, glob, ctx) -> List[str]:
        try:
            rx = re.compile(pattern, re.I if ci else 0)
        except re.error as e:
            raise ToolError(f"Invalid regex: {e}")
        grx = None
        if glob:
            g = glob.replace("\\", "/")
            grx = (glob_to_regex(g), "/" not in g)
        out: List[str] = []
        for f in walk_files(root):
            if grx:
                relp = os.path.relpath(str(f), str(root)).replace("\\", "/")
                if not grx[0].match(f.name if grx[1] else relp):
                    continue
            try:
                if f.stat().st_size > 3_000_000:
                    continue
                data = f.read_bytes()
            except OSError:
                continue
            if is_binary_bytes(data):
                continue
            text = data.decode("utf-8", errors="replace")
            lines = text.splitlines()
            hits = [i for i, l in enumerate(lines) if rx.search(l)]
            if not hits:
                continue
            name = rel(ctx, f)
            if mode == "files_with_matches":
                out.append(name)
            elif mode == "count":
                out.append(f"{name}:{len(hits)}")
            else:
                shown = set()
                for i in hits:
                    for j in range(max(0, i - context), min(len(lines), i + context + 1)):
                        if j in shown:
                            continue
                        shown.add(j)
                        sep = ":" if j == i or j in hits else "-"
                        l = lines[j]
                        if len(l) > 500:
                            l = l[:500] + "..."
                        out.append(f"{name}{sep}{j + 1}{sep}{l}")
            if len(out) > 5000:
                break
        return out
