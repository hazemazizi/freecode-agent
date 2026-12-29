"""`freecode serve --stdio` (plan 09a): the agent behind a JSON-lines protocol, for the VS Code extension.

One JSON object per line on stdin / stdout (UTF-8, ASCII-escaped on stdout). Nothing else is written to stdout:
stray prints from the app go to stderr.

In:
  {"type": "prompt", "text": "...", "id": "optional"}           run one agent turn
  {"type": "permission", "id": "p1", "answer": "yes|no|always", "feedback": "optional, with no"}
  {"type": "cancel"}                                              stop the running turn (like Ctrl+C)
  {"type": "command", "text": "/model kimi", "id": "optional"}   a slash command (not while a turn runs)
Out:
  ready {version, cwd, model, mode} · model {label} · task {task, label, confidence} (the prompt's task type)
  text_delta {text} · reasoning_delta {text}
  tool_start {tool, title} · tool_end {tool, summary, error, display?}  (display: diff / new / todos)
  permission_request {id, kind, title, preview, dangerous, outside, always_label}
  notice {level: info|warning|success|check_ok|check_fail, text} · error {text}
  turn_end {id, summary: {seconds, files_changed, model, requests, prompt_tokens, completion_tokens}}
  command_end {id, command, exit}
Stdin closed (or `/exit`) → the running turn is cancelled, the conversation saved, and the server exits.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from rich.console import Console

from . import __version__

PERMISSION_ANSWERS = ("yes", "no", "always")


class _NoInputConsole(Console):
    """A Rich console for code that uses `ui.console` directly: output becomes notices, input() has no user."""

    def input(self, *a: Any, **kw: Any) -> str:  # type: ignore[override]
        raise EOFError


class _NoticeWriter(io.TextIOBase):
    def __init__(self, emit: Callable[..., None]):
        self.emit = emit

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        text = s.rstrip()
        if text.strip():
            self.emit("notice", level="info", text=text)
        return len(s)


class EventUI:
    """Same interface as ui.UI, but every call becomes a protocol event instead of terminal output."""

    def __init__(self, cfg: Dict[str, Any], emit: Callable[..., None]):
        self.cfg = cfg
        self.emit = emit
        self.interactive = False  # nobody can type answers; permissions go through ask_permission()
        self.console = _NoInputConsole(file=_NoticeWriter(emit), width=100, color_system=None,
                                       force_terminal=False, highlight=False, emoji=False)
        self.show_thinking = bool(cfg.get("show_thinking"))
        self.live = None
        self.view = None
        self.model_label = ""
        self.toolbar_fn: Optional[Callable[[], str]] = None
        self.on_shift_tab: Optional[Callable[[], None]] = None
        self.completion_words: List[str] = []
        self.cwd = Path.cwd()
        self.cancel = threading.Event()  # set by the server on {"type": "cancel"}
        self._tool = ""
        self._lock = threading.Lock()
        self._seq = 0
        self._pending: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------ simple output
    def print(self, *a: Any, **kw: Any) -> None:
        self.console.print(*a, **kw)

    def print_plain(self, msg: str) -> None:
        self.emit("notice", level="info", text=str(msg))

    def info(self, msg: str) -> None:
        self.emit("notice", level="info", text=str(msg).strip())

    def notice(self, msg: str) -> None:
        self.emit("notice", level="warning", text=str(msg))

    def error(self, msg: str) -> None:
        self.emit("error", text=str(msg))

    def success(self, msg: str) -> None:
        self.emit("notice", level="success", text=str(msg))

    def check_line(self, msg: str, ok: bool) -> None:
        self.emit("notice", level="check_ok" if ok else "check_fail", text=str(msg))

    def markdown(self, text: str) -> None:
        self.emit("notice", level="info", text=str(text), markdown=True)

    def rule(self, title: str = "") -> None:
        if title:
            self.info(title)

    def banner(self, *a: Any, **kw: Any) -> None:
        pass

    def models_table(self, rows: List[Tuple[str, str, str, str]], title: str) -> None:
        lines = [title] + [f"{i:>3}. {mid}  ({prov}, score {score}, {ctx})"
                           for i, (mid, prov, score, ctx) in enumerate(rows, 1)]
        self.emit("notice", level="info", text="\n".join(lines))

    # ------------------------------------------------------------------ streaming
    def stream_start(self) -> None:
        pass

    def stream_end(self) -> None:
        pass

    def set_model(self, label: str) -> None:
        if label != self.model_label:
            self.emit("model", label=label)
        self.model_label = label

    def stream_text(self, text: str) -> None:
        if text:
            self.emit("text_delta", text=text)

    def stream_reasoning(self, text: str) -> None:
        if text:
            self.emit("reasoning_delta", text=text)

    def stream_tool_hint(self, name: str, chars: int = 0) -> None:
        pass

    def stream_reset(self, why: str = "") -> None:
        self.notice("connection dropped mid-response" + (f" ({why})" if why else "") + "; retrying")

    def flush_partial(self) -> None:
        pass

    @contextlib.contextmanager
    def spinner(self, text: str):
        yield

    @contextlib.contextmanager
    def shell_live(self, command: str):
        yield None

    # ------------------------------------------------------------------ tools
    def tool_start(self, title: str) -> None:
        self._tool = title.partition("(")[0].strip()
        self.emit("tool_start", tool=self._tool, title=title)

    def tool_result(self, summary: str, error: bool = False, display: Any = None) -> None:
        ev: Dict[str, Any] = {"tool": self._tool, "summary": summary or "", "error": bool(error)}
        shown = _display(display)
        if shown:
            ev["display"] = shown
        self.emit("tool_end", **ev)

    def show_diff(self, diff: str, max_lines: int = 80) -> None:
        self.emit("notice", level="info", text=diff)

    def show_new_file(self, path: str, content: str, max_lines: int = 12) -> None:
        self.emit("notice", level="info", text=f"{path}\n{content}")

    def show_todos(self, todos: List[Dict[str, str]]) -> None:
        self.emit("notice", level="info", text="\n".join(
            f"[{'x' if t.get('status') == 'completed' else '>' if t.get('status') == 'in_progress' else ' '}] "
            f"{t.get('content', '')}" for t in todos) or "(todo list empty)")

    # ------------------------------------------------------------------ permissions
    def ask_permission(self, kind: str, title: str, preview: Any, dangerous: bool = False,
                       outside: bool = False, always_label: Optional[str] = None) -> Tuple[str, str]:
        """Sends permission_request and waits for the matching {"type": "permission"} message."""
        with self._lock:
            self._seq += 1
            pid = f"p{self._seq}"
            slot: Dict[str, Any] = {"event": threading.Event(), "answer": ("no", "")}
            self._pending[pid] = slot
        if self.cancel.is_set():
            slot["answer"] = ("no", "The user cancelled.")
        else:
            self.emit("permission_request", id=pid, kind=kind, title=title, preview=_preview(preview),
                      dangerous=bool(dangerous), outside=bool(outside), always_label=always_label or "")
            while not slot["event"].wait(0.2):
                if self.cancel.is_set():
                    slot["answer"] = ("no", "The user cancelled.")
                    break
        with self._lock:
            self._pending.pop(pid, None)
        decision, feedback = slot["answer"]
        if decision == "always" and dangerous:
            decision = "yes"  # dangerous commands are never allowed for the whole session
        return decision, feedback

    def answer_permission(self, pid: str, answer: str, feedback: str = "") -> bool:
        with self._lock:
            slot = self._pending.get(pid)
        if slot is None or answer not in PERMISSION_ANSWERS:
            return False
        slot["answer"] = (answer, feedback if answer == "no" else "")
        slot["event"].set()
        return True

    def ask_yes_no(self, question: str) -> bool:
        return False

    def ask_lesson(self, lesson: str, where: str) -> Optional[str]:
        return None

    def prompt(self) -> Optional[str]:
        return None


def _display(display: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(display, tuple) or not display:
        return None
    kind = display[0]
    if kind == "diff" and len(display) >= 3:
        return {"kind": "diff", "path": str(display[1]), "diff": str(display[2])}
    if kind == "new" and len(display) >= 3:
        return {"kind": "new", "path": str(display[1]), "content": str(display[2])}
    if kind == "todos" and len(display) >= 2:
        return {"kind": "todos", "todos": list(display[1] or [])}
    return None


def _preview(preview: Any) -> Any:
    if isinstance(preview, tuple) and preview:
        kind = preview[0]
        if kind == "command":
            return {"kind": "command", "command": str(preview[1]),
                    "description": str(preview[2]) if len(preview) > 2 and preview[2] else ""}
        shown = _display(preview)
        if shown:
            return shown
        return {"kind": str(kind), "text": " ".join(str(p) for p in preview[1:])}
    if preview is None or preview == "":
        return None
    return {"kind": "text", "text": str(preview)}


class Server:
    def __init__(self, args: argparse.Namespace, out: Any):
        self.out = out
        self._out_lock = threading.Lock()
        self.app: Any = None
        self.ui: Optional[EventUI] = None
        self.worker: Optional[threading.Thread] = None
        self.args = args
        self.last_task: Optional[str] = None
        self.turn_running = False  # cleared before turn_end, so a message sent right after it is not "busy"

    # ------------------------------------------------------------------ output
    def emit(self, type_: str, **fields: Any) -> None:
        line = json.dumps({"type": type_, **fields}, ensure_ascii=True, default=str)
        with self._out_lock:
            try:
                self.out.write(line + "\n")
                self.out.flush()
            except (OSError, ValueError):
                pass  # the client went away

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        from .cli import App
        from .config import load_config, load_env_files
        load_env_files()
        self.ui = EventUI(load_config(), self.emit)
        self.app = App(self.args, ui=self.ui)
        self.ui.cfg = self.app.cfg
        self.ui.cwd = self.app.cwd
        self.app.ensure_models(allow_setup=False)
        self.app.load_custom_commands()
        self.app.start_mcp(ask_project=False)
        self.emit("ready", version=__version__, cwd=str(self.app.cwd), model=self.app.model_label(),
                  mode=self.app.agent.mode)

    def busy(self) -> bool:
        return self.turn_running and self.worker is not None and self.worker.is_alive()

    def run(self, inp: Any) -> int:
        try:
            self.start()
        except SystemExit as e:
            return int(e.code or 1) if isinstance(e.code, int) else 1
        code = 0
        for raw in inp:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="replace")
            raw = raw.strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                self.emit("error", text="invalid JSON line")
                continue
            if not isinstance(msg, dict):
                self.emit("error", text="each line must be a JSON object")
                continue
            if self.handle(msg) == "exit":
                break
        self.shutdown()
        return code

    def shutdown(self) -> None:
        self.cancel()
        if self.worker is not None:
            self.worker.join(timeout=30)
        app = self.app
        if app is not None:
            app._stopping = True
            for fn in (app.session.save, app.shell.kill_all, app.mcp.stop_all):
                try:
                    fn()
                except Exception:
                    pass

    def cancel(self) -> None:
        if self.ui is not None:
            self.ui.cancel.set()
        if self.app is not None and self.busy():
            self.app.agent.ctx.cancel.set()

    # ------------------------------------------------------------------ messages
    def handle(self, msg: Dict[str, Any]) -> Optional[str]:
        kind = msg.get("type")
        if kind == "permission":
            ok = self.ui is not None and self.ui.answer_permission(str(msg.get("id", "")),
                                                                    str(msg.get("answer", "")).lower(),
                                                                    str(msg.get("feedback") or ""))
            if not ok:
                self.emit("error", text=f"no pending permission request {msg.get('id')!r} "
                                        f"(answer must be one of: {', '.join(PERMISSION_ANSWERS)})")
            return None
        if kind == "cancel":
            if self.busy():
                self.cancel()
            return None
        if kind not in ("prompt", "command"):
            self.emit("error", text=f"unknown message type {kind!r}")
            return None
        text = str(msg.get("text") or "").strip()
        if not text:
            self.emit("error", text=f"{kind} needs a non-empty text")
            return None
        if self.busy():
            self.emit("error", text="busy: a turn is running (send cancel first)")
            return None
        if kind == "command":
            return self.run_command(text, msg.get("id"))
        if self.worker is not None:
            self.worker.join()  # the previous turn already sent turn_end; its thread is just finishing
        self.turn_running = True
        self.worker = threading.Thread(target=self.run_prompt, args=(text, msg.get("id")), daemon=True)
        self.worker.start()
        return None

    def run_command(self, text: str, mid: Any) -> Optional[str]:
        app = self.app
        if not text.startswith("/"):
            self.emit("error", text="commands start with /")
            return None
        result = None
        try:
            result = app.handle_command(text)
        except Exception as e:
            self.emit("error", text=f"{text.split()[0]} failed: {type(e).__name__}: {e}")
        self.emit("command_end", id=mid, command=text.split()[0], exit=result == "exit")
        return "exit" if result == "exit" else None

    def run_prompt(self, text: str, mid: Any) -> None:
        app = self.app
        assert self.ui is not None
        self.ui.cancel.clear()
        start = time.time()
        usage_start = dict(app.mm.usage)
        self.emit_task(text)
        try:
            app.submit(*app.expand_mentions(text))
        except Exception as e:
            from . import events
            events.log_crash(e, "serve")
            self.emit("error", text=f"internal error: {type(e).__name__}: {e}")
        stack = app.agent.ctx.checkpoints.stack
        files = sorted(stack[-1]["files"]) if stack else []
        used = app.mm.last_used
        summary = {
            "seconds": round(time.time() - start, 1),
            "files_changed": [_rel(app.cwd, f) for f in files],
            "model": f"{used.provider}:{used.id}" if used else None,
            "requests": app.mm.usage.get("requests", 0) - usage_start.get("requests", 0),
            "prompt_tokens": app.mm.usage.get("prompt", 0) - usage_start.get("prompt", 0),
            "completion_tokens": app.mm.usage.get("completion", 0) - usage_start.get("completion", 0),
        }
        self.ui.cancel.clear()
        self.turn_running = False
        self.emit("turn_end", id=mid, summary=summary)


    def emit_task(self, text: str) -> None:
        """The task badge (the routing card's task type); never blocks the turn."""
        try:
            from .ratings import TASKS
            from .classifier import refine
            from .taskclass import classify
            guess = refine(classify(text, False, self.last_task), text, self.app.cfg)  # cached model answers only
            self.last_task = guess.task
            self.emit("task", task=guess.task, label=TASKS[guess.task]["label"],
                      confidence=round(guess.confidence, 2))
        except Exception:
            pass


def _rel(cwd: Path, path: str) -> str:
    try:
        return Path(path).resolve().relative_to(cwd).as_posix()
    except (ValueError, OSError):
        return str(path)


def build_parser() -> argparse.ArgumentParser:
    from .cli import MODES
    p = argparse.ArgumentParser(prog="freecode serve",
                                description="Run FreeCode as a JSON-lines server (used by the VS Code extension).")
    p.add_argument("--stdio", action="store_true", help="talk JSON lines over stdin/stdout (the only transport)")
    p.add_argument("--cwd", help="project folder (default: current folder)")
    p.add_argument("-m", "--model", help="model to use")
    p.add_argument("--mode", choices=MODES, help="permission mode (default: from config)")
    p.add_argument("--yolo", action="store_true", help="never ask for permission (careful!)")
    p.add_argument("--speed", action="store_true", help="prefer fast models over the strongest ones")
    p.add_argument("--max-steps", type=int, help="stop a turn after this many model calls")
    p.add_argument("--no-web", action="store_true", help="turn off the web tools")
    p.add_argument("--variant", help="prompt/settings variant")
    return p


def main(argv: List[str]) -> int:
    args = build_parser().parse_args(argv)
    if not args.stdio:
        print("error: only `freecode serve --stdio` is supported", file=sys.stderr)
        return 2
    # App fields that only the normal CLI sets
    args.print = True  # headless: no setup wizard, health check, scout or update check
    args.stats_json = args.answer_file = None
    args.prompt = []
    out = sys.stdout
    try:
        out.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    sys.stdout = sys.stderr  # protect the protocol channel from stray prints
    try:
        return Server(args, out).run(sys.stdin.buffer if hasattr(sys.stdin, "buffer") else sys.stdin)
    finally:
        sys.stdout = out
