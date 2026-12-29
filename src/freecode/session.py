"""Conversation persistence (~/.freecode/sessions)."""
from __future__ import annotations

import datetime
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import SESSIONS_DIR, ensure_dirs


class Session:
    def __init__(self, cwd: Path, sid: Optional[str] = None):
        self.id = sid or (datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
        self.cwd = str(cwd)
        self.title = ""
        self.created = time.time()
        self.messages: List[Dict[str, Any]] = []
        self.todos: List[Dict[str, str]] = []
        self.usage = {"prompt": 0, "completion": 0, "requests": 0}
        self.scrub: Optional[Callable[[Any], Any]] = None  # secret guard: what is written to disk has no secrets

    @property
    def path(self) -> Path:
        return SESSIONS_DIR / f"{self.id}.json"

    def save(self) -> None:
        if not self.messages:
            return
        ensure_dirs()
        messages, title = self.messages, self.title
        if self.scrub is not None:
            messages, title = self.scrub(messages), self.scrub(title)
        data = {"id": self.id, "cwd": self.cwd, "title": title, "created": self.created,
                "updated": time.time(), "messages": messages, "todos": self.todos, "usage": self.usage}
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(str(tmp), str(self.path))
        except OSError:
            pass

    @classmethod
    def load(cls, path: Path) -> "Session":
        data = json.loads(path.read_text(encoding="utf-8"))
        s = cls(Path(data.get("cwd", ".")), data.get("id"))
        s.title = data.get("title", "")
        s.created = data.get("created", time.time())
        s.messages = data.get("messages", [])
        s.todos = data.get("todos", [])
        s.usage = data.get("usage", s.usage)
        return s


def list_sessions(cwd: Optional[Path] = None, limit: int = 20) -> List[Dict[str, Any]]:
    ensure_dirs()
    out = []
    files = sorted(SESSIONS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files[:300]:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if cwd is not None and os.path.normcase(data.get("cwd", "")) != os.path.normcase(str(cwd)):
            continue
        n_user = sum(1 for m in data.get("messages", []) if m.get("role") == "user")
        out.append({"path": f, "id": data.get("id"), "title": data.get("title") or "(untitled)",
                    "updated": data.get("updated", f.stat().st_mtime), "turns": n_user, "cwd": data.get("cwd")})
        if len(out) >= limit:
            break
    return out
