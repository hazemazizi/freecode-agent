# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private reporting instead:
**Security → Report a vulnerability** on this repository. You will get an answer within a week.

Helpful details: the FreeCode version (`freecode --version`), your OS, what an attacker can do, and steps to
reproduce. Please give us a reasonable time to fix it before you publish anything.

## Supported versions

Only the latest release gets security fixes. `freecode update` (or `pipx upgrade freecode-agent`) installs it.

## How FreeCode protects you

- **Your keys** stay on your computer (`~/.freecode/.env`) and are only sent to the provider they belong to.
- **Secret guard:** API keys, tokens, passwords and private keys found in your files or command output are
  replaced with placeholders before anything is sent to a cloud model (`secret_guard`, `/secrets`).
- **Permissions:** FreeCode asks before running commands and before editing files outside your project;
  dangerous commands always ask, even in yolo mode. Reading files (also outside the project) and fetching web
  pages does not ask.
- **Free models only:** FreeCode never calls paid models; providers that start asking for payment are dropped.
- Free providers may log or train on prompts (e.g. some OpenRouter "stealth" models, which FreeCode marks).
  Don't send code you are not allowed to share - or use a local model with Ollama.
