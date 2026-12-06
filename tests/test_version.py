"""One version, written once (ADR 0021 §1).

``__version__`` in ``src/dismal/__init__.py`` is the only place the number is
written; ``pyproject.toml`` reads it with hatch's ``path`` source, and every
``version`` command reports it. Each link is asserted here, so a second literal
or a return of the git-tag machinery (ADR 0006, superseded) fails rather than
drifts. The release workflow runs these tests against the installed wheel.
"""

from __future__ import annotations

import ast
import importlib.metadata
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

import dismal
from dismal.cli import app

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "src" / "dismal" / "__init__.py"
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")

runner = CliRunner()


def test_the_version_is_three_numbers() -> None:
    assert SEMVER.match(dismal.__version__), dismal.__version__


def test_the_source_file_carries_one_plain_literal() -> None:
    """hatch reads the line with a pattern: an annotation, a call or an import would hide it."""
    tree = ast.parse(VERSION_FILE.read_text(encoding="utf-8"))
    assigned = [
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets)
    ]
    assert len(assigned) == 1
    assert isinstance(assigned[0], ast.Constant) and assigned[0].value == dismal.__version__


def test_the_number_is_written_in_exactly_one_place() -> None:
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / "src").rglob("*.py"))
        if re.search(r"""^__version__\s*(:[^=]*)?=\s*["']""", path.read_text("utf-8"), re.M)
    ]
    assert offenders == ["src/dismal/__init__.py"]
    assert not (ROOT / "src" / "dismal" / "_version.py").exists()


def test_pyproject_reads_the_constant() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dynamic = ["version"]' in text
    assert re.search(r"^version\s*=", text, re.MULTILINE) is None, "a static version"
    assert '[tool.hatch.version]\npath = "src/dismal/__init__.py"\n' in text
    assert 'requires = ["hatchling>=1.25"]' in text
    assert "hatch-vcs" not in text and "hooks.vcs" not in text


def test_the_distribution_metadata_matches_the_source() -> None:
    """What pip recorded at install time. Run `make install` after a bump if this fails."""
    try:
        installed = importlib.metadata.version("dismal")
    except importlib.metadata.PackageNotFoundError:  # pragma: no cover - not installed
        pytest.skip("dismal is not installed")
    assert installed == dismal.__version__


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--version"], f"dismal {dismal.__version__}"),
        (["version", "--short"], dismal.__version__),
        (["bls", "version", "--short"], dismal.__version__),
        (["bea", "version", "--short"], dismal.__version__),
        (["fred", "version", "--short"], dismal.__version__),
    ],
)
def test_every_version_command_reports_the_constant(args: list[str], expected: str) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == expected
