"""Tests for the secret guard (plan 15): detectors, redaction of what cloud models get, placeholders restored by
the edit tools, local providers not filtered, session files without secrets.
Run: python tests/test_secrets.py   (no network needed)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-secrets-")
os.environ["FREECODE_HOME"] = TMP_HOME
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
for k in ("NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY"):
    os.environ.pop(k, None)

import mock_server  # noqa: E402

from freecode import secrets_guard  # noqa: E402
from freecode.providers import ModelInfo, ProviderSpec  # noqa: E402
from freecode.router import ModelManager  # noqa: E402
from freecode.secrets_guard import SecretGuard, find_secrets  # noqa: E402

PASS = [0]

# fake secrets built at run time, so this file itself never contains a whole key
GH = "ghp_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5"
AWS = "AKIA" + "IOSFODNN7EXAMPLE"
OPENAI = "sk-proj-" + "Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2Ji1Hg0Fe"
ANTHROPIC = "sk-ant-api03-" + "Qw3Er4Ty5Ui6Op7As8Df9Gh0Jk1Lz2Xc"
NVIDIA = "nvapi-" + "Ab3dE" * 12
GOOGLE = "AIza" + "SyD0123456789abcdefghijklmnopqrstuv"
SLACK = "xoxb-" + "1234567890-0987654321-AbCdEfGhIjKlMnOp"
STRIPE = "sk_live_" + "51HxYz2AbCdEf3GhIjK4LmNoP5"
JWT = "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0" + ".dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
PEM = ("-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEowIBAAKCAQEA7bq8sNcF3x\nq9Zp0Lm1Rt5Yw2\n"
       "-----END RSA " + "PRIVATE KEY-----")
PASSWORD_LINE = 'DB_PASSWORD = "' + 'Tr0ub4dor&3x' + '"'


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def test_detectors():
    for kind, value in (("github_token", GH), ("aws_access_key", AWS), ("openai_key", OPENAI),
                        ("anthropic_key", ANTHROPIC), ("nvidia_key", NVIDIA), ("google_key", GOOGLE),
                        ("slack_token", SLACK), ("stripe_key", STRIPE), ("jwt", JWT), ("private_key", PEM)):
        got = find_secrets(f"config = {{'x': '{value}'}}\n")
        ok((kind, value) in got, f"{kind} detected (got {[k for k, _ in got]})")
    got = find_secrets(PASSWORD_LINE)
    ok(got == [("password", "Tr0ub4dor&3x")], f"PASSWORD= line with a real-looking value ({got})")
    got = find_secrets("API_KEY=" + "q8Zr2Lm5Xv9Tn4Ws7Py3" + "\n")
    ok(got and got[0][0] == "secret_value", f"KEY= line with a high-entropy value ({got})")
    env = "DEBUG=true\nDATABASE_URL=postgres://u:pw@localhost/db\nNAME=shop\n"
    got = [v for _, v in find_secrets(env, ".env")]
    ok("postgres://u:pw@localhost/db" in got and "shop" in got, f"every value in a .env file ({got})")
    ok(not find_secrets(env, ".env.example"), ".env.example is a template, not secrets")


def test_no_false_positives():
    code = '''
import os
api_key = get_api_key(spec, cfg)
API_KEY = os.environ["API_KEY"]
token = request.headers["Authorization"]
password = input("Password: ")
max_tokens = 4096
secret_name = "prod"
self.token_count = 0
auth_token: Optional[str] = None
PASSWORD = "changeme"
DB_PASSWORD = os.getenv("DB_PASSWORD")
key = "sk-learn-style-name-for-a-library"
sha = "3f786850e387550fdab836ed7e6dc881de23001b"
"integrity": "sha512-abc",
const apiKey = process.env.API_KEY;
const token = useToken();
headers = {"Authorization": f"Bearer {key}"}
'''
    got = find_secrets(code, "app.py")
    ok(not got, f"normal code has no secrets ({got})")
    ok(not find_secrets("pip install scikit-learn\nnpm install jsonwebtoken\n"), "commands are not secrets")
    ok(not find_secrets("TOKEN = '[SECRET:github_token:1]'\nKEY=[SECRET:nvidia_key:2]\n"),
       "a placeholder is not a new secret (found by the plan 20 history scan)")


def test_redaction_and_restore():
    notes = []
    g = SecretGuard({}, notice=notes.append)
    n = g.scan(f"TOKEN = '{GH}'\n", "config.py")
    ok(n == 1 and notes and "config.py" in notes[0] and GH not in notes[0], f"one notice, no value ({notes})")
    red = g.redact(f"the token is {GH}, again {GH}")
    ok(GH not in red and red.count("[SECRET:github_token:1]") == 2, f"same value -> same placeholder ({red})")
    back = g.restore({"path": "x.py", "new_string": "T = '[SECRET:github_token:1]'"})
    ok(back["new_string"] == f"T = '{GH}'" and back["path"] == "x.py", "placeholders restored in edit arguments")
    ok(g.restore("[SECRET:github_token:9]") == "[SECRET:github_token:9]", "unknown placeholders stay")
    ok([r["kind"] for r in g.report()] == ["github_token"] and GH not in json.dumps(g.report()),
       "/secrets report has kinds and sources only")
    g.cfg["secret_guard"] = "off"
    ok(g.redact(f"x {AWS}") == f"x {AWS}", "secret_guard off sends text as is")
    asked = []
    g2 = SecretGuard({"secret_guard": "ask"}, ask=lambda q: asked.append(q) or True)
    g2.scan(f"key {AWS}", "notes.txt")
    ok(asked and g2.redact(f"key {AWS}") == f"key {AWS}", "'ask' + yes: the user chose to send it")
    g3 = SecretGuard({"secret_guard": "ask"}, ask=lambda q: False)
    g3.scan(f"key {AWS}", "notes.txt")
    ok(AWS not in g3.redact(f"key {AWS}"), "'ask' + no: redacted")


def test_cloud_vs_local_requests():
    srv = mock_server.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/v1"
    cfg = {"providers": {"mock": {"base_url": base, "api_key": "t", "key_envs": ["MOCK_KEY"]}}}
    mm = ModelManager(cfg, notice=lambda s: None)
    mm.candidates = [ModelInfo("mock", "mock-agent", 100, 100000)]
    mm.guard = SecretGuard(cfg)
    msgs = [{"role": "user", "content": "read config"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {
                "name": "read_file", "arguments": '{"path": "config.py"}'}}]},
            {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": f"1\tTOKEN = '{GH}'\n"},
            {"role": "user", "content": f"and my nvidia key is {NVIDIA}"}]

    def send():
        mm.call(lambda c, t: msgs, None, [], lambda k, v: None, threading.Event())
        return json.dumps(mock_server.LOG[-1]["messages"])

    sent = send()
    ok(GH in sent and NVIDIA in sent, "a localhost provider is not filtered")
    old = secrets_guard.is_local
    secrets_guard.is_local = lambda spec: False  # the same server, treated as a cloud provider
    try:
        sent = send()
    finally:
        secrets_guard.is_local = old
    ok(GH not in sent and NVIDIA not in sent, "a cloud provider never gets the secrets")
    ok("[SECRET:github_token:1]" in sent and "[SECRET:nvidia_key:1]" in sent, "it gets placeholders instead")
    ok(GH in msgs[2]["content"], "the conversation itself is unchanged (the user still sees real output)")
    ok(secrets_guard.is_local(ProviderSpec("ollama", "o", "http://192.168.1.5:11434/v1", [], "-"))
       and not secrets_guard.is_local(ProviderSpec("nvidia", "n", "https://integrate.api.nvidia.com/v1", [], "-")),
       "ollama and localhost are local, NVIDIA is cloud")
    srv.shutdown()


def test_edit_round_trip_and_session_file():
    from freecode import cli
    proj = Path(tempfile.mkdtemp(prefix="freecode-proj-"))
    (proj / "config.py").write_text(f"DEBUG = False\nTOKEN = '{GH}'\n", encoding="utf-8")
    (Path(TMP_HOME) / "config.json").write_text(json.dumps({"scout": False, "health_check": False,
                                                           "update_check": False, "providers": {"ollama": {"enabled": False}}}))
    app = cli.App(cli.build_parser().parse_args(["--cwd", str(proj), "--yolo"]))
    agent = app.agent
    agent.ui.notice = lambda s: None
    tools = agent.tools
    out = agent.execute_tool({"id": "1", "function": {"name": "read_file", "arguments": '{"path": "config.py"}'}},
                             tools, ask=False, quiet=True)
    agent.guard.scan(out, "config.py")
    seen_by_model = agent.guard.redact(out)
    ok(GH not in seen_by_model and "[SECRET:github_token:1]" in seen_by_model, "the model reads a placeholder")
    # the model edits a line next to the secret and copies the placeholder into old/new strings
    args = {"path": "config.py", "old_string": "DEBUG = False\nTOKEN = '[SECRET:github_token:1]'",
            "new_string": "DEBUG = True\nTOKEN = '[SECRET:github_token:1]'"}
    res = agent.execute_tool({"id": "2", "function": {"name": "edit_file", "arguments": json.dumps(args)}},
                             tools, ask=False, quiet=True)
    disk = (proj / "config.py").read_text(encoding="utf-8")
    ok(disk == f"DEBUG = True\nTOKEN = '{GH}'\n", f"the edit landed with the real value on disk ({res[:80]})")
    agent.execute_tool({"id": "3", "function": {"name": "write_file", "arguments": json.dumps(
        {"path": "copy.py", "content": "T = '[SECRET:github_token:1]'\n"})}}, tools, ask=False, quiet=True)
    ok((proj / "copy.py").read_text(encoding="utf-8") == f"T = '{GH}'\n", "write_file restores placeholders too")
    # session file: secrets in the conversation are never written to disk
    app.session.messages += [{"role": "user", "content": f"use {NVIDIA}"},
                             {"role": "tool", "tool_call_id": "1", "name": "read_file", "content": out}]
    app.session.title = f"use {NVIDIA}"
    app.session.save()
    saved = app.session.path.read_text(encoding="utf-8")
    ok(GH not in saved and NVIDIA not in saved and "[SECRET:" in saved, "the session file contains no secret")
    ok(GH in app.session.messages[-1]["content"], "...while the live conversation keeps the real output")
    app.cmd_secrets()


TESTS = (test_detectors, test_no_false_positives, test_redaction_and_restore, test_cloud_vs_local_requests,
         test_edit_round_trip_and_session_file)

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
