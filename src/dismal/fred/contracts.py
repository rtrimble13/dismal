"""The FRED output contracts of ADR 0022: versioned JSON documents fafnir lands as they are.

Three documents, each named by ``contract`` and an integer ``contract_version``,
each with a JSON Schema shipped in this package (``schemas/``):

- ``dismal.fred.vintages`` v1 (§6): every ALFRED real-time period of one series
  in a real-time window, values as FRED's text, chunked by vintage date (§5);
- ``dismal.fred.series_release`` v1 (§7): the release(s) that publish a series;
- ``dismal.fred.release_calendar`` v1 (§8): one release's dates in a window.

A document holds no wall-clock time and no key: the same FRED responses give the
same bytes (:func:`dismal.core.contracts.dumps`). Within a version, fields are only added and every
addition is optional; removing, renaming or retyping a field, or changing what
one means, is a new ``contract_version`` and a major release (§9; the version
gate, ``scripts/check_version.py``, enforces it). No float is computed here.
"""

from __future__ import annotations

import datetime as _dt
import itertools
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from dismal.core import contracts as core_contracts
from dismal.core.contracts import dumps
from dismal.fred.client import FREDClient
from dismal.fred.errors import FREDMalformedResponseError
from dismal.fred.models import VintageRow

VINTAGES = "dismal.fred.vintages"
SERIES_RELEASE = "dismal.fred.series_release"
RELEASE_CALENDAR = "dismal.fred.release_calendar"

#: The one version of each contract this dismal emits (ADR 0022 §9).
CONTRACT_VERSIONS: dict[str, int] = {VINTAGES: 1, SERIES_RELEASE: 1, RELEASE_CALENDAR: 1}

#: The schema shipped for each contract, under ``dismal/fred/schemas/``.
SCHEMA_FILES: dict[str, str] = {
    VINTAGES: "vintages.v1.schema.json",
    SERIES_RELEASE: "series_release.v1.schema.json",
    RELEASE_CALENDAR: "release_calendar.v1.schema.json",
}

#: ALFRED's first and last real-time dates: ``--vintages all`` is this window.
REALTIME_MIN = _dt.date(1776, 7, 4)
REALTIME_MAX = _dt.date(9999, 12, 31)

#: Vintage dates per observations request (ADR 0022 §5). FRED's cap is 2,000 and a
#: request beyond it is an HTTP 400 (MEASURED 2026-12-06, issue #4); 1,000 keeps a
#: margin for vintage dates FRED adds between dismal's requests on a release day.
VINTAGE_CHUNK_SIZE = 1000

#: Who keeps a release calendar to its window (ADR 0022 §8): ``"fred"`` sends the
#: window as the real-time parameters, and a date outside it stops the command.
#: FRED's real-time window bounds ``/release/dates`` (MEASURED 2026-12-06, issue
#: #4). ``"dismal"``, which asks for the whole list and keeps the window's dates,
#: stays available should that change.
CALENDAR_FILTERED_BY: Literal["fred", "dismal"] = "fred"

#: Whether a vintage date in the window that starts no row stops the command
#: (ADR 0022 §5). Every vintage date started a row on all eight windows the keyed
#: probe measured (MEASURED 2026-12-06, issue #4), so a gap means a truncated
#: response and the command exits 3. With an observation window the date is
#: listed in ``messages`` instead, since it may revise only rows outside it.
VINTAGE_COVERAGE_IS_FATAL = True

_DAY = _dt.timedelta(days=1)


# -- serialisation -------------------------------------------------------------------


def schema_path(contract: str) -> Path:
    """The installed JSON Schema of ``contract``, so a reader can validate against it."""
    return core_contracts.schema_path("dismal.fred", SCHEMA_FILES[contract])


def load_schema(contract: str) -> dict[str, Any]:
    return core_contracts.load_schema("dismal.fred", SCHEMA_FILES[contract])


def _head(contract: str) -> dict[str, Any]:
    return core_contracts.head(contract, CONTRACT_VERSIONS[contract])


def _iso(d: _dt.date | None) -> str | None:
    return d.isoformat() if d is not None else None


