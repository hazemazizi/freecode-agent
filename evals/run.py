"""FreeCode's own exam: run the eval tasks and score the result.

Each task is a folder `evals/tasks/<name>/` with
  task.md     the prompt given to FreeCode
  start/      the starting files (copied to a fresh temp folder for every run)
  check.py    `python check.py <workdir> <output.txt>` -> exit 0 = pass, 1 = fail, 3 = skipped (tool missing)
  solution/   files that make the check pass (only used by --verify, never shown to FreeCode)

Usage (from the repo root, or `freecode eval ...`):
  python evals/run.py                         all tasks, automatic model choice
  python evals/run.py --model nvidia:kimi --repeat 3 --label kimi
  python evals/run.py --task py-fix-median --task js-fix-sum
  python evals/run.py --compare evals/results/a.json evals/results/b.json [--fail-on-drop]
  python evals/run.py --verify                check every task: fails on start/, passes with solution/
  python evals/run.py --list
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
TASKS_DIR = ROOT / "evals" / "tasks"
RESULTS_DIR = ROOT / "evals" / "results"
SKIPPED = 3


# ------------------------------------------------------------------ tasks
def find_tasks(tasks_dir: Path, names: Optional[List[str]] = None) -> List[Path]:
    tasks = sorted(p for p in tasks_dir.iterdir() if (p / "task.md").is_file() and (p / "check.py").is_file())
    if names:
        missing = [n for n in names if not any(t.name == n for t in tasks)]
        if missing:
            raise SystemExit(f"error: unknown task(s): {', '.join(missing)} (see --list)")
        tasks = [t for t in tasks if t.name in names]
    return tasks


def prepare(task: Path, dest: Path, overlay: bool = False) -> Path:
    work = dest / "work"
    if (task / "start").is_dir():
        shutil.copytree(task / "start", work)
    else:
        work.mkdir(parents=True)
    if overlay and (task / "solution").is_dir():
        shutil.copytree(task / "solution", work, dirs_exist_ok=True)
    return work


def run_check(task: Path, work: Path, output: Path, timeout: int = 120) -> int:
    try:
        p = subprocess.run([sys.executable, str(task / "check.py"), str(work), str(output)], cwd=str(work),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, env=_child_env())
    except subprocess.TimeoutExpired:
        return 1
    if p.returncode not in (0, SKIPPED) and os.environ.get("FREECODE_EVAL_DEBUG"):
        print(p.stdout.decode("utf-8", "replace")[-2000:])
    return p.returncode


def _child_env() -> Dict[str, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


# ------------------------------------------------------------------ one run
def freecode_command(spec: Optional[str]) -> List[str]:
    if spec:
        return spec.split()
    return [sys.executable, "-m", "freecode"]


def run_freecode(cmd: List[str], prompt: str, work: Path, timeout: int) -> Dict[str, Any]:
    env = _child_env()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    kw: Dict[str, Any] = {}
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen(cmd, cwd=str(work), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, **kw)
    timed_out = False
    try:
        out, _ = p.communicate(prompt.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(p)
        out, _ = p.communicate()
    return {"exit_code": p.returncode, "timed_out": timed_out, "output": out.decode("utf-8", "replace")}


def _kill_tree(p: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        p.kill()


def run_task(task: Path, args: argparse.Namespace, run_no: int) -> Dict[str, Any]:
    prompt = (task / "task.md").read_text(encoding="utf-8").strip()
    tmp = Path(tempfile.mkdtemp(prefix=f"fc-eval-{task.name}-"))
    try:
        work = prepare(task, tmp)
        stats_file, output_file = tmp / "stats.json", tmp / "output.txt"
        cmd = freecode_command(args.freecode) + ["-p", "--yolo", "--cwd", str(work), "--stats-json",
                                                 str(stats_file), "--max-steps", str(args.max_steps)]
        if args.model:
            cmd += ["-m", args.model]
        if args.variant:
            cmd += ["--variant", args.variant]
        t0 = time.time()
        res = run_freecode(cmd, prompt, work, args.timeout)
        seconds = round(time.time() - t0, 1)
        output_file.write_text(res["output"], encoding="utf-8")
        try:
            stats = json.loads(stats_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stats = {}
        code = run_check(task, work, output_file)
        if args.keep:
            print(f"    kept: {tmp}")
        return {
            "task": task.name, "run": run_no,
            "status": "skipped" if code == SKIPPED else ("pass" if code == 0 else "fail"),
            "seconds": seconds, "timed_out": res["timed_out"], "exit_code": res["exit_code"],
            "requests": int(stats.get("requests") or 0), "prompt_tokens": int(stats.get("prompt_tokens") or 0),
            "completion_tokens": int(stats.get("completion_tokens") or 0), "model": stats.get("model"),
            "output_tail": res["output"][-1500:],
        }
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ summary
def summarize(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    per_task: Dict[str, Dict[str, Any]] = {}
    for r in runs:
        t = per_task.setdefault(r["task"], {"runs": 0, "passed": 0, "skipped": 0, "seconds": 0.0, "requests": 0,
                                            "tokens": 0})
        t["runs"] += 1
        t["passed"] += r["status"] == "pass"
        t["skipped"] += r["status"] == "skipped"
        t["seconds"] += r["seconds"]
        t["requests"] += r["requests"]
        t["tokens"] += r["prompt_tokens"] + r["completion_tokens"]
    for t in per_task.values():
        counted = t["runs"] - t["skipped"]
        t["pass_rate"] = round(t["passed"] / counted, 3) if counted else None
    rates = [t["pass_rate"] for t in per_task.values() if t["pass_rate"] is not None]
    counted_runs = [r for r in runs if r["status"] != "skipped"]
    return {
        "score": round(100 * sum(rates) / len(rates), 1) if rates else 0.0,
        "tasks": len(per_task), "runs": len(runs), "passed": sum(r["status"] == "pass" for r in runs),
        "skipped": len(runs) - len(counted_runs),
        "seconds": round(sum(r["seconds"] for r in runs), 1),
        "requests": sum(r["requests"] for r in runs),
        "tokens": sum(r["prompt_tokens"] + r["completion_tokens"] for r in runs),
        "per_task": per_task,
    }


def _rate(v: Optional[float]) -> str:
    return "skip" if v is None else f"{round(100 * v)}%"


def print_table(summary: Dict[str, Any]) -> None:
    rows = [("task", "pass", "avg s", "avg req", "avg tokens")]
    for name, t in sorted(summary["per_task"].items()):
        n = max(1, t["runs"])
        rows.append((name, _rate(t["pass_rate"]), f"{t['seconds'] / n:.0f}", f"{t['requests'] / n:.1f}",
                     f"{t['tokens'] // n}"))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for i, r in enumerate(rows):
        print("  " + "  ".join(c.ljust(widths[j]) if j == 0 else c.rjust(widths[j]) for j, c in enumerate(r)))
        if i == 0:
            print("  " + "  ".join("-" * w for w in widths))
    print(f"\n  score {summary['score']}%  ·  {summary['passed']}/{summary['runs'] - summary['skipped']} runs passed"
          + (f" ({summary['skipped']} skipped)" if summary["skipped"] else "")
          + f"  ·  {summary['seconds']:.0f}s  ·  {summary['requests']} requests  ·  {summary['tokens']} tokens")


def results_path(results_dir: Path, label: str) -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    base = f"{_dt.date.today().isoformat()}-{re.sub(r'[^A-Za-z0-9._-]+', '_', label).strip('_') or 'run'}"
    path, n = results_dir / f"{base}.json", 2
    while path.exists():
        path, n = results_dir / f"{base}-{n}.json", n + 1
    return path


# ------------------------------------------------------------------ compare
def compare(a_path: Path, b_path: Path, fail_on_drop: bool = False) -> int:
    a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (a_path, b_path))
    ta, tb = a["summary"]["per_task"], b["summary"]["per_task"]
    rows = [("task", a.get("label", "a"), b.get("label", "b"), "change")]
    for name in sorted(set(ta) | set(tb)):
        ra = ta.get(name, {}).get("pass_rate")
        rb = tb.get(name, {}).get("pass_rate")
        change = "" if ra is None or rb is None or ra == rb else f"{round(100 * (rb - ra)):+d}"
        rows.append((name, "-" if name not in ta else _rate(ra), "-" if name not in tb else _rate(rb), change))
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    for i, r in enumerate(rows):
        print("  " + "  ".join(c.ljust(widths[j]) if j == 0 else c.rjust(widths[j]) for j, c in enumerate(r)))
        if i == 0:
            print("  " + "  ".join("-" * w for w in widths))
    sa, sb = a["summary"]["score"], b["summary"]["score"]
    print(f"\n  score {sa}% -> {sb}% ({sb - sa:+.1f})")
    return 1 if fail_on_drop and sb < sa else 0


# ------------------------------------------------------------------ verify
def verify(tasks: List[Path]) -> int:
    """Without any model: each check must fail on start/ and pass on start/ + solution/."""
    bad = 0
    for task in tasks:
        problems = []
        for overlay, want in ((False, "fail"), (True, "pass")):
            tmp = Path(tempfile.mkdtemp(prefix=f"fc-verify-{task.name}-"))
            try:
                work = prepare(task, tmp, overlay=overlay)
                output = tmp / "output.txt"
                answer = work / "ANSWER.md"  # explain tasks: the solution's answer stands in for FreeCode's output
                output.write_text(answer.read_text(encoding="utf-8") if overlay and answer.is_file() else "",
                                  encoding="utf-8")
                if answer.is_file():
                    answer.unlink()
                code = run_check(task, work, output)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if code == SKIPPED:
                problems = ["skipped (tool missing)"]
                break
            got = "pass" if code == 0 else "fail"
            if got != want:
                problems.append(f"{'with' if overlay else 'without'} solution: {got} (expected {want})")
        if not (task / "solution").is_dir():
            problems.append("no solution/ folder")
        status = "ok" if not problems else ("skip" if problems == ["skipped (tool missing)"] else "BAD")
        bad += status == "BAD"
        print(f"  {status:4}  {task.name}" + (f"  - {'; '.join(problems)}" if problems else ""))
    print(f"\n  {len(tasks) - bad}/{len(tasks)} tasks ok")
    return 1 if bad else 0


# ------------------------------------------------------------------ main
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="freecode eval", description="Run FreeCode's eval suite and score it.")
    p.add_argument("--task", action="append", help="run only this task (repeatable)")
    p.add_argument("--model", "-m", help="model to use (default: FreeCode's automatic choice)")
    p.add_argument("--repeat", type=int, default=1, help="runs per task; free models are noisy (default 1)")
    p.add_argument("--label", help="name for the results file (default: the model, or 'auto')")
    p.add_argument("--variant", help="prompt/settings variant to run FreeCode with (see `freecode tune`)")
    p.add_argument("--timeout", type=int, default=300, help="seconds per run (default 300)")
    p.add_argument("--max-steps", type=int, default=40, help="model calls per run (default 40)")
    p.add_argument("--compare", nargs=2, metavar=("A.json", "B.json"), help="compare two results files")
    p.add_argument("--fail-on-drop", action="store_true", help="with --compare: exit 1 if the score dropped")
    p.add_argument("--verify", action="store_true", help="check the tasks themselves (no model needed)")
    p.add_argument("--list", action="store_true", help="list the tasks")
    p.add_argument("--keep", action="store_true", help="keep the temp folders for inspection")
    p.add_argument("--tasks-dir", default=str(TASKS_DIR), help=argparse.SUPPRESS)
    p.add_argument("--results-dir", default=str(RESULTS_DIR), help=argparse.SUPPRESS)
    p.add_argument("--freecode", help=argparse.SUPPRESS)  # command used to start FreeCode
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.compare:
        return compare(Path(args.compare[0]), Path(args.compare[1]), args.fail_on_drop)
    tasks = find_tasks(Path(args.tasks_dir).resolve(), args.task)
    if args.list:
        for t in tasks:
            first = (t / "task.md").read_text(encoding="utf-8").strip().splitlines()[0]
            print(f"  {t.name:28} {first[:80]}")
        return 0
    if args.verify:
        return verify(tasks)
    label = args.label or (args.model or "auto")
    print(f"FreeCode eval: {len(tasks)} task(s) x {args.repeat} run(s), model: {args.model or 'auto'}\n")
    runs: List[Dict[str, Any]] = []
    for task in tasks:
        for n in range(1, max(1, args.repeat) + 1):
            r = run_task(task, args, n)
            runs.append(r)
            extra = " (timeout)" if r["timed_out"] else (f" (freecode exit {r['exit_code']})" if r["exit_code"] else "")
            print(f"  {r['status'].upper():7} {task.name}" + (f" #{n}" if args.repeat > 1 else "")
                  + f"  {r['seconds']:.0f}s  {r['requests']} req  {r.get('model') or '-'}{extra}", flush=True)
    summary = summarize(runs)
    print()
    print_table(summary)
    try:
        sys.path.insert(0, str(ROOT / "src"))
        from freecode import __version__ as version
    except Exception:
        version = "?"
    path = results_path(Path(args.results_dir), label)
    path.write_text(json.dumps({"label": label, "date": _dt.datetime.now().isoformat(timespec="seconds"),
                                "freecode_version": version, "model": args.model or "auto",
                                "variant": args.variant or "",
                                "repeat": args.repeat, "max_steps": args.max_steps, "timeout": args.timeout,
                                "summary": summary, "runs": runs}, indent=2), encoding="utf-8")
    print(f"\n  results: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
