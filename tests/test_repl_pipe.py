"""Drive the real interactive REPL with scripted keystrokes (prompt_toolkit pipe input).

Works on Windows and Linux. The agent's output goes to the real terminal, so the rendering can be
inspected; results are written to selftest_repl.log in the project root.
Run: python tests/test_repl_pipe.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

KEY_ENVS = ["NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
            "CEREBRAS_API_KEY", "MISTRAL_API_KEY", "ZAI_API_KEY"]
RESULT = ROOT / "selftest_repl.log"


def main() -> int:
    import mock_server
    srv = mock_server.start()
    td = Path(tempfile.mkdtemp(prefix="freecode-repl-"))
    home, proj = td / "home", td / "proj"
    home.mkdir()
    proj.mkdir()
    for k in KEY_ENVS:
        os.environ.pop(k, None)
    os.environ["FREECODE_HOME"] = str(home)
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    (home / "config.json").write_text(json.dumps({
        "model": "mock:mock-agent", "scout": False, "update_check": False,
        "providers": {"mock": {"base_url": f"http://127.0.0.1:{srv.server_address[1]}/v1", "api_key": "t",
                               "key_envs": ["MOCK_KEY"]},
                      "ollama": {"enabled": False}},
    }))

    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from freecode import cli
    from freecode.shell import Shell

    sh = Shell("auto")
    exe = sys.executable
    os.environ["FREECODE_TEST_PYCMD"] = ('"' + exe.replace("\\", "/") + '"' if sh.kind == "bash" else
                                         ('& "' + exe + '"' if sh.kind == "powershell" else '"' + exe + '"'))

    checks = []

    def check(cond, msg):
        checks.append(("ok" if cond else "FAIL") + ": " + msg)

    args = cli.build_parser().parse_args(["--cwd", str(proj), "--yolo"])
    app = cli.App(args)
    app.ensure_models(allow_setup=False)
    modes_seen = []
    with create_pipe_input() as inp:
        orig = app.ui._make_session
        app.ui._make_session = lambda: orig(pt_input=inp, pt_output=DummyOutput())
        app.ui.interactive = True

        script = [
            ("/help", 1.0),
            ("\x1b[Z", 0.5),              # Shift+Tab: cycle mode
            ("", 0.5),
            ("/mode yolo", 0.8),
            ("line one\x1b\rline two", 2.5),   # Esc+Enter inserts a newline
            ("make hello.py and run it", 6.0),
            ("/todos", 0.8),
            ("/usage", 0.8),
            ("/lessons add Use pytest for the tests in this project", 0.8),
            ("/lessons", 0.8),
            ("/map", 0.8),
            ("autocheck: write calc.py", 5.0),
            ("/undo", 0.8),                  # right after a turn: logged as a failure-report event
            ("/exit", 0.5),
        ]

        def feeder():
            time.sleep(1.5)
            for text, pause in script:
                inp.send_text(text + "\r")
                time.sleep(pause)
                modes_seen.append(app.agent.mode)

        threading.Thread(target=feeder, daemon=True).start()
        t0 = time.time()
        try:
            app.repl()
        except Exception:
            checks.append("FAIL: repl crashed\n" + traceback.format_exc())
        elapsed = time.time() - t0

    msgs = app.session.messages
    users = [m.get("content", "") for m in msgs if m.get("role") == "user"]
    check(any("line one\nline two" in u for u in users), "multi-line input via Esc+Enter")
    check("plan" in modes_seen, f"Shift+Tab cycled the mode yolo->plan (seen: {modes_seen})")
    hello = proj / "hello.py"
    check(hello.exists() and "hello world" in hello.read_text(), "agent created and edited hello.py")
    tool_out = "\n".join(str(m.get("content")) for m in msgs if m.get("role") == "tool")
    check("Exit code: 0" in tool_out, "shell tool ran the script")
    check(len(list((home / "sessions").glob("*.json"))) >= 1, "session saved")
    memo = proj / "FREECODE.md"
    check(memo.exists() and "## Lessons\n- Use pytest for the tests in this project" in memo.read_text(),
          "/lessons add saved a project lesson")
    events = (home / "events.jsonl").read_text(encoding="utf-8") if (home / "events.jsonl").exists() else ""
    check(not (proj / "calc.py").exists() and '"kind": "undo"' in events, "/undo right after a turn is logged")
    check(elapsed < 60, f"finished in {elapsed:.1f}s")
    ok = all(c.startswith("ok") for c in checks)
    report = "\n".join(checks) + ("\nREPL TEST PASSED" if ok else "\nREPL TEST FAILED")
    RESULT.write_text(report + "\n", encoding="utf-8")
    print("\n" + report)
    srv.shutdown()
    shutil.rmtree(td, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
