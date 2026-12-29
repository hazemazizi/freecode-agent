"""Benchmark ratings (LMArena leaderboards) and how they map to the models FreeCode can use.

Ratings come from ~/.freecode/ratings.json (refreshed by the scout) or, before the first scout run, from the
snapshot bundled in freecode/data/arena_snapshot.json.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import HOME_DIR

RATINGS_FILE = HOME_DIR / "ratings.json"
SNAPSHOT_FILE = Path(__file__).resolve().parent / "data" / "arena_snapshot.json"
ALIASES_FILE = Path(__file__).resolve().parent / "data" / "model_aliases.json"
USER_ALIASES_FILE = HOME_DIR / "model_aliases.json"


def load_aliases() -> Dict[str, str]:
    """Model id -> leaderboard name for names that don't match automatically (bundled, then the user's file)."""
    out: Dict[str, str] = {}
    for f in (ALIASES_FILE, USER_ALIASES_FILE):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = data.get("aliases", data) if isinstance(data, dict) else {}
        out.update({str(k).lower(): str(v) for k, v in items.items() if isinstance(v, str) and k != "about"})
    return out

BOARD_TITLES = {
    "overall": "Overall",
    "coding": "Coding",
    "writing": "Writing, literature & language",
    "creative_writing": "Creative writing",
    "instruction_following": "Instruction following",
    "math": "Math",
    "longer_query": "Long requests",
    "webdev": "Web development",
    "vision": "Vision",
}

# task type -> label + LMArena boards and their weights
TASKS: Dict[str, Dict[str, Any]] = {
    "coding": {"label": "Coding", "boards": {"coding": 1.0}},
    "webdev": {"label": "Web UI / front-end", "boards": {"webdev": 0.7, "coding": 0.3}},
    "writing": {"label": "Writing documents",
                "boards": {"writing": 0.45, "creative_writing": 0.2, "instruction_following": 0.2,
                           "longer_query": 0.15}},
    "math": {"label": "Math & reasoning", "boards": {"math": 1.0}},
    "data": {"label": "Data analysis", "boards": {"math": 0.5, "coding": 0.5}},
    "general": {"label": "Questions & explanations", "boards": {"overall": 1.0}},
    "vision": {"label": "Images", "boards": {"vision": 1.0}},
}

# variant words that don't change which model it is ("latest" is NOT here: "mistral-large-latest" is ambiguous)
_DROP = {"max", "high", "medium", "low", "minimal", "thinking", "reasoning", "instruct", "chat", "preview", "exp",
         "it", "nvfp4", "fp8", "fp4", "bf16", "vertex", "text", "versatile", "free", "hf", "online",
         "default", "nothink", "agent"}
_VENDORS = ("nvidia-", "meta-", "google-", "mistralai-", "zai-", "z-ai-", "moonshotai-", "deepseek-ai-", "openai-",
            "qwen-", "alibaba-", "microsoft-", "ibm-")


def normalize(name: str) -> str:
    s = name.lower().strip()
    s = s.split("/")[-1]
    s = s.split(":")[0]
    s = re.sub(r"\(.*?\)", " ", s)
    s = s.replace("_", "-").replace(" ", "-")
    s = re.sub(r"qwen-(\d)", r"qwen\1", s)
    s = re.sub(r"-(\d{8}|\d{4}-\d{2}-\d{2}|\d{4})(?=-|$)", "", s)
    parts = [p for p in s.split("-") if p and p not in _DROP]
    return "-".join(parts)


def match_keys(name: str) -> List[str]:
    base = normalize(name)
    keys = [base]
    for v in _VENDORS:
        if base.startswith(v):
            keys.append(base[len(v):])
    return keys


def _tokens(name: str) -> set:
    return set(t for t in re.split(r"[^a-z0-9.]+", name.lower()) if t)


@dataclass
class BoardHit:
    board: str
    name: str        # leaderboard row name, e.g. "kimi-k3-max"
    rating: float
    rank: int
    total: int
    votes: Optional[int] = None


@dataclass
class TaskScore:
    task: str
    score: Optional[float]                 # weighted board-normalized points (see Ratings.points), None = no data
    hits: List[BoardHit] = field(default_factory=list)
    approx: bool = False                   # True when only the overall board matched

    def primary(self) -> Optional[BoardHit]:
        boards = list(TASKS[self.task]["boards"])
        for b in boards:
            for h in self.hits:
                if h.board == b:
                    return h
        return self.hits[0] if self.hits else None


class Ratings:
    def __init__(self, data: Dict[str, Any]):
        self.data = data or {}
        self.source = self.data.get("source", "LMArena")
        self.fetched = str(self.data.get("fetched", ""))[:10]
        self.boards: Dict[str, Dict[str, Any]] = self.data.get("boards", {})
        self._index: Dict[str, Dict[str, List[list]]] = {}
        self._cache: Dict[Tuple[str, str], Optional[BoardHit]] = {}
        self._stat_cache: Dict[str, Tuple[float, float]] = {}
        self.aliases = load_aliases()
        for bkey, board in self.boards.items():
            idx: Dict[str, List[list]] = {}
            for row in board.get("rows", []):
                for k in match_keys(str(row[0])):
                    idx.setdefault(k, []).append(row)
            self._index[bkey] = idx

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls) -> "Ratings":
        best: Dict[str, Any] = {}
        for f in (RATINGS_FILE, SNAPSHOT_FILE):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if d.get("boards") and str(d.get("fetched", "")) > str(best.get("fetched", "")):
                best = d
        return cls(best)

    @property
    def available(self) -> bool:
        return bool(self.boards)

    # ------------------------------------------------------------------ lookups
    def hit(self, model_id: str, board: str) -> Optional[BoardHit]:
        key = (model_id, board)
        if key in self._cache:
            return self._cache[key]
        idx = self._index.get(board) or {}
        rows: List[list] = []
        low = model_id.lower()
        alias = self.aliases.get(low) or self.aliases.get(low.split("/")[-1]) or self.aliases.get(normalize(model_id))
        for k in match_keys(alias or model_id):
            rows += idx.get(k, [])
        if alias:
            model_id = alias  # pick the row by the alias' words below
        result = None
        if rows:
            want = _tokens(model_id.split("/")[-1].split(":")[0])
            uniq = {r[0]: r for r in rows}
            best = max(uniq.values(), key=lambda r: (len(want & _tokens(r[0])), -len(r[0]), r[3] or 0))
            b = self.boards[board]
            result = BoardHit(board, best[0], float(best[1]), int(best[2]), int(b.get("total") or 0),
                              best[3] if len(best) > 3 else None)
        self._cache[key] = result
        return result

    def _stats(self, board: str) -> Tuple[float, float]:
        """Mean and spread of the board's top 100 ratings (each board has its own Elo scale)."""
        if board in self._stat_cache:
            return self._stat_cache[board]
        rows = (self.boards.get(board) or {}).get("rows") or []
        vals = sorted((float(r[1]) for r in rows), reverse=True)[:100]
        if len(vals) < 2:
            res = (vals[0] if vals else 0.0, 1.0)
        else:
            mean = sum(vals) / len(vals)
            var = sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)
            res = (mean, max(1.0, var ** 0.5))
        self._stat_cache[board] = res
        return res

    def points(self, board: str, rating: float) -> float:
        """Board-independent score: 50 x standard deviations above the board's top-100 average."""
        mean, sd = self._stats(board)
        return 50.0 * (rating - mean) / sd

    def task_score(self, model_id: str, task: str) -> TaskScore:
        boards = TASKS.get(task, TASKS["coding"])["boards"]
        hits: List[BoardHit] = []
        total_w = 0.0
        acc = 0.0
        for b, w in boards.items():
            h = self.hit(model_id, b)
            if h:
                hits.append(h)
                acc += w * self.points(b, h.rating)
                total_w += w
        if total_w:
            return TaskScore(task, acc / total_w, hits)
        h = self.hit(model_id, "overall")
        if h:
            return TaskScore(task, self.points("overall", h.rating), [h], approx=True)
        return TaskScore(task, None, [])

    def unmatched(self, model_ids: List[str]) -> List[str]:
        """Models with no rating on any board: they are ranked by an estimate (add an alias to fix that)."""
        return [m for m in model_ids if not any(self.hit(m, b) for b in self.boards)]

    def board_top(self, board: str, n: int = 10) -> List[list]:
        return list((self.boards.get(board) or {}).get("rows", [])[:n])


