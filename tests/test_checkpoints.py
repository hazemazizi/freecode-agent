"""Tests for the git safety net (plan 16): a hidden checkpoint per turn, branch / index / history untouched,
rollback of all files and of one file, undoing a rollback, pruning, non-git folders.
Run: python tests/test_checkpoints.py   (needs git; no network)"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-cp-")
os.environ["FREECODE_HOME"] = TMP_HOME
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
for k in ("NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY"):
    os.environ.pop(k, None)

from freecode.checkpoints import REF_PREFIX, GitCheckpoints  # noqa: E402

PASS = [0]


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=str(repo), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=True).stdout.decode("utf-8", "replace")


def make_repo() -> Path:
    repo = Path(tempfile.mkdtemp(prefix="freecode-repo-"))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "core.autocrlf", "false")
    (repo / "app.py").write_text("print('v1')\n", encoding="utf-8")
    (repo / ".gitignore").write_text("secret.log\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first")
    (repo / "app.py").write_text("print('v1 staged')\n", encoding="utf-8")
    git(repo, "add", "app.py")                                   # something staged ...
    (repo / "notes.txt").write_text("untracked notes\n", encoding="utf-8")  # ... and something untracked
    (repo / "secret.log").write_text("ignored\n", encoding="utf-8")
    return repo


def state(repo):
    """Everything a checkpoint must never change: branch, HEAD, index, stash, status."""
    return (git(repo, "rev-parse", "--abbrev-ref", "HEAD"), git(repo, "rev-parse", "HEAD"),
            git(repo, "ls-files", "-s"), git(repo, "stash", "list"), git(repo, "status", "--porcelain"))


def test_checkpoint_and_rollback():
    repo = make_repo()
    before = state(repo)
    gc = GitCheckpoints(repo)
    ok(gc.available, "a git repo")
    n = gc.create("make app.py print v2")
    ok(n == 1, "checkpoint #1")
    ok(state(repo) == before, "branch, HEAD, index, stash and status are untouched")
    ok(git(repo, "log", "--format=%H").count("\n") == 1, "no commit on the branch")
    # the turn changes files
    (repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
    (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "notes.txt").unlink()
    files = gc.finish(n, "make app.py print v2")
    ok(sorted(files) == ["app.py", "new.py", "notes.txt"], f"changed files recorded ({files})")
    rows = gc.list()
    ok(rows and rows[0]["n"] == 1 and "app.py" in rows[0]["files"] and rows[0]["prompt"].startswith("make app"),
       f"/checkpoints shows it ({rows})")
    ok(subprocess.run(["git", "cat-file", "-e", f"{REF_PREFIX}1:secret.log"], cwd=str(repo),
                      stderr=subprocess.DEVNULL).returncode != 0,
       ".gitignore'd files are not in the checkpoint")
    ok(subprocess.run(["git", "cat-file", "-e", f"{REF_PREFIX}1:notes.txt"], cwd=str(repo)).returncode == 0,
       "untracked files are in the checkpoint")

    # rollback of one file
    saved, restored = gc.rollback(1, "app.py")
    ok(restored == ["restored app.py"] and (repo / "app.py").read_text() == "print('v1 staged')\n",
       f"one file restored ({restored})")
    ok((repo / "new.py").exists(), "other files untouched by a one-file rollback")
    ok(saved == 2, "the state before the rollback was saved as #2")
    # rollback of everything
    saved, restored = gc.rollback(1)
    ok(not (repo / "new.py").exists() and (repo / "notes.txt").read_text() == "untracked notes\n",
       f"all files restored: new file deleted, deleted file back ({restored})")
    ok(saved == 3, "saved as #3")
    # undo the rollback
    _, restored = gc.rollback(3)
    ok((repo / "new.py").exists() and not (repo / "notes.txt").exists()
       and (repo / "app.py").read_text() == "print('v1 staged')\n", f"rollback undone ({restored})")
    ok(git(repo, "ls-files", "-s") == before[2] and git(repo, "rev-parse", "HEAD") == before[1],
       "index and HEAD still untouched after rollbacks")
    _, restored = gc.rollback(3)
    ok(restored == [], "rolling back to the current state does nothing")
    try:
        gc.rollback(99)
        ok(False, "unknown checkpoint")
    except Exception as e:
        ok("no checkpoint #99" in str(e), "unknown checkpoint number is reported")
    # nothing changed during a turn: no checkpoint kept
    m = gc.create("just looking")
    ok(gc.finish(m, "just looking") == [] and all(r["n"] != m for r in gc.list()), "unchanged turn: dropped")


def test_pruning():
    repo = make_repo()
    gc = GitCheckpoints(repo, keep=3)
    for i in range(5):
        (repo / "app.py").write_text(f"print({i})\n", encoding="utf-8")
        gc.create(f"turn {i}")
    ok([r["n"] for r in gc.list()] == [5, 4, 3], f"only the last 3 kept ({[r['n'] for r in gc.list()]})")


def test_not_a_repo():
    folder = Path(tempfile.mkdtemp(prefix="freecode-nogit-"))
    gc = GitCheckpoints(folder)
    ok(not gc.available and gc.create("x") is None and gc.list() == [], "a plain folder: no checkpoints, no error")


def test_agent_turn_creates_checkpoint():
    import mock_server
    from freecode import cli
    srv = mock_server.start()
    repo = make_repo()
    before = state(repo)
    (Path(TMP_HOME) / "config.json").write_text(json.dumps({
        "model": "mock:mock-agent", "scout": False, "health_check": False, "update_check": False, "routing": "off",
        "auto_check": "off", "providers": {"mock": {"base_url": f"http://127.0.0.1:{srv.server_address[1]}/v1",
                                                    "api_key": "t", "key_envs": ["MOCK_KEY"]},
                                           "ollama": {"enabled": False}}}))
    app = cli.App(cli.build_parser().parse_args(["--cwd", str(repo), "--yolo"]))
    app.ensure_models(allow_setup=False)
    infos = []
    app.ui.info = infos.append
    app.agent.run_turn("create hello.py that prints hello")   # the mock model writes, runs and edits hello.py
    rows = app.agent.git_checkpoints().list()
    ok(len(rows) == 1 and "hello.py" in rows[0]["files"], f"one checkpoint for the turn ({rows})")
    ok(app.agent.last_checkpoint == rows[0]["n"] and any("checkpoint #" in i for i in infos),
       "the turn summary names the checkpoint")
    ok(state(repo)[:4] == before[:4], "branch, HEAD, index and stash untouched by the turn's checkpoint")
    app.agent.run_turn("what does hello.py do? hello")
    rows2 = app.agent.git_checkpoints().list()
    ok(len(rows2) in (1, 2), "a second turn gets its own checkpoint only if it changed files")
    # /rollback from the REPL command
    app.ui.ask_yes_no = lambda q: True
    app.handle_command(f"/rollback {rows[0]['n']}")
    ok(not (repo / "hello.py").exists(), "/rollback restores the state before the turn")
    app.handle_command("/checkpoints")
    srv.shutdown()

    plain = Path(tempfile.mkdtemp(prefix="freecode-nogit-"))
    app2 = cli.App(cli.build_parser().parse_args(["--cwd", str(plain), "--yolo"]))
    notes = []
    app2.ui.info = notes.append
    app2.handle_command("/checkpoints")
    ok(any("git init" in n for n in notes), "not a git repo: hint to run git init")


TESTS = (test_checkpoint_and_rollback, test_pruning, test_not_a_repo, test_agent_turn_creates_checkpoint)

if __name__ == "__main__":
    if not shutil.which("git"):
        print("git not installed - skipping")
        sys.exit(0)
    fails = 0
    for t in TESTS:
        try:
            t()
            print("ok  ", t.__name__)
        except Exception as e:
            import traceback
            traceback.print_exc()
            fails += 1
            print("FAIL", t.__name__, e)
    print(f"{PASS[0]} checks passed" + (f", {fails} tests FAILED" if fails else ""))
    sys.exit(1 if fails else 0)
