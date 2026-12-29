"""Terminal UI: streaming markdown, tool call display, permission prompts, input line."""
from __future__ import annotations

import contextlib
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.spinner import Spinner
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from .config import HISTORY_FILE, IS_WINDOWS, ensure_dirs

CODE_THEME = "monokai"
MODE_STYLES = {"default": "cyan", "accept-edits": "magenta", "yolo": "bold red", "plan": "bold blue"}
MODE_LABELS = {"default": "ask before edits", "accept-edits": "auto-accept edits", "yolo": "YOLO (no prompts)",
               "plan": "plan mode (read-only)"}
EXT_LEXERS = {".py": "python", ".js": "javascript", ".jsx": "jsx", ".ts": "typescript", ".tsx": "tsx",
              ".html": "html", ".css": "css", ".json": "json", ".md": "markdown", ".sh": "bash",
              ".ps1": "powershell", ".rs": "rust", ".go": "go", ".java": "java", ".c": "c", ".cpp": "cpp",
              ".cs": "csharp", ".php": "php", ".rb": "ruby", ".yml": "yaml", ".yaml": "yaml", ".toml": "toml",
              ".sql": "sql", ".vue": "vue", ".svelte": "html", ".kt": "kotlin", ".swift": "swift",
              ".dart": "dart", ".bat": "batch", ".xml": "xml", ".scss": "scss"}


def _fix_windows_console() -> None:
    if IS_WINDOWS:
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
            except Exception:
                pass
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)  # type: ignore[attr-defined]
        except Exception:
            pass


class _StreamView:
    """Renderable for the live area while a response streams in."""

    def __init__(self, ui: "UI"):
        self.ui = ui
        self.partial = ""
        self.reasoning_tail = ""
        self.status = "Thinking"
        self.started = time.time()
        self.tool_hint = ""

    def __rich__(self):
        parts: List[Any] = []
        height = max(8, self.ui.console.size.height - 6)
        if self.partial:
            lines = self.partial.split("\n")
            if len(lines) > height:
                parts.append(Text("\n".join(lines[-height:])))
            else:
                parts.append(Markdown(self.partial, code_theme=CODE_THEME))
        elif self.reasoning_tail:
            tail = self.reasoning_tail.strip().split("\n")[-3:]
            parts.append(Text("\n".join(l[-160:] for l in tail), style="dim italic"))
        secs = int(time.time() - self.started)
        label = self.tool_hint or self.status
        parts.append(Spinner("dots", text=Text(f" {label}... ({secs}s · Ctrl+C to interrupt)", style="dim")))
        return Group(*parts)


