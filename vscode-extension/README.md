# FreeCode for VS Code

[FreeCode](https://github.com/hazemazizi/freecode-agent) — the coding agent that runs on free LLM APIs — in the
VS Code sidebar.

- **Chat** in the FreeCode view (activity bar), answers stream in as Markdown.
- **Tool steps** (reads, edits, commands) are collapsed one-liners; click to see the diff or output.
- **Permission buttons** — Yes / Always / No (with optional feedback) — instead of terminal prompts.
- **Model and task badges**: which free model answers and what kind of task FreeCode thinks it is.
- **Stop** a running turn (or press Esc in the input box).
- **View diff** opens VS Code's diff editor (before ↔ after) for one edit or for the whole last turn;
  **Undo** reverts the last turn's file changes (`/undo`).
- Slash commands work in the input box: `/model kimi`, `/mode plan`, `/usage`, `/help`, …

## Requirements

FreeCode itself (2.0 or newer — this extension starts `freecode serve --stdio` in your workspace folder), installed
with `install.bat` (Windows) or `install.sh`, with at least one provider key (`freecode setup`).

## Install the .vsix

1. Get `freecode-2.3.0.vsix`: download the **freecode-vsix** artifact of a green *tests* run on GitHub
   (Actions → tests → the run → Artifacts; it is a zip with the `.vsix` inside), or build it yourself:
   `cd vscode-extension && npm ci && npm run package`.
2. In VS Code: Extensions view → `⋯` menu → **Install from VSIX…** → pick the file.
   Or in a terminal: `code --install-extension freecode-2.3.0.vsix`.
3. Open a project folder and click the FreeCode icon in the activity bar.

If VS Code says it cannot start `freecode`, VS Code was probably opened before FreeCode was added to your PATH:
restart VS Code, or set **FreeCode: Path** (`freecode.path`) to the full path, e.g.
`C:\Users\you\freecode-agent\bin\freecode.cmd`.

## Settings

| Setting | Default | What |
|---|---|---|
| `freecode.path` | `freecode` | the `freecode` command or its full path |
| `freecode.args` | `[]` | extra arguments, e.g. `["--speed"]` or `["--model", "kimi"]` |
| `freecode.mode` | (FreeCode's config) | permission mode: `default`, `accept-edits`, `plan`, `yolo` |

Changing a setting restarts the server. **FreeCode: Show Server Log** shows its stderr.

## Development

```
npm ci
npm test          # TypeScript compile + protocol tests against a fake server (test/fake-server.js)
npm run package   # builds freecode-<version>.vsix
```

Press F5 in VS Code with this folder open to try it in an Extension Development Host. The protocol is documented
at the top of `src/freecode/server.py`.
