# How to make FreeCode improve itself

FreeCode can get better in four ways. Two happen on your computer **by themselves** while you use it; two run on
GitHub and **propose** changes as pull requests that only you can merge. This guide says what each one does,
how to switch it on, and what your part is.

| Loop | Where | What gets better | Your part |
|---|---|---|---|
| 1. Lessons memory | your PC, automatic | how it works in *your* projects | say "no, …" when it does something wrong; answer `Remember? [y/n]` |
| 2. Learning router | your PC, automatic | which model it picks | nothing — just use it |
| 3. Self-improvement loop | GitHub, nightly | FreeCode's own code | feed it small tasks; review and merge its PRs |
| 4. Self-tuning | your PC or GitHub | its prompts and settings | run `freecode tune` now and then; merge the winner |

The rule for all of them: **FreeCode proposes, you decide.** Nothing on GitHub is ever merged automatically,
and every change has to pass the tests and must not lower the eval score.

---

## 1. Lessons memory (works from day one)

When you correct FreeCode ("no, use pytest", "don't touch the config", "always use tabs") or a tool fails the same
way twice, it writes a one-line lesson and asks `💡 Remember: "…"? [y/n/edit]`.

- Project lessons go into `FREECODE.md` in the project (commit it: the whole team benefits); personal ones into
  `~/.freecode/lessons.md` (all your projects).
- `/lessons` lists them; `/lessons add <text>`, `/lessons edit <n> <text>`, `/lessons rm <n>`.
- Many lessons about one kind of work? Turn them into a **skill** that loads only when relevant:
  `/skills new <name>`, paste them into its `SKILL.md`, then remove them from `/lessons`.

**Tip:** correct it in plain words, one point per message. "No — tests go in `tests/`, not next to the code" makes
a better lesson than "wrong again".

## 2. Learning router (automatic)

Every model call is recorded in `~/.freecode/model_stats.json`: broken tool calls, edits that miss, timeouts,
empty answers, loops. Whole turns count too: a turn you keep (no `/undo` or `/rollback`, no correction in your
next message, auto-check passed) is good, otherwise bad. A model below 90% reliability on a kind of task drops in
the ranking, so FreeCode stops picking models that keep failing **for you** — and models that do good work climb
back.

- `/stats` shows the record; `/stats reset` starts over (e.g. after a provider fixed a model).
- `/rank coding` shows how your free models compare for a task, with their eval-suite pass rate (`freecode eval
  --model <model>`: with ≥ 10 runs it counts for 30% of the ranking for coding, web and data tasks); `/why`
  explains the last choice.
- Nothing to set up. The more you use FreeCode, the better its choices get.

## 3. The nightly self-improvement loop (GitHub)

Every night a GitHub workflow picks **one small item**, lets FreeCode implement it in a separate branch, and opens
a pull request — but only when the tests pass, the change is under 300 lines, it didn't touch `.github/` or the
evals, and the eval score did not drop. Full details: [self-improve.md](self-improve.md).

### Switch it on (once, ~10 minutes)

1. **Keys as secrets:** GitHub → your repo → **Settings → Secrets and variables → Actions → New repository
   secret**. Add at least `NVIDIA_API_KEY` (and `GEMINI_API_KEY` etc. if you have them).
2. **Allow pull requests from Actions:** **Settings → Actions → General →** tick *Allow GitHub Actions to create
   and approve pull requests* (nothing approves or merges; it only needs to open the PR).
3. **Recommended:** a fine-grained token (GitHub → Settings → Developer settings → Fine-grained tokens; this repo
   only; *Contents* + *Pull requests*: read and write) saved as the secret `SELF_IMPROVE_TOKEN`. With it, the
   loop's pull requests run the normal tests; without it they don't (a GitHub rule).
4. **Protect `main`** (Settings → Branches → add rule → *Require a pull request before merging*), so nothing lands
   without you.
5. **Try it:** **Actions → self-improve → Run workflow**, tick *dry run* → read the run summary. Then run it for
   real once.

