# 11 — Lessons memory

**Goal:** FreeCode learns from corrections and repeated failures, and doesn't make the same mistake twice.

## Design
- Two places: project lessons in `FREECODE.md` under `## Lessons` (shared with the repo), personal lessons in
  `~/.freecode/lessons.md` (all projects).
- Sources: (1) the user corrects it ("no, use X", "don't…", "always…") → detected by a cheap keyword check, then
  the model writes a one-line lesson; (2) the same tool error twice in a session (e.g. wrong test command,
  edit misses) → lesson; (3) `#note` (already exists) stays the manual way.
- Before saving, show `💡 Remember: "<lesson>"? [y/n/edit]` (in yolo mode save automatically, show it).
- Keep it short: max ~30 lessons per file; when full, the model merges duplicates; `/lessons` lists/edits them.
- Lessons go into the system prompt (they are already part of FREECODE.md loading for project ones).

## Tests
Correction detection samples, dedupe/limit, prompt includes lessons, yolo auto-save.
