# 03 — Daily free-quota tracking

**Goal:** free tiers have daily request limits (examples from mid-2026: OpenRouter free models ~50/day,
NVIDIA NIM and Groq ~1,000/day). FreeCode counts requests per provider per day, shows what's left, and skips
a provider that has used up its day, instead of hitting errors.

## Step 1 — limits
In `src/freecode/providers.py`, add a field to `ProviderSpec`: `daily_limit: Optional[int] = None`, and set
it in the specs: openrouter 50, nvidia 1000, groq 1000 (leave the others `None` = unknown).
In `src/freecode/config.py` defaults add `"daily_limits": {},  # e.g. {"openrouter": 1000} after buying credits`.

## Step 2 — new module `src/freecode/quota.py`
- `QUOTA_FILE = HOME_DIR / "quota.json"` → `{"day": "2026-09-28", "counts": {"openrouter": 12}}`.
- `today() -> str` (UTC date, `time.strftime("%Y-%m-%d", time.gmtime())`); counts reset when the day changes.
- Keep the data in memory after the first load (don't read the file on every call); `threading.Lock` around
  changes; write the file after each change; errors → `log()`, never crash.
- `record(provider: str)`, `used(provider) -> int`,
  `limit(provider, cfg, specs) -> Optional[int]` (config `daily_limits` wins over `spec.daily_limit`),
  `left(provider, cfg, specs) -> Optional[int]`, `exhausted(provider, cfg, specs) -> bool`.
Test: `tests/test_quota.py` (temp `FREECODE_HOME` like `tests/test_routing.py`): record 3× → used 3; limit from
spec and from config override; exhausted at the limit; a new day (monkeypatch `quota.today`) resets to 0.

## Step 3 — count and skip (router.py)
In `src/freecode/router.py`:
- after a successful call, next to `self.usage["requests"] += 1`, call `quota.record(cand.provider)`; if that
  provider is now exhausted, `self.notice(f"{provider}: daily free limit reached ({used}/{limit}) - using other providers until tomorrow")`.
- in `available()` and `_shortest_wait()`, skip candidates where `quota.exhausted(c.provider, self.cfg, self.specs)`.
Test in `tests/test_quota.py`: a `ModelManager` with two candidates on two providers (see how
`tests/test_routing.py` builds `ModelInfo` objects), exhaust the first provider → `available()` returns the
second. Run `python tests/test_quota.py` and `python tests/test_e2e.py`.

## Step 4 — show it (cli.py)
In `cmd_models` (`src/freecode/cli.py`), after the table, print one line per provider that has a limit:
`  openrouter: 12/50 free requests used today`.

## Step 5 — docs + CI
README "Settings" table: `daily_limits`. Add `python tests/test_quota.py` to `.github/workflows/tests.yml`
and `selftest.bat`. CHANGELOG under `## [Unreleased]`.

**All tests:** `test_tools.py`, `test_routing.py`, `test_quota.py`, `test_e2e.py`.
