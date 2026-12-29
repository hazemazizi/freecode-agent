# FreeCode — notes for AI coding sessions

FreeCode is a terminal coding agent (Python 3.10+) that runs on free LLM APIs. This file is read by AI coding tools
(Claude Code and FreeCode itself). People: start with `CONTRIBUTING.md`.

## Read first
- `CONTRIBUTING.md` → rules for every change; `docs/guide/` → how it works; `docs/ROADMAP.md` → ideas.
- `CHANGELOG.md` → milestones and versions.

## Rules
- Every change: add a line to `CHANGELOG.md` under `## [Unreleased]`.
- Dependencies: Python standard library + `rich` + `prompt_toolkit` only.
- Line endings: LF in the repo; `.bat`, `.cmd` and `.ps1` files are CRLF (see `.gitattributes`).
- Windows-only behaviour (installer, notifications, `selftest.bat`) can only be checked on a real Windows PC:
  say so in the summary instead of guessing.

## Tests (run before every commit)
```
python tests/test_tools.py && python tests/test_routing.py && python tests/test_fixes.py && python tests/test_e2e.py
```
REPL changes: also `python tests/test_repl_pipe.py` and `python tests/test_interactive.py`.

## Code map (`src/freecode/`)
`cli.py` REPL and slash commands · `agent.py` agent loop, permissions, compaction · `router.py` model choice
and fallback · `providers.py` free providers and model discovery · `llm.py` streaming client · `ratings.py`,
`taskclass.py`, `routing.py` task-aware model choice · `modelstats.py` learning router ·
`autocheck.py` auto-check after edits · `scout.py` new-model scout and Windows notifications ·
`server.py` `freecode serve --stdio` (JSON lines, for the VS Code extension) · `tools/` file, search, shell and web tools · `mcp.py` · `ui.py` · `config.py` settings (`~/.freecode/`).
