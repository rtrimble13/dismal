#!/usr/bin/env python3
"""Set the version this branch releases (``make bump``), counting from ``main``'s.

Every version that reaches ``main`` is a release (ADR 0021): merging the pull
request publishes it. This script chooses nothing on its own and never commits,
tags or pushes.

    python3 scripts/bump_version.py                  this branch's version and main's
    python3 scripts/bump_version.py patch            main's X.Y.Z -> X.Y.(Z+1)
    python3 scripts/bump_version.py minor|major      likewise
    python3 scripts/bump_version.py 0.1.0            an explicit version
    python3 scripts/bump_version.py minor --dry-run  say what would change

The bump counts from the version on ``origin/main``, so running it twice on one
branch gives the same number. It rewrites the one line that carries the number
(``src/dismal/__init__.py``) and turns CHANGELOG.md's ``[Unreleased]`` section
into the release's dated section (``scripts/changelog_release.py``). It refuses
to run on ``main``. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
VERSION_PATH = "src/dismal/__init__.py"
VERSION_FILE = ROOT / VERSION_PATH
CHANGELOG = ROOT / "CHANGELOG.md"
MAIN_REF = "origin/main"
VERSION_LINE = re.compile(r'^__version__ = "([^"]*)"$', re.MULTILINE)
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
PARTS = ("patch", "minor", "major")


class BumpError(ValueError):
    """The bump cannot be made as asked."""


def _changelog_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "dismal_changelog_release", Path(__file__).resolve().parent / "changelog_release.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(*args: str) -> str | None:
    done = subprocess.run(
        ["git", "-C", str(ROOT), *args], check=False, capture_output=True, text=True
    )
    return done.stdout.strip() if done.returncode == 0 else None


def read_version(text: str | None) -> str | None:
    match = VERSION_LINE.search(text) if text else None
    return match.group(1) if match else None


def bumped(base: str | None, how: str) -> str:
    """The version ``how`` (patch, minor, major or X.Y.Z) gives, counting from ``base``."""
    if SEMVER.match(how):
        new = how
    elif how in PARTS:
        if base is None or not SEMVER.match(base):
            raise BumpError(
                f"{MAIN_REF} has no X.Y.Z version to count from; name the version "
                "explicitly, e.g. make bump BUMP=0.1.0"
            )
        major, minor, patch = (int(p) for p in base.split("."))
        new = {
            "major": f"{major + 1}.0.0",
            "minor": f"{major}.{minor + 1}.0",
            "patch": f"{major}.{minor}.{patch + 1}",
        }[how]
    else:
        raise BumpError(f"{how!r} is not patch, minor, major or X.Y.Z")
    rises = base is None or not SEMVER.match(base)
    if not rises and tuple(map(int, new.split("."))) <= tuple(map(int, str(base).split("."))):
        raise BumpError(f"{new} does not rise above {MAIN_REF}'s {base}")
    return new


def refuse_on_main(branch: str | None) -> None:
    """The bump belongs to a pull request's branch, never to ``main`` itself."""
    if branch == "main":
        raise BumpError("refusing to bump on main: bump on the pull request's branch")


def set_version(text: str, version: str) -> str:
    if len(VERSION_LINE.findall(text)) != 1:
        raise BumpError(f'{VERSION_PATH} must carry exactly one line __version__ = "X.Y.Z"')
    return VERSION_LINE.sub(f'__version__ = "{version}"', text, count=1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("how", nargs="?", help="patch, minor, major or X.Y.Z")
    parser.add_argument("--dry-run", action="store_true", help="change nothing")
    args = parser.parse_args(argv)
    here = read_version(VERSION_FILE.read_text(encoding="utf-8"))
    main_version = read_version(git("show", f"{MAIN_REF}:{VERSION_PATH}"))
    if args.how is None:
        print(f"this branch : {here}")
        print(f"{MAIN_REF} : {main_version or 'no version (before ADR 0021)'}")
        return 0
    changelog = _changelog_module()
    try:
        refuse_on_main(git("rev-parse", "--abbrev-ref", "HEAD"))
        new = bumped(main_version, args.how)
        source = set_version(VERSION_FILE.read_text(encoding="utf-8"), new)
        text = changelog.release_changelog(
            CHANGELOG.read_text(encoding="utf-8"), new, dt.date.today().isoformat()
        )
    except (BumpError, changelog.ChangelogError) as exc:
        print(f"bump: {exc}", file=sys.stderr)
        return 1
    print(f"{main_version or 'no version'} -> {new}")
    if args.dry_run:
        print("dry run: nothing written")
        return 0
    VERSION_FILE.write_text(source, encoding="utf-8")
    CHANGELOG.write_text(text, encoding="utf-8")
    print(f"wrote {VERSION_PATH} and CHANGELOG.md; commit them with the change")
    return 0


if __name__ == "__main__":
    sys.exit(main())
