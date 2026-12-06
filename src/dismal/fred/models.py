"""Typed representations of FRED API responses.

Two families live here. The records of ``dismal fred data`` and the discovery
commands parse FRED's text into Python values (``Observation.value`` is a float).
The rows of the contract documents (``VintageRow``, ``SeriesRelease``; ADR 0022)
keep FRED's text exactly and are parsed strictly: a row they do not understand
raises :class:`MalformedRowError` rather than vanishing or turning into a null.
"""

from __future__ import annotations

import datetime as _dt
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


class MalformedRowError(ValueError):
    """A row of a FRED response lacks a field it must have, or holds one that does not parse.

    The client re-raises it as :class:`~dismal.fred.errors.FREDMalformedResponseError`
    (exit 3), naming the series or release and the row's position.
    """


#: A date exactly as FRED writes one; the contract documents keep FRED's text.
ISO_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
#: A value as FRED writes one: a plain decimal, or ``.`` for a missing value. Kept
#: as text on the contract path (ADR 0022 §4); anything else stops the command.
VALUE_TEXT = re.compile(r"^(\.|-?[0-9]+(\.[0-9]+)?)$")


def strict_date(raw: Any, field_name: str) -> _dt.date:
    """``raw`` as a date, if it is exactly ``YYYY-MM-DD`` text; otherwise raise."""
    if raw is None:
        raise MalformedRowError(f"no {field_name!r} field")
    if not isinstance(raw, str) or not ISO_DATE.match(raw):
        raise MalformedRowError(f"{field_name!r} is {raw!r}, not a YYYY-MM-DD date")
    try:
        return _dt.date.fromisoformat(raw)
    except ValueError as exc:
        raise MalformedRowError(f"{field_name!r} is {raw!r}, not a calendar date") from exc


