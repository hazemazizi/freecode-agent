"""Tests for planner + worker (plan 17): the planner gets read-only tools, the worker gets the plan, one review
round, single-model mode when the planner is unavailable, model choice and the "big task" rule.
Run: python tests/test_team.py   (no network needed: a local fake provider with two models answers)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-team-")
os.environ["FREECODE_HOME"] = TMP_HOME
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
for k in ("NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY"):
    os.environ.pop(k, None)

from freecode import cli, team  # noqa: E402
from freecode.providers import ModelInfo  # noqa: E402
from freecode.router import ModelManager  # noqa: E402
from freecode.tools import READ_ONLY_NAMES  # noqa: E402

PASS = [0]
LOG = []
REVIEW = {"answer": "1. calc.py: the function must be called `plus`, not `add`."}
PLANNER, WORKER = "big-planner", "small-worker-flash"


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def reply(model, messages, tools):
    """The fake models' behaviour."""
    last_user = next(m for m in reversed(messages) if m["role"] == "user")["content"]
    done_tools = sum(1 for m in messages if m["role"] == "tool")
    if model == PLANNER:
        if not tools:  # the review request (no tools)
            return {"content": REVIEW["answer"]}
        if done_tools == 0:
            return {"calls": [("list_dir", {"path": "."})]}
        return {"content": "PLAN\n1. Create calc.py with a function add(a, b) that returns a + b.\n"
                           "FILES: calc.py\nCHECKS: python -c \"import calc\""}
    # the worker
    if "asks for these fixes" in str(last_user):
        if done_tools and messages[-1]["role"] == "tool":
            return {"content": "Renamed the function to plus."}
        return {"calls": [("write_file", {"path": "calc.py", "content": "def plus(a, b):\n    return a + b\n"})]}
    if messages[-1]["role"] == "tool":
        return {"content": "Done: calc.py has add(a, b)."}
    return {"calls": [("write_file", {"path": "calc.py", "content": "def add(a, b):\n    return a + b\n"})]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, json.dumps({"data": [{"id": PLANNER}, {"id": WORKER}]}))

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        model, tools = req.get("model"), [t["function"]["name"] for t in req.get("tools") or []]
        LOG.append({"model": model, "tools": tools, "messages": req.get("messages", [])})
        act = reply(model, req.get("messages", []), tools)
        delta = {"content": act.get("content", "")}
        if act.get("calls"):
            delta["tool_calls"] = [{"index": i, "id": f"c{i}", "type": "function",
                                    "function": {"name": n, "arguments": json.dumps(a)}}
                                   for i, (n, a) in enumerate(act["calls"])]
        events = [{"choices": [{"index": 0, "delta": delta}]},
                  {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if act.get("calls") else "stop"}]}]
        self._send(200, "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n", "text/event-stream")


SRV = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=SRV.serve_forever, daemon=True).start()


def make_app(**cfg_extra):
    proj = Path(tempfile.mkdtemp(prefix="freecode-proj-"))
    cfg = {"scout": False, "health_check": False, "update_check": False, "routing": "off", "auto_check": "off",
           "git_checkpoints": False, "planner_worker": "on",
           "providers": {"mock": {"base_url": f"http://127.0.0.1:{SRV.server_address[1]}/v1", "api_key": "t",
                                  "key_envs": ["MOCK_KEY"]}, "ollama": {"enabled": False}},
           "extra_models": [f"mock:{PLANNER}", f"mock:{WORKER}"]}
    cfg.update(cfg_extra)
    (Path(TMP_HOME) / "config.json").write_text(json.dumps(cfg))
    app = cli.App(cli.build_parser().parse_args(["--cwd", str(proj), "--yolo"]))
    app.ensure_models(allow_setup=False)
    infos = []
    app.ui.info = infos.append
    return app, proj, infos


