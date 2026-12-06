"""Contract tests for ``dismal.bls.values`` v1 on synthetic recorded responses (issue #11).

Each fixture under ``fixtures/contracts/`` holds invented series ids and values,
replayed through :class:`tests.agency_contracts.Replay`. The command must send
exactly the recorded requests, exit with the recorded status and, when it
succeeds, emit the bytes of the committed file under ``expected/``, a document
valid against the schema the package ships. No response fetched from BLS is
committed. See docs/development.md ("Contract fixtures").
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
from dismal.bls import contracts
from dismal.bls.cli import app
from dismal.bls.cli._common import State
from tests.agency_contracts import Replay, check_expected, floats_in, load_fixture, plain, validate

runner = CliRunner()
FIXTURES_DIR = Path(__file__).parent / "fixtures" / "contracts"
EXPECTED = FIXTURES_DIR / "expected"
FIXTURES = sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))
KEY = "test-registration-key"


def recorded(request: httpx.Request) -> dict[str, Any]:
    payload = json.loads(request.content)
    assert payload.pop("registrationkey", None) == KEY, "every request carries the key"
    assert request.method == "POST" and request.url.path.endswith("/timeseries/data/")
    return {"payload": payload}


def replay(name: str) -> tuple[dict[str, Any], Any, Replay]:
    fixture = load_fixture(FIXTURES_DIR, name)
    fake = Replay(fixture["exchanges"], recorded, KEY)
    result = runner.invoke(
        app, fixture["args"], obj=State(transport=fake.transport), catch_exceptions=False
    )
    return fixture, result, fake


@pytest.fixture(autouse=True)
def _keyed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BLS_API_KEY", KEY)
    monkeypatch.setenv("BLS_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("BLS_FORMAT", raising=False)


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
    assert floats_in(json.loads(result.stdout_bytes, parse_float=float)) == []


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
    assert "invented, not BLS data" in fixture["comment"]
    ids = re.findall(r'"seriesID": "([^"]+)"', json.dumps(fixture))
    assert ids and all(sid.startswith("TST") for sid in ids), ids


def test_values_keep_blss_text_and_the_window() -> None:
    _, result, _ = replay("bls_values_window")
    document = json.loads(result.stdout_bytes)
    monthly, quarterly = document["series"]
    periods = [(o["year"], o["period"]) for o in monthly["observations"]]
    assert periods[0] == ("2023", "M03") and periods[-1] == ("2024", "M06"), "oldest first"
    assert len(periods) == 16
    marker = next(o for o in monthly["observations"] if o["value"] == "-")
    assert marker["footnotes"] == [
        {"code": "", "text": "Data unavailable due to an invented lapse."}
    ]
    # A period is kept when any part of it overlaps the window (ADR 0011): 2023-Q1 ends in March.
    assert [(o["year"], o["period"]) for o in quarterly["observations"]][:1] == [("2023", "Q01")]
    assert len(quarterly["observations"]) == 6
    assert document["request"] == {
        "endpoint": "timeseries/data",
        "series_ids": ["TSTM00000001", "TSTQ00000001"],
        "start_year": 2023,
        "end_year": 2024,
        "annual_average": False,
    }
    assert document["filter"]["start"] == "2023-03" and document["filter"]["end"] == "2024-06"
    assert KEY not in result.stdout


def test_chunked_request_counts_and_keeps_the_empty_series() -> None:
    _, result, _ = replay("bls_values_chunked")
    document = json.loads(result.stdout_bytes)
    assert document["response"]["requests"] == 2
    assert [s["series_id"] for s in document["series"]] == ["TSTA00000001", "TSTX00000001"]
    assert len(document["series"][0]["observations"]) == 25
    assert document["series"][1]["observations"] == []
    assert len(document["messages"]) == 2


@pytest.mark.parametrize(
    ("extra", "phrase"),
    [
        (["--years", "3"], "--years"),
        (["--latest"], "--latest"),
        (["--catalog"], "--catalog"),
        (["--calculations"], "--calculations"),
        (["--aspects"], "--aspects"),
        (["--layout", "wide"], "--layout wide"),
        (["--descending"], "--descending"),
        (["--raw"], "--raw"),
        (["--columns", "value"], "--columns"),
        (["--format", "csv"], "JSON only"),
    ],
)
def test_document_refuses_flags_it_does_not_carry(extra: list[str], phrase: str) -> None:
    args = ["data", "TSTM00000001", "--document", "--start", "2023", "--end", "2023", *extra]
    fake = Replay([], recorded, KEY)
    result = runner.invoke(app, args, obj=State(transport=fake.transport))
    assert result.exit_code == 2, result.output
    assert phrase in plain(result.stderr)
    assert fake.served == 0 and not fake.mismatches


@pytest.mark.parametrize(
    "window", [[], ["--start", "2023"], ["--end", "2023"], ["--start", "2024", "--end", "2023"]]
)
def test_document_needs_an_explicit_window(window: list[str]) -> None:
    fake = Replay([], recorded, KEY)
    result = runner.invoke(
        app, ["data", "TSTM00000001", "--document", *window], obj=State(transport=fake.transport)
    )
    assert result.exit_code == 2, result.output
    assert fake.served == 0


def test_schema_refuses_a_number_value() -> None:
    _, result, _ = replay("bls_values_window")
    document = json.loads(result.stdout_bytes)
    document["series"][0]["observations"][0]["value"] = 4.1
    with pytest.raises(Exception, match="is not of type 'string'"):
        validate(document, contracts.load_schema())


def test_schema_pins_the_contract_and_version() -> None:
    schema = contracts.load_schema()
    assert schema["properties"]["contract"]["const"] == contracts.VALUES == "dismal.bls.values"
    assert schema["properties"]["contract_version"]["const"] == contracts.CONTRACT_VERSION == 1
    assert contracts.schema_path().name == "values.v1.schema.json"
