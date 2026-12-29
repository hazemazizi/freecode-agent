"""The agent loop: model <-> tools, permissions, context management, sub-agents."""
from __future__ import annotations

import json
import re
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import autocheck, checkpoints, classifier, events, lessons, modelstats, repomap, skills, team, variants
from .config import log
from .llm import Cancelled, LLMError, context_limit_from_error
from .prompts import build_subagent_prompt, build_system_prompt
from .router import ModelManager, NoModelAvailable
from .secrets_guard import SecretGuard
from .savings import add_to_totals, cost_usd, format_usd
from .session import Session
from .shell import Shell, truncate_middle
from .taskclass import classify
from .textproto import TextToolDisplayFilter, parse_json_args, to_text_protocol
from .tools import build_tools, is_dangerous, read_only_tools
from .tools.base import MAX_TOOL_OUTPUT, ToolContext, ToolError

MULTI_WORD_CMDS = {"npm", "npx", "pnpm", "yarn", "bun", "git", "python", "python3", "py", "pip", "pip3", "node",
                   "cargo", "go", "dotnet", "uv", "poetry", "deno", "docker", "make", "mvn", "gradle", "php",
                   "composer", "flutter", "dart", "rustup", "conda"}

# "always allow" works per simple command: split where the shell starts a new one (newline and `&` included)
CMD_SPLIT_RE = re.compile(r"&&|\|\||[;|&\r\n]")
# substitutions, redirections, groups and NAME=value prefixes can hide another command: never remembered
CMD_COMPLEX_RE = re.compile(r"[`<>(){}]|(?:^|[;|&\r\n])\s*\w+=")

# providers whose servers accept (and whose chat templates use) reasoning_content in assistant history
REASONING_PASSBACK_PROVIDERS = {"nvidia"}

SUMMARY_PROMPT = """Summarize the coding session transcript below so the work can continue seamlessly in a \
fresh context. Include:
1. The user's goals and requests (quote key requirements exactly).
2. Important decisions, constraints and user preferences.
3. Files created/modified and what each contains or what changed (paths!).
4. Current state: what works, what was tested, errors seen and how they were resolved.
5. What remains to be done / the exact next step.
Be specific and complete but concise (max ~1200 words). Output only the summary.

TRANSCRIPT:
"""


def _content_chars(content: Any) -> int:
    if isinstance(content, list):
        n = 0
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                n += len(part.get("text") or "")
            else:
                n += 4000  # an image costs roughly 1-1.5k tokens
        return n
    return len(str(content or ""))


def has_images(messages: List[Dict[str, Any]]) -> bool:
    for m in messages:
        c = m.get("content")
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in c):
            return True
    return False


def strip_images(messages: List[Dict[str, Any]], note: str = "[image was shown earlier]") -> None:
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            texts = []
            for p in c:
                if isinstance(p, dict) and p.get("type") == "text":
                    texts.append(p.get("text") or "")
                else:
                    texts.append(note)
            m["content"] = "\n".join(t for t in texts if t)


def _msg_chars(m: Dict[str, Any]) -> int:
    n = _content_chars(m.get("content"))
    for tc in m.get("tool_calls") or []:
        n += len(tc.get("function", {}).get("arguments", "")) + 30
    return n + 12


def normalize_messages(messages: List[Dict[str, Any]], reasoning_passback: bool = False) -> List[Dict[str, Any]]:
    """Return a copy of the history that every OpenAI-compatible provider accepts:
    tool results always follow their assistant tool call, no user message directly after a tool
    result, no consecutive user messages, no empty assistant messages. Private keys (starting with '_')
    are removed; with reasoning_passback, the current turn's reasoning is sent back as reasoning_content
    (thinking models such as Kimi / GLM / DeepSeek work better in multi-step tool use when they see it)."""
    out: List[Dict[str, Any]] = []
    open_ids: set = set()
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    for idx, m in enumerate(messages):
        role = m.get("role")
        mm = {k: v for k, v in m.items() if not k.startswith("_")}
        if reasoning_passback and role == "assistant" and idx > last_user and m.get("_reasoning") \
                and mm.get("tool_calls"):
            mm["reasoning_content"] = m["_reasoning"]
        if role == "assistant":
            if mm.get("content") is None:
                mm["content"] = ""
            if not mm.get("tool_calls") and not str(mm.get("content")).strip():
                mm["content"] = "(no response)"
            if not mm.get("tool_calls"):
                mm.pop("tool_calls", None)
            if out and out[-1].get("role") == "assistant" and not out[-1].get("tool_calls"):
                out.append({"role": "user", "content": "(continue)"})
            open_ids = {tc.get("id") for tc in mm.get("tool_calls") or []}
            out.append(mm)
        elif role == "tool":
            if mm.get("tool_call_id") in open_ids:
                out.append(mm)
            else:  # orphaned result (e.g. after compaction): keep the information as plain text
                txt = f"[earlier tool result]\n{mm.get('content') or ''}"
                if out and out[-1].get("role") == "user":
                    out[-1] = {**out[-1], "content": str(out[-1].get("content") or "") + "\n\n" + txt}
                else:
                    if out and out[-1].get("role") == "tool":
                        out.append({"role": "assistant", "content": "(continuing)"})
                    out.append({"role": "user", "content": txt})
        elif role == "user":
            open_ids = set()
            if out and out[-1].get("role") == "tool":
                out.append({"role": "assistant", "content": "(stopped here)"})
            if out and out[-1].get("role") == "user" and isinstance(out[-1].get("content"), str) \
                    and isinstance(mm.get("content"), str):
                out[-1] = {**out[-1], "content": out[-1]["content"] + "\n\n" + mm["content"]}
            else:
                out.append(mm)
        else:
            out.append(mm)
    # assistant tool calls that never got a result (should not happen, but never send a broken history)
    fixed: List[Dict[str, Any]] = []
    for i, m in enumerate(out):
        fixed.append(m)
        if m.get("role") == "assistant" and m.get("tool_calls"):
            have = set()
            j = i + 1
            while j < len(out) and out[j].get("role") == "tool":
                have.add(out[j].get("tool_call_id"))
                j += 1
            missing = [tc for tc in m["tool_calls"] if tc.get("id") not in have]
            if missing and j == i + 1:
                for tc in missing:
                    fixed.append({"role": "tool", "tool_call_id": tc.get("id"),
                                  "name": tc.get("function", {}).get("name", ""), "content": "(no result)"})
    # patch results missing in the middle of a batch
    result: List[Dict[str, Any]] = []
    for i, m in enumerate(fixed):
        result.append(m)
        if m.get("role") == "assistant" and m.get("tool_calls"):
            ids = [tc.get("id") for tc in m["tool_calls"]]
            j = i + 1
            present = set()
            while j < len(fixed) and fixed[j].get("role") == "tool":
                present.add(fixed[j].get("tool_call_id"))
                j += 1
            if present and present != set(ids):
                for tc in m["tool_calls"]:
                    if tc.get("id") not in present:
                        result.append({"role": "tool", "tool_call_id": tc.get("id"),
                                       "name": tc.get("function", {}).get("name", ""), "content": "(no result)"})
    return result


