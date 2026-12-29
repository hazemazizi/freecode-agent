"""Tests for the lessons memory (plan 11). Run: python tests/test_lessons.py"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
HOME = tempfile.mkdtemp(prefix="freecode-lessons-home-")
os.environ["FREECODE_HOME"] = HOME  # before importing freecode: personal lessons go to a temp folder

from freecode import lessons  # noqa: E402
from freecode.agent import Agent  # noqa: E402
from freecode.prompts import build_system_prompt  # noqa: E402
from freecode.session import Session  # noqa: E402
from freecode.shell import Shell  # noqa: E402

PASS = [0]


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def test_correction_detection():
    yes = ["no, use pytest not unittest", "No. The tests live in tests/, not test/",
           "don't add comments to every line", "Do not touch the generated files",
           "never use var in this project", "always run npm run lint after editing",
           "that's wrong, the port is 8080", "I said tabs, not spaces",
           "use pnpm instead", "please don't reformat the whole file",
           "from now on answer in French", "Stop adding type hints everywhere",
           "wrong file - the config is in settings.py"]
    no = ["make a snake game in the browser", "now add a high-score table", "fix the login bug",
          "what does this function do?", "add dark mode", "/lessons", "!git status", "#use tabs",
          "notice the error on line 3 and fix it", "x" * 700 + " don't"]
    for t in yes:
        ok(lessons.is_correction(t), f"correction: {t!r}")
    for t in no:
        ok(not lessons.is_correction(t), f"not a correction: {t[:60]!r}")


def test_parse():
    ok(lessons.parse_lesson("PROJECT: Run tests with `python -m pytest -q`, not `pytest`.") ==
       ("project", "Run tests with `python -m pytest -q`, not `pytest`."), "project lesson parsed")
    ok(lessons.parse_lesson("**PERSONAL:** Answer in French.") == ("personal", "Answer in French."),
       "personal lesson parsed (markdown bold stripped)")
    ok(lessons.parse_lesson("NONE") is None and lessons.parse_lesson("none - one-off typo") is None, "NONE")
    ok(lessons.parse_lesson("") is None and lessons.parse_lesson("PROJECT: ok") is None, "empty / too short")
    ok(lessons.parse_lesson("\nKeep functions small.\n")[0] == "project", "no prefix -> project")
    ok(lessons.parse_merged("Here:\n- a rule\n- another rule\nthanks") == ["a rule", "another rule"], "merge parse")
    ok(len(lessons.clean("word " * 100)) == lessons.MAX_CHARS, "long lesson trimmed")


def test_files_dedupe_and_limit():
    with tempfile.TemporaryDirectory() as d:
        cwd = Path(d)
        f = cwd / "FREECODE.md"
        f.write_text("# Notes\n- old note\n\n## Build\nmake all\n")
        status, path = lessons.add("project", cwd, "Run tests with make test, not pytest.")
        ok(status == "added" and path == f, "first lesson added")
        txt = f.read_text()
        ok("## Build\nmake all" in txt and txt.rstrip().endswith("## Lessons\n- Run tests with make test, not pytest."),
           "section appended, rest kept:\n" + txt)
        ok(lessons.add("project", cwd, "run tests with make test not pytest")[0] == "duplicate", "exact dupe")
        ok(lessons.add("project", cwd, "Run the tests with make test, not pytest.")[0] == "duplicate", "near dupe")
        ok(lessons.add("project", cwd, "Use tabs in Makefiles.")[0] == "added", "different lesson added")
        ok(lessons.load("project", cwd) == ["Run tests with make test, not pytest.", "Use tabs in Makefiles."],
           "lessons loaded in order")
        # a section that is not the last one keeps what follows it
        f.write_text("# Notes\n## Lessons\n<!-- FreeCode keeps these short -->\n- one rule here\n\n## Other\nkeep me\n")
        lessons.add("project", cwd, "a second rule here")
        txt = f.read_text()
        ok("<!-- FreeCode keeps these short -->\n- one rule here\n- a second rule here\n\n## Other\nkeep me" in txt,
           "insert inside a middle section:\n" + txt)
        lessons.append_note(f, "a manual note")
        txt = f.read_text()
        ok(txt.index("- a manual note") < txt.index("## Lessons"), "#note goes above the Lessons section")
        ok(lessons.load("project", cwd) == ["one rule here", "a second rule here"], "note not counted as lesson")
        # limit: without a merge function the oldest lesson is dropped
        f.write_text("")
        for i in range(lessons.MAX_LESSONS):
            lessons.save("project", cwd, lessons.load("project", cwd) + [f"rule number {i} about topic{i}"])
        ok(len(lessons.load("project", cwd)) == lessons.MAX_LESSONS, "30 lessons")
        status, _ = lessons.add("project", cwd, "brand new rule about deployment")
        items = lessons.load("project", cwd)
        ok(status == "added" and len(items) == lessons.MAX_LESSONS and items[0] == "rule number 1 about topic1"
           and items[-1] == "brand new rule about deployment", "full: oldest dropped")
        # with a merge function the model's merged list replaces them
        status, _ = lessons.add("project", cwd, "one more rule about logging",
                                merge=lambda items: ["merged rule A", "merged rule B"])
        ok(status == "merged" and lessons.load("project", cwd) == ["merged rule A", "merged rule B"], "merged")
        # a bad merge (too many / empty) falls back to dropping the oldest
        lessons.save("project", cwd, [f"rule {i} on subject{i}" for i in range(lessons.MAX_LESSONS)])
        status, _ = lessons.add("project", cwd, "fresh rule on caching", merge=lambda items: [])
        ok(status == "added" and len(lessons.load("project", cwd)) == lessons.MAX_LESSONS, "bad merge ignored")
        # numbering across project + personal, edit and remove
        lessons.save("project", cwd, ["p1 rule", "p2 rule"])
        lessons.save("personal", cwd, ["u1 rule"])
        ok(lessons.replace(3, "u1 rule, reworded", cwd) == "u1 rule", "edit personal #3")
        ok(lessons.remove(1, cwd) == "p1 rule" and lessons.load("project", cwd) == ["p2 rule"], "remove #1")
        ok(lessons.remove(9, cwd) is None, "remove missing")
        ok(lessons.load("personal", cwd) == ["u1 rule, reworded"], "personal file")
        lessons.save("personal", cwd, [])


def test_prompt_includes_lessons():
    with tempfile.TemporaryDirectory() as d:
        cwd = Path(d)
        lessons.add("project", cwd, "Run tests with make test.")
        lessons.add("personal", cwd, "Answer in French.")
        p = build_system_prompt(cwd, "bash", "default")
        ok("## Lessons\n- Run tests with make test." in p, "project lessons in the prompt (via FREECODE.md)")
        ok("Lessons learned (all projects" in p and "- Answer in French." in p, "personal lessons in the prompt")
        lessons.save("personal", cwd, [])
        ok("Lessons learned" not in build_system_prompt(cwd, "bash", "default"), "no personal section when empty")


class FakeUI:
    interactive = True

    def __init__(self, answer=None):
        self.answer = answer
        self.asked = []
        self.lines = []

    @contextlib.contextmanager
    def spinner(self, text):
        yield

    @contextlib.contextmanager
    def shell_live(self, command):
        yield lambda b: None

    def ask_lesson(self, lesson, where):
        self.asked.append((lesson, where))
        return self.answer(lesson) if callable(self.answer) else self.answer

    def __getattr__(self, name):  # info / success / error / notice / tool_start / tool_result ...
        return lambda *a, **kw: self.lines.append((name, " ".join(str(x) for x in a)))


class FakeModels:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def call(self, build, *a, **kw):
        self.prompts.append(build(None, False)[-1]["content"])
        return {"content": self.replies.pop(0) if self.replies else "NONE"}, None


def make_agent(cwd, mode, replies, ui):
    cfg = {"mode": mode, "shell_timeout": 30}
    agent = Agent(cfg, FakeModels(replies), ui, cwd, Session(cwd), Shell("auto"))
    agent.session.messages += [{"role": "user", "content": "add a test"},
                               {"role": "assistant", "content": "Added tests/test_x.py using unittest."},
                               {"role": "user", "content": "no, use pytest like the other tests"},
                               {"role": "assistant", "content": "Rewrote it with pytest."}]
    return agent


def test_agent_learning():
    with tempfile.TemporaryDirectory() as d:
        cwd = Path(d)
        # yolo: saved without asking, and shown
        ui = FakeUI()
        agent = make_agent(cwd, "yolo", ["PROJECT: Write tests with pytest, like the existing ones."], ui)
        agent.learn_lessons("no, use pytest like the other tests", had_history=True)
        ok(lessons.load("project", cwd) == ["Write tests with pytest, like the existing ones."], "yolo auto-save")
        ok(not ui.asked and any(k == "success" and "lesson saved" in t for k, t in ui.lines), "yolo: shown, not asked")
        ok("The user corrected you" in agent.mm.prompts[0] and "Rewrote it with pytest" in agent.mm.prompts[0],
           "lesson prompt has the correction and the conversation")
        # not a correction / first message: no model call
        agent.learn_lessons("now add a README", had_history=True)
        agent.learn_lessons("no, a dark theme", had_history=False)
        ok(len(agent.mm.prompts) == 1, "no lesson for normal requests or a first message")
        # ask: yes / no / edit
        ui = FakeUI(answer=None)
        agent = make_agent(cwd, "accept-edits", ["PERSONAL: Answer in French."], ui)
        agent.learn_lessons("from now on answer in French", had_history=True)
        ok(ui.asked == [("Answer in French.", "~/.freecode/lessons.md")] and lessons.load("personal", cwd) == [],
           "asked, declined -> not saved")
        ui = FakeUI(answer=lambda l: "Answer in French unless asked otherwise.")
        agent = make_agent(cwd, "default", ["PERSONAL: Answer in French."], ui)
        agent.learn_lessons("from now on answer in French", had_history=True)
        ok(lessons.load("personal", cwd) == ["Answer in French unless asked otherwise."], "edited lesson saved")
        ui = FakeUI(answer=lambda l: l)
        agent = make_agent(cwd, "default", ["NONE"], ui)
        agent.learn_lessons("don't do that", had_history=True)
        ok(not ui.asked, "model says NONE -> nothing offered")
        ui.interactive = False
        agent = make_agent(cwd, "default", ["PROJECT: Something useful to know."], ui)
        agent.learn_lessons("don't do that again", had_history=True)
        ok(not ui.asked and "Something useful" not in json.dumps(lessons.load("project", cwd)),
           "non-interactive and not yolo -> not saved")
        lessons.save("personal", cwd, [])


def test_repeated_errors():
    t = lessons.ErrorTracker()
    ok(not t.note("read_file", {"path": "a.py"}, "Error: File not found: 'src/a.py'"), "first error")
    ok(t.note("read_file", {"path": "b.py"}, "Error: File not found: 'src/b.py'"), "same error twice -> lesson")
    ok(not t.note("read_file", {"path": "c.py"}, "Error: File not found: 'src/c.py'"), "only once per kind")
    ok(not t.note("shell", {"command": "pytest"}, "Exit code: 127\npytest: not found"), "shell first")
    ok(not t.note("shell", {"command": "npm test"}, "Exit code: 1"), "different command")
    ok(t.note("shell", {"command": "pytest "}, "Exit code: 127\npytest: not found"), "same command twice")
    with tempfile.TemporaryDirectory() as d:
        cwd = Path(d)
        ui = FakeUI()
        agent = make_agent(cwd, "yolo", ["PROJECT: Run tests with `python -m pytest`; `pytest` is not on PATH."], ui)
        cmd = "definitely-not-a-command-xyz --run"
        tc = {"id": "1", "function": {"name": "shell", "arguments": json.dumps({"command": cmd})}}
        for _ in range(2):
            out = agent.execute_tool(tc, agent.tools, ask=False)
            ok(agent.tool_error, "failed command marks a tool error")
            agent._note_error(tc, out)
        ok(len(agent.lesson_reasons) == 1 and cmd in agent.lesson_reasons[0], "repeated error queued")
        tc_ok = {"id": "2", "function": {"name": "list_dir", "arguments": "{}"}}
        agent.execute_tool(tc_ok, agent.tools, ask=False)
        ok(not agent.tool_error, "a working tool is not an error")
        agent.learn_lessons("thanks", had_history=True)
        ok("happened twice" in agent.mm.prompts[0], "lesson prompt names the repeated error")
        ok(lessons.load("project", cwd) == ["Run tests with `python -m pytest`; `pytest` is not on PATH."],
           "repeated-error lesson saved (yolo)")
        ok(agent.lesson_reasons == [], "queue emptied")


if __name__ == "__main__":
    fails = 0
    for t in (test_correction_detection, test_parse, test_files_dedupe_and_limit, test_prompt_includes_lessons,
              test_agent_learning, test_repeated_errors):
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
