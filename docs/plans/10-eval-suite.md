# 10 — Eval suite: FreeCode's own exam

**Goal:** a repeatable score for "how good is FreeCode", so every change (code, prompt, setting, model choice)
can be proven better or worse. Foundation for plans 11–14.

## Design
- `evals/tasks/<name>/`: `task.md` (the prompt), `start/` (starting files), `check.py` (exit 0 = pass; runs
  hidden tests or inspects files). 25 tasks to start: fix a bug, add a feature, write tests, refactor, explain
  code (checked by keywords), web page, CLI script, multi-file change, a task that needs searching, one that
  needs running commands. Python + JS, small enough to finish in < 5 min.
- `evals/run.py`: for each task copy `start/` to a temp dir, run `freecode -p <task> --yolo --cwd <tmp>`
  (timeout, max steps), run `check.py`, record pass/fail, time, requests, tokens, model used.
- Results to `evals/results/<date>-<label>.json` + a summary table; `--model`, `--task`, `--repeat N`
  (free models are noisy: report pass rate over N runs), `--compare a.json b.json`.
- CI: a manual workflow (`workflow_dispatch`) using repo secrets for keys; not on every push (quota).
- `freecode eval` command wraps `evals/run.py`.

## Tests
The runner itself is tested against the mock LLM server with 2 tiny tasks (one pass, one fail).
