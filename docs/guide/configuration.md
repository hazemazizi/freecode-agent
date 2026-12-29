# Configuration reference

## How settings work

Settings live in `~/.freecode/config.json`. On Windows that is `%USERPROFILE%\.freecode\config.json`. Set
`FREECODE_HOME` to move the whole folder.

The file stores **only the settings you changed**. Everything else comes from the defaults in
`src/freecode/config.py`, so new defaults in a newer FreeCode reach you automatically. Nested settings (such as
`providers` or `paid_price_per_million`) are merged key by key.

Commands like `/model`, `/route`, `/check`, `/team`, `/speed` and `/thinking` save their setting for you.
`/config` shows where the files are.

```json
{
  "model": "nvidia:moonshotai/kimi-k3",
  "routing": "auto",
  "daily_limits": {"openrouter": 1000},
  "providers": {"ollama": {"base_url": "http://192.168.1.5:11434/v1"}}
}
```

## All settings

### Models and providers

| Key | Default | Meaning |
|---|---|---|
| `model` | `"auto"` | `auto` picks the best free model; or pin one: `"nvidia:moonshotai/kimi-k3"` (a part of the name also works) |
| `fallback` | `true` | switch to the next model on errors, rate limits or quota |
| `prefer` | `"quality"` | `"speed"` favours fast models and providers (`/speed`, `--speed`) |
| `provider_order` | `["nvidia", "gemini", "zai", "openrouter", "groq", "ollama"]` | tie-breaker between providers with the same score |
| `providers` | `{}` | per-provider overrides (`base_url`, `api_key`, `enabled`, `rpm`, …) or new OpenAI-compatible providers (see [Custom providers](models-and-providers.md#custom-and-local-providers)) |
| `extra_models` | `[]` | `provider:model` ids to always consider, near the top |
| `blocked_models` | `[]` | `provider:model` ids to never use |
| `daily_limits` | `{}` | free requests per provider per UTC day, replacing the built-in ones (OpenRouter 50, NVIDIA 1,000, Groq 1,000); `null` = no limit |
| `health_check` | `true` | ping the top 4 models at start-up and set aside the ones that are down |
| `model_overrides` | `{}` | per-model tweaks: `{"nvidia:x/y": {"text_tools": true, "temperature": 0.2, "variant": "plan-first"}}` (wins over `data/model_overrides.json`) |

### Requests and limits

| Key | Default | Meaning |
|---|---|---|
| `max_context_tokens` | `110000` | context budget per request (smaller = faster, fewer rate limits); the model's own window caps it |
| `max_output_tokens` | `16384` | answer budget; lowered automatically for models that allow less |
| `temperature` | `null` | not sent unless set |
| `first_token_timeout` | `90` | seconds to wait for the first token before falling back |
| `request_timeout` | `150` | the longest gap between streamed chunks, in seconds |
| `max_response_seconds` | `600` | total seconds one answer may take |
| `max_steps_per_turn` | `80` | model calls per turn (`--max-steps`) |
| `shell` | `"auto"` | `auto` (Git Bash on Windows if installed, else PowerShell; bash elsewhere), `bash`, `powershell`, `cmd`, or a path |
| `shell_timeout` | `180` | default seconds for a foreground command (a call can ask for up to 900) |
| `web_tools` | `true` | the `web_fetch` / `web_search` tools (`--no-web`) |

### Behaviour and safety

| Key | Default | Meaning |
|---|---|---|
| `mode` | `"accept-edits"` | the starting permission mode: `default`, `accept-edits`, `yolo`, `plan` |
| `secret_guard` | `"redact"` | `redact`, `ask` or `off` (see [Secret guard](safety.md#secret-guard)) |
| `git_checkpoints` | `true` | a hidden git checkpoint for each turn that changes files |
| `auto_check` | `"auto"` | `auto` (`check:` line in `FREECODE.md`, or detected), `off`, or a command |
| `planner_worker` | `"off"` | `off`, `auto` (big coding/web/data tasks) or `on` |
| `planner_review` | `true` | the planner reviews the worker's diff once |
| `repo_map_tokens` | `1500` | size of the project map; `0` = off |
| `prompt_variant` | `""` | a variant from `src/freecode/prompt_variants/` (`--variant`) |

### Task routing and the scout

| Key | Default | Meaning |
|---|---|---|
| `routing` | `"suggest"` | per-task model choice: `suggest`, `auto` or `off` (`/route`) |
| `routing_classifier` | `"auto"` | `keywords`, `auto` (ask a fast model when the keywords are unsure) or `model` |
| `scout` | `true` | look for new free models and refresh the ratings while FreeCode is open |
| `scout_interval_hours` | `6` | how often the scout runs (at least 0.5) |
| `scout_windows_notifications` | `true` | Windows pop-ups for new free models |

### Interface and bookkeeping

| Key | Default | Meaning |
|---|---|---|
| `show_thinking` | `false` | show the model's reasoning while it streams (`/thinking`) |
| `bell_after_seconds` | `60` | ring the terminal bell when a turn took longer than this; `0` = never |
| `paid_price_per_million` | `{"input": 3.0, "output": 15.0}` | USD prices of a reference paid model, for the "≈$ saved" estimate |
| `events_log` | `true` | log failures (kinds only) to `events.jsonl` for `freecode report` |
| `update_check` | `true` | at most once a day, check whether a newer FreeCode exists |

## API keys

Keys are read in this order:

1. `providers.<name>.api_key` in `config.json`
2. environment variables
3. `~/.freecode/.env`, then `<install>/.env` (plain `NAME=value` lines; `export` and quotes are allowed).
   These never override a variable that is already set

| Provider | Variables |
|---|---|
| NVIDIA NIM | `NVIDIA_API_KEY`, `NVIDIA_NIM_API_KEY`, `NGC_API_KEY` |
| Google Gemini | `GEMINI_API_KEY`, `GOOGLE_API_KEY` |
| OpenRouter | `OPENROUTER_API_KEY` |
| Z.ai | `ZAI_API_KEY`, `ZHIPU_API_KEY` |
| Groq | `GROQ_API_KEY` |
| Cerebras / Mistral (paid) | `CEREBRAS_API_KEY` / `MISTRAL_API_KEY` |
| Ollama | none (`OLLAMA_API_KEY` if your server needs one) |

`freecode setup` and `/keys` write `~/.freecode/.env` for you, after checking each key.

## Other environment variables

| Variable | Meaning |
|---|---|
| `FREECODE_HOME` | use this folder instead of `~/.freecode` |

## Files in `~/.freecode/`

| File / folder | What it holds |
|---|---|
| `.env` | your API keys |
| `config.json` | your settings (only the changed ones) |
| `FREECODE.md` | your instructions for all projects |
| `lessons.md` | personal lessons (all projects) |
| `commands/` | your custom slash commands (`*.md`) |
| `skills/` | your skills (`<name>/SKILL.md`) |
| `mcp.json` | global MCP servers |
| `model_aliases.json` | model id → leaderboard name, for models the ratings do not match |
| `sessions/` | saved conversations (secrets removed) |
| `history.txt` | your prompt history |
| `freecode.log` | diagnostics: every model call with timing and errors, never prompts or keys (1 MB, 2 backups) |
| `events.jsonl` | failure reports (kinds only) |
| `reports/` | issue drafts from `freecode report --issue` |
| `models_cache.json` | each provider's model list (6 hours) |
| `provider_state.json` | retired models (14 days) and providers that are no longer free (30 days) |
| `quota.json` | requests per provider today (UTC) |
| `usage.json` | total tokens and requests since the first run (for "≈$ saved") |
| `model_stats.json` | the learning router's record per model and task |
| `route_cache.json` | the task classifier's cached model answers |
| `ratings.json` | the LMArena ratings, refreshed by the scout |
| `scout_state.json` | what the scout has seen and announced |
| `update_state.json` | when the update check last ran |
| `eval_results/` | eval results also counted in the ranking |
| `tmp/` | background command logs (`bg<N>_*.log`) and MCP server logs (`mcp_<name>.log`) |

## Files in a project

| File | What it does |
|---|---|
| `FREECODE.md` | project instructions, `## Lessons`, an optional `check: <command>` line, `#notes` |
| `AGENTS.md`, `CLAUDE.md`, `.cursorrules` | also read as project instructions |
| `.freecode/commands/*.md` | the project's custom slash commands |
| `.freecode/skills/<name>/SKILL.md` | the project's skills (win over user and built-in ones) |
| `.mcp.json`, `.freecode/mcp.json` | the project's MCP servers (started only after you approve) |
| `.github/pull_request_template.md` | used by `/pr` |
| `refs/freecode/checkpoints/*` (inside `.git`) | hidden git checkpoints |

## Files in the FreeCode package

| File | What it does |
|---|---|
| `src/freecode/data/arena_snapshot.json` | the bundled LMArena ratings, used until the first scout run |
| `src/freecode/data/model_aliases.json` | built-in model id → leaderboard name mappings |
| `src/freecode/data/model_overrides.json` | built-in per-model tweaks (proposed by `freecode tune --model`) |
| `src/freecode/prompt_variants/*.json` | prompt and settings variants |
| `src/freecode/skills/*/SKILL.md` | built-in skills |
