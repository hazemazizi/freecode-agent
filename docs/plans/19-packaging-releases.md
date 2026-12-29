# 19 — Packaging and releases

**Goal:** anyone can install FreeCode in one command, and every version ships as a proper release.

## Design
- `pyproject.toml` (setuptools), package data included (`data/*.json`, `data/*.png`, `skills/**`), entry point
  `freecode = freecode.cli:main`, Python ≥ 3.10, dependencies `rich`, `prompt_toolkit`. Check the PyPI name
  (`freecode-agent`, else `freecode-cli`).
- Install paths documented: `pipx install freecode-agent` (recommended), `pip install`, and the existing
  `install.bat` (clone) path. `install.bat` keeps working.
- Updater (plan 14) supports pip/pipx installs (`pip install -U`), not only git clones.
- `.github/workflows/release.yml` on tags `v*`: run tests → build sdist + wheel → smoke test (install the wheel
  in a fresh venv, `freecode --version`, `freecode -p` against the mock server) → publish to PyPI with
  **Trusted Publishing** (no token; the maintainer links the PyPI project to this repo once) → GitHub Release with the
  CHANGELOG section, the wheel, the `.vsix`, and a Windows zip.
- VS Code: publish the extension to **Open VSX** and the **VS Code Marketplace** from the same workflow (needs
  `OVSX_PAT` / `VSCE_PAT` secrets; skip a target when its secret is missing).
- **Don't publish anything until the maintainer says so (S12, when the repo goes public)**: the workflow runs in dry-run
  mode (`publish: false` input) until then.

## Tests
CI job builds the wheel and runs the smoke test on Windows + Linux; release workflow dry run.
