# 13 — Failure reports + self-tuning

**Goal:** FreeCode notices what goes wrong in real use and tunes its own instructions and settings.

## Part A — failure reports (local, private)
- Log structured events to `~/.freecode/events.jsonl`: crashes (traceback), tool errors, loops, gave-up turns,
  `/undo` right after a turn (user unhappy), fallback storms. No prompts or code content, only kinds + context.
- `freecode report`: groups the last 30 days into a top-10 list; `--issue` drafts GitHub issues
  (labelled `self-improve`) for the maintainer to review and post — feeds plan 12.

## Part B — self-tuning
- Prompt/settings variants live in `src/freecode/prompts/variants/` (e.g. stricter edit rules, plan-first, shorter
  system prompt). `freecode tune` runs the eval suite (plan 10) for the current config vs each variant
  (`--repeat 3`), and writes a comparison table.
- If a variant wins by a clear margin (≥ 5 points pass rate, no task category worse), it opens a PR switching
  the default — again for review.
- Per-model tweaks allowed (some models do better with the text tool protocol or lower temperature): stored in
  a `model_overrides` table, also proposed via PR.

## As built (1.6.0)
- `src/freecode/events.py` (log + `freecode report`), `src/freecode/variants.py` + `src/freecode/tune.py`
  (`freecode tune`). The variants live in `src/freecode/prompt_variants/` (not `prompts/variants/`: `prompts.py`
  is already a module), per-model tweaks in `src/freecode/data/model_overrides.json` + the `model_overrides`
  setting. `freecode --variant NAME` / `prompt_variant` setting; `evals/run.py --variant`.

## Tests
Event logging never crashes the app; report grouping; tuner comparison math on fake results.
