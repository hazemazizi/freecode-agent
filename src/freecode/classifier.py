"""Small-model fallback for the task classifier (plan 22, step 1).

The keyword classifier (taskclass.py) is free and instant but unsure on many new prompts ("the svg logo is blurry
in safari" matches no keyword). Only when its confidence is below THRESHOLD, the fastest usable free model is asked
one short question (<= 20 output tokens, 5 s limit, no tools). Answers are cached per prompt hash in
`~/.freecode/route_cache.json`; on any error the keyword guess stays.

Setting `routing_classifier`: "keywords" (never ask a model) | "auto" (default: ask only when unsure) |
"model" (ask for every prompt that is not a follow-up or an image).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from typing import Any, Callable, Dict, Optional

from .config import HOME_DIR, log
from .providers import SPEEDY, get_api_key
from .taskclass import TaskGuess

CATEGORIES = ("coding", "webdev", "writing", "math", "data", "general")
MODES = ("keywords", "auto", "model")
THRESHOLD = 0.6
MAX_TOKENS = 20
TIME_LIMIT = 5.0
CACHE_FILE = HOME_DIR / "route_cache.json"
MAX_CACHE = 500
QUESTION = ("Which one category fits this request: coding, webdev, writing, math, data, general? "
            "Answer with one word.\n\nRequest: {text}")
FAST_PROVIDERS = ("cerebras", "groq")

# words a model may answer with instead of the exact category name
SYNONYMS = {"code": "coding", "programming": "coding", "software": "coding", "debugging": "coding",
            "web": "webdev", "frontend": "webdev", "front-end": "webdev", "ui": "webdev", "design": "webdev",
            "writing": "writing", "write": "writing", "text": "writing", "docs": "writing", "documentation": "writing",
            "mathematics": "math", "maths": "math", "arithmetic": "math", "statistics": "math",
            "analysis": "data", "analytics": "data", "spreadsheet": "data",
            "question": "general", "knowledge": "general", "other": "general"}

_lock = threading.Lock()
_cache: Optional[Dict[str, Dict[str, Any]]] = None


def mode(cfg: Dict[str, Any]) -> str:
    m = str(cfg.get("routing_classifier") or "auto").strip().lower()
    return m if m in MODES else "auto"


def prompt_key(text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:20]


def parse_answer(text: str) -> Optional[str]:
    """'webdev', 'Webdev.', '**coding**', 'Category: math' -> the category; None when no category is named."""
    t = re.sub(r"<think>.*?(</think>|$)", " ", text or "", flags=re.S | re.I).lower()
    words = re.findall(r"[a-z][a-z\-]*", t)
    for w in words:
        if w in CATEGORIES:
            return w
    for w in words:
        if w in SYNONYMS:
            return SYNONYMS[w]
    return None


# ------------------------------------------------------------------ cache
def _load() -> Dict[str, Dict[str, Any]]:
    global _cache
    if _cache is None:
        try:
            raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            _cache = {k: v for k, v in (raw.get("answers") or {}).items()
                      if isinstance(v, dict) and v.get("task") in CATEGORIES} if isinstance(raw, dict) else {}
        except FileNotFoundError:
            _cache = {}
        except Exception as e:
            log(f"route_cache.json unreadable, starting empty: {e}")
            _cache = {}
    return _cache


def cached(text: str) -> Optional[Dict[str, Any]]:
    with _lock:
        return _load().get(prompt_key(text))


def remember(text: str, task: str, model: str) -> None:
    with _lock:
        data = _load()
        data[prompt_key(text)] = {"task": task, "model": model, "t": int(time.time())}
        if len(data) > MAX_CACHE:  # keep the newest answers
            for k in sorted(data, key=lambda k: data[k].get("t", 0))[:len(data) - MAX_CACHE]:
                data.pop(k, None)
        try:
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 1, "answers": data}, indent=0), encoding="utf-8")
            tmp.replace(CACHE_FILE)
        except OSError as e:
            log(f"could not save route_cache.json: {e}")


def reset_cache() -> None:
    """Forget the in-memory copy (tests; a changed CACHE_FILE)."""
    global _cache
    with _lock:
        _cache = None


# ------------------------------------------------------------------ asking a model
def fastest(mm: Any) -> Any:
    """The fastest-looking model that can answer right now: a fast name or provider first, then FreeCode's order."""
    usable = [c for c in mm.chain() if mm.usable(c)]
    if not usable:
        return None
    return min(usable, key=lambda c: (0 if SPEEDY.search(c.id) or c.provider in FAST_PROVIDERS else 1,
                                      usable.index(c)))


