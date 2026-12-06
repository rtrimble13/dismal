"""Contract tests on synthetic recorded responses (ADR 0022 §10, issue #9).

Each fixture under ``fixtures/contracts/`` is a list of FRED-shaped exchanges
written by hand, with invented ids and values, replayed in order through
:class:`~tests.fred.conftest.ReplayFRED`. Running the fixture's command must
send exactly the recorded requests, exit with the recorded status, and (when it
succeeds) emit bytes equal to the committed file under ``expected/``. Every
contract document validates against the schema the package ships, and the same
fixture gives the same bytes twice. No response fetched from FRED is committed.

To add or update a fixture, see docs/development.md ("Contract fixtures"); to
rewrite the expected files after a deliberate change, run
``DISMAL_REGENERATE_CONTRACTS=1 uv run pytest tests/fred/test_contracts.py`` and
review the diff.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from typer.testing import CliRunner

import dismal
from dismal.fred import contracts
from dismal.fred.catalog import series_catalog
from dismal.fred.cli import app
from dismal.fred.cli._common import State
from dismal.fred.client import FREDClient, check_output_type
from dismal.fred.errors import FREDMalformedResponseError
from dismal.fred.models import VintageRow
from tests.fred.conftest import CONTRACT_FIXTURES, VALID_KEY, ReplayFRED

runner = CliRunner()
EXPECTED = CONTRACT_FIXTURES / "expected"
TESTS = Path(__file__).resolve().parent.parent
VERSION_TOKEN = "@DISMAL_VERSION@"
REGENERATE = os.environ.get("DISMAL_REGENERATE_CONTRACTS") == "1"

FIXTURES = sorted(p.stem for p in CONTRACT_FIXTURES.glob("*.json"))


def load(name: str) -> dict[str, Any]:
    fixture: dict[str, Any] = json.loads((CONTRACT_FIXTURES / f"{name}.json").read_text("utf-8"))
    return fixture


def expected_path(name: str, args: list[str]) -> Path:
    fmt = args[args.index("--format") + 1]
    return EXPECTED / f"{name}.{fmt}"


@pytest.fixture
def keyed(monkeypatch: pytest.MonkeyPatch, cache_dir: Path) -> None:
    monkeypatch.setenv("FRED_API_KEY", VALID_KEY)


def replay(name: str, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Any, ReplayFRED]:
    fixture = load(name)
    if "chunk_size" in fixture:
        monkeypatch.setattr(contracts, "VINTAGE_CHUNK_SIZE", fixture["chunk_size"])
    if "calendar_filtered_by" in fixture:
        monkeypatch.setattr(contracts, "CALENDAR_FILTERED_BY", fixture["calendar_filtered_by"])
    if "coverage_is_fatal" in fixture:
        monkeypatch.setattr(contracts, "VINTAGE_COVERAGE_IS_FATAL", fixture["coverage_is_fatal"])
    fake = ReplayFRED(fixture["exchanges"])
    result = runner.invoke(
        app, fixture["args"], obj=State(transport=fake.transport), catch_exceptions=False
    )
    return fixture, result, fake


def normalised(stdout: bytes) -> bytes:
    """The version is the release's, not the fixture's: compare it as a token."""
    return stdout.replace(
        f'"dismal_version": "{dismal.__version__}"'.encode(),
        f'"dismal_version": "{VERSION_TOKEN}"'.encode(),
    )


def validate(document: dict[str, Any]) -> None:
    schema = contracts.load_schema(document["contract"])
    jsonschema.Draft202012Validator(schema).validate(document)


# -- every fixture -----------------------------------------------------------------------


@pytest.mark.parametrize("name", FIXTURES)
def test_fixture_replays_to_its_expected_output(
    name: str, keyed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture, result, fake = replay(name, monkeypatch)
    fake.assert_complete()
    assert result.exit_code == fixture["exit_code"], result.stderr
    for said in fixture.get("stderr", []):
        assert said in result.stderr, (said, result.stderr)
    path = expected_path(name, fixture["args"])
    if fixture["exit_code"] != 0:
        assert result.stdout_bytes == b"", "a failed command writes nothing to stdout"
        assert not path.exists(), f"{path.name} belongs to no successful fixture"
        return
    got = normalised(result.stdout_bytes)
    if REGENERATE:
        path.write_bytes(got)
    assert path.exists(), f"no expected file {path}; regenerate and review it"
    assert got == path.read_bytes()
    if path.suffix == ".json":
        document = json.loads(result.stdout_bytes)
        if "contract" in document:
            validate(document)
            assert document["dismal_version"] == dismal.__version__


@pytest.mark.parametrize("name", FIXTURES)
def test_the_same_fixture_gives_the_same_bytes(
    name: str, keyed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, first, _ = replay(name, monkeypatch)
    _, second, _ = replay(name, monkeypatch)
    assert first.stdout_bytes == second.stdout_bytes
    assert first.exit_code == second.exit_code


def test_every_expected_file_belongs_to_a_fixture() -> None:
    stems = {p.name.split(".")[0] for p in EXPECTED.iterdir()}
    assert stems <= set(FIXTURES), stems - set(FIXTURES)


@pytest.mark.parametrize("name", FIXTURES)
def test_fixtures_say_they_are_synthetic_and_use_invented_ids(name: str) -> None:
    fixture = load(name)
    assert "invented, not FRED data" in fixture["comment"]
    text = json.dumps(fixture)
    for sid in re.findall(r'"(?:series_id|id)": "([A-Z0-9_]+)"', text):
        assert sid.startswith("TEST"), sid
    for rid in re.findall(r'"(?:release_id|id)": "?([0-9]+)"?', text):
        assert int(rid) >= 9000, f"release ids in fixtures are invented (9000 and up): {rid}"
    assert "example.invalid" in text or '"link":' not in text


# -- the documents, as the ADR states them ---------------------------------------------------


def expected_document(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((EXPECTED / f"{name}.json").read_text("utf-8"))
    return document


def test_values_are_freds_text_and_dot_stays_dot() -> None:
    document = expected_document("vintages_monthly_revisions")
    values = [row["value"] for row in document["observations"]]
    assert all(isinstance(v, str) for v in values)
    assert "." in values and "100.0" in values  # not 100, not null
    raw = (EXPECTED / "vintages_monthly_revisions.json").read_text("utf-8")
    assert '"value": "."' in raw and '"value": null' not in raw


def test_rows_are_sorted_and_open_periods_end_in_9999() -> None:
    rows = expected_document("vintages_monthly_revisions")["observations"]
    keys = [(r["date"], r["realtime_start"]) for r in rows]
    assert keys == sorted(keys)
    assert [r["realtime_end"] for r in rows].count("9999-12-31") == 3


def test_the_document_holds_no_wall_clock_time_or_key() -> None:
    for path in EXPECTED.glob("*.json"):
        text = path.read_text("utf-8")
        assert VALID_KEY not in text and "api_key" not in text, path.name
    today = dt.date.today().isoformat()
    for name in ("vintages_monthly_revisions", "series_release_one", "release_calendar_window"):
        assert today not in (EXPECTED / f"{name}.json").read_text("utf-8")


def test_chunked_and_unchunked_documents_agree() -> None:
    """Exit check 4 of EI-1: chunking changes how rows are fetched, never which rows."""
    chunked = expected_document("vintages_daily_chunked")
    whole = expected_document("vintages_daily_unchunked")
    for key in ("series_id", "request", "vintage_dates", "messages", "observations"):
        assert chunked[key] == whole[key], key
    assert len(chunked["chunks"]) == 3 and len(whole["chunks"]) == 1
    assert [c["joined_rows"] for c in chunked["chunks"]] == [0, 1, 4]
    assert [c["requests"] for c in chunked["chunks"]] == [1, 1, 2]
    assert [c["vintage_dates"] for c in chunked["chunks"]] == [2, 2, 1]
    # the revision made exactly on a boundary stays two periods
    on_boundary = [r for r in chunked["observations"] if r["date"] == "2021-01-05"]
    assert [(r["realtime_start"], r["realtime_end"], r["value"]) for r in on_boundary] == [
        ("2021-01-06", "2021-01-06", "1.15"),
        ("2021-01-07", "9999-12-31", "1.16"),
    ]


def test_a_clipped_window_is_named_in_the_document() -> None:
    document = expected_document("vintages_clipped_window")
    assert document["request"]["realtime_start"] == "2020-02-20"
    assert document["request"]["realtime_end"] == "2020-03-31"
    assert document["request"]["observation_start"] == "2020-01-01"
    assert document["request"]["observation_end"] == "2020-02-29"
    assert document["observations"][0]["realtime_start"] == "2020-02-20"


def test_a_silent_truncation_is_listed_when_coverage_is_not_fatal() -> None:
    document = expected_document("vintages_truncated_silently")
    assert document["messages"] == ["vintage date 2020-04-03 starts no row"]


def test_a_silent_truncation_stops_the_command_by_default(keyed: None) -> None:
    """Issue #4 measured the coverage rule, so a gap is fatal by default (ADR 0022 §5)."""
    assert contracts.VINTAGE_COVERAGE_IS_FATAL is True
    fixture = load("vintages_truncated_silently")
    fake = ReplayFRED(fixture["exchanges"])
    result = runner.invoke(app, fixture["args"], obj=State(transport=fake.transport))
    fake.assert_complete()
    assert result.exit_code == 3, result.stderr
    assert "2020-04-03 start no row" in result.stderr and result.stdout_bytes == b""


