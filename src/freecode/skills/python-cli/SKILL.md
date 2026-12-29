---
name: python-cli
description: Build or extend a Python command-line tool - argparse/typer layout, packaging, errors, exit codes, tests.
triggers: [cli, command-line, command line, argparse, typer]
---
# Python command-line tool

## Layout
```
pyproject.toml          # [project] name, version, dependencies, [project.scripts] tool = "tool.cli:main"
src/tool/__init__.py
src/tool/cli.py         # argument parsing only; calls into the modules below
src/tool/core.py        # the real work, importable and testable without the CLI
tests/test_core.py
README.md               # install + 3 usage examples
```

## Rules
- Standard library `argparse` unless the project already uses typer/click. Subcommands with
  `add_subparsers(dest="cmd", required=True)`. Every option has `help=`.
- `main(argv=None) -> int`: parse, run, return an exit code (0 ok, 1 failure, 2 bad usage);
  `if __name__ == "__main__": sys.exit(main())`.
- Errors go to stderr as one clear line (`error: file not found: x.csv`), no traceback for expected problems.
  Ctrl+C exits quietly with code 130.
- Output for humans by default, `--json` for scripts when useful. Never print secrets.
- Paths with `pathlib`, files with `encoding="utf-8"`, works on Windows (no shell-only tricks).
- Test `core.py` directly and `main([...])` for the argument handling.
- Run it once for real (`python -m tool --help` and one real command) before you say it works.