# -- the vintages document (§5, §6) ---------------------------------------------------


@dataclass(frozen=True)
class Chunk:
    """One real-time window dismal asks for, and the vintage dates it covers."""

    realtime_start: _dt.date
    realtime_end: _dt.date
    vintage_dates: int


def chunk_windows(
    vintage_dates: Sequence[_dt.date],
    realtime_start: _dt.date,
    realtime_end: _dt.date,
    size: int = VINTAGE_CHUNK_SIZE,
) -> list[Chunk]:
    """Cut a real-time window into chunks of at most ``size`` vintage dates (ADR 0022 §5).

    ``vintage_dates`` are the window's, ascending. With no more than ``size`` of
    them the window is one chunk. Otherwise chunk *k* runs from its group's first
    vintage date (the window's start, for the first) to the day before the next
    group's first vintage date (the window's end, for the last).
    """
    if size < 1:
        raise ValueError("the chunk size must be at least 1")
    dates = sorted(vintage_dates)
    if len(dates) <= size:
        return [Chunk(realtime_start, realtime_end, len(dates))]
    groups = [dates[i : i + size] for i in range(0, len(dates), size)]
    chunks: list[Chunk] = []
    for k, group in enumerate(groups):
        start = realtime_start if k == 0 else group[0]
        end = realtime_end if k == len(groups) - 1 else groups[k + 1][0] - _DAY
        chunks.append(Chunk(start, end, len(group)))
    return chunks


def join_chunks(
    series_id: str, chunks: Sequence[Chunk], rows_by_chunk: Sequence[Sequence[VintageRow]]
) -> tuple[list[VintageRow], list[int]]:
    """Rejoin periods that dismal's own chunk boundaries split (ADR 0022 §5).

    Where a boundary clips a period, it comes back as two rows: one in chunk *k*
    ending the day before the boundary, one in chunk *k+1* starting on it, same
    ``date``, same ``value``. Such a pair becomes one row; two rows whose values
    differ are two periods and both are kept. Joins happen only at boundaries
    dismal made, never at the edges of the caller's window, and a period that
    spans several boundaries is joined across each. Returns the rows sorted by
    ``(date, realtime_start)`` and, per chunk, how many of its rows were joined
    onto the previous chunk's.

    A row that crosses one of dismal's boundaries (FRED did not clip it), or two
    periods of one observation that overlap, raise
    :class:`~dismal.fred.errors.FREDMalformedResponseError`: the rule above would
    not hold, and nothing is guessed.
    """
    joined_counts: list[int] = []
    acc: list[VintageRow] = []
    for k, (chunk, rows) in enumerate(zip(chunks, rows_by_chunk, strict=True)):
        last = k == len(chunks) - 1
        for row in rows:
            if (k > 0 and row.realtime_start < chunk.realtime_start) or (
                not last and row.realtime_end > chunk.realtime_end
            ):
                raise FREDMalformedResponseError(
                    f"series {series_id}: the period of {row.date} from {row.realtime_start} "
                    f"to {row.realtime_end} crosses dismal's chunk "
                    f"{chunk.realtime_start} to {chunk.realtime_end}; FRED did not clip it "
                    "to the window asked for (ADR 0022 section 5 assumes it does)",
                    hint="the keyed probe (issue #4) decides how chunks are joined",
                )
        joined = 0
        if k == 0:
            acc.extend(rows)
        else:
            boundary_end = chunk.realtime_start - _DAY
            open_at: dict[_dt.date, int] = {}
            for i, row in enumerate(acc):
                if row.realtime_end == boundary_end:
                    if row.date in open_at:
                        raise _overlap(series_id, row)
                    open_at[row.date] = i
            for row in rows:
                i_open = open_at.get(row.date)
                if (
                    i_open is not None
                    and row.realtime_start == chunk.realtime_start
                    and acc[i_open].value == row.value
                ):
                    acc[i_open] = replace(acc[i_open], realtime_end=row.realtime_end)
                    del open_at[row.date]
                    joined += 1
                else:
                    acc.append(row)
        joined_counts.append(joined)
    acc.sort(key=lambda r: (r.date, r.realtime_start))
    for prev, row in itertools.pairwise(acc):
        if prev.date == row.date and row.realtime_start <= prev.realtime_end:
            raise _overlap(series_id, row)
    return acc, joined_counts


