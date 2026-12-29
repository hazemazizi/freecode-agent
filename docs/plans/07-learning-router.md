# 07 — Learning router (remember which models fail)

**Goal:** FreeCode remembers how each model behaves on *your* work and stops picking models that keep failing,
on top of the benchmark ranking.

## Design
- New `src/freecode/modelstats.py`, data in `~/.freecode/model_stats.json` per model key: `ok`, `fail` counts by
  kind — `timeout`, `rate_limit` (not counted against quality), `bad_tool_call` (unparseable/invalid tool call),
  `edit_miss` (edit tool "text not found"), `empty` (no answer), `loop` (loop detector fired) — plus per-task
  `ok/fail` (task from taskclass). Counts decay (half-life 7 days).
- Record from `router.py` (call outcomes) and `agent.py` (tool-call and edit failures, loop detection).
- Reliability = ok / (ok + quality failures); only used after ≥ 8 calls. Penalty in ranking
  (`providers` auto order and `ratings.rank_models`): up to −150 points at 50% reliability, 0 above 90%.
- `/stats` shows a table: model · calls · reliability · top failure. `/stats reset` clears it.
- Routing card / `/why` mention it: "reliability on your tasks: 62% (often breaks tool calls)".

## Tests
Decay math, threshold, penalty curve, ranking changes with bad stats, file corruption → empty stats.
