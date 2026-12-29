"""Git safety net (plan 16): every turn that changes files leaves a hidden git checkpoint.

Before the first file change (edit or command) of a turn, the working tree is snapshotted with a temporary index
(`GIT_INDEX_FILE=<tmp> git add -A` -> `git write-tree` -> `git commit-tree`) and stored as
`refs/freecode/checkpoints/<n>`. Untracked files are included, `.gitignore`d files are not. The branch, the
staging area (index), the history and the stash are never touched: no `git commit`, `checkout` or `stash`.
`/checkpoints` lists them, `/rollback <n> [path]` restores files (after saving the current state first, so a
rollback can itself be rolled back). The last 50 per repository are kept.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import log

REF_PREFIX = "refs/freecode/checkpoints/"
KEEP = 50
_ENV = {"GIT_AUTHOR_NAME": "FreeCode", "GIT_AUTHOR_EMAIL": "freecode@localhost",
        "GIT_COMMITTER_NAME": "FreeCode", "GIT_COMMITTER_EMAIL": "freecode@localhost",
        "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}


class GitError(Exception):
    pass


class GitCheckpoints:
    def __init__(self, cwd: Path, keep: int = KEEP):
        self.cwd = Path(cwd)
        self.keep = keep
        self._root: Optional[Path] = None
        self._checked = False

    # ------------------------------------------------------------------ git plumbing
    def _git(self, *args: str, index: Optional[str] = None, check: bool = True,
             cwd: Optional[Path] = None) -> bytes:
        git = shutil.which("git")
        if not git:
            raise GitError("git is not installed")
        env = dict(os.environ)
        env.update(_ENV)
        if index:
            env["GIT_INDEX_FILE"] = index
        try:
            # stdin=DEVNULL: never inherit our stdin (in `serve --stdio` it is the protocol pipe, and on Windows a
            # child process blocks on a pipe the parent is reading)
            p = subprocess.run([git, *args], cwd=str(cwd or self._root or self.cwd), env=env,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise GitError(f"git {args[0]}: {e}")
        if check and p.returncode != 0:
            raise GitError(f"git {' '.join(args[:2])}: {p.stderr.decode('utf-8', 'replace').strip()[:300]}")
        return p.stdout

    @property
    def root(self) -> Optional[Path]:
        """Top folder of the git repository, or None when this is not a git repo (or git is missing)."""
        if not self._checked:
            self._checked = True
            try:
                out = self._git("rev-parse", "--show-toplevel", cwd=self.cwd).decode("utf-8", "replace").strip()
                self._root = Path(out) if out else None
            except GitError:
                self._root = None
        return self._root

    @property
    def available(self) -> bool:
        return self.root is not None

    def snapshot_tree(self) -> str:
        """Tree id of the working tree as it is now (tracked + untracked, minus ignored), via a temporary index."""
        git_dir = Path(self._git("rev-parse", "--absolute-git-dir").decode().strip())
        real_index = git_dir / "index"
        tmp = git_dir / f"freecode-index-{os.getpid()}.tmp"
        try:
            if real_index.is_file():
                shutil.copyfile(real_index, tmp)  # a warm start: unchanged files are not hashed again
            self._git("add", "-A", "--", ".", index=str(tmp))
            return self._git("write-tree", index=str(tmp)).decode().strip()
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------------ checkpoints
    def _refs(self) -> List[Tuple[int, str]]:
        out = self._git("for-each-ref", "--format=%(refname) %(objectname)", REF_PREFIX).decode()
        refs = []
        for line in out.splitlines():
            name, _, sha = line.partition(" ")
            num = name[len(REF_PREFIX):]
            if num.isdigit():
                refs.append((int(num), sha))
        return sorted(refs)

    @staticmethod
    def _message(prompt: str, files: List[str], when: Optional[float] = None) -> str:
        p = re.sub(r"\s+", " ", prompt or "").strip()[:80]
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when or time.time()))
        shown = ", ".join(files[:20]) + (f" (+{len(files) - 20} more)" if len(files) > 20 else "")
        return f"FreeCode checkpoint\n\ntime: {stamp}\nprompt: {p}\nfiles: {shown}\n"

    def _commit(self, tree: str, message: str) -> str:
        return self._git("commit-tree", tree, "-m", message).decode().strip()

    def create(self, prompt: str) -> Optional[int]:
        """Save the current state; returns the checkpoint number (None when this is not a git repo)."""
        if not self.available:
            return None
        tree = self.snapshot_tree()
        refs = self._refs()
        n = (refs[-1][0] + 1) if refs else 1
        self._git("update-ref", f"{REF_PREFIX}{n}", self._commit(tree, self._message(prompt, [])))
        self.prune()
        return n

    def finish(self, n: int, prompt: str) -> List[str]:
        """End of a turn: record which files changed since checkpoint n, or drop it when nothing changed."""
        ref = f"{REF_PREFIX}{n}"
        old_tree = self._git("rev-parse", f"{ref}^{{tree}}").decode().strip()
        files = self.changed_files(old_tree, self.snapshot_tree())
        if not files:
            self._git("update-ref", "-d", ref)
            return []
        when = int(self._git("log", "-1", "--format=%ct", ref).decode().strip() or time.time())
        self._git("update-ref", ref, self._commit(old_tree, self._message(prompt, files, when)))
        return files

    def changed_files(self, tree_a: str, tree_b: str) -> List[str]:
        if tree_a == tree_b:
            return []
        out = self._git("diff-tree", "-r", "--name-only", "-z", "--no-renames", tree_a, tree_b)
        return [f for f in out.decode("utf-8", "replace").split("\0") if f]

    def prune(self) -> None:
        refs = self._refs()
        for num, _ in refs[:-self.keep] if len(refs) > self.keep else []:
            self._git("update-ref", "-d", f"{REF_PREFIX}{num}")

    def list(self) -> List[Dict[str, Any]]:
        """Newest first: {n, time (unix), prompt, files}."""
        if not self.available:
            return []
        out = []
        for num, sha in reversed(self._refs()):
            raw = self._git("cat-file", "commit", sha).decode("utf-8", "replace")
            msg = raw.split("\n\n", 1)[1] if "\n\n" in raw else ""
            m = re.search(r"^committer .* (\d+) [+-]\d{4}$", raw, re.M)
            field = {k: v for k, v in re.findall(r"^(prompt|files): ?(.*)$", msg, re.M)}
            out.append({"n": num, "time": int(m.group(1)) if m else 0, "prompt": field.get("prompt", ""),
                        "files": field.get("files", "")})
        return out

    def rollback(self, n: int, path: Optional[str] = None) -> Tuple[Optional[int], List[str]]:
        """Restore the files of checkpoint n (or one file). Saves the current state first and returns
        (that new checkpoint's number, ["restored x", "deleted y", ...])."""
        ref = f"{REF_PREFIX}{n}"
        try:
            target = self._git("rev-parse", f"{ref}^{{tree}}").decode().strip()
        except GitError:
            raise GitError(f"no checkpoint #{n} (see /checkpoints)")
        now_tree = self.snapshot_tree()
        files = self.changed_files(target, now_tree)
        if path:
            want = self._repo_path(path)
            files = [f for f in files if f == want]
            if not files:
                return None, []
        if not files:
            return None, []
        saved = self.create(f"before /rollback {n}" + (f" {path}" if path else ""))
        restored = []
        for f in files:
            dest = self.root / f  # type: ignore[operator]
            try:
                if self._exists_in(ref, f):
                    # --filters: the file as git would check it out (line endings, autocrlf on Windows)
                    data = self._git("cat-file", "--filters", f"{ref}:{f}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                    restored.append(f"restored {f}")
                elif dest.exists():
                    dest.unlink()
                    restored.append(f"deleted {f}")
            except (OSError, GitError) as e:
                restored.append(f"FAILED {f}: {e}")
        return saved, restored

    def _exists_in(self, ref: str, f: str) -> bool:
        git = shutil.which("git") or "git"
        p = subprocess.run([git, "cat-file", "-e", f"{ref}:{f}"], cwd=str(self.root), stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        return p.returncode == 0

    def _repo_path(self, path: str) -> str:
        p = Path(path)
        if not p.is_absolute():
            p = self.cwd / p
        try:
            return Path(os.path.normpath(str(p))).resolve().relative_to(self.root.resolve()).as_posix()  # type: ignore
        except (ValueError, OSError):
            return path.replace("\\", "/")


def age(ts: float) -> str:
    s = max(0, int(time.time() - ts))
    if s < 60:
        return f"{s}s ago"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


def safe(fn: Any, *args: Any, default: Any = None) -> Any:
    """Run a checkpoint operation; a git problem is logged, never breaks a turn."""
    try:
        return fn(*args)
    except GitError as e:
        log(f"git checkpoint: {e}")
        return default