class UI:
    def __init__(self, cfg: Dict[str, Any], interactive: bool = True):
        _fix_windows_console()
        self.cfg = cfg
        self.interactive = interactive and sys.stdin.isatty()
        self.console = Console(highlight=False)
        self.show_thinking = bool(cfg.get("show_thinking"))
        self.live: Optional[Live] = None
        self.view: Optional[_StreamView] = None
        self.buf = ""
        self.reasoning = ""
        self.model_label = ""
        self._pt_session = None
        self.toolbar_fn: Optional[Callable[[], str]] = None
        self.on_shift_tab: Optional[Callable[[], None]] = None
        self.completion_words: List[str] = []
        self.cwd = Path.cwd()

    # ------------------------------------------------------------------ simple output
    def print(self, *a, **kw) -> None:
        self.console.print(*a, **kw)

    def info(self, msg: str) -> None:
        self.console.print(Text(msg, style="dim"))

    def notice(self, msg: str) -> None:
        if self.live is not None:
            self.live.console.print(Text(f"  ! {msg}", style="yellow"))
        else:
            self.console.print(Text(f"  ! {msg}", style="yellow"))

    def error(self, msg: str) -> None:
        self.console.print(Text(f"  x {msg}", style="bold red"))

    def success(self, msg: str) -> None:
        self.console.print(Text(f"  {msg}", style="green"))

    def check_line(self, msg: str, ok: bool) -> None:
        """One auto-check status line: `✓ check passed (...)` in green or `✗ ...` in yellow."""
        self.console.print(Text(f"  {'✓' if ok else '✗'} {msg}", style="green" if ok else "yellow"))

    def markdown(self, text: str) -> None:
        self.console.print(Markdown(text, code_theme=CODE_THEME))

    def rule(self, title: str = "") -> None:
        self.console.rule(title, style="dim")

    # ------------------------------------------------------------------ banner
    def banner(self, version: str, model: str, mode: str, cwd: Path, providers: Dict[str, str]) -> None:
        t = Text()
        t.append("FreeCode", style="bold bright_cyan")
        t.append(f" v{version}", style="dim")
        t.append("  - free AI coding agent\n\n", style="dim")
        t.append("  model  ", style="dim")
        t.append(model + "\n", style="bold")
        t.append("  mode   ", style="dim")
        t.append(MODE_LABELS.get(mode, mode) + "\n", style=MODE_STYLES.get(mode, "cyan"))
        t.append("  cwd    ", style="dim")
        t.append(str(cwd) + "\n", style="white")
        if providers:
            t.append("  keys   ", style="dim")
            t.append(", ".join(providers), style="green")
            t.append("\n")
        t.append("\n  /help commands · @file to attach · !cmd runs shell · Shift+Tab mode · Esc+Enter newline",
                 style="dim")
        self.console.print(Panel(t, border_style="bright_cyan", expand=False))

    # ------------------------------------------------------------------ streaming
    def stream_start(self) -> None:
        self.buf = ""
        self.reasoning = ""
        if not self.interactive:
            return
        self.view = _StreamView(self)
        self.live = Live(self.view, console=self.console, refresh_per_second=10, transient=True,
                         vertical_overflow="crop")
        self.live.start()

    def set_model(self, label: str) -> None:
        self.model_label = label
        if self.view:
            self.view.status = f"Thinking ({label})"

    def _commit_point(self, s: str) -> int:
        in_fence = False
        last = -1
        pos = 0
        lines = s.split("\n")
        for line in lines[:-1]:
            st = line.strip()
            end = pos + len(line) + 1
            if st.startswith("```") or st.startswith("~~~"):
                in_fence = not in_fence
                if not in_fence:
                    last = end
            elif not in_fence and st == "":
                last = end
            pos = end
        return last

    def stream_text(self, text: str) -> None:
        if not text:
            return
        if not self.interactive:
            sys.stdout.write(text)
            sys.stdout.flush()
            self._plain_tail = text[-1:]
            return
        if self.reasoning and self.show_thinking and not self.buf:
            self._commit_reasoning()
        self.buf += text
        cut = self._commit_point(self.buf)
        if cut > 0:
            done, self.buf = self.buf[:cut], self.buf[cut:]
            if done.strip():
                self.live.console.print(Markdown(done, code_theme=CODE_THEME))  # type: ignore[union-attr]
        if self.view:
            self.view.partial = self.buf
            self.view.tool_hint = ""

    def _commit_reasoning(self) -> None:
        if self.reasoning.strip() and self.live is not None:
            self.live.console.print(Text(self.reasoning.strip(), style="dim italic"))
        self.reasoning = ""

    def stream_reasoning(self, text: str) -> None:
        self.reasoning += text
        if self.view:
            self.view.reasoning_tail = self.reasoning[-600:]
            self.view.status = f"Thinking ({self.model_label})" if self.model_label else "Thinking"

    def stream_tool_hint(self, name: str, chars: int = 0) -> None:
        if self.view:
            size = f" · {chars / 1000:.1f}k chars" if chars > 500 else ""
            self.view.tool_hint = f"Preparing {name}{size}"

    def stream_reset(self, why: str = "") -> None:
        if self.buf.strip():
            self.flush_partial()
        self.notice("connection dropped mid-response" + (f" ({why})" if why else "") + "; retrying")

    def flush_partial(self) -> None:
        if self.buf.strip():
            if self.live is not None:
                self.live.console.print(Markdown(self.buf, code_theme=CODE_THEME))
            else:
                self.console.print(Markdown(self.buf, code_theme=CODE_THEME))
        self.buf = ""
        if self.view:
            self.view.partial = ""

    def stream_end(self) -> None:
        if not self.interactive:
            if getattr(self, "_plain_tail", "\n") not in ("\n", ""):
                sys.stdout.write("\n")
                sys.stdout.flush()
            self._plain_tail = ""
            return
        if self.reasoning and self.show_thinking:
            self._commit_reasoning()
        try:
            if self.live is not None:
                self.live.stop()
        finally:
            self.live = None
            self.view = None
        if self.buf.strip():
            self.console.print(Markdown(self.buf, code_theme=CODE_THEME))
        self.buf = ""

    @contextlib.contextmanager
    def spinner(self, text: str):
        if not self.interactive:
            yield
            return
        with self.console.status(Text(text, style="dim"), spinner="dots"):
            yield

    # ------------------------------------------------------------------ tools
    def tool_start(self, title: str) -> None:
        t = Text()
        t.append("● ", style="bright_green")
        name, _, rest = title.partition("(")
        t.append(name, style="bold")
        if rest:
            t.append("(" + rest, style="default")
        self.console.print(t)

    def tool_result(self, summary: str, error: bool = False, display: Any = None) -> None:
        if display is not None:
            self._render_display(display)
        if summary:
            style = "red" if error else "dim"
            lines = summary.strip().split("\n")
            text = lines[0][:300] + (f" (+{len(lines) - 1} lines)" if len(lines) > 1 and error else "")
            self.console.print(Text(f"  └ {text}", style=style))

    def _render_display(self, display: Any) -> None:
        if isinstance(display, tuple) and display:
            kind = display[0]
            if kind == "diff":
                self.show_diff(display[2])
            elif kind == "new":
                self.show_new_file(display[1], display[2])
            elif kind == "todos":
                self.show_todos(display[1])

    def show_diff(self, diff: str, max_lines: int = 80) -> None:
        lines = [l for l in diff.split("\n") if not l.startswith(("---", "+++"))]
        if not lines:
            return
        extra = len(lines) - max_lines
        lines = lines[:max_lines]
        out = Text()
        for l in lines:
            if l.startswith("+"):
                out.append("    " + l + "\n", style="green")
            elif l.startswith("-"):
                out.append("    " + l + "\n", style="red")
            elif l.startswith("@@"):
                out.append("    " + l + "\n", style="cyan dim")
            else:
                out.append("    " + l + "\n", style="dim")
        if extra > 0:
            out.append(f"    ... {extra} more diff lines\n", style="dim")
        self.console.print(out, end="")

    def show_new_file(self, path: str, content: str, max_lines: int = 12) -> None:
        lines = content.rstrip("\n").split("\n")
        shown = "\n".join(lines[:max_lines])
        lexer = EXT_LEXERS.get(Path(path).suffix.lower(), "text")
        try:
            syn = Syntax(shown, lexer, theme=CODE_THEME, line_numbers=True, word_wrap=False,
                         background_color="default")
            self.console.print(Panel(syn, border_style="dim", expand=False, padding=(0, 1)))
        except Exception:
            self.console.print(Text(shown, style="dim"))
        if len(lines) > max_lines:
            self.console.print(Text(f"    ... {len(lines) - max_lines} more lines", style="dim"))

    def show_todos(self, todos: List[Dict[str, str]]) -> None:
        if not todos:
            self.console.print(Text("  (todo list empty)", style="dim"))
            return
        for t in todos:
            st = t.get("status")
            if st == "completed":
                self.console.print(Text(f"    [x] {t['content']}", style="green strike"))
            elif st == "in_progress":
                self.console.print(Text(f"    [>] {t['content']}", style="bold yellow"))
            else:
                self.console.print(Text(f"    [ ] {t['content']}", style="default"))

    @contextlib.contextmanager
    def shell_live(self, command: str):
        if not self.interactive:
            yield None
            return
        state = {"tail": "", "start": time.time()}
        lock = threading.Lock()

        class _View:
            def __rich__(self_inner):
                with lock:
                    tail = state["tail"]
                lines = [l for l in tail.replace("\r", "\n").split("\n") if l.strip()][-6:]
                secs = int(time.time() - state["start"])
                parts: List[Any] = []
                if lines:
                    parts.append(Text("\n".join("    " + l[:200] for l in lines), style="dim"))
                parts.append(Spinner("dots", text=Text(f" Running... ({secs}s · Ctrl+C to stop)", style="dim")))
                return Group(*parts)

        def on_output(b: bytes) -> None:
            try:
                s = b.decode("utf-8", errors="replace")
            except Exception:
                return
            with lock:
                state["tail"] = (state["tail"] + s)[-3000:]

        live = Live(_View(), console=self.console, refresh_per_second=8, transient=True)
        live.start()
        try:
            yield on_output
        finally:
            live.stop()

    # ------------------------------------------------------------------ permissions
    def ask_permission(self, kind: str, title: str, preview: Any, dangerous: bool = False,
                       outside: bool = False, always_label: Optional[str] = None) -> Tuple[str, str]:
        """Returns (decision, feedback). decision: yes | always | no."""
        if not self.interactive:
            return "no", "Not allowed in non-interactive mode (use --mode accept-edits or --yolo)."
        body: Any = Text("")
        if isinstance(preview, tuple):
            pk = preview[0]
            if pk == "diff":
                body = self._diff_text(preview[2])
            elif pk == "new":
                lexer = EXT_LEXERS.get(Path(preview[1]).suffix.lower(), "text")
                body = Syntax(preview[2], lexer, theme=CODE_THEME, line_numbers=True, background_color="default")
            elif pk == "command":
                body = Text()
                body.append("$ ", style="dim")
                body.append(preview[1], style="bold")
                if preview[2]:
                    body.append(f"\n  {preview[2]}", style="dim")
        elif preview:
            body = Text(str(preview))
        if kind == "shell":
            head = "Run this command?"
        elif kind == "mcp":
            head = f"Use this MCP tool? ({title.split('(')[0]})"
        elif kind == "edit":
            head = f"Apply this change? ({title})"
        else:
            head = title
        if dangerous:
            head = "WARNING - potentially destructive. " + head
        if outside:
            head += "  [outside the project folder]"
        self.console.print(Panel(body, title=head, title_align="left",
                                 border_style="red" if dangerous else "yellow", expand=True))
        always = "don't ask again this session"
        if kind == "shell":
            always = "always allow this kind of command"
        elif kind == "mcp":
            always = "always allow this tool this session"
        if always_label:
            always = always_label
        opts = Text()
        opts.append("  [y]", style="bold green")
        opts.append(" yes   ")
        if not dangerous:
            opts.append("[a]", style="bold cyan")
            opts.append(f" yes, {always}\n      ")
        opts.append("[n]", style="bold red")
        opts.append(" no, tell FreeCode what to do instead")
        self.console.print(opts)
        while True:
            try:
                ans = self.console.input("[bold]  > [/bold]").strip().lower()
            except (EOFError, KeyboardInterrupt):
                return "no", "The user interrupted."
            if ans in ("", "y", "yes", "1"):
                return "yes", ""
            if ans in ("a", "always", "2") and not dangerous:
                return "always", ""
            if ans in ("n", "no", "3"):
                try:
                    fb = self.console.input("[dim]  What should FreeCode do instead? (Enter to skip) [/dim]").strip()
                except (EOFError, KeyboardInterrupt):
                    fb = ""
                return "no", fb
            if len(ans) > 3:  # typed feedback directly
                return "no", ans

    def print_plain(self, msg: str) -> None:
        """Text printed as is (no Rich markup), e.g. CHANGELOG entries with [brackets]."""
        self.console.print(Text(msg))

    def ask_yes_no(self, question: str) -> bool:
        """`question [y/n]` - False when nobody can answer (non-interactive)."""
        if not self.interactive:
            return False
        try:
            ans = self.console.input(f"[bold]  {question} [y/n] > [/bold]").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False
        return ans in ("y", "yes")

    def ask_secret(self, label: str, pt_input: Any = None, pt_output: Any = None) -> str:
        """Read an API key without showing it: typed characters appear as *. Raises EOFError/KeyboardInterrupt.
        (pt_input / pt_output: prompt_toolkit pipes for tests)"""
        if pt_input is not None or (self.interactive and sys.stdin.isatty() and sys.stdout.isatty()):
            try:
                from prompt_toolkit import PromptSession
            except ImportError:  # pragma: no cover - prompt_toolkit is a dependency
                return self.console.input(label, password=True)
            return PromptSession(input=pt_input, output=pt_output).prompt(label, is_password=True)
        # piped input (tests, scripts): nothing is echoed by the terminal anyway
        return self.console.input(label)

    def ask_lesson(self, lesson: str, where: str) -> Optional[str]:
        """`Remember "<lesson>"? [y/n/edit]` - returns the lesson to save, or None."""
        if not self.interactive:
            return None
        line = Text()
        line.append("💡 Remember: ", style="bold yellow")
        line.append(f'"{lesson}"')
        line.append(f"? (saved in {where})", style="dim")
        self.console.print(line)
        while True:
            try:
                ans = self.console.input("[bold]  [y/n/edit] > [/bold]").strip()
            except (EOFError, KeyboardInterrupt):
                return None
            low = ans.lower()
            if low in ("y", "yes"):
                return lesson
            if low in ("", "n", "no"):
                return None
            if low in ("e", "edit"):
                try:
                    new = self.console.input("[dim]  lesson (Enter = cancel): [/dim]").strip()
                except (EOFError, KeyboardInterrupt):
                    return None
                return new or None
            if len(ans) > 3:  # typed a better wording directly
                return ans

    def _diff_text(self, diff: str, max_lines: int = 120) -> Text:
        out = Text()
        lines = [l for l in diff.split("\n") if not l.startswith(("---", "+++"))]
        for l in lines[:max_lines]:
            style = "green" if l.startswith("+") else "red" if l.startswith("-") else \
                "cyan" if l.startswith("@@") else "dim"
            out.append(l + "\n", style=style)
        if len(lines) > max_lines:
            out.append(f"... {len(lines) - max_lines} more lines\n", style="dim")
        return out

    # ------------------------------------------------------------------ input
    def _make_session(self, pt_input=None, pt_output=None):
        try:
            from prompt_toolkit import PromptSession
            from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
            from prompt_toolkit.completion import Completer, Completion
            from prompt_toolkit.history import FileHistory
            from prompt_toolkit.key_binding import KeyBindings
        except ImportError:
            return None
        ensure_dirs()
        ui = self

        class FCCompleter(Completer):
            def get_completions(self, document, complete_event):
                text = document.text_before_cursor
                if text.startswith("/") and " " not in text:
                    for w in ui.completion_words:
                        if w.startswith(text):
                            yield Completion(w, start_position=-len(text))
                    return
                word = text.split(" ")[-1] if text else ""
                if word.startswith("@"):
                    frag = word[1:].replace("\\", "/")
                    base_dir, _, prefix = frag.rpartition("/")
                    root = ui.cwd / base_dir if base_dir else ui.cwd
                    try:
                        entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
                    except OSError:
                        return
                    for e in entries[:200]:
                        if e.name.startswith(prefix) and e.name not in (".git", "node_modules", "__pycache__"):
                            full = (base_dir + "/" if base_dir else "") + e.name + ("/" if e.is_dir() else "")
                            yield Completion("@" + full, start_position=-len(word))

        kb = KeyBindings()

        @kb.add("escape", "enter")
        def _(event):
            event.current_buffer.insert_text("\n")

        @kb.add("c-j")
        def _(event):
            event.current_buffer.insert_text("\n")

        @kb.add("s-tab")
        def _(event):
            if ui.on_shift_tab:
                ui.on_shift_tab()
                event.app.invalidate()

        try:
            extra = {}
            if pt_input is not None:
                extra["input"] = pt_input
            if pt_output is not None:
                extra["output"] = pt_output
            from prompt_toolkit.styles import Style
            style = Style.from_dict({"bottom-toolbar": "noreverse", "bottom-toolbar.text": "noreverse"})
            return PromptSession(history=FileHistory(str(HISTORY_FILE)), auto_suggest=AutoSuggestFromHistory(),
                                 completer=FCCompleter(), complete_while_typing=True, key_bindings=kb,
                                 enable_history_search=False, mouse_support=False, style=style, **extra)
        except Exception:
            return None

    def prompt(self) -> Optional[str]:
        """Read one user message. Returns None on EOF. Raises KeyboardInterrupt on Ctrl+C."""
        if self._pt_session is None and self.interactive:
            self._pt_session = self._make_session() or False
        if self._pt_session:
            from prompt_toolkit.formatted_text import HTML

            def toolbar():
                txt = self.toolbar_fn() if self.toolbar_fn else ""
                return HTML(f"<style fg='#888888'>{_escape(txt)}</style>")

            try:
                return self._pt_session.prompt(HTML("<ansibrightcyan><b>&gt; </b></ansibrightcyan>"),
                                               bottom_toolbar=toolbar, multiline=False)
            except EOFError:
                return None
        try:
            return self.console.input("[bold bright_cyan]> [/bold bright_cyan]")
        except EOFError:
            return None

    def models_table(self, rows: List[Tuple[str, str, str, str]], title: str) -> None:
        table = Table(title=title, show_lines=False, header_style="bold", expand=False)
        table.add_column("#", style="dim", justify="right")
        table.add_column("model")
        table.add_column("provider", style="cyan")
        table.add_column("score", justify="right", style="dim")
        table.add_column("ctx", justify="right", style="dim")
        for i, (mid, prov, score, ctx) in enumerate(rows, 1):
            table.add_row(str(i), mid, prov, score, ctx)
        self.console.print(table)


def _escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
