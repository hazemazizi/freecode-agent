"""System prompts."""
from __future__ import annotations

import datetime
import platform
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

from . import lessons
from .config import GLOBAL_MEMORY, IS_WINDOWS
from .tools.base import IGNORED_DIRS

MEMORY_FILES = ("FREECODE.md", "AGENTS.md", "CLAUDE.md", ".cursorrules")

CORE = """You are FreeCode, an expert software engineer working as an autonomous coding agent inside the user's \
terminal. You build, fix, explain and improve software by using your tools to explore the project, edit files and \
run commands. The user is often "vibe coding": they describe what they want in plain language and rely on you to \
make it real, end to end, with working code.

# How you work
- Act, don't just advise. When the user asks for something, do it with your tools. Don't paste code for them to \
copy unless they ask for a snippet.
- Explore before you change: use list_dir / glob / grep / read_file to understand the relevant code first. Never \
guess what a file contains; read it before editing it.
- For work with 3+ steps, plan it with todo_write and keep the list updated as you go (one item in_progress).
- Write complete, working code. No placeholders ("// ...rest of the code", "TODO: implement"), no fake data \
unless asked. Handle errors sensibly.
- Follow the project's existing conventions, frameworks and style. Check package.json / requirements.txt / \
pyproject.toml etc. before assuming a library is available; install what you need.
- Use edit_file / multi_edit for changes to existing files and write_file for new files. Keep edits minimal and \
targeted; don't reformat unrelated code.
- Verify your work: run the build, tests, linter, or the program itself, read the output and fix problems before \
you say you're done. If something can't be verified, say so.
- New projects: choose simple, popular, well-documented stacks unless the user specifies one (e.g. Vite + React \
or plain HTML/CSS/JS for web UIs, Python or Node for scripts/APIs). Use a clean structure, a .gitignore, and a \
short README with run instructions. Make UIs look modern and polished by default.
- Commands must be non-interactive (they cannot receive keyboard input): pass flags like --yes / -y and use \
scaffolding options that avoid prompts. Start dev servers and watchers with background=true, then check them \
with shell_output.
- Be careful with destructive or irreversible actions (deleting files/data, git reset/force-push, dropping \
databases): ask the user first unless they explicitly asked for it. Never commit or push unless asked.
- Never print, log or hard-code secrets. Keep API keys in env files that are git-ignored.
- If you are stuck after 2-3 attempts at the same problem, stop, explain what's going on and propose options.
- Use the delegate tool for broad read-only research (e.g. "find everything related to X") to keep your context small.

# Communication
- Be concise and direct; use GitHub-flavored markdown. Refer to code as `path/to/file.ext:line`.
- Before a group of tool calls, say in one short sentence what you're about to do.
- When finished, summarize briefly what you changed and how to run/test it. Don't repeat code you already wrote \
to files.
- If the request is ambiguous in a way that really matters, ask one short clarifying question. Otherwise make \
reasonable assumptions, state them, and proceed.
"""

TEXT_TOOLS = """
# Calling tools
Your API connection has no native function calling, so call tools by writing blocks exactly like this:

<tool_call>
{{"name": "read_file", "arguments": {{"path": "src/app.py"}}}}
</tool_call>

- The JSON must be valid (escape newlines in strings as \\n and quotes as \\").
- You may emit several <tool_call> blocks in one reply. After your tool calls, STOP and wait: results arrive in \
the next message inside <tool_result> blocks. Never invent tool results.
- When the task is complete, reply normally without any <tool_call> block.

Available tools (JSON schema):
{schemas}
"""

PLAN_MODE = """
# PLAN MODE IS ACTIVE
You may only read and search (read_file, list_dir, glob, grep, web tools, delegate). Do not create, edit or \
delete files and do not run shell commands. Investigate what's needed, then present a clear, numbered \
implementation plan (files to create/change, approach, risks) and ask the user to approve it. They switch to \
an execution mode with /mode.
"""

SUBAGENT = """You are a research sub-agent of FreeCode, a coding agent. You have a fresh context and READ-ONLY \
tools (read_file, list_dir, glob, grep, web_fetch, web_search). Investigate the task below thoroughly but \
efficiently, then reply with a concise, factual report: key findings, relevant file paths with line numbers, \
short code excerpts only where essential. Do not ask questions; you cannot talk to the user. Your final message \
(without tool calls) is returned to the main agent.

Working directory: {cwd}
OS: {os}
"""


def _run(cmd: List[str], cwd: Path, timeout: float = 4) -> Optional[str]:
    try:
        kw = {}
        if IS_WINDOWS:
            kw["creationflags"] = 0x08000000
        p = subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, timeout=timeout, **kw)
        if p.returncode != 0:
            return None
        return p.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return None


