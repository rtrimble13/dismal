"""The version gate and the bump (ADR 0021 §3 and §4).

``scripts/check_version.py`` runs on every pull request (``.github/workflows/
version.yml``), because merging one publishes ``v<__version__>`` when it has no
release yet (``.github/workflows/release.yml``). These tests pin each rule:

- a change to what ships (``src/``, ``pyproject.toml``) needs a higher version;
- a docs-only change passes with the version unchanged;
- the version never goes down;
- a changed or removed contract's ``contract_version`` needs a major release;

and the bump (``scripts/bump_version.py``, ``scripts/changelog_release.py``):
it counts from main's version, refuses to run on main, and turns
``[Unreleased]`` into one dated section however often it runs.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def _load(name: str) -> ModuleType:
    """A standard-library script under scripts/, which CI runs before installing."""
    spec = importlib.util.spec_from_file_location(f"dismal_script_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gate = _load("check_version")
bump = _load("bump_version")
changelog = _load("changelog_release")


def _schema(name: str, version: int) -> str:
    return json.dumps(
        {
            "properties": {
                "contract": {"const": name},
                "contract_version": {"const": version},
            }
        }
    )


# -- what ships ----------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "src/dismal/fred/client.py",
        "src/dismal/fred/data/series_catalog.json",
        "src/dismal/fred/schemas/vintages.v1.schema.json",
        "pyproject.toml",
    ],
)
def test_src_and_pyproject_ship(path: str) -> None:
    assert gate.ships(path)


@pytest.mark.parametrize(
    "path",
    [
        "docs/releasing.md",
        "README.md",
        "CHANGELOG.md",
        "tests/fred/test_cli.py",
        "scripts/check_version.py",
        ".github/workflows/release.yml",
        "Makefile",
        "examples/fred/cli-recipes.sh",
        "src/dismal/__pycache__/x.cpython-312.pyc",
    ],
)
def test_everything_else_does_not_ship(path: str) -> None:
    assert not gate.ships(path)


# -- rule 1 and 2 ----------------------------------------------------------------


def test_a_docs_only_change_passes_without_a_bump() -> None:
    assert gate.check("0.1.0", "0.1.0", ["docs/releasing.md", "README.md", "tests/x.py"]) == []


def test_no_change_at_all_passes() -> None:
    assert gate.check("0.1.0", "0.1.0", []) == []


@pytest.mark.parametrize("path", ["src/dismal/fred/client.py", "pyproject.toml"])
def test_a_shipped_change_that_keeps_the_version_fails(path: str) -> None:
    failures = gate.check("0.1.0", "0.1.0", [path, "docs/x.md"])
    assert len(failures) == 1 and failures[0].startswith("rule 2")
    assert path in failures[0] and "make bump" in failures[0]


@pytest.mark.parametrize("head", ["0.1.1", "0.2.0", "1.0.0"])
def test_a_shipped_change_that_raises_the_version_passes(head: str) -> None:
    assert gate.check("0.1.0", head, ["src/dismal/fred/client.py"]) == []


def test_the_version_never_goes_down() -> None:
    failures = gate.check("0.2.0", "0.1.9", ["docs/x.md"])
    assert len(failures) == 1 and failures[0].startswith("rule 1")
    failures = gate.check("0.2.0", "0.1.9", ["src/dismal/core/cli.py"])
    assert [f[:6] for f in failures] == ["rule 1", "rule 2"]


@pytest.mark.parametrize("head", [None, "0.1", "v0.1.0", "0.1.0.dev4", "01.0.0", ""])
def test_the_version_must_be_three_numbers(head: str | None) -> None:
    failures = gate.check("0.1.0", head, [])
    assert len(failures) == 1 and failures[0].startswith("rule 1")


def test_the_first_version_passes_against_a_base_without_one() -> None:
    """dismal before ADR 0021 carried no __version__ literal."""
    assert gate.check(None, "0.1.0", ["src/dismal/__init__.py", "pyproject.toml"]) == []


def test_read_version_finds_only_the_literal_line() -> None:
    assert gate.read_version('x = 1\n__version__ = "0.1.0"\n') == "0.1.0"
    assert gate.read_version("from dismal._version import __version__\n") is None
    assert gate.read_version(None) is None


# -- rule 3: contracts -------------------------------------------------------------


def test_contract_of_reads_the_pinned_name_and_version() -> None:
    assert gate.contract_of(_schema("dismal.fred.vintages", 1)) == ("dismal.fred.vintages", 1)
    assert gate.contract_of("{}") is None
    assert gate.contract_of("not json") is None
    assert gate.contract_of(json.dumps({"properties": {"contract": {"const": "x"}}})) is None


def test_the_repository_schemas_are_read_as_contracts() -> None:
    """Every shipped schema pins its contract, or rule 3 would not see it."""
    for path in sorted(ROOT.glob(gate.SCHEMA_GLOB)):
        assert gate.contract_of(path.read_text(encoding="utf-8")) is not None, path


def test_an_unchanged_contract_needs_nothing() -> None:
    contracts = {"dismal.fred.vintages": 1}
    assert gate.check("0.2.0", "0.2.1", ["src/x.py"], contracts, contracts) == []


def test_a_new_contract_needs_no_major() -> None:
    head = {"dismal.fred.vintages": 1, "dismal.fred.series_release": 1}
    assert gate.check("0.2.0", "0.3.0", ["src/x"], {"dismal.fred.vintages": 1}, head) == []


@pytest.mark.parametrize("head_version", ["0.2.1", "0.3.0"])
def test_a_changed_contract_version_without_a_major_fails(head_version: str) -> None:
    failures = gate.check(
        "0.2.0",
        head_version,
        ["src/dismal/fred/schemas/vintages.v2.schema.json"],
        {"dismal.fred.vintages": 1},
        {"dismal.fred.vintages": 2},
    )
    assert len(failures) == 1 and failures[0].startswith("rule 3")
    assert "dismal.fred.vintages 1 -> 2" in failures[0]


def test_a_changed_contract_version_with_a_major_passes() -> None:
    assert (
        gate.check(
            "0.2.0",
            "1.0.0",
            ["src/dismal/fred/schemas/vintages.v2.schema.json"],
            {"dismal.fred.vintages": 1},
            {"dismal.fred.vintages": 2},
        )
        == []
    )


def test_a_removed_contract_without_a_major_fails() -> None:
    failures = gate.check("1.2.0", "1.3.0", ["src/x"], {"dismal.fred.vintages": 1}, {})
    assert len(failures) == 1 and "dismal.fred.vintages 1 -> removed" in failures[0]


# -- the gate end to end, in a scratch repository ------------------------------------


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    done = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, check=True
    )
    return done.stdout


def _write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _run_gate(repo: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_EVENT_PATH"}
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "check_version.py"), "--base", "main"],
        check=False,
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    _write(tmp_path, "src/dismal/__init__.py", '__version__ = "0.2.0"\n')
    _write(tmp_path, "src/dismal/fred/schemas/vintages.v1.schema.json", _schema("v", 1))
    _write(tmp_path, "docs/x.md", "one\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "checkout", "-q", "-b", "feature")
    return tmp_path


def test_the_gate_passes_a_docs_only_branch(repo: Path) -> None:
    _write(repo, "docs/x.md", "two\n")
    _git(repo, "commit", "-qam", "docs")
    done = _run_gate(repo)
    assert done.returncode == 0, done.stderr
    assert "0.2.0 stays" in done.stdout


def test_the_gate_fails_a_source_change_without_a_bump(repo: Path) -> None:
    _write(repo, "src/dismal/core.py", "x = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "code")
    done = _run_gate(repo)
    assert done.returncode == 1 and "rule 2" in done.stderr


def test_the_gate_sees_uncommitted_work(repo: Path) -> None:
    _write(repo, "pyproject.toml", "[project]\n")
    done = _run_gate(repo)
    assert done.returncode == 1 and "pyproject.toml" in done.stderr


def test_the_gate_passes_a_bumped_source_change(repo: Path) -> None:
    _write(repo, "src/dismal/core.py", "x = 1\n")
    _write(repo, "src/dismal/__init__.py", '__version__ = "0.3.0"\n')
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "code")
    done = _run_gate(repo)
    assert done.returncode == 0, done.stderr
    assert "0.2.0 -> 0.3.0" in done.stdout


def test_the_gate_reads_contract_versions_at_both_ends(repo: Path) -> None:
    _git(repo, "rm", "-q", "src/dismal/fred/schemas/vintages.v1.schema.json")
    _write(repo, "src/dismal/fred/schemas/vintages.v2.schema.json", _schema("v", 2))
    _write(repo, "src/dismal/__init__.py", '__version__ = "0.3.0"\n')
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "break")
    done = _run_gate(repo)
    assert done.returncode == 1 and "rule 3" in done.stderr and "v 1 -> 2" in done.stderr
    _write(repo, "src/dismal/__init__.py", '__version__ = "1.0.0"\n')
    assert _run_gate(repo).returncode == 0


def test_the_gate_takes_its_base_from_the_pull_request_event(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _git(repo, "rev-parse", "main").strip()
    event = tmp_path_factory.mktemp("event") / "event.json"
    event.write_text(json.dumps({"pull_request": {"base": {"sha": base}}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    assert gate.base_from_event() == base
    monkeypatch.delenv("GITHUB_EVENT_PATH")
    assert gate.base_from_event() is None


# -- the bump ---------------------------------------------------------------------


def test_the_bump_counts_from_main() -> None:
    assert bump.bumped("0.1.0", "patch") == "0.1.1"
    assert bump.bumped("0.1.4", "minor") == "0.2.0"
    assert bump.bumped("0.9.4", "major") == "1.0.0"
    assert bump.bumped("0.1.0", "0.1.5") == "0.1.5"


def test_the_first_version_is_named_explicitly() -> None:
    assert bump.bumped(None, "0.1.0") == "0.1.0"
    with pytest.raises(bump.BumpError, match="explicitly"):
        bump.bumped(None, "minor")


@pytest.mark.parametrize("how", ["0.1.0", "0.0.9", "huge", "1.0"])
def test_the_bump_refuses_what_does_not_rise_or_parse(how: str) -> None:
    with pytest.raises(bump.BumpError):
        bump.bumped("0.1.0", how)


def test_the_bump_refuses_to_run_on_main() -> None:
    with pytest.raises(bump.BumpError, match="main"):
        bump.refuse_on_main("main")
    bump.refuse_on_main("claude/some-branch")
    bump.refuse_on_main("HEAD")


def test_the_bump_rewrites_the_one_version_line() -> None:
    text = '"""Doc."""\n\n__version__ = "0.1.0"\n\nX = 1\n'
    assert bump.set_version(text, "0.2.0") == '"""Doc."""\n\n__version__ = "0.2.0"\n\nX = 1\n'
    with pytest.raises(bump.BumpError):
        bump.set_version("X = 1\n", "0.2.0")


BEFORE = """# Changelog

