# Task routing and the model scout

One free model is not the best at everything. One may be strongest at code, another at writing, a third at
math. FreeCode works out what kind of task each prompt is and ranks your free models for that task. It then
uses, or suggests, the best one. Four sources of evidence feed the ranking:

| Evidence | Where it comes from | What it measures |
|---|---|---|
| **benchmark ratings** | LMArena leaderboards (refreshed by the scout) | how people rate the model on each kind of task |
| **eval pass rate** | `freecode eval --model …` results | whether the model actually does agent work here (edits files, makes tests pass) |
| **reliability** | the learning router, `~/.freecode/model_stats.json` | how the model behaved on *your* tasks: broken tool calls, missed edits, timeouts |
| **turn outcomes** | the learning router | whether you kept its turns, or undid or corrected them |

The code is in `taskclass.py`, `classifier.py`, `ratings.py`, `evalscores.py`, `modelstats.py`, `routing.py`
and `scout.py`. Design notes: [Scout and routing design](../design/scout-and-routing.md).

## Step 1: what kind of task is this?

### Keyword classifier (`taskclass.classify`)

There is no model call; it takes about 1 ms. Each task type has weighted regular expressions in English and
French:

| Task | Examples of signals |
|---|---|
| `coding` | bug, error, traceback, refactor, function, test, api, npm, pytest, file extensions such as `.py` `.ts` `.go`, code fences, "write a script / function / endpoint" |
| `webdev` | website, landing page, html, css, tailwind, react, vue, dashboard, dark mode, and UI words without "web" in them: div, sidebar, navbar, modal, *looks ugly*, *on mobile*, *center*, padding |
| `writing` | readme, documentation, report, essay, blog, email, cv, cover letter, release notes, translate, summarize, *rédige* … |
| `math` | equation, solve, proof, integral, probability, statistics, percentages, "x + 2 = 5" |
| `data` | csv, excel, dataset, pandas, chart, pivot, SQL analysis, *analyze this data* |
| `general` | the fallback for questions and explanations |
| `vision` | set whenever an image is attached |

**Scoring.** Each matched keyword counts once, and at most 3 keywords per pattern. The highest-scoring task
wins. On a tie, the more specific task wins, in this order: webdev, writing, data, math, coding, general.

