"""Planning / delegation tools."""
from __future__ import annotations

import json

from .base import Tool, ToolError, ToolResult

VALID = ("pending", "in_progress", "completed")


class TodoWrite(Tool):
    name = "todo_write"
    category = "meta"
    description = (
        "Create/update your task list for the current request (send the FULL list every time). Use it for any "
        "work with 3+ steps: break the job into concrete steps, mark exactly one step in_progress while working "
        "on it, and mark steps completed as soon as they are done. The user sees this list."
    )
    parameters = {
        "type": "object",
        "properties": {
            "todos": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "content": {"type": "string", "description": "The step, imperative form"},
                        "status": {"type": "string", "enum": list(VALID)},
                    },
                    "required": ["content", "status"],
                },
            }
        },
        "required": ["todos"],
    }

    def title(self, args):
        return "Todos"

    def run(self, args, ctx):
        todos = args.get("todos")
        if isinstance(todos, str):
            try:
                todos = json.loads(todos)
            except ValueError:
                raise ToolError("todos must be an array of {content, status}")
        if not isinstance(todos, list):
            raise ToolError("todos must be an array of {content, status}")
        clean = []
        for t in todos:
            if isinstance(t, str):
                t = {"content": t, "status": "pending"}
            if not isinstance(t, dict):
                continue
            content = str(t.get("content") or t.get("task") or t.get("title") or "").strip()
            if not content:
                continue
            status = str(t.get("status") or "pending").lower().replace(" ", "_").replace("-", "_")
            if status in ("done", "complete", "finished"):
                status = "completed"
            if status in ("in progress", "doing", "active", "started"):
                status = "in_progress"
            if status not in VALID:
                status = "pending"
            clean.append({"content": content, "status": status})
        ctx.todos[:] = clean
        done = sum(1 for t in clean if t["status"] == "completed")
        remaining = len(clean) - done
        msg = f"Todo list updated ({done}/{len(clean)} completed)."
        if remaining:
            msg += " Keep going with the next step."
        return ToolResult(msg, summary=f"{done}/{len(clean)} done", display=("todos", clean))


class Delegate(Tool):
    name = "delegate"
    category = "meta"
    description = (
        "Launch a read-only sub-agent with a fresh context to investigate something and report back (e.g. "
        "'find where authentication is implemented and summarize the flow', 'research how library X does Y'). "
        "It can read files, search the code and the web but cannot edit or run commands. Use it for broad "
        "exploration so your own context stays small. Give a complete, self-contained instruction."
    )
    parameters = {
        "type": "object",
        "properties": {
            "description": {"type": "string", "description": "3-6 word label"},
            "prompt": {"type": "string", "description": "Full task for the sub-agent, including what to report back"},
        },
        "required": ["prompt"],
    }

    def title(self, args):
        return f"Delegate({args.get('description') or str(args.get('prompt', ''))[:60]})"

    def run(self, args, ctx):
        prompt = str(args.get("prompt") or "").strip()
        if not prompt:
            raise ToolError("prompt is required")
        if ctx.agent is None:
            raise ToolError("sub-agents are not available here")
        report = ctx.agent.run_subagent(prompt, str(args.get("description") or "")[:60])
        return ToolResult(report, summary=f"{len(report)} chars report")


class UseSkill(Tool):
    name = "use_skill"
    category = "meta"
    description = (
        "Load a skill: a pack of instructions for a specific kind of work (listed under '# Skills' in your system "
        "prompt). Call it before starting work the skill is made for, then follow its instructions."
    )
    parameters = {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "The skill's name, e.g. write-tests"}},
        "required": ["name"],
    }

    def title(self, args):
        return f"Skill({args.get('name', '')})"

    def run(self, args, ctx):
        name = str(args.get("name") or "").strip().lower()
        if ctx.agent is None:
            raise ToolError("skills are not available here")
        try:
            text = ctx.agent.activate_skill(name, "the model asked for it")
        except KeyError:
            names = ", ".join(ctx.agent.skills()) or "none"
            raise ToolError(f"unknown skill '{name}'. Available skills: {names}")
        return ToolResult(f"# Skill: {name}\n{text}\n\n(This skill stays loaded for the rest of the conversation.)",
                          summary=f"loaded skill {name}")
