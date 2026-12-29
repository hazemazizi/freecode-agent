# Eval suite — FreeCode's own exam

A repeatable score for "how good is FreeCode", so a change to the code, a prompt, a setting or the model choice
can be shown to be better or worse (plan 10, foundation for plans 11–14).

## Run it

```
freecode eval                                   # all tasks, automatic model choice
freecode eval --model nvidia:moonshotai/kimi-k3 --repeat 3 --label kimi
freecode eval --task py-fix-median --task js-fix-async
freecode eval --compare evals/results/2026-10-09-auto.json evals/results/2026-10-10-auto.json
freecode eval --verify                          # check the tasks themselves (no model, no quota)
freecode eval --list
```

(`python evals/run.py ...` does the same.) Each run copies the task's `start/` folder to a fresh temp folder,
runs `freecode -p --yolo --cwd <tmp> --max-steps 40` with `task.md` as the prompt (5 min timeout), then the
task's `check.py`. It records pass/fail, time, requests, tokens and the model used, prints a table and writes
`evals/results/<date>-<label>.json`.

Free models are noisy: use `--repeat N` for a pass rate per task. The **score** is the average pass rate over the
tasks. `--compare a.json b.json` shows the change per task; add `--fail-on-drop` to exit 1 when the score fell.
Options: `--timeout` (seconds per run), `--max-steps`, `--keep` (keep the temp folders to look at).

Runs use your normal FreeCode settings and keys (`~/.freecode/`), and count towards the daily free quota.
On GitHub: **Actions → eval → Run workflow** (manual only; needs the provider keys as repository secrets).
The results JSON is uploaded as a build artifact.

## The tasks (`tasks/<name>/`)

| File | What |
|---|---|
| `task.md` | the prompt |
| `start/` | starting files |
| `check.py` | `python check.py <workdir> <output.txt>`: exit 0 = pass, 1 = fail, 3 = skipped (e.g. no `node`); may run hidden tests; `output.txt` is what FreeCode printed (for "explain" tasks) |
| `solution/` | files that make the check pass — only for `--verify`, never shown to FreeCode (`ANSWER.md` stands in for FreeCode's answer) |

25 tasks, Python and JavaScript: bug fixes, features, writing tests (checked against broken versions of the
code), refactors, explanations (checked by keywords), web pages, CLI scripts, multi-file changes, one that needs
searching a project and one that needs running a command. Helpers for checks are in `checklib.py`.

Adding a task: create the folder, then `freecode eval --verify --task <name>` must say `ok` (the check fails on
`start/` and passes with `solution/`). `tests/test_evals.py` runs `--verify` on every task in CI.
