# Models and providers

FreeCode never uses a paid model. It finds out which free models you can use, ranks them, calls the best one,
and moves on to the next when a model fails. The code is in `providers.py` (providers, discovery, ranking),
`llm.py` (the streaming client and error classification), `router.py` (selection and fallback) and `quota.py`
(daily limits).

## The providers

| Provider | Key variable(s) | Free models used | Built-in limits | Notes |
|---|---|---|---|---|
| **NVIDIA NIM** | `NVIDIA_API_KEY` (`NVIDIA_NIM_API_KEY`, `NGC_API_KEY`) | all chat models | paced to 38 requests/min, 1,000/day | the best free option: 100+ models, including the top open coding models; rank bonus +8 |
| **Google Gemini** | `GEMINI_API_KEY` (`GOOGLE_API_KEY`) | all chat models | 10/min | fast, 1M context, daily caps; models are listed from Google's native list |
| **Z.ai** | `ZAI_API_KEY` (`ZHIPU_API_KEY`) | only `*-flash` models | 20/min | the free GLM Flash models |
| **OpenRouter** | `OPENROUTER_API_KEY` | only ids ending in `:free` (and `openrouter/free`) | 18/min, 50/day | optional; never spends credit; rank penalty −6 |
| **Groq** | `GROQ_API_KEY` | all chat models | 28/min, 1,000/day | very fast, but tiny token limits; last resort (−15) |
| **Ollama** | none | anything you have pulled | — | local and offline; slow without a GPU (−45) |
| Cerebras, Mistral | `CEREBRAS_API_KEY`, `MISTRAL_API_KEY` | — | — | **paid now**: used only with `"providers": {"cerebras": {"enabled": true}}` |

"Paced" means FreeCode spaces its requests to stay under the per-minute limit (`llm.pace`), instead of waiting
for HTTP 429 errors.

Keys are read from `providers.<name>.api_key` in `config.json`, then from the environment. `~/.freecode/.env`
is loaded into the environment at start-up.

### Custom and local providers

Any OpenAI-compatible server works, for example LM Studio, vLLM, llama.cpp, a proxy or another Ollama machine:

```json
"providers": {
  "ollama":   {"base_url": "http://192.168.1.5:11434/v1"},
  "lmstudio": {"base_url": "http://localhost:1234/v1", "api_key": "x", "models": ["qwen2.5-coder-14b"],
               "context": 32000, "rpm": 60, "weight": 0}
}
```

- An entry with a built-in name changes that provider. A new `base_url` also means models are listed from that
  URL.
- A new name adds a provider. It accepts `base_url`, `api_key` or `key_envs`, `models` (used when the server
  cannot list its models), `context`, `rpm`, `weight` and `label`.
