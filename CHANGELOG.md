# Changelog

Every change to FreeCode is recorded here, grouped into milestones.
Format loosely follows [Keep a Changelog](https://keepachangelog.com); versions follow semantic versioning.

| Milestone | Version | Status |
|---|---|---|
| M1 — Working free coding agent on Windows | 1.0.0 | done (2026-09-27) |
| M2 — Model scout + task-aware model routing | 1.1.0 | done (2026-09-27) |
| M2 follow-up — verified on the PC, FreeCode-branded notifications | 1.1.1 | done (2026-09-27) |
| M3 — CI, money-saved counter, daily free quota, stealth-model warning (plans 01–04) | 1.2.0 | done (2026-10-09) |
| M4 — Auto-check after edits + learning router (plans 05, 07) | 1.3.0 | done (2026-10-09) |
| M5 — Eval suite, repo map, lessons memory (plans 10, 06, 11) | 1.4.0 | done (2026-10-09) |
| M6 — GitHub Action + auto-update (plans 08, 14) | 1.5.0 | done (2026-10-09) |
| M7 — Self-improvement loop, failure reports + self-tuning (plans 12, 13) | 1.6.0 | done (2026-10-09) |
| M8 — VS Code extension: `freecode serve --stdio` + sidebar chat (plan 09) | 2.0.0 | done (2026-10-09) |
| M8 follow-up — fixes from the first run on Windows with real API keys | 2.0.1 | done (2026-10-10) |
| M9 — Secret guard, git safety net, planner + worker (plans 15–17) | 2.1.0 | done (2026-10-10) |
| M10 — Skills + packaging and releases (plans 18, 19) | 2.2.0 | done (2026-10-13) |
| M11 — GitHub integration + smarter model choice (plans 21, 22) | 2.3.0 | done (2026-10-14) |

## [Unreleased]

### Security
- "Always allow" for shell commands can no longer be bypassed: every line and `&` part is checked, and commands with
  substitutions, redirections, groups or `NAME=value` prefixes always ask again (`tests/test_fixes.py`).

### Added
- Full documentation in `docs/guide/` (12 pages, also on the docs site under *Guide*): getting started, commands
  reference, how a turn works, tools, models and providers, task routing and the scout, safety, memory and
  skills, checking and teamwork, integrations, configuration reference, architecture. README links to it.

### Fixed
- Auto-check could run commands without asking: in `accept-edits` mode the `check:` line of the project's
  `FREECODE.md` (which the model can edit) or a detected `npm test` / pytest ran unasked. It now asks for commands
  that come from the project's files (a command set with `/check <command>` or in `config.json` still runs
  unasked), and *always* covers that exact command only, so a changed `check:` line asks again. `yolo` and
  `default` mode are unchanged. Test: `test_k_auto_check_asks` in `tests/test_fixes.py`.

## [2.3.0] — 2026-10-14 — M11: GitHub integration and smarter model choice

### Added
- GitHub integration (plan 21): a built-in `github` skill (loads for "pull request", "push", "merge", "CI", …:
  `feature/…` / `fix/…` branches, tests before a pull request, *what / why / how tested* or the repository's PR
  template, squash merges, never force-push or merge unasked); `/pr [title]` pushes the current branch (asks
  first, refuses on `main`/`master`) and opens a pull request with `gh` whose title and description the model
  writes from the log and diff stat; `/prs` lists open pull requests with CI and review state. `gh pr merge`,
  `git push -f` / `+refspec` and pushes to `main`/`master` are dangerous commands now (they ask even in yolo
  mode). README "GitHub" section (gh set-up, GitHub MCP server config, fine-grained token scopes, branch
  protection). `tests/test_github.py` (fake `gh` on PATH; CI + selftest).
- Smarter model choice (plan 22), built and measured one step at a time:
  1. Small-model fallback for unsure prompts: when the keyword guess has confidence < 0.6, the fastest usable
     free model is asked "which category?" (≤ 20 output tokens, 5 s limit, no tools); answers cached per prompt
     hash in `~/.freecode/route_cache.json`, any error keeps the keyword guess. Only asked when there are ≥ 2
     usable models to choose from. Setting `routing_classifier`: `keywords` | `auto` (default) | `model`.
  2. Eval results in the ranking: the newest `evals/results/*.json` (or `~/.freecode/eval_results/`) per model;
     with ≥ 10 counted runs its pass rate counts for 30% (arena 70%) for coding, web and data tasks. `/rank` has
     an *eval* column and the routing card an *eval suite* line.
  3. Good outcomes, not only failures: a turn is good when the user doesn't `/undo` or `/rollback` it, doesn't
     correct it in the next message and the auto-check passes; bad otherwise. Stored per model and task in
     `model_stats.json`; after 5 turns they are half of `modelstats.reliability` (`/stats` → *turns kept*).
  4. Benchmark hygiene: a held-out set (`tests/data/routing_heldout.json`, 66 prompts written before measuring)
     that is only measured, never tuned on; `tests/test_routing_bench.py` prints both numbers in CI (`--live`
     measures the fallback with real keys). Measured: tuned set 98.5% (unchanged), held-out 65.2% with keywords
     alone; 20 of its 23 misses are below the threshold, so the fallback can reach them (at most 95.5% if it
     answers them right — the real figure needs keys).
  `tests/test_smart_routing.py` (57 checks; CI + selftest).
