# Tools

Tools are how the model acts: it reads, searches, edits, runs commands and browses. Every tool has a JSON
schema the model sees, a **category** that decides whether FreeCode asks first, and a one-line title that is
shown on screen (`● Edit(src/app.py)`). The code is in `src/freecode/tools/`.

| Tool | Category | Asks first? (in `accept-edits` mode) |
|---|---|---|
| `read_file`, `list_dir`, `glob`, `grep` | read | never |
| `web_fetch`, `web_search` | web | never |
| `todo_write`, `use_skill`, `delegate` | meta | never |
| `shell_output`, `shell_kill` | read | never |
| `write_file`, `edit_file`, `multi_edit` | edit | only outside the project folder |
| `shell` | shell | yes, unless the command was allowed for the session |
| MCP tools | mcp (or read, when the server marks the tool read-only) | yes, unless allowed for the session |

[Safety](safety.md) has the full permission rules for each mode.

## Files

### `read_file(path, offset?, limit?)`

Reads a text file. It returns lines with their line numbers in front, like `    12\tdef main():`. The model is
told that the number is not part of the file.

- By default it reads 2,000 lines. Use `offset` and `limit` to read more; a footer says
  *showing lines 1-2000 of 5400*.
- A line longer than 2,000 characters is cut, with `... [line truncated]`.
- A binary file (a NUL byte in the first 8 KB) is refused.
- Text is decoded as UTF-8, UTF-16 with a BOM, or else cp1252. FreeCode remembers the encoding, the line endings
  (CRLF or LF) and the BOM, so a later write keeps them the same.
- Reading a folder lists it instead.
- The file is marked as **known**, which allows it to be overwritten later.

### `write_file(path, content)`

Creates a file, or overwrites one completely. Parent folders are created.

- **Safety rule:** an existing file can only be overwritten if it was read in this session (with `read_file`,
  by an `@mention`, or by an earlier write). Otherwise the model gets *read it first*. Free models often rewrite
  files they have never seen; this rule stops content from being lost that way.
- The write is atomic: FreeCode writes `<name>.freecode-tmp` and then renames it. The original is recorded for
  `/undo` first.
- The permission prompt and the result show the first 40 lines of a new file, or a diff for an existing one.

### `edit_file(path, old_string, new_string, replace_all?)`

Replaces exact text. `old_string` must appear exactly once, unless `replace_all` is true. Free models often get
whitespace slightly wrong, so the matching is forgiving, step by step:

1. An exact match.
2. More than one match: an error asks for more surrounding lines, or `replace_all`.
3. No match: the same text with the `   12\t` line-number prefixes removed (the model copied them from
   `read_file`).
4. Whole lines matched while ignoring **trailing whitespace**.
5. Whole lines matched while ignoring **indentation**. The new text is re-indented to the file's indentation.
6. Still nothing: the error shows the **closest matching region** of the file with line numbers, so the model
   can retry correctly.

Line endings are normalized, so CRLF files can be edited with LF text. An empty `old_string` on a missing or
empty file creates it. When a fuzzy match is used, the result says so
(`(matched after normalizing indentation)`).

### `multi_edit(path, edits[])`

Several `old_string` → `new_string` edits to **one** file. They are applied in order, each to the result of the
previous one. It is all or nothing: if edit #3 fails, no edit is applied, and the error names edit #3.

### `list_dir(path?, depth?)`

A tree of folders first, then files, `depth` 1–5 (default 2), at most 400 entries. Heavy folders are named but
not opened: `node_modules`, `.git`, virtual environments, `dist`, `build`, caches and others. Files over 50 KB
show their size.

## Search

### `glob(pattern, path?)`

Finds files by name: `**/*.py`, `src/**/*.{ts,tsx}`, `*.json`.

- A pattern without `/` matches file names anywhere in the tree.
- Results are newest first, at most 250 shown and 5,000 scanned.
- Hidden folders are skipped unless the pattern names one (for example `.github/**`).
- Matching ignores case on Windows.

### `grep(pattern, path?, glob?, output_mode?, case_insensitive?, context?, head_limit?)`

Searches file contents with a regular expression.

- `output_mode` is `files_with_matches` (the default), `content` (with line numbers, and up to 10 lines of
  `context`) or `count`.
- At most `head_limit` lines are shown (200 by default).
- It uses **ripgrep** (`rg`) when installed, and pure Python otherwise. Both skip the same heavy folders.
- An invalid regex returns the regex error.

## Shell

### `shell(command, timeout?, background?, description?)`

Runs a command in the project folder. Each call starts a fresh shell, so `cd` does not carry over to the next
call.

**Which shell** (`shell` setting, default `auto`):

- Linux and macOS: bash.
- Windows: Git Bash if Git for Windows is installed, because models know bash best. Otherwise PowerShell
  (`pwsh` before Windows PowerShell 5.1), or `cmd`.
- You can also give a path to a shell.

The system prompt tells the model which shell it has and its syntax (for example *chain commands with `;`, not
`&&`* in PowerShell 5.1). PowerShell commands are sent base64-encoded (`-EncodedCommand`) with UTF-8 output, so
quoting never breaks.

**Environment.** These settings make tools behave without a terminal and without prompts:

- `PYTHONIOENCODING=utf-8`, `PYTHONUNBUFFERED=1`
- `GIT_TERMINAL_PROMPT=0`, `GIT_PAGER=cat`, `PAGER=cat`
- `NO_COLOR=1`, `FORCE_COLOR=0`
- `npm_config_yes=true`, `PIP_DISABLE_PIP_VERSION_CHECK=1`
- stdin is closed, so a command that waits for keyboard input fails at once instead of hanging

