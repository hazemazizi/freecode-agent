"""Tests for the GitHub integration (plan 21): the `github` skill and its triggers, `/pr` with a fake `gh` on PATH
(refuses on main, asks before pushing, records the arguments), `/prs` reading `gh` JSON, merges / force-pushes /
pushes to main asking even in yolo mode, and GitHub tokens hidden from cloud models.
Run: python tests/test_github.py   (no network needed; needs git)"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-github-")
os.environ["FREECODE_HOME"] = TMP_HOME
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
for k in ("NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY"):
    os.environ.pop(k, None)

from freecode import github, skills  # noqa: E402
from freecode.secrets_guard import SecretGuard  # noqa: E402
from freecode.tools.shell_tools import is_dangerous  # noqa: E402

PASS = [0]

FAKE_GH = r'''
import json, os, sys
args = sys.argv[1:]
if "--body-file" in args:  # log the body itself (the file is deleted right after the call)
    i = args.index("--body-file") + 1
    args[i] = "BODY:" + open(args[i], encoding="utf-8").read()
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\n")
if args[:2] == ["pr", "create"]:
    print("https://github.com/me/proj/pull/7")
elif args[:2] == ["pr", "list"]:
    print(os.environ.get("FAKE_GH_LIST", "[]"))
'''


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True,
                          stdin=subprocess.DEVNULL).stdout.strip()


def fake_gh() -> Path:
    """A `gh` on PATH that records its arguments (one JSON list per line) in $FAKE_GH_LOG."""
    d = Path(tempfile.mkdtemp(prefix="fake-gh-"))
    (d / "gh.py").write_text(FAKE_GH, encoding="utf-8")
    if os.name == "nt":
        (d / "gh.cmd").write_text(f'@"{sys.executable}" "%~dp0gh.py" %*\r\n', encoding="utf-8")
    else:
        sh = d / "gh"
        sh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{d / "gh.py"}" "$@"\n', encoding="utf-8")
        sh.chmod(0o755)
    os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
    os.environ["FAKE_GH_LOG"] = str(d / "calls.jsonl")
    return d / "calls.jsonl"


def calls(log: Path):
    if not log.exists():
        return []
    return [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]


def make_repo() -> Path:
    origin = Path(tempfile.mkdtemp(prefix="freecode-origin-"))
    git(origin, "init", "--bare", "-q")
    repo = Path(tempfile.mkdtemp(prefix="freecode-repo-"))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "a.txt").write_text("one\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "-u", "origin", "main")
    return repo


def make_app(repo: Path, yolo: bool = True):
    from freecode import cli
    (Path(TMP_HOME) / "config.json").write_text(json.dumps({
        "scout": False, "health_check": False, "update_check": False, "routing": "off", "auto_check": "off",
        "providers": {"ollama": {"enabled": False}}}))
    app = cli.App(cli.build_parser().parse_args(["--cwd", str(repo)] + (["--yolo"] if yolo else [])))
    out = {"info": [], "error": [], "success": [], "asked": [], "tables": []}
    app.ui.info = out["info"].append
    app.ui.error = out["error"].append
    app.ui.success = out["success"].append
    app.ui.print = lambda *a, **kw: out["tables"].extend(a)
    return app, out


def test_skill_triggers():
    found = skills.discover(Path(tempfile.mkdtemp()), user_dir=Path(tempfile.mkdtemp()))
    ok("github" in found and found["github"].scope == "builtin", "built-in github skill")
    text = found["github"].text()
    ok("--force-with-lease" in text and "pull_request_template.md" in text and "squash" in text,
       "the skill teaches force-with-lease, the PR template and squash merges")
    names = lambda t: [s.name for s in skills.matching(t, found)]  # noqa: E731
    ok("github" in names("open a pull request for this branch"), "'open a pull request' loads it")
    ok("github" in names("push my branch and check the CI"), "push + CI")
    ok("github" in names("can you merge PR 12?"), "merge / pr")
    ok("github" in names("run gh pr checks"), "gh")
    ok("github" not in names("make the header sticky"), "not for unrelated prompts")
    ok("github" not in names("improve the price display"), "whole words only ('pr' inside 'price')")


def test_dangerous_commands():
    must_ask = ["gh pr merge 12 --squash", "gh  pr merge --auto", "git push --force", "git push --force-with-lease",
                "git push -f origin feature/x", "git push origin +feature/x", "git push origin main",
                "git push -u origin master", "git push origin HEAD:main", "git reset --hard origin/main",
                "npm test && git push origin main"]
    fine = ["git push -u origin feature/main-fix", "git push -u origin fix/login", "gh pr list", "gh pr checks 3",
            "gh pr create --fill", "git push origin maintenance", "git push --follow-tags origin feature/x",
            "git pull origin main", "git switch main", "git push && echo main"]
    for c in must_ask:
        ok(is_dangerous(c), f"dangerous: {c}")
    for c in fine:
        ok(not is_dangerous(c), f"not dangerous: {c}")


def test_merge_asks_in_yolo():
    repo = make_repo()
    app, _ = make_app(repo, yolo=True)
    asked = []
    app.ui.ask_permission = lambda kind, title, preview, dangerous=False, **kw: (asked.append((title, dangerous))
                                                                               or ("no", ""))
    agent = app.agent
    shell = agent.tools["shell"]
    allowed, _ = agent.check_permission(shell, {"command": "gh pr merge 7 --squash --delete-branch"})
    ok(not allowed and asked and asked[-1][1], "gh pr merge asks even in yolo (and is marked dangerous)")
    allowed, _ = agent.check_permission(shell, {"command": "git push origin main"})
    ok(not allowed and len(asked) == 2, "push to main asks even in yolo")
    allowed, _ = agent.check_permission(shell, {"command": "gh pr list"})
    ok(allowed and len(asked) == 2, "gh pr list runs without asking in yolo")


def test_pr_command():
    log = fake_gh()
    repo = make_repo()
    app, out = make_app(repo, yolo=True)
    # on main: refused, nothing pushed, gh not called
    app.ui.ask_yes_no = lambda q: out["asked"].append(q) or True
    app.handle_command("/pr")
    ok(any("on main" in e for e in out["error"]) and not out["asked"] and not calls(log), "/pr refuses on main")

    git(repo, "switch", "-q", "-c", "feature/hello")
    (repo / "hello.py").write_text("print('hello')\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Add hello.py")
    (repo / ".github").mkdir()
    (repo / ".github" / "pull_request_template.md").write_text("## Summary\n## Checklist\n", encoding="utf-8")

    # the user says no: nothing is pushed
    app.ui.ask_yes_no = lambda q: out["asked"].append(q) or False
    app.handle_command("/pr")
    ok(len(out["asked"]) == 1 and "feature/hello" in out["asked"][0], "/pr asks before pushing")
    ok(not calls(log) and "feature/hello" not in git(repo, "ls-remote", "--heads", "origin"), "no -> nothing pushed")

    prompts = []
    app.agent._ask_model = lambda prompt, n, label: (prompts.append(prompt)
                                                     or "Add a hello script\n\n## Summary\nPrints hello.")
    app.ui.ask_yes_no = lambda q: out["asked"].append(q) or True
    app.handle_command("/pr")
    ok("feature/hello" in git(repo, "ls-remote", "--heads", "origin"), "yes -> the branch is pushed")
    ok(prompts and "Add hello.py" in prompts[0] and "hello.py" in prompts[0] and "## Checklist" in prompts[0],
       "the model gets the log, the diff stat and the repository's PR template")
    c = calls(log)
    ok(len(c) == 1 and c[0][:2] == ["pr", "create"], f"gh pr create is called once ({c})")
    args = c[0]
    ok(args[args.index("--base") + 1] == "main" and args[args.index("--head") + 1] == "feature/hello",
       "base main, head = the branch")
    ok(args[args.index("--title") + 1] == "Add a hello script" and "Prints hello." in args[args.index("--body-file") + 1],
       "title and body written by the model")
    ok(any("pull/7" in s for s in out["success"]), "the PR link is printed")

    # a title given by the user wins; a failing model call gives a plain body from the log
    app.agent._ask_model = lambda prompt, n, label: ""
    app.handle_command("/pr My own title")
    args = calls(log)[-1]
    ok(args[args.index("--title") + 1] == "My own title" and "Add hello.py" in args[args.index("--body-file") + 1],
       "user title + fallback body when the model gives nothing")


def test_prs_command_and_parsing():
    rows = github.parse_pr_list(json.dumps([
        {"number": 7, "title": "Add hello", "headRefName": "feature/hello", "reviewDecision": "APPROVED",
         "statusCheckRollup": [{"conclusion": "SUCCESS"}, {"conclusion": "SUCCESS"}]},
        {"number": 8, "title": "Fix login", "headRefName": "fix/login", "reviewDecision": "CHANGES_REQUESTED",
         "isDraft": True, "statusCheckRollup": [{"conclusion": "FAILURE"}, {"status": "IN_PROGRESS"}]},
        {"number": 9, "title": "Docs", "headRefName": "docs", "reviewDecision": "",
         "statusCheckRollup": [{"state": "PENDING"}]},
        {"number": 10, "title": "No CI", "headRefName": "x", "statusCheckRollup": []}]))
    ok([r["checks"] for r in rows] == ["passing", "failing (1)", "pending", "-"], f"CI states ({rows})")
    ok([r["review"] for r in rows] == ["approved", "changes requested", "-", "-"], "review states")
    ok(rows[1]["title"].endswith("(draft)") and rows[0]["number"] == "#7", "draft + number")
    try:
        github.parse_pr_list("not json")
        ok(False, "bad JSON raises")
    except ValueError:
        ok(True, "bad JSON raises ValueError")

    log = fake_gh()
    os.environ["FAKE_GH_LIST"] = json.dumps([{"number": 7, "title": "Add hello", "headRefName": "feature/hello",
                                              "statusCheckRollup": [{"conclusion": "FAILURE"}]}])
    app, out = make_app(make_repo())
    app.handle_command("/prs")
    c = calls(log)
    ok(c and c[-1][:3] == ["pr", "list", "--json"] and "statusCheckRollup" in c[-1][3], "gh pr list --json ...")
    ok(out["tables"] and not out["error"], "a table is printed")
    os.environ["FAKE_GH_LIST"] = "[]"
    app.handle_command("/prs")
    ok(any("no open pull requests" in i for i in out["info"]), "no PRs -> a short note")


def test_no_gh_hint():
    saved = os.environ["PATH"]
    os.environ["PATH"] = str(Path(tempfile.mkdtemp()))   # no gh (and no git) on PATH
    try:
        app, out = make_app(Path(tempfile.mkdtemp()))
        app.handle_command("/pr")
        app.handle_command("/prs")
    finally:
        os.environ["PATH"] = saved
    ok(len(out["error"]) == 2 and all("gh auth login" in e and "winget install GitHub.cli" in e
                                      for e in out["error"]), "without gh: the install hint")


def test_tokens_never_reach_the_model():
    gho = "gho_" + "A1b2C3d4E5" * 4                       # what `gh auth token` prints
    pat = "github_pat_" + "11ABCDEFG0" * 3 + "_" + "xYz9" * 10
    guard = SecretGuard({})
    msgs = guard.redact_messages([
        {"role": "tool", "tool_call_id": "1", "content": f"Exit code: 0\n{gho}\n"},
        {"role": "tool", "tool_call_id": "2", "content": json.dumps(
            {"mcpServers": {"github": {"command": "docker", "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": pat}}}})}])
    text = json.dumps(msgs)
    ok(gho not in text and pat not in text, "gh auth token output and mcp.json values are redacted")
    ok("[SECRET:github_token:" in text, "...replaced by placeholders")


TESTS = (test_skill_triggers, test_dangerous_commands, test_merge_asks_in_yolo, test_pr_command,
         test_prs_command_and_parsing, test_no_gh_hint, test_tokens_never_reach_the_model)

if __name__ == "__main__":
    if not shutil.which("git"):
        print("git not installed - skipping")
        sys.exit(0)
    fails = 0
    for t in TESTS:
        try:
            t()
            print("ok  ", t.__name__)
        except Exception as e:
            import traceback
            traceback.print_exc()
            fails += 1
            print("FAIL", t.__name__, e)
    print(f"{PASS[0]} checks passed" + (f", {fails} tests FAILED" if fails else ""))
    sys.exit(1 if fails else 0)
