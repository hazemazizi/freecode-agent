# Commands reference

## The `freecode` command

```
freecode [prompt ...] [options]          # the interactive chat (REPL)
freecode -p "prompt" [options]           # one task, then exit
freecode <sub-command> [options]
```

### Options for the chat and `-p`

| Option | Meaning |
|---|---|
| `prompt ...` | first message (the chat starts with it); with `-p`, the task. `-p` with no prompt reads stdin |
| `-p`, `--print` | non-interactive: run the prompt, print the answer, exit (exit code 0 when the model answered) |
| `-c`, `--continue` | continue the last conversation in this folder |
| `-r`, `--resume` | choose an earlier conversation of this folder to resume |
| `-m`, `--model M` | use this model: `nvidia:moonshotai/kimi-k3`, or a part of its name such as `kimi` |
| `--mode MODE` | permission mode: `default`, `accept-edits`, `yolo`, `plan` |
| `--yolo` | never ask for permission, except for dangerous commands |
| `--speed` | prefer fast models over the strongest ones (same as `/speed`) |
| `--cwd DIR` | project folder (default: the current folder) |
| `--pick-project` | choose or create a project folder first (used by the Desktop icon) |
| `--max-steps N` | stop a turn after N model calls (`max_steps_per_turn`, default 80) |
| `--stats-json PATH` | with `-p`: write requests, tokens and the model used to PATH (used by the eval runner) |
| `--answer-file PATH` | with `-p`: write only the final answer, without tool output (used by the GitHub Action) |
| `--no-web` | turn off the `web_fetch` / `web_search` tools for this run |
| `--variant NAME` | use a prompt/settings variant from `src/freecode/prompt_variants/` |
| `-v`, `--version` | print the version |

In `-p` mode nobody can answer a permission prompt, so anything that would ask is **denied**. Add
`--mode accept-edits` to allow edits, or `--yolo` to allow edits and commands.

### Sub-commands

