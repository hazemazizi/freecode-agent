"""Print the CHANGELOG.md section of one version (the GitHub Release text, plan 19).

    python scripts/release_notes.py 2.3.0 > notes.md
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def section(changelog: str, version: str) -> str:
    out, keep = [], False
    for line in changelog.splitlines():
        m = re.match(r"##\s*\[([^\]]+)\]", line)
        if m:
            if keep:
                break
            keep = m.group(1).strip().lstrip("v") == version.lstrip("v")
            continue
        if keep:
            out.append(line)
    return "\n".join(out).strip()


def main(argv) -> int:
    if len(argv) < 2:
        print("usage: release_notes.py <version>", file=sys.stderr)
        return 2
    text = section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), argv[1])
    if not text:
        print(f"no CHANGELOG section for {argv[1]}", file=sys.stderr)
        return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
