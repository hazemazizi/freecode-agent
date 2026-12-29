"""Tests for the eval runner (evals/run.py) against the mock LLM server. Run: python tests/test_evals.py"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "evals"))

import mock_server  # noqa: E402
import run as evals  # noqa: E402

TASKS = ROOT / "tests" / "eval_tasks"
KEY_ENVS = ["NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
            "CEREBRAS_API_KEY", "MISTRAL_API_KEY", "ZAI_API_KEY"]


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ok:", msg)


def call(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = evals.main(argv)
    return code, buf.getvalue()


def setup_home(home: Path, port: int) -> None:
    home.mkdir(parents=True, exist_ok=True)
    cfg = {
        "model": "mock:mock-agent",
        "providers": {
            "mock": {"base_url": f"http://127.0.0.1:{port}/v1", "api_key": "test", "models": ["mock:mock-agent"],
                     "key_envs": ["MOCK_KEY"]},
            "ollama": {"enabled": False},
        },
        "provider_order": ["mock"],
        "scout": False,
    }
    (home / "config.json").write_text(json.dumps(cfg))
    for k in KEY_ENVS:
        os.environ.pop(k, None)
    os.environ["FREECODE_HOME"] = str(home)
    os.environ["MOCK_KEY"] = "test"
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"


def test_run_and_results(td: Path):
    print("test_run_and_results")
    results = td / "results"
    code, out = call(["--tasks-dir", str(TASKS), "--results-dir", str(results), "--label", "mock run",
                      "--timeout", "120"])
    print(out)
    check(code == 0, "runner exits 0")
    files = list(results.glob("*.json"))
    check(len(files) == 1 and files[0].name.endswith("-mock_run.json"), "results file named <date>-<label>.json")
    data = json.loads(files[0].read_text(encoding="utf-8"))
    runs = {r["task"]: r for r in data["runs"]}
    check(runs["mock-pass"]["status"] == "pass", "the task the mock solves passes")
    check(runs["mock-fail"]["status"] == "fail", "the task the mock does not solve fails")
    check(runs["mock-pass"]["requests"] == 2, "requests are recorded (2 model calls)")
    check(runs["mock-pass"]["prompt_tokens"] > 0 and runs["mock-pass"]["completion_tokens"] > 0, "tokens recorded")
    check(runs["mock-pass"]["model"] == "mock:mock-agent", "model used is recorded")
    check(runs["mock-pass"]["seconds"] > 0 and not runs["mock-pass"]["timed_out"], "time recorded, no timeout")
    check(data["summary"]["score"] == 50.0 and data["summary"]["passed"] == 1, "score 50% (1 of 2)")
    check("score 50.0%" in out and "mock-pass" in out and "100%" in out, "summary table printed")
    return files[0]


def test_repeat_and_compare(td: Path, first: Path):
    print("test_repeat_and_compare")
    results = td / "results"
    code, out = call(["--tasks-dir", str(TASKS), "--results-dir", str(results), "--label", "only pass",
                      "--task", "mock-pass", "--repeat", "2"])
    check(code == 0, "runner exits 0 with --repeat 2")
    second = next(p for p in results.glob("*-only_pass.json"))
    data = json.loads(second.read_text(encoding="utf-8"))
    check(len(data["runs"]) == 2 and [r["run"] for r in data["runs"]] == [1, 2], "two runs of the one task")
    check(data["summary"]["per_task"]["mock-pass"]["pass_rate"] == 1.0, "pass rate over the runs")
    code, out = call(["--compare", str(first), str(second)])
    print(out)
    check(code == 0, "compare exits 0")
    check("score 50.0% -> 100.0%" in out, "compare shows the score change")
    check("mock-fail" in out and "-" in out, "compare lists tasks missing from one side")
    code, _ = call(["--compare", str(second), str(first), "--fail-on-drop"])
    check(code == 1, "--fail-on-drop exits 1 when the score dropped")
    code, _ = call(["--compare", str(first), str(second), "--fail-on-drop"])
    check(code == 0, "--fail-on-drop exits 0 when it did not")


def test_verify_real_tasks():
    print("test_verify_real_tasks")
    tasks = evals.find_tasks(evals.TASKS_DIR)
    check(len(tasks) >= 25, f"at least 25 eval tasks ({len(tasks)})")
    check(any(t.name.startswith("js-") for t in tasks) and any(t.name.startswith("py-") for t in tasks),
          "Python and JS tasks")
    code, out = call(["--verify"])
    print(out)
    check(code == 0, "every task fails on start/ and passes with solution/")
    code, out = call(["--verify", "--tasks-dir", str(TASKS)])
    check(code == 0, "the mock tasks verify too")
    code, out = call(["--list"])
    check(code == 0 and "py-fix-median" in out, "--list shows the tasks")


def test_freecode_eval_command():
    print("test_freecode_eval_command")
    import subprocess
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    p = subprocess.run([sys.executable, "-m", "freecode", "eval", "--list"], env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=60)
    out = p.stdout.decode("utf-8", "replace")
    check(p.returncode == 0 and "js-fix-async" in out, "`freecode eval --list` runs evals/run.py")


def main():
    srv = mock_server.start()
    try:
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            setup_home(td / "home", srv.server_address[1])
            first = test_run_and_results(td)
            test_repeat_and_compare(td, first)
            test_verify_real_tasks()
            test_freecode_eval_command()
    finally:
        srv.shutdown()
    print("\nall eval runner tests passed")


if __name__ == "__main__":
    main()