def test_an_unknown_calendar_mode_is_refused() -> None:
    client = FREDClient(VALID_KEY, transport=ReplayFRED([]).transport)
    with pytest.raises(ValueError, match="filtered_by must be"):
        contracts.release_calendar_document(
            client,
            9001,
            start=dt.date(2026, 1, 1),
            end=dt.date(2026, 3, 31),
            filtered_by="both",  # type: ignore[arg-type]
        )


def test_the_release_calendar_records_its_choices() -> None:
    document = expected_document("release_calendar_window")
    assert document["request"]["include_release_dates_with_no_data"] is True
    assert document["filtered_by"] == "fred" and document["messages"] == []
    by_dismal = expected_document("release_calendar_filtered_by_dismal")
    assert by_dismal["filtered_by"] == "dismal"
    assert [d["date"] for d in by_dismal["release_dates"]] == [
        "2026-01-09",
        "2026-02-06",
        "2026-03-06",
    ]


def test_every_release_row_is_kept() -> None:
    releases = expected_document("series_release_moved")["releases"]
    assert [r["id"] for r in releases] == [9002, 9003]
    assert releases[1]["link"] is None  # FRED sent none; never an invented ""


def test_the_raw_shape_fafnir_parses_is_frozen() -> None:
    """fafnir's rate loader reads `dismal fred data --raw` (its src/fafnir/sources/fred.py)."""
    raw = json.loads((EXPECTED / "data_raw_shape.json").read_text("utf-8"))
    assert list(raw) == ["params", "messages", "series"]
    series = raw["series"][0]
    assert list(series) == ["series_id", "info", "count", "observations"]
    assert list(series["observations"][0]) == ["realtime_start", "realtime_end", "date", "value"]
    assert [o["value"] for o in series["observations"]] == ["1.88", ".", "1.81"]
    assert {"title", "units", "frequency", "observation_start", "observation_end"} <= set(
        series["info"]
    )


