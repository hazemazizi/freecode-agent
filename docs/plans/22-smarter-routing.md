# 22 — Smarter model choice (next steps after the routing benchmark)

**Goal:** pick the right free model for a prompt more often, measured — not guessed. Follows the routing work in
PR "Better model choice per task" (benchmark, mixed tasks, aliases), where keyword rules reached ~77% on unseen
prompts and 5 of 7 misses had low confidence.

## Design (one step at a time, each measured with `python tests/test_routing_bench.py -v`)
1. **Small-model fallback for unsure prompts:** only when the keyword guess has confidence < 0.6, ask the
   fastest usable free model "Which one category fits this request: coding, webdev, writing, math, data, general?
   Answer with one word." (≤ 20 output tokens, 5 s limit, no tools). Cache answers per prompt hash in
   `~/.freecode/route_cache.json`. On any error, keep the keyword guess. Setting `routing_classifier`:
   `"keywords"` | `"auto"` (default) | `"model"`. Measure on a fresh held-out set (never tune on it).
2. **Eval results in the ranking:** read the newest `evals/results/*.json` per model (`freecode eval --model …`)
   and blend the pass rate with the LMArena score (e.g. 30% eval, 70% arena when a model has ≥ 10 eval runs),
   so agent ability counts, not only chat votes. `/rank` shows both.
3. **Learn from good outcomes, not only failures:** a turn counts as good when the user doesn't `/undo` or
   `/rollback` it, doesn't correct it in the next message (lessons' `is_correction`), and the auto-check passes;
   bad otherwise. Store per model and task in `model_stats.json` and use it in `modelstats.reliability`.
4. **Benchmark hygiene:** keep a separate held-out file (`tests/data/routing_heldout.json`) that is only measured,
   never tuned on; report both numbers in CI output.

## Tests
Fallback is called only below the confidence threshold and its answer is cached; a failing model call keeps the
keyword guess; eval blending changes the order only with enough runs; outcome tracking counts undo / correction /
check results; held-out accuracy is printed (no floor at first).
