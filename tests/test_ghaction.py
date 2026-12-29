"""Tests for the GitHub Action helpers (ghaction.py): trusted authors, task/prompt builder, PR/review bodies.
Run: python tests/test_ghaction.py   (no network needed)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from freecode import ghaction as gh  # noqa: E402

PASS = [0]


def ok(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def issue(assoc="OWNER", number=7, labels=("freecode",), **extra):
    d = {"number": number, "title": "Add a --verbose flag", "body": "It should print more.",
         "author_association": assoc, "labels": [{"name": n} for n in labels]}
    d.update(extra)
    return d


def test_trusted():
    for a in ("OWNER", "MEMBER", "COLLABORATOR", "owner"):
        ok(gh.is_trusted(a), f"{a} is trusted")
    for a in ("CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "FIRST_TIMER", "NONE", "", None):
        ok(not gh.is_trusted(a), f"{a!r} is not trusted")


def test_parse_command():
    ok(gh.parse_command("/freecode add tests for utils") == "add tests for utils", "task after /freecode")
    ok(gh.parse_command("/freecode") == "", "bare /freecode")
    ok(gh.parse_command("/FreeCode fix it\nand also the docs") == "fix it\nand also the docs", "multi-line task")
    ok(gh.parse_command("thanks!\n/freecode do X") == "do X", "command on a later line")
    ok(gh.parse_command("please run /freecode later") is None, "mid-line mention is not a command")
    ok(gh.parse_command("/freecoder x") is None, "other words don't match")
    ok(gh.parse_command(None) is None, "no body")


def test_issue_labeled():
    ev = {"action": "labeled", "label": {"name": "freecode"}, "issue": issue()}
    r = gh.prepare("issues", ev)
    ok(r["run"] and r["mode"] == "fix", "labelled issue by owner runs fix")
    ok(r["branch"] == "freecode/issue-7" and r["number"] == "7", "branch freecode/issue-<n>")
    ok("Add a --verbose flag" in r["prompt"] and "It should print more." in r["prompt"], "title + body in prompt")
    ok("<task>" in r["prompt"] and "Do not commit" in r["prompt"], "prompt wraps the task and sets the rules")
    r = gh.prepare("issues", {"action": "labeled", "label": {"name": "bug"}, "issue": issue()})
    ok(not r["run"] and "labelled" in r["reason"], "another label does not run")
    r = gh.prepare("issues", {"action": "opened", "issue": issue(labels=())})
    ok(not r["run"], "issue without the label does not run")
    r = gh.prepare("issues", {"action": "labeled", "label": {"name": "freecode"}, "issue": issue("NONE")})
    ok(not r["run"] and "not trusted" in r["reason"], "untrusted issue author is skipped")


def test_issue_comment():
    ev = {"issue": issue("NONE"), "comment": {"body": "/freecode rename foo to bar", "author_association": "MEMBER"}}
    r = gh.prepare("issue_comment", ev)
    ok(r["run"] and "rename foo to bar" in r["prompt"], "maintainer's task on an outsider's issue runs")
    ok("It should print more." not in r["prompt"], "untrusted issue text stays out of the prompt")
    ev["comment"]["body"] = "/freecode"
    ok(not gh.prepare("issue_comment", ev)["run"], "bare /freecode on an untrusted issue is skipped")
    ev = {"issue": issue("OWNER"), "comment": {"body": "/freecode also update README", "author_association": "OWNER"}}
    r = gh.prepare("issue_comment", ev)
    ok(r["run"] and "It should print more." in r["prompt"] and "also update README" in r["prompt"],
       "trusted issue: issue text + extra instructions")
    ev["comment"]["author_association"] = "CONTRIBUTOR"
    ok(not gh.prepare("issue_comment", ev)["run"], "untrusted commenter is skipped")
    ev = {"issue": issue(), "comment": {"body": "nice work", "author_association": "OWNER"}}
    ok(not gh.prepare("issue_comment", ev)["run"], "comments without /freecode are ignored")


def test_review():
    ev = {"issue": issue("NONE", number=12, pull_request={"url": "x"}),
          "comment": {"body": "/freecode review the error handling", "author_association": "OWNER"}}
    r = gh.prepare("issue_comment", ev)
    ok(r["run"] and r["mode"] == "review" and r["number"] == "12", "comment on a PR -> review mode")
    ok("the error handling" in r["prompt"] and "{diff}" in r["prompt"], "focus + diff placeholder in prompt")
    ok(r["branch"] == "", "review mode has no branch")
    pr = {"number": 3, "author_association": "COLLABORATOR"}
    r = gh.prepare("pull_request", {"pull_request": pr}, mode="review")
    ok(r["run"] and r["mode"] == "review", "pull_request event reviews")
    pr["author_association"] = "FIRST_TIME_CONTRIBUTOR"
    ok(not gh.prepare("pull_request", {"pull_request": pr}, mode="review")["run"], "untrusted PR author skipped")


def test_dispatch_and_limits():
    ok(gh.prepare("workflow_dispatch", {}, task="add a CHANGELOG")["run"], "workflow_dispatch with a task runs")
    ok(not gh.prepare("workflow_dispatch", {})["run"], "workflow_dispatch without a task is skipped")
    ok(not gh.prepare("push", {})["run"], "other events are skipped")
    ok(not gh.prepare("workflow_dispatch", {}, mode="merge", task="x")["run"], "unknown mode is skipped")
    long = issue(body="x" * 50000)
    r = gh.prepare("issues", {"action": "labeled", "label": {"name": "freecode"}, "issue": long})
    ok(len(r["prompt"]) < 10000 and "[... cut ...]" in r["prompt"], "huge issue bodies are clipped")


def test_bodies_and_main():
    b = gh.pr_body("Added the flag.\n", "7")
    ok(b.startswith("Added the flag.") and "Closes #7" in b and "FreeCode" in b, "PR body: summary + Closes + footer")
    ok("Closes" not in gh.pr_body("x", ""), "no issue -> no Closes line")
    ok(gh.review_body("").startswith("## FreeCode review") and "could not" in gh.review_body(""), "empty review")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        ev = td / "event.json"
        ev.write_text(json.dumps({"action": "labeled", "label": {"name": "freecode"}, "issue": issue()}))
        out = td / "out.txt"
        old = dict(os.environ)
        try:
            os.environ.update({"GITHUB_EVENT_PATH": str(ev), "GITHUB_EVENT_NAME": "issues", "GITHUB_OUTPUT": str(out),
                               "RUNNER_TEMP": str(td), "FREECODE_MODE": "fix", "FREECODE_TASK": ""})
            ok(gh.main(["prepare"]) == 0, "prepare exits 0")
        finally:
            os.environ.clear()
            os.environ.update(old)
        lines = dict(line.split("=", 1) for line in out.read_text().splitlines())
        ok(lines["run"] == "true" and lines["branch"] == "freecode/issue-7", "outputs written to GITHUB_OUTPUT")
        ok("Add a --verbose flag" in Path(lines["prompt_file"]).read_text(), "prompt written to a file")
        (td / "answer.md").write_text("Did it.")
        ok(gh.main(["pr-body", str(td / "answer.md"), str(td / "pr.md"), "7"]) == 0, "pr-body exits 0")
        ok("Closes #7" in (td / "pr.md").read_text(), "pr-body file written")
        ok(gh.main([]) == 2, "usage error without a command")


if __name__ == "__main__":
    fails = 0
    for t in (test_trusted, test_parse_command, test_issue_labeled, test_issue_comment, test_review,
              test_dispatch_and_limits, test_bodies_and_main):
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
