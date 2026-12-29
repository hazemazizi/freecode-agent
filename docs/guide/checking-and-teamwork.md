# Checking and teamwork

Free models often say "done" when the work is not done. This page covers how FreeCode checks the work, splits
big tasks between models, and measures itself:

- **auto-check** runs the project's tests or build after every turn that changed files
- **planner + worker** lets a strong model plan and review while a fast model does the work
- the **eval suite** scores FreeCode on 25 real tasks
- **`freecode tune`** uses the eval suite to compare prompt variants

## Auto-check after edits

`autocheck.py` and `Agent._auto_check`.

**When it runs:** at the end of a turn, after the model's final answer, if

- the turn changed files through FreeCode's file tools,
- the mode is not `plan`,
- auto-check is not turned off, and
- a check command can be found.

**Which command.** The `auto_check` setting is `auto` by default, which means:

1. a `check: <command>` line in the project's `FREECODE.md` (`check: off` turns it off for the project)
2. else the first one that fits the project:

| Found | Command |
|---|---|
| `pyproject.toml`, `pytest.ini`, or `tests/*.py` | `python -m pytest -q -x` (or `python3`) |
| `package.json` with a real `test` script | `npm test --silent` |
| `tsconfig.json` | `npx tsc --noEmit` |
| `Cargo.toml` | `cargo check` |
| `go.mod` | `go build ./...` |

`auto_check` can also be `off`, or any command such as `"ruff check . && pytest -q"`. `/check` shows the
current command; `/check on`, `/check off` or `/check <command>` change it.

**Permission.**

- In `default` mode FreeCode asks first.
- In `accept-edits` mode it asks when the command comes from the project's files (a `check:` line in
  `FREECODE.md`, or a detected `npm test` / pytest …): those run code that the model or a cloned repository may
  have written. A command you set yourself (`/check <command>` or `auto_check` in `config.json`) runs without
  asking.
- *always* covers that exact command for this session: if `FREECODE.md` later names another command, FreeCode
  asks again. *no* means the check is off for this session.
- A dangerous check command always asks. In `yolo` mode nothing else asks.

**What happens next.** The check runs with a 120 s limit.

| Result | What FreeCode does |
|---|---|
| passed (exit 0; pytest exit 5, "no tests collected", counts as passed) | `✓ check passed (pytest, 3.2s)`, and the turn is marked as passing |
| failed | the last 60 lines of output go back to the model: *"Automatic check `…` failed: … Fix it."* The turn goes on. At most **2 fix rounds** |
| still failing after 2 rounds | error, the last 15 lines are shown, and the turn counts as *bad* for the learning router (`gave_up: check_still_failing`) |
| timed out | a notice, and nothing is fed back |
| tool missing (exit 127 or 9009, "command not found", "No module named pytest") | a notice, and the check is off for this session; set one with `/check <command>` |

## Planner + worker

`team.py` and `Agent.run_team`. For big tasks, a **strong** model plans, a **fast** model does the work, and the
strong model reviews the result once. You get quicker turns, and less of the strong model's small daily free
quota is used.

```mermaid
flowchart LR
    T[Your task] --> P["Planner (best rated, read-only tools)"]
    P -->|"PLAN: numbered steps, FILES, CHECKS"| W["Worker (fast, reliable, all tools)"]
    W -->|"diff of the turn"| R{"Planner reviews"}
    R -->|OK| Done
    R -->|"up to 5 fixes"| W2["Worker applies them (one round)"] --> Done
```

**When it is used.** Set `planner_worker` with `/team off|auto|on`:

| Setting | Behaviour |
|---|---|
| `off` (default, until the eval suite shows the team is not worse) | never |
| `auto` | for **coding, webdev and data** tasks that are big: more than 400 characters, or 3 or more file names, or 3 or more files of the project map named in the prompt |
| `on` | for every task |

`/plan-do <task>` uses it for one task, whatever the setting.

It is **not** used when:

- the request has images
- you pinned a model yourself with `/model` (`/plan-do` still uses the team)
- fewer than two models can answer right now. Then it is single-model mode, with a notice

**Choosing the pair** (`team.choose`). Only models that can answer right now are considered: not dead, not
cooling down, with quota left.

- The **planner** is the model ranked best for the task (benchmark ratings, eval pass rate and reliability, as
  in [task routing](routing-and-scout.md)).
- The **worker** is the best of the others by this score:

  | Part | Points |
  |---|---|
  | built-in quality score | score ÷ 4 |
  | fast-looking name | +30 |
  | reliability on your tasks | 40 × reliability (0.9 when unknown) |
  | fewer than 30 requests of quota left today | −40 |
  | same provider as the planner (spreads the rate limits) | −5 |

