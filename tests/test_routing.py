"""Tests for task classification, ratings/ranking, the model scout and the routing card.
Run: python tests/test_routing.py   (no network needed)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-routing-")
os.environ["FREECODE_HOME"] = TMP_HOME  # before importing freecode (paths are computed at import)
for k in ("NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
          "CEREBRAS_API_KEY", "MISTRAL_API_KEY", "ZAI_API_KEY"):
    os.environ.pop(k, None)

from freecode import scout as scout_mod  # noqa: E402
from freecode.providers import ModelInfo  # noqa: E402
from freecode.ratings import Ratings, normalize, recommend  # noqa: E402
from freecode.taskclass import classify  # noqa: E402

PASS = [0]


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def test_classifier():
    samples = [
        ("write a README for this project", "writing"),
        ("write a python script that renames my photos by date", "coding"),
        ("build a landing page for my bakery with react and tailwind", "webdev"),
        ("fix the bug in the navbar", "coding"),
        ("make the dashboard look nicer", "webdev"),
        ("what is the difference between tcp and udp?", "general"),
        ("solve this equation 2x+3=7", "math"),
        ("analyze sales.csv and make a chart of monthly revenue", "data"),
        ("draft a cover letter for a junior developer job", "writing"),
        ("rédige un rapport de stage sur mon projet", "writing"),
        ("the app crashes with TypeError: undefined is not a function", "coding"),
        ("write documentation for the API endpoints in docs/api.md", "writing"),
        ("add dark mode to the settings page", "webdev"),
        ("prove that the sum of two even numbers is even", "math"),
        ("create a snake game in the browser", "webdev"),
        ("make a snake game in python", "coding"),
        ("refactor utils.py and add unit tests", "coding"),
        ("summarize this article for me", "writing"),
        ("translate the README into French", "writing"),
    ]
    wrong = [(t, classify(t).task, want) for t, want in samples if classify(t).task != want]
    ok(not wrong, f"classifier mistakes: {wrong}")
    ok(classify("continue", previous="writing").task == "writing", "follow-up keeps the previous task")
    ok(classify("yes", previous="math").task == "math", "yes keeps the previous task")
    ok(classify("look at this", has_images=True).task == "vision", "image -> vision")
    ok(classify('fix it\n\n<file path="notes.md">\nwrite a report essay letter\n</file>').task == "coding",
       "attached file contents are ignored")


def test_ratings_and_recommend():
    r = Ratings.load()
    ok(r.available and r.fetched, "bundled snapshot loads")
    for model, expect in [("moonshotai/kimi-k3", "kimi-k3-max"), ("z-ai/glm-5.3", "glm-5.3-max"),
                          ("deepseek-ai/deepseek-v4.1-flash", "deepseek-v4.1-flash-max"),
                          ("google/gemma-4-31b-it", "gemma-4-31b"), ("qwen/qwen3.8-27b:free", "qwen3.8-27b"),
                          ("llama-3.3-70b-versatile", "llama-3.3-70b-instruct")]:
        h = r.hit(model, "overall")
        ok(h is not None and h.name == expect, f"match {model} -> {h.name if h else None}")
    ok(r.hit("mistral-large-latest", "overall") is None, "ambiguous 'latest' ids are not matched")
    ok(normalize("qwen-3-235b-a22b-instruct-2507") == "qwen3-235b-a22b", "normalize qwen/date/instruct")
    kimi = ModelInfo("nvidia", "moonshotai/kimi-k3", 108, 256000)
    gem = ModelInfo("gemini", "gemini-3.8-flash", 92, 1000000)
    groq = ModelInfo("groq", "openai/gpt-oss-120b", 69, 24000)
    unrated = ModelInfo("mistral", "devstral-medium-latest", 90, 128000)
    cands = [kimi, gem, groq, unrated]
    rec = recommend(cands, r, "coding", kimi)
    ok(rec.best.cand is kimi and not rec.should_switch, "coding: stay on kimi-k3")
    rec = recommend(cands, r, "math", kimi)
    ok(rec.best.cand is gem and rec.should_switch, "math: suggest gemini flash")
    ok(rec.ranked[-1].cand in (groq, unrated), "penalized/unrated models rank last")
    est = [x for x in rec.ranked if x.cand is unrated][0]
    ok(est.estimated, "unrated model is marked estimated")
    rec = recommend(cands, r, "vision", kimi)
    ok(all(x.cand is not groq for x in rec.ranked), "vision excludes non-vision models")


PAGE = ('<script>self.__next_f.push([1,"1c:[\\"$\\",\\"$L40\\",null,{\\"leaderboard\\":{\\"arenaSlug\\":\\"text\\",'
        '\\"leaderboardSlug\\":\\"coding\\",\\"entries\\":[{\\"rank\\":1,\\"modelDisplayName\\":\\"super-model-x\\",'
        '\\"rating\\":1600.5,\\"votes\\":10,\\"modelOrganization\\":\\"Acme\\",\\"license\\":\\"MIT\\"},'
        '{\\"rank\\":2,\\"modelDisplayName\\":\\"weird ] name\\",\\"rating\\":1500,\\"votes\\":5,'
        '\\"modelOrganization\\":\\"B\\",\\"license\\":\\"Proprietary\\"}]}}]"])</script>')


def test_arena_parser():
    meta, entries = scout_mod.parse_arena_page(PAGE)
    ok(meta == ("text", "coding"), f"meta {meta}")
    ok([e["modelDisplayName"] for e in entries] == ["super-model-x", "weird ] name"], f"entries {entries}")
    ok(scout_mod.parse_arena_page("<html>nothing</html>")[1] == [], "no data -> empty")
    ok(scout_mod.clean_name("gemini-3.8-flash-high") == "gemini-3.8-flash", "clean_name")


def test_scout_diff():
    base_ids = ["moonshotai/kimi-k3", "z-ai/glm-5.3"]
    state = {"or": [{"id": "a/old-model", "name": "old", "created": 1, "free": False, "context": 1000,
                     "tools": True, "text": True}],
             "nv": list(base_ids), "arena_extra": []}
    snap = json.loads((ROOT / "src/freecode/data/arena_snapshot.json").read_text())

    def fake_arena(timeout=40):
        d = json.loads(json.dumps(snap))
        for name, org, lic in state["arena_extra"]:
            d["boards"]["overall"]["rows"].insert(0, [name, 1600.0, 1, 100, org, lic])
            d["boards"]["coding"]["rows"].insert(0, [name, 1650.0, 1, 100, org, lic])
        return d

    scout_mod.fetch_arena = fake_arena
    scout_mod.fetch_openrouter = lambda timeout=30: list(state["or"])
    scout_mod.fetch_nvidia = lambda timeout=30: list(state["nv"])
    cfg = {"providers": {"ollama": {"enabled": False}}}
    os.environ["NVIDIA_API_KEY"] = "nvapi-test"
    try:
        sc = scout_mod.Scout(cfg)
        r1 = sc.run()
        ok(r1.first_run and not r1.notify and r1.ratings_updated, "first run is a silent baseline")
        now = int(time.time())
        state["nv"].append("newlab/brand-new-coder-9b")
        state["or"] += [{"id": "newlab/free-thing:free", "name": "x", "created": now, "free": True, "context": 8000,
                         "tools": True, "text": True},
                        {"id": "bigco/paid-thing", "name": "y", "created": now, "free": False, "context": 8000,
                         "tools": True, "text": True},
                        {"id": "musicco/song-maker:free", "name": "z", "created": now, "free": True,
                         "context": 8000, "tools": False, "text": False},
                        {"id": "stealth/space-bunny-alpha", "name": "s", "created": now, "free": True,
                         "context": 8000, "tools": True, "text": True, "stealth": True}]
        state["arena_extra"] = [("open-giant-2-max", "OpenLab", "Apache 2.0"), ("closed-mega-9", "BigCo", "Proprietary")]
        r2 = sc.run()
        models = {f.model: f for f in r2.findings}
        ok("newlab/brand-new-coder-9b" in models and models["newlab/brand-new-coder-9b"].level == "free",
           "new NVIDIA model found as free")
        ok(models["newlab/brand-new-coder-9b"].have_key, "user has the NVIDIA key")
        ok("newlab/free-thing:free" in models and models["newlab/free-thing:free"].level == "free", "new OR free")
        ok(models.get("bigco/paid-thing") and models["bigco/paid-thing"].level == "paid", "new OR paid")
        ok("musicco/song-maker:free" not in models, "non-text models ignored")
        ok(models.get("open-giant-2") and models["open-giant-2"].level == "open", "open-weights leaderboard entry")
        ok(models.get("closed-mega-9") and models["closed-mega-9"].level == "paid", "proprietary leaderboard entry")
        notified = {f.model for f in r2.notify}
        ok({"newlab/brand-new-coder-9b", "newlab/free-thing:free", "open-giant-2"} <= notified,
           f"free + well-ranked open models are notified: {notified}")
        ok("bigco/paid-thing" not in notified, "paid models are not notified")
        msg = models["newlab/free-thing:free"].message()
        ok("openrouter.ai/keys" in msg, "message tells where to get a key: " + msg)
        ok("/model brand-new-coder-9b" in models["newlab/brand-new-coder-9b"].message(), "have-key message")
        ok("logged" in models["stealth/space-bunny-alpha"].message(), "stealth model message warns about logging")
        ok("logged" not in msg, "normal models get no stealth warning")
        r3 = sc.run()
        ok(not r3.findings and not r3.notify, "nothing new on the next run")
        ok(not sc.due(), "not due right after a run")
    finally:
        os.environ.pop("NVIDIA_API_KEY", None)


def test_stealth():
    ok(scout_mod.is_stealth("stealth/space-bunny-alpha", ""), "stealth/ prefix")
    ok(not scout_mod.is_stealth("openrouter/free", ""), "openrouter/free is not stealth")
    ok(not scout_mod.is_stealth("openrouter/auto", ""), "openrouter/auto is not stealth")
    ok(scout_mod.is_stealth("openrouter/sonoma-sky-alpha", ""), "other openrouter/ models are stealth")
    ok(scout_mod.is_stealth("x/model", "All prompts are logged by the provider."), "'logged' in the description")
    ok(scout_mod.is_stealth("x/model", "A Cloaked model from a major lab"), "'cloaked' in the description")
    ok(not scout_mod.is_stealth("meta-llama/llama-4:free", "A fast model."), "normal model")


def test_toast_script():
    """The notification script is built safely - checked without showing a real pop-up."""
    import base64
    calls = []

    class FakePopen:
        def __init__(self, args, **kw):
            calls.append(args)

    saved = (scout_mod.IS_WINDOWS, scout_mod.subprocess.Popen, scout_mod.register_toast_app_id,
             list(scout_mod._app_id_cache))
    try:
        scout_mod.IS_WINDOWS = True
        scout_mod.subprocess.Popen = FakePopen
        scout_mod._app_id_cache.clear()
        scout_mod.register_toast_app_id = lambda: True
        title, body = 'New "free" model', "Kimi’s $HOME `x` & <tags> → café 'quoted'"
        ok(scout_mod.windows_toast(title, body, "https://build.nvidia.com/?a=1&b=2") is True, "toast launched")
        args = calls[-1]
        ok(args[0] == "powershell" and "-EncodedCommand" in args, "runs PowerShell hidden with an encoded script")
        ps = base64.b64decode(args[-1]).decode("utf-16-le")
        ok(all(ord(c) < 128 for c in ps), "script is pure ASCII (curly quotes can't break it)")
        ok("CreateToastNotifier('FreeCode.Agent')" in ps, "sent as FreeCode when the app id is registered")
        xml = ps.split("$x.LoadXml('", 1)[1].split("'); ", 1)[0]
        ok("'" not in xml and "$HOME" in xml and "`x`" in xml, "XML sits in a single-quoted string ($ and ` literal)")
        ok("&quot;free&quot;" in xml and "&amp; &lt;tags&gt;" in xml and "&#8217;" in xml and "&#8594;" in xml
           and "&apos;quoted&apos;" in xml, "text is XML-escaped")
        ok('launch="https://build.nvidia.com/?a=1&amp;b=2"' in xml, "click opens the escaped URL")
        scout_mod._app_id_cache.clear()
        scout_mod.register_toast_app_id = lambda: False
        scout_mod.windows_toast("t", "b")
        ps = base64.b64decode(calls[-1][-1]).decode("utf-16-le")
        ok(scout_mod.POWERSHELL_APP_ID in ps, "falls back to PowerShell's app id")
        ok(scout_mod.TOAST_ICON.exists(), "notification icon is bundled")
    finally:
        (scout_mod.IS_WINDOWS, scout_mod.subprocess.Popen, scout_mod.register_toast_app_id) = saved[:3]
        scout_mod._app_id_cache[:] = saved[3]


def test_routing_repl():
    """Drive the REPL: a writing prompt shows the card, 'y' switches to the better-rated model."""
    import mock_server
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from freecode import cli
    srv = mock_server.start()
    proj = Path(tempfile.mkdtemp(prefix="freecode-proj-"))
    home = Path(os.environ["FREECODE_HOME"])
    (home / "config.json").write_text(json.dumps({
        "model": "auto", "scout": False, "health_check": False,
        "providers": {"mock": {"base_url": f"http://127.0.0.1:{srv.server_address[1]}/v1", "api_key": "t",
                               "key_envs": ["MOCK_KEY"]}, "ollama": {"enabled": False}},
        "extra_models": ["mock:moonshotai/kimi-k3", "mock:gemini-3.8-flash"],
    }))
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    app = cli.App(cli.build_parser().parse_args(["--cwd", str(proj), "--yolo"]))
    app.ensure_models(allow_setup=False)
    ok(app.mm.current().id == "moonshotai/kimi-k3", "starts on kimi-k3 (top of the chain)")
    with create_pipe_input() as inp:
        orig = app.ui._make_session
        app.ui._make_session = lambda: orig(pt_input=inp, pt_output=DummyOutput())
        app.ui.interactive = True
        answers = iter(["y"])
        app.ui.console.input = lambda *a, **k: next(answers)   # the card's question
        script = [("prove that the square root of 2 is irrational", 3.0), ("/why", 0.5), ("/rank math", 0.5),
                  ("/exit", 0.5)]

        def feeder():
            time.sleep(1.0)
            for text, pause in script:
                inp.send_text(text + "\r")
                time.sleep(pause)
        threading.Thread(target=feeder, daemon=True).start()
        app.repl()
    last = mock_server.LOG[-1]
    ok(last["model"] == "gemini-3.8-flash", f"math prompt answered by gemini-3.8-flash (got {last['model']})")
    ok(app.router.last_task == "math", "router remembered the task")
    srv.shutdown()


if __name__ == "__main__":
    fails = 0
    for t in (test_classifier, test_ratings_and_recommend, test_arena_parser, test_stealth, test_scout_diff,
              test_toast_script, test_routing_repl):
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
