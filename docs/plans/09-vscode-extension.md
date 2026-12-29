# 09 — VS Code extension (two parts)

**Goal:** FreeCode inside VS Code: chat in the sidebar, streaming answers, permission buttons, changes shown in
VS Code's diff view. Biggest CV/visibility feature. Build it in two sessions.

## 09a — `freecode serve --stdio` (Python) — done
Built in session 10: `src/freecode/server.py` (the protocol is documented at the top of the file),
`tests/test_serve.py`. Extra events beyond the list below: `model` (label for the badge), `reasoning_delta`,
`command_end` (ends a command, echoes its `id`). `prompt` and `command` may carry an `id`, echoed in
`turn_end` / `command_end`. Diffs come as `tool_end.display` (`{"kind":"diff","path","diff"}` or
`{"kind":"new","path","content"}`); `turn_end.summary.files_changed` lists the turn's files (relative paths) for
"View diff" / `/undo`.

- New `src/freecode/server.py`: JSON lines over stdin/stdout. In: `{"type":"prompt","text":...}`,
  `{"type":"permission","id":...,"answer":"yes|no|always"}`, `{"type":"cancel"}`, `{"type":"command","text":"/model kimi"}`.
  Out: `ready`, `text_delta`, `tool_start`, `tool_end` (with diff for edits), `permission_request`, `notice`,
  `turn_end` (summary), `error`.
- Reuse the agent through a UI adapter class (same interface as `ui.py`) that emits events instead of printing.
- Tests: drive `serve --stdio` against the mock LLM server: prompt → events → file edited; permission round trip.

## 09b — extension (`vscode-extension/`, TypeScript) — done
Built in session 11 (release 2.0.0): `src/protocol.ts` (client, no `vscode` import), `src/chatView.ts` (webview
provider, diffs, undo), `src/diffs.ts` (rebuilds the "before" text from the reported unified diffs),
`media/chat.js` + `chat.css` (the webview), tests in `src/test/` with `test/fake-server.js`; CI job
`vscode-extension` uploads the `.vsix` (artifact `freecode-vsix`). Extra protocol event: `task` (task badge).
Not yet: Marketplace publishing, a test inside a real VS Code (`@vscode/test-electron`).

- Spawns `freecode serve --stdio` in the workspace folder (setting: path to `freecode`).
- Sidebar webview: chat, streaming markdown, tool steps collapsed, permission buttons, model + task badge
  (routing card), stop button.
- Edits: "View diff" opens `vscode.diff` (before/after); `/undo` button.
- Package as `.vsix` with `vsce` (install from file); Marketplace later.
- Tests: TypeScript compile + a protocol test with a fake server.
