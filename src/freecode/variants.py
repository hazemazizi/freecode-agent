"""Prompt / settings variants and per-model overrides (plan 13, part B).

A variant is `prompt_variants/<name>.json`: {"description", "prompt_append" (extra rules after the core prompt),
"core" (replaces the core prompt), "settings" (config values), "text_tools" (text tool protocol instead of native
function calling)}. The `prompt_variant` setting (or `--variant`)
picks one; `freecode tune` measures each against the current config on the eval suite and proposes the winner
in a pull request. Per-model tweaks (`text_tools`, `temperature`, `variant`) live in `data/model_overrides.json`
(proposed by `freecode tune --model`, reviewed in a PR) and the user's `model_overrides` setting, which wins.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import log

VARIANTS_DIR = Path(__file__).resolve().parent / "prompt_variants"
OVERRIDES_FILE = Path(__file__).resolve().parent / "data" / "model_overrides.json"
OVERRIDE_KEYS = ("text_tools", "temperature", "variant")
_cache: Dict[str, Any] = {}


def names(folder: Optional[Path] = None) -> List[str]:
    folder = folder or VARIANTS_DIR
    return sorted(p.stem for p in folder.glob("*.json")) if folder.is_dir() else []


def load(name: Optional[str], folder: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The variant `name`, or None for "" / "default". Unknown names raise ValueError."""
    if not name or name == "default":
        return None
    path = (folder or VARIANTS_DIR) / f"{name}.json"
    if str(path) not in _cache:
        if not path.is_file():
            raise ValueError(f"unknown prompt variant '{name}' (have: {', '.join(names(folder)) or 'none'})")
        data = json.loads(path.read_text(encoding="utf-8"))
        data["name"] = name
        _cache[str(path)] = data
    return _cache[str(path)]


def apply_settings(cfg: Dict[str, Any]) -> None:
    """Merge the chosen variant's settings into cfg (once, at start-up)."""
    v = load(cfg.get("prompt_variant"))
    for k, val in ((v or {}).get("settings") or {}).items():
        cfg[k] = val
    if (v or {}).get("text_tools"):
        cfg["text_tools"] = True


def _overrides(cfg: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    if "file" not in _cache:
        try:
            _cache["file"] = json.loads(OVERRIDES_FILE.read_text(encoding="utf-8")).get("models") or {}
        except (OSError, ValueError, AttributeError) as e:
            log(f"model_overrides.json unreadable: {e}")
            _cache["file"] = {}
    merged = {k: dict(v) for k, v in _cache["file"].items() if isinstance(v, dict)}
    for k, v in (cfg.get("model_overrides") or {}).items():
        if isinstance(v, dict):
            merged[k] = {**merged.get(k, {}), **v}
    return merged


def model_override(cfg: Dict[str, Any], cand: Any) -> Dict[str, Any]:
    """Tweaks for one model, matched by `provider:id` or by the model id alone."""
    if cand is None:
        return {}
    table = _overrides(cfg)
    found = table.get(getattr(cand, "key", "")) or table.get(getattr(cand, "id", "")) or {}
    out = {k: v for k, v in found.items() if k in OVERRIDE_KEYS}
    if cfg.get("text_tools") and "text_tools" not in out:  # a variant that turns on the text protocol everywhere
        out["text_tools"] = True
    return out


def active(cfg: Dict[str, Any], cand: Any = None) -> Optional[Dict[str, Any]]:
    """The prompt variant for this model: its override, else the `prompt_variant` setting. Never raises."""
    name = model_override(cfg, cand).get("variant") or cfg.get("prompt_variant")
    try:
        return load(name)
    except (ValueError, OSError) as e:
        log(f"prompt variant: {e}")
        return None
