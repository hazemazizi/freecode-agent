# Getting started

## What you need

- **Python 3.10 or newer.** FreeCode depends only on `rich` and `prompt_toolkit`.
- **One free API key.** NVIDIA NIM is the best start: go to <https://build.nvidia.com>, open any model page,
  then **Get API Key → Generate Key**. The key starts with `nvapi-`. No credit card is needed.
- Optional: **Git** (Git Bash on Windows; models know bash best), **ripgrep** (`rg`, for faster code search),
  **gh** (the GitHub CLI, for `/pr` and `/prs`), **Ollama** (local models that work offline).

## Install

| Way | Command | Updates |
|---|---|---|
| Windows installer | double-click `install.bat` | `freecode update` (git pull, then a self-check) |
| Linux / macOS / WSL | `./install.sh` | `freecode update` |
| pipx (once published on PyPI) | `pipx install freecode-agent` | `freecode update` (runs `pipx upgrade`) |
| From source | `pip install -r requirements.txt`, then `python run_freecode.py` | `git pull` |

`install.bat` does the following:

1. Finds Python, or installs it.
2. Creates a private `.venv` and installs the two dependencies.
3. Adds the `freecode` command to your PATH.
4. Adds a **FreeCode** icon to the Desktop and the Start menu.
5. Optionally adds **Open FreeCode here** to the folder right-click menu.
6. Asks for your keys.

The Desktop icon (`FreeCode.bat`) starts `freecode --pick-project`. You choose or create a project folder under
`%USERPROFILE%\FreeCodeProjects`. If no key exists yet, FreeCode asks for keys first, so a key is never typed
into the project picker by mistake. `/keys`, `/doctor` and `/help` also work at the picker.

## Add keys

```
freecode setup          # or /keys inside FreeCode
```

Setup goes through the providers in order: NVIDIA, Gemini, OpenRouter, Z.ai, Groq and the others. For each one:

- paste the key and press Enter (your typing is hidden)
- or press Enter to keep the current key or skip the provider
- or type `-` to remove the key

Each key is checked with a live request before it is saved in `~/.freecode/.env`. That file holds plain
`NAME=value` lines. Environment variables with the same names also work, for example `NVIDIA_API_KEY`,
`GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `ZAI_API_KEY` and `GROQ_API_KEY`.

More keys give you more fallbacks: when one provider is rate-limited, FreeCode moves on to the next.

Then check everything:

```
freecode doctor
```

`doctor` discovers the models of every provider. It then tests each provider's best model for chat, tool
calling and latency, and prints a table.

## First run

```
cd path/to/your/project
freecode
```

The banner shows the version, the chosen model, the permission mode, the folder and the providers you have.
If the folder is empty, FreeCode suggests a few example prompts. In the background it then does three things:
starts your MCP servers, starts the model scout, and checks once a day whether a newer FreeCode exists.

The bottom toolbar always shows:

```
 kimi-k3  |  accept edits (Shift+Tab)  |  context 12%  |  /help
```

These are the model that answers, the permission mode, how full the model's context window is, and the help
hint.

## Talk to it

Type what you want in plain words:

- *build a todo app with React and Tailwind, saved in localStorage*
- *why does `npm run build` fail?*
- *add dark mode to @src/App.tsx*
- *write tests for utils.py and make them pass*

A typical turn looks like this:

```
> make me a snake game in the browser with a high-score table and neon style
  ▸ Web UI / front-end → kimi-k3 · best of your models
● Todos
    [>] Create index.html, style.css, game.js
    [ ] Add high scores (localStorage)
● Write(index.html)
  └ Created (42 lines)
● Shell(start index.html)
  └ exit 0
Done! Open index.html — arrow keys to play, scores are saved locally.
  1m 12s · 3 files changed (/undo to revert) · checkpoint #4 · kimi-k3 · ≈$0.21 saved
```

Each part of that output:

- **`▸ Web UI / front-end → kimi-k3`** is the task router. It guessed the task type and shows how the current
  model ranks for it. If a clearly better free model exists, a card asks whether to switch. See
  [Task routing](routing-and-scout.md).
- **`● Write(index.html)`** is a tool call. Edits show a colored diff, and commands stream their output live.
- **The summary line** shows the time taken, the files changed, the git checkpoint number, the model that
  answered last, and what the same tokens would have cost on a paid model.

## Everyday workflow

| You want to… | Do this |
|---|---|
| attach a file or folder | `@path/to/file` (Tab completes paths), `@src/` for a folder listing |
| show a screenshot or mockup | `@design.png`, or drag the image into the terminal |
| run a command yourself | `!npm test`: the output is shared with the agent in your next message |
| remember a rule for this project | `#always use pnpm, never npm` (appended to `FREECODE.md`) |
| stop the agent | Ctrl+C (twice at the prompt quits) |
| write several lines | Esc then Enter, or Ctrl+J |
| change how much it asks | Shift+Tab cycles `default` → `accept-edits` → `yolo` → `plan` |
| revert the last turn | `/undo` (files), or `/rollback <n>` (git checkpoint) |
| get a fresh start | `/clear` (the old conversation stays saved, `/resume` brings it back) |
| run one task from a script | `freecode -p "add a dark mode" --mode accept-edits` |

## Permission modes in short

| Mode | Edits inside the project | Shell commands | Edits outside the project |
|---|---|---|---|
| `default` | ask | ask | ask |
| `accept-edits` (start-up default) | allowed | ask | ask |
| `yolo` | allowed | allowed, **except dangerous ones** | allowed |
| `plan` | not allowed (read-only) | not allowed | not allowed |

Reading, searching and web tools never ask. When FreeCode asks, you can answer:

- **yes**
- **always**: for this kind of command, or this tool, for the rest of the session
- **no**, optionally with feedback that goes back to the model

Details: [Safety](safety.md).

## Where things are stored

Everything personal lives in `~/.freecode/`: keys, settings, sessions, the log, stats and caches. Every file is
listed in the [Configuration reference](configuration.md#files-in-freecode). `freecode.log` records every model
call (model, timing, errors) but **never your prompts or keys**. Look there first when something goes wrong.

## Troubleshooting

| Problem | Fix |
|---|---|
| "No models available" | add a key with `/keys`, then `/doctor` |
| slow answers | `/speed` (prefer fast models), or `/model` and pick a `flash` model; FreeCode moves on after 90 s without a first token, or 600 s in total |
| rate limited | it falls back automatically; add more providers' keys |
| `freecode` not found | open a **new** terminal after installing, or use `FreeCode.bat` |
| wrong command syntax on Windows | install Git for Windows (Git Bash), or set `"shell": "powershell"` |
| broken Unicode | use Windows Terminal |
| no pop-up notifications | turn off *Focus assist*, or set `scout_windows_notifications: false` |
