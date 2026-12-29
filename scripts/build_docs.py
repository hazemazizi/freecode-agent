"""Prepare the docs site (plan 20): docs/index.md from README.md and docs/changelog.md from CHANGELOG.md, with
links rewritten for the site (files in docs/ stay relative, everything else points to GitHub). Then `mkdocs build`.
Both generated files are git-ignored."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/hazemazizi/freecode-agent/blob/main/"
TREE = "https://github.com/hazemazizi/freecode-agent/tree/main/"
INTERNAL = ("docs/plans/",)  # kept out of the site (mkdocs.yml exclude_docs)


def fix_links(text: str) -> str:
    def repl(m: "re.Match[str]") -> str:
        label, target = m.group(1), m.group(2)
        if target.startswith("#"):  # GitHub keeps "--" in heading anchors, MkDocs collapses it
            return f"[{label}]({re.sub(r'-{2,}', '-', target)})"
        if re.match(r"^(https?:|mailto:)", target):
            return m.group(0)
        if target.startswith("docs/") and not target.startswith(INTERNAL) and not target.endswith("/"):
            return f"[{label}]({target[len('docs/'):]})"
        return f"[{label}]({(TREE if target.endswith('/') else REPO)}{target})"
    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", repl, text)


def main() -> int:
    (ROOT / "docs" / "index.md").write_text(fix_links((ROOT / "README.md").read_text(encoding="utf-8")),
                                            encoding="utf-8")
    (ROOT / "docs" / "changelog.md").write_text(fix_links((ROOT / "CHANGELOG.md").read_text(encoding="utf-8")),
                                                encoding="utf-8")
    print("docs/index.md and docs/changelog.md written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
