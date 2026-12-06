#!/usr/bin/env python3
"""The version gate: a pull request that changes what ships raises the version.

Every version that reaches ``main`` is a release (ADR 0021): on each push to
``main``, ``.github/workflows/release.yml`` publishes ``v<__version__>`` when it
has no GitHub release yet. The pull request is therefore where the number is
chosen, and this gate holds it to the rules of ADR 0021 §4, against the commit
the pull request merges into:

1. ``__version__`` in ``src/dismal/__init__.py`` is ``X.Y.Z`` and is not below
   the base's.
2. A change to what an install runs -- ``src/`` or ``pyproject.toml`` -- raises
   it. A change to anything else (docs, tests, scripts, workflows, the README,
   the changelog) passes with the version unchanged.
3. A change to the ``contract_version`` of a shipped contract schema
   (``src/dismal/**/schemas/*.schema.json``, ADR 0022 §9), or the removal of a
   shipped contract, raises the major version.

Every other choice of number is made in review. A base with no
``__version__ = "X.Y.Z"`` line (dismal before ADR 0021) counts as having no
version, so the first version passes rule 1.

In CI the base commit comes from the ``pull_request`` event
(``GITHUB_EVENT_PATH``); locally, pass it::

    python3 scripts/check_version.py --base origin/main

Standard library only, so it runs before anything is installed. The exit status
is 1 when the gate fails, with a message naming the rule and the fix.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

VERSION_FILE = "src/dismal/__init__.py"
VERSION_LINE = re.compile(r'^__version__ = "([^"]*)"$', re.MULTILINE)
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")

#: What an install of dismal runs: a change here is a release (ADR 0021 §2).
SHIPS_DIRS = ("src/",)
SHIPS_FILES = ("pyproject.toml",)

#: Where the shipped contract schemas live (ADR 0022 §9).
SCHEMA_GLOB = "src/dismal/*/schemas/*.schema.json"

Version = tuple[int, int, int]


def ships(path: str) -> bool:
    """Whether a change to ``path`` changes what an install of dismal runs."""
    if "/__pycache__/" in path or path.endswith(".pyc"):
        return False
    return path in SHIPS_FILES or path.startswith(SHIPS_DIRS)


def parse(version: str) -> Version:
    match = SEMVER.match(version)
    if not match:
        raise ValueError(f"{version!r} is not X.Y.Z")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def read_version(text: str | None) -> str | None:
    """The ``__version__`` literal in ``text``, or ``None`` when there is none."""
    if text is None:
        return None
    match = VERSION_LINE.search(text)
    return match.group(1) if match else None


def contract_of(schema_text: str) -> tuple[str, int] | None:
    """The ``(contract, contract_version)`` a contract schema fixes, or ``None``.

    A contract schema pins both with ``const`` (ADR 0022 §9)::

        "properties": {"contract": {"const": "dismal.fred.vintages"},
                       "contract_version": {"const": 1}, ...}
    """
    try:
        schema = json.loads(schema_text)
    except json.JSONDecodeError:
        return None
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict):
        return None
    name = (props.get("contract") or {}).get("const")
    version = (props.get("contract_version") or {}).get("const")
    if isinstance(name, str) and isinstance(version, int) and not isinstance(version, bool):
        return name, version
    return None


def contracts(schemas: Mapping[str, str]) -> dict[str, int]:
    """Contract name -> contract_version, from schema path -> schema text."""
    out: dict[str, int] = {}
    for text in schemas.values():
        found = contract_of(text)
        if found is not None:
            out[found[0]] = found[1]
    return out


def check(
    base_version: str | None,
    head_version: str | None,
    changed: Sequence[str],
    base_contracts: Mapping[str, int] | None = None,
    head_contracts: Mapping[str, int] | None = None,
) -> list[str]:
    """The gate as a pure function: one message per rule broken. Empty means pass."""
    if head_version is None or not SEMVER.match(head_version):
        return [
            f'rule 1: {VERSION_FILE} must carry exactly one line __version__ = "X.Y.Z"; '
            f"found {head_version!r}"
        ]
    if base_version is not None and not SEMVER.match(base_version):
        base_version = None
    head = parse(head_version)
    base = parse(base_version) if base_version is not None else None
    failures: list[str] = []
    if base is not None and head < base:
        failures.append(f"rule 1: the version went down, {base_version} -> {head_version}")
    rose = base is None or head > base
    shipped = sorted({p for p in changed if ships(p)})
    if shipped and not rose:
        shown = ", ".join(shipped[:5]) + (" ..." if len(shipped) > 5 else "")
        failures.append(
            f"rule 2: what ships changed ({shown}) and the version is still {head_version}. "
            "Run: make bump BUMP=patch|minor|major"
        )
    broken = []
    for name, was in sorted((base_contracts or {}).items()):
        now = (head_contracts or {}).get(name)
        if now != was:
            broken.append(f"{name} {was} -> {'removed' if now is None else now}")
    if broken and (base is None or head[0] <= base[0]):
        failures.append(
            "rule 3: a shipped contract changed its contract_version ("
            + "; ".join(broken)
            + f") and the major version did not rise ({base_version} -> {head_version}). "
            "Breaking a contract is a major release (ADR 0021 §4, ADR 0022 §9): "
            "run make bump BUMP=major"
        )
    return failures


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def git_show(ref: str, path: str) -> str | None:
    done = subprocess.run(
        ["git", "show", f"{ref}:{path}"], check=False, capture_output=True, text=True
    )
    return done.stdout if done.returncode == 0 else None


def base_from_event() -> str | None:
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path or not Path(path).exists():
        return None
    event = json.loads(Path(path).read_text(encoding="utf-8"))
    sha = event.get("pull_request", {}).get("base", {}).get("sha")
    return sha if isinstance(sha, str) else None


def schemas_at(ref: str) -> dict[str, str]:
    """Every contract schema at commit ``ref``, path -> text."""
    names = git("ls-tree", "-r", "--name-only", ref, "--", "src/dismal").split()
    pattern = re.compile(r"^src/dismal/[^/]+/schemas/[^/]+\.schema\.json$")
    out: dict[str, str] = {}
    for name in names:
        if pattern.match(name):
            text = git_show(ref, name)
            if text is not None:
                out[name] = text
    return out


def schemas_in_tree() -> dict[str, str]:
    return {
        path.as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(Path().glob(SCHEMA_GLOB))
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--base", help="the commit the pull request merges into (origin/main)")
    args = parser.parse_args(argv)
    base = args.base or base_from_event()
    if not base:
        print("check_version: no base commit; pass --base origin/main", file=sys.stderr)
        return 1
    merge_base = git("merge-base", base, "HEAD").strip()
    changed = set(git("diff", "--name-only", merge_base, "HEAD").split())
    changed |= set(git("diff", "--name-only", "HEAD").split())  # uncommitted, locally
    changed |= set(git("ls-files", "--others", "--exclude-standard").split())
    head_text = (
        Path(VERSION_FILE).read_text(encoding="utf-8") if Path(VERSION_FILE).exists() else None
    )
    base_version = read_version(git_show(merge_base, VERSION_FILE))
    head_version = read_version(head_text)
    failures = check(
        base_version,
        head_version,
        sorted(changed),
        contracts(schemas_at(merge_base)),
        contracts(schemas_in_tree()),
    )
    if failures:
        print("The version gate fails:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        return 1
    shipped = [p for p in changed if ships(p)]
    if base_version == head_version:
        print(f"version gate: nothing that ships changed; {head_version} stays.")
    else:
        print(
            f"version gate: {base_version or 'no version'} -> {head_version}; "
            f"{len(shipped)} shipped file(s) changed."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