- Plans 21 (GitHub integration: `github` skill, `/pr`, `/prs`, merges always ask) and 22 (smarter model choice:
  small-model fallback for unsure prompts, eval results and good outcomes in the ranking) in `docs/plans/`, with
  the session prompt for the next build session (S13, release 2.3.0).
- Launch preparation (plan 20; nothing is made public): `secrets-scan` workflow (gitleaks over the full history
  and the working tree on every push / pull request — the first scan found no leaks); README rewrite (pitch,
  *Why FreeCode*, demo-GIF slot, architecture diagram, honest comparison with other free agents, FAQ, roadmap);
  docs site with MkDocs Material (`mkdocs.yml`, `scripts/build_docs.py`, `docs` workflow: built on every push,
  deployed to GitHub Pages once the repository is public); `CONTRIBUTING.md`, `SECURITY.md`,
  `CODE_OF_CONDUCT.md`, issue forms and a pull request template.

### Changed
- Better per-task model choice: a routing benchmark of 195 labelled prompts (English + French, tricky and mixed
  requests; `tests/data/routing_cases.json`, `tests/test_routing_bench.py` in CI with a 95% floor), improved
  keyword rules (UI words without "web" in them, French, percentages, data words; the bare word "email" and
  "minutes" no longer mean a writing task) — measured on prompts the rules were not tuned on: about 62% → 77%.
- Mixed requests ("write a README and fix the build") are ranked on both tasks, weighted by how strongly each
  matched; the routing card and `/why` name both.
- Model names that don't match a leaderboard entry: bundled aliases (`data/model_aliases.json`), your own in
  `~/.freecode/model_aliases.json`, and `/scout` lists the models still ranked by an estimate.
- README: a "How to run this project" section (Windows installer, from source on any OS, main commands, tests).
- New guide `docs/HOW-TO-SELF-IMPROVE.md`: the four ways FreeCode improves (lessons, learning router, the nightly
  self-improvement loop, self-tuning), how to switch each on, how to feed and review the loop, a simple routine,
  and the GitHub Actions minutes caveat for private repositories. Linked from the README, `docs/self-improve.md`
  and the docs site.

### Fixed
- Secret guard: a `[SECRET:kind:n]` placeholder read like a `SECRET: value` line and could be hidden again as a
  new secret (found by the history scan).

## [2.2.0] — 2026-10-13 — M10: skills, packaging and releases

