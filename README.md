# FreeCode — a free AI coding agent for your terminal

[![tests](https://github.com/hazemazizi/freecode-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/hazemazizi/freecode-agent/actions/workflows/tests.yml)
[![secrets scan](https://github.com/hazemazizi/freecode-agent/actions/workflows/secrets-scan.yml/badge.svg)](https://github.com/hazemazizi/freecode-agent/actions/workflows/secrets-scan.yml)
![license: MIT](https://img.shields.io/badge/license-MIT-blue)
![python: 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

**Describe what you want; FreeCode builds it — with the best free AI models, at $0.**

FreeCode is a Claude-Code-style coding agent that runs on your computer and talks only to **free** LLM APIs
(NVIDIA NIM, Google Gemini, OpenRouter `:free` models, Z.ai, Groq) or a local Ollama model. It explores your
project, writes and edits files, runs commands and tests, fixes its own mistakes and reports back.

<!-- Demo GIF: record with ScreenToGif (prompt -> routing card -> files created), save as assets/demo.gif and
     uncomment the next line. -->
<!-- ![FreeCode building a snake game](assets/demo.gif) -->

```
> make me a snake game in the browser with a high-score table and neon style
  ▸ Web UI / front-end → kimi-k3 · best of your models
● Todos
    [>] Create index.html, style.css, game.js
    [ ] Add high scores (localStorage)
● Write(index.html)
  └ Created (42 lines)
● Write(game.js)
  └ Created (231 lines)
● Shell(start index.html)
  └ exit 0
Done! Open index.html — arrow keys to play, scores are saved locally.
  1m 12s · 3 files changed (/undo to revert) · checkpoint #4 · kimi-k3
```

## Why FreeCode

- **Free, really.** Only free tiers and `:free` models — never a paid model, no credit card. Providers that
  start asking for payment are dropped automatically. A counter shows what the same work would cost on a
  paid model.
- **The best free model for each task.** FreeCode asks every provider for its *current* model list, ranks the
  models with live benchmark ratings (LMArena) and its own reliability record, and picks per task (coding, web
  UI, writing, math, data). A scout tells you when new free models appear.
- **It keeps going.** Rate limits, overloaded models and retired models are handled with automatic fallback
  across providers — and every switch is shown.
- **Safe by default.** Permission prompts, diffs, `/undo`, hidden git checkpoints with `/rollback`, and a secret
  guard so your keys and passwords never reach a cloud model.
- **It gets better.** It learns lessons from your corrections, tracks which models fail you, runs its own eval
  suite, and proposes improvements to itself as pull requests (never merged without a human).
- **Windows-first.** A double-click installer, Desktop icon, *Open FreeCode here*, notifications — and it works
  on macOS and Linux too. Plus a VS Code extension and a GitHub Action.

**Install:** [Windows installer](#quick-start-windows) · [pipx / pip](#install-with-pipx--pip-any-os) ·
[VS Code extension](#vs-code-extension-new-in-20) · then `freecode setup` to add a free key.

**Full documentation:** [docs/guide/](docs/guide/index.md) — every feature, how to use it and how it works inside
(the agent loop, tools, model choice and fallback, safety, memory and skills, integrations, all settings).

## How to run this project

You need **Python 3.10+** and one free API key (NVIDIA NIM is the best start: <https://build.nvidia.com> → *Get
API Key*, it starts with `nvapi-`). No GPU, no paid account.

**Windows, the easy way**
1. Download or clone this repository, then double-click **`install.bat`**. It sets everything up, adds a
   FreeCode icon to your Desktop and asks for your key.
2. Double-click the **FreeCode** icon, pick or create a project, and type what you want.

**Any OS, from the source code**
```bash
git clone https://github.com/hazemazizi/freecode-agent
cd freecode-agent
python -m venv .venv
.venv\Scripts\activate            # Windows   (macOS / Linux: source .venv/bin/activate)
pip install -r requirements.txt    # only rich + prompt_toolkit
python run_freecode.py setup       # paste your free key(s)
cd path/to/your/project
python path/to/freecode-agent/run_freecode.py      # or `freecode` after install.bat / install.sh
```

**Useful commands once it runs**
| Command | What it does |
|---|---|
| `freecode` | start the chat in the current folder |
| `freecode -p "add a dark mode"` | do one task and exit (good for scripts) |
| `freecode doctor` | check your keys and test each provider |
| `freecode setup` | add or change keys |
| `freecode update` | update to the newest version |
| `/help` inside FreeCode | all slash commands |

**Run the tests** (no API key needed — they use a local fake AI server):
```bash
python tests/test_tools.py && python tests/test_routing.py && python tests/test_fixes.py && python tests/test_e2e.py
```
On Windows, `selftest.bat` runs every test suite. The VS Code extension: `cd vscode-extension`, `npm ci`,
`npm test`, `npm run package` (Node.js 20+).

## Features

- **Agent loop with real tools** — read / write / edit / multi-edit files, list, glob, grep (ripgrep if
  installed), shell commands (Git Bash or PowerShell on Windows), background dev servers, web search
  (DuckDuckGo, no key) and web fetch, a todo list for multi-step work, and read-only research sub-agents.
- **Best free model, automatically** — asks every provider for its *current* model list, ranks the models for
  agentic coding (Kimi, GLM-5, DeepSeek V4, Qwen3-Coder, MiniMax, Nemotron, Devstral, gpt-oss, Gemini Flash …)
  and picks the strongest one you have access to.
- **Automatic fallback** — when a model is rate-limited, overloaded or down, FreeCode switches to the next
  best model/provider mid-task and keeps going.
- **Works with any model** — models without native function calling get a text tool protocol; tool calls
  that leak as raw text (Qwen XML, GLM, Kimi, DeepSeek, Mistral, gpt-oss formats) are still understood.
- **Safe by default** — edits files only inside your project (shown as colored diffs) and asks before running
  commands or editing anything outside the project (reading files and web pages does not ask); dangerous commands always ask, and `/undo` reverts
  the files changed in the last turn.
- **Skills** — reusable instruction packs in the same `SKILL.md` format as Claude's skills: built-in
  `write-tests`, `python-cli`, `react-vite`, `security-review`, `docs-writer`, `refactor`, `debugging`, `github`, plus your
  own in `~/.freecode/skills/` or the project's `.freecode/skills/` (project wins). Only their names and one-line
  descriptions go into the prompt; the full text loads when a trigger word matches (`using skill: react-vite`),
  when the model calls `use_skill`, or with `/skill <name>`. `/skills` lists them, `/skills new <name>` creates one.
- **Planner + worker** — for big tasks a strong model plans and a fast model does the work: the planner (best
  rated for the task, reliable on your tasks) explores read-only and writes a numbered plan with files and checks,
  the worker (fastest reliable model with spare daily quota) carries it out with all tools, then the planner reviews
  the diff once ("OK" or a few fixes the worker applies). Quicker turns, less use of the strong model's small free
  quota. `/team on|off|auto` (`planner_worker`, off by default until the eval suite shows it is not worse:
  `freecode tune --variant team`), `/plan-do <task>` for one task. Models that are down, cooling down, out of
  quota or no longer free are never picked; with fewer than two usable models it is one model as before.
- **Git safety net** — in a git repository every turn that changes files leaves a hidden checkpoint
  (`refs/freecode/checkpoints/<n>`, untracked files included, ignored files not; the last 50 are kept).
  `/checkpoints` lists them, `/rollback <n>` restores all files as they were before that turn (or
  `/rollback <n> <file>` one file) — after saving the current state, so a rollback can be rolled back too.
  Your branch, staging area, history and stash are never touched. Not a git repo → `/undo` as before.
- **Secret guard** — API keys, tokens, passwords and private keys in your files and command output never reach a
  cloud model: they are replaced with placeholders like `[SECRET:github_token:1]` (one-line notice; `/secrets`
  lists them). When the model writes a placeholder into a file, the real value goes to disk. Local models
  (Ollama, `localhost`) see the real text; session files never contain the values. `secret_guard`: `redact`
  (default), `ask`, `off`.
- **Checks its own work** — after a turn that changed files, FreeCode runs the project's tests / type-check /
  build (a `check:` line in `FREECODE.md`, or detected: pytest, `npm test`, `tsc`, `cargo check`, `go build`)
  and hands failures back to the model to fix, at most 2 rounds (`/check off` to disable).
- **Knows the project's layout** — every request carries a compact project map (files + their main
  functions/classes for Python, JS/TS, Go, Rust, Java/C#/Kotlin, PHP; files you mention ranked first, trimmed to
  ~1,500 tokens), so the model finds the right code in fewer steps; `/map` shows it.
- **Doesn't make the same mistake twice** — when you correct it ("no, use pytest", "don't …", "always …") or a
  tool fails the same way twice, FreeCode writes a one-line lesson and asks `💡 Remember: "…"? [y/n/edit]`
  (saved automatically in yolo mode). Project lessons go to `FREECODE.md` under `## Lessons` (shared with the
  repo), personal ones to `~/.freecode/lessons.md`; at most 30 per file (the model merges duplicates); `/lessons`.
- **Learns which models fail you** — FreeCode keeps a record per model (`~/.freecode/model_stats.json`, older
  calls count less): broken tool calls, edits that miss, timeouts, empty answers, loops. A model below 90%
  reliability drops in the ranking; `/stats` shows the record and the routing card / `/why` mention it.
- **Images & MCP** — attach screenshots/mockups (`@design.png`) for vision models, and plug in any MCP server
  (Playwright, GitHub, databases …) exactly like in Claude Code.
- **Claude-Code-like UX** — streaming markdown, `@file` mentions, `!command`, `#note` memory, Shift+Tab
  permission modes, `/compact`, `/resume`, `FREECODE.md` project memory (also reads `AGENTS.md`/`CLAUDE.md`),
  custom slash commands, and a one-shot `freecode -p "…"` mode for scripts.

## Model scout & smart model choice (new in 1.1)

- **Scout:** while FreeCode is open it checks NVIDIA NIM, OpenRouter, your other providers and the LMArena
  leaderboards every few hours. When a new model you can use for free appears, you get a message and a Windows
  notification from **FreeCode** telling you where to get the key — click it to open the provider's key page
  (or, if you already have that key: `/model <name>`).
  `freecode scout` or `/scout` shows the full report: new models, free models released this month, the best
  free model for each task with your keys, and which free keys would unlock better models.
  OpenRouter's unreleased "stealth" models are marked `⚠ prompts logged`: the provider logs everything sent to
  them, so think twice before sending private code to one.
- **Right model for the task:** each prompt is classified (coding, web UI, writing documents, math, data,
  questions, images) and your free models are ranked for it from LMArena's category ratings. If a clearly
  better model exists, FreeCode shows a card with both models' benchmark scores and asks before switching
  (`[a]` = always switch automatically). `/rank writing` compares all your models for a task, `/why` explains
  the last choice, `/route auto|suggest|off` changes the behaviour.
  How the guess works: keyword rules (English and French, no model call, ~1 ms), checked against 195 labelled
  prompts (`python tests/test_routing_bench.py -v`). When the keywords are unsure (confidence below 60%), the
  fastest free model is asked one short question ("which category?", ≤ 20 tokens, 5 s limit); answers are cached
  in `~/.freecode/route_cache.json` and any error keeps the keyword guess (`routing_classifier`: `keywords` |
  `auto` | `model`). A separate held-out set of 66 prompts is only measured, never tuned on: keywords alone get
  about 65% of it, and most misses are the unsure ones the fallback sees (`--live` measures the fallback with
  your keys). A request that is two tasks at once ("write a README and fix the build") is ranked on both,
  weighted. Models whose names don't match a leaderboard entry are listed by `/scout`; map them in
  `~/.freecode/model_aliases.json`. The guess picks the *model* only — the model still reads your whole prompt.
- **What really works counts too:** for coding, web and data tasks a model's pass rate in the eval suite
  (`freecode eval --model <model>`, newest results file per model) counts for 30% once it has ≥ 10 runs (`/rank`
  shows both). And the learning router remembers whole turns: a turn you keep (no `/undo` or `/rollback`, no
  correction in your next message, auto-check passed) is good, otherwise bad; after 5 turns this is half of a
  model's reliability (`/stats` → *turns kept*), so models that do good work climb back, not only failing ones drop.

```
╭─ Task: Writing documents ───────────────────────────────────────────────╮
│ Best for this:  gemini-3.8-flash  · Google Gemini · free                  │
│                 Writing, literature & language      1486   #8 of 408      │
│ Current model:  kimi-k3  · NVIDIA NIM · free                              │
│                 Writing, literature & language      1475   #15 of 408     │
╰───────────────────────────────────────────────────────────────────────────╯
  [y] switch to gemini-3.8-flash   [n] keep kimi-k3   [a] always switch automatically   [o] stop suggesting
```

## Quick start (Windows)

1. **Get a free API key** (2 minutes, no credit card). Best option: **NVIDIA NIM**
   1. Go to <https://build.nvidia.com> and sign in / create a free NVIDIA account.
   2. Open any model page (e.g. search "kimi" or "qwen3-coder") and click **Get API Key** → **Generate Key**.
   3. Copy the key (starts with `nvapi-`).
2. **Double-click `install.bat`.** It finds (or installs) Python, creates a private environment, installs the
   two small dependencies, adds the `freecode` command, a **FreeCode** icon on your Desktop and in the Start
   menu, optionally *Open FreeCode here* in the folder right-click menu, and asks for your keys (paste the
   NVIDIA key, press Enter to skip the others).
3. **Start vibe coding** — any of these:
   - double-click the **FreeCode** Desktop icon (or `FreeCode.bat`) → pick or create a project (stored in
     `%USERPROFILE%\FreeCodeProjects`)
   - right-click a folder → **Open FreeCode here** (Windows 11: *Show more options*)
   - open a **new** terminal in your project folder and type `freecode`

Check everything works: `freecode doctor` (tests each provider, the chosen model and tool calling).

Linux / macOS / WSL: `./install.sh`, then `freecode`.

### Install with pipx / pip (any OS)

Once FreeCode is published on PyPI (from the first public release on), one command installs it in its own
environment and `freecode update` keeps it current (`pipx upgrade` under the hood):

```
pipx install freecode-agent      # recommended (https://pipx.pypa.io)
pip install freecode-agent       # or plain pip, ideally in a virtual environment
freecode setup                   # add your free keys
```

The package needs Python 3.10+ and only `rich` + `prompt_toolkit`. `install.bat` / `install.sh` (a git clone,
updated with git) keep working as before. Every release is on the GitHub **Releases** page with its CHANGELOG
section, the wheel, the `.vsix` and a Windows zip.

## VS Code extension (new in 2.0)

FreeCode also runs in the VS Code sidebar: streaming chat, collapsed tool steps, Yes / Always / No permission
buttons, model and task badges, a Stop button, **View diff** in VS Code's diff editor and **Undo**. It starts
`freecode serve --stdio` in your workspace folder, so install FreeCode first (above).

1. Download the `.vsix`: on GitHub, **Actions → tests →** the latest green run on `main` **→ Artifacts →
   freecode-vsix** (a zip; the `freecode-2.3.0.vsix` file is inside). Or build it: `cd vscode-extension`,
   `npm ci`, `npm run package` (needs Node.js 20+).
2. VS Code → Extensions view → `⋯` menu → **Install from VSIX…** → pick the file
   (or `code --install-extension freecode-2.3.0.vsix`).
3. Open a project folder and click the FreeCode icon in the activity bar.

If it cannot start `freecode`, restart VS Code (so it sees the new PATH) or set **FreeCode: Path** to
`%USERPROFILE%\...\freecode-agent\bin\freecode.cmd`. More in [vscode-extension/README.md](vscode-extension/README.md).

## Free providers

Add as many as you like (`/keys` inside FreeCode or `freecode setup`) — more keys = more fallbacks.

| Provider | Get a key | Why |
|---|---|---|
| **NVIDIA NIM** (recommended) | <https://build.nvidia.com> → Get API Key | 100+ models incl. top open coding models, ~40 requests/min |
| Google Gemini | <https://aistudio.google.com/apikey> | fast Flash models, 1M context, daily caps |
| OpenRouter (optional) | <https://openrouter.ai/keys> | rotating `:free` models — FreeCode only uses free ones, never paid ones; small daily cap |
| Z.ai | <https://z.ai/manage-apikey/apikey-list> | free GLM-*-Flash models |
| Groq | <https://console.groq.com/keys> | very fast but tiny token limits → last-resort fallback |
| Ollama (local) | <https://ollama.com/download> | offline; slow without a GPU (`ollama pull qwen2.5-coder:7b`) |

Cerebras and Mistral no longer offer free API access (credits / a paid plan are needed), so FreeCode does not
use them unless you turn one on in `config.json` (`"providers": {"cerebras": {"enabled": true}}`). When any
provider starts answering "payment required", FreeCode marks it "no longer free", stops using it and tells you.

Keys live in `%USERPROFILE%\.freecode\.env` (plain `KEY=value` lines — see `.env.example`). Environment
variables such as `NVIDIA_API_KEY` or `GEMINI_API_KEY` work too.

> Privacy: your prompts and the code FreeCode reads are sent to the provider you use. Free tiers may log or
> use data to improve their services — don't paste secrets, and use Ollama for code that must stay offline.

## Using it

Just talk to it: *"build a todo app with React and Tailwind"*, *"why does `npm run build` fail?"*,
*"add dark mode to @src/App.tsx"*, *"write tests for utils.py and make them pass"*.

| Input | Does |
|---|---|
| `@path/to/file` | attach a file (or folder listing) to your message; Tab completes paths |
| `@screenshot.png` or a dragged-in image path | attach an image (a vision-capable model such as Kimi K3 / Gemini is used for that turn) |
| `!command` | run a shell command yourself; output is shared with the agent |
| `#note` | append a note to `FREECODE.md` (remembered in every session) |
| Esc then Enter / Ctrl+J | new line |
| Ctrl+C | interrupt the agent (twice at the prompt = quit) |
| Shift+Tab | cycle permission modes |

| Command | |
|---|---|
| `/run` · `/test` · `/fix <problem>` | run the app and fix errors · run (or add) tests and fix failures · fix a bug |
| `/review` · `/commit` · `/explain` | review your changes · commit with a good message · explain the project |
| `/pr [title]` · `/prs` | push this branch and open a pull request (asks first, never from `main`) · open pull requests with CI and review state — see [GitHub](#github) |
| `/model` | show ranked models and switch (`/model kimi`, `/model nvidia:qwen/qwen3-coder-480b-a35b-instruct`, `/model auto`) |
| `/bench` | test the top models right now (answers? speed? tool calling?) and pick one |
| `/models [filter]` | list every usable free model |
| `/speed` | toggle "prefer fast models" vs "best quality" |
| `/mode` | `accept-edits` (start-up default: edit freely, ask before commands) · `default` (ask for everything) · `yolo` (never ask, except dangerous commands) · `plan` (read-only) |
| `/undo` | revert the files changed during the last turn |
| `/check [on\|off\|<command>]` | auto-check after edits: when a turn changed files, FreeCode runs the project's tests/build and fixes failures (up to 2 rounds) |
| `/compact [focus]` | summarize the conversation to free context (also happens automatically) |
| `/clear` · `/resume` | new conversation · resume an earlier one (`freecode -c` continues the last) |
| `/init` | analyze the project and write `FREECODE.md` |
| `/todos` · `/bg` | show the task list · list/kill background processes |
| `/keys` · `/doctor` · `/refresh` | manage keys · test providers · re-discover models |
| `/mcp [restart]` | show MCP servers and their tools |
| `/scout` | new free models, best free model per task, which keys unlock more |
| `/rank [task]` · `/why` · `/route suggest\|auto\|off` | compare models for a task · explain the last model choice · per-task switching |
| `/stats [reset]` | learning router: calls, reliability and most common failure per model on your tasks |
| `/lessons [add [--personal] <text>\|edit <n> <text>\|rm <n>]` | lessons FreeCode learned from your corrections and repeated tool errors |
| `/map` | the project map the model sees (files + main functions/classes) |
| `/skills [new <name> [--user]]` · `/skill <name>` | list skills / create one · load one for this conversation |
| `/team [on, off, auto]` · `/plan-do <task>` | planner + worker (strong model plans, fast model works, planner reviews) · use it for one task |
| `/checkpoints` · `/rollback <n> [file]` | hidden git checkpoint of each turn that changed files · restore one (all files, or one file); the current state is saved first |
| `/secrets` | secrets hidden from cloud models this session (kinds and files, never the values) |
| `/usage` · `/thinking` · `/config` · `/cd` · `/exit` | |

**Custom commands:** put a markdown file in `.freecode/commands/` (per project) or
`%USERPROFILE%\.freecode\commands\` (global). `review.md` becomes `/review`; `$ARGUMENTS` is replaced by
whatever you type after the command.

**MCP servers** (same format as Claude Desktop / Claude Code) add extra tools, e.g. a real browser for testing
web apps. Put them in `%USERPROFILE%\.freecode\mcp.json` (started automatically) or in a project's `.mcp.json`
(FreeCode asks before starting those):

```json
{"mcpServers": {"playwright": {"command": "npx", "args": ["@playwright/mcp@latest"]}}}
```

### GitHub

Ask in plain words — *"push this and open a pull request"*, *"is CI green on #12?"*, *"merge #12"* — and the
built-in `github` skill loads (branches `feature/…` / `fix/…`, tests before a pull request, a *what / why / how
tested* description or your `.github/pull_request_template.md`, squash merges). You stay in control:

- **Merges, force-pushes and pushes to `main`/`master` always ask**, even in yolo mode (`gh pr merge`,
  `git push --force…`, `git push -f`, `git push origin main`, `git reset --hard …`).
- `/pr [title]` pushes the current branch (asks first; refuses on `main`/`master`) and opens a pull request whose
  title and description the model writes from `git log main..HEAD` and the diff stat. `/prs` lists the open pull
  requests with their CI and review state.

**Set-up (GitHub CLI, recommended):** `winget install GitHub.cli` (Windows; `brew install gh` on macOS,
https://cli.github.com otherwise), then `gh auth login` once. The login stays with `gh`; no token passes through
FreeCode.

**Or the GitHub MCP server** (more tools: issues, reviews, Actions). In `%USERPROFILE%\.freecode\mcp.json`:

```json
{"mcpServers": {"github": {"command": "docker", "args": ["run", "-i", "--rm", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN",
  "ghcr.io/github/github-mcp-server"], "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "github_pat_..."}}}}
```

(or the `github-mcp-server` binary with `"args": ["stdio"]`). Use a **fine-grained token** limited to your
repositories with *Contents*, *Pull requests* and *Issues* read/write and *Actions* read-only. MCP tools ask
before each use, and the secret guard hides `ghp_…` / `gho_…` / `github_pat_…` tokens from cloud models (also in
`gh auth token` output and in `mcp.json`). On GitHub, protect `main` (Settings → Branches: require a pull request
and passing checks) so nothing — FreeCode included — can push to it directly.

**One-shot mode:** `freecode -p "summarize what this repo does"` (add `--mode accept-edits` or `--yolo`
to allow changes without prompts).

**Eval suite:** `freecode eval` runs FreeCode on 25 small coding tasks (Python + JavaScript) and scores it:
pass rate, time, requests, tokens and model per task, saved to `evals/results/`. `--model`, `--repeat N`,
`--task`, `--compare a.json b.json` — see [evals/README.md](evals/README.md).

**Updating:** `freecode update` (or `/update`) pulls the newest FreeCode when it was installed as a git clone:
it shows the new CHANGELOG entries and asks, refuses if you changed tracked files, fast-forwards only,
reinstalls the requirements in `.venv`, runs a quick self-check and goes back to the old version if that fails.
At start-up (at most once a day) FreeCode checks GitHub and shows "FreeCode 1.x.y is available - /update".

**GitHub Action:** label an issue `freecode` (or comment `/freecode <task>`) and FreeCode opens a pull request
with the fix; `/freecode review` on a pull request posts a free AI review. Only for the repository's owners,
members and collaborators. Set-up and safety: [docs/github-action.md](docs/github-action.md).
`-p` also takes `--answer-file PATH` (the final answer only) and `--no-web` (no web tools).

**Self-improvement:** every night the `self-improve` workflow lets FreeCode pick one small item (an issue
labelled `self-improve`, or the next item in the [roadmap queue](docs/ROADMAP.md#self-improvement-queue)),
implement it on itself and open a pull request — only if the unit tests pass and the eval score did not drop.
It never merges: you review. See [docs/self-improve.md](docs/self-improve.md).

**Failure reports:** FreeCode logs what goes wrong (crashes, tool errors, loops, turns it gave up on, `/undo`
right after a turn, many model switches) to `~/.freecode/events.jsonl` — kinds and short context only, never
prompts or code. `freecode report` shows the top 10 of the last 30 days; `freecode report --issue` drafts GitHub
issues (labelled `self-improve`) that you read and post yourself — the nightly loop then picks them up.

**Self-tuning:** `freecode tune` runs the eval suite for the current settings and for each prompt variant
(`src/freecode/prompt_variants/`: stricter edit rules, plan first, a short prompt, low temperature, text tool
protocol; `--repeat 3`) and writes a comparison table. With `--propose`, a variant that wins by ≥ 5 points with
no task category worse becomes a pull request switching the default (`--model M`: a per-model override in
`src/freecode/data/model_overrides.json`). Try one variant yourself with `freecode --variant plan-first`.

## Settings

`%USERPROFILE%\.freecode\config.json` (created on first run):

| key | default | meaning |
|---|---|---|
| `model` | `"auto"` | or pin one, e.g. `"nvidia:moonshotai/kimi-k3"` |
| `fallback` | `true` | switch models automatically on errors/rate limits |
| `prefer` | `"quality"` | `"speed"` favours fast models/providers |
| `mode` | `"accept-edits"` | starting permission mode (`default` asks before every edit too) |
| `max_context_tokens` | `110000` | context budget per request (smaller = faster, fewer rate limits) |
| `max_output_tokens` | `16384` | lowered automatically for models that allow less |
| `health_check` | `true` | at start-up, quietly ping the top models and skip ones that are down |
| `bell_after_seconds` | `60` | beep when a task that ran longer than this finishes (`0` = never) |
| `routing` | `"suggest"` | per-task model choice: `suggest` (ask), `auto`, `off` |
| `routing_classifier` | `"auto"` | how the task type is guessed: `keywords` only, `auto` (when the keywords are unsure, ask the fastest free model one short question; answers cached in `route_cache.json`), `model` (ask for every new prompt) |
| `paid_price_per_million` | `{"input": 3.0, "output": 15.0}` | USD prices of a reference paid model, used for the "≈$ saved" estimate |
| `daily_limits` | `{}` | free requests per provider per day, e.g. `{"openrouter": 1000}` after buying credits (built in: openrouter 50, nvidia and groq 1000); a provider that used up its day is skipped until tomorrow (UTC), `/models` shows what's used |
| `auto_check` | `"auto"` | after a turn that changed files, run the project's check and feed failures back to the model (at most 2 fix rounds): `auto` uses a `check: <command>` line in `FREECODE.md`, else detects pytest / `npm test` / `tsc --noEmit` / `cargo check` / `go build`; `"off"`; or a command. In `default` mode FreeCode asks first; in `accept-edits` it asks for a command that comes from the project's files (FREECODE.md or detected), not for one you set |
| `repo_map_tokens` | `1500` | size of the project map in the system prompt (≈ tokens, chars/4); `0` = off. Large repositories (> 5,000 files) get top-level folders + the most relevant files only |
| `events_log` | `true` | log failures (kinds only, no prompts or code) to `events.jsonl` for `freecode report` |
| `prompt_variant` | `""` | a prompt/settings variant from `src/freecode/prompt_variants/` (`freecode tune` compares them; `--variant` for one run) |
| `model_overrides` | `{}` | per-model tweaks, e.g. `{"nvidia:some/model": {"text_tools": true, "temperature": 0.2, "variant": "plan-first"}}`; wins over the built-in table `src/freecode/data/model_overrides.json` |
| `update_check` | `true` | at start-up, at most once a day, check GitHub for a newer FreeCode (`freecode update` / `/update` installs it) |
| `web_tools` | `true` | `web_fetch` / `web_search` tools (`--no-web` turns them off for one run) |
| `planner_worker` / `planner_review` | `"off"` / `true` | planner + worker: `off`, `auto` (big coding/web/data tasks: > 400 characters or ≥ 3 files), `on`; the planner reviews the diff once |
| `git_checkpoints` | `true` | in a git repo, a hidden checkpoint before each turn's first change (`/checkpoints`, `/rollback`) |
| `secret_guard` | `"redact"` | secrets sent to cloud models: `redact` (placeholders), `ask` (confirm first), `off` |
| `scout` / `scout_interval_hours` | `true` / `6` | look for new free models while FreeCode is open |
| `scout_windows_notifications` | `true` | Windows pop-up when the scout finds a new free model |
| `shell` | `"auto"` | `auto` (Git Bash if installed, else PowerShell), `powershell`, `cmd`, `bash` or a path |
| `first_token_timeout` / `request_timeout` | `90` / `150` | seconds before giving up on a slow model |
| `max_response_seconds` | `600` | total seconds one answer may take (a model that streams forever is stopped, then FreeCode falls back) |
| `provider_order` | nvidia, gemini, … | tie-breaker between providers |
| `extra_models` / `blocked_models` | `[]` | always consider / never use these `provider:model` ids |
| `providers` | `{}` | overrides, e.g. `{"ollama": {"base_url": "http://192.168.1.5:11434/v1"}}` or a custom OpenAI-compatible server: `{"lmstudio": {"base_url": "http://localhost:1234/v1", "api_key": "x", "models": ["qwen2.5-coder-14b"]}}` |

## Troubleshooting

- **"No models available"** → add a key with `/keys`, then `/doctor`.
- **It's slow** → big free models can be busy. Try `/speed`, or `/model` and pick another (e.g. a `flash`
  model). FreeCode automatically moves on if a model doesn't answer within 90 s, or hasn't finished its answer
  within `max_response_seconds` (600 s).
- **Rate limited** → it falls back automatically; add more providers' keys for more headroom.
- **`freecode` is not recognized** → open a *new* terminal after installing (PATH changes need that), or use
  `FreeCode.bat`.
- **Commands use the wrong syntax** → install Git for Windows (FreeCode then uses Git Bash, which models
  know best) or set `"shell": "powershell"`.
- **Unicode looks broken** → use Windows Terminal (default on Windows 11).
- **No FreeCode pop-ups** → they still land in the notification center (bottom-right corner). If *Focus assist*
  is on ("Alarms only" / "Priority only"), Windows doesn't show the pop-up itself; turn it off or add FreeCode
  to the priority list (Settings → System → Focus assist). `scout_windows_notifications: false` turns them off.
- **Something else** → `%USERPROFILE%\.freecode\freecode.log` records every model call (model, timing, error —
  never your prompts or keys). `/config` shows where everything is stored.

## How it works

```mermaid
flowchart LR
    U[You: prompt, @files, images] --> CLI[cli.py REPL / serve --stdio / -p]
    CLI --> R[Task router: taskclass + ratings]
    R --> A[Agent loop: agent.py]
    A <--> T[Tools: files, search, shell, web, MCP, skills]
    A --> G[Secret guard]
    G --> M[Model manager: router.py]
    M -->|fallback across providers| P[(Free providers: NVIDIA NIM, Gemini, OpenRouter :free, Z.ai, Groq, Ollama)]
    P -.discovery + ratings.-> S[Scout + LMArena ratings]
    A --> C[Auto-check, git checkpoints, lessons]
```

`src/freecode/` — `providers.py` (free providers, live model discovery & ranking), `llm.py` (streaming
OpenAI-compatible client, error classification, time limits), `router.py` (fallback, rate limits, cooldowns),
`scout.py` (new-model scout), `ratings.py` + `taskclass.py` + `routing.py` (benchmark ratings, prompt
classification, per-task model choice), `modelstats.py` (learning router), `team.py` (planner + worker),
`agent.py` (agent loop, permissions, compaction, sub-agents), `secrets_guard.py`, `checkpoints.py` (git safety
net), `skills.py`, `autocheck.py`, `repomap.py`, `lessons.py`, `tools/`, `textproto.py` (tool calls for models
without native function calling), `mcp.py`, `server.py` (`serve --stdio` for the VS Code extension), `ui.py`,
`cli.py`. Pure Python + `rich` + `prompt_toolkit`. The full walk-through is in
[docs/guide/agent-loop.md](docs/guide/agent-loop.md) and [docs/guide/architecture.md](docs/guide/architecture.md).

**Tests:** every `tests/test_*.py` runs on Ubuntu and Windows in CI against a scripted fake LLM server (no keys
needed); on Windows `selftest.bat` runs them all. **Eval suite:** `freecode eval` runs 25 real coding tasks
against your free models and scores them (see [evals/README.md](evals/README.md)); published results will come
with the first public release.

## FreeCode and other free coding agents

Honest positioning (as of October 2026 — check each project's docs, they move fast):

| | FreeCode | Aider | Gemini CLI | Cline / Roo Code |
|---|---|---|---|---|
| Where it runs | terminal, VS Code, GitHub Action | terminal | terminal | VS Code |
| Models | free tiers only, discovered and ranked for you | any model you configure | Google's Gemini models | any provider you configure |
| Cost | $0 by design | your API bill (or free models you set up) | free tier with daily limits | your API bill (or free models you set up) |
| Switches between free providers by itself | yes (ranked per task) | not a focus | not a focus | not a focus |
| Strongest at | free models, Windows, safety nets | git-centric pair programming, mature editing | Google ecosystem, large context | rich IDE experience |

If you already pay for a strong model, those tools are excellent. FreeCode is for getting real work done
**without paying**, with the free models of the day picked for you.

## FAQ

**Is it really free?** Yes. It uses free API tiers and `:free` models only; you can check every request in
`~/.freecode/freecode.log`. Free tiers have rate limits and daily caps — FreeCode spreads work across providers.

**Where does my code go?** To the provider of the model that answers (NVIDIA, Google, OpenRouter, Z.ai, Groq),
like any cloud AI tool. Secrets are replaced with placeholders first (`secret_guard`). Some free models log
prompts (FreeCode marks OpenRouter "stealth" models). For nothing to leave your computer, use Ollama.

**Which model should I use?** Let FreeCode choose (`/model auto`). `/rank <task>` shows how your free models
compare; `/why` explains the last choice.

**Does it work offline?** With Ollama, yes (slower on laptops without a GPU).

**Can it break my project?** It asks before commands and outside-project edits, shows diffs, and `/undo` or
`/rollback <n>` (git) restores files.

## Roadmap

Done: the features above (see [CHANGELOG.md](CHANGELOG.md)). Next: published releases on PyPI and the VS Code
Marketplace, a docs site, more skills and eval tasks. Ideas and plans: [docs/ROADMAP.md](docs/ROADMAP.md),
[docs/plans/](docs/plans/README.md). Contributions welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

**Make it improve itself:** [docs/HOW-TO-SELF-IMPROVE.md](docs/HOW-TO-SELF-IMPROVE.md) — lessons, the learning
router, the nightly self-improvement pull requests and self-tuning, step by step.

Project history: [CHANGELOG.md](CHANGELOG.md) (milestones),
[docs/design/](docs/design/) (design documents).

MIT licensed.
