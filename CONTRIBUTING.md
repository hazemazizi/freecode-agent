# Contributing to FreeCode

Thanks for helping! FreeCode is small on purpose: Python standard library + `rich` + `prompt_toolkit`.

## Set up

```
git clone https://github.com/hazemazizi/freecode-agent
cd freecode-agent
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run_freecode.py --help
```

No API key is needed for the tests: they use a local fake LLM server (`tests/mock_server.py`).

## Before you open a pull request

```
python tests/test_tools.py && python tests/test_routing.py && python tests/test_fixes.py && python tests/test_e2e.py
```

CI runs every `tests/test_*.py` on Ubuntu and Windows (Python 3.10 and 3.14), builds the wheel and smoke-tests it.
REPL changes: also `python tests/test_repl_pipe.py` and `python tests/test_interactive.py`.

## Rules of the house

- One change per pull request, with a test. Add a line to `CHANGELOG.md` under `## [Unreleased]`.
- No new dependencies. LF line endings (`.bat`, `.cmd`, `.ps1` are CRLF, see `.gitattributes`).
- FreeCode only uses **free** models: never add a paid model or a feature that spends money.
- Windows is a first-class platform: paths, encodings and shells must work there too.
- Never commit API keys, tokens or `.env` files. If you leak one, revoke it straight away.
- Be kind. The [code of conduct](CODE_OF_CONDUCT.md) applies everywhere in this project.

## How a change gets in

1. **Pick something.** Small fixes: go ahead. New features or big changes: open an issue first and wait for an OK,
   so nobody builds something that can't be merged. Ideas are in `docs/ROADMAP.md`.
2. **Say you're on it.** Comment on the issue. If there is no news for two weeks, someone else may take it.
3. **Fork, branch, pull request.** Nobody pushes to `main` directly. Fill in the pull request template.
4. **Checks must be green**, then the maintainer (@hazemazizi) reviews it. Only the maintainer merges.
5. **Reviews are about the code, not the person.** A pull request can be declined if it doesn't fit the project.

**AI tools are welcome** (this project was built with their help). But you must understand, test and be able to
explain what you submit, and say so in the pull request. Unread AI output will be closed.

**Extra care:** changes to permissions, shell commands, the secret guard, the updater or `.github/` can put users
at risk. Keep them small, explain the risk, and add tests. Report security holes privately: [SECURITY.md](SECURITY.md).

## Code map

`src/freecode/` — `cli.py` (REPL, commands), `agent.py` (agent loop, permissions), `router.py` (model choice
and fallback), `providers.py` (free providers, model discovery), `llm.py` (streaming client), `tools/` (file,
search, shell, web tools), `skills.py`, `secrets_guard.py`, `checkpoints.py`, `team.py`, `server.py`
(`serve --stdio` for the VS Code extension). The README's *How it works* section has a diagram.

By contributing you agree that your contribution is licensed under the MIT license and that you follow the
[code of conduct](CODE_OF_CONDUCT.md).
