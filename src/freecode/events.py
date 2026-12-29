"""Failure reports (plan 13, part A): what went wrong in real use, logged locally to ~/.freecode/events.jsonl.

Only kinds and short context are logged - never prompts, answers or code. Kinds: crash (exception type and the
FreeCode line it came from), tool_error (tool + a scrubbed one-line error signature), loop (same tool call 3x),
gave_up (a turn that ended without finishing: max steps, empty answers, check still failing, no model), undo
(/undo right after a turn: the user was unhappy), fallback_storm (3+ model switches for one request).
`freecode report` groups the last 30 days into a top-10 list; `--issue` drafts GitHub issues (labelled
`self-improve`, for the maintainer to review and post) that feed the self-improvement loop (plan 12).

Logging never raises: a broken log must not break the app.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import threading
import time
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import __version__
from .config import HOME_DIR

EVENTS_FILE = HOME_DIR / "events.jsonl"
REPORTS_DIR = HOME_DIR / "reports"
MAX_BYTES = 2_000_000          # past this, the oldest half of the log is dropped
REPORT_MARKER = "<!-- freecode-report -->"  # selfimprove.REPORT_MARKER: the loop's "failure report" source
KINDS = ("crash", "tool_error", "loop", "gave_up", "undo", "fallback_storm")
ENABLED = [True]               # the `events_log` setting (cli.App sets it)
_lock = threading.Lock()


def scrub(text: Any, limit: int = 100) -> str:
    """A short signature without user content: first line, quoted text / paths / numbers replaced."""
    s = str(text or "").strip().splitlines()[0] if str(text or "").strip() else ""
    s = re.sub(r"(['\"`]).*?\1", r"\1…\1", s)
    s = re.sub(r"(?:[A-Za-z]:)?[\\/]?(?:[\w.~-]+[\\/])+[\w.-]*", "<path>", s)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", "N", s)
    s = re.sub(r"\s+", " ", s)
    return s[:limit]


def where(tb: Any) -> str:
    """The innermost frame inside FreeCode (`agent.py:123 run_turn`), else the innermost frame."""
    frames = traceback.extract_tb(tb) if tb is not None else []
    ours = [f for f in frames if "/freecode/" in f.filename.replace("\\", "/")] or frames
    if not ours:
        return "?"
    f = ours[-1]
    return f"{os.path.basename(f.filename)}:{f.lineno} {f.name}"


def log_event(kind: str, **context: Any) -> None:
    if not ENABLED[0]:
        return
    try:
        rec: Dict[str, Any] = {"ts": _dt.datetime.now().isoformat(timespec="seconds"), "kind": str(kind),
                               "version": __version__}
        for k, v in context.items():
            if v is None or v == "":
                continue
            if isinstance(v, (list, tuple)):
                v = [str(x)[:80] for x in list(v)[:10]]
            elif not isinstance(v, (int, float, bool)):
                v = str(v)[:160]
            rec[k] = v
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with _lock:
            EVENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(EVENTS_FILE, "a", encoding="utf-8") as f:
                f.write(line)
            if EVENTS_FILE.stat().st_size > MAX_BYTES:
                lines = EVENTS_FILE.read_text(encoding="utf-8", errors="replace").splitlines(True)
                tmp = EVENTS_FILE.with_suffix(".tmp")
                tmp.write_text("".join(lines[len(lines) // 2:]), encoding="utf-8")
                tmp.replace(EVENTS_FILE)
    except Exception:
        pass


def log_crash(exc: BaseException, context: str = "") -> None:
    try:
        log_event("crash", error=type(exc).__name__, at=where(exc.__traceback__), context=context)
    except Exception:
        pass


def tool_error(tool: str, error: Any, model: Optional[str] = None) -> None:
    log_event("tool_error", tool=tool, error=scrub(error), model=model)


# ------------------------------------------------------------------ report
def load(path: Optional[Path] = None, days: int = 30, now: Optional[float] = None) -> List[Dict[str, Any]]:
    path = path or EVENTS_FILE
    cutoff = _dt.datetime.fromtimestamp((now or time.time()) - days * 86400)
    out = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            ev = json.loads(line)
            if _dt.datetime.fromisoformat(ev["ts"]) >= cutoff:
                out.append(ev)
        except (ValueError, KeyError, TypeError):
            continue
    return out


def signature(ev: Dict[str, Any]) -> str:
    kind = ev.get("kind", "?")
    if kind == "crash":
        return f"{ev.get('error', '?')} at {ev.get('at', '?')}"
    if kind == "tool_error":
        return f"{ev.get('tool', '?')}: {ev.get('error', '?')}"
    if kind == "loop":
        return f"same {ev.get('tool', '?')} call repeated"
    if kind == "gave_up":
        return str(ev.get("reason", "?"))
    if kind == "fallback_storm":
        return "many model switches for one request"
    if kind == "undo":
        return "user undid the turn's changes"
    return kind


def group(events: Iterable[Dict[str, Any]], top: int = 10) -> List[Dict[str, Any]]:
    """Top groups by count: [{kind, signature, count, first, last, models, versions}]."""
    groups: Dict[tuple, Dict[str, Any]] = {}
    for ev in events:
        key = (ev.get("kind", "?"), signature(ev))
        g = groups.setdefault(key, {"kind": key[0], "signature": key[1], "count": 0, "first": ev.get("ts", ""),
                                    "last": "", "models": Counter(), "versions": Counter(), "example": ev})
        g["count"] += 1
        g["first"] = min(g["first"], ev.get("ts", "")) or ev.get("ts", "")
        g["last"] = max(g["last"], ev.get("ts", ""))
        if ev.get("model"):
            g["models"][ev["model"]] += 1
        g["versions"][ev.get("version", "?")] += 1
    return sorted(groups.values(), key=lambda g: (g["count"], g["last"]), reverse=True)[:top]


def report_text(groups: List[Dict[str, Any]], days: int = 30) -> str:
    if not groups:
        return f"No problems logged in the last {days} days ({EVENTS_FILE})."
    lines = [f"Top problems, last {days} days:", ""]
    for i, g in enumerate(groups, 1):
        models = ", ".join(m.split("/")[-1] for m, _ in g["models"].most_common(2))
        lines.append(f"{i:>2}. {g['count']:>4}x  {g['kind']:<14} {g['signature']}"
                     + (f"  [{models}]" if models else "") + f"  (last {g['last'][:10]})")
    return "\n".join(lines)


def issue_draft(g: Dict[str, Any], days: int = 30) -> Dict[str, str]:
    title = f"Failure report: {g['kind']} - {g['signature']}"[:110]
    example = {k: v for k, v in g["example"].items() if k != "ts"}
    models = ", ".join(f"{m} ({n})" for m, n in g["models"].most_common(5)) or "-"
    versions = ", ".join(f"{v} ({n})" for v, n in g["versions"].most_common(3))
    body = (f"{REPORT_MARKER}\nDrafted by `freecode report --issue` from the local failure log "
            f"(no prompts or code, only kinds and context).\n\n"
            f"- **What:** {g['kind']} — `{g['signature']}`\n- **How often:** {g['count']} times in the last "
            f"{days} days (first {g['first'][:10]}, last {g['last'][:10]})\n- **Models:** {models}\n"
            f"- **FreeCode versions:** {versions}\n\nExample event:\n```json\n{json.dumps(example, indent=1)}\n```\n\n"
            "**Wanted:** find the cause and make FreeCode handle this case (a fix or a clearer message), with a "
            "test that reproduces it.\n")
    return {"title": title, "body": body}


def write_drafts(groups: List[Dict[str, Any]], out_dir: Path, days: int = 30, n: int = 3) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    stamp = _dt.date.today().isoformat()
    for i, g in enumerate(groups[:n], 1):
        d = issue_draft(g, days)
        slug = re.sub(r"[^a-z0-9]+", "-", d["title"].lower()).strip("-")[:50]
        p = out_dir / f"{stamp}-{i}-{slug}.md"
        p.write_text(d["body"], encoding="utf-8")
        (p.with_suffix(".title")).write_text(d["title"], encoding="utf-8")
        paths.append(p)
    return paths


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="freecode report",
                                description="What went wrong in the last days (from ~/.freecode/events.jsonl).")
    p.add_argument("--days", type=int, default=30, help="look back this many days (default 30)")
    p.add_argument("--top", type=int, default=10, help="show this many groups (default 10)")
    p.add_argument("--issue", action="store_true",
                   help="draft GitHub issues (label self-improve) for the top 3, to review and post yourself")
    p.add_argument("--out", help=f"folder for the drafts (default {REPORTS_DIR})")
    args = p.parse_args(argv)
    groups = group(load(days=args.days), args.top)
    print(report_text(groups, args.days))
    if args.issue and groups:
        paths = write_drafts(groups, Path(args.out) if args.out else REPORTS_DIR, args.days)
        print("\nIssue drafts (nothing was posted). Read each one, then post it with:")
        for path in paths:
            title = path.with_suffix(".title").read_text(encoding="utf-8").replace('"', "'")
            print(f'  gh issue create --label self-improve --title "{title}" --body-file "{path}"')
    return 0
