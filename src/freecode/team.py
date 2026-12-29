"""Planner + worker (plan 17): a strong model plans, a fast model does the work.

`planner_worker` setting: "off" | "auto" | "on" (`/team`); `/plan-do <task>` uses it for one task.
- Planner = the best model for the task (benchmark ratings + the learning router's reliability). It explores
  the project with read-only tools and writes a numbered plan with files and acceptance checks.
- Worker = the fastest reliable model with spare daily quota. It gets the plan (+ the project map, as always)
  and does the work with all tools; the auto-check runs as usual.
- Review: the planner checks the diff once (`planner_review`, default on): "OK" or a short list of fixes that
  the worker applies (one round).
Both choices skip models that are dead, retired, cooling down, out of daily quota or "no longer free" and every
request keeps the `max_response_seconds` limit (the router does both). With fewer than two usable models, or
when the planner cannot answer, the task runs in the normal single-model mode.
"""
from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any, Dict, List, Optional, Tuple

from . import modelstats, quota
from .providers import SPEEDY, ModelInfo

MODES = ("off", "auto", "on")
TEAM_TASKS = ("coding", "webdev", "data")
FILE_RX = re.compile(r"[\w./\\-]+\.(?:py|js|mjs|cjs|ts|tsx|jsx|html|css|scss|json|md|go|rs|java|cs|php|rb|kt|swift|"
                     r"c|cc|cpp|h|hpp|vue|svelte|yml|yaml|toml|sql|sh|ps1)\b", re.I)

PLAN_PROMPT = """You are the PLANNER. A faster worker model will carry out your plan, so make it precise.
Explore the project with your read-only tools (list_dir, glob, grep, read_file) as much as you need. Do not
change anything. Then reply with ONLY the plan, in this form:

PLAN
1. <step: what to do, in which file(s), with the names of the functions / components involved>
2. ...
FILES: <every file to create or change>
CHECKS: <how to verify the result: commands to run, behaviour to see>

Keep it to at most 8 steps. The user's task:

{task}
"""

WORK_PROMPT = """{task}

---
A planner model ({planner}) explored the project and wrote this plan. Follow it step by step with your tools,
keep your todo list in sync with it, and run the CHECKS at the end. If a step turns out to be wrong, adapt it
and say why.

{plan}"""

REVIEW_PROMPT = """You are reviewing a change made by another model for this task:

{task}

The plan was:
{plan}

The diff of the change:
{diff}

If the change does the task correctly and completely, reply with exactly: OK
Otherwise reply with a numbered list of at most 5 concrete fixes (file + what to change). Nothing else."""


def mode(cfg: Dict[str, Any]) -> str:
    m = str(cfg.get("planner_worker", "off") or "off").lower()
    return m if m in MODES else "off"


def is_big(text: str, task: Optional[str], repo_map: str = "") -> bool:
    """`auto`: coding / web / data tasks that are long or touch several files."""
    if task not in TEAM_TASKS:
        return False
    if len(text) > 400:
        return True
    files = {f.replace("\\", "/").lower() for f in FILE_RX.findall(text)}
    if len(files) >= 3:
        return True
    # files of the project map named in the prompt ("the router", "cli and agent"): several = a multi-file change
    words = {w.lower() for w in re.findall(r"[A-Za-z_][\w-]{2,}", text)}
    paths = [ln.strip() for ln in repo_map.splitlines() if ln.strip() and not ln[0].isspace() and " " not in ln.strip()]
    hits = {p for p in paths if PurePath(p).stem.lower() in words}
    return len(hits) >= 3


def short(c: Any) -> str:
    return c.id.split("/")[-1].replace(":free", "")


def choose(mm: Any, ratings: Any, task: Optional[str]) -> Optional[Tuple[ModelInfo, ModelInfo]]:
    """(planner, worker) from the models that can answer right now, or None (single-model mode)."""
    usable: List[ModelInfo] = []
    seen = set()
    for c in mm.chain():
        if mm.usable(c) and c.key not in seen:
            seen.add(c.key)
            usable.append(c)
    if len(usable) < 2:
        return None
    planner = usable[0]
    if ratings is not None and getattr(ratings, "available", False):
        from .ratings import recommend
        rec = recommend(usable, ratings, task or "coding", None)
        if rec.best is not None:
            planner = rec.best.cand

    def worker_score(c: ModelInfo) -> float:
        rel = modelstats.reliability(c.key, task)
        left = quota.left(c.provider, mm.cfg, mm.specs)
        s = float(c.score) / 4.0                          # built-in quality, a little
        s += 30.0 if SPEEDY.search(c.id) else 0.0         # fast models
        s += 40.0 * (rel if rel is not None else 0.9)     # reliable on your tasks
        if left is not None and left < 30:
            s -= 40.0                                     # little quota left today
        if c.provider == planner.provider:
            s -= 5.0                                      # spread the load over providers' rate limits
        return s

    others = [c for c in usable if c.key != planner.key and c.id != planner.id]
    if not others:
        return None
    worker = max(others, key=worker_score)
    return planner, worker


def requests_line(before: Dict[str, int], after: Dict[str, int]) -> str:
    used = [(k, after.get(k, 0) - before.get(k, 0)) for k in after]
    used = [(k, n) for k, n in used if n > 0]
    return " · ".join(f"{k.split(':', 1)[-1].split('/')[-1]} {n}" for k, n in sorted(used, key=lambda x: -x[1]))


def is_ok(verdict: str) -> bool:
    v = (verdict or "").strip().strip("*`.").upper()
    return v == "OK" or v.startswith("OK\n") or v.startswith("OK ") or v.startswith("OK.")