### Added
- Skills (plan 18, `skills.py`): reusable instruction packs, a folder with a `SKILL.md` (frontmatter `name`,
  `description`, optional `triggers`; Claude's skill format) plus optional extra files. Built-in
  (`src/freecode/skills/`: `write-tests`, `python-cli`, `react-vite`, `security-review`, `docs-writer`, `refactor`,
  `debugging`), user (`~/.freecode/skills/`) and project (`.freecode/skills/`, wins on a name clash). The system
  prompt lists only name + description (~1 KB for the built-ins); the full text is loaded for the rest of the
  conversation when a trigger word matches the prompt (at most 2, `using skill: …`), the model calls the new
  `use_skill` tool, or the user types `/skill <name>`. `/skills` lists them, `/skills new <name> [--user]`
  scaffolds one, `/clear` unloads them; `/lessons` suggests a skill once there are 10+ lessons.
- Packaging (plan 19): `pyproject.toml` (setuptools, PyPI name `freecode-agent`, version from `__version__`, entry
  point `freecode`, Python ≥ 3.10, `rich` + `prompt_toolkit`, package data: ratings, model overrides, icon, prompt
  variants, built-in skills). `pipx install freecode-agent` / `pip install` are documented (available once
  published); `install.bat` / `install.sh` are unchanged.
- `freecode update` / `/update` for pip and pipx installs: the daily check reads the newest version on PyPI and the
  update runs `pipx upgrade freecode-agent` or `pip install --upgrade freecode-agent` after asking (git clones
  update with git as before).
- Release workflow (`.github/workflows/release.yml`, tags `v*` or manual): tests → wheel + sdist + Windows zip +
  `.vsix` → smoke test of the wheel on Linux and Windows (`scripts/smoke_test.py`: fresh venv, `freecode
  --version`, package data, `freecode -p` against a fake LLM) → PyPI (Trusted Publishing), GitHub Release
  (CHANGELOG section via `scripts/release_notes.py` + all files) and Open VSX / VS Code Marketplace (when the
  `OVSX_PAT` / `VSCE_PAT` secrets exist). **Dry run by default**: publishing needs the manual `publish` input or
  the `RELEASE_PUBLISH` repository variable. The tests workflow builds the wheel and smoke-tests it on both OSes
  (`package` job); `tests/test_packaging.py` checks that every data file is in the wheel.

### Changed
- The VS Code extension's version follows FreeCode's (2.2.0); its `npm test` step in CI has a 5-minute limit
  (it hung once on each OS instead of failing).

### Fixed
- Git checkpoints (2.1.0): `freecode serve --stdio` (the VS Code extension) hung on Windows at the first file
  change of a turn in a git repository — the checkpoint's `git` inherited the protocol's stdin pipe, and Windows
  blocks a child on a pipe the parent is reading. `git` now runs with `stdin=DEVNULL`.

## [2.1.0] — 2026-10-10 — M9: secret guard, git safety net, planner + worker

### Added
- Secret guard (plan 15, `secrets_guard.py`): API keys (AWS, GitHub, OpenAI, Anthropic, NVIDIA, Google, Groq,
  Hugging Face, Slack, Stripe), JWTs, private-key blocks, `PASSWORD=` / `TOKEN=` / `KEY=` lines with random-looking
  values and every value in `.env*` files are replaced with `[SECRET:kind:n]` placeholders in everything sent to a
  cloud provider (messages, attachments, tool results, compaction and lesson requests); a one-line notice says
  what was hidden. The edit / write tools put the real value back when the model writes a placeholder; session
  files never contain the values; local providers (Ollama, `localhost`) are not filtered. Setting `secret_guard`
  (`redact` default, `ask`, `off`); `/secrets` lists what was hidden (kinds + files, never values).
- Git safety net (plan 16, `checkpoints.py`): in a git repo, before the first edit or command of a turn the
  working tree is snapshotted with a temporary index (`git add -A` → `write-tree` → `commit-tree`) as
  `refs/freecode/checkpoints/<n>` (time, prompt, files changed; untracked files included, ignored ones not; turns
  that changed nothing are dropped; the last 50 kept). `/checkpoints` lists them, `/rollback <n> [file]` restores
  all files or one file after saving the current state (so a rollback can be undone). Never runs `git commit`,
  `checkout` or `stash`; branch, index and history stay untouched. Not a git repo → `/undo` + a `git init` hint.
  Setting `git_checkpoints` (default on); the turn summary names the checkpoint.
- Planner + worker (plan 17, `team.py`): the planner (best model for the task by ratings + reliability) explores
  with read-only tools and writes a numbered plan (files + checks); the worker (fastest reliable model with spare
  quota) gets the plan and the project map and does the work with all tools (auto-check as usual); the planner
  reviews the diff once (`planner_review`, default on) and the worker applies its fixes (one round). Both skip
  dead / retired / cooling-down / out-of-quota / no-longer-free models; fewer than two usable models or a planner
  that cannot answer → single-model mode. `planner_worker`: `off` (default until the eval suite decides),
  `auto` (coding/web/data tasks over 400 characters, naming ≥ 3 files, or touching ≥ 3 files of the project map),
  `on`; `/team on|off|auto`, `/plan-do <task>`; the team line shows `plan: … · work: …` and the turn ends with
  requests per model. New prompt variant `team` so `freecode tune` compares it with the current settings.

### Fixed
- Project picker: typing a slash command such as `/keys` created a project folder named `-keys`. The picker now
  runs `/keys`, `/doctor` and `/help`, and refuses other names starting with `/` (and `/paths` that do not exist).

## [2.0.1] — 2026-10-10 — fixes from the first run on Windows with real API keys

### Fixed
- **A** Double-click start (project picker): with no keys yet, setup now runs *before* the project picker, and
  the picker refuses anything that looks like an API key (`nvapi-…`, `AIza…`, `sk-…`, long random tokens) as a
  project name — before, a pasted key created a folder named after it.
- **B** The NVIDIA key check no longer calls the retired `meta/llama-3.1-8b-instruct` (HTTP 410 "end of life"
  made valid keys look invalid): it asks a live model from NVIDIA's model list (small/fast ones first), and a
  retired or busy test model never makes a key look bad. HTTP 410 / "end of life" is now its own error kind
  (`retired`): the model is marked dead, never "bad key". Retired / not-found models are remembered for 14 days
  (`~/.freecode/provider_state.json`) and dropped from discovery even when a stale list still names them;
  `moonshotai/kimi-k2.6` left the built-in fallback list.
- **C** The Gemini key check answered HTTP 400 ("could not fully verify") for working keys: keys (and the model
  list) now use Gemini's native `/v1beta/models` with the `x-goog-api-key` header; an invalid key is reported as
  rejected.
- **D** Setup says clearly that OpenRouter is optional and that FreeCode only uses its free (`:free`) models,
  never paid ones.
- **E** Cerebras and Mistral no longer offer free API access: they are marked paid, left setup, the recommended
  provider order and the scout's "get more free models" hints, and are only used when turned on
  (`providers.<name>.enabled: true`). New: when a provider answers "plan / payment required" (HTTP 402, or
  401/403 with such a message), it is marked "no longer free" (remembered for 30 days), FreeCode stops using it
  and tells the user; the key check reports it too.
- **F** API keys are masked (`*`) while typing them in setup and `/keys`.
- **G** A model that streams forever (e.g. a thinking model) can no longer hang FreeCode: `llm.chat` has a total
  time limit (`max_response_seconds`, default 600 s, then fallback), and SSE keep-alive comments no longer
  extend the wait. `/doctor` probes have a 60 s total limit per request, stop a model that is still thinking
  after a few thousand characters ("ok (thinks long)"), and report "not responding" and move on.
- **H** Ctrl+C cancels the current action everywhere instead of crashing: `/doctor` stops and shows what it has
  tested so far, any cancelled slash command returns to the prompt, the key check in setup is cancelled, and
  Ctrl+C during start-up exits quietly.
- **I** The routing card no longer recommends a model that just failed the start-up check, is cooling down, is
  dead or has used up its daily quota.
- **J** Model switches are never silent: when the pinned model (or the one that answered last) is skipped because
  it is cooling down, dead or out of quota, FreeCode says which model answers instead and why; the spinner label
  is always the model actually answering.
- `serve --stdio`: a prompt or command sent right after `turn_end` could get "busy: a turn is running", because
  the turn's thread was still finishing (seen once on Windows CI; the VS Code extension sends `/undo` right after a
  turn). The server is now idle before it sends `turn_end`.

