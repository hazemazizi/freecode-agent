"""Skills (plan 18): reusable instruction packs, loaded only when relevant.

A skill is a folder with a `SKILL.md` - the same format as Claude's skills, so existing packs can be reused:

    ---
    name: react-vite
    description: Build and change React + Vite web apps (structure, components, styling, dev server).
    triggers: [react, vite, jsx, tsx]
    ---
    <instructions in markdown>

plus optional extra files (templates, scripts) next to it. Locations, later ones win on a name clash:
built-in `src/freecode/skills/`, user `~/.freecode/skills/`, project `.freecode/skills/`.

The system prompt only lists name + description. The full text is loaded when the user types `/skill <name>`,
when a trigger keyword appears in the prompt (`using skill: react-vite`), or when the model calls `use_skill`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .config import HOME_DIR

BUILTIN_DIR = Path(__file__).resolve().parent / "skills"
USER_DIR = HOME_DIR / "skills"
PROJECT_SUBDIR = Path(".freecode") / "skills"
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")
MAX_DESC = 160        # characters of a description shown in the system prompt
MAX_BODY = 16000      # characters of a skill's text sent to the model
MAX_AUTO = 2          # skills loaded automatically per prompt (trigger keywords)


@dataclass
class Skill:
    name: str
    description: str
    path: Path                      # the skill's folder
    scope: str                      # builtin | user | project
    triggers: List[str] = field(default_factory=list)

    @property
    def file(self) -> Path:
        return self.path / "SKILL.md"

    def text(self) -> str:
        """The instructions (without frontmatter), plus a list of the extra files in the skill's folder."""
        try:
            _, body = parse(self.file.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return ""
        body = body.strip()[:MAX_BODY]
        extras = sorted(p.relative_to(self.path).as_posix() for p in self.path.rglob("*")
                        if p.is_file() and p.name != "SKILL.md" and "__pycache__" not in p.parts)
        if extras:
            body += ("\n\nFiles in this skill (read them with read_file when needed):\n"
                     + "\n".join(f"- {self.path / e}" for e in extras[:30]))
        return body


def _value(raw: str):
    v = raw.strip()
    if v.startswith("[") and v.endswith("]"):
        return [x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip().strip("'\"")]
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1]
    return v


def parse(text: str) -> Tuple[Dict[str, object], str]:
    """Frontmatter (a small YAML subset: `key: value`, `key: [a, b]`, `key:` + `- item` lines, `>`/`|` blocks)
    and the body. No frontmatter -> ({}, text)."""
    text = text.lstrip("﻿")
    m = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if not m:
        return {}, text
    meta: Dict[str, object] = {}
    key: Optional[str] = None
    block: List[str] = []
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.match(r"^\s+-\s+(.*)$", line) or (re.match(r"^-\s+(.*)$", line) if key else None)
        if item and key is not None:
            cur = meta.get(key)
            meta[key] = (cur if isinstance(cur, list) else []) + [str(_value(item.group(1)))]
            continue
        if line[:1].isspace() and key is not None and isinstance(meta.get(key), str) and block:
            block.append(line.strip())  # continuation of a folded `>` / `|` value
            meta[key] = " ".join(block).strip()
            continue
        kv = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if kv:
            key, raw = kv.group(1).lower(), kv.group(2)
            block = []
            if raw.strip() in (">", "|", ">-", "|-"):
                meta[key], block = "", [""]
            elif raw.strip() == "":
                meta[key] = []
            else:
                meta[key] = _value(raw)
    return meta, text[m.end():]


def _load_dir(root: Path, scope: str) -> Dict[str, Skill]:
    out: Dict[str, Skill] = {}
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return out
    for folder in folders:
        f = folder / "SKILL.md"
        try:
            meta, body = parse(f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        name = str(meta.get("name") or folder.name).strip().lower()
        desc = meta.get("description") or ""
        if isinstance(desc, list):
            desc = " ".join(desc)
        if not str(desc).strip():  # fall back to the first line of the instructions
            desc = next((ln.strip("# ").strip() for ln in body.splitlines() if ln.strip()), "")
        trig = meta.get("triggers") or meta.get("keywords") or []
        if isinstance(trig, str):
            trig = [t.strip() for t in trig.split(",") if t.strip()]
        out[name] = Skill(name, re.sub(r"\s+", " ", str(desc)).strip(), folder, scope,
                          [str(t).lower() for t in trig if str(t).strip()])
    return out


def discover(cwd: Path, user_dir: Optional[Path] = None, builtin_dir: Optional[Path] = None) -> Dict[str, Skill]:
    """All skills by name: built-in, then user, then project (a later one replaces an earlier one)."""
    skills: Dict[str, Skill] = {}
    for root, scope in ((builtin_dir or BUILTIN_DIR, "builtin"), (user_dir or USER_DIR, "user"),
                        (Path(cwd) / PROJECT_SUBDIR, "project")):
        skills.update(_load_dir(root, scope))
    return dict(sorted(skills.items()))


def matching(text: str, skills: Dict[str, Skill], skip: Optional[set] = None) -> List[Skill]:
    """Skills whose trigger keywords appear in the prompt (whole words), most hits first, at most MAX_AUTO."""
    low = text.lower()
    scored = []
    for s in skills.values():
        if skip and s.name in skip:
            continue
        hits = sum(1 for t in s.triggers if re.search(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", low))
        if hits:
            scored.append((hits, s.name, s))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [s for _, _, s in scored[:MAX_AUTO]]


def prompt_section(skills: Dict[str, Skill], active: Dict[str, str]) -> str:
    """For the system prompt: one short line per skill, plus the full text of the active ones."""
    if not skills and not active:
        return ""
    lines = ["# Skills",
             "Instruction packs for specific kinds of work. When one fits the task, call use_skill(name) to load it "
             "before you start (skills marked active are already loaded below)."]
    for s in skills.values():
        d = s.description if len(s.description) <= MAX_DESC else s.description[:MAX_DESC - 3] + "..."
        lines.append(f"- {s.name}{' (active)' if s.name in active else ''}: {d}")
    out = "\n".join(lines)
    for name, body in active.items():
        out += f"\n\n## Skill: {name}\n{body}"
    return out


TEMPLATE = """---
name: {name}
description: <one line: what this skill is for and when to use it>
triggers: [{name}]
---
# {title}

<Instructions for FreeCode. Write them as rules and steps, e.g.:>
1. First, ...
2. Then, ...

## Rules
- ...
"""


def scaffold(name: str, cwd: Path, scope: str = "project") -> Path:
    """Create a new skill folder with a SKILL.md template. Raises ValueError / FileExistsError."""
    name = name.strip().lower()
    if not NAME_RX.match(name):
        raise ValueError("a skill name uses lowercase letters, digits, - and _ (e.g. my-api-style)")
    root = USER_DIR if scope == "user" else Path(cwd) / PROJECT_SUBDIR
    folder = root / name
    if (folder / "SKILL.md").exists():
        raise FileExistsError(f"{folder / 'SKILL.md'} already exists")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(TEMPLATE.format(name=name, title=name.replace("-", " ").title()),
                                     encoding="utf-8")
    return folder / "SKILL.md"