**Foreground runs:**

- Output streams live on screen.
- ANSI colors are removed, and `\r` progress bars are collapsed to their final state.
- At most 2 MB is kept, and the model sees at most 30,000 characters (the middle is cut).
- The result is `Exit code: N` followed by the output. A non-zero exit code counts as a tool error.
- The timeout is 180 s by default (`shell_timeout`). A call can ask for up to 900 s.
- On timeout, Ctrl+C or Stop, the whole process tree is killed (`taskkill /T` on Windows, the process group
  elsewhere). The model is told to use `background=true` for servers, or a longer timeout.

**Background runs** (`background=true`) are for dev servers, watchers and long jobs:

- The command starts detached, and its output goes to `~/.freecode/tmp/bg<N>_<time>.log`.
- The first 4 seconds of output are returned with an id such as `bg1`.
- Background processes are killed when FreeCode exits. `/bg` lists them, and `/bg kill bg1` stops one.

### `shell_output(id, wait_seconds?)` · `shell_kill(id)`

`shell_output` returns the **new** output of a background process since the last read, and whether it is still
running. It can wait up to 60 s for more output. `shell_kill` stops the process and its children.

## Web

Both web tools are on by default. Turn them off with `web_tools: false` or `--no-web`; the GitHub Action does.

### `web_fetch(url, max_chars?)`

Downloads a URL; `https://` is added when missing.

- HTML is turned into readable text: the title on top, headings, list items, code and `pre` blocks kept, and
  scripts, styles, SVG and iframes removed.
- JSON is pretty-printed.
- Other content is returned as it is.
- Up to `max_chars` characters are returned (default 20,000, range 1,000–100,000).

### `web_search(query, max_results?)`

Searches DuckDuckGo with no key: the HTML endpoint first, then the lite endpoint as a fallback. It returns
titles, URLs (unwrapped from DuckDuckGo's redirect links) and snippets, 8 by default and at most 20.

## Planning and delegation

### `todo_write(todos[])`

The model's task list for the current request. Each item is `{content, status}`, and the model sends the full
list every time.

- `status` is `pending`, `in_progress` or `completed`. Loose spellings such as *done*, *doing* or *in progress*
  are accepted.
- The list is shown on screen, saved with the session, and shown again by `/todos`.
- Unfinished items drive the "keep going" nudge (see [How a turn works](agent-loop.md#6-when-the-model-stops-calling-tools)).

### `use_skill(name)`

Loads a skill's full instructions into the system prompt. See [Skills](memory-and-skills.md#skills).

### `delegate(description, prompt)`

Starts a read-only research sub-agent with a fresh context, and returns its report. See
[Sub-agents](agent-loop.md#sub-agents-delegate).

## MCP tools

FreeCode is a client of the **Model Context Protocol** over stdio. It uses the same configuration format as
Claude Desktop and Claude Code, so existing server set-ups can be copied as they are:

```json
{"mcpServers": {
  "playwright": {"command": "npx", "args": ["@playwright/mcp@latest"]},
  "db": {"command": "uvx", "args": ["mcp-server-sqlite", "--db-path", "app.db"], "env": {}}
}}
```

| File | When it starts |
|---|---|
| `~/.freecode/mcp.json` | automatically, for every project |
| `<project>/.mcp.json` or `<project>/.freecode/mcp.json` | only after you say yes at start-up (*"This project defines MCP servers… They run commands on your computer. Start them?"*) |

A server with `"disabled": true` is skipped. A top-level `"servers"` key is accepted as well as `"mcpServers"`.

**How it works:**

1. Each server is started in a background thread (`command` + `args`, with `env` added to your environment, in
   `cwd` or the project folder). Its stderr goes to `~/.freecode/tmp/mcp_<name>.log`. Only stdio servers are
   supported; a server with only a `url` is marked unsupported.
2. FreeCode runs the MCP handshake (protocol version `2025-06-18`) and reads `tools/list`.
3. Every server tool becomes a FreeCode tool named `mcp__<server>__<tool>`, cut to 64 characters, with the
   server's description and a cleaned-up input schema.
4. Tools the server marks `readOnlyHint` count as **read** tools and never ask. Every other tool asks first,
   unless you chose *always* for it this session, or you are in yolo mode.
5. Calls time out after 300 s.
6. FreeCode answers the server's own requests: `ping`, and `roots/list` with the project folder. Anything else
   is politely refused.

`/mcp` shows every server, its origin (global or project), its status and its tools. `/mcp restart` restarts
them. Servers are stopped when FreeCode exits.

Example: a GitHub MCP server, with the token kept away from cloud models, is set up in
[Integrations](integrations.md#github-from-the-chat).

## Writing a new built-in tool

Subclass `Tool` in `src/freecode/tools/`, then register it in `tools/__init__.py:build_tools`. You need:

- `name` and `description`
- `parameters` (a JSON schema)
- `category`: `read`, `edit`, `shell`, `web` or `meta`
- `title(args)`: the one line shown on screen
- `run(args, ctx)`, which returns a `ToolResult(output, is_error, summary, display)`

For edit tools, also write `preview` (shown in the permission prompt) and `touches_outside`. Raise `ToolError`
for expected failures: the message goes to the model, which can then correct itself. Write files through
`write_text_file` so `/undo` and the encoding rules work. A tool that should be available to sub-agents must be
added to `READ_ONLY_NAMES`. Tests live in `tests/test_tools.py`.
