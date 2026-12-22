"""Fail on broken relative links in repository Markdown files."""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
SKIP_DIRS = {".venv", "node_modules", ".git", "target", "dist"}


def main() -> int:
    broken = []
    checked = 0
    for md in REPO.rglob("*.md"):
        if any(part in SKIP_DIRS for part in md.parts):
            continue
        text = md.read_text(encoding="utf-8", errors="replace")
        for raw in LINK.findall(text):
            target = raw.split("#", 1)[0]
            if not target or "://" in target or target.startswith(("mailto:", "#")):
                continue
            checked += 1
            if not (md.parent / target).exists():
                broken.append(f"{md.relative_to(REPO)} -> {raw}")
    print(f"checked {checked} relative links in Markdown")
    for item in broken:
        print(f"BROKEN {item}")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
