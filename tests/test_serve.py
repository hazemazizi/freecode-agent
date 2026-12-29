"""`freecode serve --stdio` (plan 09a) against the scripted mock server. Run: python tests/test_serve.py"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import mock_server  # noqa: E402
from test_e2e import KEY_ENVS, check  # noqa: E402  (importing it sets FREECODE_TEST_PYCMD)

SRV = mock_server.start()

TIMEOUT = 60.0


class Serve:
    """One `freecode serve --stdio` process: send() JSON lines, wait_for() events."""

    def __init__(self, home: Path, cwd: Path, args=None, extra_cfg=None):
        cfg = {
            "model": "mock:mock-agent",
            "providers": {
                "mock": {"base_url": f"http://127.0.0.1:{SRV.server_address[1]}/v1", "api_key": "test",
                         "models": ["mock:mock-agent"], "key_envs": ["MOCK_KEY"]},
                "ollama": {"enabled": False},
            },
            "provider_order": ["mock"],
            "scout": False,
            "auto_check": "off",
        }
        cfg.update(extra_cfg or {})
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.json").write_text(json.dumps(cfg))
        env = {k: v for k, v in os.environ.items() if k not in KEY_ENVS}
        env.update({"FREECODE_HOME": str(home), "MOCK_KEY": "test", "PYTHONPATH": str(ROOT / "src"),
                    "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})
        cmd = [sys.executable, "-m", "freecode", "serve", "--stdio", "--cwd", str(cwd)] + (args or [])
        self.p = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        self.events: "queue.Queue" = queue.Queue()
        self.log = []
        self.bad_lines = []
        self.stderr = b""
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read(self):
        for raw in self.p.stdout:
            try:
                ev = json.loads(raw.decode("utf-8"))
            except ValueError:
                self.bad_lines.append(raw)
                continue
            self.log.append(ev)
            self.events.put(ev)
        self.events.put(None)

    def _read_err(self):
        self.stderr = self.p.stderr.read()

    def send(self, obj):
        self.p.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        self.p.stdin.flush()

    def wait_for(self, type_, seen=None):
        """Events up to and including the first one of `type_`."""
        seen = [] if seen is None else seen
        deadline = time.time() + TIMEOUT
        while time.time() < deadline:
            try:
                ev = self.events.get(timeout=0.5)
            except queue.Empty:
                continue
            if ev is None:
                raise AssertionError(f"server exited while waiting for {type_}; stderr:\n"
                                     + self.stderr.decode("utf-8", "replace")[-3000:])
            seen.append(ev)
            if ev.get("type") == type_:
                return seen
        raise AssertionError(f"timed out waiting for {type_}; got {[e.get('type') for e in seen]}")

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            return self.p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.p.kill()
            return None


def types(events):
    return [e["type"] for e in events]


def test_prompt_edits_file():
    print("test_prompt_edits_file")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        s = Serve(td / "home", proj, ["--yolo"])
        try:
            ready = s.wait_for("ready")[-1]
            check(ready["mode"] == "yolo" and ready["cwd"] == str(proj.resolve()) and ready["version"],
                  "ready event with version, cwd and mode")
            s.send({"type": "prompt", "text": "make hello.py and run it", "id": "t1"})
            evs = s.wait_for("turn_end")
            t = types(evs)
            check("model" in t and "text_delta" in t, "model and streamed text events")
            task = next((e for e in evs if e["type"] == "task"), None)
            check(task is not None and task["label"] and 0 <= task["confidence"] <= 1
                  and t.index("task") < t.index("text_delta"), "task badge event before the answer")
            text = "".join(e["text"] for e in evs if e["type"] == "text_delta")
            check("hello world" in text, "final answer streamed as text_delta")
            starts = [e["tool"] for e in evs if e["type"] == "tool_start"]
            ends = [e for e in evs if e["type"] == "tool_end"]
            check(len(starts) == len(ends) >= 5, f"tool_start/tool_end pairs ({starts})")
            new = [e["display"] for e in ends if e.get("display", {}).get("kind") == "new"]
            diff = [e["display"] for e in ends if e.get("display", {}).get("kind") == "diff"]
            check(new and new[0]["path"] == "hello.py" and new[0]["content"] == "print('hi')\n",
                  "write_file tool_end carries the new file")
            check(diff and "+print('hello world')" in diff[0]["diff"] and "-print('hi')" in diff[0]["diff"],
                  "edit_file tool_end carries the diff")
            check(any(e.get("display", {}).get("kind") == "todos" for e in ends), "todo list as display")
            end = evs[-1]
            check(end["id"] == "t1" and end["summary"]["files_changed"] == ["hello.py"]
                  and end["summary"]["model"] == "mock:mock-agent" and end["summary"]["requests"] >= 5,
                  "turn_end summary (id, files changed, model, requests)")
            check((proj / "hello.py").read_text() == "print('hello world')\n", "file edited on disk")
            check(not any(e["type"] == "permission_request" for e in evs), "yolo: no permission requests")
            code = s.close()
            check(code == 0, "stdin closed -> exit code 0")
            check(not s.bad_lines, "every stdout line is JSON")
        finally:
            s.close()


def test_permission_round_trip():
    print("test_permission_round_trip")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        s = Serve(td / "home", proj, ["--mode", "default"])
        try:
            s.wait_for("ready")
            s.send({"type": "prompt", "text": "make hello.py and run it"})
            evs = s.wait_for("permission_request")
            req = evs[-1]
            check(req["kind"] == "edit" and req["preview"]["kind"] == "new"
                  and req["preview"]["path"] == "hello.py", "edit permission request with a preview")
            check(not (proj / "hello.py").exists(), "nothing written before the answer")
            s.send({"type": "permission", "id": "nope", "answer": "yes"})
            check(s.wait_for("error")[-1]["text"].startswith("no pending permission"), "unknown id -> error")
            s.send({"type": "prompt", "text": "again"})
            check(s.wait_for("error")[-1]["text"].startswith("busy"), "prompt during a turn -> busy error")
            s.send({"type": "permission", "id": req["id"], "answer": "always"})
            evs = s.wait_for("permission_request")
            req2 = evs[-1]
            check(any(e["type"] == "tool_end" and not e["error"] for e in evs), "write ran after 'always'")
            check(req2["kind"] == "shell" and "hello.py" in req2["preview"]["command"], "shell permission request")
            s.send({"type": "permission", "id": req2["id"], "answer": "always"})
            evs = s.wait_for("turn_end")
            check(not any(e["type"] == "permission_request" for e in evs), "'always' covers later edits and runs")
            check((proj / "hello.py").read_text() == "print('hello world')\n", "file edited after approval")

        finally:
            s.close()


def test_cancel_and_commands():
    print("test_cancel_and_commands")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        proj = td / "proj"
        proj.mkdir()
        s = Serve(td / "home", proj, ["--mode", "default"])
        try:
            s.wait_for("ready")
            mock_server.LOG.clear()
            s.send({"type": "prompt", "text": "make hello.py and run it", "id": "t9"})
            req = s.wait_for("permission_request")[-1]
            s.send({"type": "permission", "id": req["id"], "answer": "no", "feedback": "use greet.py"})
            evs = s.wait_for("permission_request")  # the model's next step (the shell command) after the denial
            denied = [e for e in evs if e["type"] == "tool_end"]
            check(denied and denied[0]["error"] and "use greet.py" in denied[0]["summary"], "denial shown in tool_end")
            check("The user says: use greet.py" in json.dumps(mock_server.LOG[-1]["messages"]),
                  "denial feedback reached the model")
            s.send({"type": "cancel"})
            evs = s.wait_for("turn_end")
            check(any(e["type"] == "notice" and "Interrupted" in e["text"] for e in evs), "cancel interrupts the turn")
            check(evs[-1]["id"] == "t9" and evs[-1]["summary"]["files_changed"] == [], "turn_end after cancel")
            check(not (proj / "hello.py").exists(), "denied edit not applied")

            s.send({"type": "command", "text": "/mode yolo", "id": "c1"})
            evs = s.wait_for("command_end")
            check(evs[-1]["command"] == "/mode" and evs[-1]["id"] == "c1" and not evs[-1]["exit"],
                  "command_end for /mode echoes the id")
            s.send({"type": "command", "text": "/model"})  # would ask for a number in the terminal
            evs = s.wait_for("command_end")
            check(any(e["type"] == "notice" and "mock-agent" in e["text"] for e in evs),
                  "/model lists models as a notice and does not wait for input")
            s.send({"type": "prompt", "text": "hi there"})
            evs = s.wait_for("turn_end")
            check("You said: hi there" in "".join(e.get("text", "") for e in evs if e["type"] == "text_delta"),
                  "next prompt works after a cancel")
            s.send({"type": "bogus"})
            check("unknown message type" in s.wait_for("error")[-1]["text"], "unknown type -> error")
            s.p.stdin.write(b"not json\n")
            s.p.stdin.flush()
            check(s.wait_for("error")[-1]["text"] == "invalid JSON line", "bad line -> error, server keeps going")
            s.send({"type": "command", "text": "/exit"})
            evs = s.wait_for("command_end")
            check(evs[-1]["exit"], "/exit ends the server")
            code = s.p.wait(timeout=30)
            check(code == 0 and not s.bad_lines, "clean exit, stdout only JSON")
            sessions = list((td / "home" / "sessions").glob("*.json"))
            check(len(sessions) == 1, "conversation saved on exit")
        finally:
            s.close()


if __name__ == "__main__":
    try:
        for fn in (test_prompt_edits_file, test_permission_round_trip, test_cancel_and_commands):
            fn()
        print("\nALL SERVE TESTS PASSED")
    finally:
        SRV.shutdown()
