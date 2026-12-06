"""The BLS values document, ``dismal.bls.values`` version 1: current values as BLS's text.

fafnir reads BLS directly only for a series FRED lacks and to cross-check a FRED
series against its agency (Gate A, Q10). The BLS API serves current values only,
so this document has no real-time fields: fafnir dates a value by observation or
by rule, never as an ALFRED vintage. It carries the request, the years asked of
the API, the filter dismal applied to them (ADR 0011: BLS knows only whole
years), BLS's messages, and each series' rows with the value and footnotes as
BLS wrote them.

Every rule of ADR 0022 §9 holds: the document names itself by ``contract`` and
an integer ``contract_version`` and carries the dismal version; it holds no
wall-clock time and no key, so the same responses give the same bytes; within a
version fields are only added, each optional; and no value passes through a
float. Nothing here reads today's date: the window is the caller's.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dismal.bls.client import BLSClient
from dismal.bls.errors import BLSMalformedResponseError
from dismal.bls.filters import ObservationFilter
from dismal.bls.models import Observation, Series
from dismal.bls.periods import Frequency, YearMonth
from dismal.core import contracts as core_contracts

VALUES = "dismal.bls.values"
CONTRACT_VERSION = 1
SCHEMA_FILE = "values.v1.schema.json"

#: The order frequencies are listed in the document's filter.
_FREQUENCY_ORDER = (
    Frequency.MONTHLY,
    Frequency.QUARTERLY,
    Frequency.SEMIANNUAL,
    Frequency.ANNUAL,
)


def schema_path() -> Path:
    """The installed JSON Schema of ``dismal.bls.values`` v1."""
    return core_contracts.schema_path("dismal.bls", SCHEMA_FILE)


def load_schema() -> dict[str, Any]:
    return core_contracts.load_schema("dismal.bls", SCHEMA_FILE)


def _check_text(series_id: str, obs: Observation) -> None:
    if not obs.value_is_text:
        raise BLSMalformedResponseError(
            f"series {series_id}: {obs.year} {obs.period}: the value is a JSON number, "
            "not text; dismal will not emit a value that has been through a float",
        )


def _observation(obs: Observation) -> dict[str, Any]:
    return {
        "year": f"{obs.year:04d}",
        "period": obs.period,
        "period_name": obs.period_name,
        "value": obs.raw_value,
        "latest": obs.latest,
        "footnotes": [{"code": fn.code, "text": fn.text} for fn in obs.footnotes],
    }


def values_document(
    client: BLSClient,
    series_ids: Sequence[str],
    *,
    start: YearMonth,
    end: YearMonth,
    frequencies: frozenset[Frequency] | None = None,
    annual_average: bool = False,
) -> dict[str, Any]:
    """Build the ``dismal.bls.values`` v1 document.

    Asks the API for the whole years from ``start`` to ``end`` (split into
    requests by the client, ADR 0012), keeps the periods inside the months and
    frequencies asked for (ADR 0011), and lists every requested series, an
    empty one included, in the order asked.
    """
    if end < start:
        raise ValueError(f"end {end} precedes start {start}")
    ids: list[str] = []
    for sid in series_ids:
        clean = sid.strip().upper()
        if clean and clean not in ids:
            ids.append(clean)
    if not ids:
        raise ValueError("at least one series id is required")
    response = client.fetch(
        ids,
        start_year=start.year,
        end_year=end.year,
        annual_average=annual_average,
    )
    for s in response.series:
        for obs in s.data:
            _check_text(s.series_id, obs)
    flt = ObservationFilter(start=start, end=end, frequencies=frequencies)
    kept = {s.series_id: s for s in flt.apply(response.series)}
    ordered: list[Series] = [kept.get(sid, Series(series_id=sid)) for sid in ids]
    ordered += [s for sid, s in kept.items() if sid not in ids]
    return {
        **core_contracts.head(VALUES, CONTRACT_VERSION),
        "request": {
            "endpoint": "timeseries/data",
            "series_ids": ids,
            "start_year": start.year,
            "end_year": end.year,
            "annual_average": annual_average,
        },
        "filter": {
            "filtered_by": "dismal",
            "start": str(start),
            "end": str(end),
            "frequencies": (
                None
                if frequencies is None
                else [f.value for f in _FREQUENCY_ORDER if f in frequencies]
            ),
        },
        "response": {"requests": response.request_count},
        "messages": list(response.messages),
        "series": [
            {"series_id": s.series_id, "observations": [_observation(o) for o in s.data]}
            for s in ordered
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
