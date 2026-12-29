"""Routing benchmark: how well does the task classifier (taskclass.py) guess the kind of task? It runs 195
labelled prompts (tests/data/routing_cases.json, English + French, incl. tricky and mixed requests) and fails when
accuracy drops below the floor, so a keyword change that breaks other prompts is caught. Also checks mixed-request
ranking (ratings.rank_mixed) and model-name aliases.
Plan 22: also reports accuracy on a held-out set (tests/data/routing_heldout.json) that is measured, never tuned on.
Run: python tests/test_routing_bench.py [-v] [--live]   (-v lists every wrong guess; --live measures the
small-model fallback with your real keys)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
if "--live" not in sys.argv:  # --live uses your real ~/.freecode (keys, settings)
    os.environ["FREECODE_HOME"] = tempfile.mkdtemp(prefix="freecode-bench-")

from freecode import ratings as ratings_mod  # noqa: E402
from freecode.providers import ModelInfo  # noqa: E402
from freecode.ratings import Ratings, recommend  # noqa: E402
from freecode.taskclass import classify  # noqa: E402

PASS = [0]
FLOOR = 0.95  # accuracy on the labelled set (it was 98.5% when the floor was set); never lower it to pass
CASES = json.loads((ROOT / "tests" / "data" / "routing_cases.json").read_text(encoding="utf-8"))["cases"]
# plan 22: measured only, never tuned on (no floor yet) - an honest estimate of accuracy on new prompts
HELDOUT = json.loads((ROOT / "tests" / "data" / "routing_heldout.json").read_text(encoding="utf-8"))["cases"]


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def test_accuracy(verbose: bool = False):
    wrong, per_task, right_per_task = [], Counter(), Counter()
    for c in CASES:
        g = classify(c["prompt"])
        per_task[c["task"]] += 1
        if g.task in (c["task"], c.get("also")):
            right_per_task[c["task"]] += 1
        else:
            wrong.append((c["prompt"], c["task"], g.task, round(g.confidence, 2)))
    acc = 1 - len(wrong) / len(CASES)
    print(f"  accuracy {acc:.1%} on {len(CASES)} prompts (floor {FLOOR:.0%})")
    for t in sorted(per_task):
        print(f"    {t:<8} {right_per_task[t]:>3}/{per_task[t]:<3}")
    if verbose or acc < FLOOR:
        for w in wrong:
            print(f"    wrong: {w[0]!r}: want {w[1]}, got {w[2]} (confidence {w[3]})")
    ok(len(CASES) >= 150, "the benchmark has enough prompts")
    ok(acc >= FLOOR, f"accuracy {acc:.1%} is below the floor {FLOOR:.0%}")
    ok(all(right_per_task[t] / per_task[t] >= 0.85 for t in per_task), "no task type falls below 85%")


def test_heldout(verbose: bool = False):
    """Held-out accuracy of the keyword classifier, and how many of its misses the small-model fallback can see
    (confidence < classifier.THRESHOLD). The fallback itself needs a real model, so here it is only an upper bound:
    measure it for real with `python tests/test_routing_bench.py --live` (uses your keys, ~1 request per unsure
    prompt)."""
    from freecode.classifier import THRESHOLD
    right, unsure, unsure_wrong, wrong = 0, 0, 0, []
    for c in HELDOUT:
        g = classify(c["prompt"])
        good = g.task in (c["task"], c.get("also"))
        right += good
        if g.confidence < THRESHOLD:
            unsure += 1
            unsure_wrong += not good
        if not good:
            wrong.append((c["prompt"], c["task"], g.task, round(g.confidence, 2)))
    n = len(HELDOUT)
    print(f"  held-out (never tuned on): keywords {right / n:.1%} on {n} prompts; {unsure} unsure "
          f"(< {THRESHOLD}), {unsure_wrong} of the {len(wrong)} misses among them -> with a perfect fallback "
          f"at most {(right + unsure_wrong) / n:.1%}")
    if verbose:
        for w in wrong:
            print(f"    held-out miss: {w[0]!r}: want {w[1]}, got {w[2]} (confidence {w[3]})")
    ok(n >= 50, "the held-out set has enough prompts")


def test_heldout_live():
    """--live: the real fallback (routing_classifier auto) with your keys on the held-out set."""
    from freecode import classifier
    from freecode.config import load_config
    from freecode.router import ModelManager
    cfg = load_config()
    mm = ModelManager(cfg, notice=lambda m: None)
    mm.refresh()
    classifier.CACHE_FILE = Path(tempfile.mkdtemp()) / "route_cache.json"  # never reuse cached answers here
    classifier.reset_cache()
    right = asked = 0
    for c in HELDOUT:
        g = classify(c["prompt"])
        r = classifier.refine(g, c["prompt"], {"routing_classifier": "auto"},
                              lambda t: classifier.ask_model(mm, t))
        asked += r is not g
        right += r.task in (c["task"], c.get("also"))
    print(f"  held-out live: keywords + fallback {right / len(HELDOUT):.1%} ({asked} prompts answered by a model)")


def test_mixed_requests():
    g = classify("write a README and fix the failing build")
    ok(set(g.mix) == {"writing", "coding"} and abs(sum(g.mix.values()) - 1) < 0.02, f"mixed request ({g.mix})")
    ok(classify("build a landing page for my bakery with react and tailwind").mix == {}, "a clear task has no mix")
    ok(classify("what is the difference between tcp and udp?").mix == {}, "general questions never mix")
    r = Ratings.load()
    kimi = ModelInfo("nvidia", "moonshotai/kimi-k3", 108, 256000)
    gem = ModelInfo("gemini", "gemini-3.8-flash", 92, 1000000)
    cands = [kimi, gem]
    only_math = recommend(cands, r, "math", None)
    only_code = recommend(cands, r, "coding", None)
    mixed = recommend(cands, r, "math", None, mix={"math": 0.5, "coding": 0.5})
    vals = {x.cand.key: x.value for x in mixed.ranked}
    m = {x.cand.key: x.value for x in only_math.ranked}
    c = {x.cand.key: x.value for x in only_code.ranked}
    ok(all(abs(vals[k] - (m[k] + c[k]) / 2) < 1e-6 for k in vals), "a mixed rank is the weighted sum of both tasks")
    from freecode.routing import task_label
    ok(task_label(classify("create a landing page and write the marketing copy for it")).count("+") == 1,
       "the card names both tasks")


def test_aliases():
    r = Ratings.load()
    ok(r.hit("mistralai/mistral-large-2-instruct", "overall") is not None, "bundled alias: Mistral Large 2")
    ok(r.hit("moonshotai/kimi-k3", "overall").name.startswith("kimi-k3"), "automatic matching still works")
    ok("devstral-medium-latest" in r.unmatched(["devstral-medium-latest", "moonshotai/kimi-k3"]),
       "unmatched models are reported ('-latest' names are ambiguous on purpose)")
    user = Path(os.environ["FREECODE_HOME"]) / "model_aliases.json"
    old = ratings_mod.USER_ALIASES_FILE
    ratings_mod.USER_ALIASES_FILE = user
    try:
        user.write_text(json.dumps({"aliases": {"devstral-medium-latest": "mistral-medium-2508"}}), encoding="utf-8")
        r2 = Ratings.load()
        h = r2.hit("devstral-medium-latest", "overall")
        ok(h is not None and h.name == "mistral-medium-2508", f"a user alias is used ({h})")
        ok(not r2.unmatched(["devstral-medium-latest"]), "...and the model is no longer unmatched")
    finally:
        ratings_mod.USER_ALIASES_FILE = old


if __name__ == "__main__":
    verbose = "-v" in sys.argv
    fails = 0
    tests = [test_accuracy, test_heldout, test_mixed_requests, test_aliases]
    if "--live" in sys.argv:
        tests.append(test_heldout_live)
    for t in tests:
        try:
            t(verbose) if t in (test_accuracy, test_heldout) else t()
            print("ok  ", t.__name__)
        except Exception as e:
            import traceback
            traceback.print_exc()
            fails += 1
            print("FAIL", t.__name__, e)
    print(f"{PASS[0]} checks passed" + (f", {fails} tests FAILED" if fails else ""))
    sys.exit(1 if fails else 0)
