"""Task-aware model routing: before each prompt, work out what kind of task it is, rank the available free
models for that task from benchmark ratings, show the user how the models are rated, and (with their OK)
switch to the best one."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import classifier, evalscores, modelstats
from .providers import PROVIDERS
from .ratings import BOARD_TITLES, TASKS, Ranked, Ratings, Recommendation, recommend
from .taskclass import TaskGuess, classify

PROVIDER_LABELS = {"nvidia": "NVIDIA NIM", "gemini": "Google Gemini", "openrouter": "OpenRouter",
                   "cerebras": "Cerebras", "mistral": "Mistral", "zai": "Z.ai", "groq": "Groq", "ollama": "Ollama"}
MODES = ("suggest", "auto", "off")


def short(model_id: str) -> str:
    return model_id.split("/")[-1].replace(":free", "")


def hit_text(r: Optional[Ranked], with_board: bool = True) -> str:
    if r is None:
        return "not rated"
    if r.estimated:
        return "no benchmark data (estimated)"
    ph = r.task.primary()
    if ph is None:
        return "no benchmark data"
    label = BOARD_TITLES.get(ph.board, ph.board)
    approx = " (overall rating; no data for this task)" if r.task.approx else ""
    return (f"{label} {ph.rating:.0f} (#{ph.rank} of {ph.total})" if with_board else
            f"{ph.rating:.0f} (#{ph.rank}/{ph.total})") + approx


def task_label(guess: TaskGuess) -> str:
    """'Web UI / front-end', or 'Web UI / front-end + Writing documents' for a mixed request."""
    tasks = sorted(guess.mix, key=lambda t: -guess.mix[t]) if len(guess.mix) > 1 else [guess.task]
    return " + ".join(TASKS[t]["label"] for t in tasks)


class TaskRouter:
    def __init__(self, app: Any):
        self.app = app
        mode = str(app.cfg.get("routing") or "suggest").lower()
        self.mode = mode if mode in MODES else "suggest"
        self.session_auto = False
        self.muted = False                       # user chose "stop suggesting" for this session
        self.declined: Dict[str, str] = {}       # task -> model key the user declined
        self.last_task: Optional[str] = None
        self.last_guess: Optional[TaskGuess] = None
        self.last_rec: Optional[Recommendation] = None
        self.routed = False                      # current pin was chosen by the router (not by /model)

    @property
    def ratings(self) -> Ratings:
        return self.app.ratings

    # ------------------------------------------------------------------ main hook
    def before_turn(self, text: str, images: Optional[List[Any]] = None) -> None:
        app = self.app
        if self.mode == "off" or app.headless or not self.ratings.available:
            return
        mm = app.mm
        # only models that can answer right now: never recommend one that just failed or is cooling down
        cands = [c for c in mm.chain() if mm.usable(c)]
        guess = classify(text, bool(images), self.last_task)
        if len(cands) >= 2:  # unsure keywords: ask a fast model (plan 22); pointless with nothing to choose from
            guess = classifier.refine(guess, text, app.cfg, lambda t: classifier.ask_model(mm, t))
        changed = guess.task != self.last_task
        self.last_task = guess.task
        self.last_guess = guess
        current = mm.pinned or mm.current()
        rec = recommend(cands, self.ratings, guess.task, current, mix=guess.mix)
        self.last_rec = rec
        if not rec.best:
            return
        manual = mm.pinned is not None and not self.routed
        if manual or self.muted or not rec.should_switch or self.declined.get(guess.task) == rec.best.cand.key:
            if changed:
                self.show_line(rec, guess)
            return
        if self.mode == "auto" or self.session_auto:
            self.switch(rec.best)
            self.show_card(rec, guess, ask=False)
            return
        answer = self.show_card(rec, guess, ask=True)
        if answer in ("yes", "always"):
            self.switch(rec.best)
            if answer == "always":
                self.session_auto = True
            app.ui.success(f"using {short(rec.best.cand.id)} for {task_label(guess).lower()}")
        elif answer == "off":
            self.muted = True
            app.ui.info("  OK - no more model suggestions this session (/route suggest to turn them back on)")
        else:
            self.declined[guess.task] = rec.best.cand.key

    def switch(self, r: Ranked) -> None:
        self.app.mm.pinned = r.cand
        self.app.mm.dead.discard(r.cand.key)
        self.routed = True

    # ------------------------------------------------------------------ rendering
    def show_line(self, rec: Recommendation, guess: TaskGuess) -> None:
        cur = rec.current
        if cur is None:
            return
        pos = rec.ranked.index(cur) + 1
        rank_note = "best of your models" if pos == 1 else f"#{pos} of your {len(rec.ranked)} models"
        t = Text()
        t.append("  ▸ ", style="cyan")
        t.append(task_label(guess), style="bold cyan")
        t.append(f" → {short(cur.cand.id)} · {hit_text(cur)} · {rank_note}", style="dim")
        self.app.ui.print(t)

    def details(self, rec: Recommendation) -> Text:
        t = Text()
        best, cur = rec.best, rec.current
        assert best is not None

        def reliability(r: Ranked) -> None:
            if r.eval is not None:
                used = rec.task in evalscores.EVAL_TASKS and r.eval.runs >= evalscores.MIN_RUNS
                t.append(f"                eval suite: {evalscores.describe(r.eval)}"
                         + (f" (counts {evalscores.EVAL_WEIGHT:.0%})" if used else "") + "\n", style="dim")
            rel = modelstats.describe(r.cand.key, rec.task)
            if rel:
                t.append(f"                {rel}" + (f" · -{r.penalty:.0f} points" if r.penalty else "") + "\n",
                         style="yellow" if r.penalty else "dim")

        def block(label: str, r: Ranked) -> None:
            t.append(f"{label:<16}", style="dim")
            t.append(short(r.cand.id), style="bold green" if r is best else "bold")
            t.append(f"  · {PROVIDER_LABELS.get(r.cand.provider, r.cand.provider)} · free\n", style="dim")
            if r.estimated:
                t.append("                no benchmark data yet (estimated from FreeCode's own ranking)\n",
                         style="dim")
                reliability(r)
                return
            for h in r.task.hits:
                t.append(f"                {BOARD_TITLES.get(h.board, h.board):<32}", style="default")
                t.append(f"{h.rating:>6.0f}", style="bold")
                t.append(f"   #{h.rank} of {h.total}\n", style="dim")
            if r.task.approx:
                t.append("                (only an overall rating exists for this model)\n", style="dim")
            ph = r.task.primary()
            if ph and ph.name.lower() != short(r.cand.id).lower():
                t.append(f"                leaderboard entry: {ph.name}\n", style="dim")
            reliability(r)

        block("Best for this:", best)
        if cur is not None and cur is not best:
            block("Current model:", cur)
        n = len(rec.ranked)
        t.append(f"Ranked #1 of your {n} available free models for this task. ", style="dim")
        t.append(f"Ratings: {self.ratings.source.split(' (')[0]}, updated {self.ratings.fetched}.", style="dim")
        return t

    def show_card(self, rec: Recommendation, guess: TaskGuess, ask: bool) -> str:
        ui = self.app.ui
        best = rec.best
        assert best is not None
        title = f"Task: {task_label(guess)}"
        if guess.confidence < 0.6:
            title += " (best guess)"
        ui.print(Panel(self.details(rec), title=title, title_align="left", border_style="cyan", expand=False))
        if not ask:
            ui.info(f"  switched to {short(best.cand.id)} automatically (/route suggest to be asked first)")
            return "yes"
        cur_name = short(rec.current.cand.id) if rec.current else "the current model"
        opts = Text()
        opts.append("  [y]", style="bold green")
        opts.append(f" switch to {short(best.cand.id)}   ")
        opts.append("[n]", style="bold red")
        opts.append(f" keep {cur_name}   ")
        opts.append("[a]", style="bold cyan")
        opts.append(" always switch automatically   ")
        opts.append("[o]", style="bold yellow")
        opts.append(" stop suggesting")
        ui.print(opts)
        if not ui.interactive:
            return "no"
        while True:
            try:
                ans = ui.console.input("[bold]  > [/bold]").strip().lower()
            except (EOFError, KeyboardInterrupt):
                return "no"
            if ans in ("", "y", "yes"):
                return "yes"
            if ans in ("n", "no"):
                return "no"
            if ans in ("a", "always", "auto"):
                return "always"
            if ans in ("o", "off", "stop"):
                return "off"

    def rank_table(self, task: str, limit: int = 12) -> None:
        mm = self.app.mm
        cands = [c for c in mm.chain() if c.key not in mm.dead]
        current = mm.pinned or mm.current()
        rec = recommend(cands, self.ratings, task, current)
        boards = list(TASKS[task]["boards"])
        table = Table(title=f"Your free models for: {TASKS[task]['label']}  (LMArena, {self.ratings.fetched})",
                      header_style="bold", expand=False)
        table.add_column("#", justify="right", style="dim")
        table.add_column("model")
        table.add_column("provider", style="cyan")
        for b in boards:
            table.add_column(BOARD_TITLES.get(b, b), justify="right")
        table.add_column("eval", justify="right")
        table.add_column("score", justify="right", style="dim")
        for i, r in enumerate(rec.ranked[:limit], 1):
            cells = []
            for b in boards:
                h = next((x for x in r.task.hits if x.board == b), None)
                cells.append(f"{h.rating:.0f} (#{h.rank})" if h else ("est." if r.estimated else "-"))
            mark = "  <- current" if current is not None and r.cand.key == current.key else ""
            ev = evalscores.describe(r.eval).replace(f", < {evalscores.MIN_RUNS} runs: not used", " (few)")
            table.add_row(str(i), short(r.cand.id) + mark, PROVIDER_LABELS.get(r.cand.provider, r.cand.provider),
                          *cells, ev, f"{r.value:.0f}")
        self.app.ui.print(table)
        blended = task in evalscores.EVAL_TASKS
        self.app.ui.info("  score = benchmark rating normalized across leaderboards"
                         + (f", blended {evalscores.EVAL_WEIGHT:.0%} with the eval pass rate when a model has "
                            f">= {evalscores.MIN_RUNS} runs (`freecode eval --model ...`)" if blended else "")
                         + ", minus small penalties for providers with tight free limits and for models that keep "
                         "failing on your tasks (/stats); 'est.' = no benchmark data yet; eval = pass rate in the "
                         "eval suite" + ("" if blended else " (not used for this task)"))


def task_names() -> List[str]:
    return list(TASKS)


def parse_task(arg: str) -> Optional[str]:
    a = (arg or "").strip().lower()
    if not a:
        return None
    aliases = {"code": "coding", "web": "webdev", "ui": "webdev", "frontend": "webdev", "docs": "writing",
               "doc": "writing", "documents": "writing", "write": "writing", "maths": "math", "reasoning": "math",
               "question": "general", "questions": "general", "chat": "general", "image": "vision",
               "images": "vision", "analysis": "data"}
    a = aliases.get(a, a)
    return a if a in TASKS else None


__all__ = ["TaskRouter", "parse_task", "task_names", "PROVIDERS"]


# ----------------------------------------------------------------------------- scout report

def print_scout_report(ui: Any, res: Any, ratings: Ratings, cfg: Dict[str, Any], cands: List[Any]) -> None:
    import time as _time
    from .scout import unlock_hints
    c = ui.console
    src = " · ".join(f"{k}: {v}" for k, v in res.sources.items())
    c.print(Text(f"Model scout — {_time.strftime('%Y-%m-%d %H:%M')}", style="bold bright_cyan"))
    c.print(Text(f"  sources: {src}", style="dim"))
    c.print(Text(f"  ratings: {ratings.source.split(' (')[0]}, updated {ratings.fetched}", style="dim"))
    if res.first_run:
        c.print(Text("  First scan: this is the baseline. From now on FreeCode tells you when new models appear.",
                     style="yellow"))
    elif not res.findings:
        c.print(Text("  No new models since the last scan.", style="green"))
    if res.findings:
        t = Table(title="New since the last scan", header_style="bold", expand=False)
        for col in ("", "model", "where", "LMArena ranks", "how to use it"):
            t.add_column(col)
        for f in res.findings[:30]:
            badge = {"free": "[green]FREE[/green]", "open": "[cyan]OPEN[/cyan]", "paid": "[dim]paid[/dim]"}[f.level]
            where = PROVIDER_LABELS.get(f.provider, "leaderboard" if f.provider == "arena" else f.provider)
            how = f.how + (f" · key: {f.key_url}" if f.level == "free" and not f.have_key and f.key_url else "")
            if f.level == "free" and f.have_key:
                how += " · you have this key"
            t.add_row(badge, f.model, where, f.short_ranks(3) or "-", how)
        c.print(t)
    if res.recent_free:
        t = Table(title="Free models released in the last 30 days (OpenRouter)", header_style="bold", expand=False)
        for col in ("released", "model", "context", "tools"):
            t.add_column(col)
        for m in res.recent_free[:12]:
            t.add_row(_time.strftime("%Y-%m-%d", _time.gmtime(m["created"])),
                      m["id"] + ("  ⚠ prompts logged" if m.get("stealth") else ""),
                      f"{(m.get('context') or 0) // 1000}k", "yes" if m.get("tools") else "no")
        c.print(t)
    if cands and ratings.available:
        t = Table(title="Best free models for each task (with your keys)", header_style="bold", expand=False)
        for col in ("task", "1st", "2nd", "3rd"):
            t.add_column(col)
        for task in ("coding", "webdev", "writing", "math", "data", "general"):
            rec = recommend(cands, ratings, task, None)
            cells = []
            for r in rec.ranked[:3]:
                ph = r.task.primary()
                cells.append(f"{short(r.cand.id)}\n[dim]{ph.rating:.0f} #{ph.rank}[/dim]" if ph and not r.estimated
                             else f"{short(r.cand.id)}\n[dim]no data[/dim]")
            while len(cells) < 3:
                cells.append("-")
            t.add_row(TASKS[task]["label"], *cells)
        c.print(t)
    if cands and ratings.available:
        missing = ratings.unmatched(sorted({c.id for c in cands}))
        if missing:
            from .ratings import USER_ALIASES_FILE
            shown = ", ".join(short(m) for m in missing[:12]) + (f" (+{len(missing) - 12} more)" if len(missing) > 12 else "")
            c.print(Text(f"No benchmark rating found for {len(missing)} of your models: {shown}. They are ranked by an "
                         f"estimate. If one is on LMArena under another name, map it in {USER_ALIASES_FILE}: "
                         '{"aliases": {"<model id>": "<leaderboard name>"}}', style="dim"))
    hints = unlock_hints(cfg, ratings, res.nvidia_ids, res.openrouter)
    if hints:
        c.print(Text("Get more free models:", style="bold"))
        for prov, mid, why, url in hints:
            c.print(Text(f"  • {prov}: {short(mid)} ({why}) → free key: {url}"))
