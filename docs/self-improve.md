# Self-improvement loop (plan 12)

> New here? Start with the step-by-step guide [HOW-TO-SELF-IMPROVE.md](HOW-TO-SELF-IMPROVE.md); this page is the
> reference for the nightly loop.

On each run FreeCode improves its own code, one small item at a time, and opens a pull request **for the maintainer to
review**. It never merges anything: merging is always a human decision.

## What a run does

`.github/workflows/self-improve.yml` (**Actions → self-improve → Run workflow**; add a `schedule:` trigger for nightly runs) runs
`python -m freecode.selfimprove run`:

1. **Pick one item**, in this order:
   1. open issues labelled `self-improve` (oldest first);
   2. failure reports — issues drafted by `freecode report --issue` (plan 13) and posted with the same label;
   3. the next unchecked `- [ ]` item under "Self-improvement queue" in [ROADMAP.md](ROADMAP.md).

   Items that already have an open pull request are skipped, and so is an issue that failed 2 nights in a row
   (it is left for a human; `Run workflow` with its number tries it anyway).
2. **Check the quota** (plan 03): a provider key must be set and enough free requests left for the fix and two
   eval runs; otherwise the night is skipped.
3. **Implement it**: FreeCode runs with `--yolo` in a separate git worktree on branch
   `self-improve/<date>-<slug>`. The checkout that runs the loop stays untouched, so the guardrail code and the
   "before" eval use the old code.
4. **Prove it** — no pull request unless all of these pass:
   - **guardrails** (fail the run): no changes under `.github/` or `evals/`, nor to the loop itself
     (`src/freecode/selfimprove.py`, `tests/test_selfimprove.py`); at most 300 changed lines;
   - **unit tests**: the CI test suites;
   - **eval score**: a 10-task subset of the eval suite, 2 runs per task, before vs after — the score must not
     drop.
5. **Open the pull request** (label `self-improve`): what changed and why, test results, the eval table before
   → after, the changed files. A roadmap item is ticked in the same change. When a check fails, the reason is
   written to the run summary and, for an issue, as a comment on the issue.

## Set-up (once)

- Provider keys as repository secrets (the same as for the GitHub Action, see [github-action.md](github-action.md)).
- Settings → Actions → General → "Allow GitHub Actions to create and approve pull requests" (needed to open
  the pull request; nothing in the workflow approves or merges).
- Optional: a fine-grained token with *Contents* and *Pull requests* read/write as the secret
  `SELF_IMPROVE_TOKEN`. Pull requests opened with the default `GITHUB_TOKEN` do **not** start the normal
  `tests` workflow (a GitHub rule); with this token they do. Without it, the run's own test step is the check —
  close and reopen the pull request to run CI.
- Recommended: protect `main` (Settings → Branches) so pull requests need a review before merging.

## Safety

- Permissions: `contents`, `pull-requests` and `issues` (read the queue, comment on failed attempts) only. No
  `actions`/`workflows` permission, and no step merges, approves or enables auto-merge (checked by
  `tests/test_selfimprove.py`).
- Job timeout 45 minutes; one run at a time.
- The item text is untrusted input: it is passed to FreeCode inside `<task>` tags with the rule to treat it as a
  description of the work only; only collaborators can label issues.

## Where the work comes from (plan 13)

- `freecode report --issue` drafts issues from the local failure log (`~/.freecode/events.jsonl`) — read them,
  then post with the printed `gh issue create --label self-improve ...` command. Drafts carry a hidden
  `<!-- freecode-report -->` marker, so the loop takes them after the plain `self-improve` issues.
- `freecode tune --propose` opens its own pull requests (label `self-improve`) when a prompt variant clearly
  wins on the eval suite. Also never merged automatically.

## Try it locally

```
python -m freecode.selfimprove run --dry-run            # everything except push / pull request / comment
python -m freecode.selfimprove run --dry-run --issue 12 --no-eval
```

Options: `--model`, `--max-steps` (40), `--eval-task` (repeatable), `--eval-repeat` (2), `--no-eval`,
`--test-cmd` (repeatable), `--summary FILE`, `--pr-body-out FILE`. A dry run uses your free quota like a real one.