## [2.0.0] — 2026-10-09 — M8: VS Code extension

### Added
- VS Code extension (plan 09b, `vscode-extension/`, TypeScript): a FreeCode view in the activity bar that spawns
  `freecode serve --stdio` in the workspace folder (settings `freecode.path`, `freecode.args`, `freecode.mode`).
  Streaming Markdown chat, collapsed tool steps (with the diff / new file / todo list inside), permission cards
  with Yes / Always / No (+ optional feedback; no Always for dangerous commands), model, task and mode badges,
  Stop button (and Esc), slash commands from the input box. "View diff" opens VS Code's diff editor for one edit
  or for the whole last turn (the "before" text is rebuilt from the reported unified diffs); Undo runs `/undo`.
  Clear errors when `freecode` cannot be started (restart / open settings). Commands: open chat, new chat, view
  diff, undo, stop, restart, show server log. Packaged as `freecode-2.0.0.vsix` with `vsce` (install from file;
  not on the Marketplace yet).
- Extension tests: TypeScript compile + protocol tests (`node --test`) against a fake server
  (`vscode-extension/test/fake-server.js`: streaming, permission round trip yes/no with feedback, cancel,
  commands, `/exit`, stray non-JSON lines, split lines, missing command, Windows `cmd.exe` quoting) and the diff
  rebuilding. New `vscode-extension` CI job (Ubuntu + Windows) that compiles, tests and packages it and uploads
  the `.vsix` as the `freecode-vsix` artifact.