- `"enabled": false` turns any provider off.
- Local servers (Ollama, or any host that is `localhost`, `127.0.0.1` or `::1`) are trusted. The
  [secret guard](safety.md#secret-guard) does not hide secrets from them.

## Discovery: what can I use right now?

Free model lists change every few weeks, so FreeCode does not hard-code them. `discover()` works like this:

1. **Choose providers.** Only providers that are enabled, have a key (if they need one), and are not paid are
   used.
2. **Ask each one for its models, in parallel** (`GET <base_url>/models`, or Gemini's native list with an
   `x-goog-api-key` header). There is a 10 s timeout, and 4 s for Ollama.
3. **Cache the answers** in `~/.freecode/models_cache.json` for 6 hours. `/refresh` or `/keys` forces a new
   look.
4. **When a list fails:**
   - HTTP 401/403 means the key was rejected, and that provider gets no models
   - other errors fall back to the last cached list, then to a built-in list of known models
   - Ollama that is not running is simply skipped
5. **Filter.** Models are removed when they:
   - are not free (OpenRouter without `:free`, Z.ai without `flash`)
   - are not chat models: embeddings, rerankers, guard/safety models, speech, image generation, OCR and other
     non-chat models are excluded by name
   - are in `blocked_models`
   - are remembered as **retired** (for 14 days)
6. **Score** each model (next section). Models in `extra_models` are added near the top.
7. **Sort** by score, then by your `provider_order`, then by the higher version number.

`freecode models` and `/models` show the result, with each provider's status (`142 models`, `key rejected
(HTTP 401)`, `offline? …; using defaults`).

## Ranking: which model is best?

The **built-in ranking** (`MODEL_SCORES`) is a list of name patterns with a score for agentic coding with tool
calls, roughly:

| Score | Examples |
|---|---|
| 100–94 | Kimi K3, GLM-5.x, DeepSeek V4 Pro, Kimi K2.5+ |
| 93–88 | MiniMax M3, Qwen3-Coder 480B, DeepSeek V4, Nemotron 3 Ultra, Gemini 3 Flash, Kimi K2, Devstral 2 |
| 87–80 | DeepSeek V3.x, GLM-4.6+, Qwen3-Coder, gpt-oss-120b, Mistral Large, Gemini 2.5 Flash |
| 79–60 | smaller Qwen, Llama, Gemma, gpt-oss-20b, Flash-Lite models, `openrouter/free` |

The first pattern that matches wins.

The model's score is then adjusted:

- **plus** the provider's weight (NVIDIA +8, Gemini +2, OpenRouter −6, Groq −15, Ollama −45)
- **minus 10** when the provider says the model has no tool support
- with `/speed` (`prefer: "speed"`): **plus 12** for fast-looking names (flash, mini, nano, small, turbo,
  gpt-oss, …) and **plus 15** for Groq and Cerebras

Unknown models on local or custom servers get 55, or 65 when the name contains "code".

This built-in order is the base for **auto** mode. Two things refine it:

- The [learning router](routing-and-scout.md#the-learning-router) lowers models that keep failing on your
  tasks.
- The [task router](routing-and-scout.md#step-2-rank-your-models-for-that-task) can pin the model that is best for this kind
  of task, using live benchmark ratings.

## The model chain

For each request, `ModelManager.chain()` makes the order to try:

1. Start from the auto order, re-sorted by the learning router for the current task type.
2. A **pinned** model (from `/model`, `--model`, the `model` setting, or the task router) goes first.
3. With `fallback: false`, only the first model is used.

`available()` then takes the first model in the chain that is all of these:

- not **dead** (bad key, retired, or no longer free)
- not **cooling down** (the model, or its whole provider)
- not out of **daily quota**
- able to read images, when the request has one

If FreeCode has to use a different model from the one you expect (your pinned model, or the one that answered
last), it says why: *"nvidia:moonshotai/kimi-k3 is rate limited; paused for 42s -> using gemini:gemini-3-flash"*.
A switch is never silent.

## Fallback and error handling

Every HTTP error is put into a **kind** (`llm.classify_http_error`), from the status code and the words in the
error message. Each kind has its own reaction:

| Kind | Typical cause | What FreeCode does |
|---|---|---|
| `rate_limit` | 429, "quota", "too many requests" | short `Retry-After` (≤ 20 s): wait and retry, at most twice. Otherwise **cool down** this model for the `Retry-After` time (at least 30 s), or **1 hour** for a *daily* limit, and switch |
| `timeout` | no first token in 90 s, a gap of 150 s, or over 600 s in total | cool down 5 minutes, switch |
| `network`, `server`, `empty` | connection errors, 5xx, an empty stream | retry once after 2 s, then cool down 2 minutes and switch |
| `auth` | 401/403 with a bad key | mark **every** model of that provider dead, and tell you to fix the key with `/keys` |
| `payment` | 402, or 401/403 saying "payment required", "insufficient credit", … | the provider is **no longer free**: it is remembered for 30 days in `provider_state.json`, never used again, and you are told |
| `retired`, `not_found` | 410, "end of life", "decommissioned", 404 | this model is dead and remembered as retired for 14 days (it disappears from the next discovery) |
| `tools_unsupported` | "does not support tools" | switch **this model** to the text tool protocol and retry |
| `bad_request` | other 400/422 | retry without sending reasoning back, then without `stream_options`, then with the text tool protocol, then switch |
| `max_tokens` | the output budget is too large for the model | halve `max_tokens` for this model (not below 2,048) and retry |
| `context_length` | the prompt is too long | lower the output budget if that is enough; otherwise the agent shrinks the context (see [Context management](agent-loop.md#8-context-management)) |
| `too_large` | one request is larger than the provider's per-minute token budget (Groq) | this model is dead for the session (that request can never succeed there) |

**When all models are cooling down**, FreeCode waits for the shortest cooldown ("All models are rate-limited;
waiting 23s …"), up to 90 s in total. After that it gives up with the last error.

**A dropped stream** is retried with the next attempt. Text that was already shown stays on screen, and FreeCode
says *"connection dropped mid-response; retrying"*.

Three or more model switches for one request are logged as a `fallback_storm` failure (see
[Failure reports](integrations.md#failure-reports)).

The learning router counts `rate_limit`, `timeout` and `empty` failures per model. Rate limits are the
provider's fault, so they are not held against the model's quality.

## Daily free quotas

Some free tiers allow a fixed number of requests per day. FreeCode counts every answered request per provider
and per UTC day in `~/.freecode/quota.json`.

- **Built-in limits:** OpenRouter 50, NVIDIA 1,000, Groq 1,000.
- **Your own limits** replace them, for example `"daily_limits": {"openrouter": 1000}` after buying OpenRouter
  credits. `null` means no limit.
- When a provider reaches its limit, FreeCode says *"openrouter: daily free limit reached (50/50) - using other
  providers until tomorrow"* and skips it until midnight UTC.
- `/models` shows `used/limit` for each provider.

The planner + worker mode and the routing-classifier fallback also look at the quota that is left.

## Start-up health check

At start-up in auto mode, FreeCode pings the top 4 models in parallel (*"Reply with the single word OK."*) in
the background. The first streamed token proves a model is alive, and the request is stopped right there to
save quota. Models that fail are moved aside before your first prompt:

- a bad key: all models of that provider are marked dead
- a model that is down or not answering: cooled down for 10 minutes
- a rate-limited model: cooled down for the `Retry-After` time
- a retired model: marked dead and remembered

The notes are shown with your first prompt. Turn the check off with `health_check: false`.

## Streaming client details (`llm.chat`)

- One `POST <base_url>/chat/completions` request with `stream: true`, `tool_choice: auto`, and
  `stream_options.include_usage` where the provider supports it (so token counts are exact). It uses only the
  Python standard library (`urllib`), with no SDK.
- The stream is read in a worker thread, so FreeCode can enforce the first-token, gap and total time limits,
  and Ctrl+C works at any moment.
- Inline `<think>…</think>` reasoning is split from the answer, and `reasoning_content` deltas are shown as
  reasoning.
- Tool-call deltas are put together into complete calls by their index, or by their id when a server sends no
  index. Each finished call gets a fresh id, so ids never clash.
- An answer with no text and no tool calls is an `empty` error. So is an answer with only reasoning, unless the
  token limit cut it off. The router then retries or falls back.
- `max_output_tokens` (16,384) is lowered by each provider's cap, and by what each model accepted before.
- `temperature` is not sent unless it is set (in config, a prompt variant, or a per-model override).

## Choosing a model yourself

| You want | Do |
|---|---|
| a specific model for this session and later ones | `/model kimi` (saved as `model` in config) |
| one model for one run | `freecode --model nvidia:z-ai/glm-5.3` |
| automatic choice again | `/model auto` |
| to test what works right now | `/bench`: speed, tool calling, pick one |
| fast answers | `/speed` or `--speed` |
| a model FreeCode does not list | `"extra_models": ["nvidia:vendor/model"]` |
| never a certain model | `"blocked_models": ["groq:llama-3.1-8b-instant"]` |
| one model, no fallback at all | `"fallback": false` with a pinned `model` |
| a paid provider anyway | `"providers": {"mistral": {"enabled": true}}` (your own bill) |

A pinned model you chose is respected by the task router: it only shows a one-line note about how your model
ranks, and never switches by itself.
