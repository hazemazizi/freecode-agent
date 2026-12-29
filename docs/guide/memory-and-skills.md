# Memory, skills and project knowledge

A fresh model knows nothing about your project or your preferences. FreeCode gives it that knowledge in
layers, and keeps each layer small so free models with small context windows still work well:

| Layer | Scope | Written by | Sent |
|---|---|---|---|
| `FREECODE.md` (and `AGENTS.md`, `CLAUDE.md`, `.cursorrules`) | project | you, `/init`, `#note` | every request |
| `~/.freecode/FREECODE.md` | all projects | you | every request |
| lessons | project (in `FREECODE.md`) or all projects (`~/.freecode/lessons.md`) | FreeCode, with your OK | every request |
| project map | project | FreeCode, rebuilt every turn | every request (about 1,500 tokens) |
| skills | built-in, all projects, or project | you or FreeCode | a one-line list always; the full text only when relevant |
| conversation | this session | — | until compacted; saved for `/resume` |

## Project instructions: `FREECODE.md`

At every request, the system prompt includes, under *Project instructions (follow these)*:

1. `~/.freecode/FREECODE.md`: your global instructions (at most 12,000 characters)
2. the project's `FREECODE.md`, `AGENTS.md`, `CLAUDE.md` and `.cursorrules`, each that exists (at most 20,000
   characters each). So a repository already set up for another agent works at once
3. your personal lessons

Put in it whatever a new teammate would need: the stack, the exact commands to install, run, test and lint,
the folder structure, conventions and gotchas.

