# Integrations

## VS Code extension

The extension in `vscode-extension/` puts FreeCode in the VS Code sidebar:

- streaming chat
- collapsed tool steps; click one to see its diff or output
- **Yes / Always / No** permission buttons, with optional feedback
- model and task badges
- a **Stop** button (or Esc in the input box)
- **View diff** in VS Code's diff editor, for one edit or for the whole last turn
- **Undo**, and slash commands in the input box

**Install.** FreeCode itself must be installed first. Then get the `.vsix`: either the **freecode-vsix**
artifact of a green *tests* run, or `cd vscode-extension && npm ci && npm run package`. In VS Code, go to
Extensions → `⋯` → **Install from VSIX…**.

| Setting | Default | Meaning |
|---|---|---|
| `freecode.path` | `freecode` | the command, or its full path (for example `…\freecode-agent\bin\freecode.cmd`) |
| `freecode.args` | `[]` | extra arguments, for example `["--speed"]` |
| `freecode.mode` | from FreeCode's config | permission mode |

Changing a setting restarts the server. **FreeCode: Show Server Log** shows the server's stderr.

### How it works: `freecode serve --stdio`

The extension starts `freecode serve --stdio` in the workspace folder. `server.py` then talks **one JSON object
per line** over stdin and stdout (UTF-8, ASCII-escaped). Nothing else is written to stdout: stray prints go to
stderr as notices.

**Messages to FreeCode:**

```json
{"type": "prompt", "text": "add a dark mode", "id": "t1"}
{"type": "permission", "id": "p1", "answer": "yes|no|always", "feedback": "optional, with no"}
{"type": "cancel"}
{"type": "command", "text": "/model kimi", "id": "c1"}
```

**Messages from FreeCode:**

| Event | Fields |
|---|---|
| `ready` | `version, cwd, model, mode` |
| `model` | `label` (the model that is answering now) |
| `task` | `task, label, confidence` (the task badge) |
| `text_delta`, `reasoning_delta` | `text` |
| `tool_start` | `tool, title` |
| `tool_end` | `tool, summary, error, display?` (`display` is a diff, a new file, or todos) |
| `permission_request` | `id, kind, title, preview, dangerous, outside, always_label` |
| `notice` | `level` (`info`, `warning`, `success`, `check_ok`, `check_fail`), `text` |
| `error` | `text` |
| `turn_end` | `id, summary: {seconds, files_changed, model, requests, prompt_tokens, completion_tokens}` |
| `command_end` | `id, command, exit` |

**Rules:**

- One turn runs at a time, in a worker thread. A `prompt` or `command` sent while a turn runs gets `busy`.
- `cancel` stops the turn, like Ctrl+C.
- Permission prompts wait for the matching `permission` message.
- The server runs **headless**: no setup wizard, no health check, no scout, no update check, no routing card
  (the `task` event replaces it). Only the global MCP servers are started.
- Closing stdin, or `/exit`, cancels the running turn, saves the conversation and exits.

The protocol is tested in `tests/test_serve.py` and in the extension's own tests against a fake server.

## GitHub from the chat

**Plain words work.** Ask *"push this and open a pull request"*, *"is CI green on #12?"* or *"merge #12"*. The
built-in `github` skill loads and makes the model follow these rules:

- branches named `feature/…` or `fix/…`
- tests before opening a pull request
- a *what / why / how tested* description, or your PR template
- squash merges