def ask_model(mm: Any, text: str) -> Optional[tuple]:
    """(category, model key) from one short request to the fastest usable model; None on any problem."""
    from . import llm, quota
    cand = fastest(mm)
    if cand is None:
        return None
    spec = mm.specs[cand.provider]
    messages = [{"role": "user", "content": QUESTION.format(text=text[:2000])}]
    if getattr(mm, "guard", None) is not None and mm.guard.applies_to(spec):
        messages = mm.guard.redact_messages(messages)
    t0 = time.time()
    try:
        res = llm.chat(spec, get_api_key(spec, mm.cfg), cand.id, messages, None, MAX_TOKENS, 0.0, TIME_LIMIT,
                       lambda k, v: None, threading.Event(), stream_usage=False, first_byte_timeout=TIME_LIMIT,
                       total_timeout=TIME_LIMIT)
    except Exception as e:  # LLMError, Cancelled, anything: keep the keyword guess
        log(f"route classifier {cand.key} failed after {time.time() - t0:.1f}s: {e}")
        return None
    quota.record(cand.provider)
    if hasattr(mm, "usage"):
        u = res.get("usage") or {}
        mm.usage["requests"] = mm.usage.get("requests", 0) + 1
        mm.usage["prompt"] = mm.usage.get("prompt", 0) + int(u.get("prompt_tokens") or 0)
        mm.usage["completion"] = mm.usage.get("completion", 0) + int(u.get("completion_tokens") or 0)
    task = parse_answer(res.get("content") or "")
    log(f"route classifier {cand.key} {time.time() - t0:.1f}s -> {task!r}")
    return (task, cand.key) if task else None


def typed_part(text: str) -> str:
    return (text or "").split("\n\n<file path=")[0].split("\n\n<directory path=")[0]


def refine(guess: TaskGuess, text: str, cfg: Dict[str, Any],
           ask: Optional[Callable[[str], Optional[tuple]]] = None) -> TaskGuess:
    """The keyword guess, or the model's answer when the guess is unsure. `ask=None`: use cached answers only."""
    m = mode(cfg)
    if m == "keywords" or guess.task == "vision" or guess.reason == "follow-up message":
        return guess
    if m == "auto" and guess.confidence >= THRESHOLD:
        return guess
    typed = typed_part(text).strip()
    if not typed:
        return guess
    hit = cached(typed)
    if hit:
        task, model, how = hit["task"], hit.get("model", "?"), "cached answer"
    elif ask is not None:
        try:
            got = ask(typed)
        except Exception as e:
            log(f"route classifier error: {e}")
            got = None
        if not got:
            return guess
        task, model = got
        remember(typed, task, model)
        how = "asked"
    else:
        return guess
    if task == guess.task:
        return TaskGuess(task, max(guess.confidence, 0.75), guess.scores, guess.reason + f"; {model.split('/')[-1]} "
                         "agrees", guess.mix)
    mix = guess.mix if task in guess.mix else {}
    return TaskGuess(task, 0.75, guess.scores,
                     f"keywords unsure ({guess.task}, {guess.confidence:.0%}); {how} {model.split('/')[-1]}: {task}",
                     mix)