def _tool_source(tc: Dict[str, Any]) -> str:
    """Where a tool result came from (the file for read_file, else the tool), for the secret guard's notices."""
    fn = tc.get("function") or {}
    args, _ = parse_json_args(fn.get("arguments"))
    if isinstance(args, dict) and args.get("path"):
        return str(args["path"])
    return str(fn.get("name") or "a tool")


class Agent:
    def __init__(self, cfg: Dict[str, Any], mm: ModelManager, ui: Any, cwd: Path, session: Session,
                 shell: Shell):
        self.cfg = cfg
        self.mm = mm
        self.ui = ui
        self.cwd = cwd
        self.guard = SecretGuard(cfg, notice=ui.notice, ask=getattr(ui, "ask_yes_no", None))
        mm.guard = self.guard
        self.session = session
        self.shell = shell
        self.tools = build_tools(shell.description)
        if not cfg.get("web_tools", True):
            self.tools = {k: v for k, v in self.tools.items() if v.category != "web"}
        self.ctx = ToolContext(cwd=cwd, cfg=cfg, shell=shell, ui=ui, agent=self)
        self.ctx.todos = session.todos
        self.mode = cfg.get("mode", "default")
        if self.mode not in ("default", "accept-edits", "yolo", "plan"):
            self.mode = "default"
        self.env_cache: Dict[str, str] = {}
        self.repo_map = ""
        self.allowed_prefixes: set = set()
        self.allowed_tools: set = set()
        self.allow_all_edits = False
        self.allow_all_shell = False
        self.tool_failure: Optional[str] = None  # last execute_tool: "bad_tool_call" | "edit_miss" | None
        self.check_choice = ""  # auto-check this session: "" (run, asking when needed) | "no" (off)
        self.check_approved = ""  # the exact check command the user said "always" to (a changed command asks again)
        self.tool_error = False  # last execute_tool failed in a way worth learning from (tool error, failed command)
        self.errors = lessons.ErrorTracker()
        self.lesson_reasons: List[str] = []  # repeated errors waiting for learn_lessons()
        # plan 22: (model key, task) of the last finished turn, judged by what the user does next
        self.pending_outcome: Optional[Tuple[str, Optional[str]]] = None
        self._turn_check: Optional[str] = None  # this turn's auto-check: "passed" | "failed" | None (not run)
        self.task_text: Optional[str] = None  # what the user typed for the next turn (for the task type)
        self._system_chars = 12000
        self._partial = ""
        self._filter: Optional[TextToolDisplayFilter] = None
        self._gitcp: Optional[checkpoints.GitCheckpoints] = None
        self._turn_prompt = ""
        self._turn_cp: Optional[int] = None    # git checkpoint taken before this turn's first change (plan 16)
        self._cp_tried = False
        self.last_checkpoint: Optional[int] = None  # the last turn's checkpoint, when it changed files
        self.interrupted = False  # the last run_turn ended with Ctrl+C / Esc
        self._skills: Optional[Dict[str, Any]] = None
        self.active_skills: Dict[str, str] = {}  # skill name -> its text, in the system prompt (plan 18)

    @property
    def session(self) -> Session:
        return self._session

    @session.setter
    def session(self, s: Session) -> None:
        self._session = s
        s.scrub = self.guard.scrub  # session files never contain secrets

    def skills(self, refresh: bool = False) -> Dict[str, Any]:
        """Installed skills (built-in, ~/.freecode/skills, .freecode/skills), cached until the next turn."""
        if self._skills is None or refresh:
            try:
                self._skills = skills.discover(self.cwd)
            except OSError as e:
                log(f"skills: {e}")
                self._skills = {}
        return self._skills

    def activate_skill(self, name: str, why: str = "") -> str:
        """Load a skill's full text into the system prompt. Raises KeyError for an unknown name."""
        name = name.strip().lower()
        sk = self.skills().get(name)
        if sk is None:
            raise KeyError(name)
        if name not in self.active_skills:
            self.active_skills[name] = sk.text()
            self.ui.info(f"  using skill: {name}" + (f" ({why})" if why else ""))
        return self.active_skills[name]

    def git_checkpoints(self) -> Optional[checkpoints.GitCheckpoints]:
        """Checkpoints for the project folder (None when turned off); `.available` is False outside a git repo."""
        if not self.cfg.get("git_checkpoints", True):
            return None
        if self._gitcp is None or self._gitcp.cwd != self.cwd:
            self._gitcp = checkpoints.GitCheckpoints(self.cwd)
        return self._gitcp

    def _checkpoint_before_change(self) -> None:
        """Before the first edit or command of a turn: snapshot the working tree as a hidden git checkpoint."""
        if self._cp_tried:
            return
        self._cp_tried = True
        gc = self.git_checkpoints()
        if gc is not None and gc.available:
            self._turn_cp = checkpoints.safe(gc.create, self._turn_prompt)

    def _finish_checkpoint(self) -> None:
        n, self._turn_cp = self._turn_cp, None
        self.last_checkpoint = None
        gc = self._gitcp
        if n is None or gc is None:
            return
        files = checkpoints.safe(gc.finish, n, self._turn_prompt, default=[])
        if files:
            self.last_checkpoint = n

    # ------------------------------------------------------------------ prompts & messages
    def active_tools(self) -> Dict[str, Any]:
        if self.mode == "plan":
            return {k: v for k, v in self.tools.items() if v.category in ("read", "web", "meta")}
        return self.tools

    def tool_schemas(self, tools: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [t.schema() for t in tools.values()]

    def refresh_env(self) -> None:
        self.env_cache.clear()

    def system_prompt(self, text_mode: bool, cand: Any = None) -> str:
        schemas = None
        if text_mode:
            schemas = json.dumps([t.schema()["function"] for t in self.active_tools().values()], indent=1)
        p = build_system_prompt(self.cwd, self.shell.description, self.mode, schemas, self.env_cache, self.repo_map,
                                variants.active(self.cfg, cand),
                                skills.prompt_section(self.skills(), self.active_skills))
        self._system_chars = len(p)
        return p

    def build_messages(self, cand: Any, text_mode: bool) -> List[Dict[str, Any]]:
        msgs: List[Dict[str, Any]] = [{"role": "system", "content": self.system_prompt(text_mode, cand)}]
        passback = (not text_mode and cand is not None and cand.provider in REASONING_PASSBACK_PROVIDERS
                    and cand.provider not in self.mm.no_reasoning_passback)
        msgs += normalize_messages(self.session.messages, reasoning_passback=passback)
        if text_mode:
            msgs = to_text_protocol(msgs)
        return msgs

    def refresh_map(self, text: str = "") -> str:
        """Rebuild the project map (start of each turn); files named in text are ranked first."""
        try:
            budget = int(self.cfg.get("repo_map_tokens", repomap.DEFAULT_TOKENS) or 0)
            self.repo_map = repomap.build(self.cwd, text, budget)
        except Exception as e:  # the map is a hint; never block a turn
            log(f"repo map error: {type(e).__name__}: {e}")
            self.repo_map = ""
        return self.repo_map

    # ------------------------------------------------------------------ context size
    def estimate_tokens(self) -> int:
        chars = self._system_chars + sum(_msg_chars(m) for m in self.session.messages)
        chars += 6000  # tool schemas
        return int(chars / 3.3)

    def context_limit(self) -> int:
        cand = self.mm.last_used or self.mm.current()
        model_ctx = cand.context if cand else 128000
        budget = min(int(self.cfg.get("max_context_tokens") or 110000), model_ctx)
        out_tokens = int(self.cfg.get("max_output_tokens") or 16384)
        if cand is not None:
            out_tokens = self.mm.max_tokens.get(cand.key, out_tokens)
        reserve = min(out_tokens, budget // 4)
        return max(6000, budget - reserve)

    def context_percent(self) -> int:
        return min(999, int(100 * self.estimate_tokens() / max(1, self.context_limit())))

    def maybe_compact(self) -> None:
        limit = self.context_limit()
        if self.estimate_tokens() < 0.8 * limit:
            return
        self.trim_old_outputs(keep_last=8)
        if self.estimate_tokens() < 0.7 * limit:
            self.ui.info("  (trimmed old tool outputs to save context)")
            return
        self.compact()

    def trim_old_outputs(self, keep_last: int = 8) -> None:
        msgs = self.session.messages
        for m in msgs[:-keep_last] if len(msgs) > keep_last else []:
            c = m.get("content")
            if m.get("role") == "tool" and isinstance(c, str) and len(c) > 700:
                m["content"] = c[:350] + "\n...[old output trimmed to save context]...\n" + c[-250:]
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", {})
                raw = fn.get("arguments", "")
                if len(raw) > 1500:
                    args, _ = parse_json_args(raw)
                    if isinstance(args, dict):
                        for k, v in list(args.items()):
                            if isinstance(v, str) and len(v) > 600:
                                args[k] = v[:300] + "\n...[trimmed from history; the file on disk has the full text]"
                        fn["arguments"] = json.dumps(args, ensure_ascii=False)

    def _transcript(self, msgs: List[Dict[str, Any]], max_chars: int) -> str:
        parts = []
        for m in msgs:
            role = m.get("role")
            c = m.get("content") or ""
            if isinstance(c, list):
                c = "\n".join(p.get("text", "") if isinstance(p, dict) and p.get("type") == "text" else "[image]"
                              for p in c)
            c = str(c)
            if role == "tool":
                parts.append(f"[tool result {m.get('name', '')}]\n{truncate_middle(c, 1500)}")
            elif role == "assistant":
                s = f"[assistant]\n{truncate_middle(c, 4000)}" if c.strip() else "[assistant]"
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    s += f"\n-> {fn.get('name')}({truncate_middle(fn.get('arguments', ''), 600)})"
                parts.append(s)
            else:
                parts.append(f"[{role}]\n{truncate_middle(c, 6000)}")
        text = "\n\n".join(parts)
        if len(text) > max_chars:
            text = truncate_middle(text, max_chars)
        return text

    def compact(self, instructions: str = "", force: bool = False) -> bool:
        msgs = self.session.messages
        if len(msgs) < 3:
            if force:
                self.ui.info("  Nothing to compact yet.")
            return False
        limit = self.context_limit()
        keep_budget_chars = int(0.25 * limit * 3.3)
        i = len(msgs)
        acc = 0
        while i > 0:
            c = _msg_chars(msgs[i - 1])
            if acc + c > keep_budget_chars:
                break
            acc += c
            i -= 1
        if force and i <= 1:
            i = max(1, len(msgs) - 2)
        while i < len(msgs) and msgs[i].get("role") == "tool":
            i += 1
        if i <= 1 and not force:
            self.trim_old_outputs(keep_last=2)
            return False
        head, tail = msgs[:i], msgs[i:]
        if not head:
            return False
        model_ctx_chars = int(limit * 3.3 * 0.6)
        transcript = self._transcript(head, max(20000, model_ctx_chars))
        prompt = SUMMARY_PROMPT + transcript
        if instructions:
            prompt += f"\n\nAdditional instructions for the summary: {instructions}"
        summary = None
        try:
            with self.ui.spinner("Compacting conversation..."):
                res, _ = self.mm.call(
                    lambda cand, tm: [{"role": "system", "content": "You write precise engineering summaries."},
                                      {"role": "user", "content": prompt}],
                    None, [], lambda k, v: None, self.ctx.cancel, max_tokens=3000)
            summary = (res.get("content") or "").strip()
        except (LLMError, NoModelAvailable) as e:
            self.ui.notice(f"Summary failed ({e}); dropping oldest messages instead.")
        if not summary:
            summary = "(Earlier conversation was dropped to save context. Files on disk reflect the work done.)"
        new: List[Dict[str, Any]] = [{"role": "user", "content":
                                      "[Summary of the earlier conversation - it was compacted to save context]\n\n"
                                      + summary + ("\n\nContinue the current task." if tail else "")}]
        if tail and tail[0].get("role") == "user":
            new.append({"role": "assistant", "content": "Got it - I have the context from the summary."})
        elif not tail:
            new.append({"role": "assistant", "content": "Got it - I have the context from the summary."})
        self.session.messages[:] = new + tail
        self.ui.info(f"  (conversation compacted: {len(head)} messages summarized)")
        return True

    # ------------------------------------------------------------------ model call
    def _on_event(self, kind: str, payload: Any) -> None:
        if kind == "text":
            shown = self._filter.feed(payload) if self._filter else payload
            self._partial += payload
            if shown:
                self.ui.stream_text(shown)
        elif kind == "reasoning":
            self.ui.stream_reasoning(payload)
        elif kind == "tool_start":
            self.ui.stream_tool_hint(payload)
        elif kind == "tool_delta":
            name, n = payload
            self.ui.stream_tool_hint(name, n)
        elif kind == "model":
            self._filter = TextToolDisplayFilter()
            self.ui.set_model(payload.id.split("/")[-1])
        elif kind == "reset":
            self.ui.stream_reset()
            self._partial = ""

    def call_model(self) -> Tuple[Dict[str, Any], Any]:
        tools = self.active_tools()
        self._partial = ""
        vision = has_images(self.session.messages)
        if vision and not self.mm.has_vision():
            strip_images(self.session.messages, "[image omitted: no vision-capable model is available]")
            self.ui.notice("No vision-capable model available, so the image was not sent (try adding a Gemini key).")
            vision = False
        self.ui.stream_start()
        try:
            res, cand = self.mm.call(self.build_messages, self.tool_schemas(tools), list(tools.keys()),
                                     self._on_event, self.ctx.cancel, vision=vision)
            if self._filter:
                rest = self._filter.flush()
                if rest:
                    self.ui.stream_text(rest)
        finally:
            self.ui.stream_end()
        return res, cand

    # ------------------------------------------------------------------ permissions
    @staticmethod
    def command_prefix(cmd: str) -> str:
        words = cmd.strip().split()
        if not words:
            return ""
        first = words[0].lower()
        if first in MULTI_WORD_CMDS and len(words) > 1 and not words[1].startswith("-"):
            return f"{first} {words[1].lower()}"
        return first

    def _prefixes(self, cmd: str) -> List[str]:
        """The prefix of every part of a command; empty when it is too complex to remember safely."""
        cmd = re.sub(r"\d?>&\d(?=[\s;|&]|$)", " ", cmd)  # 2>&1 is harmless
        if CMD_COMPLEX_RE.search(cmd):
            return []
        return sorted({self.command_prefix(p) for p in CMD_SPLIT_RE.split(cmd) if p.strip()})

    def _prefix_allowed(self, cmd: str) -> bool:
        prefixes = self._prefixes(cmd)
        return bool(prefixes) and all(p in self.allowed_prefixes for p in prefixes)

    def check_permission(self, tool: Any, args: Dict[str, Any]) -> Tuple[bool, str]:
        cat = tool.category
        if cat in ("read", "meta", "web"):
            return True, ""
        if self.mode == "plan":
            return False, ("Plan mode is active: editing files and running commands is disabled. Finish your "
                           "investigation and present the plan for approval.")
        if cat == "shell":
            cmd = str(args.get("command", ""))
            dangerous = is_dangerous(cmd)
            if not dangerous and (self.mode == "yolo" or self.allow_all_shell or self._prefix_allowed(cmd)):
                return True, ""
            prefixes = self._prefixes(cmd)
            label = ("always allow " + ", ".join(f"'{p}'" for p in prefixes) + " commands this session"
                     if prefixes else "yes, just this once (too complex to always allow)")
            decision, fb = self.ui.ask_permission("shell", tool.title(args), tool.preview(args, self.ctx),
                                                  dangerous=dangerous, always_label=label)
            if decision == "always":
                self.allowed_prefixes.update(prefixes)
            if decision in ("yes", "always"):
                return True, ""
            return False, fb
        if cat == "edit":
            outside = tool.touches_outside(args, self.ctx)
            if self.mode == "yolo" or ((self.mode == "accept-edits" or self.allow_all_edits) and not outside):
                return True, ""
            try:
                preview = tool.preview(args, self.ctx)
            except ToolError:
                return True, ""  # let run() report the error to the model
            decision, fb = self.ui.ask_permission("edit", tool.title(args), preview, outside=outside)
            if decision == "always":
                self.allow_all_edits = True
            if decision in ("yes", "always"):
                return True, ""
            return False, fb
        if cat == "mcp":
            if self.mode == "yolo" or tool.name in self.allowed_tools:
                return True, ""
            decision, fb = self.ui.ask_permission("mcp", tool.title(args), tool.preview(args, self.ctx))
            if decision == "always":
                self.allowed_tools.add(tool.name)
            if decision in ("yes", "always"):
                return True, ""
            return False, fb
        return True, ""

    # ------------------------------------------------------------------ tool execution
    def execute_tool(self, tc: Dict[str, Any], tools: Dict[str, Any], ask: bool = True,
                     quiet: bool = False) -> str:
        self.tool_failure = None
        self.tool_error = False
        fn = tc.get("function", {})
        name = str(fn.get("name", "")).strip()
        tool = tools.get(name)
        if tool is None:
            # tolerate namespaced names like "functions.read_file"
            short = name.split(".")[-1].split(":")[-1]
            tool = tools.get(short)
            if tool is None:
                self.tool_failure = "bad_tool_call"
                events.tool_error("(unknown tool)", "unknown tool", self._model_key())
                msg = f"Error: unknown tool '{name}'. Available tools: {', '.join(tools)}"
                if not quiet:
                    self.ui.tool_start(name or "(unnamed tool)")
                    self.ui.tool_result(msg, error=True)
                return msg
        args, err = parse_json_args(fn.get("arguments"))
        if not err and args is not None and tool.category == "edit":
            args = self.guard.restore(args)  # the model saw [SECRET:...] placeholders: write the real values
        if err or args is None:
            self.tool_failure = "bad_tool_call"
            events.tool_error(tool.name, "invalid JSON arguments", self._model_key())
            if not quiet:
                self.ui.tool_start(tool.name)
                self.ui.tool_result("invalid arguments", error=True)
            return (f"Error: {err}. Re-send the tool call with valid JSON arguments. If you were writing a "
                    "very large file, split it into smaller pieces (write_file then edit_file to append).")
        title = tool.title(args)
        if quiet:
            self.ui.info(f"    - {title}")
        else:
            self.ui.tool_start(title)
        if ask:
            ok, feedback = self.check_permission(tool, args)
            if not ok:
                if not quiet:
                    self.ui.tool_result("Denied by user" + (f": {feedback}" if feedback else ""), error=True)
                msg = "The user denied this tool call."
                if feedback:
                    msg += f" The user says: {feedback}"
                else:
                    msg += " Ask the user how they want to proceed if unclear."
                return msg
        if tool.category in ("edit", "shell"):
            self._checkpoint_before_change()
        try:
            result = tool.run(args, self.ctx)
        except ToolError as e:
            self.tool_error = True
            events.tool_error(tool.name, e, self._model_key())
            if "old_string was not found" in str(e):
                self.tool_failure = "edit_miss"
            if not quiet:
                self.ui.tool_result(str(e).split("\n")[0], error=True)
            return f"Error: {e}"
        except (KeyboardInterrupt, Cancelled):
            raise
        except Exception as e:
            tb = traceback.format_exc(limit=3)
            events.log_event("crash", error=type(e).__name__, at=events.where(e.__traceback__),
                             context=f"tool {tool.name}", model=self._model_key())
            if not quiet:
                self.ui.tool_result(f"internal error: {type(e).__name__}: {e}", error=True)
            return f"Error: tool crashed: {type(e).__name__}: {e}\n{tb[-1500:]}"
        self.tool_error = result.is_error
        if not quiet:
            self.ui.tool_result(result.summary, error=result.is_error, display=result.display)
        return truncate_middle(result.output, MAX_TOOL_OUTPUT)

    # ------------------------------------------------------------------ main loop
    def run_turn(self, user_text: str, images: Optional[List[Dict[str, Any]]] = None) -> None:
        self.ctx.cancel.clear()
        self.interrupted = False
        msgs = self.session.messages
        if images:
            msgs.append({"role": "user", "content": [{"type": "text", "text": user_text}] + images})
        else:
            msgs.append({"role": "user", "content": user_text})
        if not self.session.title:
            self.session.title = re.sub(r"\s+", " ", user_text)[:70]
        self.guard.scan(user_text, "your message")
        self._turn_prompt = self.guard.scrub(user_text)  # also the checkpoint's label: no secrets in .git
        self._turn_cp, self._cp_tried = None, False
        for sk in skills.matching(user_text, self.skills(refresh=True), skip=set(self.active_skills)):
            self.activate_skill(sk.name, "matches your request")
        self.ctx.checkpoints.begin_turn(user_text)
        self.refresh_map(user_text)
        try:
            typed, self.task_text = self.task_text or user_text, None  # without notes the REPL put in front
            guess = classify(typed, bool(images), self.mm.task)
            self.mm.task = classifier.refine(guess, typed, self.cfg).task  # the router's cached model answer
        except Exception:
            self.mm.task = None
        turn_start = time.time()
        self._turn_check = None
        req_start = self.mm.usage.get("requests", 0)
        usage_start = dict(self.mm.usage)
        max_steps = int(self.cfg.get("max_steps_per_turn") or 80)
        recent: List[str] = []
        empty_retries = 0
        nudges = 0
        check_rounds = 0
        steps = 0
        try:
            while True:
                steps += 1
                if steps > max_steps:
                    self._gave_up("max_steps")
                    self.ui.notice(f"Stopped after {max_steps} steps (max_steps_per_turn). Say 'continue' to go on.")
                    break
                self.maybe_compact()
                try:
                    res, cand = self.call_model()
                except LLMError as e:
                    if e.kind == "context_length":
                        real = context_limit_from_error(e.message)
                        if e.cand is not None:
                            if real:
                                e.cand.context = min(e.cand.context, real)
                            else:
                                e.cand.context = max(8000, int(e.cand.context * 0.6))
                            self.mm.last_used = e.cand
                        self.ui.notice("Conversation too long for this model; compacting and retrying.")
                        self.trim_old_outputs(keep_last=4)
                        self.compact()
                        res, cand = self.call_model()
                    else:
                        raise
                content = res.get("content") or ""
                calls = res.get("tool_calls") or []
                if not content.strip() and not calls:
                    if cand is not None and res.get("finish_reason") != "length":
                        modelstats.downgrade(cand.key, "empty", self.mm.task)
                    empty_retries += 1
                    if empty_retries <= 2:
                        if res.get("finish_reason") == "length":
                            msgs.append({"role": "assistant", "content": "(thinking ran out of tokens)"})
                            msgs.append({"role": "user", "content": "Continue. Be more concise in your reasoning."})
                        continue
                    self._gave_up("empty_response")
                    self.ui.notice("The model returned an empty response.")
                    break
                msg: Dict[str, Any] = {"role": "assistant", "content": content}
                if calls:
                    msg["tool_calls"] = calls
                    reasoning = res.get("reasoning") or ""
                    if reasoning.strip():
                        msg["_reasoning"] = truncate_middle(reasoning, 8000)
                msgs.append(msg)
                if not calls:
                    if res.get("finish_reason") == "length":
                        self.ui.notice("Response was cut off (output token limit). Say 'continue' to resume.")
                        break
                    nudge = self._nudge(content, steps) if nudges < 2 and self.mode != "plan" else None
                    if nudge:
                        nudges += 1
                        msgs.append({"role": "user", "content": nudge})
                        self.ui.info("  (auto-continue)")
                        continue
                    if self._auto_check(check_rounds):
                        check_rounds += 1
                        continue
                    break
                truncated = res.get("finish_reason") == "length"
                tools = self.active_tools()
                bad: Optional[str] = None  # the learning router counts at most one failure per response
                for i, tc in enumerate(calls):
                    if self.ctx.cancel.is_set():
                        raise Cancelled()
                    out = self.execute_tool(tc, self.tools if tc["function"]["name"] in self.tools else tools)
                    if truncated and i == len(calls) - 1 and out.startswith("Error"):
                        out += ("\nNOTE: your previous response hit the output token limit, so this tool call "
                                "was cut off. Write large files in several smaller steps.")
                    bad = bad or self.tool_failure
                    self.guard.scan(out, _tool_source(tc))
                    if self.tool_error:
                        self._note_error(tc, out)
                    sig = tc["function"]["name"] + ":" + tc["function"].get("arguments", "")
                    recent.append(sig)
                    if len(recent) >= 3 and recent[-1] == recent[-2] == recent[-3]:
                        bad = bad or "loop"
                        events.log_event("loop", tool=tc["function"]["name"], model=self._model_key())
                        out += ("\n\n[Note: you have made this exact same call 3 times in a row. Stop repeating it "
                                "and try a different approach, or explain the problem to the user.]")
                    msgs.append({"role": "tool", "tool_call_id": tc["id"], "name": tc["function"]["name"],
                                 "content": out})
                if bad and cand is not None:
                    modelstats.downgrade(cand.key, bad, self.mm.task)
                self.session.save()
            self._turn_finished(req_start)
        except (KeyboardInterrupt, Cancelled):
            self.ctx.cancel.set()
            self.interrupted = True
            self._repair_after_interrupt()
            self.ui.notice("Interrupted. What should I do instead?")
        except NoModelAvailable as e:
            self._gave_up("no_model")
            self._repair_after_interrupt()
            self.ui.error(str(e))
            self.ui.info("  Tip: /models to see options, /model to pick one, /doctor to test your keys.")
        except LLMError as e:
            self._gave_up(f"model_error {e.kind}")
            self._repair_after_interrupt()
            self.ui.error(f"Model error: {e.short()}")
        finally:
            self.ctx.cancel.clear()
            strip_images(self.session.messages)
            self.session.todos = self.ctx.todos
            self.session.usage = dict(self.mm.usage)
            self.session.save()
            self._finish_checkpoint()
            self._turn_summary(turn_start, req_start, usage_start)

    def _turn_summary(self, turn_start: float, req_start: int, usage_start: Dict[str, int]) -> None:
        elapsed = time.time() - turn_start
        stack = self.ctx.checkpoints.stack
        changed = len(stack[-1]["files"]) if stack else 0
        requests = self.mm.usage.get("requests", 0) - req_start
        saved = 0.0
        try:
            prompt = self.mm.usage.get("prompt", 0) - usage_start.get("prompt", 0)
            completion = self.mm.usage.get("completion", 0) - usage_start.get("completion", 0)
            if requests > 0:
                add_to_totals(prompt, completion, requests)
                saved = cost_usd(prompt, completion, self.cfg)
        except Exception:
            saved = 0.0
        if requests <= 0 and not changed and not self.last_checkpoint:
            return
        mins, secs = divmod(int(elapsed), 60)
        dur = f"{mins}m {secs}s" if mins else f"{secs}s"
        parts = [dur]
        if changed:
            parts.append(f"{changed} file{'s' if changed != 1 else ''} changed (/undo to revert)")
        if self.last_checkpoint:
            parts.append(f"checkpoint #{self.last_checkpoint}")
        if self.mm.last_used is not None:
            parts.append(self.mm.last_used.id.split("/")[-1])
        if saved >= 0.01:
            parts.append("≈" + format_usd(saved) + " saved")
        self.ui.info("  " + " · ".join(parts))
        bell = float(self.cfg.get("bell_after_seconds", 60) or 0)
        if bell and elapsed >= bell and getattr(self.ui, "interactive", False):
            try:
                import sys as _sys
                _sys.stdout.write("\a")
                _sys.stdout.flush()
            except Exception:
                pass

    # ------------------------------------------------------------------ turn outcomes (plan 22)
    def _turn_finished(self, req_start: int) -> None:
        """A turn that a model answered ended normally: a failing auto-check makes it bad right away; otherwise it is
        judged by what the user does next (settle_outcome)."""
        cand = self.mm.last_used
        if cand is None or self.mm.usage.get("requests", 0) <= req_start:
            return
        if self._turn_check == "failed":
            self.pending_outcome = None
            modelstats.record_outcome(cand.key, self.mm.task, False)
        else:
            self.pending_outcome = (cand.key, self.mm.task)

    def settle_outcome(self, good: bool) -> None:
        """The user moved on (good), or corrected / undid / rolled back the last turn (bad)."""
        pending, self.pending_outcome = self.pending_outcome, None
        if pending is not None:
            modelstats.record_outcome(pending[0], pending[1], good)

    def _must_ask_check(self, cmd: str, dangerous: bool) -> bool:
        """Ask before running the auto-check? A command from the project's files (a `check:` line in FREECODE.md, or
        a detected `npm test` / pytest) runs code that the model or a cloned repository may have written, so
        accept-edits asks for it too; a command the user set (/check <command>, config.json) runs without asking.
        "always" covers that exact command only: when FREECODE.md changes it, FreeCode asks again."""
        if dangerous:
            return True
        if self.mode == "yolo" or cmd == self.check_approved:
            return False
        if self.mode == "default":
            return True
        return not autocheck.set_by_user(self.cfg.get("auto_check", "auto"))

    def _auto_check(self, rounds: int) -> bool:
        """After the final answer of a turn that changed files, run the project's check. Returns True when a
        failure was handed back to the model (the loop continues), False when the turn is done."""
        stack = self.ctx.checkpoints.stack
        if self.mode == "plan" or self.check_choice == "no" or not stack or not stack[-1]["files"]:
            return False
        cmd = autocheck.resolve(self.cfg.get("auto_check", "auto"), self.cwd)
        if not cmd:
            return False
        dangerous = is_dangerous(cmd)
        if self._must_ask_check(cmd, dangerous):
            decision, _ = self.ui.ask_permission(
                "check", f"Run `{cmd}` after edits?",
                ("command", cmd, "automatic check: runs when a turn changed files (/check off to stop)"),
                dangerous=dangerous, always_label="always run this command after edits this session")
            if decision == "no":
                self.check_choice = "no"
                return False
            if decision == "always":
                self.check_approved = cmd
        with self.ui.spinner(f"checking: {cmd}"):
            res = autocheck.run(self.shell, cmd, self.cwd, self.ctx.cancel)
        name = autocheck.label(cmd)
        if res["status"] == "passed":
            self._turn_check = "passed"
            self.ui.check_line(f"check passed ({name}, {res['seconds']:.1f}s)", True)
            return False
        if res["status"] == "timeout":
            self.ui.notice(f"check `{cmd}` timed out after {int(autocheck.CHECK_TIMEOUT)}s - not checked")
            return False
        if res["status"] == "unavailable":
            self.check_choice = "no"
            self.ui.notice(f"check skipped: `{cmd}` is not available here (set one with /check <command>)")
            return False
        if rounds < autocheck.MAX_FIX_ROUNDS:
            self.ui.check_line(f"check failed - fixing ({rounds + 1}/{autocheck.MAX_FIX_ROUNDS})", False)
            self.session.messages.append({"role": "user",
                                          "content": autocheck.failure_message(cmd, res["output"])})
            return True
        self._turn_check = "failed"
        self._gave_up("check_still_failing")
        self.ui.error(f"check still failing after {autocheck.MAX_FIX_ROUNDS} fix rounds: {cmd}")
        self.ui.info("\n".join("    " + line for line in res["output"].splitlines()[-15:]))
        return False

    # ------------------------------------------------------------------ failure reports (events.py)
    def _model_key(self) -> Optional[str]:
        cand = self.mm.last_used
        return cand.key if cand is not None else None

    def _gave_up(self, reason: str) -> None:
        events.log_event("gave_up", reason=reason, model=self._model_key(), task=self.mm.task)

    # ------------------------------------------------------------------ lessons memory
    def _note_error(self, tc: Dict[str, Any], out: str) -> None:
        name = tc["function"]["name"]
        args, _ = parse_json_args(tc["function"].get("arguments"))
        if self.errors.note(name, args or {}, out):
            tool_title = name
            tool = self.tools.get(name)
            if tool is not None and args:
                try:
                    tool_title = tool.title(args)
                except Exception:
                    pass
            first = out.strip().splitlines()[0] if out.strip() else "(no output)"
            if name == "shell":  # "Exit code: N" alone says little; show the end of the output
                first = " / ".join(l.strip() for l in out.strip().splitlines()[-3:])
            self.lesson_reasons.append(f"The same tool error happened twice this session: {tool_title} -> "
                                       f"{truncate_middle(first, 400)}")

    def learn_lessons(self, user_text: str, had_history: bool) -> None:
        """After a REPL turn: turn a correction by the user or a repeated tool error into a one-line lesson,
        offer it (`Remember ...? [y/n/edit]`, saved without asking in yolo mode) and save it."""
        reasons = []
        if had_history and lessons.is_correction(user_text):
            reasons.append(f'The user corrected you: "{truncate_middle(user_text.strip(), 600)}"')
        reasons += self.lesson_reasons
        self.lesson_reasons = []
        for reason in reasons[:2]:
            found = self._write_lesson(reason)
            if not found:
                continue
            scope, text = found
            where = "~/.freecode/lessons.md" if scope == "personal" else lessons.PROJECT_FILE
            if self.mode != "yolo":
                ask = getattr(self.ui, "ask_lesson", None)
                text = ask(text, where) if ask and getattr(self.ui, "interactive", False) else None
                if not text:
                    continue
            try:
                status, path = lessons.add(scope, self.cwd, text, merge=self._merge_lessons)
            except OSError as e:
                self.ui.error(f"could not save the lesson: {e}")
                continue
            if status == "duplicate":
                self.ui.info("  (already a lesson - not saved twice)")
            elif status in ("added", "merged"):
                note = " - lessons merged to stay short" if status == "merged" else ""
                self.ui.success(f'lesson saved in {where}: "{lessons.clean(text)}"{note}')

    def _ask_model(self, prompt: str, max_tokens: int, label: str) -> str:
        try:
            with self.ui.spinner(label):
                res, _ = self.mm.call(lambda cand, tm: [{"role": "user", "content": prompt}],
                                      None, [], lambda k, v: None, self.ctx.cancel, max_tokens=max_tokens)
            return (res.get("content") or "").strip()
        except (LLMError, NoModelAvailable, Cancelled, KeyboardInterrupt):
            self.ctx.cancel.clear()
            return ""

    def _write_lesson(self, reason: str) -> Optional[Tuple[str, str]]:
        transcript = self._transcript(self.session.messages[-12:], 8000)
        reply = self._ask_model(lessons.WRITE_PROMPT.format(reason=reason, transcript=transcript), 400,
                                "Writing a lesson...")
        return lessons.parse_lesson(reply)

    def _merge_lessons(self, items: List[str]) -> List[str]:
        reply = self._ask_model(lessons.MERGE_PROMPT.format(limit=20, lessons="\n".join(f"- {l}" for l in items)),
                                2000, "Merging lessons...")
        return lessons.parse_merged(reply)

    _INTENT = re.compile(r"(?:\blet me\b(?! know)|\bi'll\b(?! be\b)|\bi will\b(?! be\b)|\bi'm going to\b|"
                         r"\bnow i'll\b|\bnext,? i'll\b|\blet's\b)[^.!?\n]*[.:]?\s*$", re.I)

    def _nudge(self, content: str, steps: int) -> Optional[str]:
        """Free models sometimes stop mid-task. Return a follow-up instruction when that seems to be the case."""
        text = (content or "").strip()
        if "?" in text[-300:]:
            return None  # the model is asking the user something
        pending = [t["content"] for t in self.ctx.todos if t.get("status") != "completed"]
        if pending and steps > 1:
            items = "; ".join(pending[:6])
            return (f"Your todo list still has unfinished items: {items}. Continue working on them now using your "
                    "tools. If you are blocked or need a decision from me, say so explicitly. If they are actually "
                    "done, update the todo list.")
        last = text.split("\n")[-1].strip() if text else ""
        if last.endswith(":") or (self._INTENT.search(last) and len(last) < 300):
            return "Continue - go ahead and do that now using your tools."
        return None

    def _repair_after_interrupt(self) -> None:
        """Make sure every assistant tool call has a matching tool result, keep partial text."""
        msgs = self.session.messages
        if self._partial.strip() and (not msgs or msgs[-1].get("role") != "assistant"):
            if msgs and msgs[-1].get("role") in ("user", "tool"):
                msgs.append({"role": "assistant", "content": self._partial + "\n[interrupted by user]"})
        self._partial = ""
        # find last assistant with tool calls and ensure results exist
        for idx in range(len(msgs) - 1, -1, -1):
            m = msgs[idx]
            if m.get("role") == "assistant" and m.get("tool_calls"):
                have = {x.get("tool_call_id") for x in msgs[idx + 1:] if x.get("role") == "tool"}
                for tc in m["tool_calls"]:
                    if tc["id"] not in have:
                        msgs.append({"role": "tool", "tool_call_id": tc["id"], "name": tc["function"]["name"],
                                     "content": "Interrupted by the user before this ran."})
                break
            if m.get("role") == "user":
                break
        # a conversation must not end with a dangling user message followed by nothing else
        if msgs and msgs[-1].get("role") == "tool":
            msgs.append({"role": "assistant", "content": "(stopped - waiting for the user's instructions)"})

    # ------------------------------------------------------------------ planner + worker (plan 17)
    def turn_diff(self, max_chars: int = 12000) -> str:
        """Unified diff of the files the last turn changed (from /undo's snapshots)."""
        from .tools.files import make_diff
        stack = self.ctx.checkpoints.stack
        if not stack:
            return ""
        parts = []
        for p, old in stack[-1]["files"].items():
            path = Path(p)
            try:
                new = path.read_bytes().decode("utf-8", "replace") if path.is_file() else ""
            except OSError:
                new = ""
            before = old.decode("utf-8", "replace") if old else ""
            if before != new:
                try:
                    name = str(path.relative_to(self.cwd)).replace("\\", "/")
                except ValueError:
                    name = str(path)
                parts.append(make_diff(before, new, name))
        return truncate_middle("\n".join(parts), max_chars)

    def run_team(self, user_text: str, images: Optional[List[Dict[str, Any]]], planner: Any, worker: Any) -> None:
        """The planner (read-only tools) writes a plan, the worker carries it out, the planner reviews once."""
        ui, mm = self.ui, self.mm
        before = dict(mm.requests_by_model)
        prev_pin = mm.pinned
        ui.info(f"  ▸ team · plan: {team.short(planner)} · work: {team.short(worker)}")
        try:
            mm.pinned = planner
            self.refresh_map(user_text)
            self.guard.scan(user_text, "your message")
            plan = ""
            try:
                plan = self.run_subagent(team.PLAN_PROMPT.format(task=user_text), label=f"{team.short(planner)} plans")
            except (NoModelAvailable, LLMError) as e:
                ui.notice(f"the planner could not answer ({e}) -> single-model mode")
            except (KeyboardInterrupt, Cancelled):
                self.ctx.cancel.clear()
                ui.notice("Interrupted. What should I do instead?")
                return
            if not plan or plan.startswith("(the sub-agent returned no report)"):
                if plan:
                    ui.notice("the planner returned no plan -> single-model mode")
                mm.pinned = prev_pin
                self.run_turn(user_text, images)
                return
            ui.markdown(plan)
            mm.pinned = worker
            self.run_turn(team.WORK_PROMPT.format(task=user_text, planner=team.short(planner), plan=plan), images)
            if self.interrupted or not self.cfg.get("planner_review", True):
                return
            diff = self.turn_diff()
            if not diff:
                return
            mm.pinned = planner
            verdict = self._ask_model(team.REVIEW_PROMPT.format(task=user_text, plan=plan, diff=diff), 800,
                                      f"{team.short(planner)} reviews the change...")
            if not verdict:
                return
            if team.is_ok(verdict):
                ui.success(f"review by {team.short(planner)}: OK")
                return
            ui.info(f"  review by {team.short(planner)}: fixes needed")
            ui.markdown(verdict)
            mm.pinned = worker
            self.run_turn("A reviewer checked your change and asks for these fixes. Apply them, then run the "
                          "checks again:\n\n" + verdict)
        finally:
            mm.pinned = prev_pin
            line = team.requests_line(before, mm.requests_by_model)
            if line:
                ui.info(f"  requests per model: {line}")

    # ------------------------------------------------------------------ sub-agent
    def run_subagent(self, prompt: str, label: str = "") -> str:
        tools = read_only_tools(self.tools)
        schemas = self.tool_schemas(tools)
        msgs: List[Dict[str, Any]] = [{"role": "user", "content": prompt}]
        self.ui.info(f"  sub-agent started{': ' + label if label else ''}")

        def build(cand: Any, text_mode: bool) -> List[Dict[str, Any]]:
            sys_p = build_subagent_prompt(self.cwd, json.dumps([s["function"] for s in schemas], indent=1)
                                          if text_mode else None)
            out = [{"role": "system", "content": sys_p}] + msgs
            return to_text_protocol(out) if text_mode else out

        last = ""
        for step in range(30):
            # keep the sub-agent's context bounded
            total = sum(_msg_chars(m) for m in msgs)
            if total > self.context_limit() * 3.3 * 0.7:
                for m in msgs[1:-6]:
                    if m.get("role") == "tool" and len(str(m.get("content"))) > 500:
                        m["content"] = str(m["content"])[:400] + "\n...[trimmed]"
            with self.ui.spinner(f"sub-agent working ({step + 1})..."):
                res, _ = self.mm.call(build, schemas, list(tools.keys()), lambda k, v: None, self.ctx.cancel)
            content = res.get("content") or ""
            calls = res.get("tool_calls") or []
            last = content or last
            m: Dict[str, Any] = {"role": "assistant", "content": content}
            if calls:
                m["tool_calls"] = calls
            msgs.append(m)
            if not calls:
                break
            for tc in calls:
                out = self.execute_tool(tc, tools, ask=False, quiet=True)
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "name": tc["function"]["name"],
                             "content": out})
        else:
            last += "\n(sub-agent hit its step limit; findings may be incomplete)"
        self.ui.info("  sub-agent finished")
        return last.strip() or "(the sub-agent returned no report)"
