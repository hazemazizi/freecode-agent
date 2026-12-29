# 02 — "Money saved" counter

**Goal:** show what the tokens used would have cost on a paid model: per turn, per session (`/usage`) and in
total across sessions. Good for demos: "FreeCode saved me $12 this week".

## Step 1 — setting
In `src/freecode/config.py`, add to the defaults dict (next to `"routing"`):
```python
"paid_price_per_million": {"input": 3.0, "output": 15.0},  # USD, reference paid model for the "saved" estimate
```

## Step 2 — new module `src/freecode/savings.py`
- `USAGE_FILE = HOME_DIR / "usage.json"` (import `HOME_DIR`, `log` from `.config`).
- `cost_usd(prompt_tokens: int, completion_tokens: int, cfg: dict) -> float` — uses
  `cfg.get("paid_price_per_million")` (fall back to 3.0 / 15.0).
- `format_usd(x: float) -> str` → `"<$0.01"` below 0.01, else `"$12.40"` style (2 decimals).
- `load_totals() -> dict` → `{"prompt": 0, "completion": 0, "requests": 0, "since": "YYYY-MM-DD"}`;
  a missing or broken file gives zeros (never crash).
- `add_to_totals(prompt: int, completion: int, requests: int) -> dict` — read, add, write back; protect it
  with a `threading.Lock`; on any error just `log()` it.
Test: create `tests/test_savings.py` (copy the header of `tests/test_routing.py`: it sets `FREECODE_HOME` to a
temp folder *before* importing freecode) checking: 1M input tokens = $3.00, 1M output = $15.00,
`format_usd(0.004) == "<$0.01"`, `format_usd(12.4) == "$12.40"`, two `add_to_totals` calls add up,
a broken `usage.json` loads as zeros. Run `python tests/test_savings.py`.

## Step 3 — per turn (agent.py)
In `src/freecode/agent.py`, where `req_start = self.mm.usage.get("requests", 0)` is set, also save
`usage_start = dict(self.mm.usage)` and pass it to `self._turn_summary(...)` as a new third argument.
In `_turn_summary`: compute the prompt/completion token deltas since `usage_start`; if requests > 0 call
`add_to_totals(...)` **before** the early `return`; add `"≈" + format_usd(saved) + " saved"` to `parts`
when the saving is at least $0.01. Wrap the new code in try/except so a problem never breaks a turn.
Run `python tests/test_e2e.py` (must still pass).

## Step 4 — `/usage` (cli.py)
In `src/freecode/cli.py`, the `/usage` / `/cost` branch prints `cost: $0.00 (free tiers)`. Change it to
`cost: $0.00 (free tiers) · on a paid model: ≈$X`, and add a line
`all sessions since <since>: <requests> requests · ≈$Y saved` from `load_totals()`.

## Step 5 — docs + CI
README: `/usage` row → "tokens used this session and what they would have cost on a paid model".
Add `python tests/test_savings.py` to `.github/workflows/tests.yml` and to `selftest.bat`
(copy the "routing + scout tests" lines). CHANGELOG under `## [Unreleased]`.

**Note:** some providers don't report token counts while streaming, so the numbers are estimates ("≈").
**All tests:** `test_tools.py`, `test_routing.py`, `test_savings.py`, `test_e2e.py`.