# -- the schemas ------------------------------------------------------------------------------


@pytest.mark.parametrize("contract", sorted(contracts.CONTRACT_VERSIONS))
def test_each_schema_is_valid_and_pins_its_contract(contract: str) -> None:
    schema = contracts.load_schema(contract)
    jsonschema.Draft202012Validator.check_schema(schema)
    props = schema["properties"]
    assert props["contract"]["const"] == contract
    assert props["contract_version"]["const"] == contracts.CONTRACT_VERSIONS[contract]
    assert contracts.schema_path(contract).name.endswith(
        f".v{contracts.CONTRACT_VERSIONS[contract]}.schema.json"
    )


@pytest.mark.parametrize(
    ("mutate", "where"),
    [
        (lambda d: d["observations"][0].update(value=100.0), "value"),
        (lambda d: d["observations"][0].update(value=None), "value"),
        (lambda d: d["observations"][0].pop("realtime_end"), "realtime_end"),
        (lambda d: d.update(contract_version=2), "contract_version"),
        (lambda d: d["request"].update(output_type=2), "output_type"),
        (lambda d: d.pop("chunks"), "chunks"),
    ],
)
def test_the_vintages_schema_refuses_what_the_contract_forbids(mutate: Any, where: str) -> None:
    document = expected_document("vintages_monthly_revisions")
    document["dismal_version"] = dismal.__version__
    validate(document)
    mutate(document)
    with pytest.raises(jsonschema.ValidationError):
        validate(document)


