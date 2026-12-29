# 04 — Warn about "stealth" models

**Goal:** OpenRouter sometimes offers unreleased "stealth" models for free (e.g. `stealth/space-bunny-alpha`,
seen by the scout on 2026-09-27). The provider logs prompts and answers of these models, so FreeCode should say
so before you send your code to one.

## Step 1 — detect (scout.py)
In `src/freecode/scout.py`:
- add `is_stealth(model_id: str, description: str) -> bool`: True if the id starts with `stealth/`, or starts with
  `openrouter/` (except `openrouter/free` and `openrouter/auto`), or the description contains "cloaked" or
  "logged" (ignore case).
- in `fetch_openrouter()`, add `"description": m.get("description") or ""` and
  `"stealth": is_stealth(mid, m.get("description") or "")` to each model dict.
Test in `tests/test_routing.py`: `is_stealth("stealth/space-bunny-alpha", "")` is True,
`is_stealth("openrouter/free", "")` is False, a description with "prompts are logged" is True.

## Step 2 — show it
- `src/freecode/routing.py`, `print_scout_report`: in the "Free models released in the last 30 days" table,
  add `  ⚠ prompts logged` after the model id when `m.get("stealth")`.
- `src/freecode/scout.py`: add `note: str = ""` to the `Finding` dataclass; where findings are created for
  OpenRouter models in `Scout.run`, set `note="stealth model: prompts may be logged by the provider"` for
  stealth ones; make `Finding.message()` add the note at the end.
Test: in `test_scout_diff`, add a stealth model to the fake OpenRouter list and check its finding's message
contains "logged". Run `python tests/test_routing.py`.

## Step 3 — docs
README scout section: one sentence about the warning. CHANGELOG under `## [Unreleased]`.

**All tests:** `test_tools.py`, `test_routing.py`, `test_e2e.py`.