- `serve --stdio`: a `task` event (`{task, label, confidence}`) before each turn, for the extension's task badge
  (the routing card's task type); checked in `tests/test_serve.py`.
- `freecode serve --stdio` (plan 09a, for the VS Code extension): the agent behind a JSON-lines protocol on
  stdin/stdout. In: `prompt`, `permission` (`yes|no|always`, optional feedback), `cancel`, `command` (slash
  commands). Out: `ready`, `model`, `text_delta`, `reasoning_delta`, `tool_start`, `tool_end` (with the diff / new
  file / todo list), `permission_request` (with a structured preview), `notice`, `error`, `turn_end` (seconds,
  files changed, model, requests, tokens), `command_end`. New `src/freecode/server.py` with `EventUI`, a UI
  adapter that emits events instead of printing; stray prints go to stderr so stdout stays pure JSON. Options:
  `--cwd`, `--model`, `--mode`, `--yolo`, `--speed`, `--max-steps`, `--no-web`, `--variant`.
- `tests/test_serve.py`: drives `serve --stdio` against the mock LLM server (prompt → events → file edited,
  permission round trip with `always` and a denial with feedback, cancel, commands, bad input, clean exit); in CI
  and `selftest.bat`.

## [1.6.0] — 2026-10-09 — M7: self-improvement loop, failure reports, self-tuning

### Added
- Self-improvement loop (plan 12): nightly `self-improve` workflow runs `python -m freecode.selfimprove run`. It
  picks one item (open issues labelled `self-improve`, then failure-report issues, then the next unchecked item of
  the new "Self-improvement queue" in `docs/ROADMAP.md`; skips items with an open PR and issues that failed 2
  nights), checks the free quota, lets FreeCode implement it in a separate git worktree on
  `self-improve/<date>-<slug>`, then requires the guardrails (nothing under `.github/` or `evals/` or the loop
  itself, ≤ 300 changed lines — a violation fails the run), the unit tests and a non-dropping eval score (10-task
  subset, `--repeat 2`, before vs after) before it opens a pull request labelled `self-improve` (what/why, tests,
  eval table, files). Failed attempts are logged on the issue and in the run summary. It never merges: 45-minute
  timeout, contents/pull-requests/issues permissions only, optional `SELF_IMPROVE_TOKEN` so the PR runs CI.
  `--dry-run` (no push / PR / comment); `tests/test_selfimprove.py` (picking, guardrails, quota, workflow
  limits, dry runs against the mock server) in CI + `selftest.bat`; `docs/self-improve.md`.
- Failure reports (plan 13, part A): `events.py` logs crashes (type + FreeCode line), tool errors (tool + a
  scrubbed one-line signature: no quoted text, paths or numbers), loops, gave-up turns (max steps, empty answers,
  check still failing, no model, model error), `/undo` right after a turn and fallback storms (3+ model switches
  for one request) to `~/.freecode/events.jsonl` — no prompts or code; never raises; trimmed past 2 MB;
  `events_log` setting. `freecode report [--days 30] [--top 10]` groups them; `--issue` writes issue drafts for
  the top 3 (with the failure-report marker the self-improve loop recognises) and prints the `gh issue create`
  commands — nothing is posted.
- Self-tuning (plan 13, part B): prompt/settings variants in `src/freecode/prompt_variants/` (`strict-edits`,
  `plan-first`, `short-prompt`, `low-temperature`, `text-tools`), `prompt_variant` setting + `--variant`
  (also `evals/run.py --variant`); per-model tweaks (`text_tools`, `temperature`, `variant`) in
  `src/freecode/data/model_overrides.json` + the `model_overrides` setting, applied by the router and the system
  prompt. `freecode tune` evals the current config vs each variant (`--repeat 3`), writes
  `evals/results/tune-<time>.md`; `--propose` opens a pull request (label `self-improve`, separate worktree,
  never merges) when a variant wins by ≥ 5 points with no task category worse (`--model`: a per-model override).
  `tests/test_events.py` (60 checks: logging, report, drafts, hooks against the mock server, variants,
  overrides, tuner math, proposal dry run, `freecode tune` on the mock tasks) in CI + `selftest.bat`; REPL pipe
  test checks the `/undo` event.

## [1.5.0] — 2026-10-09 — M6: GitHub Action, auto-update

### Added
- GitHub Action (plan 08): `action.yml` (composite action, `uses: hazemazizi/freecode-agent@v1`). Label an issue
  `freecode` or comment `/freecode <task>` → FreeCode runs with `--yolo` on branch `freecode/issue-<n>`, commits,
  pushes and opens a pull request (body = FreeCode's summary + "Closes #n"; no changes → a comment on the issue);
  `/freecode review [focus]` on a pull request (or `mode: review` on `pull_request` events) → a read-only (plan
  mode) look at the diff and one review comment. Inputs `task`, `mode`, `max_steps` (40), `model` (auto),
  `github_token`; output `pr_url`. Safety: only `OWNER`/`MEMBER`/`COLLABORATOR` authors (checked in the
  workflow and again in the action; a maintainer's command on an outsider's issue uses only the maintainer's
  words), issue text passed through files (never into a shell command) and clipped to 8 KB, a fresh settings
  folder without scout, web tools or health check, `.github/` changes discarded, limited `permissions:`,
  20-minute timeout. New `ghaction.py` (event → task/prompt, trusted-author check, PR/review bodies), live demo
  workflow `.github/workflows/freecode.yml` (issues/comments/`workflow_dispatch`, never on push or pull
  requests), set-up guide `docs/github-action.md`. New `-p` options `--answer-file PATH` (final answer only)
  and `--no-web`, new setting `web_tools` (default on). New `tests/test_ghaction.py` (49 checks, in CI and
  `selftest.bat`) and an e2e test for the new flags.
- Auto-update (plan 14): `freecode update` and `/update` (new `updater.py`). For git-clone installs: refuses
  when tracked files have local changes (and says how to stash them), `git fetch`, shows the new version and its
  CHANGELOG entries, asks, fast-forwards only (`git merge --ff-only` of the upstream branch; local commits →
  clear message), reinstalls the requirements in `.venv`, runs the quick self-check (`tests/test_tools.py`) and
  rolls back with `git reset --keep <old>` if it fails, showing why. At start-up (in the background, at most
  once a day; new setting `update_check`, default on) FreeCode checks the remote branch and `v*` tags and shows
  "FreeCode 1.x.y is available - /update". Git never prompts for a password in the background; works with the
  private repo through the user's own git credentials. New `tests/test_update.py` (temp git repos: version
  comparison, refusal, decline, update, rollback, diverged history, daily check; in CI and `selftest.bat`).

## [1.4.0] — 2026-10-09 — M5: eval suite, repo map, lessons memory

### Added
- Eval suite (plan 10): FreeCode's own exam. 25 tasks in `evals/tasks/` (Python + JavaScript: bug fixes,
  features, writing tests checked against broken versions of the code, refactors, explanations checked by
  keywords, web pages, CLI scripts, multi-file changes, searching a project, running a command), each with
  `task.md`, `start/`, a hidden `check.py` and a `solution/` used only by `--verify`. `evals/run.py` (also
  `freecode eval`) runs each task in a temp folder with `freecode -p --yolo` (timeout, max steps), checks it and
  records pass/fail, time, requests, tokens and model to `evals/results/<date>-<label>.json` plus a summary
  table; `--model`, `--task`, `--repeat N` (pass rate over N runs), `--compare a.json b.json`
  (`--fail-on-drop`), `--verify`, `--list`. Manual GitHub workflow `eval` (`workflow_dispatch`, keys from repo
  secrets). New `-p` options `--stats-json PATH` (requests, tokens, model used) and `--max-steps N`. New
  `tests/test_evals.py` (runner against the mock server with a passing and a failing task, `--repeat`,
  `--compare`, `--verify` on all 25 tasks; in CI and `selftest.bat`).
