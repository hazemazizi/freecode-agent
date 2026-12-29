"""Tests for the self-improvement loop (selfimprove.py, plan 12): work picking, guardrails, quota check, the
workflow's limits, and a full --dry-run against the mock LLM server in a temporary git repository.
Run: python tests/test_selfimprove.py"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import mock_server  # noqa: E402
from freecode import selfimprove as si  # noqa: E402

PASS = [0]
GIT_ID = ["-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "init.defaultBranch=main",
          "-c", "commit.gpgsign=false"]
KEY_ENVS = ["NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
            "CEREBRAS_API_KEY", "MISTRAL_API_KEY", "ZAI_API_KEY"]
ROADMAP = """# Roadmap

## Later
- [ ] not in the queue

## Self-improvement queue
- [x] already done
- [ ] {first}
- [ ] second item
"""


def ok(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def issue(n, title="Fix a thing", labels=("self-improve",), body="details", comments=()):
    return {"number": n, "title": title, "body": body, "labels": [{"name": x} for x in labels], "state": "OPEN",
            "comments": [{"body": c} for c in comments]}


def test_pick_work():
    roadmap = ROADMAP.format(first="first item")
    ok(si.roadmap_items(roadmap) == ["first item", "second item"], "only unchecked items under the queue heading")
    item = si.pick_work([], [], roadmap)
    ok(item["source"] == "roadmap" and item["title"] == "first item" and item["slug"] == "first-item",
       "no issues -> next roadmap item")
    item = si.pick_work([], [{"title": "Self-improve: first item", "body": ""}], roadmap)
    ok(item["title"] == "second item", "roadmap item with an open PR is skipped")
    report = issue(3, "Crash in edit_file", body=si.REPORT_MARKER + "\ncounts")
    plain = issue(9, "Add --json to models")
    item = si.pick_work([report, plain, issue(1, labels=("bug",))], [], roadmap)
    ok(item["source"] == "issue" and item["number"] == 9, "labelled issues before failure reports")
    item = si.pick_work([report, issue(1, labels=("bug",))], [], roadmap)
    ok(item["source"] == "report" and item["number"] == 3, "failure reports before the roadmap")
    item = si.pick_work([plain], [{"title": "x", "body": "Closes #9"}], roadmap)
    ok(item["source"] == "roadmap", "issue with an open PR is skipped")
    item = si.pick_work([plain], [{"title": "x", "body": "Closes #91"}], roadmap)
    ok(item["number"] == 9, "#91 is not #9")
    tried = issue(5, comments=[si.ATTEMPT_MARKER] * si.MAX_ATTEMPTS)
    ok(si.pick_work([tried], [], "") is None, f"issue that failed {si.MAX_ATTEMPTS} nights is left for a human")
    ok(si.pick_work([tried], [], "", only_issue=5)["number"] == 5, "--issue picks it anyway")
    ok(si.pick_work([plain], [], roadmap, only_issue=4) is None, "--issue with an unknown issue -> nothing")
    ok(si.pick_work([], [], "# no queue\n- [ ] x\n") is None, "nothing to do")
    ok(si.branch_name({"title": "Add --json!", "slug": "add-json"}, "2026-10-09") == "self-improve/2026-10-09-add-json",
       "branch self-improve/<date>-<slug>")
    p = si.build_prompt(plain | {"source": "issue"})
    ok("<task>" in p and "Add --json to models" in p and ".github/" in p and "Do not commit" in p, "prompt rules")


def test_guardrails():
    ok(si.check_changes([(10, 2, "src/freecode/cli.py"), (5, 0, "tests/test_x.py")]) == [], "normal change passes")
    for path in (".github/workflows/tests.yml", "evals/run.py", "evals/tasks/py-x/check.py",
                 "src/freecode/selfimprove.py", "tests/test_selfimprove.py", ".github\\workflows\\x.yml"):
        probs = si.check_changes([(1, 0, path)])
        ok(len(probs) == 1 and "protected" in probs[0], f"{path} is protected")
    ok(si.check_changes([(1, 0, "docs/evals.md"), (1, 0, "src/freecode/evals.py")]) == [], "similar names are ok")
    probs = si.check_changes([(250, 30, "a.py"), (None, None, "img.png"), (21, 0, "b.py")])
    ok(len(probs) == 1 and "301 changed lines" in probs[0], "more than 300 changed lines is too big")
    ok(si.parse_numstat("3\t1\tsrc/a.py\n-\t-\tlogo.png\n") == [(3, 1, "src/a.py"), (None, None, "logo.png")],
       "numstat parsing (binary files)")


def test_quota():
    cfg = {"providers": {"ollama": {"enabled": False}}, "daily_limits": {}}
    for k in KEY_ENVS:
        os.environ.pop(k, None)
    good, msg = si.quota_check(cfg, 100)
    ok(not good and "no provider keys" in msg, "no keys -> skipped")
    os.environ["OPENROUTER_API_KEY"] = "x"
    try:
        good, msg = si.quota_check(cfg, si.requests_needed(10, 2, 40))
        ok(not good and "not enough free quota" in msg, "OpenRouter's 50 a day is not enough")
        os.environ["NVIDIA_API_KEY"] = "x"
        good, msg = si.quota_check(cfg, si.requests_needed(10, 2, 40))
        ok(good and "nvidia" in msg, "NVIDIA's 1000 a day is enough")
    finally:
        os.environ.pop("OPENROUTER_API_KEY", None)
        os.environ.pop("NVIDIA_API_KEY", None)


def test_workflow_limits():
    wf = (ROOT / ".github" / "workflows" / "self-improve.yml").read_text(encoding="utf-8")
    perms = re.search(r"^permissions:\n((?:  .+\n)+)", wf, re.MULTILINE)
    ok(perms is not None, "workflow sets permissions")
    granted = {l.split(":")[0].strip(): l.split(":")[1].split("#")[0].strip() for l in perms.group(1).splitlines()}
    ok(set(granted) == {"contents", "pull-requests", "issues"}, f"only contents, pull-requests, issues ({granted})")
    ok("actions" not in granted and "workflows" not in granted, "cannot touch workflows or Actions")
    ok("timeout-minutes: 45" in wf, "job timeout 45 minutes")
    ok("workflow_dispatch:" in wf and "cron:" not in wf, "manual trigger only")
    never = re.compile(r"gh\s+pr\s+merge|--auto\b|merge_pull|enable_pr_auto_merge|pulls/\d*/?merge", re.IGNORECASE)
    src = (ROOT / "src" / "freecode" / "selfimprove.py").read_text(encoding="utf-8")
    ok(not never.search(wf) and not never.search(src), "nothing in the loop can merge a pull request")


def run_git(cwd: Path, *args: str) -> str:
    p = subprocess.run(["git", *GIT_ID, *args], cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {p.stdout.decode()}")
    return p.stdout.decode("utf-8", "replace")


def make_repo(td: Path, first: str) -> Path:
    repo = td / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "docs" / "ROADMAP.md").write_text(ROADMAP.format(first=first), encoding="utf-8")
    (repo / "evals").mkdir()
    for name in ("run.py", "checklib.py"):
        shutil.copy(ROOT / "evals" / name, repo / "evals" / name)
    shutil.copytree(ROOT / "tests" / "eval_tasks", repo / "evals" / "tasks")
    (repo / "README.md").write_text("test repo\n", encoding="utf-8")
    run_git(repo, "init", "-q")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "start")
    return repo


def setup_home(home: Path, port: int) -> None:
    home.mkdir(parents=True, exist_ok=True)
    cfg = {"model": "mock:mock-agent", "provider_order": ["mock"], "scout": False, "health_check": False,
           "update_check": False, "auto_check": "off", "repo_map_tokens": 0,
           "providers": {"mock": {"base_url": f"http://127.0.0.1:{port}/v1", "api_key": "test",
                                  "models": ["mock:mock-agent"], "key_envs": ["MOCK_KEY"]},
                         "ollama": {"enabled": False}}}
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    for k in KEY_ENVS:
        os.environ.pop(k, None)
    os.environ["FREECODE_HOME"] = str(home)
    os.environ["MOCK_KEY"] = "test"
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    os.environ["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")


def dry_run(repo: Path, td: Path, *extra: str):
    summary, body = td / "summary.md", td / "pr.md"
    for f in (summary, body):
        if f.exists():
            f.unlink()
    env = dict(os.environ)
    p = subprocess.run([sys.executable, "-m", "freecode.selfimprove", "run", "--dry-run", "--repo", str(repo),
                        "--issues-json", str(td / "queue.json"), "--summary", str(summary), "--pr-body-out", str(body),
                        "--eval-tasks-dir", str(repo / "evals" / "tasks"), "--eval-repeat", "1", *extra],
                       cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    out = p.stdout.decode("utf-8", "replace")
    return (p.returncode, out, summary.read_text(encoding="utf-8") if summary.exists() else "",
            body.read_text(encoding="utf-8") if body.exists() else "")


def test_dry_run(td: Path):
    (td / "queue.json").write_text(json.dumps({"issues": [], "pulls": []}), encoding="utf-8")
    repo = make_repo(td, "selfimprove-ok: add a greeting file")
    py = "{python}"  # replaced by the running Python (a Windows path would not survive shlex)
    code, out, summary, body = dry_run(repo, td, "--eval-task", "mock-pass", "--eval-task", "mock-fail",
                                       "--test-cmd", f"{py} -c \"print('tests pass')\"")
    print(out[-3000:])
    ok(code == 0, "dry run exits 0")
    ok("Dry run: would push `self-improve/" in summary and "selfimprove-ok" in summary, "summary says what it would do")
    ok("Eval score: 50.0% -> 50.0%" in summary, "eval before/after on the subset (mock tasks)")
    ok("## What changed" in body and "greet.txt" in body and "| **score** | **50.0%** | **50.0%** |" in body,
       "PR body: change, eval table")
    ok("✅" in body and "self-improvement queue" in body and "never merges" in body, "PR body: tests, why, footer")
    ok("greet.txt" in body.split("## Files")[1] and "ROADMAP.md" in body.split("## Files")[1],
       "the roadmap item is ticked in the same change")
    ok(run_git(repo, "status", "--porcelain").strip() == "", "the main checkout is untouched")
    ok("self-improve/" not in run_git(repo, "branch", "--list") and "candidate" not in run_git(repo, "worktree", "list"),
       "dry run cleans up its branch and worktree")

    code, out, summary, body = dry_run(repo, td, "--no-eval", "--test-cmd", f"{py} -c \"import sys; sys.exit(1)\"")
    ok(code == 0 and "No pull request: unit tests failed" in summary and not body, "failing tests -> no PR, logged")

    repo2 = make_repo(td / "two", "selfimprove-guard: change the CI")
    code, out, summary, body = dry_run(repo2, td, "--no-eval")
    ok(code == 1 and "guardrail check failed" in summary and ".github/workflows/evil.yml" in summary and not body,
       "a change to .github/ fails the run")

    (td / "queue.json").write_text(json.dumps({"issues": [], "pulls": []}), encoding="utf-8")
    (repo2 / "docs" / "ROADMAP.md").write_text("# nothing queued\n", encoding="utf-8")
    code, out, summary, body = dry_run(repo2, td, "--no-eval")
    ok(code == 0 and "Nothing to do" in summary, "empty queue -> nothing to do")


def main():
    test_pick_work()
    test_guardrails()
    test_quota()
    test_workflow_limits()
    srv = mock_server.start()
    saved = dict(os.environ)
    try:
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            setup_home(td / "home", srv.server_address[1])
            test_dry_run(td)
    finally:
        srv.shutdown()
        os.environ.clear()
        os.environ.update(saved)
    print(f"all {PASS[0]} self-improve tests passed")


if __name__ == "__main__":
    main()
