# 06 — Repo map

**Goal:** give the model a compact outline of the project (files + their main functions/classes) so it finds
the right code in fewer steps and tokens (like Aider's repo map). Pure Python, no new dependencies.

## Design
- New `src/freecode/repomap.py`: list files with `git ls-files` (fallback: walk, using the same ignore rules as
  the glob/grep tools; skip binaries and files > 200 KB).
- Symbols by regex per language: Python `def`/`class`; JS/TS `function`, `class`, `export const`; Go `func`/`type`;
  Java/C#/Kotlin classes + methods; Rust `fn`/`struct`/`impl`; PHP functions/classes. Signatures on one line.
- Ranking: files mentioned in the prompt or `@attached` first, then recently modified, then the rest; trim to a
  token budget (setting `repo_map_tokens`, default 1500, `0` = off; estimate tokens as chars/4).
- Cache per file by mtime in memory; rebuild the map at the start of each turn (cheap).
- Inject into the system prompt under "Project map"; skip for empty folders and huge repos (> 5,000 files →
  top-level dirs + ranked files only).
- `/map` prints the current map.

## Tests
Fixture project with Python + JS files: symbols found, budget respected, `.venv`/`node_modules` ignored,
prompt-mentioned file ranked first.
