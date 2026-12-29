"""A scripted OpenAI-compatible server used to test FreeCode end-to-end without real API keys.

Models:
  mock-agent       native tool calls, streamed in small chunks (scenario below)
  mock-429         always returns HTTP 429 (tests fallback)
  mock-notools     rejects the `tools` parameter (tests text-protocol fallback) then answers with <tool_call> text
  mock-think       emits <think> tags and reasoning_content before answering
"""
from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import os


def _py():
    return os.environ.get("FREECODE_TEST_PYCMD") or ("python3" if sys.platform != "win32" else "python")

LOG = []


def scenario(messages, text_mode=False):
    """Decide the next assistant action from the conversation so far."""
    last_user_idx = max(i for i, m in enumerate(messages) if m["role"] == "user" and "<tool_result" not in str(m.get("content")))
    first_user = str(messages[last_user_idx]["content"])
    step = sum(1 for m in messages[last_user_idx:] if m["role"] == "assistant")
    if "summarize" in str(messages[-1].get("content", "")).lower() and "TRANSCRIPT" in str(messages[-1].get("content", "")):
        return {"content": "SUMMARY: user wanted hello.py; it was created and works."}
    if first_user.startswith("Automatic check"):  # FreeCode's auto-check fed a failure back
        task = next((str(m["content"]) for m in reversed(messages[:last_user_idx]) if m["role"] == "user"
                     and not str(m["content"]).startswith("Automatic check")), "")
        if "autofail" in task:
            return {"content": "I could not find the problem."}
        if step == 0:
            return {"content": "The check found a bug, fixing it.",
                    "calls": [("edit_file", {"path": "calc.py", "old_string": "BUG", "new_string": "OK"})]}
        return {"content": "Fixed - the check passes now."}
    if "badcalls" in first_user.lower():  # a broken tool call and an edit that misses (learning router)
        plan = [{"content": "", "calls": [("no_such_tool", {})]},
                {"content": "", "calls": [("read_file", {"path": "notes.txt"})]},
                {"content": "", "calls": [("edit_file", {"path": "notes.txt", "old_string": "missing",
                                                         "new_string": "x"})]},
                {"content": "Gave up."}]
        return plan[min(step, len(plan) - 1)]
    if "autocheck" in first_user.lower() or "autofail" in first_user.lower():
        if step == 0:
            return {"content": "", "calls": [("write_file", {"path": "calc.py", "content": "status = 'BUG'\n"})]}
        return {"content": "Done, calc.py is written."}
    if "hello" in first_user.lower() and "/undo" not in first_user:
        plan = [
            {"content": "I'll create the script, then run it.",
             "calls": [("todo_write", {"todos": [{"content": "Create hello.py", "status": "in_progress"},
                                                 {"content": "Run it", "status": "pending"}]}),
                       ("write_file", {"path": "hello.py", "content": "print('hi')\n"})]},
            {"content": "", "calls": [("shell", {"command": f"{_py()} hello.py", "description": "run script"})]},
            {"content": "Now let me improve the greeting.",
             "calls": [("edit_file", {"path": "hello.py", "old_string": "print('hi')", "new_string": "print('hello world')"})]},
            {"content": "", "calls": [("read_file", {"path": "hello.py"}), ("grep", {"pattern": "hello", "output_mode": "content"})]},
            {"content": "Done! `hello.py` now prints **hello world**.\n\n```python\nprint('hello world')\n```\n\nRun it with `python hello.py`."},
        ]
        return plan[min(step, len(plan) - 1)]
    if "selfimprove-" in first_user.lower():  # the self-improvement loop's test items (tests/test_selfimprove.py)
        path = ".github/workflows/evil.yml" if "selfimprove-guard" in first_user.lower() else "greet.txt"
        if step == 0:
            return {"content": "", "calls": [("write_file", {"path": path, "content": "hi\n"})]}
        return {"content": f"Added {path} with a greeting."}
    if "evaltask" in first_user.lower():  # the eval runner's test task (tests/test_evals.py)
        if step == 0:
            return {"content": "", "calls": [("write_file", {"path": "answer.txt", "content": "42\n"})]}
        return {"content": "Wrote answer.txt."}
    if first_user.startswith("Which one category fits this request"):  # the routing classifier (plan 22)
        req = first_user.split("Request:", 1)[-1].lower()
        return {"content": "**Webdev**" if any(w in req for w in ("safari", "svg", "iphone", "page")) else "general"}
    if "bigfile" in first_user.lower():
        return {"content": "ok"}
    return {"content": f"You said: {first_user[:80]}"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, code, obj, headers=None):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._json(200, {"data": [{"id": m} for m in ("mock-agent", "mock-429", "mock-notools", "mock-think")]})
        else:
            self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(n) or b"{}")
        LOG.append(req)
        model = req.get("model")
        msgs = req.get("messages", [])
        stream = req.get("stream", False)
        if model == "mock-429":
            return self._json(429, {"error": {"message": "Rate limit exceeded"}}, {"Retry-After": "120"})
        if model == "mock-notools" and req.get("tools"):
            return self._json(400, {"error": {"message": '"auto" tool choice requires --enable-auto-tool-choice and --tool-call-parser to be set'}})
        text_mode = model == "mock-notools"
        act = scenario(msgs, text_mode)
        content = act.get("content", "")
        calls = act.get("calls", [])
        if text_mode and calls:
            content += "".join(f"\n<tool_call>\n{json.dumps({'name': n_, 'arguments': a})}\n</tool_call>" for n_, a in calls)
            calls = []
        reasoning = "Let me think about this carefully." if model == "mock-think" else ""
        if model == "mock-think":
            content = "<think>internal musing</think>" + content
        if not stream:
            msg = {"role": "assistant", "content": content}
            if calls:
                msg["tool_calls"] = [{"id": f"call_{i}", "type": "function",
                                      "function": {"name": n_, "arguments": json.dumps(a)}} for i, (n_, a) in enumerate(calls)]
            return self._json(200, {"choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if calls else "stop"}],
                                    "usage": {"prompt_tokens": 100, "completion_tokens": 20}})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def send(obj):
            data = ("data: " + (obj if isinstance(obj, str) else json.dumps(obj)) + "\n\n").encode()
            self.wfile.write(f"{len(data):X}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()

        base = {"id": "x", "object": "chat.completion.chunk", "model": model}
        self.wfile.write(b"")
        if reasoning:
            for w in reasoning.split(" "):
                send({**base, "choices": [{"index": 0, "delta": {"reasoning_content": w + " "}}]})
        for i in range(0, len(content), 7):
            send({**base, "choices": [{"index": 0, "delta": {"content": content[i:i + 7]}}]})
            time.sleep(0.002)
        for idx, (name, args) in enumerate(calls):
            send({**base, "choices": [{"index": 0, "delta": {"tool_calls": [
                {"index": idx, "id": f"call_{idx}", "type": "function", "function": {"name": name, "arguments": ""}}]}}]})
            raw = json.dumps(args)
            for j in range(0, len(raw), 9):
                send({**base, "choices": [{"index": 0, "delta": {"tool_calls": [
                    {"index": idx, "function": {"arguments": raw[j:j + 9]}}]}}]})
        send({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if calls else "stop"}]})
        send({**base, "choices": [], "usage": {"prompt_tokens": 123, "completion_tokens": 45}})
        send("[DONE]")
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv


if __name__ == "__main__":
    s = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print("mock server on", s.server_address)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