| Sub-command | What it does |
|---|---|
| `freecode setup` (or `keys`) | add, change or remove free API keys; each key is checked before it is saved |
| `freecode doctor` | discover every provider's models, then test each provider's best model (chat, tool calling, latency) |
| `freecode models` | list up to 100 usable free models with their score and context size, plus each provider's status |
| `freecode scout` | run the model scout now and print the report (see [Task routing and the scout](routing-and-scout.md#the-model-scout)) |
| `freecode eval [...]` | run the eval suite (from a source checkout): `--task`, `--model`, `--repeat N`, `--label`, `--variant`, `--timeout`, `--max-steps`, `--compare A.json B.json [--fail-on-drop]`, `--verify`, `--list`, `--keep` |
| `freecode tune [...]` | compare prompt variants on the eval suite: `--variant` (repeatable), `--model`, `--task`, `--repeat` (default 3), `--propose [--dry-run]`, `--list` |
| `freecode report [...]` | failure report of the last 30 days: `--days`, `--top`, `--issue` (draft GitHub issues), `--out DIR` |
| `freecode update` | update FreeCode (git-clone or pip/pipx install), with a self-check and rollback |
| `freecode serve --stdio` | run the agent behind a JSON-lines protocol (for the VS Code extension); takes `--cwd`, `-m`, `--mode`, `--yolo`, `--speed`, `--max-steps`, `--no-web`, `--variant` |

`python -m freecode.selfimprove run` and `python -m freecode.ghaction ...` are run by GitHub workflows, not by
hand. See [Integrations](integrations.md).

## Typing in the chat

| Input | What happens |
|---|---|
| plain text | a request to the agent |
| `@path/file` | the file's text is attached to your message as `<file path="...">` (up to 80,000 characters). The file then counts as *read*, so the model may overwrite it. Tab completes paths. Use quotes for paths with spaces: `@"my file.txt"` |
| `@folder/` | a two-level listing of the folder is attached |
| `@image.png`, or a dragged-in path ending in `.png .jpg .jpeg .gif .webp .bmp` | the image is attached; that turn uses a vision-capable model |
| `!command` | runs the command yourself (600 s limit) and shows the output; a note about it goes to the model with your next message |
| `#note` | appends `- note` to the project's `FREECODE.md` (loaded in every future session) |
| `/command` | a slash command (below); `//text` is sent as normal text |
| Esc, Enter / Ctrl+J | new line |
| Shift+Tab | next permission mode |
| Ctrl+C | stop the agent; twice within 2 s at the prompt quits |

## Slash commands

### Working on code

These send a ready-made prompt to the agent. Text after the command is added to the prompt.

| Command | Prompt it sends |
|---|---|
| `/run [notes]` | work out how to run the project, install dependencies, start it (servers in the background), check it really works, fix errors, say how to open it |
| `/test [notes]` | find and run the tests, fix failures (the code, not the tests); add a small test suite when there is none |
| `/fix <problem>` | find the root cause, fix it, verify the fix |
| `/review [focus]` | review the uncommitted changes like a senior engineer, grouped by severity, without changing files |
| `/commit [notes]` | look at `git status` / `git diff`, `git init` if needed, stage the relevant files (never secrets) and commit with a good message. It never pushes |
| `/explain [focus]` | explain what the project does, its architecture, main parts, data flow and key files |
| `/init` | analyze the project and write or update `FREECODE.md` (stack, exact commands, structure, conventions; about 80 lines) |

### Model choice

| Command | What it does |
|---|---|
| `/model` | list the top 20 models (best first) and pick by number or name; saved as your default |
| `/model <name>` | pin a model: `/model kimi`, `/model nvidia:qwen/qwen3-coder-480b-a35b-instruct`. A name with no exact match is matched as the end of the id, then as part of the id |
| `/model auto` | back to automatic choice |
| `/models [filter]` | every usable free model (filtered by part of `provider:id`), each provider's status, and today's quota use |
| `/bench [n]` | test the top n models (default 8) right now: does it answer, how fast, does tool calling work. Failed models are skipped for 10 minutes; you can pick one |
| `/speed` | switch between "prefer fast models" and "best quality" |
| `/refresh` | forget failures and cooldowns, then discover models again |
| `/rank [task]` | table of your models for a task (`coding`, `webdev`/`web`/`ui`, `writing`/`docs`, `math`, `data`, `general`, `vision`) |
| `/why` | why the last prompt got its model: the guessed task, confidence, matched keywords, ratings, eval and reliability |
| `/route suggest\|auto\|off` | per-task switching: ask first, switch by itself, or never |
| `/scout` | new free models, the best free model per task with your keys, and which keys would unlock better ones |
| `/stats [reset]` | the learning router's record: calls, reliability, most common failure and turns kept, per model |
| `/team [off\|auto\|on]` | planner + worker mode, and which pair it would pick now |
| `/plan-do <task>` | run one task with planner + worker |

### Safety and undo

| Command | What it does |
|---|---|
| `/mode [name]` | set the permission mode (`default`, `accept-edits`, `yolo`, `plan`; aliases `ask`, `edits`, `bypass`); no argument cycles |
| `/undo` | revert the files changed in the last turn that changed files (repeat to go further back) |
| `/checkpoints` | the hidden git checkpoints (number, age, prompt, files) |
| `/rollback <n> [file]` | restore all files, or one file, to how they were before turn *n*. The current state is saved first |
| `/secrets` | the secrets hidden from cloud models this session: kind, placeholder and where each came from (never the value) |
| `/check [on\|off\|<command>]` | auto-check after edits: show it, turn it on or off, or set the command |

### Memory and knowledge

| Command | What it does |
|---|---|
| `/lessons` | the lessons learned (project and personal) |
| `/lessons add [--personal] <text>` · `edit <n> <text>` · `rm <n>` | manage lessons by hand |
| `/map [text]` | the project map the model sees (files and their main functions and classes); files named in *text* are ranked first |
| `/skills` | installed skills (● = loaded now) |
| `/skills new <name> [--user]` | create a skill skeleton in `.freecode/skills/` (or `~/.freecode/skills/` with `--user`) |
| `/skill <name>` | load a skill for this conversation |

### Conversation

| Command | What it does |
|---|---|
| `/compact [focus]` | summarize the conversation to free context; optional instructions for the summary |
| `/clear` | start a new conversation (the old one is saved; loaded skills and error counts are reset) |
| `/resume [n]` | resume an earlier conversation of this folder |
| `/todos` | show the agent's task list |
| `/usage` (`/cost`) | requests and tokens this session, what that would cost on a paid model, totals since the first run, context in use |
| `/thinking` | show or hide the model's reasoning while it streams |

### GitHub

| Command | What it does |
|---|---|
| `/pr [title]` | push the current branch (asks first; refused on `main`/`master`) and open a pull request; the model writes the title and description from the commits and diff stat, or uses your PR template |
| `/prs` | open pull requests with their CI and review state |

### Environment

| Command | What it does |
|---|---|
| `/keys` | add or change API keys, then discover models again |
| `/doctor` | test the providers |
| `/mcp [restart]` | MCP servers, their status and tools; `restart` starts them again |
| `/bg` · `/bg kill <id>` | list background processes (dev servers), or stop one |
| `/cd <folder>` | change the project folder |
| `/config` | where settings, keys, the log and data are, plus the main settings |
| `/update` | update FreeCode |
| `/help` | help, plus your custom commands |
| `/exit` (`/quit`, `/q`) | quit (the conversation is saved) |

## Custom slash commands

Put a Markdown file in `.freecode/commands/` (this project) or `~/.freecode/commands/` (all projects). The file
name becomes the command: `deploy-check.md` becomes `/deploy-check`. The file's text is sent as the prompt.
`$ARGUMENTS` is replaced by what you type after the command. Without `$ARGUMENTS`, your text is added at the
end.

A custom command with the same name as a built-in prompt (`/review`, `/test`, …) replaces it.

```markdown
<!-- .freecode/commands/endpoint.md -->
Add a new REST endpoint: $ARGUMENTS
Follow the patterns in src/routes/, add input validation and a test in tests/routes/, then run the tests.
```

`/endpoint POST /orders creates an order` sends that prompt with the text filled in.
