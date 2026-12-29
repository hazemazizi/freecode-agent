# Architecture

FreeCode is pure Python 3.10+, with two dependencies: `rich` (terminal rendering) and `prompt_toolkit` (the
input line). It uses no LLM SDK. HTTP goes through the standard library's `urllib`, and every provider is called
through the same OpenAI-compatible `/chat/completions` endpoint.

## Module map (`src/freecode/`)

| Area | Module | Responsibility |
|---|---|---|
| **Entry points** | `__main__.py`, `run_freecode.py` | `python -m freecode` / the `freecode` script |
| | `cli.py` | argument parsing, sub-commands, the `App` (REPL, slash commands, `@mentions`, `!commands`, the project picker, background threads for MCP, the scout and the update check) |
| | `server.py` | `freecode serve --stdio`: the JSON-lines protocol for VS Code, with `EventUI` in place of the terminal UI |
| | `setup.py` | `freecode setup` / `/keys` (key entry and checks), `doctor`, `/bench` |
| **Agent** | `agent.py` | the agent loop, permissions, tool execution, context trimming and compaction, nudges, auto-check, sub-agents, planner + worker, lessons, turn outcomes |
| | `prompts.py` | the system prompt (core rules, environment, map, skills, project instructions, plan mode, text tool protocol), the sub-agent prompt |
| | `textproto.py` | the text tool protocol, parsing leaked tool calls, repairing JSON arguments, hiding tool markup on screen |
| | `session.py` | saving and loading conversations |
| | `tools/` | `base.py` (Tool, ToolContext, `/undo` snapshots, path and encoding helpers), `files.py`, `search.py`, `shell_tools.py` (including the dangerous-command patterns), `web.py`, `misc.py` (todos, delegate, use_skill) |
| | `shell.py` | finding the shell, running commands (live output, timeouts, killing the process tree), background processes |
| | `mcp.py` | the MCP stdio client and manager; MCP tools as FreeCode tools |
| **Models** | `providers.py` | provider specs, key lookup, model discovery and cache, the built-in ranking, retired and not-free state |
| | `llm.py` | the streaming client, the `<think>` filter, error classification, request pacing |
| | `router.py` | `ModelManager`: the chain, choosing, calling with fallback, cooldowns, the health check |
| | `quota.py` | daily free requests per provider |
| | `savings.py` | the "≈$ saved" estimate |
| **Model choice** | `taskclass.py` | the keyword task classifier |
| | `classifier.py` | the small-model fallback for unsure guesses |
| | `ratings.py` | LMArena ratings, name matching, ranking for a task, recommendations |
| | `evalscores.py` | eval pass rates in the ranking |
| | `modelstats.py` | the learning router (reliability, turn outcomes, decay) |
| | `routing.py` | `TaskRouter` (card, `/rank`, `/why`), the scout report |
| | `scout.py` | the model scout, LMArena fetching, Windows notifications |
| | `team.py` | planner + worker: when, which pair, the prompts |
| **Safety and memory** | `secrets_guard.py` | secret detection, redaction, restoring values on write |
| | `checkpoints.py` | hidden git checkpoints, rollback |
| | `lessons.py` | lessons memory |
| | `repomap.py` | the project map |
| | `skills.py` | skill discovery, triggers, the prompt section, scaffolding |
| | `autocheck.py` | finding and running the project's check |
| **Self-improvement** | `events.py` | failure reports |
| | `variants.py` | prompt variants and per-model overrides |
| | `tune.py` | `freecode tune` |
| | `selfimprove.py` | the nightly self-improvement loop |
| | `updater.py` | `freecode update` and the daily check |
| | `github.py` | `/pr`, `/prs` |
| | `ghaction.py` | GitHub Action helpers |
| **UI** | `ui.py` | terminal rendering: banner, streaming Markdown, tool lines, diffs, permission prompts, spinners, the input line with completion and key bindings |
| | `config.py` | paths, default settings, loading and saving config, `.env` keys, the log |

Outside the package:

| Folder or file | What it holds |
|---|---|
| `evals/` | the eval suite: the runner, 25 tasks, the results |
| `vscode-extension/` | the VS Code extension (TypeScript) |
| `action.yml` | the GitHub Action |
| `.github/workflows/` | `tests`, `eval`, `freecode`, `self-improve`, `release`, `docs`, `secrets-scan` |
| `scripts/` | `build_docs.py`, `release_notes.py`, `smoke_test.py`, `context-menu.ps1` |

## How the parts connect

