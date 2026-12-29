"""Shell tools: run commands (foreground or background), read background output, kill."""
from __future__ import annotations

import contextlib
import re

from ..shell import truncate_middle
from .base import MAX_TOOL_OUTPUT, Tool, ToolError, ToolResult

DANGEROUS = [
    r"\brm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*[rR][a-zA-Z]*\s+(-[a-zA-Z]+\s+)*(/|~|\*|/\*|\$HOME|\.\.?)(\s|/?$)",
    r"\bmkfs\b", r"\bdd\s+.*of=/dev/", r"\bformat\s+[a-zA-Z]:", r"\bdiskpart\b", r"\bshutdown\b",
    r"\breboot\b", r":\(\)\s*\{\s*:\|:&\s*\};:", r"\breg\s+delete\b", r"\bcipher\s+/w",
    r"Remove-Item\b.*-Recurse.*\s([a-zA-Z]:\\?\s*$|~|\$env:USERPROFILE|\$HOME)",
    r"\b(rd|rmdir)\s+/s\s+/q\s+[a-zA-Z]:\\?\s*$", r"\bdel\s+/[sfq].*\s[a-zA-Z]:\\\*?", r"git\s+push\s+.*--force",
    r"git\s+reset\s+--hard", r"git\s+clean\s+-[a-zA-Z]*f", r"\bchmod\s+-R\s+777\s+/",
    r"Format-Volume", r"Clear-Disk", r"\bsudo\b",
    # GitHub (plan 21): merges, force-pushes and pushes to main/master ask even in yolo mode
    r"\bgh\s+pr\s+merge\b", r"git\s+push\b[^|;&\n]*\s-[a-zA-Z]*f[a-zA-Z]*(?=\s|$)", r"git\s+push\b[^|;&\n]*\s\+\S",
    r"git\s+push\b[^|;&\n]*[\s:](?:refs/heads/)?(?:main|master)(?=\s|$|[|;&])",
]
DANGEROUS_RE = re.compile("|".join(f"(?:{p})" for p in DANGEROUS), re.I)


def is_dangerous(command: str) -> bool:
    return bool(DANGEROUS_RE.search(command or ""))


class ShellTool(Tool):
    name = "shell"
    category = "shell"
    parameters = {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The command to run"},
            "timeout": {"type": "integer", "description": "Seconds before the command is killed (default 180, max 900)"},
            "background": {"type": "boolean",
                           "description": "Run without waiting (for dev servers, watchers, long jobs). Returns an id "
                                          "for shell_output / shell_kill."},
            "description": {"type": "string", "description": "5-10 word summary of what the command does"},
        },
        "required": ["command"],
    }

    def __init__(self, shell_desc: str = "bash"):
        self.description = (
            f"Run a shell command in the project directory using {shell_desc}. Each call starts a fresh shell in "
            "the project root (cd does not persist - chain with the shell's separator instead). Use it to run "
            "builds, tests, package managers, git, scripts. Commands cannot read keyboard input: always pass "
            "non-interactive flags (e.g. --yes, -y). Installs and builds can take minutes: pass a bigger timeout "
            "(e.g. 600). For servers/watchers set background=true, then check them with shell_output (and curl/web_fetch "
            "the local URL to verify). Prefer read_file/grep/glob/list_dir over cat/grep/find/ls."
        )

    def title(self, args):
        cmd = str(args.get("command", "")).strip().replace("\n", " ; ")
        if len(cmd) > 120:
            cmd = cmd[:117] + "..."
        bg = ", background" if args.get("background") else ""
        return f"Shell({cmd}{bg})"

    def preview(self, args, ctx):
        return ("command", str(args.get("command", "")), args.get("description") or "")

    def run(self, args, ctx):
        command = args.get("command")
        if not command or not str(command).strip():
            raise ToolError("command is required")
        command = str(command)
        shell = ctx.shell
        if args.get("background"):
            sid = shell.start_background(command, str(ctx.cwd))
            first = shell.read_background(sid, wait=4.0)
            return ToolResult(
                f"Started in background with id {sid}. Use shell_output(id='{sid}') to see more output and "
                f"shell_kill(id='{sid}') to stop it.\n\n{first}",
                summary=f"Started {sid}")
        try:
            timeout = float(args.get("timeout") or ctx.cfg.get("shell_timeout", 180))
        except (TypeError, ValueError):
            timeout = 180.0
        timeout = max(1.0, min(timeout, 900.0))
        live = ctx.ui.shell_live(command) if ctx.ui is not None and hasattr(ctx.ui, "shell_live") \
            else contextlib.nullcontext(None)
        with live as on_output:
            code, out, timed_out = shell.run(command, str(ctx.cwd), timeout=timeout, cancel=ctx.cancel,
                                             on_output=on_output)
        out = out.rstrip()
        n_lines = out.count("\n") + 1 if out else 0
        out = truncate_middle(out, MAX_TOOL_OUTPUT)
        if timed_out:
            msg = (f"Command timed out after {int(timeout)}s and was killed.\n"
                   "If this is a server or watcher, rerun it with background=true. Otherwise use a longer timeout.\n"
                   f"Output so far:\n{out or '(no output)'}")
            return ToolResult(msg, is_error=True, summary=f"Timed out after {int(timeout)}s")
        body = f"Exit code: {code}\n{out if out else '(no output)'}"
        summary = f"exit {code}" + (f" · {n_lines} lines" if n_lines else "")
        return ToolResult(body, is_error=(code not in (0, None)), summary=summary)


class ShellOutput(Tool):
    name = "shell_output"
    category = "read"
    description = "Get new output from a background command started with shell(background=true), and whether it is still running."
    parameters = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "Background process id, e.g. bg1"},
            "wait_seconds": {"type": "integer", "description": "Wait up to this many seconds for more output (0-60)"},
        },
        "required": ["id"],
    }

    def title(self, args):
        return f"ShellOutput({args.get('id', '?')})"

    def run(self, args, ctx):
        try:
            wait = max(0.0, min(60.0, float(args.get("wait_seconds") or 0)))
        except (TypeError, ValueError):
            wait = 0.0
        out = ctx.shell.read_background(str(args.get("id", "")).strip(), wait=wait)
        return ToolResult(out, summary=out.split("\n", 1)[0][:80])


class ShellKill(Tool):
    name = "shell_kill"
    category = "read"
    description = "Stop a background command started with shell(background=true)."
    parameters = {
        "type": "object",
        "properties": {"id": {"type": "string", "description": "Background process id, e.g. bg1"}},
        "required": ["id"],
    }

    def title(self, args):
        return f"ShellKill({args.get('id', '?')})"

    def run(self, args, ctx):
        out = ctx.shell.kill_background(str(args.get("id", "")).strip())
        return ToolResult(out, summary=out[:80])
