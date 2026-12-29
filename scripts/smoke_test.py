"""Smoke test for a built FreeCode wheel (plan 19): install it in a fresh venv and check that it really works.

    python scripts/smoke_test.py dist            # the newest *.whl in dist/

1. a fresh virtual environment + `pip install <wheel>` (dependencies from PyPI)
2. `freecode --version` prints the wheel's version
3. the package data is there: built-in skills, benchmark ratings, prompt variants
4. `freecode -p "..."` answers through a local fake LLM server (tests/mock_server.py, no API key needed)
Exit code 0 = everything passed.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd, **kw) -> str:
    print("$", " ".join(str(c) for c in cmd), flush=True)
    p = subprocess.run([str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=600, **kw)
    print(p.stdout.strip()[-3000:], flush=True)
    if p.returncode != 0:
        raise SystemExit(f"FAILED (exit {p.returncode}): {' '.join(str(c) for c in cmd)}")
    return p.stdout


def main(argv) -> int:
    target = Path(argv[1] if len(argv) > 1 else ROOT / "dist")
    wheel = max(target.glob("*.whl"), key=lambda p: p.stat().st_mtime) if target.is_dir() else target
    version = wheel.name.split("-")[1]
    work = Path(tempfile.mkdtemp(prefix="freecode-smoke-"))
    venv = work / "venv"
    run([sys.executable, "-m", "venv", venv])
    bindir = venv / ("Scripts" if os.name == "nt" else "bin")
    py, exe = bindir / ("python.exe" if os.name == "nt" else "python"), bindir / ("freecode.exe" if os.name == "nt"
                                                                                  else "freecode")
    run([py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", wheel])
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k != "PYTHONPATH"}
    env.update({"FREECODE_HOME": str(work / "home"), "PYTHONUTF8": "1", "NO_PROXY": "127.0.0.1,localhost",
                "no_proxy": "127.0.0.1,localhost"})
    out = run([exe, "--version"], env=env, cwd=str(work))
    if version not in out:
        raise SystemExit(f"FAILED: `freecode --version` does not show {version}")
    check = ("from pathlib import Path; from freecode import skills, variants; from freecode.ratings import Ratings; "
             "import freecode; s = skills.discover(Path('.')); assert 'site-packages' in freecode.__file__, "
             "freecode.__file__; assert len(s) >= 7, sorted(s); assert Ratings.load().available; "
             "assert 'team' in variants.names(); print('package data ok:', len(s), 'skills')")
    run([py, "-c", check], env=env, cwd=str(work))

    sys.path.insert(0, str(ROOT / "tests"))
    import mock_server  # a local OpenAI-compatible fake LLM
    srv = mock_server.start()
    (work / "home").mkdir(exist_ok=True)
    (work / "home" / "config.json").write_text(json.dumps({
        "model": "mock:mock-agent", "scout": False, "health_check": False, "update_check": False,
        "providers": {"mock": {"base_url": f"http://127.0.0.1:{srv.server_address[1]}/v1", "api_key": "t",
                               "key_envs": ["MOCK_KEY"]}, "ollama": {"enabled": False}}}))
    proj = work / "proj"
    proj.mkdir()
    out = run([exe, "-p", "say smoke test", "--cwd", proj, "--yolo"], env=env, cwd=str(work))
    srv.shutdown()
    if "You said: say smoke test" not in out:
        raise SystemExit("FAILED: `freecode -p` did not answer through the fake LLM")
    print(f"\nSMOKE TEST PASSED: {wheel.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
