"""Tests for skills (plan 18): discovery + precedence, frontmatter parsing, trigger matching, the use_skill tool,
/skill and /skills, and a system prompt that stays small with 20 skills installed.
Run: python tests/test_skills.py   (no network needed)"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

TMP_HOME = tempfile.mkdtemp(prefix="freecode-skills-")
os.environ["FREECODE_HOME"] = TMP_HOME
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
for k in ("NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY"):
    os.environ.pop(k, None)

from freecode import skills  # noqa: E402

PASS = [0]
BUILTINS = {"write-tests", "python-cli", "react-vite", "security-review", "docs-writer", "refactor", "debugging"}


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)
    PASS[0] += 1


def write_skill(root: Path, folder: str, text: str) -> Path:
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(text, encoding="utf-8")
    return d


def test_frontmatter():
    meta, body = skills.parse("---\nname: api-style\ndescription: \"How our REST API looks\"\n"
                              "triggers: [endpoint, REST api]\n---\n# Body\ntext\n")
    ok(meta == {"name": "api-style", "description": "How our REST API looks", "triggers": ["endpoint", "REST api"]},
       f"inline list + quoted string ({meta})")
    ok(body.startswith("# Body"), "body after the frontmatter")
    meta, _ = skills.parse("---\r\nname: x\r\ndescription: >\r\n  long text\r\n  on two lines\r\ntriggers:\r\n"
                           "  - one\r\n  - two words\r\nlicense: MIT\r\n---\r\nbody")
    ok(meta.get("description") == "long text on two lines" and meta.get("triggers") == ["one", "two words"]
       and meta.get("license") == "MIT", f"folded block, dash list, CRLF, extra keys ({meta})")
    meta, body = skills.parse("# no frontmatter\njust text")
    ok(meta == {} and body.startswith("# no frontmatter"), "no frontmatter")


def test_discovery_and_precedence():
    found = skills.discover(Path(tempfile.mkdtemp()))
    ok(BUILTINS <= set(found) and all(found[n].scope == "builtin" for n in BUILTINS), "the 7 built-in skills")
    ok(all(s.description and s.triggers for s in found.values()), "built-ins have a description and triggers")
    proj = Path(tempfile.mkdtemp(prefix="freecode-proj-"))
    user = Path(TMP_HOME) / "skills"
    write_skill(user, "write-tests", "---\nname: write-tests\ndescription: my own test rules\n---\nUSER")
    write_skill(user, "deploy", "---\ndescription: deploy to my server\ntriggers: deploy\n---\nDEPLOY")
    write_skill(proj / ".freecode" / "skills", "write-tests", "---\nname: write-tests\ndescription: project rules\n"
                "---\nPROJECT")
    write_skill(proj / ".freecode" / "skills", "Notes", "# Team notes\nfirst line is the description")
    found = skills.discover(proj)
    ok(found["write-tests"].scope == "project" and found["write-tests"].text().startswith("PROJECT"),
       "project wins over user and built-in")
    ok(found["deploy"].scope == "user" and found["deploy"].triggers == ["deploy"], "user skill; name from folder")
    ok(found["notes"].description == "Team notes", "no frontmatter: name from the folder, description from line 1")
    extra = found["deploy"].path / "deploy.sh"
    extra.write_text("echo hi\n", encoding="utf-8")
    ok("deploy.sh" in found["deploy"].text(), "extra files of a skill are listed in its text")


def test_triggers_and_prompt_size():
    found = skills.discover(Path(tempfile.mkdtemp()), user_dir=Path(tempfile.mkdtemp()))  # built-ins only
    names = lambda text: [s.name for s in skills.matching(text, found)]  # noqa: E731
    ok(names("build a todo app with React and Vite") == ["react-vite"], "react + vite")
    ok(set(names("add unit tests with pytest for the parser")) == {"write-tests"}, "tests")
    ok(names("the app crashes with this traceback") == ["debugging"], "debugging")
    ok(names("make the button bigger when I click it") == [], "no skill for a plain UI tweak ('click')")
    ok(names("reactivate the account") == [], "whole words only ('reactivate' is not 'react')")
    ok(len(skills.matching("react vite jsx; pytest unit tests; refactor; readme docs; xss", found)) == 2,
       "at most 2 skills load automatically")
    ok(names("refactor the react app") and "react-vite" not in [s.name for s in skills.matching(
        "refactor the react app", found, skip={"react-vite"})], "already active skills are skipped")
    many = dict(found)
    for i in range(20 - len(found)):
        many[f"extra-{i}"] = skills.Skill(f"extra-{i}", "x" * 400, Path("."), "user", ["kw"])
    section = skills.prompt_section(many, {})
    ok(len(many) == 20 and len(section) < 4500, f"20 skills -> {len(section)} chars in the system prompt")
    ok("x" * 200 not in section, "long descriptions are cut")


def test_agent_use_skill_and_commands():
    import mock_server
    from freecode import cli
    srv = mock_server.start()
    proj = Path(tempfile.mkdtemp(prefix="freecode-proj-"))
    (Path(TMP_HOME) / "config.json").write_text(json.dumps({
        "model": "mock:mock-agent", "scout": False, "health_check": False, "update_check": False, "routing": "off",
        "auto_check": "off", "providers": {"mock": {"base_url": f"http://127.0.0.1:{srv.server_address[1]}/v1",
                                                    "api_key": "t", "key_envs": ["MOCK_KEY"]},
                                           "ollama": {"enabled": False}}}))
    app = cli.App(cli.build_parser().parse_args(["--cwd", str(proj), "--yolo"]))
    app.ensure_models(allow_setup=False)
    infos = []
    app.ui.info = infos.append
    agent = app.agent
    sys_prompt = agent.system_prompt(False)
    ok("# Skills" in sys_prompt and "- react-vite: " in sys_prompt and "## Skill: react-vite" not in sys_prompt,
       "the system prompt lists skills but does not load them")
    out = agent.execute_tool({"id": "1", "function": {"name": "use_skill", "arguments": '{"name": "refactor"}'}},
                             agent.tools, ask=False, quiet=True)
    ok("characterization tests" in out and "refactor" in agent.active_skills, "use_skill returns the text")
    ok("## Skill: refactor" in agent.system_prompt(False), "...and keeps it in the system prompt")
    bad = agent.execute_tool({"id": "2", "function": {"name": "use_skill", "arguments": '{"name": "nope"}'}},
                             agent.tools, ask=False, quiet=True)
    ok(bad.startswith("Error") and "write-tests" in bad, "unknown skill: error lists the available ones")
    ok("use_skill" in agent.tools and "use_skill" in {t for t in agent.active_tools()}, "use_skill is a tool")

    # a trigger keyword in the prompt loads the skill and the request carries it
    mock_server.LOG.clear()
    agent.run_turn("write a README for this project")
    ok(any("using skill: docs-writer" in i for i in infos), "using skill: docs-writer is shown")
    system = mock_server.LOG[-1]["messages"][0]["content"]
    ok("## Skill: docs-writer" in system, "the model got the skill's text")

    app.handle_command("/skill security-review")
    ok("security-review" in agent.active_skills, "/skill loads one")
    app.handle_command("/skills new api-style")
    made = proj / ".freecode" / "skills" / "api-style" / "SKILL.md"
    ok(made.is_file() and "name: api-style" in made.read_text(encoding="utf-8"), "/skills new scaffolds a skill")
    ok("api-style" in agent.skills(), "...and it is found right away")
    app.handle_command("/skills")
    app.handle_command("/clear")
    ok(not agent.active_skills, "/clear unloads the skills")
    srv.shutdown()


TESTS = (test_frontmatter, test_discovery_and_precedence, test_triggers_and_prompt_size,
         test_agent_use_skill_and_commands)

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