- Repo map (plan 06): new `repomap.py` gives the model a compact outline of the project under "Project map" in
  the system prompt — files from `git ls-files` (or a walk with the tools' ignore rules; binaries and files
  > 200 KB skipped) with their main symbols found by regex (Python `def`/`class`; JS/TS functions, classes,
  `export const`, interfaces/types; Go `func`/`type`; Rust `fn`/`struct`/`enum`/`trait`/`impl`; Java/C#/Kotlin
  classes + methods; PHP functions/classes), one-line signatures. Files mentioned in the prompt or `@attached`
  come first, then the 10 most recently modified, then the rest; trimmed to `repo_map_tokens` (new setting,
  default 1500, `0` = off). Rebuilt at the start of each turn with a per-file mtime cache; repositories with
  more than 5,000 files get top-level folders + the most relevant files only. `/map` prints it. Tests in
  `tests/test_tools.py` (fixture project: symbols, ignored `.venv`/`node_modules`, ranking, budget, huge repo)
  and `tests/test_e2e.py` (map reaches the model).
- Lessons memory (plan 11): new `lessons.py`. When the user corrects FreeCode (cheap keyword check: "no, …",
  "don't …", "always …", "use X instead", "from now on …") or the same tool error happens twice in a session
  (same failing command, same kind of tool error), the model writes a one-line lesson after the turn and
  FreeCode asks `💡 Remember: "<lesson>"? [y/n/edit]` (yolo mode saves it automatically and shows it; never in
  `-p` runs). Project lessons go to `FREECODE.md` under `## Lessons`, personal ones (the model marks them) to
  `~/.freecode/lessons.md`, which is now loaded into the system prompt too. Near-duplicates are skipped; more
  than 30 lessons in a file → the model merges them (else the oldest is dropped). `/lessons` lists them, `add
  [--personal] <text>`, `edit <n> <text>`, `rm <n>`. `#note` now writes above the Lessons section. New
  `tests/test_lessons.py` (correction samples, dedupe/limit/merge, prompt includes lessons, yolo auto-save,
  ask/edit/decline, repeated errors; in CI and `selftest.bat`); `/lessons add` in the REPL pipe test.

## [1.3.0] — 2026-10-09 — M4: auto-check after edits, learning router

### Added
- Auto-check after edits (plan 05): when a turn changed files, FreeCode runs the project's check before calling
  the job done — a `check: <command>` line in `FREECODE.md`, else detected (pytest, `npm test`, `tsc --noEmit`,
  `cargo check`, `go build ./...`) — with the shell tool's rules (120 s timeout, last 60 output lines), and feeds
  a failure back to the model to fix (at most 2 extra rounds, then it reports the failure). Shows
  `✓ check passed (pytest, 4.2s)` / `✗ check failed - fixing (1/2)`; asks once first in `default` mode; skipped in
  plan mode. New setting `auto_check` (`"auto"` | `"off"` | a command), `/check on|off|<command>`, new module
  `autocheck.py`; tests: detection + run checks in `test_tools.py` (110), two mock-server scenarios in
  `test_e2e.py` (fix after a failed check, give up after 2 rounds).
