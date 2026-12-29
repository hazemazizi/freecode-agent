# Design — Model scout + task-aware routing (M2)

Status: **implemented in 1.1.0, verified on the PC in 1.1.1 (2026-09-27)** — see CHANGELOG. Final numbers differ slightly from the plan
below: ratings are normalized per board (50 × standard deviations above the board's top-100 mean) before being
combined; provider penalties are Groq −100, OpenRouter −25, Ollama −200 points; the switch margin is 20 points;
unrated models are estimated as `(builtin − 100) × 15 − 40` so they never outrank rated ones.

## 1. What was asked for

1. A **scout** that keeps looking for LLM ratings and newly released models, works out whether a new model is
   free to use, and if so tells the user which provider to visit to get an API key.
2. **Task-aware routing**: look at the nature of each prompt (coding, writing documents, …), pick the right
   free model for it, and show that model's benchmark scores for that kind of task.

Decisions (session 2):
- Scout runs **while FreeCode is open** (at start-up, then every few hours) and **on demand** with
  `freecode scout` / `/scout`. Notifications: a message in FreeCode + a Windows pop-up (toast).
  No background scheduled task.
- Routing **suggests and asks**: FreeCode shows a card with the recommended model and its scores and asks
  before switching (options to switch always / never for the session).

## 2. Data sources (verified live on 2026-09-27)

| Source | Access | What we get | Use |
|---|---|---|---|
| OpenRouter `GET https://openrouter.ai/api/v1/models` | public, no key | 458 models; `created` date, `pricing` (free = prompt & completion `"0"` or id ends `:free`; negative = dynamic router → ignore), `context_length`, `supported_parameters` (tools), `architecture` (modalities) — 21 free models today | new-model detection with release dates, free status |
| NVIDIA NIM `GET https://integrate.api.nvidia.com/v1/models` | public, no key | 82 model ids; `created` is a constant → detect new ids by diffing with the last scan | new free models (everything on NIM is free with a key) |
| LMArena leaderboards `https://arena.ai/leaderboard/...` (lmarena.ai redirects there) | public HTML; `robots.txt` allows `/leaderboard`; ~300 KB per page with gzip | Next.js RSC payload (`self.__next_f.push`) holding `"entries":[{rank, rating, votes, modelDisplayName, modelOrganization, license, input/outputPricePerMillion, contextLength}]` | per-task ratings + detecting new models on the market |
| Gemini / Groq / Cerebras / Mistral `/models` | needs the user's key | model ids | new models on providers the user already uses |

LMArena boards used (all fetched in ~9 s total):

| key | board | entries |
|---|---|---|
| `overall` | text/overall | 409 |
| `coding` | text/coding | 404 |
| `writing` | text/industry-writing-and-literature-and-language | 408 |
| `creative_writing` | text/creative-writing | 407 |
| `instruction_following` | text/instruction-following | 409 |
| `math` | text/math | 393 |
| `longer_query` | text/longer-query | 387 |
| `webdev` | code/webdev | 134 |
| `vision` | vision | 152 |

Also available if needed: text/expert, text/hard-prompts, language boards (english, french, …), document,
search, agent.

Rejected / later: Aider polyglot leaderboard (stale — last entry Oct 2025), LiveBench (no simple data file
found), Artificial Analysis (good data but needs a free API key → optional later), OpenRouter rankings
(popularity, not quality).

A parsed snapshot of all nine boards is bundled at `src/freecode/data/arena_snapshot.json` (187 KB,
fetched 2026-09-27T16:48Z) so routing works offline and before the first scout run. Format:
`{"source", "fetched", "columns": [name, rating, rank, votes, org, license], "boards": {key: {slug, url, total, rows}}}`.

What today's data shows for the free models (LMArena Elo, overall rank on that board):

| Task board | Best free models |
|---|---|
| coding | kimi-k3-max 1541 (#9), deepseek-v4.1-flash-max 1532 (#15), gemini-3.8-flash-high 1532 (#16), glm-5.3-flash 1523 (#28) |
| writing (industry) | gemini-3.8-flash-high 1486 (#8), kimi-k3-max 1475 (#15), glm-5.3-max 1470 (#21) |
| math | gemini-3.8-flash-high 1522 (#3), deepseek-v4.1-flash-max 1509 (#7), glm-5.3-flash 1501 (#13) |
| webdev | kimi-k3-max 1660 (#9), deepseek-v4.1-flash-max 1621 (#16), glm-5.3-max 1619 (#18) |

→ routing is worthwhile: e.g. with a Gemini key, writing and math would go to Gemini Flash, coding to Kimi K3.

## 3. Matching provider model ids to leaderboard names

Normalize both sides: lowercase, drop the `org/` prefix and `:free`, remove `(…)` notes, turn `_`/spaces into
`-`, `qwen-3` → `qwen3`, drop date stamps (`-2507`, `-20260813`, `-2026-08-13`), drop variant words
(`max high medium low minimal thinking reasoning instruct chat preview exp latest it nvfp4 fp8 fp4 bf16 vertex
text versatile free`); also try without a vendor prefix (`nvidia-`, `zai-`, `meta-`, `google-`, …).
When several leaderboard rows share the key, prefer the one sharing the most raw tokens with the provider id
(keeps `-0905`, `-instruct`), then the shortest name, then most votes.

Tested on real data: matched kimi-k3 → kimi-k3-max, glm-5.3 → glm-5.3-max, deepseek-v4.1-flash →
deepseek-v4.1-flash-max, nemotron-3-ultra → nvidia-nemotron-3-ultra-550b-a55b-nvfp4, gemma-4-31b-it →
gemma-4-31b, qwen3.8-27b:free → qwen3.8-27b, inkling-small → "Inkling Small", gemini-3-flash-preview →
gemini-3-flash, llama-3.3-70b-versatile → llama-3.3-70b-instruct, zai-glm-4.7 → glm-4.7. No match (no data,
fall back to estimates): devstral-medium-latest, codestral, mistral-nemotron, several small OpenRouter models.

Caveat to show in the UI: leaderboard rows are often the maximum-effort variant (`-max`, `-high`); the free API
may run the default effort, so real quality can be a bit lower.

## 4. Scout

- Module `src/freecode/scout.py`; state in `%USERPROFILE%\.freecode\scout_state.json`
  (seen ids per source, last run, pending notifications) and ratings in `ratings.json`.
- Runs in a background thread at start-up if the last run is older than `scout_interval_hours` (default 6),
  then every interval while FreeCode is open; `freecode scout` / `/scout` run it now and print a report.
- First run = baseline (no "new" alerts), but the report lists free models released in the last 30 days
  (OpenRouter `created`).
- New model rules → "free?" and "where to get a key":
  - new NIM id (chat model) → free with an NVIDIA key (build.nvidia.com).
  - new OpenRouter model with zero price or `:free` → free with an OpenRouter key.
  - new leaderboard entry → free if it matches a NIM/OpenRouter-free id, or a Gemini *flash* model
    (Google AI Studio free tier), or open weights (license MIT/Apache/…: free to self-host, e.g. Ollama)
    → otherwise "paid" (listed in the report only).
  - if the user already has that provider's key: "already available — try `/model <id>`".
- Notification text includes the model's best task ranks (e.g. "coding #12, writing #20 on LMArena").
- Windows pop-up: PowerShell toast via `Windows.UI.Notifications`, sent under FreeCode's own app id
  `FreeCode.Agent` (registered per user at `HKCU\Software\Classes\AppUserModelId\FreeCode.Agent` with
  `DisplayName` + `IconUri` → bundled `data/freecode.png`; PowerShell's id is the fallback). Clicking opens the
  provider's key page (protocol activation). Fire-and-forget, hidden window. The XML is passed as a pure-ASCII,
  single-quoted PowerShell string. Verified on the PC in 1.1.1 (Windows 10 22H2).

## 5. Task-aware routing

Task types and how they are scored (weighted LMArena boards; missing boards are skipped and weights
renormalized):

| Task | Detected from (examples) | Boards |
|---|---|---|
| coding | fix/bug/error/refactor/function/test/API/script, code file mentions | coding 1.0 |
| webdev | website/landing page/HTML/CSS/React/UI/design/dashboard | webdev 0.7, coding 0.3 |
| writing | write/draft/document/README/report/essay/email/letter/CV/blog/proposal, `.md`/`.docx` mentions (EN + FR words) | writing 0.45, creative_writing 0.2, instruction_following 0.2, longer_query 0.15 |
| math | math/equation/proof/probability/statistics/algorithm complexity | math 1.0 |
| data | CSV/Excel/dataset/analysis/chart/pandas | math 0.5, coding 0.5 |
| general | explain/what is/why/compare (no action verbs) | overall 1.0 |
| vision | an image is attached | vision 1.0 |

- Classifier: fast keyword scoring (no extra API call, no latency, free), follow-ups like "continue"/"yes"
  keep the previous task, default = coding.
- Candidate score = task Elo for matched models; no data → estimate from the built-in agentic score
  (`1300 + 2 × score`, marked "estimated"); small provider penalties (Groq −40, OpenRouter −10, Ollama −80).
  Dead / rate-limited models are skipped.
- Suggest a switch only if the best model beats the current one by ≥ 10 Elo (or the current one has no data).
- Card (always when suggesting; otherwise a one-line summary whenever the task type changes):
  task, recommended model + provider, its task Elo and board rank, rank among the user's free models, the
  current model's score for comparison, source + snapshot date. Then: `[y] switch  [n] keep  [a] always switch
  automatically  [o] stop suggesting` (answers remembered per task type for the session).
- Manual `/model` choices are respected (no suggestions until `/model auto`).
- Commands: `/rank [task]` (ranking table), `/route suggest|auto|off`, `/why` (last decision in detail),
  `/scout`. Config: `routing` (`suggest`), `scout` (`true`), `scout_interval_hours` (`6`),
  `scout_windows_notifications` (`true`).

## 6. Tests to write

Classifier on ~40 sample prompts (EN/FR), name matching on the real snapshot, board weighting and
selection, scout diff/notification logic with fake model lists, RSC parser on a saved page, REPL flow for the
confirm card (pipe input), live fetch smoke test, Windows toast on the PC.

## 7. Risks

- arena.ai page format can change → parser is defensive; fall back to the last good ratings / bundled snapshot.
- Some providers need keys to list models → the scout only covers providers the user has keys for (plus public
  NIM/OpenRouter/LMArena).
- Keyword classification can be wrong → the user confirms before any switch; `/rank` shows alternatives.
