"""Eval results in the model ranking (plan 22, step 2).

LMArena ratings measure chat votes; the eval suite (`freecode eval --model ...`, plan 10) measures whether a model
can actually do agent work here (edit files, run tests). For each model, the newest results file that ran it gives
its pass rate; with at least MIN_RUNS runs it is blended into the ranking: 70% arena, 30% eval, for task types
where agent work matters (EVAL_TASKS). Results are read from the repository's `evals/results/` and from
`~/.freecode/eval_results/`.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .config import HOME_DIR

RESULT_DIRS: List[Path] = [Path(__file__).resolve().parents[2] / "evals" / "results", HOME_DIR / "eval_results"]
MIN_RUNS = 10
EVAL_WEIGHT = 0.3
EVAL_TASKS = ("coding", "webdev", "data")
# pass rate -> ranking points (the arena's scale: 50 points per standard deviation above the top-100 average)
EVAL_MID, EVAL_SCALE = 0.6, 250.0     # 100% -> +100, 60% -> 0, 20% -> -100


@dataclass
class EvalScore:
    passed: int
    runs: int          # counted runs (skipped ones left out)
    source: str        # results file name
    date: str

    @property
    def rate(self) -> float:
        return self.passed / self.runs if self.runs else 0.0

    @property
    def points(self) -> float:
        return (self.rate - EVAL_MID) * EVAL_SCALE


RECHECK = 30.0  # seconds between looks at the results folders (ranking runs before every prompt)
_cache: Tuple[Optional[tuple], Dict[str, EvalScore]] = (None, {})
_checked = 0.0


def reset() -> None:
    global _cache, _checked
    _cache, _checked = (None, {}), 0.0


def _files() -> List[Path]:
    out: List[Path] = []
    for d in RESULT_DIRS:
        try:
            out += [p for p in d.glob("*.json") if p.is_file()]
        except OSError:
            pass
    return out


def load(files: Optional[List[Path]] = None) -> Dict[str, EvalScore]:
    """model key ("provider:model id") -> its score from the newest results file that ran it."""
    global _cache, _checked
    if files is None and _cache[0] is not None and time.time() - _checked < RECHECK:
        return _cache[1]
    _checked = time.time()
    files = _files() if files is None else files
    try:
        sig = tuple(sorted((str(p), p.stat().st_mtime) for p in files))
    except OSError:
        sig = None
    if sig is not None and sig == _cache[0]:
        return _cache[1]
    found: Dict[str, Tuple[Tuple[str, str], EvalScore]] = {}
    for p in files:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        date = str(data.get("date") or "")
        per: Dict[str, List[int]] = {}
        for r in data.get("runs") or []:
            if not isinstance(r, dict) or not r.get("model") or r.get("status") not in ("pass", "fail"):
                continue
            c = per.setdefault(str(r["model"]), [0, 0])
            c[0] += r["status"] == "pass"
            c[1] += 1
        for key, (passed, runs) in per.items():
            order = (date, p.name)
            if key not in found or order > found[key][0]:
                found[key] = (order, EvalScore(passed, runs, p.name, date))
    result = {k: v for k, (_, v) in found.items()}
    _cache = (sig, result)
    return result


def get(model_key: str) -> Optional[EvalScore]:
    return load().get(model_key)


def blend(value: float, score: Optional[EvalScore], task: str) -> float:
    """The ranking value with the eval pass rate mixed in (only with enough runs, only for agent-heavy tasks)."""
    if score is None or score.runs < MIN_RUNS or task not in EVAL_TASKS:
        return value
    return (1.0 - EVAL_WEIGHT) * value + EVAL_WEIGHT * score.points


def describe(score: Optional[EvalScore]) -> str:
    if score is None:
        return "-"
    note = "" if score.runs >= MIN_RUNS else f", < {MIN_RUNS} runs: not used"
    return f"{score.rate:.0%} of {score.runs}{note}"