Preamble.

## [Unreleased]

### Added

- New thing.

## [0.1.0] - 2026-12-06

- Old thing.
"""


def test_the_bump_dates_the_unreleased_section() -> None:
    after = changelog.release_changelog(BEFORE, "0.2.0", "2026-12-07")
    assert after == (
        "# Changelog\n\nPreamble.\n\n## [Unreleased]\n\n## [0.2.0] - 2026-12-07\n\n"
        "### Added\n\n- New thing.\n\n## [0.1.0] - 2026-12-06\n\n- Old thing.\n"
    )


def test_bumping_twice_leaves_one_section() -> None:
    once = changelog.release_changelog(BEFORE, "0.2.0", "2026-12-07")
    more = once.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Fixed\n\n- Later fix.\n", 1)
    twice = changelog.release_changelog(more, "0.2.0", "2026-12-08")
    assert twice.count("## [0.2.0]") == 1 and "## [0.2.0] - 2026-12-08" in twice
    assert twice.count("- New thing.") == 1 and "- Later fix." in twice
    assert changelog.release_changelog(twice, "0.2.0", "2026-12-08") == twice


@pytest.mark.parametrize(
    "text", ["# Changelog\n", "## [0.1.0] - 2026-12-06\n", "## [Unreleased]\n\n## [0.1.0]\n"]
)
def test_the_bump_needs_unreleased_text(text: str) -> None:
    with pytest.raises(changelog.ChangelogError):
        changelog.release_changelog(text, "0.2.0", "2026-12-07")


def test_the_release_notes_are_the_version_section(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    section = _load("changelog_section")
    path = tmp_path / "CHANGELOG.md"
    path.write_text(changelog.release_changelog(BEFORE, "0.2.0", "2026-12-07"), encoding="utf-8")
    assert section.main(["0.2.0", str(path)]) == 0
    assert capsys.readouterr().out == "### Added\n\n- New thing.\n"
    with pytest.raises(SystemExit):
        section.main(["0.3.0", str(path)])


def test_this_repository_has_a_section_for_its_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The release workflow publishes nothing without it."""
    import dismal

    section = _load("changelog_section")
    assert section.main([dismal.__version__, str(ROOT / "CHANGELOG.md")]) == 0
    assert capsys.readouterr().out.strip()