def _overlap(series_id: str, row: VintageRow) -> FREDMalformedResponseError:
    return FREDMalformedResponseError(
        f"series {series_id}: two real-time periods of {row.date} overlap "
        f"(one starts {row.realtime_start}); FRED's periods of one observation never do"
    )


def uncovered_vintage_dates(
    vintage_dates: Sequence[_dt.date], rows: Sequence[VintageRow]
) -> list[_dt.date]:
    """The window's vintage dates on which no row starts (ADR 0022 §5).

    Every vintage date should start at least one row: a date that starts none is
    what a silently truncated response looks like.
    """
    starts = {row.realtime_start for row in rows}
    return [d for d in vintage_dates if d not in starts]


def vintages_document(
    client: FREDClient,
    series_id: str,
    *,
    realtime_start: _dt.date = REALTIME_MIN,
    realtime_end: _dt.date = REALTIME_MAX,
    start: _dt.date | None = None,
    end: _dt.date | None = None,
    chunk_size: int | None = None,
) -> dict[str, Any]:
    """Build the ``dismal.fred.vintages`` v1 document of one series (ADR 0022 §6).

    Asks ``/series/vintagedates`` for the window, cuts it into chunks, asks each
    chunk's ``output_type=1`` rows, rejoins the periods dismal's boundaries split,
    and checks that every vintage date in the window starts a row.
    """
    if realtime_end < realtime_start:
        raise ValueError(f"realtime_end {realtime_end} precedes realtime_start {realtime_start}")
    if start is not None and end is not None and end < start:
        raise ValueError(f"observation end {end} precedes start {start}")
    sid = series_id.strip().upper()
    size = VINTAGE_CHUNK_SIZE if chunk_size is None else chunk_size
    dates = sorted(
        d
        for d in client.vintage_dates(sid, realtime_start=realtime_start, realtime_end=realtime_end)
        if realtime_start <= d <= realtime_end
    )
    windows = chunk_windows(dates, realtime_start, realtime_end, size)
    fetched = [
        client.observation_periods(
            sid,
            realtime_start=w.realtime_start,
            realtime_end=w.realtime_end,
            start=start,
            end=end,
        )
        for w in windows
    ]
    rows, joined = join_chunks(sid, windows, [f.rows for f in fetched])
    messages: list[str] = []
    missing = uncovered_vintage_dates(dates, rows)
    if missing:
        note = (
            " (an observation window was given, so a vintage date may revise only "
            "observations outside it)"
            if start is not None or end is not None
            else ""
        )
        if VINTAGE_COVERAGE_IS_FATAL and not note:
            raise FREDMalformedResponseError(
                f"series {sid}: vintage date(s) {', '.join(d.isoformat() for d in missing)} "
                "start no row; the response looks truncated"
            )
        messages.extend(f"vintage date {d.isoformat()} starts no row{note}" for d in missing)
    return {
        **_head(VINTAGES),
        "series_id": sid,
        "request": {
            "endpoint": "series/observations",
            "output_type": 1,
            "realtime_start": realtime_start.isoformat(),
            "realtime_end": realtime_end.isoformat(),
            "observation_start": _iso(start),
            "observation_end": _iso(end),
            "units": "lin",
        },
        "vintage_dates": [d.isoformat() for d in dates],
        "chunks": [
            {
                "realtime_start": w.realtime_start.isoformat(),
                "realtime_end": w.realtime_end.isoformat(),
                "vintage_dates": w.vintage_dates,
                "requests": f.requests,
                "rows": len(f.rows),
                "joined_rows": j,
                "response": {k: f.response[k] for k in sorted(f.response)},
            }
            for w, f, j in zip(windows, fetched, joined, strict=True)
        ],
        "messages": messages,
        "observations": [row.to_dict() for row in rows],
    }


