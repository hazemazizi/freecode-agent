"""Command-line entry point and interactive REPL."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__, lessons, quota
from .config import (CONFIG_FILE, ENV_FILE, GLOBAL_COMMANDS, HOME_DIR, LOG_FILE, load_config,
                     load_env_files, update_config)
from .llm import Cancelled
from .providers import custom_provider_specs, provider_enabled
from .savings import cost_usd, format_usd, load_totals

MODES = ["default", "accept-edits", "yolo", "plan"]

SKILL_HINT_AT = 10  # /lessons suggests turning lessons into a skill from this many on

HELP = """
**Commands**

| command | what it does |
|---|---|
| `/help` | this help |
| `/model [name or #]` | show / switch model (`/model auto` = automatic best free model) |
| `/models [filter]` | list all discovered free models |
| `/mode [default, accept-edits, yolo, plan]` | permission mode (or press Shift+Tab) |
| `/speed` | toggle preferring fast models vs. best quality |
| `/undo` | revert file changes made in the last turn |
| `/checkpoints` · `/rollback <n> [file]` | hidden git checkpoints of each turn · restore one (all files or one file) |
| `/check [on, off, <command>]` | auto-check after edits: run the project's tests/build when a turn changed files |
| `/compact [focus]` | summarize the conversation to free up context |
| `/clear` | start a new conversation |
| `/resume` | resume an earlier conversation in this folder |
| `/init` | analyze this project and write a FREECODE.md memory file |
| `/todos` | show the current task list |
| `/bg` | list background processes (`/bg kill bg1`) |
| `/cd <dir>` | switch project folder |
| `/run` · `/test` · `/fix <problem>` | run the app and fix errors · run/add tests · fix a bug |
| `/review` · `/commit` · `/explain` | review changes · commit with a good message · explain the project |
| `/pr [title]` · `/prs` | push this branch and open a pull request (asks first; needs `gh`) · open pull requests with CI + review state |
| `/keys` | add / change free API keys |
| `/doctor` · `/bench` | test providers · test the top models (speed + tool calling) and pick one |
| `/scout` | look for new free models now + best free model per task + which keys unlock more |
| `/rank [task]` | compare your free models for a task (coding, webdev, writing, math, data, general, vision) |
| `/skills [new <name>]` · `/skill <name>` | skills: instruction packs loaded only when relevant · create one · load one now |
| `/team [on, off, auto]` · `/plan-do <task>` | planner + worker: a strong model plans, a fast one works, the planner reviews · use it for one task |
| `/route [suggest, auto, off]` | per-task model switching: ask first (default), automatic, or off · `/why` explains the last choice |
| `/lessons [add, edit, rm]` | what FreeCode learned from your corrections and repeated errors (`add [--personal] <text>`) |
| `/map` | show the project map (files + main functions/classes) the model sees |
| `/secrets` | secrets hidden from cloud models this session (kinds and files, never the values) |
| `/refresh` | re-discover models from providers |
| `/mcp [restart]` | MCP servers and their tools |
| `/usage` | tokens used this session |
| `/stats [reset]` | how reliable each model has been on your tasks (the learning router uses this) |
| `/thinking` | show/hide model reasoning |
| `/update` | update FreeCode from GitHub (git-clone installs; shows what's new and asks first) |
| `/config` | show settings file location |
| `/exit` | quit |

**Input tricks**: `@path/to/file` attaches a file · `!command` runs a shell command yourself · \
`#note` saves a note to FREECODE.md (lessons: `/lessons`) · Esc then Enter (or Ctrl+J) inserts a newline · Ctrl+C interrupts.

**Modes**: *accept-edits* (start-up default) applies file edits in the project and asks before commands · \
*default* asks before edits and commands · \
*yolo* never asks (except for dangerous commands) · *plan* read-only planning.
"""

BUILTIN_PROMPTS = {
    "/commit": "Look at `git status` and `git diff` (staged and unstaged). If this folder is not a git repository yet, "
               "run `git init` first and make sure a sensible .gitignore exists. Stage the relevant files (never "
               "secrets like .env) and commit with a concise, conventional commit message that explains what changed "
               "and why. Do not push. {args}",
    "/review": "Review the uncommitted changes (`git diff`; if this is not a git repo, the most recently modified "
               "source files) like a senior engineer: bugs, security problems, edge cases, performance, readability. "
               "Report findings grouped by severity with file:line references and concrete fixes. Do not modify "
               "files. {args}",
    "/test": "Find out how this project runs its tests and run them. Fix any failures (fix the code, not the tests, "
             "unless a test is clearly wrong). If the project has no tests, add a small, meaningful test suite for "
             "the core logic using the idiomatic framework for this stack, and make it pass. {args}",
    "/run": "Figure out how to run this project: install dependencies if needed, start it (servers/watchers in the "
            "background), verify it actually works (e.g. request the page, read the logs, run the CLI) and fix any "
            "errors you find. Finally tell me exactly how to open/use it. {args}",
    "/fix": "Something is broken: {args}\nFind the root cause (reproduce it if you can), fix it properly, and verify "
            "the fix.",
    "/explain": "Explain how this project works: what it does, the architecture, main components and data flow, "
                "and the key files to know. Be concise and concrete. Focus: {args}",
}

INIT_PROMPT = """Analyze this project and create (or update) a FREECODE.md file in the project root. It is \
loaded into your context in every future session, so make it a concise, high-signal guide (max ~80 lines):
- what the project is and its tech stack
- how to install dependencies, run, build, test and lint (exact commands)
- project structure: key directories/files and their roles
- code style and conventions you observe, and any gotchas
Explore efficiently (list_dir, read key config files like package.json / pyproject.toml / README, glob). \
If FREECODE.md already exists, improve it rather than starting over."""


class App:
    def __init__(self, args: argparse.Namespace, ui: Any = None):
        from .agent import Agent
        from .router import ModelManager
        from .session import Session
        from .shell import Shell
        from .ui import UI

        load_env_files()
        self.cfg = load_config()
        if args.model:
            self.cfg["model"] = args.model
        if args.mode:
            self.cfg["mode"] = args.mode
        if args.yolo:
            self.cfg["mode"] = "yolo"
        if args.speed:
            self.cfg["prefer"] = "speed"
        if getattr(args, "max_steps", None):
            self.cfg["max_steps_per_turn"] = args.max_steps
        if getattr(args, "no_web", False):
            self.cfg["web_tools"] = False
        if getattr(args, "variant", None):
            self.cfg["prompt_variant"] = "" if args.variant == "default" else args.variant
        from . import events, variants
        events.ENABLED[0] = bool(self.cfg.get("events_log", True))
        try:
            variants.apply_settings(self.cfg)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            sys.exit(2)
        self.stats_json = getattr(args, "stats_json", None)
        self.answer_file = getattr(args, "answer_file", None)
        self.learn = False  # lessons memory: only in the REPL (repl() turns it on), never in -p runs
        self.headless = bool(args.print)
        self.ui = ui or UI(self.cfg, interactive=not self.headless)  # serve --stdio passes server.EventUI
        self.cwd = Path(args.cwd).expanduser().resolve() if args.cwd else Path.cwd().resolve()
        if not self.cwd.is_dir():
            self.ui.error(f"Folder not found: {self.cwd}")
            sys.exit(1)
        os.chdir(self.cwd)
        self.ui.cwd = self.cwd
        self.mm = ModelManager(self.cfg, notice=self.ui.notice)
        self.shell = Shell(self.cfg.get("shell", "auto"))
        self.Session = Session
        self.session = Session(self.cwd)
        self.agent = Agent(self.cfg, self.mm, self.ui, self.cwd, self.session, self.shell)
        from .mcp import MCPManager
        self.mcp = MCPManager(self.cwd)
        self.pending_context: List[str] = []
        self.health_notes: List[str] = []
        from .ratings import Ratings
        from .routing import TaskRouter
        from .scout import Scout
        self.ratings = Ratings.load()
        self.scout = Scout(self.cfg)
        self.router = TaskRouter(self)
        self._stopping = False
        self.custom_commands: Dict[str, Path] = {}
        self._last_ctrl_c = 0.0
        self._just_after_turn = False  # /undo as the very next thing is logged (events.py)

    # ------------------------------------------------------------------ startup
    def usable_providers(self) -> List[str]:
        specs = custom_provider_specs(self.cfg)
        return [n for n, s in specs.items() if s.needs_key and provider_enabled(s, self.cfg)]

    def ensure_models(self, allow_setup: bool = True) -> None:
        from .setup import run_setup
        if not self.usable_providers() and allow_setup and not self.headless:
            self.ui.print("\n[bold yellow]No API keys found yet - let's add a free one (takes 2 minutes).[/bold yellow]")
            run_setup(self.ui, self.cfg, first_run=True)
            load_env_files()
        with self.ui.spinner("Finding the best free models..."):
            self.mm.refresh()
        if self.mm.candidates and not self.mm.pinned and self.cfg.get("health_check", True) and not self.headless:
            import threading

            def bg() -> None:
                try:
                    notes = self.mm.health_check()
                except Exception:
                    return
                if notes:
                    cur = self.mm.current()
                    self.health_notes.append("Model check: " + "; ".join(notes) +
                                             (f" -> using {cur.provider}:{cur.id}" if cur else ""))
            threading.Thread(target=bg, daemon=True).start()
        if not self.mm.candidates:
            self.ui.error("No models available. Add a key with /keys or start Ollama. Details: " +
                          ", ".join(f"{k}: {v}" for k, v in self.mm.status.items()) if self.mm.status else
                          "No models available. Add a free API key with /keys.")

    def model_label(self) -> str:
        cur = self.mm.last_used if (self.mm.last_used and not self.mm.pinned) else self.mm.current()
        if self.mm.pinned:
            cur = self.mm.pinned
        if not cur:
            return "(no model)"
        tag = "" if self.mm.pinned else " (auto)"
        return f"{cur.provider}:{cur.id}{tag}"

    def toolbar(self) -> str:
        mode = self.agent.mode
        from .ui import MODE_LABELS
        pct = self.agent.context_percent()
        return f" {self.model_label()}  |  {MODE_LABELS.get(mode, mode)} (Shift+Tab)  |  context {pct}%  |  /help"

    def cycle_mode(self) -> None:
        i = MODES.index(self.agent.mode) if self.agent.mode in MODES else 0
        self.agent.mode = MODES[(i + 1) % len(MODES)]

    def load_custom_commands(self) -> None:
        self.custom_commands = {}
        for d in (GLOBAL_COMMANDS, self.cwd / ".freecode" / "commands"):
            try:
                for f in d.glob("*.md"):
                    self.custom_commands["/" + f.stem.lower()] = f
            except OSError:
                pass
        builtins = ["/help", "/model", "/models", "/mode", "/speed", "/undo", "/compact", "/clear", "/resume",
                    "/init", "/todos", "/bg", "/cd", "/keys", "/doctor", "/bench", "/mcp", "/refresh", "/usage", "/thinking",
                    "/scout", "/rank", "/route", "/why", "/check", "/stats", "/map", "/lessons", "/update",
                    "/secrets", "/checkpoints", "/rollback", "/team", "/plan-do", "/skill", "/skills",
                    "/pr", "/prs", "/config", "/exit", "/quit"] + list(BUILTIN_PROMPTS)
        self.ui.completion_words = builtins + sorted(self.custom_commands)

    # ------------------------------------------------------------------ model scout
    def start_scout(self) -> None:
        if not self.cfg.get("scout", True) or self.headless:
            return
        import threading
        from .config import log
        from .ratings import Ratings

        def loop() -> None:
            time.sleep(4)
            while not self._stopping:
                try:
                    if self.scout.due():
                        res = self.scout.run()
                        if res.ratings_updated:
                            self.ratings = Ratings.load()
                        self.announce(res.notify)
                except Exception as e:
                    log(f"scout error: {type(e).__name__}: {e}")
                hours = max(0.5, float(self.cfg.get("scout_interval_hours") or 6))
                for _ in range(int(hours * 3600 / 5)):
                    if self._stopping:
                        return
                    time.sleep(5)
        threading.Thread(target=loop, daemon=True).start()

    def start_update_check(self) -> None:
        """Background check for a newer FreeCode (at most once a day; setting `update_check`)."""
        if not self.cfg.get("update_check", True) or self.headless:
            return
        import threading
        from .config import INSTALL_DIR

        def bg() -> None:
            from . import updater
            try:
                new = updater.check_for_update(INSTALL_DIR, __version__)
            except Exception as e:
                from .config import log
                log(f"update check error: {type(e).__name__}: {e}")
                return
            if new:
                self.health_notes.append(f"FreeCode {new} is available - /update")
        threading.Thread(target=bg, daemon=True).start()

    def cmd_update(self) -> None:
        from . import updater
        from .config import INSTALL_DIR
        updater.run_update(INSTALL_DIR, ask=self.ui.ask_yes_no, say=self.ui.print_plain)

    def announce(self, found: List[Any]) -> None:
        """New free models: a message in FreeCode (shown before the next answer) and one Windows pop-up."""
        if not found:
            return
        for f in found[:5]:
            self.health_notes.append(f.message())
        if len(found) > 5:
            self.health_notes.append(f"...and {len(found) - 5} more new models - run /scout for the full list.")
        if self.cfg.get("scout_windows_notifications", True):
            from .scout import windows_toast
            if len(found) == 1:
                f = found[0]
                title = "FreeCode: new free model" if f.level == "free" else "FreeCode: new open model"
                windows_toast(title, f.message(), f.key_url)
            else:
                names = ", ".join(f.model.split("/")[-1] for f in found[:4])
                windows_toast(f"FreeCode: {len(found)} new models", names + " - open FreeCode and type /scout",
                              "")

    def cmd_scout(self) -> None:
        from .ratings import Ratings
        from .routing import print_scout_report
        with self.ui.spinner("Scouting providers and leaderboards for new models..."):
            try:
                res = self.scout.run()
            except Exception as e:
                self.ui.error(f"scout failed: {type(e).__name__}: {e}")
                return
        if res.ratings_updated:
            self.ratings = Ratings.load()
        cands = [c for c in self.mm.chain() if c.key not in self.mm.dead]
        print_scout_report(self.ui, res, self.ratings, self.cfg, cands)

    # ------------------------------------------------------------------ MCP
    def start_mcp(self, ask_project: bool = True) -> None:
        configs = {name: (spec, "global") for name, spec in self.mcp.global_config().items()}
        project = self.mcp.project_config()
        if project and ask_project and self.ui.interactive:
            names = ", ".join(project)
            self.ui.notice(f"This project defines MCP servers: {names}. They run commands on your computer.")
            try:
                ans = self.ui.console.input("  Start them for this session? [y/N] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                ans = "n"
            if ans in ("y", "yes"):
                configs.update({name: (spec, "project") for name, spec in project.items()})
        if not configs:
            return

        def on_ready(srv) -> None:
            if srv.status == "ready":
                self.agent.tools = {**self.agent.tools, **self.mcp.tools()}
                self.health_notes.append(f"MCP server '{srv.name}' ready ({len(srv.tools)} tools)")
            else:
                self.health_notes.append(f"MCP server '{srv.name}': {srv.status}")

        self.ui.info(f"  starting MCP servers: {', '.join(configs)}")
        self.mcp.start(configs, on_ready)

    # ------------------------------------------------------------------ input helpers
    IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                   ".webp": "image/webp", ".bmp": "image/bmp"}

    def _image_part(self, p: Path) -> Optional[Dict[str, Any]]:
        import base64
        mime = self.IMAGE_TYPES.get(p.suffix.lower())
        if not mime:
            return None
        try:
            data = p.read_bytes()
        except OSError as e:
            self.ui.notice(f"cannot read image {p}: {e}")
            return None
        if len(data) > 3_500_000:
            try:  # shrink big screenshots if Pillow happens to be installed
                import io
                from PIL import Image  # type: ignore
                im = Image.open(io.BytesIO(data))
                im.thumbnail((1600, 1600))
                buf = io.BytesIO()
                im.convert("RGB").save(buf, "JPEG", quality=85)
                data, mime = buf.getvalue(), "image/jpeg"
            except Exception:
                self.ui.notice(f"image {p.name} is too large ({len(data) // 1024} KB); max ~3.5 MB")
                return None
        b64 = base64.b64encode(data).decode("ascii")
        return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}

    def expand_mentions(self, text: str):
        """Returns (text_with_attachments, image_parts). Handles @file, @dir and image paths."""
        from .tools.base import read_text_file, resolve_path, rel, ToolError
        attachments: List[str] = []
        images: List[Dict[str, Any]] = []
        seen = set()
        for m in re.finditer(r"(?<![\w/\\])@(\"[^\"]+\"|[^\s,;]+)", text):
            raw = m.group(1).strip('"').rstrip(".:)!?")
            try:
                p = resolve_path(self.agent.ctx, raw)
            except ToolError:
                continue
            seen.add(str(p))
            if p.is_file() and p.suffix.lower() in self.IMAGE_TYPES:
                part = self._image_part(p)
                if part:
                    images.append(part)
                    self.ui.info(f"  attached image {p.name}")
            elif p.is_file():
                try:
                    content = read_text_file(self.agent.ctx, p)
                except ToolError as e:
                    self.ui.notice(str(e))
                    continue
                if len(content) > 80000:
                    content = content[:80000] + "\n... [truncated]"
                self.agent.ctx.known_files.add(str(p))
                attachments.append(f'<file path="{rel(self.agent.ctx, p)}">\n{content}\n</file>')
                self.ui.info(f"  attached {rel(self.agent.ctx, p)}")
            elif p.is_dir():
                from .tools.files import ListDir
                listing = ListDir().run({"path": str(p), "depth": 2}, self.agent.ctx).output
                attachments.append(f'<directory path="{rel(self.agent.ctx, p)}">\n{listing}\n</directory>')
                self.ui.info(f"  attached listing of {rel(self.agent.ctx, p)}/")
        # image paths pasted or dragged into the terminal (quoted or bare)
        for m in re.finditer(r'"([^"]+\.(?:png|jpe?g|gif|webp|bmp))"|\'([^\']+\.(?:png|jpe?g|gif|webp|bmp))\'|'
                             r'(?<![@\w])((?:[A-Za-z]:)?[^\s"\'@]+\.(?:png|jpe?g|gif|webp|bmp))\b', text, re.I):
            raw = next(g for g in m.groups() if g)
            try:
                p = resolve_path(self.agent.ctx, raw)
            except ToolError:
                continue
            if str(p) in seen or not p.is_file():
                continue
            seen.add(str(p))
            part = self._image_part(p)
            if part:
                images.append(part)
                self.ui.info(f"  attached image {p.name}")
        if attachments:
            text += "\n\n" + "\n\n".join(attachments)
        return text, images

    def run_bang(self, cmd: str) -> None:
        cmd = cmd.strip()
        if not cmd:
            return
        from .shell import truncate_middle
        self.ui.tool_start(f"Shell({cmd})")
        try:
            with self.ui.shell_live(cmd) as cb:
                code, out, timed_out = self.shell.run(cmd, str(self.cwd), timeout=600, on_output=cb)
        except KeyboardInterrupt:
            self.ui.notice("command interrupted")
            return
        out = out.rstrip()
        if out:
            self.ui.print(out[-8000:], markup=False, highlight=False)
        self.ui.tool_result(f"exit {code}" + (" (timed out)" if timed_out else ""), error=code not in (0, None))
        self.pending_context.append(f"I ran this command myself:\n$ {cmd}\n(exit code {code})\n"
                                    f"```\n{truncate_middle(out, 12000)}\n```")

    def remember(self, note: str) -> None:
        note = note.strip()
        if not note:
            return
        f = self.cwd / "FREECODE.md"
        try:
            lessons.append_note(f, note)
            self.ui.success(f"noted in {f.name}")
        except OSError as e:
            self.ui.error(f"could not write {f}: {e}")

    # ------------------------------------------------------------------ commands
    def handle_command(self, line: str) -> Optional[str]:
        parts = line.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        ui = self.ui
        after_turn, self._just_after_turn = self._just_after_turn, False
        if cmd in ("/exit", "/quit", "/q"):
            return "exit"
        if cmd in ("/help", "/?"):
            ui.markdown(HELP)
            if self.custom_commands:
                ui.info("  custom commands: " + ", ".join(sorted(self.custom_commands)))
        elif cmd == "/model":
            self.cmd_model(arg)
        elif cmd == "/models":
            self.cmd_models(arg)
        elif cmd == "/mode":
            if arg:
                a = arg.lower().replace("_", "-")
                aliases = {"accept": "accept-edits", "edits": "accept-edits", "auto": "accept-edits",
                           "bypass": "yolo", "ask": "default", "normal": "default"}
                a = aliases.get(a, a)
                if a not in MODES:
                    ui.error(f"unknown mode '{arg}'. Choose: {', '.join(MODES)}")
                    return None
                self.agent.mode = a
            else:
                self.cycle_mode()
            from .ui import MODE_LABELS
            ui.success(f"mode: {MODE_LABELS[self.agent.mode]}")
        elif cmd == "/speed":
            self.cfg["prefer"] = "quality" if self.cfg.get("prefer") == "speed" else "speed"
            update_config("prefer", self.cfg["prefer"])
            self.mm.refresh()
            ui.success(f"now preferring {'fast' if self.cfg['prefer'] == 'speed' else 'best-quality'} models: "
                       f"{self.model_label()}")
        elif cmd == "/undo":
            label, restored = self.agent.ctx.checkpoints.undo()
            if not label:
                ui.info("  nothing to undo")
            else:
                if after_turn:  # failure report: the user did not like what the turn did
                    from . import events
                    last = self.mm.last_used
                    events.log_event("undo", files=len(restored), model=last.key if last else None,
                                     task=self.mm.task)
                self.agent.settle_outcome(False)  # the user did not keep the last turn (plan 22)
                ui.success(f"reverted changes from: {label}")
                for r in restored:
                    ui.info(f"    {r}")
                self.pending_context.append("Note: I used /undo to revert your file changes from the turn: "
                                            f"'{label}'. Restored: " + "; ".join(restored))
        elif cmd == "/stats":
            self.cmd_stats(arg)
        elif cmd == "/check":
            self.cmd_check(arg)
        elif cmd == "/map":
            self.cmd_map(arg)
        elif cmd == "/lessons":
            self.cmd_lessons(arg)
        elif cmd == "/compact":
            if self.agent.compact(arg, force=True):
                self.session.save()
        elif cmd == "/clear":
            self.session.save()
            self.session = self.Session(self.cwd)
            self.agent.session = self.session
            self.agent.ctx.todos = self.session.todos
            self.agent.refresh_env()
            self.agent.errors = lessons.ErrorTracker()
            self.agent.active_skills.clear()
            self.agent.lesson_reasons = []
            ui.success("started a new conversation")
        elif cmd == "/resume":
            self.cmd_resume(arg)
        elif cmd == "/init":
            self.agent.refresh_env()
            self.agent.run_turn(INIT_PROMPT)
        elif cmd == "/todos":
            ui.show_todos(self.agent.ctx.todos)
        elif cmd == "/bg":
            if arg.startswith("kill"):
                sid = arg[4:].strip()
                ui.info("  " + self.shell.kill_background(sid))
            else:
                rows = self.shell.list_background()
                if not rows:
                    ui.info("  no background processes")
                for sid, st, c in rows:
                    ui.info(f"  {sid}  {st:10}  {c}")
        elif cmd == "/cd":
            p = Path(os.path.expanduser(arg)) if arg else None
            if not p or not (self.cwd / p).is_dir():
                ui.error("usage: /cd <existing folder>")
                return None
            self.cwd = (self.cwd / p).resolve()
            os.chdir(self.cwd)
            self.ui.cwd = self.cwd
            self.agent.cwd = self.cwd
            self.agent.ctx.cwd = self.cwd
            self.agent.refresh_env()
            self.load_custom_commands()
            ui.success(f"project folder: {self.cwd}")
        elif cmd == "/keys":
            from .setup import run_setup
            run_setup(ui, self.cfg)
            load_env_files()
            self.mm.dead.clear()
            with ui.spinner("refreshing models..."):
                self.mm.refresh(force=True)
            ui.success(f"model: {self.model_label()}")
        elif cmd == "/doctor":
            from .setup import run_doctor
            run_doctor(ui, self.cfg)
        elif cmd == "/secrets":
            self.cmd_secrets()
        elif cmd == "/skill":
            self.cmd_skill(arg)
        elif cmd == "/skills":
            self.cmd_skills(arg)
        elif cmd == "/team":
            self.cmd_team(arg)
        elif cmd == "/plan-do":
            if not arg:
                ui.error("usage: /plan-do <task>   (a strong model plans, a fast model does the work)")
                return None
            self.submit(*self.expand_mentions(arg), force_team=True)
        elif cmd == "/checkpoints":
            self.cmd_checkpoints()
        elif cmd == "/rollback":
            self.cmd_rollback(arg)
        elif cmd == "/mcp":
            if arg == "restart":
                self.mcp.stop_all()
                self.mcp.servers.clear()
                self.agent.tools = {k: v for k, v in self.agent.tools.items() if not k.startswith("mcp__")}
                self.start_mcp()
                return None
            if not self.mcp.servers:
                ui.info(f"  no MCP servers configured. Add them to {HOME_DIR / 'mcp.json'} or <project>/.mcp.json, "
                        'e.g. {"mcpServers": {"playwright": {"command": "npx", "args": ["@playwright/mcp@latest"]}}}')
            for name, srv in self.mcp.servers.items():
                ui.info(f"  {name} [{srv.origin}]  {srv.status}  ({len(srv.tools)} tools)")
                for t in srv.tools[:30]:
                    ui.info(f"      - {t.get('name')}")
        elif cmd == "/bench":
            self.cmd_bench(arg)
        elif cmd == "/pr":
            self.cmd_pr(arg)
        elif cmd == "/prs":
            self.cmd_prs()
        elif cmd == "/scout":
            self.cmd_scout()
        elif cmd == "/update":
            self.cmd_update()
        elif cmd == "/rank":
            from .routing import parse_task
            task = parse_task(arg) if arg else (self.router.last_task or "coding")
            if task is None:
                from .ratings import TASKS
                ui.error("unknown task - choose one of: " + ", ".join(TASKS))
                return None
            self.router.rank_table(task)
        elif cmd == "/route":
            from .routing import MODES as ROUTE_MODES
            a = arg.lower().strip()
            if a in ("on", "ask"):
                a = "suggest"
            if a and a not in ROUTE_MODES:
                ui.error("usage: /route suggest | auto | off")
                return None
            if a:
                self.router.mode = a
                self.router.muted = False
                self.router.session_auto = False
                update_config("routing", a)
            labels = {"suggest": "suggest the best model for each task and ask before switching",
                      "auto": "switch to the best model for each task automatically",
                      "off": "never switch models by task"}
            ui.success(f"routing: {self.router.mode} - {labels[self.router.mode]}")
        elif cmd == "/why":
            rec, guess = self.router.last_rec, self.router.last_guess
            if rec is None or rec.best is None or guess is None:
                ui.info("  no routing decision yet - send a prompt first (or /rank to compare models)")
                return None
            from rich.panel import Panel
            from .ratings import TASKS
            from .routing import task_label
            mixed = (" - ranked on " + " + ".join(f"{t} {w:.0%}" for t, w in guess.mix.items())) if guess.mix else ""
            ui.info(f"  task: {task_label(guess)} (confidence {guess.confidence:.0%}; {guess.reason}){mixed}")
            ui.print(Panel(self.router.details(rec), title="Why this model", title_align="left",
                           border_style="cyan", expand=False))
        elif cmd in BUILTIN_PROMPTS and cmd not in self.custom_commands:
            if cmd == "/fix" and not arg:
                ui.error("usage: /fix <what is broken>")
                return None
            self.submit(BUILTIN_PROMPTS[cmd].replace("{args}", arg).strip())
        elif cmd == "/refresh":
            with ui.spinner("refreshing models..."):
                self.mm.dead.clear()
                self.mm.cooldown.clear()
                self.mm.refresh(force=True)
            ui.success(f"{len(self.mm.candidates)} candidate models · current: {self.model_label()}")
        elif cmd in ("/usage", "/cost"):
            u = self.mm.usage
            paid = format_usd(cost_usd(u["prompt"], u["completion"], self.cfg))
            ui.info(f"  requests: {u['requests']} · prompt tokens: {u['prompt']:,} · completion tokens: "
                    f"{u['completion']:,} · cost: $0.00 (free tiers) · on a paid model: ≈{paid}")
            t = load_totals()
            saved = format_usd(cost_usd(t["prompt"], t["completion"], self.cfg))
            ui.info(f"  all sessions since {t['since']}: {t['requests']} requests · ≈{saved} saved")
            ui.info(f"  context in use: ~{self.agent.estimate_tokens():,} / {self.agent.context_limit():,} tokens")
        elif cmd == "/thinking":
            ui.show_thinking = not ui.show_thinking
            update_config("show_thinking", ui.show_thinking)
            ui.success(f"show thinking: {ui.show_thinking}")
        elif cmd == "/config":
            ui.info(f"  settings: {CONFIG_FILE} (only your overrides; see README for all keys)\n"
                    f"  api keys: {ENV_FILE}\n  log file: {LOG_FILE}\n  data dir: {HOME_DIR}")
            ui.info(f"  model={self.cfg.get('model')} mode={self.agent.mode} shell={self.shell.kind} "
                    f"({self.shell.exe}) max_context_tokens={self.cfg.get('max_context_tokens')}")
        elif cmd in self.custom_commands:
            try:
                body = self.custom_commands[cmd].read_text(encoding="utf-8")
            except OSError as e:
                ui.error(str(e))
                return None
            prompt = body.replace("$ARGUMENTS", arg) if "$ARGUMENTS" in body else (body + ("\n\n" + arg if arg else ""))
            self.submit(prompt)
        else:
            ui.error(f"unknown command {cmd} - try /help")
        return None

    def cmd_stats(self, arg: str) -> None:
        from . import modelstats
        if arg.strip().lower() == "reset":
            modelstats.reset()
            self.ui.success("model stats cleared - every model starts with a clean record")
            return
        rows = modelstats.table()
        if not rows:
            self.ui.info("  no model stats yet - they are collected as you work")
            return
        from rich.table import Table
        table = Table(title="Model reliability on your tasks (older calls count less)",
                      header_style="bold", expand=False)
        table.add_column("model")
        table.add_column("calls", justify="right")
        table.add_column("reliability", justify="right")
        table.add_column("top failure", style="dim")
        table.add_column("turns kept", justify="right")
        for key, n, rel, top, kept in rows[:30]:
            table.add_row(key, str(n), rel, top, kept)
        self.ui.print(table)
        self.ui.info(f"  reliability = calls that worked / (worked + failed; rate limits don't count), used after "
                     f"{modelstats.MIN_CALLS} calls; after {modelstats.MIN_OUTCOMES} turns it is half that and half "
                     "the turns kept (no /undo or /rollback, no correction in your next message, auto-check passed)"
                     " · below 90% a model drops in the ranking (up to -150 points at 50%) · /stats reset clears it")

    def cmd_lessons(self, arg: str) -> None:
        ui = self.ui
        sub, _, rest = arg.partition(" ")
        sub, rest = sub.lower(), rest.strip()
        try:
            if sub == "add" and rest:
                scope = "project"
                if rest.split()[0] in ("--personal", "-p", "--all"):
                    scope, rest = "personal", rest.split(maxsplit=1)[1] if len(rest.split()) > 1 else ""
                status, path = lessons.add(scope, self.cwd, rest, merge=self.agent._merge_lessons)
                if status == "duplicate":
                    ui.info("  already a lesson")
                elif status != "empty":
                    ui.success(f"lesson saved in {path.name}")
                return
            if sub in ("rm", "remove", "del", "delete") and rest.isdigit():
                gone = lessons.remove(int(rest), self.cwd)
                if gone:
                    ui.success(f'removed: "{gone}"')
                else:
                    ui.error(f"no lesson #{rest}")
                return
            parts = rest.split(maxsplit=1)
            if sub == "edit" and len(parts) == 2 and parts[0].isdigit():
                n, text = parts
                old = lessons.replace(int(n), text, self.cwd)
                if old:
                    ui.success(f'lesson #{n} updated (was: "{old}")')
                else:
                    ui.error(f"no lesson #{n}")
                return
        except OSError as e:
            ui.error(f"could not write the lessons file: {e}")
            return
        if sub:
            ui.info("  usage: /lessons · /lessons add [--personal] <text> · /lessons edit <n> <text> · "
                    "/lessons rm <n>")
            return
        n = 0
        for scope, where in (("project", "this project, FREECODE.md"),
                             ("personal", "all projects, ~/.freecode/lessons.md")):
            items = lessons.load(scope, self.cwd)
            ui.print(f"[bold]Lessons - {where}[/bold] ({len(items)}/{lessons.MAX_LESSONS})", highlight=False)
            if not items:
                ui.info("    (none yet)")
            for item in items:
                n += 1
                ui.print(f"  {n:>2}. {item}", markup=False, highlight=False)
        ui.info("  FreeCode offers a lesson when you correct it or a tool fails the same way twice. "
                "/lessons add [--personal] <text> · edit <n> <text> · rm <n>")
        if n >= SKILL_HINT_AT:
            ui.info(f"  {n} lessons: several about the same kind of work? Turn them into a skill that loads only "
                    "when relevant: /skills new <name>, paste them into its SKILL.md, then /lessons rm them.")

    def cmd_skill(self, arg: str) -> None:
        name = arg.strip().lower()
        if not name:
            self.cmd_skills("")
            return
        try:
            self.agent.activate_skill(name, "you asked for it")
        except KeyError:
            self.ui.error(f"no skill '{name}' (/skills lists them)")
            return
        self.ui.success(f"skill {name} is loaded for this conversation (/clear unloads it)")

    def cmd_skills(self, arg: str) -> None:
        from . import skills as skills_mod
        parts = arg.split()
        if parts and parts[0] == "new":
            if len(parts) < 2:
                self.ui.error("usage: /skills new <name> [--user]   (--user: for all your projects)")
                return
            scope = "user" if "--user" in parts[2:] else "project"
            try:
                path = skills_mod.scaffold(parts[1], self.cwd, scope)
            except (ValueError, FileExistsError, OSError) as e:
                self.ui.error(str(e))
                return
            self.agent.skills(refresh=True)
            self.ui.success(f"created {path} - write its description, triggers and instructions there")
            return
        found = self.agent.skills(refresh=True)
        if not found:
            self.ui.info("  no skills installed")
            return
        from rich.table import Table
        table = Table(title="Skills (loaded only when relevant)", header_style="bold", expand=False)
        for col in ("skill", "from", "triggers", "description"):
            table.add_column(col)
        for sk in found.values():
            name = sk.name + ("  ●" if sk.name in self.agent.active_skills else "")
            table.add_row(name, sk.scope, ", ".join(sk.triggers[:4]), sk.description[:80])
        self.ui.print(table)
        self.ui.info("  ● = loaded now · /skill <name> loads one · /skills new <name> [--user] creates one · "
                     f"folders: built-in, {skills_mod.USER_DIR}, .freecode/skills (project wins)")

    def cmd_pr(self, arg: str) -> None:
        """Push the current branch (asks; never main/master) and open a pull request with `gh pr create`."""
        from . import github as gh
        exe = gh.gh_path()
        if not exe:
            self.ui.error(gh.INSTALL_HINT)
            return
        branch = gh.current_branch(self.cwd)
        if not branch:
            self.ui.error("not on a branch of a git repository (git init, then git switch -c feature/<name>)")
            return
        if branch in gh.PROTECTED:
            self.ui.error(f"you are on {branch}: pull requests come from a branch. Create one first, e.g. "
                          "git switch -c feature/<name>")
            return
        base = gh.base_branch(self.cwd)
        _, log = gh.run(["git", "log", "--oneline", "--no-decorate", f"{base}..HEAD"], self.cwd)
        _, stat = gh.run(["git", "diff", "--stat", f"{base}...HEAD"], self.cwd)
        code, dirty = gh.run(["git", "status", "--porcelain"], self.cwd)
        if code == 0 and dirty.strip():
            self.ui.info("  note: there are uncommitted changes; they are not part of the pull request (/commit)")
        if not self.ui.ask_yes_no(f"Push {branch} to origin and open a pull request into {base}?"):
            self.ui.info("  cancelled")
            return
        with self.ui.spinner(f"Pushing {branch}..."):
            code, out = gh.run(["git", "push", "-u", "origin", branch], self.cwd, timeout=180)
        if code != 0:
            self.ui.error(f"git push failed: {out[-800:]}")
            return
        tmpl = gh.template(self.cwd)
        title = arg.strip()
        reply = self.agent._ask_model(gh.body_prompt(log, stat, base, tmpl), 1200, "Writing the pull request...")
        model_title, body = gh.split_reply(reply, branch)
        title = title or model_title
        if not body:
            body = gh.fallback_body(log, stat)
        code, out = gh.create_pr(exe, self.cwd, base, branch, title, body)
        if code != 0:
            self.ui.error(f"gh pr create failed: {out[-800:]}")
            if "auth" in out.lower() or "login" in out.lower():
                self.ui.info("  run `gh auth login` once, then /pr again")
            return
        url = next((w for w in out.split() if w.startswith("https://")), out.strip()[-200:])
        self.ui.success(f"pull request opened: {url}")
        self.ui.info(f"  title: {title} · /prs shows its CI and review state")

    def cmd_prs(self) -> None:
        from . import github as gh
        exe = gh.gh_path()
        if not exe:
            self.ui.error(gh.INSTALL_HINT)
            return
        with self.ui.spinner("Loading pull requests..."):
            code, out = gh.run([exe, "pr", "list", "--json", gh.PR_FIELDS], self.cwd)
        if code != 0:
            self.ui.error(f"gh pr list failed: {out[-500:]}")
            return
        try:
            rows = gh.parse_pr_list(out)
        except ValueError as e:
            self.ui.error(f"could not read the gh output: {e}")
            return
        if not rows:
            self.ui.info("  no open pull requests")
            return
        from rich.table import Table
        table = Table(title="Open pull requests", header_style="bold", expand=False)
        for col in ("#", "title", "branch", "CI", "review"):
            table.add_column(col)
        for r in rows:
            table.add_row(r["number"], r["title"][:60], r["branch"][:30], r["checks"], r["review"])
        self.ui.print(table)
        self.ui.info("  merging asks first, even in yolo mode: ask me to merge one (squash) when its CI passes")

    def cmd_team(self, arg: str) -> None:
        from . import team
        a = arg.strip().lower()
        if a:
            if a not in team.MODES:
                self.ui.error(f"usage: /team [{', '.join(team.MODES)}]")
                return
            self.cfg["planner_worker"] = a
            update_config("planner_worker", a)
        mode = team.mode(self.cfg)
        what = {"off": "off - one model does everything (/plan-do <task> uses planner + worker once)",
                "auto": "auto - big coding / web / data tasks get a planner and a worker",
                "on": "on - every task gets a planner and a worker"}[mode]
        self.ui.success(f"planner + worker: {what}")
        pair = team.choose(self.mm, self.ratings, self.router.last_task or "coding")
        if pair:
            self.ui.info(f"  now it would be: plan: {team.short(pair[0])} · work: {team.short(pair[1])}")
        else:
            self.ui.info("  (needs two models that can answer right now; otherwise single-model mode)")

    def _checkpoints_or_hint(self) -> Any:
        gc = self.agent.git_checkpoints()
        if gc is None:
            self.ui.info("  git checkpoints are off (git_checkpoints in config.json); /undo still works")
            return None
        if not gc.available:
            self.ui.info("  this folder is not a git repository: /undo still reverts the last turn. "
                         "Run `git init` to get a checkpoint for every turn (/rollback).")
            return None
        return gc

    def cmd_checkpoints(self) -> None:
        from .checkpoints import age, safe
        gc = self._checkpoints_or_hint()
        if gc is None:
            return
        rows = safe(gc.list, default=[])
        if not rows:
            self.ui.info("  no checkpoints yet - one is saved before the first change of every turn")
            return
        from rich.table import Table
        table = Table(title="Checkpoints (hidden git refs; your branch and staging area are untouched)",
                      header_style="bold", expand=False)
        for col in ("#", "when", "prompt", "files"):
            table.add_column(col)
        for r in rows[:20]:
            table.add_row(str(r["n"]), age(r["time"]), r["prompt"][:50], r["files"][:60] or "-")
        self.ui.print(table)
        self.ui.info("  /rollback <n> restores the files as they were before that turn; /rollback <n> <file> one file")

    def cmd_rollback(self, arg: str) -> None:
        from .checkpoints import GitError
        parts = arg.split(maxsplit=1)
        if not parts or not parts[0].lstrip("#").isdigit():
            self.ui.error("usage: /rollback <n> [file]   (/checkpoints lists the numbers)")
            return
        gc = self._checkpoints_or_hint()
        if gc is None:
            return
        n, path = int(parts[0].lstrip("#")), (parts[1].strip() if len(parts) > 1 else None)
        what = path or "all files changed since then"
        if not self.ui.ask_yes_no(f"Restore {what} as in checkpoint #{n}? (the current state is saved first)"):
            self.ui.info("  rollback cancelled")
            return
        try:
            saved, restored = gc.rollback(n, path)
        except GitError as e:
            self.ui.error(str(e))
            return
        if not restored:
            self.ui.info("  nothing to restore: " + (f"{path} is the same as in checkpoint #{n}" if path
                                                     else f"the files are the same as in checkpoint #{n}"))
            return
        self.agent.settle_outcome(False)
        self.ui.success(f"rolled back to checkpoint #{n}")
        for r in restored:
            self.ui.info(f"    {r}")
        if saved:
            self.ui.info(f"  the state before this rollback is checkpoint #{saved} (/rollback {saved} to undo it)")
        self.pending_context.append(f"Note: I used /rollback to restore files from checkpoint #{n}. "
                                    "Changed: " + "; ".join(restored))

    def cmd_secrets(self) -> None:
        guard = self.agent.guard
        mode = guard.mode
        rows = guard.report()
        if mode == "off":
            self.ui.info("  secret guard is off (secret_guard in config.json): secrets in your files are sent as is")
        if not rows:
            self.ui.info(f"  no secrets hidden this session (secret guard: {mode})")
            return
        self.ui.info(f"  secret guard ({mode}): hidden from cloud models this session (values are never shown):")
        for r in rows:
            self.ui.info(f"    {r['placeholder']:<28} {r['kind'].replace('_', ' '):<18} from {r['source']}")
        self.ui.info("  The model sees the placeholders; when it writes one into a file, the real value is written.")

    def cmd_map(self, arg: str) -> None:
        from . import repomap
        budget = int(self.cfg.get("repo_map_tokens", repomap.DEFAULT_TOKENS) or 0)
        if budget <= 0:
            self.ui.info("  the project map is off (repo_map_tokens is 0 in config.json)")
            return
        text = self.agent.refresh_map(arg)
        if not text:
            self.ui.info("  nothing to map yet (empty folder)")
            return
        self.ui.print(text, markup=False, highlight=False)
        self.ui.info(f"  ≈ {repomap.estimate_tokens(text)} of {budget} tokens · sent with every request "
                     "(repo_map_tokens in config.json, 0 = off)")

    def cmd_check(self, arg: str) -> None:
        from . import autocheck
        a = arg.strip()
        if a:
            value = "auto" if a.lower() in ("on", "auto") else ("off" if a.lower() in ("off", "none", "no") else a)
            self.cfg["auto_check"] = value
            update_config("auto_check", value)
            self.agent.check_choice = ""
            self.agent.check_approved = ""
        setting = str(self.cfg.get("auto_check", "auto"))
        cmd = autocheck.resolve(setting, self.cwd)
        if setting.lower() == "off":
            self.ui.success("auto-check: off (/check on to turn it back on)")
        elif cmd:
            self.ui.success(f"auto-check: `{cmd}` runs when a turn changed files"
                            + (" (detected)" if setting.lower() == "auto" else ""))
        else:
            self.ui.info("  auto-check: on, but no check found for this project - add a `check: <command>` line "
                         "to FREECODE.md or use /check <command>")

    def cmd_bench(self, arg: str) -> None:
        from .setup import run_bench
        try:
            n = max(1, min(20, int(arg))) if arg else 8
        except ValueError:
            n = 8
        rows = run_bench(self.ui, self.mm, n=n)
        for c, ok, dt, tools, note in rows:
            if not ok:
                self.mm.set_cooldown(c, 600, "failed the /bench test")
        good = [r for r in rows if r[1] and r[3] in ("native", "as text", "text mode")]
        if not good:
            self.ui.notice("No model passed the tool-calling test right now. Try again later, or add more keys (/keys).")
            return
        fastest = min(good, key=lambda r: r[2])
        self.ui.info(f"  Failed models are skipped for 10 minutes. Fastest working: {fastest[0].key} ({fastest[2]:.1f}s)")
        try:
            choice = self.ui.console.input("  Use which? number (Enter = keep automatic choice): ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if choice.isdigit() and 1 <= int(choice) <= len(rows):
            m = rows[int(choice) - 1][0]
            self.mm.pinned = m
            self.router.routed = False
            update_config("model", m.key)
            self.ui.success(f"model: {m.key} (saved; '/model auto' to go back to automatic)")

    def cmd_model(self, arg: str) -> None:
        ui = self.ui
        chain = self.mm.chain()
        if not arg:
            cur = self.mm.current()
            rows = []
            for c in chain[:20]:
                mark = "  <- current" if cur and c.key == cur.key else ""
                rows.append((c.id + mark, c.provider, str(c.score), f"{c.context // 1000}k"))
            ui.models_table(rows, "Models (best first). Pick a number, or 'auto'.")
            try:
                choice = ui.console.input("  number / model name / auto (Enter = keep): ").strip()
            except (EOFError, KeyboardInterrupt):
                return
            if not choice:
                return
            arg = choice
        if arg.isdigit():
            i = int(arg) - 1
            if not 0 <= i < min(20, len(chain)):
                ui.error("no such number")
                return
            arg = chain[i].key
        if arg.lower() == "auto":
            self.mm.pinned = None
            self.router.routed = False
            update_config("model", "auto")
            ui.success(f"automatic model selection: {self.model_label()}")
            return
        try:
            m = self.mm.pin(arg)
        except ValueError as e:
            ui.error(str(e))
            return
        self.router.routed = False
        update_config("model", m.key)
        ui.success(f"model: {m.key} (saved as default; '/model auto' to go back to automatic)")

    def cmd_models(self, arg: str) -> None:
        rows = []
        for c in self.mm.chain():
            if arg and arg.lower() not in c.key.lower():
                continue
            flag = " (dead)" if c.key in self.mm.dead else ""
            rows.append((c.id + flag, c.provider, str(c.score), f"{c.context // 1000}k"))
        self.ui.models_table(rows[:80], f"{len(rows)} usable free models")
        for p, st in self.mm.status.items():
            self.ui.info(f"  {p}: {st}")
        for p in self.mm.specs:
            lim = quota.limit(p, self.mm.cfg, self.mm.specs)
            if lim is not None:
                self.ui.info(f"  {p}: {quota.used(p)}/{lim} free requests used today")

    def cmd_resume(self, arg: str) -> None:
        from .session import list_sessions
        sessions = list_sessions(self.cwd)
        if not sessions:
            self.ui.info("  no saved conversations for this folder")
            return
        if not arg:
            for i, s in enumerate(sessions, 1):
                when = time.strftime("%Y-%m-%d %H:%M", time.localtime(s["updated"]))
                self.ui.print(f"  [bold]{i}[/bold]. {when}  ({s['turns']} msgs)  {s['title']}", highlight=False)
            try:
                arg = self.ui.console.input("  resume # (Enter = cancel): ").strip()
            except (EOFError, KeyboardInterrupt):
                return
            if not arg:
                return
        if not arg.isdigit() or not 1 <= int(arg) <= len(sessions):
            self.ui.error("invalid choice")
            return
        self.load_session(sessions[int(arg) - 1]["path"])

    def load_session(self, path: Path) -> None:
        self.session.save()
        s = self.Session.load(path)
        self.session = s
        self.agent.session = s
        self.agent.ctx.todos = s.todos
        self.ui.success(f"resumed: {s.title} ({len(s.messages)} messages)")
        # show the last exchange for orientation
        for m in s.messages[-4:]:
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                self.ui.print(f"[dim]> {m['content'][:300]}[/dim]", highlight=False)
            elif m.get("role") == "assistant" and m.get("content"):
                self.ui.markdown(str(m["content"])[:1500])

    # ------------------------------------------------------------------ main loops
    def team_for(self, text: str, images: Optional[List[Dict[str, Any]]], force: bool = False) -> Any:
        """(planner, worker) when this request should use planner + worker (plan 17), else None."""
        from . import team
        from .classifier import refine
        from .taskclass import classify
        mode = team.mode(self.cfg)
        if images or (mode == "off" and not force):
            return None
        if self.mm.pinned is not None and not self.router.routed and not force:
            return None  # the user picked a model with /model: respect it
        task = refine(classify(text, False, self.router.last_task), text, self.cfg).task  # cached model answer
        if not force and mode == "auto" and not team.is_big(text, task, self.agent.refresh_map(text)):
            return None
        pair = team.choose(self.mm, self.ratings, task)
        if pair is None:
            self.ui.notice("planner + worker needs two models that can answer right now -> single-model mode")
        return pair

    def submit(self, text: str, images: Optional[List[Dict[str, Any]]] = None, force_team: bool = False) -> None:
        from .lessons import is_correction
        self.agent.settle_outcome(not is_correction(text))  # the last turn: kept, or corrected now (plan 22)
        if self.health_notes:
            notes, self.health_notes[:] = list(self.health_notes), []
            for n in notes:
                self.ui.notice(n)
        pair = None
        try:
            pair = self.team_for(text, images, force_team)
            if pair is None:
                self.router.before_turn(text, images)
        except Exception as e:  # routing must never block the user's request
            from .config import log
            log(f"routing error: {type(e).__name__}: {e}")
        typed = text
        had_history = any(m.get("role") == "assistant" for m in self.session.messages)
        if self.pending_context:
            text = "\n\n".join(self.pending_context) + "\n\n" + text
            self.pending_context = []
        if pair is not None:
            self.agent.run_team(text, images or None, *pair)
        else:
            self.agent.task_text = typed
            self.agent.run_turn(text, images or None)
        self._just_after_turn = True
        if self.learn:
            try:
                self.agent.learn_lessons(typed, had_history)
            except Exception as e:  # learning must never break the REPL
                from .config import log
                log(f"lessons error: {type(e).__name__}: {e}")

    def repl(self, initial: Optional[str] = None) -> None:
        ui = self.ui
        ui.toolbar_fn = self.toolbar
        ui.on_shift_tab = self.cycle_mode
        self.learn = True
        self.load_custom_commands()
        providers = [p for p in self.usable_providers()]
        if any(c.provider == "ollama" for c in self.mm.candidates):
            providers.append("ollama")
        ui.banner(__version__, self.model_label(), self.agent.mode, self.cwd, providers)
        try:
            empty = not any(p for p in self.cwd.iterdir() if not p.name.startswith("."))
        except OSError:
            empty = False
        if empty and not initial:
            ui.info("  This folder is empty - describe what you want to build, e.g.\n"
                    "    > make a snake game in the browser with a neon look and a high-score table\n"
                    "    > build a todo app with React + Vite, dark mode, saved in localStorage\n"
                    "    > write a Python script that renames my photos by the date they were taken")
        self.start_mcp()
        self.start_scout()
        self.start_update_check()
        if initial:
            ui.print(f"[bold bright_cyan]>[/bold bright_cyan] {initial}", highlight=False)
            self.submit(*self.expand_mentions(initial))
        while True:
            try:
                line = ui.prompt()
            except KeyboardInterrupt:
                now = time.time()
                if now - self._last_ctrl_c < 2.0:
                    break
                self._last_ctrl_c = now
                ui.info("  (press Ctrl+C again to exit)")
                continue
            if line is None:
                break
            line = line.strip()
            if not line:
                continue
            try:
                if line.startswith("/") and not line.startswith("//"):
                    if self.handle_command(line) == "exit":
                        break
                    continue
                if line.startswith("!"):
                    self.run_bang(line[1:])
                    continue
                if line.startswith("#") and not line.startswith("##") and len(line) > 1 and "\n" not in line:
                    self.remember(line[1:])
                    continue
                self.submit(*self.expand_mentions(line))
            except (KeyboardInterrupt, Cancelled):  # Ctrl+C cancels the current action, never the app
                ui.notice("cancelled")
        self._stopping = True
        self.session.save()
        self.shell.kill_all()
        self.mcp.stop_all()
        ui.info("bye! (conversation saved - resume with `freecode -c`)")

    def run_print(self, prompt: str) -> int:
        usage_start = dict(self.mm.usage)
        try:
            self.submit(*self.expand_mentions(prompt))
        finally:
            self.write_stats_json(usage_start)
        last = next((m for m in reversed(self.session.messages) if m.get("role") == "assistant"), None)
        self.write_answer_file(last)
        return 0 if last else 1

    def write_answer_file(self, last: Optional[Dict[str, Any]]) -> None:
        """`--answer-file PATH`: the final answer alone, without tool output (used by the GitHub Action)."""
        if not self.answer_file:
            return
        content = (last or {}).get("content") or ""
        if isinstance(content, list):
            content = "\n".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
        try:
            Path(self.answer_file).write_text(str(content).strip() + "\n", encoding="utf-8")
        except OSError as e:
            print(f"warning: could not write {self.answer_file}: {e}", file=sys.stderr)

    def write_stats_json(self, usage_start: Dict[str, int]) -> None:
        """`--stats-json PATH`: what this -p run cost (used by the eval runner, evals/run.py)."""
        if not self.stats_json:
            return
        used = self.mm.last_used or self.mm.pinned
        stats = {k + ("_tokens" if k != "requests" else ""): self.mm.usage.get(k, 0) - usage_start.get(k, 0)
                 for k in ("requests", "prompt", "completion")}
        stats["model"] = f"{used.provider}:{used.id}" if used else None
        try:
            Path(self.stats_json).write_text(json.dumps(stats), encoding="utf-8")
        except OSError as e:
            print(f"warning: could not write {self.stats_json}: {e}", file=sys.stderr)


PICKER_COMMANDS = {"/keys": "add or change free API keys", "/doctor": "test your providers and models",
                   "/help": "this help"}


def picker_command(cmd: str, console: Any) -> None:
    """A slash command typed at the project picker: run /keys, /doctor or /help; refuse anything else."""
    from .ui import UI
    if cmd in ("/keys", "/setup", "/doctor"):
        load_env_files()
        cfg = load_config()
        ui = UI(cfg)
        if cmd == "/doctor":
            from .setup import run_doctor
            run_doctor(ui, cfg)
        else:
            from .setup import run_setup
            run_setup(ui, cfg)
            load_env_files()
        console.print("  [dim]Back at the project picker: type a number, a new name or a folder path.[/dim]")
        return
    if cmd in ("/help", "/?"):
        console.print("  Type a [bold]number[/bold] to open a project, a [bold]new name[/bold] to create one, or "
                      "paste a [bold]folder path[/bold]. Commands here:")
        for c, what in PICKER_COMMANDS.items():
            console.print(f"    [bold]{c}[/bold]  {what}")
        console.print("  [dim]All other commands work once a project is open.[/dim]")
        return
    console.print(f"  [red]{cmd} is not available here[/red] - at the project picker you can use "
                  + ", ".join(PICKER_COMMANDS) + ". Project names cannot start with '/'.")


def pick_project() -> Optional[Path]:
    """Small project chooser used by FreeCode.bat (double-click start)."""
    from rich.console import Console
    console = Console()
    base = Path(os.environ.get("FREECODE_PROJECTS") or (Path.home() / "FreeCodeProjects"))
    base.mkdir(parents=True, exist_ok=True)
    try:
        projects = sorted((p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")),
                          key=lambda p: p.stat().st_mtime, reverse=True)[:20]
    except OSError:
        projects = []
    console.print()
    console.print("[bold bright_cyan]FreeCode[/bold bright_cyan] - choose a project")
    console.print(f"[dim]Projects folder: {base}[/dim]\n")
    for i, p in enumerate(projects, 1):
        console.print(f"  [bold]{i:>2}[/bold]  {p.name}")
    if not projects:
        console.print("  [dim](no projects yet)[/dim]")
    console.print("\n  Type a [bold]number[/bold] to open a project, a [bold]new name[/bold] to create one, "
                  "or paste a [bold]folder path[/bold]. [dim](/keys, /doctor, /help also work here)[/dim]")
    while True:
        try:
            ans = console.input("  [bold bright_cyan]project > [/bold bright_cyan]").strip().strip('"')
        except (EOFError, KeyboardInterrupt):
            return None
        if not ans:
            continue
        if re.fullmatch(r"/[A-Za-z?][\w-]*", ans.split()[0]) and not Path(ans).is_dir():
            picker_command(ans.split()[0].lower(), console)  # /keys, /doctor, /help - never a folder name
            continue
        if ans.isdigit():
            if 1 <= int(ans) <= len(projects):
                return projects[int(ans) - 1]
            console.print("  [red]No project with that number.[/red]")
            continue
        p = Path(os.path.expanduser(ans))
        if p.is_absolute():
            if p.is_dir():
                return p
            console.print("  [red]That folder does not exist.[/red]")
            continue
        if ans.startswith(("/", "\\")):  # not a command we know and not an existing folder
            console.print("  [red]Project names cannot start with '/' and that folder does not exist.[/red] "
                          "[dim](/keys, /doctor and /help work here)[/dim]")
            continue
        name = re.sub(r'[<>:"/\\|?*]+', "-", ans).strip(" .")
        if not name:
            continue
        from .setup import looks_like_api_key
        if looks_like_api_key(ans):
            console.print("  [red]That looks like an API key, not a project name - nothing was created.[/red]\n"
                          "  [dim]Keys are entered in setup (`freecode setup`, or /keys inside FreeCode). "
                          "Type a project name or number.[/dim]")
            continue
        target = base / name
        target.mkdir(parents=True, exist_ok=True)
        console.print(f"  [green]Project folder: {target}[/green]")
        return target


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="freecode", description="FreeCode - a free AI coding agent for your terminal.",
        epilog="Subcommands: `freecode setup` (API keys), `freecode doctor` (test providers), "
               "`freecode models` (list free models), `freecode scout` (new free models + best model per task), "
               "`freecode eval` (run the eval suite, see evals/README.md), `freecode update` (update from GitHub), "
               "`freecode report` (what went wrong lately), `freecode tune` (compare prompt variants), "
               "`freecode serve --stdio` (JSON-lines server for editor extensions).")
    p.add_argument("prompt", nargs="*", help="optional first message")
    p.add_argument("-p", "--print", action="store_true", help="non-interactive: run the prompt, print the answer, exit")
    p.add_argument("-c", "--continue", dest="cont", action="store_true", help="continue the last conversation here")
    p.add_argument("-r", "--resume", action="store_true", help="choose a conversation to resume")
    p.add_argument("-m", "--model", help="model to use, e.g. nvidia:moonshotai/kimi-k3 or just kimi")
    p.add_argument("--mode", choices=MODES, help="permission mode")
    p.add_argument("--yolo", action="store_true", help="never ask for permission (careful!)")
    p.add_argument("--speed", action="store_true", help="prefer fast models over the strongest ones")
    p.add_argument("--cwd", help="project folder (default: current folder)")
    p.add_argument("--pick-project", action="store_true", help="choose or create a project folder first")
    p.add_argument("--max-steps", type=int, help="stop a turn after this many model calls (max_steps_per_turn)")
    p.add_argument("--stats-json", metavar="PATH", help="with -p: write requests, tokens and model used to PATH")
    p.add_argument("--answer-file", metavar="PATH", help="with -p: write the final answer (no tool output) to PATH")
    p.add_argument("--no-web", action="store_true", help="turn off the web_fetch / web_search tools (web_tools)")
    p.add_argument("--variant", help="prompt/settings variant from src/freecode/prompt_variants/ (prompt_variant)")
    p.add_argument("-v", "--version", action="version", version=f"FreeCode {__version__}")
    return p


def main(argv: Optional[List[str]] = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    sub = argv[0] if argv else ""
    if sub == "scout":
        from .ratings import Ratings
        from .router import ModelManager
        from .routing import print_scout_report
        from .scout import Scout
        from .ui import UI
        load_env_files()
        cfg = load_config()
        ui = UI(cfg)
        mm = ModelManager(cfg, notice=lambda m: None)
        with ui.spinner("Scouting providers and leaderboards for new models..."):
            res = Scout(cfg).run()
            mm.refresh()
        print_scout_report(ui, res, Ratings.load(), cfg, [c for c in mm.chain()])
        return
    if sub == "eval":
        runner = Path(__file__).resolve().parents[2] / "evals" / "run.py"
        if not runner.is_file():
            print(f"error: eval runner not found ({runner}); `freecode eval` works from a source checkout",
                  file=sys.stderr)
            sys.exit(2)
        import importlib.util
        spec = importlib.util.spec_from_file_location("freecode_evals_run", runner)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.exit(mod.main(argv[1:]))
    if sub == "report":
        from . import events
        events.ENABLED[0] = bool(load_config().get("events_log", True))
        sys.exit(events.main(argv[1:]))
    if sub == "serve":
        from . import server
        sys.exit(server.main(argv[1:]))
    if sub == "tune":
        from . import tune
        sys.exit(tune.main(argv[1:]))
    if sub == "update":
        from . import updater
        from .config import INSTALL_DIR
        from .ui import UI
        ui = UI(load_config())
        sys.exit(updater.run_update(INSTALL_DIR, ask=ui.ask_yes_no, say=ui.print_plain))
    if sub in ("setup", "keys", "doctor", "models"):
        from .ui import UI
        load_env_files()
        cfg = load_config()
        ui = UI(cfg)
        if sub in ("setup", "keys"):
            from .setup import run_setup
            run_setup(ui, cfg)
        elif sub == "doctor":
            from .setup import run_doctor
            run_doctor(ui, cfg)
        else:
            from .providers import discover
            with ui.spinner("discovering models..."):
                cands, status = discover(cfg, refresh=True)
            ui.models_table([(c.id, c.provider, str(c.score), f"{c.context // 1000}k") for c in cands[:100]],
                            f"{len(cands)} usable free models")
            for k, v in status.items():
                ui.info(f"  {k}: {v}")
        return

    args = build_parser().parse_args(argv)
    try:
        _run_app(args)
    except SystemExit:
        raise
    except (KeyboardInterrupt, Cancelled):  # Ctrl+C outside the prompt (e.g. during start-up): quit quietly
        print("\ncancelled", file=sys.stderr)
        sys.exit(130)
    except Exception as e:  # failure report (events.py), then the normal traceback
        from . import events
        events.log_crash(e, "print mode" if args.print else "repl")
        raise


def keys_before_picker() -> None:
    """Double-click start with no keys yet: ask for keys first, so a key is never typed into the project picker."""
    from .ui import UI
    load_env_files()
    cfg = load_config()
    specs = custom_provider_specs(cfg)
    if any(s.needs_key and provider_enabled(s, cfg) for s in specs.values()):
        return
    from .setup import run_setup
    ui = UI(cfg)
    ui.print("\n[bold yellow]No API keys found yet - let's add a free one first (takes 2 minutes).[/bold yellow]")
    run_setup(ui, cfg, first_run=True)
    load_env_files()


def _run_app(args: argparse.Namespace) -> None:
    if args.pick_project and not args.cwd:
        if not args.print:
            keys_before_picker()
        picked = pick_project()
        if picked is None:
            return
        args.cwd = str(picked)
    app = App(args)
    prompt = " ".join(args.prompt).strip()
    if args.print:
        if not prompt and not sys.stdin.isatty():
            prompt = sys.stdin.read().strip()
        if not prompt:
            print("error: -p needs a prompt", file=sys.stderr)
            sys.exit(2)
        app.ensure_models(allow_setup=False)
        sys.exit(app.run_print(prompt))
    app.ensure_models()
    if args.cont or args.resume:
        from .session import list_sessions
        sessions = list_sessions(app.cwd)
        if sessions and args.cont:
            app.load_session(sessions[0]["path"])
        elif sessions:
            app.cmd_resume("")
        else:
            app.ui.info("  no previous conversation in this folder")
    try:
        app.repl(prompt or None)
    except KeyboardInterrupt:
        pass
