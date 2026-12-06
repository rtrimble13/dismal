"""Contract tests for ``dismal.bea.values`` v1 on synthetic recorded responses (issue #11).

Each fixture under ``fixtures/contracts/`` holds invented tables, series codes
and values, replayed through :class:`tests.agency_contracts.Replay`. The command
must send exactly the recorded requests, exit with the recorded status and, when
it succeeds, emit the bytes of the committed file under ``expected/``, a
document valid against the schema the package ships. No response fetched from
BEA is committed. See docs/development.md ("Contract fixtures").
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

import dismal
from dismal.bea import contracts
from dismal.bea.cli import app
from dismal.bea.cli._common import State
from tests.agency_contracts import Replay, check_expected, floats_in, load_fixture, plain, validate

runner = CliRunner()
FIXTURES_DIR = Path(__file__).parent / "fixtures" / "contracts"
EXPECTED = FIXTURES_DIR / "expected"
FIXTURES = sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))
KEY = "ABCDEFGH-1234-5678-9ABC-0123456789AB"


def recorded(request: httpx.Request) -> dict[str, Any]:
    params = dict(request.url.params.items())
    assert params.pop("UserID", None) == KEY, "every request carries the key"
    return {"params": params}


def replay(name: str) -> tuple[dict[str, Any], Any, Replay]:
    fixture = load_fixture(FIXTURES_DIR, name)
    fake = Replay(fixture["exchanges"], recorded, KEY)
    result = runner.invoke(
        app, fixture["args"], obj=State(transport=fake.transport), catch_exceptions=False
    )
    return fixture, result, fake


@pytest.fixture(autouse=True)
def _keyed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BEA_API_KEY", KEY)
    monkeypatch.setenv("BEA_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("BEA_FORMAT", raising=False)


@pytest.mark.parametrize("name", FIXTURES)
def test_fixture_replays_to_its_expected_output(name: str) -> None:
    fixture, result, fake = replay(name)
    fake.assert_complete()
    assert result.exit_code == fixture["exit_code"], result.stderr
    for said in fixture.get("stderr", []):
        assert said in result.stderr, (said, result.stderr)
    path = EXPECTED / f"{name}.json"
    if fixture["exit_code"] != 0:
        assert result.stdout_bytes == b"", "a failed command writes nothing to stdout"
        assert not path.exists(), f"{path.name} belongs to no successful fixture"
        return
    check_expected(path, result.stdout_bytes)
    document = json.loads(result.stdout_bytes)
    validate(document, contracts.load_schema())
    assert document["dismal_version"] == dismal.__version__
    assert floats_in(document) == []
    assert KEY not in result.stdout


@pytest.mark.parametrize("name", FIXTURES)
def test_the_same_fixture_gives_the_same_bytes(name: str) -> None:
    _, first, _ = replay(name)
    _, second, _ = replay(name)
    assert first.stdout_bytes == second.stdout_bytes
    assert first.exit_code == second.exit_code


def test_every_expected_file_belongs_to_a_fixture() -> None:
    stems = {p.name.split(".")[0] for p in EXPECTED.iterdir()}
    assert stems <= set(FIXTURES), stems - set(FIXTURES)


@pytest.mark.parametrize("name", FIXTURES)
def test_fixtures_are_synthetic(name: str) -> None:
    fixture = load_fixture(FIXTURES_DIR, name)
    assert "invented, not BEA data" in fixture["comment"]
    text = json.dumps(fixture)
    tables = set(re.findall(r'"TableName": "([^"]+)"', text))
    codes = set(re.findall(r'"SeriesCode": "([^"]+)"', text))
    assert tables and all(t.startswith("T999") for t in tables), tables
    assert all(c.startswith("TEST") for c in codes), codes


def test_values_keep_beas_text_and_the_window() -> None:
    _, result, _ = replay("bea_values_window")
    document = json.loads(result.stdout_bytes)
    first, second = document["series"]
    assert first["series_id"] == "TESTA1" and first["series_title"] == "Invented line 1"
    assert [r["time_period"] for r in first["rows"]] == ["2023Q2", "2023Q3", "2023Q4", "2024Q1"]
    assert first["rows"][0]["value"] == "1,012,345"
    assert first["rows"][0]["columns"]["DataValue"] == "1,012,345"
    assert "(D)" in [r["value"] for r in second["rows"]]
    assert document["request"]["parameters"] == {
        "Frequency": "Q",
        "TableName": "T99901",
        "Year": "2023,2024",
    }
    assert document["notes"] == [{"ref": "T99901.1", "text": "Invented note on line 1."}]
    assert document["response"]["utc_production_time"] == "2026-11-30T12:00:00.000"


def test_two_tables_take_two_requests_and_one_note() -> None:
    _, result, _ = replay("bea_values_two_tables")
    document = json.loads(result.stdout_bytes)
    assert document["response"]["requests"] == 2
    assert document["request"]["tables"] == ["T99901", "T99902"]
    assert document["request"]["table_parameter"] == "TableName"
    assert len(document["notes"]) == 1
    assert [s["series_id"] for s in document["series"]] == ["TESTA1", "TESTB1"]


def test_a_row_without_a_period_is_named_not_dropped_silently() -> None:
    _, result, _ = replay("bea_values_all_years")
    document = json.loads(result.stdout_bytes)
    assert document["messages"] == [
        "BEA sent 1 data row(s) with no time period; they belong to no series "
        "and are not in this document"
    ]
    assert document["filter"]["start"] is None and document["request"]["parameters"]["Year"] == "X"


@pytest.mark.parametrize(
    ("extra", "phrase"),
    [
        (["--years", "3"], "--years"),
        (["--latest"], "--latest"),
        (["--notes"], "--notes"),
        (["--layout", "wide"], "--layout wide"),
        (["--descending"], "--descending"),
        (["--raw"], "--raw"),
        (["--columns", "value"], "--columns"),
        (["--format", "csv"], "JSON only"),
    ],
)
def test_document_refuses_flags_it_does_not_carry(extra: list[str], phrase: str) -> None:
    args = ["data", "NIPA", "-t", "T99901", "-F", "Q", "Year=2023", "--document", *extra]
    fake = Replay([], recorded, KEY)
    result = runner.invoke(app, args, obj=State(transport=fake.transport))
    assert result.exit_code == 2, result.output
    assert phrase in plain(result.stderr)
    assert fake.served == 0 and not fake.mismatches


@pytest.mark.parametrize("window", [[], ["--start", "2023"], ["--end", "2023"]])
def test_document_needs_an_explicit_window(window: list[str]) -> None:
    fake = Replay([], recorded, KEY)
    args = ["data", "NIPA", "-t", "T99901", "-F", "Q", "--document", *window]
    result = runner.invoke(app, args, obj=State(transport=fake.transport))
    assert result.exit_code == 2, result.output
    assert "today's date" in result.stderr
    assert fake.served == 0


def test_schema_refuses_a_number_value_and_a_user_id() -> None:
    _, result, _ = replay("bea_values_window")
    document = json.loads(result.stdout_bytes)
    number = json.loads(result.stdout_bytes)
    number["series"][0]["rows"][0]["value"] = 1.5
    with pytest.raises(Exception, match="is not of type 'string'"):
        validate(number, contracts.load_schema())
    document["request"]["parameters"]["UserID"] = "x"
    with pytest.raises(Exception, match="UserID"):
        validate(document, contracts.load_schema())


def test_schema_pins_the_contract_and_version() -> None:
    schema = contracts.load_schema()
    assert schema["properties"]["contract"]["const"] == contracts.VALUES == "dismal.bea.values"
    assert schema["properties"]["contract_version"]["const"] == contracts.CONTRACT_VERSION == 1
    assert contracts.schema_path().name == "values.v1.schema.json"
