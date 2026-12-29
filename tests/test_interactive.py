"""Drive the interactive REPL through a pseudo-terminal (Linux/macOS only). Run: python tests/test_interactive.py"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pexpect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import mock_server  # noqa: E402

KEY_ENVS = ["NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
            "CEREBRAS_API_KEY", "MISTRAL_API_KEY", "ZAI_API_KEY"]


def send(child, text):
    child.send(text + "\r")


def main():
    srv = mock_server.start()
    port = srv.server_address[1]
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        home = td / "home"
        home.mkdir()
        proj = td / "proj"
        proj.mkdir()
        (proj / "notes.txt").write_text("remember the milk\n")
        cfg = {"model": "mock:mock-agent", "scout": False, "update_check": False, "mode": "default",
               "providers": {"mock": {"base_url": f"http://127.0.0.1:{port}/v1", "api_key": "t", "key_envs": ["MOCK_KEY"]},
                             "ollama": {"enabled": False}}}
        (home / "config.json").write_text(json.dumps(cfg))
        env = {k: v for k, v in os.environ.items() if k not in KEY_ENVS}
        env.update({"FREECODE_HOME": str(home), "PYTHONPATH": str(ROOT / "src"), "MOCK_KEY": "t",
                    "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "TERM": "xterm-256color",
                    "COLUMNS": "120", "LINES": "40"})
        child = pexpect.spawn(sys.executable, ["-m", "freecode", "--cwd", str(proj)], env=env,
                              encoding="utf-8", timeout=30, dimensions=(40, 120))
        log = open(os.environ.get("KEEP_LOG") or (td / "log.txt"), "w")
        child.logfile_read = log
        try:
            child.expect("FreeCode")
            child.expect("> ")
            send(child, "/help")
            child.expect("permission mode")
            child.expect("> ")
            # a turn with permission prompts: todo (auto) -> write (ask) -> shell (ask) -> edit (ask)
            send(child, "make hello.py and run it, see @notes.txt")
            child.expect("attached notes.txt")
            child.expect(r"Apply this change\?")
            child.expect("> ")
            send(child, "y")
            child.expect(r"Run this command\?")
            child.expect("> ")
            send(child, "a")          # always allow `python3 hello.py`
            child.expect(r"Apply this change\?")
            child.expect("> ")
            send(child, "a")          # accept edits for the session
            child.expect("hello world", timeout=30)
            child.expect("> ")
            assert (proj / "hello.py").read_text() == "print('hello world')\n"
            # user message contained the attached file
            users = [m for m in mock_server.LOG[-1]["messages"] if m["role"] == "user"]
            assert any("remember the milk" in str(u["content"]) for u in users), "attachment not sent"
            # /undo reverts the edits of the last turn
            send(child, "/undo")
            child.expect("reverted")
            child.expect("> ")
            assert not (proj / "hello.py").exists(), "undo should delete created file"
            # !command
            send(child, "!echo bang-works")
            child.expect("bang-works")
            child.expect("> ")
            # mode cycling via /mode
            send(child, "/mode plan")
            child.expect("plan mode")
            child.expect("> ")
            send(child, "/model")
            child.expect("Pick a number")
            send(child, "")
            child.expect("> ")
            send(child, "/usage")
            child.expect("requests")
            child.expect("> ")
            # plain question
            send(child, "just checking in")
            child.expect("You said:")
            child.expect("> ")
            send(child, "/exit")
            child.expect(pexpect.EOF)
            print("INTERACTIVE TEST PASSED")
        except Exception as e:
            print("INTERACTIVE TEST FAILED:", type(e).__name__, e)
            log.flush()
            print("---- last output ----")
            print((td / "log.txt").read_text()[-4000:])
            sys.exit(1)
        finally:
            log.close()


if __name__ == "__main__":
    main()