- **Confidence** is `0.45 + (best − runner-up) / 8`, kept between 0.35 and 1.0.
- **Follow-ups** such as *continue*, *yes*, *ok*, *do it* or *oui* keep the previous task (confidence 0.9).
- **No signal at all** keeps the previous task, or `coding` (confidence 0.3).
- **Only your typed text counts.** Attached `@file` contents are ignored.
- **Mixed requests.** When the runner-up scores at least 60% of the winner (*"write a README and fix the
  build"*), both tasks are kept with weights, for example writing 55% and coding 45%. Models are then ranked on
  both.

The keyword rules are measured against **195 labelled prompts**; CI fails if they drop below 95%. A separate
**held-out set of 66 prompts** is only measured, never tuned on. Keywords alone get about 65% of it, and most
misses are the unsure prompts that the next step handles.

```
python tests/test_routing_bench.py -v          # keywords only, no key needed
python tests/test_routing_bench.py --live      # with the small-model fallback, uses your keys
```

### Small-model fallback (`classifier.refine`)

When the keywords are unsure (confidence below 60%), FreeCode asks the **fastest usable free model** one
question: *"Which one category fits this request: coding, webdev, writing, math, data, general? Answer with
one word."*

- **Fastest** means a fast-looking name (flash, mini, gpt-oss …) or a fast provider (Groq, Cerebras), then the
  normal order.
- The question has a limit of 20 output tokens and 5 seconds, and no tools.
- The answer is parsed with synonyms (*web* means webdev, *programming* means coding, …).
- Answers are cached by prompt hash in `~/.freecode/route_cache.json` (up to 500 entries).
- **Any error keeps the keyword guess.** The question is redacted by the secret guard, and it counts toward the
  daily quota.
- If the model agrees with the keywords, confidence goes up to at least 0.75. If it disagrees, the model's
  answer wins.

The `routing_classifier` setting controls this:

| Value | Behaviour |
|---|---|
| `keywords` | never ask a model |
| `auto` (default) | ask only when the keywords are unsure |
| `model` | ask for every prompt, except follow-ups and images |

The guess only chooses the **model**. The model that answers still reads your whole prompt.

## Step 2: rank your models for that task

### Benchmark ratings (`ratings.py`)

The ratings come from LMArena's public leaderboards: overall, coding, writing, creative writing, instruction
following, math, longer queries, web development and vision. The scout refreshes them into
`~/.freecode/ratings.json`. Before the first scout run, a snapshot bundled with FreeCode
(`data/arena_snapshot.json`) is used.

Each task type is a weighted mix of boards:

| Task | Boards (weight) |
|---|---|
| Coding | coding 1.0 |
| Web UI / front-end | webdev 0.7, coding 0.3 |
| Writing documents | writing 0.45, creative writing 0.2, instruction following 0.2, long requests 0.15 |
| Math & reasoning | math 1.0 |
| Data analysis | math 0.5, coding 0.5 |
| Questions & explanations | overall 1.0 |
| Images | vision 1.0 |

**Matching names.** Provider ids and leaderboard names differ, for example `moonshotai/kimi-k3` and *Kimi-K3
(thinking)*. Both are normalized:

- the vendor prefix, the `:free` suffix and dates are removed
- variant words such as *instruct*, *thinking*, *preview* or *fp8* are dropped

The best token overlap then wins. Names that still do not match can be mapped in
`~/.freecode/model_aliases.json`:

```json
{"aliases": {"nvidia/some-model-id": "Leaderboard Display Name"}}
```

`/scout` lists your models that have no rating.

**Making boards comparable.** Each board has its own Elo scale. A rating becomes **points**: 50 × the number of
standard deviations above the average of that board's top 100. A task's score is the weighted average of its
boards' points. When a model only has an *overall* rating, that is used with a 35-point penalty and marked
*(overall rating; no data for this task)*.

**Models with no rating** get a careful estimate from the built-in ranking, so they never outrank well-rated
models: `(score − 100) × 15 − 40`.

**Provider adjustments**, so a good model on a poor free tier does not win:

- Groq −100 (tiny token limits)
- OpenRouter −25 (small daily cap)
- Ollama −200 (slow on most laptops)

### Eval results (`evalscores.py`)

Chat votes do not prove a model can use tools. For **coding, webdev and data** tasks, a model's pass rate in the
[eval suite](checking-and-teamwork.md#the-eval-suite) is blended in:

- Only once it has **10 or more runs**: 70% arena points, 30% eval points.
- Eval points are `(pass rate − 0.6) × 250`. A 100% pass rate is +100, 60% is 0, and 20% is −100.
- The newest results file that ran the model is used, from `evals/results/` and `~/.freecode/eval_results/`.

`/rank` shows an *eval* column.

### Reliability penalty (`modelstats.py`)

A model with less than 90% reliability on your tasks loses up to **150 points**. The penalty grows in a
straight line from 0 at 90% to the full 150 at 50% or lower. See [the learning router](#the-learning-router).

### Mixed tasks

For a mixed request, each model's value is the weighted sum of its value for each task.

## Step 3: switch, suggest or stay (`routing.TaskRouter`)

Before each prompt, only models that can answer **right now** are ranked: not dead, not cooling down, with
quota left. The router recommends a switch when the best model is a different model and one of these is true:

- the current model is not in the ranking at all
- the current model has no benchmark data but the best one has
- the best model is at least **20 points** better

What happens next depends on `routing` (`/route`):

| Mode | Behaviour |
|---|---|
| `suggest` (default) | show a card with both models' scores and ask |
| `auto` | switch, and show the card as information |
| `off` | never switch by task |

```
╭─ Task: Writing documents ───────────────────────────────────────────────╮
│ Best for this:  gemini-3.8-flash  · Google Gemini · free                  │
│                 Writing, literature & language      1486   #8 of 408      │
│ Current model:  kimi-k3  · NVIDIA NIM · free                              │
│                 Writing, literature & language      1475   #15 of 408     │
╰───────────────────────────────────────────────────────────────────────────╯
  [y] switch to gemini-3.8-flash   [n] keep kimi-k3   [a] always switch automatically   [o] stop suggesting
```

| Answer | Effect |
|---|---|
| `y` (or Enter) | switch for now |
| `n` | keep the model, and don't suggest this model for this task type again this session |
| `a` | switch now and automatically for the rest of the session |
| `o` | no more suggestions this session |

When nothing changes, a one-line note appears whenever the task type changes:
`▸ Web UI / front-end → kimi-k3 · Web development 1402 (#12 of 230) · best of your models`. A card title ending
in *(best guess)* means the confidence was below 60%.

**When the router stays quiet:**

- **A model you chose yourself** (`/model`) is never replaced. You only get the one-line note.
- **In `-p` mode and the VS Code server**, no card is shown; the VS Code extension shows a task badge instead.

| Command | Shows |
|---|---|
| `/rank [task]` | all your models for a task: board ratings, eval pass rate, final score, the current model |
| `/why` | the last decision: task, confidence, matched keywords or the classifier's answer, the mixed weights, and the card's details |

## The learning router

`modelstats.py` remembers how each model behaves on **your** work, per model and per task type, in
`~/.freecode/model_stats.json`.

**What is recorded:**

| Event | Recorded as |
|---|---|
| an answered request | `ok` |
| `rate_limit`, `timeout`, `empty` errors from the router | failures (rate limits are not counted against quality) |
| a response with an unknown tool, invalid JSON arguments, an edit that missed, or the same call 3 times | the `ok` is taken back and a `bad_tool_call`, `edit_miss` or `loop` failure is recorded (at most one per response) |
| an empty answer | `empty` |
| **turn outcomes** | **good** when you move on normally; **bad** when the next message is a correction, you `/undo` or `/rollback`, or the auto-check still fails |

**Decay.** Counts have a **7-day half-life**: a failure from two weeks ago counts a quarter as much as one from
today. Models change and providers recover.

**Reliability** is `ok / (ok + quality failures)`:

- It uses the task type's own numbers when that task has at least 8 calls, and all calls otherwise.
- It is not used at all below 8 calls.
- With 5 or more turn outcomes, the share of turns you kept counts for half of it. So models that do good work
  climb back, not only failing ones drop.

**Where it is used:**

- the auto order (`modelstats.auto_order`): `score − penalty / 10`
- the task ranking: the full penalty, up to 150 points
- the planner + worker choice
- `/stats`, the routing card and `/why`, for example *reliability on your tasks: 62% · 70% of 10 turns kept
  (often breaks tool calls)*

`/stats reset` forgets everything.

## The model scout

While FreeCode is open, `scout.py` runs in a background thread. The first run is 4 s after start-up, then
every `scout_interval_hours` (6). It only runs when the last run is older than that interval. `freecode scout`
or `/scout` runs it on demand.

**Sources** (all public; no key needed except for your own providers):

- **OpenRouter's model list**: release dates, prices, whether a model is free, whether it supports tools
- **NVIDIA NIM's model list**
- **LMArena leaderboards**: 9 boards, read from `arena.ai` (or `lmarena.ai`). They are saved as the new ratings
  when fetched
- **Your other providers' lists** (Gemini, Groq, Z.ai, …)

**What counts as new.** The scout compares each source with what it saw last time
(`~/.freecode/scout_state.json`). The first run only records a baseline. Each new model is classified:

| Level | Meaning | Example "how to use it" |
|---|---|---|
| **FREE** | usable for free right now | "free with an NVIDIA NIM key", "free on OpenRouter", "on your Gemini free tier" |
| **OPEN** | open weights, but no free API yet | "free to self-host; free API access often follows on NVIDIA NIM or OpenRouter" |
| paid | proprietary or paid only | shown in the report, never announced |

**Announcements.** New FREE models, and OPEN models ranked in the top 60 of a board, are announced once each:

- a message before your next answer
- on Windows, a **notification from FreeCode**, with FreeCode's name and icon, that opens the provider's key
  page when clicked

If you already have the key: `/model <name>`. Turn pop-ups off with `scout_windows_notifications: false`.

**Stealth models.** OpenRouter's unreleased "stealth" models are marked `⚠ prompts logged`. Their providers log
everything you send, so think twice before sending private code to one.

**The report** (`/scout`) shows:

- the new models since the last scan, with their LMArena ranks
- free models released in the last 30 days
- the best free model for each task with your keys (top 3)
- your models that have no rating
- **which free keys would unlock better models**: *"OpenRouter: model-x (#3 on coding) → free key: …"*