# -- the series-release document (§7) -------------------------------------------------


def series_release_document(
    client: FREDClient,
    series_id: str,
    *,
    realtime_start: _dt.date = REALTIME_MIN,
    realtime_end: _dt.date = REALTIME_MAX,
) -> dict[str, Any]:
    """Build the ``dismal.fred.series_release`` v1 document (ADR 0022 §7)."""
    if realtime_end < realtime_start:
        raise ValueError(f"realtime_end {realtime_end} precedes realtime_start {realtime_start}")
    sid = series_id.strip().upper()
    rows, _ = client.series_release(sid, realtime_start=realtime_start, realtime_end=realtime_end)
    rows = sorted(rows, key=lambda r: (r.realtime_start, r.realtime_end, r.id))
    return {
        **_head(SERIES_RELEASE),
        "series_id": sid,
        "request": {
            "endpoint": "series/release",
            "realtime_start": realtime_start.isoformat(),
            "realtime_end": realtime_end.isoformat(),
        },
        "releases": [row.to_dict() for row in rows],
    }


# -- the release-calendar document (§8) -----------------------------------------------


def release_calendar_document(
    client: FREDClient,
    release_id: int,
    *,
    start: _dt.date,
    end: _dt.date,
    filtered_by: Literal["fred", "dismal"] | None = None,
) -> dict[str, Any]:
    """Build the ``dismal.fred.release_calendar`` v1 document (ADR 0022 §8).

    Both bounds are required: nothing is counted from today's date. With
    ``filtered_by="fred"`` (the default until issue #4 says otherwise) the window
    is sent as the real-time parameters and a date FRED returns outside it stops
    the command; with ``"dismal"`` the release's whole list is asked for and the
    window's dates are kept here.
    """
    if end < start:
        raise ValueError(f"end {end} precedes start {start}")
    mode = CALENDAR_FILTERED_BY if filtered_by is None else filtered_by
    messages: list[str] = []
    if mode == "fred":
        dates = client.release_calendar(release_id, realtime_start=start, realtime_end=end)
        outside = sorted({d.date for d in dates if not start <= d.date <= end})
        if outside:
            shown = ", ".join(d.isoformat() for d in outside[:5])
            raise FREDMalformedResponseError(
                f"release {release_id}: FRED returned {len(outside)} date(s) outside "
                f"{start} to {end} ({shown}{', ...' if len(outside) > 5 else ''}); its "
                "real-time parameters do not bound the release dates",
                hint="the keyed probe (issue #4) decides whether dismal filters the window",
            )
    elif mode == "dismal":
        everything = client.release_calendar(
            release_id, realtime_start=REALTIME_MIN, realtime_end=REALTIME_MAX
        )
        dates = [d for d in everything if start <= d.date <= end]
        messages.append(
            f"FRED listed {len(everything)} release date(s); dismal kept the "
            f"{len(dates)} between {start} and {end}"
        )
    else:
        raise ValueError(f"filtered_by must be 'fred' or 'dismal', not {mode!r}")
    ordered = sorted(d.date for d in dates)
    return {
        **_head(RELEASE_CALENDAR),
        "release_id": release_id,
        "request": {
            "endpoint": "release/dates",
            "realtime_start": start.isoformat(),
            "realtime_end": end.isoformat(),
            "include_release_dates_with_no_data": True,
            "sort_order": "asc",
        },
        "filtered_by": mode,
        "messages": messages,
        "release_dates": [{"release_id": release_id, "date": d.isoformat()} for d in ordered],
    }


__all__ = [
    "CALENDAR_FILTERED_BY",
    "CONTRACT_VERSIONS",
    "REALTIME_MAX",
    "REALTIME_MIN",
    "RELEASE_CALENDAR",
    "SERIES_RELEASE",
    "VINTAGES",
    "VINTAGE_CHUNK_SIZE",
    "Chunk",
    "chunk_windows",
    "dumps",
    "join_chunks",
    "load_schema",
    "release_calendar_document",
    "schema_path",
    "series_release_document",
    "uncovered_vintage_dates",
    "vintages_document",
]