- Learning router (plan 07): FreeCode remembers how each model does on your work in
  `~/.freecode/model_stats.json` — calls that worked and failures by kind (`timeout`, `rate_limit`,
  `bad_tool_call`, `edit_miss`, `empty`, `loop`), overall and per task type, with a 7-day half-life. After 8 calls,
  reliability = ok / (ok + failures; rate limits don't count); below 90% the model loses ranking points (up to
  −150 at 50%) in both the automatic model order and the per-task ranking (`/rank`, routing card). The routing
  card and `/why` show "reliability on your tasks: 62% (often breaks tool calls)"; new `/stats` (model · calls ·
  reliability · top failure) and `/stats reset`. New module `modelstats.py`, new `tests/test_modelstats.py`
  (32 checks, also in CI and `selftest.bat`), e2e checks that calls, rate limits, broken tool calls and missed
  edits are recorded.

## [1.2.0] — 2026-10-09 — M3: CI, savings counter, daily quota, stealth warning

### Added
- CI: `.github/workflows/tests.yml` runs `test_tools`, `test_routing` and `test_e2e` on Ubuntu and Windows with
  Python 3.10 and 3.14 on every push to `main` and every pull request; README shows a "tests" badge
  (plan 01).
- "Money saved" counter (plan 02): each turn's summary shows what its tokens would have cost on a paid model
  (`≈$0.12 saved`, from $0.01), `/usage` shows the session's paid-model cost and the total for all sessions;
  totals are kept in `~/.freecode/usage.json`. New setting `paid_price_per_million` (default $3 / $15 per
  million input / output tokens), new module `savings.py`, new `tests/test_savings.py` (also in CI and
  `selftest.bat`).
- Daily free-quota tracking (plan 03): FreeCode counts requests per provider per day (UTC) in
  `~/.freecode/quota.json` and skips a provider that has used up its free day (built-in limits: OpenRouter 50,
  NVIDIA NIM and Groq 1,000) instead of running into errors; `/models` shows `openrouter: 12/50 free requests
  used today`. New setting `daily_limits` (e.g. `{"openrouter": 1000}` after buying credits), new module
  `quota.py`, new `tests/test_quota.py` (also in CI and `selftest.bat`).
- Stealth-model warning (plan 04): the scout marks OpenRouter's unreleased "stealth" models (`stealth/…`,
  `openrouter/…` except `openrouter/free` and `openrouter/auto`, or "cloaked"/"logged" in the description) —
  the `/scout` report shows `⚠ prompts logged` next to them and new-model messages end with
  "stealth model: prompts may be logged by the provider".

## [1.1.1] — 2026-09-27 — M2 verified on the PC

### Changed
- Windows notifications now come from **FreeCode** (its own name and icon) instead of "Windows PowerShell":
  FreeCode registers itself as a notification sender for the current user (`FreeCode.Agent`, no admin rights);
  `uninstall.bat` removes the registration.
- The notification script passes the text as a single-quoted, pure-ASCII string, so `$`, backticks or curly
  quotes in a model name can't break it.
- `selftest.bat` now waits for the test notification and reports PowerShell errors (before: only "sent").
- README: troubleshooting tip for notifications and Focus assist.

### Fixed
- `tests/test_routing.py` popped a real "t / b" notification on Windows; the script is now checked with a fake
  launcher (8 new checks → 49).

### Verified on the owner's PC (Windows 10 22H2, Python 3.14)
- Tool tests 91/91, routing + scout 49/49, end-to-end tests, interactive REPL test: all passing.
- Live scout: 9 LMArena leaderboards + OpenRouter (458 models, 21 free) + NVIDIA NIM (82 models) in a few
  seconds; first scan stored the baseline, the next one reported "No new models since the last scan".
- The notification appears in the Action Center under "FreeCode"; clicking it activates the link.

## [1.1.0] — 2026-09-27 — M2: Model scout + task-aware routing

### Added
- **Model scout** (`src/freecode/scout.py`): checks OpenRouter's and NVIDIA NIM's model lists, the
  providers you have keys for, and nine LMArena leaderboards (arena.ai) for new models; works out whether each
  new model is free (NVIDIA NIM, OpenRouter `:free`, Gemini Flash free tier, open weights) and tells you where
  to get the key — or that you already have it (`/model <name>`). Runs in the background while FreeCode is open
  (at start-up, then every 6 hours), shows the news before your next answer and as a Windows notification
  (click it to open the key page). First scan is a silent baseline. `freecode scout` / `/scout` print a full
  report: new models, free models released in the last 30 days, the best free model for each task with your
  keys, and which extra free keys would unlock better models.
