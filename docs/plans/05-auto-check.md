# 05 — Auto-check after edits (verify loop)

**Goal:** when a turn changed files, FreeCode runs the project's check (tests / type-check / build) before it
calls the job done, and feeds failures back to the model to fix. Fewer "done!" answers that don't work.

## Design
- Setting `auto_check`: `"auto"` (default) | `"off"` | a command string. `/check on|off|<command>` changes it.
- Which command, in this order: a `check:` line in `FREECODE.md`; else detect: `pyproject.toml`/`pytest.ini`/`tests/`
  → `python -m pytest -q -x`; `package.json` with a `test` script → `npm test --silent`; `tsconfig.json` →
  `npx tsc --noEmit`; `Cargo.toml` → `cargo check`; `go.mod` → `go build ./...`; nothing found → skip.
- When: the model gives its final answer (no tool calls) **and** files changed this turn (checkpoint stack).
  Run with the shell tool rules (timeout 120 s, output tail 60 lines). Not in plan mode.
- Fail → add a message "Automatic check `<cmd>` failed:\n<tail>\nFix it." and continue the loop. At most 2
  extra rounds, then report the failure honestly to the user.
- Permissions: in `default` mode ask once per session ("Run `<cmd>` after edits? [y/n/always]").
- UI: one line `✓ check passed (pytest, 4.2s)` or `✗ check failed - fixing (1/2)`.

## Tests
Mock server scenario: model edits a file → check fails → model fixes → check passes. Detection unit tests on
temp folders. Settings/README/CHANGELOG updated.
