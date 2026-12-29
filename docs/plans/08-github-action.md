# 08 — FreeCode as a GitHub Action

**Goal:** anyone can add FreeCode to a repo: label an issue `freecode` (or comment `/freecode <task>`) and it
opens a pull request with the fix, using free models. Optional: free AI review comments on pull requests.

## Design
- `action.yml` (composite action) at the repo root, so others use `uses: hazemazizi/freecode-agent@v1`.
  Inputs: `task` (default: issue title + body), `mode` (`fix` | `review`), `max_steps` (40), `model` (auto).
  Keys come from repository secrets passed as env (`NVIDIA_API_KEY`, `GEMINI_API_KEY`, …).
- Steps: setup-python → `pip install` the action's own `requirements.txt` → run
  `python run_freecode.py -p "<task>" --yolo --cwd $GITHUB_WORKSPACE` with `scout: false`, no web tools.
- `fix`: commit on branch `freecode/issue-<n>`, push, open a PR with `gh pr create` (body = FreeCode's summary,
  "Closes #n"). `review`: run read-only (plan mode) on the PR diff and post one review comment.
- **Safety:** only run for trusted authors (`author_association` OWNER/MEMBER/COLLABORATOR) — issue text is
  untrusted input (prompt injection); `permissions:` limited to contents/pull-requests/issues write; job timeout
  20 min; never echo secrets.
- Example workflows in `docs/github-action.md`; enable it on this repo as the live demo.
- Release tag `v1` (`git tag v1`) once it works.

## Tests
Unit-test the task/prompt builder and trusted-author check; try it for real on a test issue in this repo.
