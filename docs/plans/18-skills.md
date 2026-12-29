# 18 — Skills (reusable instruction packs)

**Goal:** reusable know-how packs ("React + Vite project", "write tests", "security review") that FreeCode loads
only when relevant — same idea and file format as Claude's skills, so existing SKILL.md packs can be reused.

## Design
- A skill = folder with `SKILL.md` (frontmatter `name`, `description`, optional `triggers: [keywords]`) plus
  optional extra files/scripts.
- Locations: built-in `src/freecode/skills/`, user `~/.freecode/skills/`, project `.freecode/skills/`
  (project wins on name clash).
- Built-ins to ship: `write-tests`, `python-cli`, `react-vite`, `security-review`, `docs-writer`, `refactor`,
  `debugging`.
- System prompt lists only name + description (short). Full text is loaded when: the user types
  `/skill <name>`; a trigger keyword matches the prompt (show `using skill: react-vite`); or the model calls a new
  `use_skill(name)` tool.
- `/skills` lists them; `/skills new <name>` scaffolds one; lessons memory (plan 11) can suggest turning
  repeated lessons into a skill.

## Tests
Discovery + precedence, frontmatter parsing, trigger matching, `use_skill` tool, prompt size stays small with
20 skills installed.