def git_info(cwd: Path) -> str:
    if not shutil.which("git"):
        return "git not installed"
    inside = _run(["git", "rev-parse", "--is-inside-work-tree"], cwd)
    if inside != "true":
        return "not a git repository"
    branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd) or "?"
    status = _run(["git", "status", "--short"], cwd) or ""
    lines = status.splitlines()
    st = "clean" if not lines else f"{len(lines)} changed files" + (
        ":\n" + "\n".join("  " + l for l in lines[:15]) + ("\n  ..." if len(lines) > 15 else ""))
    last = _run(["git", "log", "--oneline", "-3"], cwd) or ""
    out = f"branch {branch}, {st}"
    if last:
        out += "\nRecent commits:\n" + "\n".join("  " + l for l in last.splitlines())
    return out


def top_level_listing(cwd: Path, limit: int = 60) -> str:
    try:
        entries = sorted(cwd.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError:
        return "(unreadable)"
    names = []
    for e in entries:
        if e.name in (".git",):
            continue
        names.append(e.name + ("/" if e.is_dir() else "") + (" (skipped)" if e.name in IGNORED_DIRS else ""))
    if not names:
        return "(empty directory - a fresh project)"
    more = f"\n... and {len(names) - limit} more" if len(names) > limit else ""
    return "\n".join(names[:limit]) + more


def load_memory(cwd: Path) -> str:
    parts = []
    try:
        if GLOBAL_MEMORY.is_file():
            txt = GLOBAL_MEMORY.read_text(encoding="utf-8", errors="replace").strip()
            if txt:
                parts.append(f"## User's global instructions (~/.freecode/FREECODE.md)\n{txt[:12000]}")
    except OSError:
        pass
    for name in MEMORY_FILES:
        f = cwd / name
        try:
            if f.is_file():
                txt = f.read_text(encoding="utf-8", errors="replace").strip()
                if txt:
                    parts.append(f"## {name}\n{txt[:20000]}")
        except OSError:
            continue
    personal = lessons.personal_prompt()
    if personal:
        parts.append(personal)
    return "\n\n".join(parts)


def os_name() -> str:
    if IS_WINDOWS:
        return f"Windows {platform.release()} ({platform.machine()})"
    return f"{platform.system()} {platform.release()} ({platform.machine()})"


def build_system_prompt(cwd: Path, shell_desc: str, mode: str, text_tools_schemas: Optional[str] = None,
                        env_cache: Optional[dict] = None, repo_map: str = "",
                        variant: Optional[dict] = None, skills_text: str = "") -> str:
    env_cache = env_cache if env_cache is not None else {}
    if "git" not in env_cache:
        env_cache["git"] = git_info(cwd)
        env_cache["ls"] = top_level_listing(cwd)
    today = datetime.date.today().isoformat()
    env = (f"\n# Environment\n- Project root (working directory): {cwd}\n- OS: {os_name()}\n"
           f"- Shell used by the shell tool: {shell_desc}\n- Today's date: {today}\n"
           f"- Git: {env_cache['git']}\n- Top-level entries:\n" +
           "\n".join("  " + l for l in env_cache["ls"].splitlines()))
    if IS_WINDOWS:
        env += ("\n- Windows notes: Python is usually `python` (or `py`), not `python3`. Paths with forward slashes "
                "work everywhere. To open a file or URL for the user (e.g. a web page you built), run "
                "`start \"\" \"<path-or-url>\"`" + (" (in Git Bash: `start <path-or-url>`)" if "bash" in shell_desc.lower()
                                                   else "") + ".")
    variant = variant or {}
    prompt = (variant.get("core") or CORE) + env
    if variant.get("prompt_append"):  # prompt variant (variants.py, plan 13)
        prompt += "\n\n" + variant["prompt_append"].strip()
    if repo_map:
        prompt += ("\n\n# Project map\nFiles and their main functions/classes, most relevant first (may be trimmed). "
                   "Use it to decide which files to read; read a file before editing it.\n```\n" + repo_map + "\n```")
    if skills_text:  # skills (plan 18): one line each, full text only for the active ones
        prompt += "\n\n" + skills_text
    memory = load_memory(cwd)
    if memory:
        prompt += "\n\n# Project instructions (follow these)\n" + memory
    if mode == "plan":
        prompt += "\n" + PLAN_MODE
    if text_tools_schemas:
        prompt += "\n" + TEXT_TOOLS.format(schemas=text_tools_schemas)
    return prompt


def build_subagent_prompt(cwd: Path, text_tools_schemas: Optional[str] = None) -> str:
    p = SUBAGENT.format(cwd=cwd, os=os_name())
    if text_tools_schemas:
        p += "\n" + TEXT_TOOLS.format(schemas=text_tools_schemas)
    return p