- **`/init`** asks the model to analyze the project and write or update `FREECODE.md` (about 80 lines).
- **`#note`** at the prompt appends `- note` to `FREECODE.md` (above the `## Lessons` section).
- **A `check: <command>` line** in `FREECODE.md` sets the auto-check command. `check: off` turns it off for this
  project. See [auto-check](checking-and-teamwork.md#auto-check-after-edits).

## Lessons

FreeCode learns from mistakes so it does not make the same one twice (`lessons.py`).

**When a lesson is offered.** After a turn in the interactive chat:

- **you corrected it.** Your message starts with *no*, *wrong*, *stop*, *don't*, *never*, *always*, *I said*,
  *instead* …, or contains *instead of*, *from now on*, *next time*, *use X instead* … and there was an earlier
  answer to correct.
- **a tool failed the same way twice** in this session. Shell errors are grouped by command; other errors by
  their first line, with numbers and quoted text ignored.

**How a lesson is written:**

1. A model reads the last 12 messages and writes **one** reusable rule, imperative and at most 25 words.
2. It starts the rule with `PROJECT:` (about this project's commands, layout or conventions) or `PERSONAL:` (your
   general preference), or answers `NONE` when there is nothing reusable to learn.
3. You confirm: `💡 Remember: "Use pytest, not unittest, for new tests"? [y/n/edit]`. In yolo mode it is saved
   without asking. At most 2 lessons per turn.

**Where lessons are stored:**

| Kind | File | Shared |
|---|---|---|
| project lessons | `FREECODE.md`, under `## Lessons` | yes, with everyone who uses the repository |
| personal lessons | `~/.freecode/lessons.md` | no, just you, in every project |

**Keeping the list short.** A lesson whose words overlap an existing one by 80% or more is a duplicate and is
not saved. Each file holds at most **30** lessons of at most 200 characters. When a 31st arrives, a model merges
duplicates and similar lessons down to about 20. If merging fails, the oldest lesson is dropped.

**Managing lessons:**

```
/lessons                              # list (numbered: project first, then personal)
/lessons add Use pnpm, never npm      # add a project lesson by hand
/lessons add --personal Answer in French
/lessons edit 3 <new text>
/lessons rm 3
```

With many lessons about one kind of work, FreeCode suggests turning them into a skill, which loads only when
it is relevant.

## Project map

Every request carries a compact outline of the project: files and their main functions and classes. The model
then knows where things are and needs fewer `glob` and `grep` steps (`repomap.py`, the same idea as Aider's
repo map).

```
src/freecode/router.py
  class NoModelAvailable(Exception):
  class ModelManager:
    def call(self, build_messages, tools, tool_names, on_event, cancel, ...)
src/freecode/agent.py
  ...
... and 182 more files (use glob/grep to find them)
```

**How it is built (every turn):**

1. **Files.** From `git ls-files --cached --others --exclude-standard`, so `.gitignore` is respected. Outside
   git, from a walk that skips heavy folders, stopping at 20,000 files.
2. **Symbols.** One regular-expression list per language: Python, JS/TS (functions, classes, exported consts,
   interfaces, types, enums), Go, Rust, Java, C#, Kotlin and PHP. At most 40 per file, methods indented, nested
   Python helpers and docstrings skipped. Files over 200 KB are not parsed. Results are cached by modification
   time.
3. **Order.**
   - files **you mention** in the prompt come first (by path, file name or `@mention`)
   - then the 10 most recently modified
   - then the rest in path order
4. **Budget.** The map is trimmed to `repo_map_tokens` (1,500 by default, at about 4 characters per token).
   When a file's symbols don't fit, only its name is listed.
5. **Large repositories** (over 5,000 files) get a summary of top-level folders, plus only the mentioned and
   recently changed files.

`/map` shows exactly what the model sees. `/map <text>` shows the map ranked for that text.
`repo_map_tokens: 0` turns it off. A failure never blocks a turn; the map is just left out.

## Skills

A skill is a reusable **instruction pack** for one kind of work (`skills.py`). It is a folder with a `SKILL.md`
file, in the same format as Claude's skills, so existing packs can be reused:

```markdown
---
name: react-vite
description: Create or change React + Vite web apps - project setup, components, state, styling, dev server, build.
triggers: [react, vite, jsx, tsx]
---
# React + Vite

1. Check package.json before adding libraries ...
```

Extra files (templates, scripts) can sit next to `SKILL.md`.

**Built-in skills:**

| Skill | For | Triggers |
|---|---|---|
| `write-tests` | add or improve automated tests | unit test(s), add/write tests, test coverage, pytest, jest, vitest |
| `python-cli` | build or extend a Python command-line tool | cli, command-line, argparse, typer |
| `react-vite` | React + Vite web apps | react, vite, jsx, tsx |
| `security-review` | find and fix security problems | security review/audit, vulnerability, xss, sql injection, csrf |
| `docs-writer` | READMEs, guides, API docs, changelogs | readme, documentation, docs, changelog, docstring(s) |
| `refactor` | restructure without changing behaviour | refactor, clean up, restructure, simplify |
| `debugging` | reproduce, isolate, fix, prove with a test | bug, crash, traceback, stack trace, exception, not working |
| `github` | branches, pull requests, CI, merges, safely | pull request, pr, push, merge, rebase, github, gh, ci, workflow |

**Where skills come from.** Later folders win when two skills have the same name:

1. built-in: `src/freecode/skills/`
2. yours, for all projects: `~/.freecode/skills/`
3. the project's: `.freecode/skills/` (can be committed and shared)

**Loading only what is needed.** The system prompt lists every skill as one line (*name: description*, at most
160 characters). A skill's full text (at most 16,000 characters) is added only when:

- a **trigger word** appears in your prompt as a whole word. At most 2 skills load per prompt, the most
  matches first. You see `using skill: react-vite (matches your request)`
- the **model calls `use_skill(name)`**, because the list tells it to load a matching skill before starting
- **you type `/skill <name>`**

A loaded skill stays loaded for the conversation. `/clear` unloads all skills.

**Making a skill:** `/skills new my-api-style` creates `.freecode/skills/my-api-style/SKILL.md` from a template
(add `--user` for `~/.freecode/skills/`). Write a sharp one-line description, a few specific trigger words, and
the rules as steps. `/skills` lists all skills; ● marks the loaded ones.

## Sessions

Every conversation is saved as JSON in `~/.freecode/sessions/<date-time>-<id>.json`. The file holds the
messages, the todo list, the token usage, the folder and a title (your first message). It is written
atomically after every tool step and at the end of every turn, and **scrubbed by the secret guard** first.
Images are replaced by a short note after the turn they were sent in.

| Command | Effect |
|---|---|
| `freecode -c` | continue the last conversation in this folder |
| `freecode -r`, `/resume` | pick from the last 20 conversations in this folder; the last exchange is shown for orientation |
| `/clear` | save and start a new conversation |
| `/compact [focus]` | summarize the conversation to free context (see [Context management](agent-loop.md#8-context-management)) |
| `/exit`, Ctrl+C twice | quit; the conversation is saved |

The prompt history (arrow-up) is kept in `~/.freecode/history.txt`.
