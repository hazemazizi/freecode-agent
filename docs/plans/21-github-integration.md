# 21 — GitHub integration (push, pull requests, merges)

**Goal:** ask FreeCode in plain words to push a branch, open a pull request, check CI, review or merge — safely,
with the user in control of anything that can't be undone.

## What already works (document it, don't rebuild it)
- **git + GitHub CLI through the shell tool:** with `gh` installed and `gh auth login` done, FreeCode can run
  `git push -u origin <branch>`, `gh pr create`, `gh pr checks`, `gh pr merge --squash` (each command asks first,
  unless yolo). `/commit` writes the commit message. The core prompt says "never commit or push unless asked".
- **GitHub MCP server** (stdio only): `~/.freecode/mcp.json` →
  `{"mcpServers": {"github": {"command": "docker", "args": ["run", "-i", "--rm", "-e",
  "GITHUB_PERSONAL_ACCESS_TOKEN", "ghcr.io/github/github-mcp-server"], "env": {"GITHUB_PERSONAL_ACCESS_TOKEN":
  "github_pat_..."}}}}` (or the `github-mcp-server` binary with `"args": ["stdio"]`). MCP tools ask before use.

## Design
1. **Built-in skill `github`** (`src/freecode/skills/github/SKILL.md`, plan 18 format), triggers: `pull request`,
   `pr`, `push`, `merge`, `rebase`, `github`, `gh `, `ci`, `workflow`. Rules it teaches:
   - branch names `feature/…`, `fix/…`; never push to or force-push `main`/`master`; never `--force` without the
     user asking, and then `--force-with-lease`;
   - before a PR: run the tests, `git status` clean, a PR description with *what / why / how tested*, using the
     repository's `.github/pull_request_template.md` when it exists;
   - before a merge: `gh pr checks` green, no conflicts, ask the user; prefer squash; never merge a PR the user
     didn't name; never approve its own PR;
   - prefer `gh` when available, else explain the GitHub web steps.
2. **`/pr [title]`:** pushes the current branch (asks first; refuses on `main`), then `gh pr create` with a title
   and a body the model writes from `git log main..HEAD` + the diff stat. Prints the PR link. Without `gh`: a
   one-line install hint (`winget install GitHub.cli`, then `gh auth login`).
3. **`/prs`:** open pull requests of this repository with CI status and review state (`gh pr list --json
   number,title,headRefName,statusCheckRollup,reviewDecision`), as a table.
4. **Merges always ask**, even in yolo mode: `gh pr merge`, `git push --force*`, `git push` to `main`/`master`,
   `git reset --hard origin/*` are treated as dangerous commands (`tools/shell_tools.is_dangerous`).
5. **Docs:** a "GitHub" section in the README (gh CLI set-up, the MCP config above, the fine-grained token scopes:
   Contents, Pull requests, Issues read/write, Actions read; branch protection on `main`).
6. **Secret guard:** `github_pat_…` / `ghp_…` tokens are already detected (plan 15); make sure `gh auth token`
   output and `mcp.json` values never reach a cloud model (test).

## Tests
Skill discovery + triggers ("open a pull request" loads it); `/pr` with a fake `gh` on PATH (records arguments,
refuses on `main`, asks before pushing); `/prs` parses `gh` JSON; dangerous-command classification for merge /
force-push / push to main (asks even in yolo); a token in command output is redacted.