def parse_value(raw: Any) -> float | None:
    """Convert the API's string value to a float; ``.`` (missing) and blanks become ``None``."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    text = str(raw).strip().replace(",", "")
    if text in {"", ".", "-", "NA", "N/A", "n/a"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_date(raw: Any) -> _dt.date | None:
    if raw in (None, ""):
        return None
    try:
        return _dt.date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _int(raw: Any) -> int | None:
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


@dataclass
class Observation:
    """One data point of a series."""

    date: _dt.date
    raw_value: str
    value: float | None
    realtime_start: _dt.date | None = None
    realtime_end: _dt.date | None = None

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> Observation:
        """Parse one row of ``series/observations``.

        A row without a ``date``, with a date that does not parse, or without a
        ``value`` field raises :class:`MalformedRowError`; it is never dropped
        (ADR 0022 §3). ``"."`` is a value: FRED's marker for a missing one.
        """
        if raw.get("date") is None:
            raise MalformedRowError("no 'date' field")
        d = parse_date(raw.get("date"))
        if d is None:
            raise MalformedRowError(f"'date' is {raw.get('date')!r}, not a date")
        if "value" not in raw or raw.get("value") is None:
            raise MalformedRowError("no 'value' field")
        raw_value = str(raw.get("value"))
        return cls(
            date=d,
            raw_value=raw_value,
            value=parse_value(raw_value),
            realtime_start=parse_date(raw.get("realtime_start")),
            realtime_end=parse_date(raw.get("realtime_end")),
        )

    def to_api_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.realtime_start:
            out["realtime_start"] = self.realtime_start.isoformat()
        if self.realtime_end:
            out["realtime_end"] = self.realtime_end.isoformat()
        out["date"] = self.date.isoformat()
        out["value"] = self.raw_value
        return out


@dataclass(frozen=True)
class VintageRow:
    """One ALFRED real-time period of one observation, as FRED's text (ADR 0022 §4).

    ``value`` is FRED's text: ``"."`` stays ``"."``, and no float is computed.
    ``realtime_end`` of ``9999-12-31`` means the value is current.
    """

    date: _dt.date
    realtime_start: _dt.date
    realtime_end: _dt.date
    value: str

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> VintageRow:
        """Parse one ``output_type=1`` row strictly; raise :class:`MalformedRowError`."""
        if not isinstance(raw, Mapping):
            raise MalformedRowError(f"the row is {type(raw).__name__}, not an object")
        d = strict_date(raw.get("date"), "date")
        start = strict_date(raw.get("realtime_start"), "realtime_start")
        end = strict_date(raw.get("realtime_end"), "realtime_end")
        if "value" not in raw:
            raise MalformedRowError("no 'value' field")
        value = raw["value"]
        if not isinstance(value, str):
            raise MalformedRowError(f"'value' is {value!r}, not FRED's text")
        if not VALUE_TEXT.match(value):
            raise MalformedRowError(f"'value' is {value!r}, neither a decimal nor '.'")
        if end < start:
            raise MalformedRowError(f"realtime_end {end} precedes realtime_start {start}")
        return cls(date=d, realtime_start=start, realtime_end=end, value=value)

    def to_dict(self) -> dict[str, str]:
        return {
            "date": self.date.isoformat(),
            "realtime_start": self.realtime_start.isoformat(),
            "realtime_end": self.realtime_end.isoformat(),
            "value": self.value,
        }


@dataclass(frozen=True)
class SeriesRelease:
    """One row of ``/series/release``: a release that publishes a series, and when."""

    id: int
    name: str
    press_release: bool
    link: str | None
    realtime_start: _dt.date
    realtime_end: _dt.date

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> SeriesRelease:
        """Parse one row strictly; ``link`` is ``None`` only where FRED sent none."""
        if not isinstance(raw, Mapping):
            raise MalformedRowError(f"the row is {type(raw).__name__}, not an object")
        rid = raw.get("id")
        if not isinstance(rid, int) or isinstance(rid, bool) or rid <= 0:
            raise MalformedRowError(f"'id' is {rid!r}, not a release id")
        name = raw.get("name")
        if not isinstance(name, str) or not name:
            raise MalformedRowError(f"'name' is {name!r}, not a release name")
        press = raw.get("press_release")
        if not isinstance(press, bool):
            raise MalformedRowError(f"'press_release' is {press!r}, not true or false")
        link = raw.get("link")
        if link is not None and not isinstance(link, str):
            raise MalformedRowError(f"'link' is {link!r}, not text")
        return cls(
            id=rid,
            name=name,
            press_release=press,
            link=link,
            realtime_start=strict_date(raw.get("realtime_start"), "realtime_start"),
            realtime_end=strict_date(raw.get("realtime_end"), "realtime_end"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "press_release": self.press_release,
            "link": self.link,
            "realtime_start": self.realtime_start.isoformat(),
            "realtime_end": self.realtime_end.isoformat(),
        }


@dataclass(frozen=True)
class SeriesInfo:
    """Metadata of a series (the ``series`` endpoint and search results)."""

    id: str
    title: str = ""
    observation_start: _dt.date | None = None
    observation_end: _dt.date | None = None
    frequency: str = ""
    frequency_short: str = ""
    units: str = ""
    units_short: str = ""
    seasonal_adjustment: str = ""
    seasonal_adjustment_short: str = ""
    last_updated: str = ""
    popularity: int | None = None
    group_popularity: int | None = None
    notes: str = ""
    realtime_start: _dt.date | None = None
    realtime_end: _dt.date | None = None

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> SeriesInfo:
        return cls(
            id=str(raw.get("id", "")).strip().upper(),
            title=str(raw.get("title", "") or ""),
            observation_start=parse_date(raw.get("observation_start")),
            observation_end=parse_date(raw.get("observation_end")),
            frequency=str(raw.get("frequency", "") or ""),
            frequency_short=str(raw.get("frequency_short", "") or ""),
            units=str(raw.get("units", "") or ""),
            units_short=str(raw.get("units_short", "") or ""),
            seasonal_adjustment=str(raw.get("seasonal_adjustment", "") or ""),
            seasonal_adjustment_short=str(raw.get("seasonal_adjustment_short", "") or ""),
            last_updated=str(raw.get("last_updated", "") or ""),
            popularity=_int(raw.get("popularity")),
            group_popularity=_int(raw.get("group_popularity")),
            notes=str(raw.get("notes", "") or ""),
            realtime_start=parse_date(raw.get("realtime_start")),
            realtime_end=parse_date(raw.get("realtime_end")),
        )

    def to_record(self, *, include_notes: bool = False) -> dict[str, Any]:
        rec: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "frequency": self.frequency,
            "units": self.units,
            "seasonal_adjustment": self.seasonal_adjustment_short or self.seasonal_adjustment,
            "observation_start": self.observation_start,
            "observation_end": self.observation_end,
            "last_updated": self.last_updated,
            "popularity": self.popularity,
        }
        if include_notes:
            rec["notes"] = self.notes
        return rec


@dataclass
class Series:
    """A FRED time series with optional metadata."""

    series_id: str
    data: list[Observation] = field(default_factory=list)
    info: SeriesInfo | None = None

    @property
    def title(self) -> str | None:
        return self.info.title if self.info and self.info.title else None

    def merge(self, other: Series) -> None:
        """Merge observations from ``other`` (same series) without duplicates."""
        seen = {(o.date, o.realtime_start) for o in self.data}
        for obs in other.data:
            key = (obs.date, obs.realtime_start)
            if key not in seen:
                self.data.append(obs)
                seen.add(key)
        if other.info and not self.info:
            self.info = other.info

    def sort(self) -> None:
        self.data.sort(key=lambda o: (o.date, o.realtime_start or _dt.date.min))

    @property
    def latest(self) -> Observation | None:
        return self.data[-1] if self.data else None


@dataclass
class DataResponse:
    """Normalised result of one logical data request (one HTTP call per series)."""

    series: list[Series] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    request_count: int = 0
    params: dict[str, str] = field(default_factory=dict)

    def get(self, series_id: str) -> Series | None:
        for s in self.series:
            if s.series_id == series_id:
                return s
        return None

    def to_api_dict(self) -> dict[str, Any]:
        """Re-serialise close to the API's shape (used by ``--raw``); the key is never included."""
        return {
            "params": dict(self.params),
            "messages": list(self.messages),
            "series": [
                {
                    "series_id": s.series_id,
                    **({"info": s.info.to_record(include_notes=True)} if s.info else {}),
                    "count": len(s.data),
                    "observations": [o.to_api_dict() for o in s.data],
                }
                for s in self.series
            ],
        }


