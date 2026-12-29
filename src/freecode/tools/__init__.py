"""Tool registry."""
from __future__ import annotations

from typing import Dict, List

from .base import Checkpoints, Tool, ToolContext, ToolError, ToolResult  # noqa: F401
from .files import EditFile, ListDir, MultiEdit, ReadFile, WriteFile
from .misc import Delegate, TodoWrite, UseSkill
from .search import Glob, Grep
from .shell_tools import ShellKill, ShellOutput, ShellTool, is_dangerous  # noqa: F401
from .web import WebFetch, WebSearch

READ_ONLY_NAMES = {"read_file", "list_dir", "glob", "grep", "web_fetch", "web_search", "use_skill"}


def build_tools(shell_desc: str, include_delegate: bool = True) -> Dict[str, Tool]:
    tools: List[Tool] = [
        ReadFile(), WriteFile(), EditFile(), MultiEdit(), ListDir(), Glob(), Grep(),
        ShellTool(shell_desc), ShellOutput(), ShellKill(), WebFetch(), WebSearch(), TodoWrite(), UseSkill(),
    ]
    if include_delegate:
        tools.append(Delegate())
    return {t.name: t for t in tools}


def read_only_tools(all_tools: Dict[str, Tool]) -> Dict[str, Tool]:
    return {k: v for k, v in all_tools.items() if k in READ_ONLY_NAMES}