- **Benchmark ratings** (`src/freecode/ratings.py`): LMArena category ratings (coding, writing, creative
  writing, instruction following, math, long requests, web development, vision, overall), refreshed by the
  scout and bundled as a snapshot for offline use; provider model ids are matched to leaderboard names
  (effort variants, dates, vendor prefixes handled); boards are normalized so they can be combined.
- **Task-aware routing** (`src/freecode/taskclass.py`, `src/freecode/routing.py`): every prompt is classified
  (coding, web UI, writing documents, math & reasoning, data analysis, questions, images) — instantly, without
  an extra model call, English and French keywords, follow-ups keep the previous task. The free models you can
  use are ranked for that task; when a clearly better one exists FreeCode shows a card with both models'
  benchmark scores and asks `[y] switch  [n] keep  [a] always switch automatically  [o] stop suggesting`.
  When no switch is needed, a one-line summary shows how the current model is rated for the task.
- Commands: `/scout`, `/rank [task]`, `/route suggest|auto|off`, `/why`; CLI `freecode scout`.
- Settings: `routing` (`suggest`), `scout` (`true`), `scout_interval_hours` (`6`),
  `scout_windows_notifications` (`true`).
- Tests: `tests/test_routing.py` (classifier, rating matching, ranking, scout diff/notifications with fake
  sources, arena page parser, routing card in the REPL).
- Project documentation: this changelog and the
  scout/routing design document.
- `.gitattributes`: the repository stores LF line endings; Windows scripts (`.bat`, `.cmd`, `.ps1`) are
  checked out with CRLF.
- Private GitHub repository: https://github.com/hazemazizi/freecode-agent (default branch `main`).

### Changed
- Version 1.1.0.
- Manual `/model` choices are respected by routing (no suggestions until `/model auto`).
- Git history: commits are authored as the project owner (hazem) with Claude as co-author.
- The installed copy on the PC (`Desktop\freecode-agent`) is now a git clone of the repository.

## [1.0.0] — 2026-09-27 — M1: Working free coding agent

### Added
- **Agent loop** in the style of Claude Code: streaming answers, tool calls, permission prompts, automatic
  context compaction, read-only research sub-agents, auto-continue when a free model stops mid-task,
  loop detection, turn summary line and completion bell.
- **Free providers** with live model discovery (`/v1/models`) and ranking for agentic coding: NVIDIA NIM
  (primary), Google Gemini, Cerebras, Mistral, Z.ai, OpenRouter `:free`, Groq, Ollama (local) and any custom
  OpenAI-compatible server.
- **Automatic fallback** between models/providers on rate limits, timeouts, overloads and bad keys; startup
  health check; `/bench` and `freecode doctor` to test models and tool calling.
- **Works with any model**: text tool protocol for endpoints without function calling, and a parser for tool
  calls that leak as text (Hermes JSON, Qwen XML, GLM, Kimi, DeepSeek, Mistral, gpt-oss formats).
- **Tools**: read/write/edit/multi-edit files (with fuzzy matching and CRLF preservation), list, glob, grep
  (ripgrep or pure Python), shell (Git Bash / PowerShell / cmd, background processes), web search
  (DuckDuckGo) and web fetch, todo list, sub-agent delegation, MCP servers (stdio).
- **UX**: rich terminal UI with live markdown, colored diffs, `@file` and image attachments, `!command`,
  `#note` memory, Shift+Tab permission modes (accept-edits default, default, yolo, plan), `/undo`,
  `/compact`, `/resume`, `FREECODE.md` project memory, custom slash commands, built-in `/run` `/test` `/fix`
  `/review` `/commit` `/explain`, project picker, one-shot `freecode -p`.
- **Windows integration**: `install.bat` (finds/installs Python, private venv, PATH, Desktop + Start menu
  shortcuts with icon, "Open FreeCode here" right-click menu, key setup wizard), `FreeCode.bat`,
  `uninstall.bat`, `selftest.bat`.
- Settings in `%USERPROFILE%\.freecode\config.json` (overrides only), keys in `.env`, diagnostics log
  `freecode.log`.

### Verified
- 91 unit checks, end-to-end tests against a scripted mock LLM server (fallback, text protocol, permissions),
  pseudo-terminal and scripted-keyboard REPL tests — passing on Linux and on the owner's Windows 10 PC
  (Python 3.14, Git Bash).

### Known limitations
- Not yet exercised against real providers with API keys (the build environment could not reach them);
  first real run: add a key, then `freecode doctor` and `/bench`.