Merges, force-pushes and pushes to `main` always ask (see [Safety](safety.md#github-safety)).

**`/pr [title]`** (`github.py`) works like this:

1. It needs the GitHub CLI (`gh`). It refuses on `main` or `master`.
2. It reads `git log <base>..HEAD` and `git diff --stat <base>...HEAD`. The base branch is the remote's default
   branch, else `main` or `master`.
3. It warns about uncommitted changes, which are not part of the pull request.
4. It asks, then runs `git push -u origin <branch>`.
5. A model writes a title (at most 70 characters) and a description from the commits and the diff stat. It
   follows the repository's pull request template if one exists (`.github/pull_request_template.md` and the
   usual places). If the model fails, a plain description is built from the commit list.
6. It runs `gh pr create` and prints the URL. Your own `title` argument wins over the model's.

**`/prs`** lists open pull requests with their CI result (passing, failing, pending) and review decision.

**Set-up:** `winget install GitHub.cli` (or `brew install gh`), then `gh auth login` once. The login stays in
`gh`.

**Or the GitHub MCP server**, for more tools (issues, reviews, Actions). Put this in `~/.freecode/mcp.json`:

```json
{"mcpServers": {"github": {"command": "docker", "args": ["run", "-i", "--rm", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN",
  "ghcr.io/github/github-mcp-server"], "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "github_pat_..."}}}}
```

Use a fine-grained token limited to your repositories, with these permissions:

- *Contents*, *Pull requests* and *Issues*: read and write
- *Actions*: read only

## GitHub Action

`action.yml` makes FreeCode a GitHub Action:

- label an issue `freecode`, or comment `/freecode <task>`, and it opens a pull request with the fix
- comment `/freecode review` on a pull request, and it posts a review

Under the hood:

1. `python -m freecode.ghaction prepare` turns the event into a task. It only allows **owners, members and
   collaborators**, and clips the issue text to 8,000 characters.
2. The text is passed in files, never pasted into a shell command.
3. FreeCode runs in `-p` mode with `--answer-file`, and with web tools off.
4. The PR body or review comment is built from the answer.

Set-up, inputs, outputs and the safety model: [GitHub Action](../github-action.md).

## Self-improvement

Every night, the `self-improve` workflow lets FreeCode work on **itself** (`selfimprove.py`):

1. It picks **one** small item: an issue labelled `self-improve`, a failure report, or the next item in the
   roadmap queue.
2. It checks that enough free quota is left.
3. It implements the item in a separate git worktree.
4. It proves the change with guardrails: no changes to `.github/`, `evals/` or the loop itself, and at most 300
   changed lines. The unit tests must pass, and the score of a 10-task eval subset, run before and after, must
   not drop.
5. It then opens a pull request. **It never merges.** An issue that fails 2 nights in a row is left for a human.

Reference: [Self-improvement loop](../self-improve.md). Step-by-step guide:
[Make it improve itself](../HOW-TO-SELF-IMPROVE.md).

## Failure reports

FreeCode logs what goes wrong in real use to `~/.freecode/events.jsonl` (`events.py`, setting `events_log`). It
logs **only kinds and short scrubbed context, never prompts, answers or code**.

| Kind | When |
|---|---|
| `crash` | an exception; the type and the FreeCode line it came from |
| `tool_error` | a tool failed; the tool and a one-line error signature with paths and numbers scrubbed |
| `loop` | the same tool call 3 times in a row |
| `gave_up` | a turn ended unfinished: `max_steps`, `empty_response`, `check_still_failing`, `no_model`, `model_error` |
| `undo` | `/undo` right after a turn (you did not like it) |
| `fallback_storm` | 3 or more model switches for one request |

The log is capped at about 2 MB; the oldest half is dropped.

```
freecode report                 # top 10 problems of the last 30 days, grouped by signature
freecode report --days 7 --top 5
freecode report --issue         # also draft GitHub issues (label self-improve) in ~/.freecode/reports/
```

The drafts are for **you** to read and post. Once posted, the nightly loop can pick them up.

## Updates

**`freecode update`** (or `/update`) is in `updater.py`. It works differently for the two kinds of install.

**Git-clone installs** (`install.bat` / `install.sh`):

1. Refuse if you changed tracked files.
2. Fetch, and show the new CHANGELOG entries. Ask.
3. **Fast-forward only.**
4. Reinstall the requirements in `.venv`.
5. Run a quick self-check (`tests/test_tools.py`). If it fails, **go back to the old version**
   (`git reset --keep`).

It uses your own git credentials.

**pip / pipx installs:** it asks, then runs `pipx upgrade freecode-agent` or
`pip install --upgrade freecode-agent`.

At start-up, at most once a day (`update_check`), FreeCode checks GitHub or PyPI in the background and says
*"FreeCode 2.x.y is available - /update"*.