# -- the library's refusals and the join rule ---------------------------------------------------


@pytest.mark.parametrize("output_type", [2, 3, 4, 0, 5, True])
def test_other_output_types_are_refused_naming_the_adr(output_type: int) -> None:
    with pytest.raises(ValueError, match="0022"):
        check_output_type(output_type)
    client = FREDClient("test-key")
    with pytest.raises(ValueError, match="output_type"):
        client.observations("TESTM1", output_type=output_type)
    client.close()


def test_output_type_one_and_none_are_accepted() -> None:
    check_output_type(None)
    check_output_type(1)


def _row(date: str, start: str, end: str, value: str) -> VintageRow:
    return VintageRow.from_api(
        {"date": date, "realtime_start": start, "realtime_end": end, "value": value}
    )


def _d(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def test_chunk_windows_follow_the_rule() -> None:
    dates = [_d(x) for x in ("2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07")]
    lo, hi = contracts.REALTIME_MIN, contracts.REALTIME_MAX
    assert contracts.chunk_windows(dates, lo, hi, 4) == [contracts.Chunk(lo, hi, 4)]
    assert contracts.chunk_windows(dates, lo, hi, 3) == [
        contracts.Chunk(lo, _d("2020-01-06"), 3),
        contracts.Chunk(_d("2020-01-07"), hi, 1),
    ]
    assert contracts.chunk_windows([], lo, hi, 1) == [contracts.Chunk(lo, hi, 0)]
    with pytest.raises(ValueError):
        contracts.chunk_windows(dates, lo, hi, 0)


def test_joins_happen_only_at_dismals_boundaries() -> None:
    chunks = contracts.chunk_windows(
        [_d("2020-01-02"), _d("2020-01-03")], _d("2020-01-02"), _d("2020-01-04"), 1
    )
    rows, joined = contracts.join_chunks(
        "TESTX",
        chunks,
        [
            [_row("2019-12-31", "2020-01-02", "2020-01-02", "1")],
            [_row("2019-12-31", "2020-01-03", "2020-01-04", "1")],
        ],
    )
    assert [(r.realtime_start, r.realtime_end) for r in rows] == [
        (_d("2020-01-02"), _d("2020-01-04"))
    ]
    assert joined == [0, 1]
    # at the caller's window edge (the first row starts on it), nothing is joined
    alone, joined = contracts.join_chunks(
        "TESTX", chunks[:1], [[_row("2019-12-31", "2020-01-02", "2020-01-02", "1")]]
    )
    assert len(alone) == 1 and joined == [0]


def test_overlapping_periods_are_refused() -> None:
    chunks = [contracts.Chunk(contracts.REALTIME_MIN, contracts.REALTIME_MAX, 2)]
    with pytest.raises(FREDMalformedResponseError, match="overlap"):
        contracts.join_chunks(
            "TESTX",
            chunks,
            [
                [
                    _row("2020-01-01", "2020-02-01", "2020-03-01", "1"),
                    _row("2020-01-01", "2020-03-01", "9999-12-31", "2"),
                ]
            ],
        )


@pytest.mark.parametrize(
    ("raw", "said"),
    [
        ({"realtime_start": "2020-01-01", "realtime_end": "2020-01-01", "value": "1"}, "date"),
        ({"date": "2020-01-01", "realtime_end": "2020-01-01", "value": "1"}, "realtime_start"),
        (
            {"date": "2020-1-1", "realtime_start": "2020-01-01", "realtime_end": "2020-01-01"},
            "date",
        ),
        (
            {"date": "2020-01-01", "realtime_start": "2020-01-01", "realtime_end": "2020-01-01"},
            "no 'value'",
        ),
        (
            {
                "date": "2020-01-01",
                "realtime_start": "2020-01-01",
                "realtime_end": "2020-01-01",
                "value": 1.5,
            },
            "not FRED's text",
        ),
        (
            {
                "date": "2020-01-01",
                "realtime_start": "2020-01-01",
                "realtime_end": "2020-01-01",
                "value": "1,234",
            },
            "neither a decimal",
        ),
        (
            {
                "date": "2020-01-01",
                "realtime_start": "2020-02-01",
                "realtime_end": "2020-01-01",
                "value": "1",
            },
            "precedes",
        ),
    ],
)
def test_vintage_rows_are_parsed_strictly(raw: dict[str, Any], said: str) -> None:
    from dismal.fred.models import MalformedRowError

    with pytest.raises(MalformedRowError, match=said):
        VintageRow.from_api(raw)


# -- the CLI's refusals (exit 2) ------------------------------------------------------------------


REFUSED = [
    ["data", "TESTM1", "TESTM2", "--vintages", "all"],
    ["data", "TESTM1", "--vintages", "all", "--as-of", "2020-01-01"],
    ["data", "TESTM1", "--vintages", "all", "--latest"],
    ["data", "TESTM1", "--vintages", "all", "--years", "2"],
    ["data", "TESTM1", "--vintages", "all", "--units", "pc1"],
    ["data", "TESTM1", "--vintages", "all", "--frequency", "q"],
    ["data", "TESTM1", "--vintages", "all", "--frequency", "q", "--aggregation", "avg"],
    ["data", "TESTM1", "--vintages", "all", "--layout", "wide"],
    ["data", "TESTM1", "--vintages", "all", "--raw"],
    ["data", "TESTM1", "--vintages", "all", "--meta"],
    ["data", "TESTM1", "--vintages", "some"],
    ["data", "TESTM1", "--vintages", "all", "--realtime-start", "2020-01-01"],
    ["data", "TESTM1", "--realtime-end", "2020-01-01"],
    ["data", "TESTM1", "--realtime-start", "2020-03-01", "--realtime-end", "2020-02-01"],
    ["data", "TESTM1", "--realtime-start", "2020-03"],
    ["data", "TESTM1", "--realtime-start", "2020-01-01", "--start", "2021", "--end", "2020"],
    ["data", "TESTM1", "--vintages", "all", "--format", "json", "--descending"],
    ["data", "TESTM1", "--vintages", "all", "--format", "json", "--columns", "date"],
    ["releases", "calendar", "9001", "--format", "json"],
    ["releases", "calendar", "9001", "--start", "2026-01-01", "--format", "json"],
    ["releases", "calendar", "9001", "--end", "2026-01-01", "--format", "json"],
    ["releases", "calendar", "9001", "--start", "2026-02-01", "--end", "2026-01-01"],
    ["releases", "calendar", "0", "--start", "2026-01-01", "--end", "2026-02-01"],
    [
        "series",
        "release",
        "TESTM1",
        "--realtime-start",
        "2020-02-01",
        "--realtime-end",
        "2020-01-01",
    ],
    ["series", "release", "TESTM1", "--format", "json", "--columns", "id"],
]


@pytest.mark.parametrize("args", REFUSED, ids=[" ".join(a) for a in REFUSED])
def test_usage_errors_exit_2_before_any_request(args: list[str], keyed: None) -> None:
    fake = ReplayFRED([])
    result = runner.invoke(app, args, obj=State(transport=fake.transport))
    assert result.exit_code == 2, (result.exit_code, result.output)
    assert fake.served == 0 and not fake.mismatches


def test_units_lin_is_accepted_in_the_vintage_mode(
    keyed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = load("vintages_monthly_revisions")
    fake = ReplayFRED(fixture["exchanges"])
    result = runner.invoke(
        app,
        [*fixture["args"], "--units", "lin"],
        obj=State(transport=fake.transport),
        catch_exceptions=False,
    )
    assert result.exit_code == 0, result.stderr
    fake.assert_complete()


# -- the guard against committing vendor data ---------------------------------------------------

#: A literal observation: a date and a numeric value in one row.
_OBSERVATION = re.compile(
    r"""["']date["']\s*:\s*["']\d{4}-\d{2}-\d{2}["'][^{}\n]*?["']value["']\s*:\s*["']?-?\d"""
    r"""|["']value["']\s*:\s*["']?-?\d[^{}\n]*?["']date["']\s*:\s*["']\d{4}-\d{2}-\d{2}["']"""
)
_TEXT_SUFFIXES = {".py", ".json", ".csv", ".txt", ".md", ".jsonl"}


def real_fred_ids() -> set[str]:
    return {entry.series_id for entry in series_catalog()}


def files_with_vendor_data(root: Path, known: set[str]) -> list[str]:
    """Files under ``root`` that hold a known real FRED id and a literal observation value."""
    offenders = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in _TEXT_SUFFIXES or "__pycache__" in path.parts:
            continue
        text = path.read_text("utf-8")
        if not _OBSERVATION.search(text):
            continue
        tokens = set(re.findall(r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9_]{2,}(?![A-Za-z0-9_])", text))
        real = sorted(tokens & known)
        if real:
            offenders.append(f"{path.relative_to(root)}: {', '.join(real[:5])}")
    return offenders


def test_no_test_file_holds_a_real_fred_id_with_an_observation_value() -> None:
    """FRED's terms govern its data: fixtures use invented ids and values (EI-R10)."""
    assert files_with_vendor_data(TESTS, real_fred_ids()) == []


def test_the_guard_catches_a_real_id_beside_a_value(tmp_path: Path) -> None:
    known = real_fred_ids()
    real = "PAY" + "EMS"  # spelled in two halves so this file does not trip the guard
    assert real in known
    row = '{"date": "2020-01-01", "value": "4.2"}'
    (tmp_path / "leak.json").write_text(f'{{"series_id": "{real}", "observations": [{row}]}}')
    (tmp_path / "fine.json").write_text(f'{{"series_id": "TESTM1", "observations": [{row}]}}')
    (tmp_path / "ids_only.py").write_text(f'IDS = ["{real}"]\n')
    assert files_with_vendor_data(tmp_path, known) == [f"leak.json: {real}"]


def _iter_fixture_rows() -> Iterator[dict[str, Any]]:
    for name in FIXTURES:
        for exchange in load(name)["exchanges"]:
            body = exchange["body"]
            yield from body.get("observations", []) if isinstance(body, dict) else []


def test_fixtures_cover_each_case_the_issue_names() -> None:
    values = {row.get("value") for row in _iter_fixture_rows()}
    assert "." in values
    ends = {row.get("realtime_end") for row in _iter_fixture_rows()}
    assert "9999-12-31" in ends
    for name in (
        "vintages_monthly_revisions",
        "vintages_daily_chunked",
        "vintages_clipped_window",
        "vintages_malformed_no_date",
        "vintages_malformed_bad_date",
        "vintages_malformed_no_value",
    ):
        assert name in FIXTURES
