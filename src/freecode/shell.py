"""Cross-platform shell execution (Git Bash / PowerShell / cmd on Windows, bash on Linux/macOS)."""
from __future__ import annotations

import atexit
import base64
import itertools
import locale
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .config import IS_WINDOWS, TMP_DIR, ensure_dirs

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(\x07|\x1b\\)|\x1b[@-Z\\-_]")

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


def strip_ansi(s: str) -> str:
    s = ANSI_RE.sub("", s)
    if "\r" not in s:
        return s
    # collapse carriage-return progress bars: keep only the final state of each line
    lines = []
    for line in s.replace("\r\n", "\n").split("\n"):
        if "\r" in line:
            segs = [seg for seg in line.split("\r") if seg.strip()]
            line = segs[-1] if segs else ""
        lines.append(line)
    return "\n".join(lines)


def decode(b: bytes) -> str:
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        enc = locale.getpreferredencoding(False) or "latin-1"
        try:
            return b.decode(enc, errors="replace")
        except LookupError:
            return b.decode("latin-1", errors="replace")


def truncate_middle(s: str, limit: int) -> str:
    if len(s) <= limit:
        return s
    head = int(limit * 0.35)
    tail = limit - head
    omitted = len(s) - limit
    return s[:head] + f"\n\n... [{omitted} characters omitted] ...\n\n" + s[-tail:]


def _find_git_bash() -> Optional[str]:
    candidates: List[Path] = []
    git = shutil.which("git")
    if git:
        gp = Path(git).resolve()
        for up in (gp.parent, gp.parent.parent, gp.parent.parent.parent):
            candidates += [up / "bin" / "bash.exe", up / "usr" / "bin" / "bash.exe"]
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA") and os.path.join(os.environ["LOCALAPPDATA"], "Programs")):
        if base:
            candidates.append(Path(base) / "Git" / "bin" / "bash.exe")
    home = Path.home()
    candidates.append(home / "scoop" / "apps" / "git" / "current" / "bin" / "bash.exe")
    for c in candidates:
        try:
            if c.is_file() and "system32" not in str(c).lower():
                return str(c)
        except OSError:
            continue
    return None


