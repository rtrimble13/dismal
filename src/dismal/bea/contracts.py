"""The BEA values document, ``dismal.bea.values`` version 1: current values as BEA's text.

fafnir reads BEA directly only for a series FRED lacks and to cross-check a FRED
series against its agency (Gate A, Q10). The BEA API serves current values only,
so this document has no real-time fields: fafnir dates a value by observation or
by rule, never as an ALFRED vintage. It carries the ``GetData`` request (one per
table, ADR 0015), the filter dismal applied to the years BEA returned (ADR 0014),
BEA's notes, and each series' rows: dismal's series id and time period beside
the row exactly as BEA sent it, ``DataValue`` included as its text.

Every rule of ADR 0022 §9 holds: the document names itself by ``contract`` and
an integer ``contract_version`` and carries the dismal version; it holds no
wall-clock time of dismal's and no key (``UserID`` is never echoed), so the same
responses give the same bytes; within a version fields are only added, each
optional; and no value passes through a float: a row in which BEA sent a JSON
number with a fraction, or a ``DataValue`` that is not text, stops the command.
Nothing here reads today's date: the years are the caller's.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dismal.bea.client import BEAClient
from dismal.bea.datasets import canonical_name
from dismal.bea.errors import BEAMalformedResponseError
from dismal.bea.filters import ObservationFilter
from dismal.bea.models import Observation, Series
from dismal.bea.periods import Frequency, YearMonth
from dismal.core import contracts as core_contracts

VALUES = "dismal.bea.values"
CONTRACT_VERSION = 1
SCHEMA_FILE = "values.v1.schema.json"

_FREQUENCY_ORDER = (Frequency.MONTHLY, Frequency.QUARTERLY, Frequency.ANNUAL)
_SECRET_PARAMETERS = frozenset({"userid"})


def schema_path() -> Path:
    """The installed JSON Schema of ``dismal.bea.values`` v1."""
    return core_contracts.schema_path("dismal.bea", SCHEMA_FILE)


def load_schema() -> dict[str, Any]:
    return core_contracts.load_schema("dismal.bea", SCHEMA_FILE)


def _check_row(series_id: str, obs: Observation) -> None:
    where = f"series {series_id}, period {obs.period}"
    value = obs.raw.get("DataValue")
    if not isinstance(value, str):
        raise BEAMalformedResponseError(
            f"{where}: DataValue is {type(value).__name__}, not text; dismal will not "
            "emit a value that has been through a float"
        )
    for name, cell in obs.raw.items():
        if isinstance(cell, float):
            raise BEAMalformedResponseError(
                f"{where}: column {name} is a JSON number with a fraction; dismal will not "
                "emit a value that has been through a float"
            )
        if not (cell is None or isinstance(cell, (str, int))):
            raise BEAMalformedResponseError(
                f"{where}: column {name} is {type(cell).__name__}, not text"
            )


def _row(obs: Observation) -> dict[str, Any]:
    return {
        "time_period": obs.period,
        "value": obs.raw["DataValue"],
        "columns": dict(obs.raw),
    }


def values_document(
    client: BEAClient,
    dataset: str,
    params: Mapping[str, str],
    *,
    table_param: str | None = None,
    tables: Sequence[str] | None = None,
    start: YearMonth | None = None,
    end: YearMonth | None = None,
    frequencies: frozenset[Frequency] | None = None,
) -> dict[str, Any]:
    """Build the ``dismal.bea.values`` v1 document.

    ``params`` are the ``GetData`` parameters, the year parameter included (the
    caller sets it: nothing here counts years from today). One request is made
    per table. ``start``, ``end`` and ``frequencies`` are dismal's filter on what
    BEA returns; each may be ``None``.
    """
    if start is not None and end is not None and end < start:
        raise ValueError(f"end {end} precedes start {start}")
    name = canonical_name(dataset)
    clean = {k: str(v) for k, v in params.items() if k.lower() not in _SECRET_PARAMETERS}
    response = client.fetch(name, clean, table_param=table_param, tables=tables)
    for s in response.series:
        for obs in s.data:
            _check_row(s.series_id, obs)
    kept: list[Series] = ObservationFilter(start=start, end=end, frequencies=frequencies).apply(
        response.series
    )
    messages: list[str] = []
    if response.rows_without_period:
        messages.append(
            f"BEA sent {response.rows_without_period} data row(s) with no time period; "
            "they belong to no series and are not in this document"
        )
    parameters = {
        k: v for k, v in sorted(response.params.items()) if k.lower() not in _SECRET_PARAMETERS
    }
    return {
        **core_contracts.head(VALUES, CONTRACT_VERSION),
        "request": {
            "method": "GetData",
            "dataset": name,
            "parameters": parameters,
            "table_parameter": table_param if tables else None,
            "tables": list(dict.fromkeys(t.strip() for t in tables or [] if t.strip())),
        },
        "filter": {
            "filtered_by": "dismal",
            "start": None if start is None else str(start),
            "end": None if end is None else str(end),
            "frequencies": (
                None
                if frequencies is None
                else [f.value for f in _FREQUENCY_ORDER if f in frequencies]
            ),
        },
        "response": {
            "requests": response.request_count,
            "statistic": response.statistic,
            "utc_production_time": response.production_time,
        },
        "messages": messages,
        "notes": [{"ref": n.ref, "text": n.text} for n in response.notes],
        "series": [
            {
                "series_id": s.series_id,
                "series_title": s.title,
                "rows": [_row(o) for o in s.data],
            }
            for s in kept
        ],
    }


__all__ = [
    "CONTRACT_VERSION",
    "SCHEMA_FILE",
    "VALUES",
    "load_schema",
    "schema_path",
    "values_document",
]