@dataclass(frozen=True)
class Release:
    id: int
    name: str
    press_release: bool = False
    link: str = ""
    notes: str = ""

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> Release:
        return cls(
            id=_int(raw.get("id")) or 0,
            name=str(raw.get("name", "") or ""),
            press_release=bool(raw.get("press_release", False)),
            link=str(raw.get("link", "") or ""),
            notes=str(raw.get("notes", "") or ""),
        )

    def to_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "press_release": self.press_release,
            "link": self.link,
        }


@dataclass(frozen=True)
class ReleaseDate:
    release_id: int
    release_name: str
    date: _dt.date

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> ReleaseDate:
        """Parse one row of ``/releases/dates`` or ``/release/dates``.

        A row without a positive integer ``release_id``, or without a
        ``YYYY-MM-DD`` ``date``, raises :class:`MalformedRowError`: a missing id
        is never read as ``0`` (ADR 0022 §3).
        """
        if not isinstance(raw, Mapping):
            raise MalformedRowError(f"the row is {type(raw).__name__}, not an object")
        rid = raw.get("release_id")
        if isinstance(rid, str) and rid.isdigit():
            rid = int(rid)
        if not isinstance(rid, int) or isinstance(rid, bool) or rid <= 0:
            raise MalformedRowError(f"'release_id' is {rid!r}, not a release id")
        return cls(
            release_id=rid,
            release_name=str(raw.get("release_name", "") or ""),
            date=strict_date(raw.get("date"), "date"),
        )

    def to_record(self) -> dict[str, Any]:
        return {"date": self.date, "release_id": self.release_id, "release_name": self.release_name}


@dataclass(frozen=True)
class Category:
    id: int
    name: str
    parent_id: int | None = None

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> Category:
        return cls(
            id=_int(raw.get("id")) or 0,
            name=str(raw.get("name", "") or ""),
            parent_id=_int(raw.get("parent_id")),
        )

    def to_record(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "parent_id": self.parent_id}


@dataclass(frozen=True)
class Source:
    id: int
    name: str
    link: str = ""

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> Source:
        return cls(
            id=_int(raw.get("id")) or 0,
            name=str(raw.get("name", "") or ""),
            link=str(raw.get("link", "") or ""),
        )

    def to_record(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "link": self.link}