class Shell:
    def __init__(self, preference: str = "auto"):
        self.kind, self.exe = self._detect(preference)
        self.bg: Dict[str, dict] = {}
        self._ids = itertools.count(1)
        atexit.register(self.kill_all)

    # ------------------------------------------------------------------ detection
    @staticmethod
    def _detect(pref: str) -> Tuple[str, str]:
        pref = (pref or "auto").strip()
        low = pref.lower()
        if low not in ("auto", "bash", "powershell", "pwsh", "cmd", "sh"):
            # explicit path
            name = Path(pref).name.lower()
            if "pwsh" in name or "powershell" in name:
                return "powershell", pref
            if name.startswith("cmd"):
                return "cmd", pref
            return "bash", pref
        if not IS_WINDOWS:
            if low in ("powershell", "pwsh") and shutil.which("pwsh"):
                return "powershell", shutil.which("pwsh")  # type: ignore
            return "bash", shutil.which("bash") or "/bin/sh"
        if low in ("auto", "bash"):
            gb = _find_git_bash()
            if gb:
                return "bash", gb
        if low == "cmd":
            return "cmd", os.environ.get("COMSPEC", "cmd.exe")
        pw = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
        return "powershell", pw

    @property
    def description(self) -> str:
        if self.kind == "bash":
            return "Git Bash (bash syntax) on Windows" if IS_WINDOWS else "bash"
        if self.kind == "powershell":
            v = "PowerShell 7" if "pwsh" in self.exe.lower() else "Windows PowerShell 5.1"
            return f"{v} (use PowerShell syntax; chain commands with ';' not '&&')" if "5.1" in v else v
        return "cmd.exe (Windows command prompt syntax)"

    def _argv(self, command: str):
        if self.kind == "bash":
            return [self.exe, "-c", command]
        if self.kind == "powershell":
            prefix = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                      "$OutputEncoding=[System.Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; ")
            # -EncodedCommand avoids every quoting problem with the Windows command line
            encoded = base64.b64encode((prefix + command).encode("utf-16-le")).decode("ascii")
            return [self.exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-EncodedCommand", encoded]
        # cmd: pass a raw command line so quoting survives
        return f'"{self.exe}" /d /s /c "{command}"'

    def _env(self) -> Dict[str, str]:
        env = dict(os.environ)
        env.update({
            "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "GIT_TERMINAL_PROMPT": "0",
            "GIT_PAGER": "cat", "PAGER": "cat", "NO_COLOR": "1", "FORCE_COLOR": "0",
            "npm_config_yes": "true", "CHERE_INVOKING": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        })
        return env

    def _popen(self, command: str, cwd: str, stdout, background: bool):
        kwargs = dict(cwd=cwd, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.STDOUT, env=self._env())
        if IS_WINDOWS:
            flags = CREATE_NEW_PROCESS_GROUP
            if background:
                flags |= CREATE_NO_WINDOW
            kwargs["creationflags"] = flags
        else:
            kwargs["start_new_session"] = True
        return subprocess.Popen(self._argv(command), **kwargs)  # type: ignore[arg-type]

    @staticmethod
    def kill_tree(proc: subprocess.Popen) -> None:
        if proc.poll() is not None:
            return
        try:
            if IS_WINDOWS:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, timeout=15)
            else:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    # ------------------------------------------------------------------ foreground
    def run(self, command: str, cwd: str, timeout: float = 180,
            cancel: Optional[threading.Event] = None, on_output=None) -> Tuple[Optional[int], str, bool]:
        """Returns (exit_code, output, timed_out). Raises KeyboardInterrupt if cancelled."""
        try:
            proc = self._popen(command, cwd, subprocess.PIPE, background=False)
        except FileNotFoundError as e:
            return 127, f"Shell not found: {e}", False
        chunks: List[bytes] = []
        size = [0]

        def reader() -> None:
            assert proc.stdout is not None
            while True:
                b = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
                if not b:
                    break
                if size[0] < 2_000_000:
                    chunks.append(b)
                    size[0] += len(b)
                if on_output:
                    try:
                        on_output(b)
                    except Exception:
                        pass

        th = threading.Thread(target=reader, daemon=True)
        th.start()
        start = time.time()
        timed_out = False
        try:
            while proc.poll() is None:
                if cancel is not None and cancel.is_set():
                    raise KeyboardInterrupt
                if time.time() - start > timeout:
                    timed_out = True
                    self.kill_tree(proc)
                    break
                time.sleep(0.05)
        except KeyboardInterrupt:
            self.kill_tree(proc)
            th.join(timeout=2)
            raise
        th.join(timeout=5)
        out = strip_ansi(decode(b"".join(chunks)))
        return proc.returncode, out, timed_out

    # ------------------------------------------------------------------ background
    def start_background(self, command: str, cwd: str) -> str:
        ensure_dirs()
        sid = f"bg{next(self._ids)}"
        log_path = TMP_DIR / f"{sid}_{int(time.time())}.log"
        fh = open(log_path, "wb")
        proc = self._popen(command, cwd, fh, background=True)
        self.bg[sid] = {"proc": proc, "log": log_path, "fh": fh, "offset": 0, "command": command,
                        "started": time.time()}
        return sid

    def read_background(self, sid: str, wait: float = 0.0) -> str:
        info = self.bg.get(sid)
        if not info:
            ids = ", ".join(self.bg) or "none"
            return f"No background process '{sid}'. Known: {ids}"
        if wait > 0:
            end = time.time() + wait
            while time.time() < end and info["proc"].poll() is None:
                time.sleep(0.2)
        try:
            info["fh"].flush()
        except Exception:
            pass
        try:
            with open(info["log"], "rb") as f:
                f.seek(info["offset"])
                data = f.read()
                info["offset"] += len(data)
        except OSError as e:
            data = f"(could not read log: {e})".encode()
        code = info["proc"].poll()
        status = "running" if code is None else f"exited with code {code}"
        text = strip_ansi(decode(data))
        text = truncate_middle(text, 20000)
        return f"[{sid}] {status}\n$ {info['command']}\n--- new output ---\n{text or '(no new output)'}"

    def kill_background(self, sid: str) -> str:
        info = self.bg.get(sid)
        if not info:
            return f"No background process '{sid}'."
        self.kill_tree(info["proc"])
        try:
            info["fh"].close()
        except Exception:
            pass
        self.bg.pop(sid, None)
        return f"Killed {sid} ({info['command']})"

    def list_background(self) -> List[Tuple[str, str, str]]:
        out = []
        for sid, info in self.bg.items():
            code = info["proc"].poll()
            out.append((sid, "running" if code is None else f"exit {code}", info["command"]))
        return out

    def kill_all(self) -> None:
        for sid in list(self.bg):
            try:
                self.kill_background(sid)
            except Exception:
                pass
