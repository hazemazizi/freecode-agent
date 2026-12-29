"""`freecode tune` (plan 13, part B): run the eval suite for the current config and for each prompt/settings
variant (variants.py), write a comparison table, and - with `--propose` - open a pull request that switches the
default when a variant clearly wins (>= 5 points pass rate, no task category worse). With `--model`, the
proposal is a per-model override in data/model_overrides.json instead. It never merges: the maintainer reviews.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import variants
from .config import INSTALL_DIR

MARGIN = 5.0     # points of pass rate a variant must win by
REPEAT = 3
LABEL = "self-improve"
# task name -> category ("no category worse" is checked per category)
CATEGORY_WORDS = [("explain", "explain"), ("write-tests", "tests"), ("fix", "fix"), ("rename", "refactor"),
                  ("extract", "refactor"), ("modernize", "refactor"), ("search", "search"), ("run-and", "run")]
FOOTER = "_Proposed by `freecode tune`. It never merges: review, then merge or close._"
BOT = ["-c", "user.name=freecode[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"]


# ------------------------------------------------------------------ the math
def category(task: str) -> str:
    name = task.split("-", 1)[1] if "-" in task else task
    return next((c for w, c in CATEGORY_WORDS if w in name), "feature")


def category_rates(summary: Dict[str, Any]) -> Dict[str, float]:
    groups: Dict[str, List[float]] = {}
    for task, t in summary.get("per_task", {}).items():
        if t.get("pass_rate") is not None:
            groups.setdefault(category(task), []).append(float(t["pass_rate"]))
    return {c: sum(v) / len(v) for c, v in groups.items()}


def compare(base: Dict[str, Any], results: Dict[str, Dict[str, Any]], margin: float = MARGIN) -> List[Dict[str, Any]]:
    """One row per variant: score, change vs base, categories that got worse, and whether it clearly wins."""
    base_cats = category_rates(base)
    rows = []
    for name, summ in results.items():
        cats = category_rates(summ)
        worse = sorted(c for c, r in base_cats.items() if c in cats and cats[c] < r - 1e-9)
        diff = round(float(summ["score"]) - float(base["score"]), 1)
        rows.append({"name": name, "score": summ["score"], "diff": diff, "cats": cats, "worse": worse,
                     "wins": diff >= margin and not worse})
    return sorted(rows, key=lambda r: -r["diff"])


def winner(rows: List[Dict[str, Any]]) -> Optional[str]:
    wins = [r for r in rows if r["wins"]]
    return max(wins, key=lambda r: r["diff"])["name"] if wins else None


def table_md(base: Dict[str, Any], rows: List[Dict[str, Any]], title: str = "") -> str:
    base_cats = category_rates(base)
    cats = sorted(set(base_cats) | {c for r in rows for c in r["cats"]})
    pct = lambda v: "-" if v is None else f"{round(100 * v)}%"  # noqa: E731
    out = [f"## {title}" if title else "", "| variant | score | change | " + " | ".join(cats) + " | verdict |",
           "|---|---|---|" + "---|" * len(cats) + "---|",
           f"| current config | {base['score']}% | | " + " | ".join(pct(base_cats.get(c)) for c in cats) + " | |"]
    for r in rows:
        verdict = "**wins**" if r["wins"] else ("worse in " + ", ".join(r["worse"]) if r["worse"]
                                                else f"< {MARGIN:g} points")
        out.append(f"| {r['name']} | {r['score']}% | {r['diff']:+.1f} | "
                   + " | ".join(pct(r["cats"].get(c)) for c in cats) + f" | {verdict} |")
    out.append(f"\nA variant wins with at least +{MARGIN:g} points of pass rate and no task category worse.")
    return "\n".join(x for x in out if x != "") + "\n"


# ------------------------------------------------------------------ running the evals
def run_eval(variant: str, args: argparse.Namespace, results_dir: Path) -> Optional[Dict[str, Any]]:
    out_dir = results_dir / (variant or "current")
    cmd = [sys.executable, str(INSTALL_DIR / "evals" / "run.py"), "--repeat", str(args.repeat),
           "--label", f"tune-{variant or 'current'}", "--results-dir", str(out_dir)]
    if variant:
        cmd += ["--variant", variant]
    if args.model:
        cmd += ["--model", args.model]
    for t in args.task or []:
        cmd += ["--task", t]
    if args.tasks_dir:
        cmd += ["--tasks-dir", args.tasks_dir]
    print(f"\n=== {variant or 'current config'} ===", flush=True)
    subprocess.run(cmd, cwd=str(INSTALL_DIR))
    files = sorted(out_dir.glob("*.json"))
    return json.loads(files[-1].read_text(encoding="utf-8"))["summary"] if files else None


# ------------------------------------------------------------------ proposing the change
def _git(repo: Path, *a: str, check: bool = True) -> str:
    p = subprocess.run(["git", *a], cwd=str(repo), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(a)}: {p.stdout.decode('utf-8', 'replace').strip()[-400:]}")
    return p.stdout.decode("utf-8", "replace")


def apply_change(repo: Path, name: str, model: Optional[str]) -> str:
    """Edit the checkout at `repo`: the default prompt_variant, or a model_overrides.json entry. Returns a title."""
    if model:
        v = variants.load(name) or {}
        entry: Dict[str, Any] = {}
        if v.get("core") or v.get("prompt_append"):
            entry["variant"] = name
        if "temperature" in (v.get("settings") or {}):
            entry["temperature"] = v["settings"]["temperature"]
        if v.get("text_tools"):
            entry["text_tools"] = True
        path = repo / "src" / "freecode" / "data" / "model_overrides.json"
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"models": {}}
        data.setdefault("models", {})[model] = entry
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return f"Tune: use '{name}' for {model}"
    path = repo / "src" / "freecode" / "config.py"
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(r'("prompt_variant":\s*)"[^"]*"', rf'\g<1>"{name}"', text, count=1)
    if not n:
        raise RuntimeError("prompt_variant not found in config.py")
    path.write_text(new, encoding="utf-8")
    return f"Tune: make '{name}' the default prompt variant"


def propose(name: str, model: Optional[str], table: str, repo: Path, dry_run: bool = False) -> Tuple[str, str]:
    """Commit the change on branch self-tune/<date>-<name> (separate worktree, the checkout is not touched),
    push it and open a pull request labelled self-improve. Returns (title, diff). Never merges."""
    slug = re.sub(r"[^a-z0-9]+", "-", f"{model or ''}-{name}".lower()).strip("-")
    branch = f"self-tune/{_dt.date.today().isoformat()}-{slug}"
    tmp = Path(tempfile.mkdtemp(prefix="fc-tune-"))
    work = tmp / "work"
    _git(repo, "worktree", "add", "-q", "-b", branch, str(work), "HEAD")
    try:
        title = apply_change(work, name, model)
        diff = _git(work, "diff")
        _git(work, *BOT, "commit", "-q", "-am", title, "-m", "Proposed by freecode tune.")
        if dry_run:
            return title, diff
        body = tmp / "pr.md"
        body.write_text(f"{title}.\n\n{table}\n---\n{FOOTER}\n", encoding="utf-8")
        _git(work, "push", "-q", "origin", branch)
        p = subprocess.run(["gh", "pr", "create", "--head", branch, "--title", title, "--body-file", str(body),
                            "--label", LABEL], cwd=str(work), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(p.stdout.decode("utf-8", "replace").strip())
        return title, diff
    finally:
        _git(repo, "worktree", "remove", "--force", str(work), check=False)
        if dry_run:
            _git(repo, "branch", "-D", branch, check=False)
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ main
def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="freecode tune", description="Compare prompt/settings variants on the eval "
                                "suite; --propose opens a pull request for a clear winner (never merges).")
    p.add_argument("--variant", action="append", help=f"variant to try (repeatable; default all: "
                                                      f"{', '.join(variants.names())})")
    p.add_argument("--model", "-m", help="tune for this model (the proposal becomes a per-model override)")
    p.add_argument("--task", action="append", help="only these eval tasks (repeatable)")
    p.add_argument("--repeat", type=int, default=REPEAT, help=f"runs per task (default {REPEAT})")
    p.add_argument("--propose", action="store_true", help="open a pull request if a variant clearly wins")
    p.add_argument("--dry-run", action="store_true", help="with --propose: show the change, push nothing")
    p.add_argument("--list", action="store_true", help="list the variants")
    p.add_argument("--results-dir", default=str(INSTALL_DIR / "evals" / "results"), help=argparse.SUPPRESS)
    p.add_argument("--tasks-dir", help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if args.list:
        for n in variants.names():
            print(f"  {n:18} {(variants.load(n) or {}).get('description', '')}")
        return 0
    names = args.variant or variants.names()
    for n in names:
        variants.load(n)  # unknown name -> error before any eval runs
    print(f"freecode tune: current config vs {', '.join(names)} ({args.repeat} run(s) per task; this uses free "
          "quota: tasks x runs x (variants + 1) FreeCode runs)")
    stamp = _dt.datetime.now().strftime("%Y-%m-%d-%H%M")
    results_dir = Path(args.results_dir) / f"tune-{stamp}"
    base = run_eval("", args, results_dir)
    results = {n: s for n in names for s in [run_eval(n, args, results_dir)] if s}
    if base is None or not results:
        print("error: the eval suite produced no results", file=sys.stderr)
        return 1
    rows = compare(base, results)
    table = table_md(base, rows, f"freecode tune {stamp}" + (f" - {args.model}" if args.model else ""))
    out = Path(args.results_dir) / f"tune-{stamp}.md"
    out.write_text(table, encoding="utf-8")
    print("\n" + table + f"\ntable: {out}")
    best = winner(rows)
    if not best:
        print("No variant wins clearly: keeping the current config.")
        return 0
    print(f"Winner: {best}")
    if args.propose:
        title, diff = propose(best, args.model, table, INSTALL_DIR, args.dry_run)
        print(f"\n{title}\n{diff}" if args.dry_run else f"Proposed: {title}")
    else:
        print("Run again with --propose to open a pull request for it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
