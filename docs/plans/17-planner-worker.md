# 17 — Planner + worker

**Goal:** a strong model plans, a fast model does the work — quicker turns and less use of the strong model's
small free quota, ideally with equal or better results.

## Design
- Setting `planner_worker`: `"off"` | `"auto"` (default once proven) | `"on"`; `/team on|off|auto` to switch.
- `auto` uses it when the task is big: classifier task coding/webdev/data **and** (prompt > 400 chars, or
  mentions ≥ 3 files, or the repo map shows a multi-file change), or the user types `/plan-do <task>`.
- Planner = best model for the task (ratings + learning-router reliability); runs read-only (plan mode tools),
  outputs a numbered plan with files and acceptance checks.
- Both choices skip models that are dead, retired, cooling down, out of daily quota or "no longer free"
  (states added in 2.0.1), and respect `max_response_seconds`.
- Worker = fastest reliable model with spare quota (learning-router stats, quota tracker); gets the plan +
  repo map and executes step by step with full tools; auto-check (plan 05) runs as usual.
- At the end the planner reviews the diff once (`planner_review`, default on): "OK" or a short list of fixes the
  worker then applies (max 1 round).
- UI: routing card shows both: `plan: kimi-k3 · work: gemini-3.8-flash`. Summary line shows requests per model.
- Decide the default with the eval suite (plan 10): `freecode eval --compare` with `planner_worker` off vs on;
  keep `auto` as default only if the pass rate is not lower.

## Tests
Mock server with two models: planner gets read-only tools, worker gets the plan, review round, fallback when
the planner model is unavailable (single-model mode).
