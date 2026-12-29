# 12 — Self-improvement loop (nightly, human-approved)

**Goal:** FreeCode improves its own code: every night it picks one improvement, implements it on itself,
proves it with tests + the eval suite, and opens a pull request **for the maintainer to review**. It never merges itself.

## Design
- Needs plans 08 (GitHub Action) and 10 (eval suite).
- `.github/workflows/self-improve.yml`: schedule (nightly) + manual trigger.
- Picks work from, in order: open issues labelled `self-improve`; failure reports (plan 13 below); the next
  unchecked item in `docs/ROADMAP.md`. One item per night, small scope (max ~300 changed lines).
- Runs FreeCode on its own repo (branch `self-improve/<date>-<slug>`), then: unit tests must pass, eval score
  (plan 10, `--repeat 2` on a 10-task subset) must not drop; otherwise no PR (logs the attempt in the issue).
- PR body: what it changed, why, test results, eval before/after. Label `self-improve`.
- Guardrails: workflow permissions limited to contents + pull-requests; cannot edit `.github/workflows/` or
  `evals/` (enforced by a check step that fails the run); job timeout 45 min; quota-aware (plan 03).

## As built (1.6.0)
- `src/freecode/selfimprove.py`, `.github/workflows/self-improve.yml`, the "Self-improvement queue" in
  `docs/ROADMAP.md`, `docs/self-improve.md`. Permissions are contents + pull-requests + **issues** (reading the
  `self-improve` issues and logging failed attempts on them needs it); the loop itself is protected too.

## Tests
Dry-run mode (`--dry-run`: no push) tested in CI against the mock server; guardrail check unit-tested.