def test_planner_worker_review():
    LOG.clear()
    app, proj, infos = make_app()
    pair = team.choose(app.mm, app.ratings, "coding")
    ok(pair and pair[0].id == PLANNER and pair[1].id == WORKER, f"planner and worker chosen ({pair})")
    app.submit("write calc.py with an add function")
    planner_calls = [r for r in LOG if r["model"] == PLANNER and r["tools"]]
    ok(planner_calls and all(set(r["tools"]) <= READ_ONLY_NAMES for r in planner_calls),
       f"the planner only gets read-only tools ({planner_calls[0]['tools'] if planner_calls else None})")
    ok(any(r["messages"][-1]["role"] == "tool" for r in planner_calls), "the planner explored the project")
    worker_first = next(r for r in LOG if r["model"] == WORKER)
    users = [m["content"] for m in worker_first["messages"] if m["role"] == "user"]
    ok(any("PLAN" in str(u) and "Create calc.py" in str(u) for u in users), "the worker gets the plan")
    ok("write_file" in worker_first["tools"] and "shell" in worker_first["tools"], "the worker gets all tools")
    review = [r for r in LOG if r["model"] == PLANNER and not r["tools"]]
    ok(len(review) == 1 and "def add" in json.dumps(review[0]["messages"]), "the planner reviews the diff once")
    ok(any("asks for these fixes" in str(m.get("content")) for r in LOG if r["model"] == WORKER
           for m in r["messages"]), "the worker gets the review's fixes")
    ok((proj / "calc.py").read_text() == "def plus(a, b):\n    return a + b\n", "the fix round was applied")
    ok(any("team · plan: big-planner · work: small-worker-flash" in i for i in infos), "team line shown")
    line = next((i for i in infos if i.strip().startswith("requests per model:")), "")
    ok(PLANNER in line and WORKER in line, f"requests per model shown ({line})")
    ok(app.mm.pinned is None, "the model choice is back to automatic afterwards")

    # review says OK -> no fix round
    LOG.clear()
    REVIEW["answer"] = "OK"
    app.handle_command("/clear")
    app.submit("write calc.py with an add function")
    ok(not any("asks for these fixes" in json.dumps(r["messages"]) for r in LOG), "review OK: no fix round")
    REVIEW["answer"] = "1. calc.py: the function must be called `plus`, not `add`."


def test_single_model_when_planner_unavailable():
    LOG.clear()
    app, proj, infos = make_app()
    notes = []
    app.ui.notice = notes.append
    app.mm.dead.add(f"mock:{PLANNER}")  # e.g. retired, or failed the start-up check
    app.submit("write calc.py with an add function")
    ok(not any(r["model"] == PLANNER for r in LOG), "the unavailable planner is never called")
    ok(any("single-model mode" in n for n in notes), f"the user is told ({notes})")
    ok((proj / "calc.py").exists(), "the task still gets done by one model")

    # off: no team; /plan-do forces it for one task
    LOG.clear()
    app2, _, _ = make_app(planner_worker="off")
    app2.submit("write calc.py with an add function")
    ok(LOG and not any("A planner model" in json.dumps(r["messages"]) for r in LOG)
       and all("write_file" in r["tools"] for r in LOG), "planner_worker off: a normal turn, no plan")
    LOG.clear()
    app2.handle_command("/plan-do write calc.py with an add function")
    ok(any(r["model"] == PLANNER and r["tools"] for r in LOG) and any(r["model"] == WORKER for r in LOG),
       "/plan-do uses planner + worker once")
    app2.handle_command("/team auto")
    ok(app2.cfg["planner_worker"] == "auto", "/team auto switches the mode")


def test_choice_and_big_tasks():
    mm = ModelManager({}, notice=lambda s: None)
    kimi = ModelInfo("nvidia", "moonshotai/kimi-k3", 108, 256000)
    glm = ModelInfo("nvidia", "z-ai/glm-5.3", 105, 200000)
    flash = ModelInfo("gemini", "gemini-3.8-flash", 92, 1000000)
    mm.candidates = [kimi, glm, flash]
    from freecode.ratings import Ratings
    r = Ratings.load()
    planner, worker = team.choose(mm, r, "coding")
    ok(planner.key == kimi.key and worker.key == flash.key, f"strong planner, fast worker ({planner.id}, {worker.id})")
    mm.set_cooldown(kimi, 600, "not responding")
    planner, worker = team.choose(mm, r, "coding")
    ok(kimi.key not in (planner.key, worker.key), "a model that is cooling down is never chosen")
    mm.dead.add(glm.key)
    ok(team.choose(mm, r, "coding") is None, "fewer than two usable models -> single-model mode")
    ok(team.is_big("x" * 401, "coding") and not team.is_big("x" * 401, "writing"), "long coding task = big")
    ok(team.is_big("update api.py, models.py and views.py to add tags", "coding"), "3 files named = big")
    ok(not team.is_big("fix the typo in readme.md", "coding"), "a small task is not big")
    repo_map = "src/router.py\ndef call()\nsrc/agent.py\nsrc/cli.py\ndef main()\n"
    ok(team.is_big("make the router, the agent and the cli log timings", "coding", repo_map),
       "the project map shows a multi-file change")
    ok(team.is_ok("OK") and team.is_ok("**OK**") and not team.is_ok("1. fix the OK button"), "OK detection")


TESTS = (test_planner_worker_review, test_single_model_when_planner_unavailable, test_choice_and_big_tasks)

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
