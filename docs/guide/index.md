# FreeCode documentation

FreeCode is a coding agent for your terminal. It uses only free LLM APIs: NVIDIA NIM, Google Gemini,
OpenRouter's `:free` models, Z.ai, Groq, or a local Ollama model. You describe what you want. FreeCode explores
the project, edits files, runs commands and tests, fixes its own mistakes and reports back.

This guide covers every feature: **what it does, how to use it, and how it works inside**. The README is the
short tour. These pages are the full reference.

## Pages

| Page | What it covers |
|---|---|
| [Getting started](getting-started.md) | install, free keys, first run, the screen, everyday workflow |
| [Commands reference](commands.md) | `freecode` sub-commands and flags, input shortcuts, every slash command, custom commands |
| [How a turn works](agent-loop.md) | the agent loop step by step: system prompt, tool calls, nudges, loop guard, context compaction, interrupts, sub-agents |
| [Tools](tools.md) | every built-in tool (files, search, shell, web, todos, skills, delegate), their limits, and MCP tools |
| [Models and providers](models-and-providers.md) | free providers, live model discovery, ranking, fallback, rate limits, daily quotas, error handling, custom providers |
| [Task routing and the model scout](routing-and-scout.md) | task classifier, LMArena ratings, eval results, the learning router, the routing card, the scout |
| [Safety](safety.md) | permission modes, dangerous commands, `/undo`, git checkpoints, the secret guard, GitHub safety rules |
| [Memory, skills and project knowledge](memory-and-skills.md) | `FREECODE.md`, `#notes`, `/init`, lessons, the repo map, skills, sessions |
| [Checking and teamwork](checking-and-teamwork.md) | auto-check after edits, planner + worker, the eval suite, `freecode tune` and prompt variants |
| [Integrations](integrations.md) | VS Code extension and the `serve --stdio` protocol, `/pr` and `/prs`, GitHub Action, self-improvement, updates, failure reports |
| [Configuration reference](configuration.md) | every setting in `config.json`, every file in `~/.freecode/`, environment variables |
| [Architecture](architecture.md) | module map, how the parts connect, the tests |

Related pages elsewhere on this site:
[GitHub Action set-up](../github-action.md) ·
[Make it improve itself](../HOW-TO-SELF-IMPROVE.md) ·
[Self-improvement loop](../self-improve.md) ·
[Scout and routing design notes](../design/scout-and-routing.md).

## FreeCode in one picture

```mermaid
flowchart TD
    U["You: prompt, @files, images, /commands"] --> CLI["cli.py: REPL / -p / serve --stdio"]
    CLI --> TR["Task router: what kind of task is this?"]
    TR -->|"best model for the task"| MM
    CLI --> AG["Agent loop (agent.py)"]
    AG -->|"system prompt + history"| SG["Secret guard: hide keys and passwords"]
    SG --> MM["Model manager (router.py): pick, call, fall back"]
    MM --> P[("Free providers: NVIDIA NIM, Gemini, OpenRouter :free, Z.ai, Groq, Ollama")]
    P -->|"answer + tool calls"| AG
    AG <-->|"permission check"| T["Tools: files, search, shell, web, todos, skills, sub-agents, MCP"]
    AG --> CK["After the turn: auto-check, git checkpoint, lessons, turn outcome"]
    SC["Scout (background)"] -.->|"new models, fresh ratings"| TR
```

## Words used in this guide

| Word | Meaning |
|---|---|
| **turn** | one request from you and all the model calls and tool calls FreeCode makes to answer it |
| **step** | one model call inside a turn (a turn stops after `max_steps_per_turn`, 80 by default) |
| **candidate** | a `provider:model` pair FreeCode can call, e.g. `nvidia:moonshotai/kimi-k3` |
| **pinned model** | a model chosen by you (`/model`) or by the task router; otherwise FreeCode picks automatically |
| **fallback** | switching to the next candidate when a model fails, is rate-limited or is out of quota |
| **task type** | `coding`, `webdev`, `writing`, `math`, `data`, `general` or `vision`, guessed for each prompt |
| **`~/.freecode/`** | FreeCode's home folder: `%USERPROFILE%\.freecode\` on Windows (or `$FREECODE_HOME`) |