# ----------------------------------------------------------------------------- ranking FreeCode's models

# in rating points (about 2.5 points per Elo point on the text boards): Groq's tiny free token limits, OpenRouter's
# daily cap and slow local Ollama models make them worse choices even when the model itself is good
PROVIDER_ADJUST = {"groq": -100.0, "openrouter": -25.0, "ollama": -200.0}


@dataclass
class Ranked:
    cand: Any                    # providers.ModelInfo
    task: TaskScore
    value: float                 # score used for ranking (Elo + provider adjustment, or an estimate)
    estimated: bool              # no benchmark data: estimated from FreeCode's built-in ranking
    penalty: float = 0.0         # learning router: points taken off because the model keeps failing for you
    eval: Any = None             # evalscores.EvalScore: this model's pass rate in the eval suite, if it was run
    arena_value: Optional[float] = None  # the value before the eval pass rate was blended in


def rank_models(cands: List[Any], ratings: Ratings, task: str) -> List[Ranked]:
    from . import evalscores, modelstats
    from .providers import is_vision_model, score_model
    out: List[Ranked] = []
    for c in cands:
        if task == "vision" and not is_vision_model(c.id):
            continue
        ts = ratings.task_score(c.id, task)
        adj = PROVIDER_ADJUST.get(c.provider, 0.0)
        if ts.score is not None:
            value = ts.score + adj - (35.0 if ts.approx else 0.0)
            est = False
        else:
            # no benchmark data: a conservative estimate from FreeCode's built-in ranking so that unrated models
            # never outrank well-rated ones (built-in 100 -> -40 points, 90 -> -190, 80 -> -340)
            base = score_model(c.provider, c.id)
            if base is None:
                base = c.score
            value = (min(100.0, float(base)) - 100.0) * 15.0 - 40.0 + adj
            est = True
        ev = evalscores.get(c.key)
        arena = value
        value = evalscores.blend(value, ev, task)  # agent ability from `freecode eval`, not only chat votes
        pen = modelstats.penalty(c.key, task)
        out.append(Ranked(c, ts, value - pen, est, pen, ev, arena))
    out.sort(key=lambda r: -r.value)
    return out


