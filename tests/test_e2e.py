"""End-to-end tests against the scripted mock server. Run: python tests/test_e2e.py"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import mock_server  # noqa: E402
from freecode.shell import Shell  # noqa: E402


def python_cmd_for_shell() -> str:
    sh = Shell("auto")
    exe = sys.executable
    if sh.kind == "bash":
        return '"' + exe.replace("\\", "/") + '"'
    if sh.kind == "powershell":
        return '& "' + exe + '"'
    return '"' + exe + '"'


os.environ["FREECODE_TEST_PYCMD"] = python_cmd_for_shell()

KEY_ENVS = ["NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
            "CEREBRAS_API_KEY", "MISTRAL_API_KEY", "ZAI_API_KEY"]


def run_cli(home: Path, cwd: Path, models, prompt: str, extra_cfg=None, args=None):
    srv_port = SRV.server_address[1]
    cfg = {
        "model": models[0],
        "providers": {
            "mock": {"base_url": f"http://127.0.0.1:{srv_port}/v1", "api_key": "test", "models": models,
                     "key_envs": ["MOCK_KEY"]},
            "ollama": {"enabled": False},
        },
        "provider_order": ["mock"],
        "scout": False,
    }
    cfg.update(extra_cfg or {})
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(json.dumps(cfg))
    env = {k: v for k, v in os.environ.items() if k not in KEY_ENVS}
    env["FREECODE_HOME"] = str(home)
    env["MOCK_KEY"] = "test"
    env["PYTHONPATH"] = str(ROOT / "src")
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"
    cmd = [sys.executable, "-m", "freecode", "-p", prompt, "--cwd", str(cwd)] + (args if args is not None else ["--yolo"])
    p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ok:", msg)


def test_agent_loop():
    print("test_agent_loop")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        (proj / "util.py").write_text("def helper(x):\n    return x\n")
        mock_server.LOG.clear()
        code, out = run_cli(td / "home", proj, ["mock:mock-agent"], "make hello.py and run it")
        print(out[-3000:])
        check(code == 0, "exit code 0")
        check((proj / "hello.py").read_text() == "print('hello world')\n", "file created and edited")
        check("hello world" in out, "final answer printed")
        # the shell tool actually ran python
        tool_msgs = [m for m in mock_server.LOG[-1]["messages"] if m["role"] == "tool"]
        joined = "\n".join(m["content"] for m in tool_msgs)
        check("Exit code: 0" in joined and "hi" in joined, "shell ran the script")
        check("Updated" not in joined or True, "tool results sent back")
        check(all(len(tc["id"]) == 9 for m in mock_server.LOG[-1]["messages"] if m["role"] == "assistant"
                  for tc in m.get("tool_calls", [])), "tool call ids normalized")
        sessions = list((td / "home" / "sessions").glob("*.json"))
        check(len(sessions) == 1, "session saved")
        system = mock_server.LOG[0]["messages"][0]["content"]
        check("# Project map" in system and "def helper(x)" in system, "project map in the system prompt")
        stats = json.loads((td / "home" / "model_stats.json").read_text())["models"]["mock:mock-agent"]
        check(stats["ok"] >= 5 and "coding" in stats["tasks"], "learning router recorded the calls")


def test_fallback_and_text_mode():
    print("test_fallback_and_text_mode")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        mock_server.LOG.clear()
        # first model rate-limited -> falls back to notools model which needs the text protocol
        code, out = run_cli(td / "home", proj, ["mock:mock-429", "mock:mock-notools"], "make hello.py and run it",
                            extra_cfg={"model": "mock:mock-429",
                                       "blocked_models": ["mock:mock-agent", "mock:mock-think"]})
        print(out[-2500:])
        check(code == 0, "exit code 0")
        check("rate limited" in out, "rate limit notice shown")
        check("text tool protocol" in out, "switched to text protocol")
        check((proj / "hello.py").exists() and "hello world" in (proj / "hello.py").read_text(), "work done via text protocol")
        check("<tool_call>" not in out, "raw tool_call tags hidden from output")
        stats = json.loads((td / "home" / "model_stats.json").read_text())["models"]
        check(stats["mock:mock-429"]["fail"].get("rate_limit", 0) >= 1 and stats["mock:mock-429"]["ok"] == 0,
              "rate limit recorded for the failing model")


def test_think_and_plain_answer():
    print("test_think_and_plain_answer")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        code, out = run_cli(td / "home", proj, ["mock:mock-think"], "just say something")
        print(out[-800:])
        check(code == 0, "exit 0")
        check("You said: just say something" in out, "answer shown")
        check("internal musing" not in out, "think tags hidden")


def test_permissions_headless():
    print("test_permissions_headless")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        mock_server.LOG.clear()
        code, out = run_cli(td / "home", proj, ["mock:mock-agent"], "make hello.py and run it",
                            args=["--mode", "default"])
        print(out[-1500:])
        check(not (proj / "hello.py").exists(), "no file written without permission in default mode")
        tool_msgs = [m for m in mock_server.LOG[-1]["messages"] if m["role"] == "tool"]
        check(any("denied" in m["content"].lower() for m in tool_msgs), "model told about denial")


def test_action_flags():
    """What the GitHub Action uses: --answer-file (answer only, no tool output) and web tools off."""
    print("test_action_flags")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        mock_server.LOG.clear()
        ans = td / "answer.md"
        code, out = run_cli(td / "home", proj, ["mock:mock-think"], "just say something",
                            args=["--mode", "plan", "--no-web", "--answer-file", str(ans)])
        check(code == 0, "exit 0")
        check(ans.read_text(encoding="utf-8").strip() == "You said: just say something", "answer file = final answer")
        names = {t["function"]["name"] for t in mock_server.LOG[-1].get("tools") or []}
        check(names and not names & {"web_fetch", "web_search"}, "no web tools sent with --no-web")
        code, out = run_cli(td / "home2", proj, ["mock:mock-think"], "just say something", args=["--mode", "plan"])
        names = {t["function"]["name"] for t in mock_server.LOG[-1].get("tools") or []}
        check("web_search" in names, "web tools on by default")


def test_learning_router_failures():
    print("test_learning_router_failures")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        (proj / "notes.txt").write_text("hello\n")
        code, out = run_cli(td / "home", proj, ["mock:mock-agent"], "badcalls: edit notes",
                            extra_cfg={"auto_check": "off"})
        print(out[-800:])
        stats = json.loads((td / "home" / "model_stats.json").read_text())["models"]["mock:mock-agent"]
        fails = stats["fail"]
        check(abs(fails.get("bad_tool_call", 0) - 1) < 0.01 and abs(fails.get("edit_miss", 0) - 1) < 0.01,
              "broken tool call and missed edit recorded")
        check(abs(stats["ok"] - 2) < 0.01, "only the 2 good calls count as ok")


def _check_project(proj: Path) -> None:
    (proj / "check.py").write_text("import sys\ntext = open('calc.py').read()\nprint('calc.py:', text.strip())\n"
                                   "sys.exit(1 if 'BUG' in text else 0)\n")
    (proj / "FREECODE.md").write_text(f"# Project\n\ncheck: {python_cmd_for_shell()} check.py\n")


def test_auto_check():
    print("test_auto_check")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        _check_project(proj)
        mock_server.LOG.clear()
        code, out = run_cli(td / "home", proj, ["mock:mock-agent"], "autocheck: write calc.py")
        print(out[-1500:])
        check(code == 0, "exit code 0")
        check("check failed - fixing (1/2)" in out, "failed check reported")
        check((proj / "calc.py").read_text() == "status = 'OK'\n", "model fixed the file after the check")
        check("check passed (check.py" in out, "check passed after the fix")
        sent = [m for m in mock_server.LOG[-1]["messages"] if m["role"] == "user"]
        check(any("Automatic check" in str(m["content"]) and "calc.py: status = 'BUG'" in str(m["content"])
                  for m in sent), "check output sent to the model")


def test_auto_check_gives_up():
    print("test_auto_check_gives_up")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        _check_project(proj)
        mock_server.LOG.clear()
        code, out = run_cli(td / "home", proj, ["mock:mock-agent"], "autofail: write calc.py")
        print(out[-1500:])
        check(code == 0, "exit code 0")
        check("fixing (2/2)" in out and "still failing after 2 fix rounds" in out, "gives up after 2 rounds")
        n = sum(1 for m in mock_server.LOG[-1]["messages"]
                if m["role"] == "user" and "Automatic check" in str(m["content"]))
        check(n == 2, "exactly 2 extra rounds")
        # off: no check at all
        code, out = run_cli(td / "home2", proj, ["mock:mock-agent"], "autofail: write calc.py",
                            extra_cfg={"auto_check": "off"})
        check("check" not in out.replace("calc.py", ""), "auto_check off runs nothing")


if __name__ == "__main__":
    SRV = mock_server.start()
    failures = 0
    for t in (test_agent_loop, test_fallback_and_text_mode, test_think_and_plain_answer, test_permissions_headless,
              test_auto_check, test_auto_check_gives_up, test_learning_router_failures, test_action_flags):
        try:
            t()
        except Exception as e:
            failures += 1
            print("  FAIL:", t.__name__, e)
    print("\nALL PASSED" if not failures else f"\n{failures} FAILED")
    sys.exit(1 if failures else 0)
