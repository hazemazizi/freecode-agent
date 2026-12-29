---
name: github
description: Push branches, open pull requests, check CI and merge on GitHub safely (git + gh CLI).
triggers: [pull request, pull requests, pr, push, merge, rebase, github, gh, ci, workflow]
---
# GitHub work (branches, pull requests, CI, merges)

The user is in control of anything that can't be undone. Every push or merge command asks first; a merge, a
force-push and a push to `main`/`master` ask even in yolo mode.

## Branches
- Work on a branch, never directly on `main`/`master`: `git switch -c feature/<short-name>` (or `fix/<short-name>`).
- Never push to `main`/`master`, never force-push it. Never `--force` unless the user asked for it, and then use
  `--force-with-lease`.
- Never rewrite history that is already pushed (no rebase/amend of pushed commits) unless the user asked.

## Before opening a pull request
1. Run the project's tests and make them pass.
2. `git status` is clean (everything committed; no secrets, no build output).
3. Push: `git push -u origin <branch>`.
4. Write the description with three parts - **What** changed, **Why**, **How it was tested**. If the repository has
   `.github/pull_request_template.md` (or `.github/PULL_REQUEST_TEMPLATE.md`, `docs/pull_request_template.md`),
   fill in its sections instead.
5. `gh pr create --base main --head <branch> --title "<title>" --body-file <file>` and show the link.
   (`/pr [title]` does steps 3-5 for the current branch.)

## Checking a pull request
- CI: `gh pr checks <number>`; failing logs: `gh run view <run-id> --log-failed`. Fix the cause, push again.
- Reviews and comments: `gh pr view <number> --comments`. Open pull requests: `/prs` or `gh pr list`.

## Merging
- Only merge a pull request the user named, and only after asking: `gh pr checks` all green, no conflicts
  (`gh pr view <n> --json mergeable`).
- Prefer squash: `gh pr merge <n> --squash --delete-branch`.
- Never approve your own pull request; never merge with failing checks or `--admin`.

## Without the GitHub CLI
If `gh` is missing, say so and give the install steps (`winget install GitHub.cli` on Windows,
`brew install gh` on macOS, https://cli.github.com otherwise, then `gh auth login`), or explain the steps on
github.com (Compare & pull request button, Checks tab, Merge button). Never ask the user to paste a token into
the chat; `gh auth login` stores it safely.