@dataclass
class Recommendation:
    task: str
    ranked: List[Ranked]
    best: Optional[Ranked]
    current: Optional[Ranked]
    should_switch: bool


def rank_mixed(cands: List[Any], ratings: Ratings, mix: Dict[str, float]) -> List[Ranked]:
    """Rank for a mixed request: each model's value is the weighted sum of its values for each task. Shown details
    (board hits) come from the main task (the one with the biggest weight)."""
    main = max(mix, key=lambda t: mix[t])
    per_task = {t: {r.cand.key: r for r in rank_models(cands, ratings, t)} for t in mix}
    out: List[Ranked] = []
    for key, r in per_task[main].items():
        parts = [(w, per_task[t].get(key)) for t, w in mix.items()]
        if any(p is None for _, p in parts):
            continue
        value = sum(w * p.value for w, p in parts)  # type: ignore[union-attr]
        pen = sum(w * p.penalty for w, p in parts)  # type: ignore[union-attr]
        out.append(Ranked(r.cand, r.task, value, any(p.estimated for _, p in parts), pen,  # type: ignore[union-attr]
                          r.eval, r.arena_value))
    out.sort(key=lambda x: -x.value)
    return out


def recommend(cands: List[Any], ratings: Ratings, task: str, current: Any, margin: float = 20.0,
              mix: Optional[Dict[str, float]] = None) -> Recommendation:
    ranked = rank_mixed(cands, ratings, mix) if mix and len(mix) > 1 else rank_models(cands, ratings, task)
    best = ranked[0] if ranked else None
    cur = next((r for r in ranked if current is not None and r.cand.key == current.key), None)
    switch = False
    if best is not None and current is not None and best.cand.key != current.key:
        if cur is None:
            switch = True
        elif cur.estimated and not best.estimated:
            switch = True
        else:
            switch = best.value - cur.value >= margin
    return Recommendation(task, ranked, best, cur, switch)