```mermaid
flowchart TB
    subgraph Front ends
      REPL["cli.App.repl"] ; PRINT["cli.App.run_print (-p)"] ; SERVE["server.Server (serve --stdio)"]
    end
    REPL & PRINT & SERVE --> SUBMIT["App.submit"]
    SUBMIT --> TEAM{"team_for?"}
    TEAM -->|yes| RUNTEAM["Agent.run_team"]
    TEAM -->|no| ROUTER["TaskRouter.before_turn"] --> RUN["Agent.run_turn"]
    RUNTEAM --> SUB["Agent.run_subagent (planner)"] & RUN
    RUN --> BUILD["build_messages: prompts + normalize + textproto"]
    BUILD --> CALL["ModelManager.call"]
    CALL --> GUARD["SecretGuard.redact_messages"] --> CHAT["llm.chat (stream)"]
    CHAT --> CALL
    CALL --> STATS["modelstats / quota"]
    RUN --> EXEC["Agent.execute_tool"] --> PERM["check_permission → UI"]
    EXEC --> TOOLS["tools/* , MCP tools"]
    RUN --> AUTO["autocheck"] & CP["checkpoints"] & EV["events"]
    SUBMIT --> LESS["Agent.learn_lessons"]
```

**One UI interface, three implementations.** The agent only talks to `self.ui`: `info`, `notice`,
`stream_text`, `tool_start`, `tool_result`, `ask_permission`, `spinner`, and so on.

- `ui.UI` draws the terminal.
- `server.EventUI` turns the same calls into JSON events, and waits for permission answers from VS Code.
- In `-p` mode, `UI(interactive=False)` denies every permission prompt.

**One model manager for every caller.** These all go through `ModelManager.call`, so they all get fallback,
the secret guard, quotas and statistics:

- agent steps and sub-agents
- compaction summaries
- lesson writing and merging
- planner reviews
- `/pr` descriptions

The only exceptions are tiny probes: the health check, the classifier question, and the `doctor` / `bench`
probes. They call `llm.chat` directly.

**State that lasts beyond one run** is written atomically where it matters (sessions), and is never needed to
work: a corrupt stats file, cache or quota file means starting from zero, never a crash. Logging (`log`,
`events.log_event`) never raises.

## Tests

Every test runs **without API keys**, against `tests/mock_server.py`: a scripted fake OpenAI-compatible server
that can stream text, tool calls, errors and rate limits. CI runs the tests on Ubuntu and Windows. On Windows,
`selftest.bat` runs them all.

```
python tests/test_tools.py && python tests/test_routing.py && python tests/test_fixes.py && python tests/test_e2e.py
```

| Test file | Covers |
|---|---|
| `test_tools.py` | file, search, shell and web tools, edit matching |
| `test_routing.py`, `test_routing_bench.py`, `test_smart_routing.py` | task classifier (195-prompt bench, 66-prompt held-out set), ratings and ranking, the scout, the routing card, the classifier fallback, eval blend, turn outcomes |
| `test_fixes.py` | regression tests for the bugs found on Windows with real keys (2.0.1) |
| `test_e2e.py` | whole turns against the mock server: fallback, text protocol, compaction, interrupts |
| `test_repl_pipe.py`, `test_interactive.py` | the REPL driven through a pipe and a pseudo-terminal |
| `test_serve.py` | the `serve --stdio` protocol |
| `test_modelstats.py`, `test_quota.py`, `test_savings.py` | learning router, daily quota, savings |
| `test_secrets.py`, `test_checkpoints.py` | secret guard, git checkpoints |
| `test_lessons.py`, `test_skills.py`, `test_team.py` | lessons, skills, planner + worker |
| `test_events.py`, `test_selfimprove.py`, `test_update.py` | failure reports, the self-improvement loop (dry run), the updater |
| `test_github.py`, `test_ghaction.py` | `/pr` / `/prs` helpers, the GitHub Action helpers |
| `test_evals.py` | `freecode eval --verify` on every eval task |
| `test_packaging.py` | the wheel contents and entry points |

The eval suite (`freecode eval`) is the separate, **real-model** check of quality. See
[Checking and teamwork](checking-and-teamwork.md#the-eval-suite).

## Contributing

See `CONTRIBUTING.md`. In short:

- keep to the standard library plus `rich` and `prompt_toolkit`
- add a test for every change
- add a line to `CHANGELOG.md`
- run the test command above before every commit

New features are planned step by step in `docs/plans/`. Ideas are in [the roadmap](../ROADMAP.md).
