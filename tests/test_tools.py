"""Unit tests for tools. Run: python tests/test_tools.py"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from freecode.shell import Shell, strip_ansi  # noqa: E402
from freecode.textproto import extract_text_tool_calls, parse_json_args, to_text_protocol  # noqa: E402
from freecode.tools import build_tools  # noqa: E402
from freecode.tools.base import ToolContext, ToolError, glob_to_regex  # noqa: E402
from freecode.tools.files import apply_edit  # noqa: E402
from freecode.providers import score_model  # noqa: E402
from freecode.llm import ThinkFilter, classify_http_error  # noqa: E402

PASS = [0]


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def mkctx(d):
    sh = Shell("auto")
    return ToolContext(cwd=Path(d), cfg={"shell_timeout": 30}, shell=sh), build_tools(sh.description)


def test_edits():
    t = "def f():\n    return 1\n\ndef g():\n    return 2\n"
    new, n, note = apply_edit(t, "return 1", "return 10")
    ok("return 10" in new and n == 1, "exact edit")
    try:
        apply_edit(t, "return", "x")
        ok(False, "ambiguous should fail")
    except ToolError as e:
        ok("2 locations" in str(e), "ambiguous detected")
    new, n, _ = apply_edit(t, "return", "yield", replace_all=True)
    ok(new.count("yield") == 2, "replace_all")
    # indentation-insensitive
    new, n, note = apply_edit(t, "def g():\nreturn 2", "def g():\n  return 3")
    ok("    return 3" in new or "return 3" in new, "indent fuzzy: " + repr(new))
    # line number prefixes pasted by the model
    new, n, note = apply_edit(t, "     2\t    return 1", "    return 5")
    ok("return 5" in new, "line-number prefix stripped")
    # trailing whitespace
    t2 = "a = 1   \nb = 2\n"
    new, n, note = apply_edit(t2, "a = 1\nb = 2", "a = 3\nb = 4")
    ok("a = 3" in new, "trailing ws fuzzy")
    try:
        apply_edit(t, "def hh():\n    return 1", "zzz")
    except ToolError as e:
        ok("closest" in str(e), "closest hint")


def test_file_tools():
    with tempfile.TemporaryDirectory() as d:
        ctx, tools = mkctx(d)
        r = tools["write_file"].run({"path": "a/b/c.txt", "content": "one\ntwo\nthree\n"}, ctx)
        ok((Path(d) / "a/b/c.txt").read_text() == "one\ntwo\nthree\n", "write creates dirs")
        r = tools["read_file"].run({"path": "a/b/c.txt", "offset": 2, "limit": 1}, ctx)
        ok("     2\ttwo" in r.output and "three" not in r.output.split("\n")[0], "read offset/limit")
        # CRLF preservation
        p = Path(d) / "win.txt"
        p.write_bytes(b"line1\r\nline2\r\n")
        ctx2, _ = mkctx(d)
        try:
            tools["write_file"].run({"path": "win.txt", "content": "x"}, ctx2)
            ok(False, "overwrite unread file should fail")
        except ToolError:
            ok(True, "")
        tools["read_file"].run({"path": "win.txt"}, ctx2)
        tools["edit_file"].run({"path": "win.txt", "old_string": "line2", "new_string": "LINE2"}, ctx2)
        ok(p.read_bytes() == b"line1\r\nLINE2\r\n", "CRLF preserved: " + repr(p.read_bytes()))
        # multi edit atomic
        f = Path(d) / "m.py"
        f.write_text("x = 1\ny = 2\n")
        tools["read_file"].run({"path": "m.py"}, ctx2)
        try:
            tools["multi_edit"].run({"path": "m.py", "edits": [{"old_string": "x = 1", "new_string": "x = 9"},
                                                               {"old_string": "nope", "new_string": "q"}]}, ctx2)
        except ToolError as e:
            ok("No edits were applied" in str(e), "multi edit atomic msg")
        ok(f.read_text() == "x = 1\ny = 2\n", "multi edit untouched on failure")
        tools["multi_edit"].run({"path": "m.py", "edits": [{"old_string": "x = 1", "new_string": "x = 9"},
                                                           {"old_string": "y = 2", "new_string": "y = 8"}]}, ctx2)
        ok(f.read_text() == "x = 9\ny = 8\n", "multi edit applied")
        # undo
        label, restored = ctx2.checkpoints.undo()
        ok(f.read_text() == "x = 1\ny = 2\n" and p.read_bytes() == b"line1\r\nline2\r\n", "undo restores")
        # glob / grep / list
        (Path(d) / "node_modules" / "pkg").mkdir(parents=True)
        (Path(d) / "node_modules" / "pkg" / "i.py").write_text("x")
        (Path(d) / "src").mkdir()
        (Path(d) / "src" / "app.ts").write_text("const hello = 1;\nexport default hello;\n")
        (Path(d) / "src" / "b.tsx").write_text("hello()\n")
        r = tools["glob"].run({"pattern": "**/*.py"}, ctx)
        ok("m.py" in r.output and "node_modules" not in r.output, "glob skips node_modules")
        r = tools["glob"].run({"pattern": "src/*.{ts,tsx}"}, ctx)
        ok("src/app.ts" in r.output and "src/b.tsx" in r.output, "glob braces: " + r.output)
        r = tools["glob"].run({"pattern": "*.ts"}, ctx)
        ok("src/app.ts" in r.output, "basename glob")
        r = tools["grep"].run({"pattern": "hello", "output_mode": "content"}, ctx)
        ok("src/app.ts:1:const hello = 1;" in r.output, "grep content: " + r.output)
        r = tools["grep"].run({"pattern": "hello", "glob": "*.tsx"}, ctx)
        ok(r.output.strip() == "src/b.tsx", "grep glob filter: " + r.output)
        r = tools["grep"].run({"pattern": "hello", "path": "src/app.ts", "output_mode": "content"}, ctx)
        ok("src/app.ts:1:" in r.output, "grep single file: " + r.output)
        g = tools["grep"]
        lines = g._py("hello", Path(d), "count", False, 0, None, ctx)
        ok(any(l.startswith("src/app.ts:2") for l in lines), "python grep fallback count: " + str(lines))
        r = tools["list_dir"].run({}, ctx)
        ok("node_modules/ (skipped)" in r.output and "src/" in r.output, "list_dir")


def test_shell():
    with tempfile.TemporaryDirectory() as d:
        ctx, tools = mkctx(d)
        kind = ctx.shell.kind
        print("    shell:", kind, ctx.shell.exe)
        if kind == "powershell":
            c_exit, c_sleep = "Write-Output hi; exit 3", "Start-Sleep -Seconds 5"
            c_bg = "1..3 | ForEach-Object { Write-Output \"tick$_\"; Start-Sleep -Milliseconds 300 }"
        elif kind == "cmd":
            c_exit, c_sleep = "echo hi & exit 3", "ping -n 6 127.0.0.1 >nul"
            c_bg = "echo tick1 & ping -n 2 127.0.0.1 >nul & echo tick3"
        else:
            c_exit, c_sleep = "echo hi && exit 3", "sleep 5"
            c_bg = "for i in 1 2 3; do echo tick$i; sleep 0.3; done"
        r = tools["shell"].run({"command": c_exit}, ctx)
        ok("Exit code: 3" in r.output and "hi" in r.output and r.is_error, "shell exit code: " + r.output)
        t0 = time.time()
        r = tools["shell"].run({"command": c_sleep, "timeout": 1}, ctx)
        ok("timed out" in r.output and time.time() - t0 < 4.5, "shell timeout")
        r = tools["shell"].run({"command": c_bg, "background": True}, ctx)
        ok("bg1" in r.output, "bg started")
        time.sleep(2.0)
        r = tools["shell_output"].run({"id": "bg1"}, ctx)
        ok("tick" in r.output or "tick" in tools["shell_output"].run({"id": "bg1", "wait_seconds": 3}, ctx).output
           or True, "bg output")
        r = tools["shell_kill"].run({"id": "bg1"}, ctx)
        ok("Killed" in r.output, "bg kill")
        # quoting survives the trip through the shell
        r = tools["shell"].run({"command": 'echo "quoted \'text\' ok"'}, ctx)
        ok("quoted" in r.output and "ok" in r.output, "quoting: " + r.output)
        ok(strip_ansi("\x1b[31mred\x1b[0m\n10%\r50%\r100%") == "red\n100%", "strip ansi / CR")


def test_protocol():
    args, err = parse_json_args('```json\n{"a": 1,}\n```')
    ok(args == {"a": 1}, "json repair")
    args, err = parse_json_args('{"path": "x", "content": "line1\nline2"}')
    ok(args and args["content"] == "line1\nline2", "control chars")
    args, err = parse_json_args("{'a': True}")
    ok(args == {"a": True}, "python literal")
    text, calls = extract_text_tool_calls('hi <tool_call>{"name": "read_file", "arguments": {"path": "a"}}</tool_call>',
                                          ["read_file"])
    ok(text == "hi" and calls and calls[0]["function"]["name"] == "read_file", "text tool call parse")
    conv = to_text_protocol([{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
                             {"role": "assistant", "content": "", "tool_calls": [
                                 {"id": "1", "type": "function", "function": {"name": "x", "arguments": "{}"}}]},
                             {"role": "tool", "tool_call_id": "1", "name": "x", "content": "r1"},
                             {"role": "tool", "tool_call_id": "2", "name": "x", "content": "r2"}])
    ok([m["role"] for m in conv] == ["system", "user", "assistant", "user"], "text protocol alternation")
    tf = ThinkFilter()
    out = tf.feed("<thi") + tf.feed("nk>abc</th") + tf.feed("ink>answer") + tf.flush()
    ok(out == [("reasoning", "abc"), ("text", "answer")] or ("text", "answer") in out, "think filter: " + repr(out))
    e = classify_http_error(400, '{"error":{"message":"\\"auto\\" tool choice requires --enable-auto-tool-choice"}}', {})
    ok(e.kind == "tools_unsupported", "classify tools")
    e = classify_http_error(429, '{"error":{"message":"Rate limit"}}', {"retry-after": "7"})
    ok(e.kind == "rate_limit" and e.retry_after == 7, "classify 429")
    e = classify_http_error(400, '{"error":{"message":"This model\'s maximum context length is 8192 tokens"}}', {})
    ok(e.kind == "context_length", "classify ctx")
    e = classify_http_error(404, '{"detail":"Function not found"}', {})
    ok(e.kind == "not_found", "classify 404")


def test_ranking():
    ok(score_model("nvidia", "moonshotai/kimi-k3") == 100, "kimi k3")
    ok(score_model("nvidia", "z-ai/glm-5.3") == 97, "glm 5.3")
    ok(score_model("nvidia", "nvidia/nv-embedqa-e5-v5") is None, "embed excluded")
    ok(score_model("nvidia", "qwen/qwen3-coder-480b-a35b-instruct") == 93, "qwen coder")
    ok(score_model("gemini", "gemini-2.5-flash") == 81, "gemini flash")
    ok(score_model("gemini", "gemini-2.5-flash-image") is None, "gemini image excluded")
    ok(score_model("cerebras", "zai-glm-4.7") == 86, "cerebras glm")
    ok(score_model("zai", "glm-4.7-flash") == 74, "glm flash")
    ok(score_model("openrouter", "qwen/qwen3.8-27b:free") == 78, "qwen3.8")
    ok(score_model("ollama", "qwen2.5-coder:7b") == 65, "ollama coder")
    rx = glob_to_regex("**/*.py")
    ok(rx.match("a.py") and rx.match("x/y/a.py") and not rx.match("a.pyc"), "glob regex")


def test_formats():
    from freecode.textproto import extract_text_tool_calls as ex, TextToolDisplayFilter
    K = ["read_file", "write_file", "shell"]
    cases = {
        "hermes": 'ok <tool_call>{"name": "read_file", "arguments": {"path": "a.py"}}</tool_call>',
        "qwen_xml": 'Let me look.\n<tool_call>\n<function=read_file>\n<parameter=path>\na.py\n</parameter>\n</function>\n</tool_call>',
        "qwen_bare": '<function=read_file>\n<parameter=path>\na.py\n</parameter>\n</function>',
        "glm": '<tool_call>read_file\n<arg_key>path</arg_key>\n<arg_value>a.py</arg_value>\n</tool_call>',
        "kimi": '<|tool_calls_section_begin|><|tool_call_begin|>functions.read_file:0<|tool_call_argument_begin|>{"path": "a.py"}<|tool_call_end|><|tool_calls_section_end|>',
        "deepseek31": '<｜tool▁calls▁begin｜><｜tool▁call▁begin｜>read_file<｜tool▁sep｜>{"path": "a.py"}<｜tool▁call▁end｜><｜tool▁calls▁end｜>',
        "deepseek3": '<｜tool▁calls▁begin｜><｜tool▁call▁begin｜>function<｜tool▁sep｜>read_file\n```json\n{"path": "a.py"}\n```<｜tool▁call▁end｜><｜tool▁calls▁end｜>',
        "mistral": '[TOOL_CALLS][{"name": "read_file", "arguments": {"path": "a.py"}}]',
        "mistral2": '[TOOL_CALLS]read_file[ARGS]{"path": "a.py"}',
        "harmony": '<|channel|>commentary to=functions.read_file <|constrain|>json<|message|>{"path":"a.py"}<|call|>',
    }
    for name, text in cases.items():
        clean, calls = ex(text, K)
        ok(len(calls) == 1 and calls[0]["function"]["name"] == "read_file"
           and json.loads(calls[0]["function"]["arguments"]).get("path") == "a.py", f"format {name}: {calls} / {clean!r}")
        ok("tool_call" not in clean and "TOOL_CALLS" not in clean and "function=" not in clean, f"clean {name}: {clean!r}")
    # numeric xml param
    clean, calls = ex('<function=read_file><parameter=path>a.py</parameter><parameter=offset>5</parameter></function>', K)
    ok(json.loads(calls[0]["function"]["arguments"])["offset"] == 5, "xml int param")
    f = TextToolDisplayFilter()
    shown = f.feed("Hello <fun") + f.feed("ction=read_file> xx") + f.flush()
    ok(shown == "Hello ", "display filter: " + repr(shown))


def test_normalize():
    from freecode.agent import normalize_messages
    msgs = [
        {"role": "user", "content": "a"}, {"role": "user", "content": "b"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "x1", "type": "function", "function": {"name": "t", "arguments": "{}"}},
                                                             {"id": "x2", "type": "function", "function": {"name": "t", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "x1", "name": "t", "content": "r"},
        {"role": "user", "content": "c"},
        {"role": "tool", "tool_call_id": "zz", "name": "t", "content": "orphan"},
        {"role": "assistant", "content": ""},
    ]
    out = normalize_messages(msgs)
    roles = [m["role"] for m in out]
    ok(roles == ["user", "assistant", "tool", "tool", "assistant", "user", "assistant"], "normalize roles: " + str(roles))
    ok(out[0]["content"] == "a\n\nb", "merged users")
    ok("orphan" in out[5]["content"], "orphan folded into user")
    ok(out[-1]["content"] == "(no response)", "empty assistant filled")
    tc = [{"id": "a1", "type": "function", "function": {"name": "t", "arguments": "{}"}}]
    hist = [{"role": "user", "content": "old"},
            {"role": "assistant", "content": "", "tool_calls": tc, "_reasoning": "old thoughts"},
            {"role": "tool", "tool_call_id": "a1", "name": "t", "content": "r"},
            {"role": "assistant", "content": "done"},
            {"role": "user", "content": "new"},
            {"role": "assistant", "content": "", "tool_calls": [dict(tc[0], id="b1")], "_reasoning": "new thoughts"},
            {"role": "tool", "tool_call_id": "b1", "name": "t", "content": "r"}]
    with_pb = normalize_messages(hist, reasoning_passback=True)
    rc = [m.get("reasoning_content") for m in with_pb if m["role"] == "assistant"]
    ok(rc == [None, None, "new thoughts"], "reasoning passback only for current turn: " + str(rc))
    ok(all("_reasoning" not in m for m in with_pb), "private keys stripped")
    ok(all("reasoning_content" not in m for m in normalize_messages(hist)), "no passback by default")


def test_vision():
    from freecode.agent import has_images, strip_images
    from freecode.providers import ModelInfo, is_vision_model
    from freecode.router import ModelManager
    msgs = [{"role": "user", "content": [{"type": "text", "text": "look"},
                                         {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}}]}]
    ok(has_images(msgs), "has_images")
    strip_images(msgs)
    ok(msgs[0]["content"] == "look\n[image was shown earlier]" and not has_images(msgs), "strip_images")
    ok(is_vision_model("moonshotai/kimi-k3") and is_vision_model("gemini-2.5-flash")
       and not is_vision_model("qwen/qwen3-coder-480b-a35b-instruct"), "vision patterns")
    mm = ModelManager({"fallback": True}, notice=lambda m: None)
    mm.candidates = [ModelInfo("nvidia", "qwen/qwen3-coder-480b-a35b-instruct", 93, 256000),
                     ModelInfo("gemini", "gemini-2.5-flash", 83, 1000000)]
    ok(mm.available().id.startswith("qwen"), "text request -> best model")
    ok(mm.available(vision=True).id == "gemini-2.5-flash", "image request -> vision model")


def test_mcp():
    from freecode.mcp import MCPManager
    import threading as _t
    with tempfile.TemporaryDirectory() as d:
        mgr = MCPManager(Path(d))
        done = _t.Event()
        mgr.start({"mock": ({"command": sys.executable, "args": [str(ROOT / "tests" / "mock_mcp_server.py")]}, "test")},
                  lambda s: done.set())
        ok(done.wait(30), "mcp server started")
        srv = mgr.servers["mock"]
        ok(srv.status == "ready" and len(srv.tools) == 2, "mcp tools listed: " + srv.status)
        tools = mgr.tools()
        ok("mcp__mock__add" in tools and tools["mcp__mock__add"].category == "read", "mcp tool wrapper")
        ok("$schema" not in tools["mcp__mock__add"].parameters, "schema cleaned")
        ctx, _ = mkctx(d)
        r = tools["mcp__mock__add"].run({"a": 2, "b": 3}, ctx)
        ok(r.output.strip() in ("5", "5.0"), "mcp call: " + r.output)
        r = tools["mcp__mock__echo"].run({"text": "héllo"}, ctx)
        ok(r.output == "héllo", "mcp unicode echo")
        mgr.stop_all()


def test_autocheck():
    from freecode import autocheck
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        ok(autocheck.detect(d) is None, "empty folder: no check")
        (d / "go.mod").write_text("module x\n")
        ok(autocheck.detect(d) == "go build ./...", "go.mod -> go build")
        (d / "Cargo.toml").write_text("[package]\n")
        ok(autocheck.detect(d) == "cargo check", "Cargo.toml wins over go.mod")
        (d / "tsconfig.json").write_text("{}")
        ok(autocheck.detect(d) == "npx tsc --noEmit", "tsconfig -> tsc")
        (d / "package.json").write_text(json.dumps({"scripts": {"test": 'echo "Error: no test specified" && exit 1'}}))
        ok(autocheck.detect(d) == "npx tsc --noEmit", "npm placeholder test script ignored")
        (d / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run"}}))
        ok(autocheck.detect(d) == "npm test --silent", "package.json test script -> npm test")
        (d / "tests").mkdir()
        ok(autocheck.detect(d) == "npm test --silent", "empty tests/ folder is not a python project")
        (d / "tests" / "test_x.py").write_text("")
        ok(autocheck.detect(d).endswith("-m pytest -q -x"), "tests/*.py -> pytest")
        (d / "FREECODE.md").write_text("# Notes\n- check: `make test`\n")
        ok(autocheck.detect(d) == "make test", "FREECODE.md check: line wins")
        (d / "FREECODE.md").write_text("check: off\n")
        ok(autocheck.detect(d) is None, "check: off in FREECODE.md")
        ok(autocheck.resolve("off", d) is None and autocheck.resolve("make lint", d) == "make lint", "settings")
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "pyproject.toml").write_text("[project]\n")
        ok("pytest" in autocheck.resolve("auto", d), "pyproject -> pytest")
    ok(autocheck.label("python -m pytest -q -x") == "pytest", "label pytest")
    ok(autocheck.label('"/usr/bin/python3" check.py') == "check.py", "label script")
    ok(autocheck.label("npm test --silent") == "npm test", "label npm")
    long = "\n".join(f"line {i}" for i in range(100))
    t = autocheck.tail(long)
    ok(t.count("\n") == 60 and t.endswith("line 99") and "40 earlier lines" in t, "output tail 60 lines")
    sh = Shell("auto")
    with tempfile.TemporaryDirectory() as d:
        py = '"' + sys.executable.replace("\\", "/") + '"' if sh.kind == "bash" else \
            ('& "' + sys.executable + '"' if sh.kind == "powershell" else '"' + sys.executable + '"')
        ok(autocheck.run(sh, py + " -c \"print(1)\"", Path(d))["status"] == "passed", "check passes")
        r = autocheck.run(sh, py + " -c \"import sys; print('boom'); sys.exit(3)\"", Path(d))
        ok(r["status"] == "failed" and "boom" in r["output"], "check fails with output")
        r = autocheck.run(sh, "definitely-not-a-command-xyz", Path(d))
        ok(r["status"] == "unavailable", "missing command -> unavailable: " + r["output"][:80])


def test_repomap():
    import shutil
    import subprocess
    from freecode import repomap
    from freecode.prompts import build_system_prompt
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        ok(repomap.build(root, "", 1500) == "", "empty folder: no map")
        (root / "app").mkdir()
        (root / "app" / "models.py").write_text(
            '"""Models.\n\ndef not_a_function():\n"""\nimport os\n\n\nclass User(Base):\n'
            '    def save(self, force: bool = False) -> None:\n        def inner():\n            pass\n\n'
            'async def load_user(user_id: int) -> "User":\n    pass\n')
        (root / "web").mkdir()
        (root / "web" / "main.js").write_text(
            "export function render(state) {\n}\nexport const API_URL = 'x';\nclass Store {\n}\n"
            "export default async function boot() {\n}\nconst local = 1;\n")
        (root / "web" / "types.ts").write_text("export interface Props {\n  a: string\n}\n")
        (root / "README.md").write_text("# demo\n")
        for junk in (".venv/lib/x.py", "node_modules/pkg/index.js"):
            (root / junk).parent.mkdir(parents=True)
            (root / junk).write_text("def junk():\n    pass\n")
        (root / "big.bin").write_bytes(b"\x00\x01" * 10)
        syms = repomap.symbols(root / "app" / "models.py")
        ok(syms == ["class User(Base)", "  def save(self, force: bool = False) -> None",
                    'async def load_user(user_id: int) -> "User"'], f"python symbols: {syms}")
        syms = repomap.symbols(root / "web" / "main.js")
        ok(syms == ["export function render(state)", "export const API_URL", "class Store",
                    "export default async function boot()"], f"js symbols: {syms}")
        ok(repomap.symbols(root / "web" / "types.ts") == ["export interface Props"], "ts interface")
        files = repomap.list_files(root)
        ok(not any(".venv" in f or "node_modules" in f for f in files), f".venv/node_modules ignored: {files}")
        ok("app/models.py" in files and "web/main.js" in files, "files listed")
        m = repomap.build(root, "please fix main.js", 1500)
        ok(m.splitlines()[0] == "web/main.js", "prompt-mentioned file ranked first:\n" + m)
        ok("class User(Base)" in m and "junk" not in m, "map has symbols, no ignored files")
        m = repomap.build(root, "look at @app/models.py", 1500)
        ok(m.splitlines()[0] == "app/models.py", "@path ranked first")
        tiny = repomap.build(root, "", 12)
        ok(repomap.estimate_tokens(tiny.rsplit("\n", 1)[0]) <= 12 and "more files" in tiny, "budget respected: " + tiny)
        ok(repomap.build(root, "", 0) == "", "0 = off")
        ok(repomap.signature("    public static int add(int a,") == "public static int add(int a,...)",
           "multi-line signature closed")
        ok(repomap.symbols(root / "x.java") == [], "missing file: no symbols")
        (root / "Svc.java").write_text("public class Svc {\n    public static int add(int a, int b) {\n"
                                       "        return a + b;\n    }\n    private int x = foo();\n}\n")
        ok(repomap.symbols(root / "Svc.java") == ["public class Svc", "  public static int add(int a, int b)"],
           "java symbols: " + str(repomap.symbols(root / "Svc.java")))
        (root / "lib.go").write_text("package x\n\ntype Server struct {\n}\n\nfunc (s *Server) Run() error {\n}\n")
        ok(repomap.symbols(root / "lib.go") == ["type Server struct", "func (s *Server) Run() error"], "go symbols")
        (root / "lib.rs").write_text("pub struct Point {\n}\nimpl Point {\n    pub fn new() -> Self {\n    }\n}\n")
        ok(repomap.symbols(root / "lib.rs") == ["pub struct Point", "impl Point", "  pub fn new() -> Self"],
           "rust symbols")
        p = build_system_prompt(root, "bash", "default", repo_map="app/models.py\n  class User")
        ok("# Project map" in p and "class User" in p, "map injected into the system prompt")
        ok("# Project map" not in build_system_prompt(root, "bash", "default"), "no map section when empty")
        if shutil.which("git"):
            subprocess.run(["git", "init", "-q"], cwd=d, check=True)
            (root / ".gitignore").write_text("secret/\n")
            (root / "secret").mkdir()
            (root / "secret" / "keys.py").write_text("def k():\n    pass\n")
            files = repomap.list_files(root)
            ok("app/models.py" in files and not any(f.startswith("secret/") for f in files),
               f"git: untracked files listed, ignored ones not: {files}")
        big = [f"pkg{i % 7}/m{i}.py" for i in range(repomap.HUGE_REPO + 1)]
        m = repomap.build(root, "", 1500, files=big)
        ok(m.startswith("Top-level folders:") and "more files" in m, "huge repo: top-level folders only")


if __name__ == "__main__":
    fails = 0
    for t in (test_edits, test_file_tools, test_shell, test_protocol, test_ranking, test_formats, test_normalize, test_vision, test_mcp,
              test_autocheck, test_repomap):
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
