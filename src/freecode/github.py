"""GitHub integration (plan 21): `/pr` and `/prs` on top of git + the GitHub CLI (`gh`).

Nothing here talks to GitHub directly: `gh` holds the login (`gh auth login`), so no token passes through
FreeCode or a model. Pushing asks first and is refused on `main`/`master`; merges are left to the shell tool,
where they always ask (`tools/shell_tools.is_dangerous`).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROTECTED = ("main", "master")
INSTALL_HINT = ("the GitHub CLI (gh) is not installed: `winget install GitHub.cli` (Windows), `brew install gh` "
                "(macOS) or https://cli.github.com, then `gh auth login`")
TEMPLATES = (".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md",
             "docs/pull_request_template.md", "PULL_REQUEST_TEMPLATE.md", "pull_request_template.md")
PR_FIELDS = "number,title,headRefName,statusCheckRollup,reviewDecision,isDraft,url"

BODY_PROMPT = """Write a pull request for these changes.
First line: a short title (max 70 characters, no prefix like "Title:").
Then an empty line, then the description in markdown{template_note}.
Be concrete and short; do not invent tests that were not run.

Commits (git log {base}..HEAD):
{log}

Files changed (git diff --stat {base}...HEAD):
{stat}
{template}"""


def run(args: List[str], cwd: Path, timeout: float = 60) -> Tuple[int, str]:
    """Run git/gh without a shell; (exit code, stdout + stderr). Never raises."""
    try:
        p = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def gh_path() -> Optional[str]:
    return shutil.which("gh")


def current_branch(cwd: Path) -> Optional[str]:
    code, out = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd)
    return out.strip() if code == 0 and out.strip() and out.strip() != "HEAD" else None


def base_branch(cwd: Path) -> str:
    """The remote's default branch (origin/HEAD), else main or master, whichever exists."""
    code, out = run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd)
    if code == 0 and out.strip().startswith("origin/"):
        return out.strip()[len("origin/"):]
    for name in PROTECTED:
        if run(["git", "rev-parse", "--verify", "--quiet", name], cwd)[0] == 0:
            return name
    return "main"


def create_pr(exe: str, cwd: Path, base: str, branch: str, title: str, body: str) -> Tuple[int, str]:
    """`gh pr create`; the body goes through a file (a multi-line argument is not safe on every platform)."""
    fd, path = tempfile.mkstemp(prefix="freecode-pr-", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
        return run([exe, "pr", "create", "--base", base, "--head", branch, "--title", title, "--body-file", path],
                   cwd, timeout=120)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def template(cwd: Path) -> str:
    for rel in TEMPLATES:
        p = Path(cwd) / rel
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8", errors="replace")[:4000]
            except OSError:
                pass
    return ""


def body_prompt(log: str, stat: str, base: str, tmpl: str) -> str:
    note = (", filling in the sections of the repository's pull request template below" if tmpl
            else " with three sections: ## What, ## Why, ## How tested")
    extra = f"\nPull request template:\n{tmpl}" if tmpl else ""
    return BODY_PROMPT.format(template_note=note, base=base, log=log[:4000] or "(none)", stat=stat[:3000] or "(none)",
                              template=extra)


def split_reply(reply: str, fallback_title: str) -> Tuple[str, str]:
    """A model reply -> (title, body). The first non-empty line is the title."""
    lines = (reply or "").strip().splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return fallback_title, ""
    title = lines[0].strip().lstrip("#").strip().strip("*").strip()
    if title.lower().startswith("title:"):
        title = title[6:].strip()
    return (title[:120] or fallback_title), "\n".join(lines[1:]).strip()


def fallback_body(log: str, stat: str) -> str:
    commits = "\n".join(f"- {ln.split(' ', 1)[-1]}" for ln in log.splitlines() if ln.strip()) or "- (no commits)"
    return f"## What\n{commits}\n\n## Files\n```\n{stat.strip() or '(none)'}\n```\n\n## How tested\n(fill in)"


def checks_summary(rollup: Any) -> str:
    """statusCheckRollup -> 'passing' / 'failing (2)' / 'pending' / '-'."""
    if not isinstance(rollup, list) or not rollup:
        return "-"
    fail = pending = 0
    for c in rollup:
        if not isinstance(c, dict):
            continue
        state = str(c.get("conclusion") or c.get("state") or c.get("status") or "").upper()
        if state in ("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"):
            fail += 1
        elif state in ("", "PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "EXPECTED", "REQUESTED"):
            pending += 1
    if fail:
        return f"failing ({fail})"
    return "pending" if pending else "passing"


def review_summary(decision: Any) -> str:
    return {"APPROVED": "approved", "CHANGES_REQUESTED": "changes requested",
            "REVIEW_REQUIRED": "review required"}.get(str(decision or "").upper(), "-")


def parse_pr_list(text: str) -> List[Dict[str, str]]:
    """`gh pr list --json ...` output -> rows for the /prs table. Raises ValueError on bad JSON."""
    data = json.loads(text or "[]")
    if not isinstance(data, list):
        raise ValueError("expected a JSON list")
    rows = []
    for pr in data:
        if not isinstance(pr, dict):
            continue
        rows.append({"number": f"#{pr.get('number', '?')}",
                     "title": str(pr.get("title") or "") + (" (draft)" if pr.get("isDraft") else ""),
                     "branch": str(pr.get("headRefName") or ""),
                     "checks": checks_summary(pr.get("statusCheckRollup")),
                     "review": review_summary(pr.get("reviewDecision")),
                     "url": str(pr.get("url") or "")})
    return rows
