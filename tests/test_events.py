"""Tests for failure reports and self-tuning (plan 13): events.py (logging never crashes, scrubbing, grouping,
report, issue drafts), the agent's event hooks, variants.py (prompt variants, model overrides) and tune.py
(comparison math, proposal). Run: python tests/test_events.py"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import mock_server  # noqa: E402
from freecode import events, selfimprove, tune, variants  # noqa: E402

PASS = [0]
KEY_ENVS = ["NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
            "CEREBRAS_API_KEY", "MISTRAL_API_KEY", "ZAI_API_KEY"]
GIT_ID = ["-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "init.defaultBranch=main",
          "-c", "commit.gpgsign=false"]


def ok(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


# ------------------------------------------------------------------ events.py
def test_scrub():
    s = events.scrub("old_string was not found in src/app/main.py (line 12): 'secret code here'\nmore")
    ok("secret" not in s and "src/app" not in s and "12" not in s, f"no content, paths or numbers ({s})")
    ok(s.startswith("old_string was not found in <path>"), "the error kind stays readable")
    ok(events.scrub("C:\\Users\\me\\x.txt missing") == "<path> missing", "Windows paths")
    ok(events.scrub(None) == "" and len(events.scrub("x" * 500)) == 100, "empty / clipped")


def test_log_and_never_crash(td: Path):
    events.EVENTS_FILE = td / "events.jsonl"
    events.log_event("tool_error", tool="edit_file", error="old_string was not found", model="mock:m", extra=None)
    events.log_event("loop", tool="read_file", files=["a", "b"], n=3)
    try:
        {}["missing"]
    except KeyError as e:
        events.log_crash(e, "repl")
    rows = [json.loads(l) for l in events.EVENTS_FILE.read_text(encoding="utf-8").splitlines()]
    ok([r["kind"] for r in rows] == ["tool_error", "loop", "crash"], "events appended as JSON lines")
    ok("extra" not in rows[0] and rows[0]["version"] and rows[0]["ts"], "empty context dropped, version + time kept")
    ok(rows[2]["error"] == "KeyError" and "test_events.py" in rows[2]["at"], "crash: type + where")
    events.EVENTS_FILE = td  # a folder: writing fails
    events.log_event("crash", error="X")
    events.EVENTS_FILE = td / "events.jsonl"
    events.log_event("loop", tool=object())  # odd values are stringified
    ok(True, "logging into an unwritable place does not raise")
    events.ENABLED[0] = False
    before = events.EVENTS_FILE.read_text(encoding="utf-8")
    events.log_event("loop", tool="x")
    ok(events.EVENTS_FILE.read_text(encoding="utf-8") == before, "events_log off -> nothing logged")
    events.ENABLED[0] = True
    old, events.MAX_BYTES = events.MAX_BYTES, 2000
    for i in range(60):
        events.log_event("loop", tool=f"t{i}")
    events.MAX_BYTES = old
    ok(events.EVENTS_FILE.stat().st_size < 2500, "log is trimmed when it gets too big")


def test_group_and_report(td: Path):
    now = time.time()
    path = td / "g.jsonl"
    old = (time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - 40 * 86400)))
    recent = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - 3600))
    lines = [{"ts": old, "kind": "crash", "error": "OldError", "at": "x.py:1 f"}]
    lines += [{"ts": recent, "kind": "tool_error", "tool": "edit_file", "error": "old_string was not found",
               "model": "nvidia:a/kimi", "version": "1.6.0"}] * 4
    lines += [{"ts": recent, "kind": "crash", "error": "KeyError", "at": "agent.py:9 run_turn", "version": "1.6.0"}] * 2
    lines += [{"ts": recent, "kind": "gave_up", "reason": "max_steps"}]
    path.write_text("\n".join(json.dumps(l) for l in lines) + "\nnot json\n", encoding="utf-8")
    evs = events.load(path, days=30, now=now)
    ok(len(evs) == 7, "last 30 days only, bad lines skipped")
    groups = events.group(evs)
    ok([g["count"] for g in groups] == [4, 2, 1], "grouped by kind + signature, biggest first")
    ok(groups[0]["signature"] == "edit_file: old_string was not found", "tool error signature")
    ok(groups[1]["signature"] == "KeyError at agent.py:9 run_turn", "crash signature")
    text = events.report_text(groups)
    ok("4x" in text and "kimi" in text and "max_steps" in text and "OldError" not in text, "report text")
    ok(len(events.group(evs * 5 + [{"kind": f"k{i}", "ts": recent} for i in range(20)])) == 10, "top 10")
    ok("No problems" in events.report_text([]), "empty report")
    d = events.issue_draft(groups[0])
    ok(d["title"].startswith("Failure report: tool_error") and events.REPORT_MARKER in d["body"],
       "issue draft: title + failure-report marker")
    ok(events.REPORT_MARKER == selfimprove.REPORT_MARKER, "the self-improve loop recognises the drafts")
    paths = events.write_drafts(groups, td / "drafts")
    ok(len(paths) == 3 and paths[0].with_suffix(".title").is_file(), "--issue writes the top 3 drafts")
    events.EVENTS_FILE = path
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        events.main(["--issue", "--out", str(td / "drafts2")])
    out = buf.getvalue()
    ok("gh issue create --label self-improve" in out and "nothing was posted" in out, "prints commands, posts nothing")


# ------------------------------------------------------------------ variants + tune math
def test_variants():
    names = variants.names()
    ok({"strict-edits", "plan-first", "short-prompt", "low-temperature", "text-tools"} <= set(names), "variants")
    for n in names:
        v = variants.load(n)
        ok(v.get("description") and (v.get("prompt_append") or v.get("core") or v.get("settings")
                                     or v.get("text_tools")), f"variant {n} is valid")
    ok(variants.load("") is None and variants.load("default") is None, "no variant")
    try:
        variants.load("nope")
        ok(False, "unknown variant raises")
    except ValueError as e:
        ok("plan-first" in str(e), "unknown variant lists the known ones")
    cfg = {"prompt_variant": "low-temperature", "temperature": None}
    variants.apply_settings(cfg)
    ok(cfg["temperature"] == 0.2, "variant settings applied")

    class Cand:
        key, id = "mock:m1", "m1"
    cfg = {"model_overrides": {"m1": {"temperature": 0.1, "variant": "plan-first", "junk": 1}}}
    ok(variants.model_override(cfg, Cand()) == {"temperature": 0.1, "variant": "plan-first"}, "override by model id")
    ok(variants.active(cfg, Cand())["name"] == "plan-first", "per-model variant")
    ok(variants.active({"prompt_variant": "nope"}) is None, "bad setting -> normal prompt, no crash")
    data = json.loads(variants.OVERRIDES_FILE.read_text(encoding="utf-8"))
    ok(isinstance(data.get("models"), dict), "data/model_overrides.json is a table")


def summ(score, rates):
    return {"score": score, "per_task": {t: {"pass_rate": r} for t, r in rates.items()}}


def test_tune_math():
    ok(tune.category("py-fix-median") == "fix" and tune.category("js-write-tests") == "tests", "categories")
    ok(tune.category("py-extract-function") == "refactor" and tune.category("web-dark-mode") == "feature",
       "categories (refactor, feature)")
    base = summ(50.0, {"py-fix-a": 0.5, "py-explain-b": 1.0, "py-add-c": 0.0})
    res = {"a": summ(60.0, {"py-fix-a": 1.0, "py-explain-b": 1.0, "py-add-c": 0.0}),          # +10, none worse
           "b": summ(70.0, {"py-fix-a": 1.0, "py-explain-b": 0.5, "py-add-c": 0.6}),          # +20, explain worse
           "c": summ(53.0, {"py-fix-a": 0.6, "py-explain-b": 1.0, "py-add-c": 0.0})}          # +3, too small
    rows = tune.compare(base, res)
    by = {r["name"]: r for r in rows}
    ok(by["a"]["wins"] and by["a"]["diff"] == 10.0, "+10 points, no category worse -> wins")
    ok(not by["b"]["wins"] and by["b"]["worse"] == ["explain"], "a worse category blocks a bigger win")
    ok(not by["c"]["wins"], "less than 5 points is not a clear win")
    ok(tune.winner(rows) == "a", "winner")
    ok(tune.winner(tune.compare(base, {"c": res["c"]})) is None, "no winner")
    ok(tune.compare(base, {"d": summ(55.0, {"py-fix-a": 1.0})})[0]["wins"], "exactly +5 wins")
    t = tune.table_md(base, rows, "x")
    ok("| a | 60.0% | +10.0 |" in t and "**wins**" in t and "worse in explain" in t, "comparison table")


def run_git(cwd: Path, *a: str) -> str:
    p = subprocess.run(["git", *GIT_ID, *a], cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if p.returncode != 0:
        raise RuntimeError(p.stdout.decode())
    return p.stdout.decode()


def test_propose(td: Path):
    repo = td / "repo"
    (repo / "src" / "freecode" / "data").mkdir(parents=True)
    shutil.copy(ROOT / "src" / "freecode" / "config.py", repo / "src" / "freecode" / "config.py")
    shutil.copy(variants.OVERRIDES_FILE, repo / "src" / "freecode" / "data" / "model_overrides.json")
    run_git(repo, "init", "-q")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "start")
    title, diff = tune.propose("plan-first", None, "table", repo, dry_run=True)
    ok("default prompt variant" in title and '+    "prompt_variant": "plan-first",' in diff, "default switch")
    title, diff = tune.propose("low-temperature", "nvidia:x/Model-1", "table", repo, dry_run=True)
    ok("nvidia:x/Model-1" in title and '"temperature": 0.2' in diff and '"variant"' not in diff,
       "per-model override (settings only, no prompt variant)")
    ok(run_git(repo, "status", "--porcelain").strip() == "" and "self-tune" not in run_git(repo, "branch"),
       "dry run: checkout untouched, branch removed")


# ------------------------------------------------------------------ hooks + --variant, against the mock server
def run_cli(home: Path, cwd: Path, prompt: str, extra_cfg=None, args=()):
    cfg = {"model": "mock:mock-agent", "provider_order": ["mock"], "scout": False, "health_check": False,
           "update_check": False, "auto_check": "off",
           "providers": {"mock": {"base_url": f"http://127.0.0.1:{SRV[0].server_address[1]}/v1", "api_key": "t",
                                  "models": ["mock:mock-agent"], "key_envs": ["MOCK_KEY"]},
                         "ollama": {"enabled": False}}}
    cfg.update(extra_cfg or {})
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(json.dumps(cfg))
    cwd.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in KEY_ENVS}
    env.update(FREECODE_HOME=str(home), MOCK_KEY="t", PYTHONPATH=str(ROOT / "src"), NO_PROXY="127.0.0.1,localhost",
               no_proxy="127.0.0.1,localhost")
    p = subprocess.run([sys.executable, "-m", "freecode", "-p", prompt, "--cwd", str(cwd), "--yolo", *args],
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def test_hooks(td: Path):
    home, cwd = td / "h1", td / "w1"
    cwd.mkdir(parents=True)
    (cwd / "notes.txt").write_text("hello\n")
    code, out = run_cli(home, cwd, "badcalls please")
    rows = [json.loads(l) for l in (home / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    kinds = [(r["kind"], r.get("tool"), r.get("error")) for r in rows]
    ok(("tool_error", "(unknown tool)", "unknown tool") in kinds, f"unknown tool logged ({kinds})")
    ok(any(k == "tool_error" and t == "edit_file" and "old_string" in (e or "") for k, t, e in kinds),
       "edit miss logged")
    ok(all(r.get("model") == "mock:mock-agent" for r in rows), "with the model")
    ok("badcalls" not in json.dumps(rows) and "notes.txt" not in json.dumps(rows), "no prompt or file names")
    home2 = td / "h2"
    code, out = run_cli(home2, td / "w2", "say something", {"max_steps_per_turn": 1}, ["--max-steps", "1"])
    code, out = run_cli(home2, td / "w2", "autofail now", {}, ["--max-steps", "1"])
    rows = [json.loads(l) for l in (home2 / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    ok(any(r["kind"] == "gave_up" and r["reason"] == "max_steps" for r in rows), "max steps -> gave_up")
    home3 = td / "h3"
    code, out = run_cli(home3, td / "w3", "say hi", {"events_log": False}, ["--max-steps", "1"])
    code, out = run_cli(home3, td / "w3", "autofail now", {"events_log": False}, ["--max-steps", "1"])
    ok(not (home3 / "events.jsonl").exists(), "events_log false -> no log file")


def test_variant_flag(td: Path):
    mock_server.LOG.clear()
    code, out = run_cli(td / "h4", td / "w4", "say hi", {}, ["--variant", "plan-first"])
    sys_prompt = mock_server.LOG[-1]["messages"][0]["content"]
    ok(code == 0 and "# Plan first" in sys_prompt, "--variant adds the variant's rules to the system prompt")
    code, out = run_cli(td / "h4", td / "w4", "say hi", {}, ["--variant", "short-prompt"])
    ok("expert software engineer" not in mock_server.LOG[-1]["messages"][0]["content"], "short-prompt replaces core")
    code, out = run_cli(td / "h4", td / "w4", "say hi", {"prompt_variant": "low-temperature"})
    ok(mock_server.LOG[-1].get("temperature") == 0.2, "variant settings reach the request")
    code, out = run_cli(td / "h4", td / "w4", "say hi", {"model_overrides": {"mock:mock-agent": {
        "temperature": 0.7, "text_tools": True}}})
    req = mock_server.LOG[-1]
    ok(req.get("temperature") == 0.7 and not req.get("tools"), "model override: temperature + text tools")
    code, out = run_cli(td / "h4", td / "w4", "say hi", {}, ["--variant", "nope"])
    ok(code == 2 and "unknown prompt variant" in out, "unknown --variant -> error")


def test_tune_run(td: Path):
    """freecode tune end to end on the mock eval tasks: --variant reaches the runs, a table is written."""
    home = td / "h5"
    run_cli(home, td / "w5", "say hi")  # writes the config
    env = {k: v for k, v in os.environ.items() if k not in KEY_ENVS}
    env.update(FREECODE_HOME=str(home), MOCK_KEY="t", PYTHONPATH=str(ROOT / "src"), NO_PROXY="127.0.0.1,localhost",
               no_proxy="127.0.0.1,localhost")
    p = subprocess.run([sys.executable, "-m", "freecode", "tune", "--variant", "plan-first", "--repeat", "1",
                        "--tasks-dir", str(ROOT / "tests" / "eval_tasks"), "--results-dir", str(td / "res")],
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    out = p.stdout.decode("utf-8", "replace")
    ok(p.returncode == 0 and "No variant wins clearly" in out, "tune runs and finds no clear winner on the mock")
    tables = list((td / "res").glob("tune-*.md"))
    ok(len(tables) == 1 and "| plan-first | 50.0% | +0.0 |" in tables[0].read_text(encoding="utf-8"),
       "comparison table written")
    runs = list((td / "res").glob("tune-*/plan-first/*.json"))
    ok(runs and json.loads(runs[0].read_text(encoding="utf-8"))["variant"] == "plan-first", "eval ran the variant")


SRV = []


def main():
    test_scrub()
    test_variants()
    test_tune_math()
    SRV.append(mock_server.start())
    saved_file = events.EVENTS_FILE
    try:
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            test_log_and_never_crash(td)
            test_group_and_report(td)
            events.EVENTS_FILE = saved_file
            test_propose(td)
            test_hooks(td)
            test_variant_flag(td)
            test_tune_run(td)
    finally:
        events.EVENTS_FILE = saved_file
        SRV[0].shutdown()
    print(f"all {PASS[0]} event / tuning tests passed")


if __name__ == "__main__":
    main()
