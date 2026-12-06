#!/usr/bin/env python3
"""Turn CHANGELOG.md's ``[Unreleased]`` section into a dated release section.

Usage: changelog_release.py X.Y.Z [path/to/CHANGELOG.md] [--date YYYY-MM-DD]

``make bump`` (``scripts/bump_version.py``) calls this; it is also usable on
its own. The ``[Unreleased]`` heading stays, empty, above the new
``## [X.Y.Z] - YYYY-MM-DD`` section. Run again for the same version, it only
refreshes the date and folds in anything added under ``[Unreleased]`` since, so
bumping twice on one branch leaves one section. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

SECTION = re.compile(r"^## \[(?P<name>[^\]]+)\].*$", re.MULTILINE)


class ChangelogError(ValueError):
    """CHANGELOG.md cannot be released as asked."""


def release_changelog(text: str, version: str, today: str) -> str:
    """``text`` with ``[Unreleased]``'s content moved under ``## [version] - today``."""
    sections = list(SECTION.finditer(text))
    if not sections or sections[0].group("name") != "Unreleased":
        raise ChangelogError("CHANGELOG.md must have '## [Unreleased]' as its first section")
    unreleased = sections[0]
    nxt = sections[1] if len(sections) > 1 else None
    pending = text[unreleased.end() : nxt.start() if nxt else len(text)].strip()
    head = text[: unreleased.end()]
    title = f"## [{version}] - {today}"
    if nxt is not None and nxt.group("name") == version:
        after = sections[2].start() if len(sections) > 2 else len(text)
        existing = text[nxt.end() : after].strip()
        body = "\n\n".join(part for part in (existing, pending) if part)
        return f"{head}\n\n{title}\n\n{body}\n\n{text[after:]}".rstrip() + "\n"
    if not pending:
        raise ChangelogError(
            "the [Unreleased] section of CHANGELOG.md is empty; write what this release "
            "changes there first (it becomes the release's text)"
        )
    rest = text[nxt.start() :] if nxt else ""
    return f"{head}\n\n{title}\n\n{pending}\n\n{rest}".rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("version", help="X.Y.Z (a leading v is dropped)")
    parser.add_argument("path", nargs="?", default="CHANGELOG.md")
    parser.add_argument("--date", default=None, help="the release date (default: today)")
    args = parser.parse_args(argv)
    version = args.version.removeprefix("v")
    today = args.date or dt.date.today().isoformat()
    path = Path(args.path)
    try:
        new = release_changelog(path.read_text(encoding="utf-8"), version, today)
    except ChangelogError as exc:
        print(f"changelog_release: {exc}", file=sys.stderr)
        return 1
    path.write_text(new, encoding="utf-8")
    print(f"{path}: [{version}] - {today}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