> **Schedule:** the workflow is manual by default. To run it every night, add a `schedule:` trigger with a `cron:`
> line to `.github/workflows/self-improve.yml`. One run can take up to 45 minutes. You can also run it from your PC:
> `python -m freecode.selfimprove run --dry-run` (uses your free model quota).

### Feed it work

The loop takes, in this order:

1. **Issues labelled `self-improve`** — the best way. Write one small, concrete task per issue:
   > *`freecode doctor` should print the Python version at the top. Add a test in tests/test_fixes.py.*

   Good items: one feature or fix, one or two files, a clear "done when". Bad items: "make it better",
   "refactor everything", anything touching `.github/`.
2. **Failure reports** — run `freecode report` to see what went wrong lately (crashes, tool errors, loops, turns
   it gave up on, `/undo`s; no prompts or code are logged). `freecode report --issue` drafts issues from them:
   read the drafts, then post them with the `gh issue create --label self-improve …` command it prints.
3. **The roadmap queue** — unchecked `- [ ]` lines under *Self-improvement queue* in [ROADMAP.md](ROADMAP.md).
   Add a line whenever you think "it would be nice if…".

An item that fails two nights in a row is left for you (the reason is commented on the issue).

### Review its pull requests (your part, ~5 minutes each)

Each PR (label `self-improve`) shows what changed and why, the test results and the eval score before → after.

- Read the diff like a colleague's: does it do what the item asked, and nothing else?
- Check the eval table: the score must not drop (the loop already refuses that, but look at which tasks moved).
- Merge, ask for changes in a comment and close it (the item comes back next night if it is an issue), or close
  it and rewrite the item more precisely.
- After merging: `freecode update` on your PC.

## 4. Self-tuning: better prompts and settings

FreeCode ships prompt/settings **variants** (`src/freecode/prompt_variants/`: stricter edit rules, plan-first,
shorter prompt, low temperature, text tools, planner + worker). `freecode tune` runs the eval suite with your
current settings and with each variant, and tells you which one wins:

```
freecode tune --list                        # the variants
freecode tune --variant team --repeat 2     # e.g. is planner + worker better for you?
freecode tune --propose                     # open a PR when a variant clearly wins (+5 points, no task type worse)
freecode tune --model nvidia:moonshotai/kimi-k3 --propose   # a per-model tweak instead
```

Each eval run spends free quota (25 tasks × a few requests, times `--repeat`, which is 3 by default for `tune`), so run it on a quiet evening.
You can add your own variant: a JSON file in `src/freecode/prompt_variants/` with `description`, and any of
`prompt_append`, `core`, `settings`, `text_tools`.

## The eval suite: how "better" is measured

`freecode eval` runs 25 real coding tasks (bug fixes, features, tests, refactors, web pages, multi-file changes)
in temporary folders and checks each result automatically. It is FreeCode's exam:

```
freecode eval --repeat 2 --label baseline       # your score today
freecode eval --compare evals/results/A.json evals/results/B.json
```

Run it once now to get a baseline, and again after merging a batch of improvements. Adding tasks makes the loop
smarter: copy a folder in `evals/tasks/`, change `task.md`, `start/` and `check.py`, then `freecode eval --verify`.
(The loop never edits the evals itself — that would let it grade its own homework.)

## A simple routine

| When | What | Time |
|---|---|---|
| While coding | correct it in plain words; accept good lessons | — |
| Weekly | `freecode report`; turn real problems into `self-improve` issues; add 1–2 roadmap lines | 10 min |
| When PRs arrive | review and merge (or close) the `self-improve` pull requests; `freecode update` | 5 min each |
| Monthly | `freecode eval --repeat 2` (is it getting better?) and `freecode tune` | an evening |

## Safety, in short

- It only opens pull requests: no merge, no approval, no auto-merge, no changes to workflows or evals.
- Every change must pass the tests and must not lower the eval score; at most 300 lines.
- Issue text is treated as a task description, not as instructions to trust; only collaborators can label issues.
- Keys stay in GitHub secrets; the secret guard keeps keys out of model requests.
- You can switch it off any time: **Actions → self-improve → ⋯ → Disable workflow**.
