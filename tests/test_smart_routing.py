"""Tests for smarter model choice (plan 22): the small-model fallback for unsure prompts (called only below the
confidence threshold, answers cached, a failing call keeps the keyword guess); eval results blended into the
ranking (only with enough runs); whole-turn outcomes (undo / rollback / correction / auto-check) in reliability.
Run: python tests/test_smart_routing.py   (no network needed)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-smart-")
os.environ["FREECODE_HOME"] = TMP_HOME
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

from freecode import classifier, evalscores  # noqa: E402
from freecode.providers import ModelInfo, ProviderSpec  # noqa: E402
from freecode.taskclass import classify  # noqa: E402

PASS = [0]


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def fresh_cache():
    classifier.CACHE_FILE = Path(tempfile.mkdtemp(prefix="freecode-cache-")) / "route_cache.json"
    classifier.reset_cache()


class FakeMM:
    """Just enough of router.ModelManager for classifier.ask_model: a mock provider and its models."""

    def __init__(self, port: int, models):
        self.specs = {"mock": ProviderSpec("mock", "Mock", f"http://127.0.0.1:{port}/v1", ["MOCK_KEY"], "")}
        self.cfg = {"providers": {"mock": {"api_key": "t"}}}
        self.models = [ModelInfo("mock", m, 50, 32000) for m in models]
        self.guard = None
        self.usage = {"requests": 0, "prompt": 0, "completion": 0}
        self.dead = set()

    def chain(self):
        return list(self.models)

    def usable(self, c):
        return c.key not in self.dead


def test_parse_answer():
    ok(classifier.parse_answer("Webdev.") == "webdev", "plain word with a dot")
    ok(classifier.parse_answer("**coding**") == "coding", "markdown")
    ok(classifier.parse_answer("<think>maybe math?</think>Category: data") == "data", "thinking is ignored")
    ok(classifier.parse_answer("Mathematics") == "math", "synonym")
    ok(classifier.parse_answer("I cannot tell") is None, "no category -> None")
    ok(classifier.parse_answer("") is None, "empty -> None")


def test_threshold_and_cache():
    fresh_cache()
    calls = []

    def ask(text):
        calls.append(text)
        return ("webdev", "mock:fast-model")

    cfg = {"routing_classifier": "auto"}
    sure = classify("write a README for my project")
    ok(sure.confidence >= classifier.THRESHOLD, f"a clear prompt is sure ({sure.confidence})")
    ok(classifier.refine(sure, "write a README for my project", cfg, ask) is sure and not calls,
       "sure keyword guess: no model call")
    text = "the svg logo is blurry in safari"
    unsure = classify(text)
    ok(unsure.confidence < classifier.THRESHOLD, f"a prompt without keywords is unsure ({unsure.confidence})")
    g = classifier.refine(unsure, text, cfg, ask)
    ok(g.task == "webdev" and len(calls) == 1 and "fast-model" in g.reason, f"unsure -> asked the model ({g})")
    g2 = classifier.refine(classify(text), "  The SVG logo is blurry in Safari ", cfg, ask)
    ok(g2.task == "webdev" and len(calls) == 1 and "cached" in g2.reason, "same prompt again -> cached, no call")
    saved = json.loads(classifier.CACHE_FILE.read_text(encoding="utf-8"))
    ok(len(saved["answers"]) == 1 and text not in json.dumps(saved), "cached on disk by hash (no prompt text)")
    classifier.reset_cache()
    ok(classifier.refine(classify(text), text, cfg, None).task == "webdev", "cache survives a restart; ask=None "
                                                                               "uses cached answers only")
    ok(classifier.refine(classify("give me three titles for a talk"), "give me three titles for a talk", cfg,
                         None).task == "coding", "ask=None and nothing cached -> keyword guess")
    # modes
    other = "put a contact form at the bottom"
    ok(classifier.refine(classify(other), other, {"routing_classifier": "keywords"}, ask).task == "coding"
       and len(calls) == 1, "keywords mode never asks")
    ok(classifier.refine(sure, "write a README for my project", {"routing_classifier": "model"}, ask).task
       == "webdev" and len(calls) == 2, "model mode asks even when the keywords are sure")
    follow = classify("yes", previous="writing")
    ok(classifier.refine(follow, "yes", {"routing_classifier": "model"}, ask).task == "writing" and len(calls) == 2,
       "follow-ups keep the previous task without asking")
    ok(classifier.refine(classify("x", has_images=True), "x", cfg, ask).task == "vision", "images: no model call")


def test_failure_keeps_keyword_guess():
    fresh_cache()
    text = "fill the missing values in the temperature column"
    guess = classify(text)

    def boom(t):
        raise RuntimeError("network down")
    ok(classifier.refine(guess, text, {}, boom).task == guess.task, "an exception keeps the keyword guess")
    ok(classifier.refine(guess, text, {}, lambda t: None).task == guess.task, "no answer keeps the keyword guess")
    ok(classifier.cached(text) is None, "failures are not cached")


def test_ask_model_against_mock_server():
    import mock_server
    fresh_cache()
    srv = mock_server.start()
    port = srv.server_address[1]
    try:
        mm = FakeMM(port, ["mock-agent", "mock-flash"])
        ok(classifier.fastest(mm).id == "mock-flash", "the fastest-looking model is asked")
        mock_server.LOG.clear()
        got = classifier.ask_model(mm, "the svg logo is blurry in safari")
        ok(got == ("webdev", "mock:mock-flash"), f"answer parsed ({got})")
        req = mock_server.LOG[-1]
        ok(req["max_tokens"] <= 20 and not req.get("tools"), "<= 20 output tokens, no tools")
        ok(mm.usage["requests"] == 1, "the request is counted")
        think = FakeMM(port, ["mock-think"])
        ok(classifier.ask_model(think, "recommend a good book about habits") == ("general", "mock:mock-think"),
           "a thinking model's <think> part is ignored")
        ok(classifier.ask_model(FakeMM(port, ["mock-429"]), "anything") is None, "rate limited -> None")
        down = FakeMM(port, ["mock-agent"])
        down.dead.add("mock:mock-agent")
        ok(classifier.ask_model(down, "anything") is None, "no usable model -> None")
        # end to end through refine
        text = "the login form looks broken on iphone"
        g = classifier.refine(classify(text), text, {}, lambda t: classifier.ask_model(mm, t))
        ok(g.task == "webdev" and classifier.cached(text)["model"] == "mock:mock-flash", "refine + cache")
    finally:
        srv.shutdown()
    dead_port = FakeMM(1, ["mock-agent"])   # nothing listens on port 1: connection refused, quickly
    ok(classifier.ask_model(dead_port, "anything") is None, "connection error -> None")


def write_results(folder: Path, name: str, date: str, per_model) -> None:
    runs = []
    for key, (passed, failed, skipped) in per_model.items():
        runs += [{"task": f"t{i}", "status": "pass", "model": key} for i in range(passed)]
        runs += [{"task": f"f{i}", "status": "fail", "model": key} for i in range(failed)]
        runs += [{"task": f"s{i}", "status": "skipped", "model": key} for i in range(skipped)]
    (folder / name).write_text(json.dumps({"label": name, "date": date, "summary": {}, "runs": runs}),
                               encoding="utf-8")


def test_eval_blending():
    from freecode.ratings import Ratings, rank_models, recommend
    folder = Path(tempfile.mkdtemp(prefix="freecode-evals-"))
    evalscores.RESULT_DIRS = [folder]
    evalscores.reset()
    r = Ratings.load()
    kimi = ModelInfo("nvidia", "moonshotai/kimi-k3", 108, 256000)
    gem = ModelInfo("gemini", "gemini-3.8-flash", 92, 1000000)
    order = lambda task: [x.cand.key for x in rank_models([kimi, gem], r, task)]  # noqa: E731
    base = order("coding")
    ok(base[0] == kimi.key, f"arena alone: kimi first for coding ({base})")
    # too few runs: no change, but the score is known and shown
    write_results(folder, "2026-10-01-few.json", "2026-10-01T10:00:00",
                  {kimi.key: (1, 8, 3), gem.key: (9, 0, 0)})
    evalscores.reset()
    ok(order("coding") == base, "fewer than 10 counted runs (skipped ones don't count) -> order unchanged")
    ok(evalscores.get(kimi.key).runs == 9 and "not used" in evalscores.describe(evalscores.get(kimi.key)),
       "...but the score is read and described")
    # enough runs: kimi fails most tasks, gemini passes all -> gemini first for coding, not for writing
    write_results(folder, "2026-10-12-full.json", "2026-10-12T10:00:00",
                  {kimi.key: (2, 10, 0), gem.key: (12, 0, 0)})
    evalscores.reset()
    ranked = rank_models([kimi, gem], r, "coding")
    ok([x.cand.key for x in ranked] == [gem.key, kimi.key], "with >= 10 runs the eval pass rate changes the order")
    k = next(x for x in ranked if x.cand.key == kimi.key)
    ok(abs(k.value - (0.7 * k.arena_value + 0.3 * (2 / 12 - 0.6) * 250)) < 1e-6, "70% arena + 30% eval points")
    ok(order("writing") == [x.cand.key for x in rank_models([kimi, gem], r, "writing")] and
       all(x.value == x.arena_value for x in rank_models([kimi, gem], r, "writing")),
       "writing: eval results are not blended in")
    rec = recommend([kimi, gem], r, "coding", kimi, mix={"coding": 0.5, "writing": 0.5})
    ok(all(x.eval is not None for x in rec.ranked), "mixed ranking keeps the eval score for display")
    # the newest file that ran a model wins; an older file can't override it
    write_results(folder, "2026-09-01-old.json", "2026-09-01T10:00:00", {kimi.key: (20, 0, 0)})
    evalscores.reset()
    ok(evalscores.get(kimi.key).source == "2026-10-12-full.json", "newest results file per model")
    (folder / "broken.json").write_text("{not json", encoding="utf-8")
    evalscores.reset()
    ok(evalscores.get(gem.key).runs == 12, "a broken results file is skipped")
    evalscores.RESULT_DIRS = [Path(tempfile.mkdtemp())]
    evalscores.reset()


def test_outcomes_in_reliability():
    from freecode import modelstats as ms
    ms.reset()
    key = "nvidia:some/model"
    for _ in range(10):
        ms.record_ok(key, "coding")
    for _ in range(2):
        ms.record_fail(key, "bad_tool_call", "coding")
    calls_only = ms.reliability(key, "coding")
    ok(abs(calls_only - 10 / 12) < 0.01, f"call-level reliability ({calls_only})")
    for _ in range(4):
        ms.record_outcome(key, "coding", True)
    ok(abs(ms.reliability(key, "coding") - calls_only) < 0.01, "fewer than 5 turns: outcomes not used yet")
    ms.record_outcome(key, "coding", True)
    rel = ms.reliability(key, "coding")
    ok(abs(rel - (0.5 * 10 / 12 + 0.5 * 1.0)) < 0.01 and rel >= ms.GOOD_AT and ms.penalty(key, "coding") == 0,
       f"5 good turns lift reliability above 90%: no penalty any more ({rel:.2f})")
    for _ in range(10):
        ms.record_outcome(key, "coding", False)
    ok(ms.reliability(key, "coding") < calls_only and ms.penalty(key, "coding") > 0, "bad turns lower it")
    ok("turns kept" in ms.describe(key, "coding"), f"the card says so ({ms.describe(key, 'coding')})")
    other = "gemini:only-turns"
    for good in (True, True, True, True, False):
        ms.record_outcome(other, "writing", good)
    ok(abs(ms.reliability(other, "writing") - 0.8) < 0.01, "outcomes alone are enough (no call stats)")
    ok(abs(ms.reliability(other, "coding") - 0.8) < 0.01, "another task falls back to all of the model's turns")
    rows = {r[0]: r for r in ms.table()}
    ok(rows[other][4] == "80% of 5", f"/stats shows turns kept ({rows[other]})")
    raw = json.loads(ms.STATS_FILE.read_text(encoding="utf-8"))
    ok(round(raw["models"][other]["outcomes"]["writing"]["good"]) == 4, "saved in model_stats.json")
    ms._data = None   # reload from disk
    ok(abs(ms.reliability(other, "writing") - 0.8) < 0.01, "survives a restart")
    ms.reset()


def test_turn_outcomes_in_the_app():
    import mock_server
    from freecode import cli
    from freecode import modelstats as ms
    ms.reset()
    srv = mock_server.start()
    proj = Path(tempfile.mkdtemp(prefix="freecode-proj-"))
    (Path(TMP_HOME) / "config.json").write_text(json.dumps({
        "model": "mock:mock-agent", "scout": False, "health_check": False, "update_check": False, "routing": "off",
        "auto_check": "off", "git_checkpoints": False,
        "providers": {"mock": {"base_url": f"http://127.0.0.1:{srv.server_address[1]}/v1",
                               "api_key": "t", "key_envs": ["MOCK_KEY"]},
                      "ollama": {"enabled": False}}}))
    try:
        app = cli.App(cli.build_parser().parse_args(["--cwd", str(proj), "--yolo"]))
        app.ensure_models(allow_setup=False)
        app.ui.info = lambda *a, **k: None
        key = "mock:mock-agent"

        def outs():
            e = ms.get(key) or {}
            o = (e.get("outcomes") or {}).get("*") or {"good": 0, "bad": 0}
            return round(o["good"]), round(o["bad"])
        app.submit("create hello.py that prints hello")
        ok(app.agent.pending_outcome is not None and app.agent.pending_outcome[0] == key and outs() == (0, 0),
           "a finished turn waits for what the user does next")
        app.submit("thanks, now explain it")
        ok(outs() == (1, 0), f"moving on = good ({outs()})")
        app.submit("no, that's wrong - use a function instead")
        ok(outs() == (1, 1), f"a correction in the next message = bad ({outs()})")
        app.submit("create hello.py again")   # moving on: the corrected turn itself counts as good
        app.handle_command("/undo")
        ok(outs() == (2, 2) and app.agent.pending_outcome is None, f"/undo = bad ({outs()})")
        app.handle_command("/undo")
        app.submit("ok")
        ok(outs() == (2, 2), "nothing pending -> nothing recorded")
        # the auto-check: a check that still fails makes the turn bad at once; a passing one leaves it pending
        app.agent.pending_outcome = None
        app.agent._turn_check = "failed"
        app.agent._turn_finished(-1)
        ok(outs() == (2, 3) and app.agent.pending_outcome is None, "auto-check still failing = bad right away")
        app.agent._turn_check = "passed"
        app.agent._turn_finished(-1)
        ok(app.agent.pending_outcome == (key, app.mm.task), "auto-check passed: judged by the next message")
        app.agent.pending_outcome = None
        app.agent._turn_finished(app.mm.usage["requests"])
        ok(app.agent.pending_outcome is None and outs() == (2, 3), "a turn without a model answer is not judged")
    finally:
        srv.shutdown()
        ms.reset()


TESTS = (test_parse_answer, test_threshold_and_cache, test_failure_keeps_keyword_guess,
         test_ask_model_against_mock_server, test_eval_blending, test_outcomes_in_reliability,
         test_turn_outcomes_in_the_app)

if __name__ == "__main__":
    fails = 0
    for t in TESTS:
        try:
            t()
            print("ok  ", t.__name__)
        except Exception as e:
            import traceback
            traceback.print_exc()
            fails += 1
            print("FAIL", t.__name__, e)
    print(f"{PASS[0]} checks passed" + (f", {fails} tests FAILED" if fails else ""))
    sys.exit(1 if fails else 0)