`/team` shows which pair it would pick right now.

**The three phases:**

1. **Plan.** The planner runs as a read-only [sub-agent](agent-loop.md#sub-agents-delegate). It explores, then
   writes `PLAN` (at most 8 steps, naming files and functions), `FILES` and `CHECKS`. The plan is shown to you.
   If the planner fails or returns nothing, the task runs in single-model mode.
2. **Work.** The worker is pinned and gets your task plus the plan. It is told to follow the plan, keep its
   todo list in step with it, run the CHECKS, and explain any change to the plan. This is a normal turn, with
   all tools, permissions and auto-check.
3. **Review** (`planner_review`, on by default). The planner gets the task, the plan and the **diff** of the
   turn (built from the `/undo` snapshots, up to 12,000 characters). It answers `OK`, or a list of at most 5
   fixes. Fixes go back to the worker for **one** more turn.

At the end, FreeCode prints how many requests each model used:
`requests per model: qwen3-coder 14 · kimi-k3 3`.

To decide whether `auto` should be the default, measure it: `freecode tune --variant team`.

## The eval suite

FreeCode's own exam, in `evals/` (`evals/README.md` has the details). It gives a repeatable score, so a change
to the code, a prompt, a setting or the model choice can be shown to be better or worse.

```
freecode eval                                   # all 25 tasks, automatic model choice
freecode eval --model nvidia:moonshotai/kimi-k3 --repeat 3 --label kimi
freecode eval --task py-fix-median --task js-fix-async
freecode eval --compare a.json b.json --fail-on-drop
freecode eval --verify                          # check the tasks themselves (no model, no quota)
```

**How a run works.** For each task:

1. The task's `start/` folder is copied to a temporary folder.
2. `freecode -p --yolo --cwd <tmp> --max-steps 40` runs with `task.md` as the prompt (5-minute limit).
3. The task's `check.py` runs: exit 0 = pass, 1 = fail, 3 = skipped (for example, no `node`). It may run hidden
   tests or look for keywords in the answer.
4. Pass or fail, time, requests, tokens and the model used are recorded.

The **score** is the average pass rate over the tasks. Results go to
`evals/results/<date>-<label>.json`.

**The 25 tasks** are in Python and JavaScript: bug fixes, features, writing tests (checked against broken
versions of the code), refactors, explanations, web pages, CLI scripts, multi-file changes, a search task and a
run-the-command task. Each has a `solution/` that `--verify` uses to prove the check is fair: it must fail on
`start/` and pass on `solution/`. CI runs `--verify` on every task.

**Where the results are used:**

- the [task ranking](routing-and-scout.md#eval-results-evalscorespy) (30% weight once a model has 10 or more
  runs)
- `freecode tune`
- the self-improvement loop

Free models are noisy, so use `--repeat`.

## `freecode tune` and prompt variants

A **variant** is a JSON file in `src/freecode/prompt_variants/` that changes FreeCode's behaviour
(`variants.py`). It can hold:

- `prompt_append`: extra rules after the core prompt
- `core`: a replacement core prompt
- `settings`: config values
- `text_tools`: always use the text tool protocol

The built-in variants:

| Variant | Change |
|---|---|
| `strict-edits` | stricter edit rules: read first, copy `old_string` exactly, re-read after editing |
| `plan-first` | write a short todo list before any change |
| `short-prompt` | a much shorter core prompt (fewer tokens, for small models) |
| `low-temperature` | temperature 0.2, for more predictable tool calls |
| `text-tools` | the `<tool_call>` text protocol instead of native function calling |
| `team` | planner + worker for every task |

Try one with `freecode --variant plan-first`, or set `prompt_variant` in config.

**What tune does.** `freecode tune` runs the eval suite for your current settings and for each variant
(`--repeat 3` by default), then writes a comparison table:

- the score of each variant
- the change against the current settings
- the pass rate per **category** (fix, feature, tests, refactor, explain, search, run)

A variant **clearly wins** when it is at least **5 points** better *and* no category got worse.

With `--propose`, a clear winner becomes a **pull request** that makes it the default. It never merges.

**Per-model tweaks.** With `--model M`, the proposal is a per-model override in
`src/freecode/data/model_overrides.json` instead:

```json
{"models": {"nvidia:some/model": {"text_tools": true, "temperature": 0.2, "variant": "plan-first"}}}
```

These overrides apply whenever that model answers. Your own `model_overrides` setting extends or replaces the
built-in table.
