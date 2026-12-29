# FreeCode roadmap

Ideas for what to build next. Want to take one? Open an issue first, so we can agree on the design
(see [CONTRIBUTING.md](https://github.com/hazemazizi/freecode-agent/blob/main/CONTRIBUTING.md)).

## Bigger features

1. **Company / self-hosted mode**: one shared config (`--config` / `FREECODE_CONFIG`) pointing at the
   company's own model server (vLLM, Ollama), web tools switchable off, audit log of every file edit and
   command (JSONL).
2. **Private folders**: mark a project as private → only local/self-hosted models are used for it.
3. **Scout for companies**: report new open-weight models with business-friendly licenses (MIT, Apache 2.0)
   and their benchmark ranks, as candidates to deploy.
4. **VS Code extension or web UI.** The extension is done (2.0.0, plan 09); next: publish it on the
   Marketplace, a test inside a real VS Code (`@vscode/test-electron`), a web UI on the same `serve --stdio`
   protocol.

## Self-improvement queue

The `self-improve` workflow (plan 12, [docs/self-improve.md](self-improve.md)) takes the first unchecked
item here when no issue labelled `self-improve` is open, and ticks it in its pull request. Keep items small
(one evening's work, well under 300 changed lines) and concrete. Add a line, or label an issue `self-improve`.

- [ ] `freecode models --json`: print the usable free models as JSON (id, provider, score, context) instead of the table, and add a test.
- [ ] `freecode doctor`: also print the Python version and the FreeCode install folder at the top, and add a test.
