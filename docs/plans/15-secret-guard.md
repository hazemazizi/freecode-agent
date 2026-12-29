# 15 — Secret guard

**Goal:** passwords, API keys and private keys in your files never reach a cloud model by accident.

## Design
- New `src/freecode/secrets_guard.py`: detectors (regex + entropy) for AWS `AKIA…`, GitHub `ghp_`/`github_pat_`,
  OpenAI/Anthropic `sk-…`, NVIDIA `nvapi-…`, Google `AIza…`, Slack `xox…`, Stripe `sk_live_…`, JWTs,
  `-----BEGIN … PRIVATE KEY-----` blocks, and `KEY=`/`PASSWORD=`/`TOKEN=` lines with high-entropy values
  (also every value in `.env*` files).
- Applied to everything sent to a **cloud** provider: user messages, attachments, tool results (file reads,
  command output). Local providers (Ollama, custom `localhost` servers) are not filtered.
- Setting `secret_guard`: `"redact"` (default) → replace with `[SECRET:github_token:1]` and show a one-line
  notice; `"ask"` → confirm before sending; `"off"`.
- Keep a per-session placeholder → value map so edits still work: when the model writes/edits text containing a
  placeholder, the edit/write tools put the real value back on disk. Values are never logged or saved in
  session files.
- `/secrets` shows what was redacted this session (kinds + files, never values).

## Tests
Each detector (true + false positives on normal code), redaction round trip through the edit tool, local
provider not filtered, session file contains no secret.
