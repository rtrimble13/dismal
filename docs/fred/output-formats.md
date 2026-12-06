# Output formats and schemas

Every record-producing command supports `--format json|jsonl|csv|parquet|table`
and `--output PATH`. The same records feed all formats; only the encoding
changes. `--columns` projects and orders columns identically in every format.

## Default format

| stdout is | default |
| --- | --- |
| a terminal | `table` |
| a pipe or file | `json` |

Override with `FRED_FORMAT` or `--format`. Automations should pass `--format`
explicitly.

## Long layout (default for `dismal fred data`)

One row per (series, date). Core columns, always first and in this order:

| Column | Type (JSON / Parquet) | Description |
| --- | --- | --- |
| `series_id` | string | FRED series id, upper-case |
| `date` | ISO date string / `date32` | Observation date: the first day of the period for monthly, quarterly and annual series, the actual day for daily and weekly ones |
| `value` | number or null / `double` | Observation after any `--units` transformation; `null` where FRED reports `.` |

Optional columns, appended in this order when requested:

| Flag | Columns |
| --- | --- |
| `--as-of` | `realtime_start`, `realtime_end` (ISO dates): the period during which this value was the published one; `9999-12-31` means "still current" |
| `--meta` | `title`, `units`, `frequency`, `seasonal_adjustment` (short code: `SA`, `NSA`, `SAAR`), `last_updated` |

Rows are sorted by date per series; `--descending` reverses. Series appear in
the order requested.

## Wide layout (`--layout wide`)

One row per date, one column per series id:

```
date, <SERIES_ID_1>, <SERIES_ID_2>, ...
```

Missing values are `null`/empty. Mixing frequencies produces rows for every
distinct date (a daily series next to a monthly one leaves the monthly column
empty on most days; use `--frequency` to align them). Metadata and vintage
columns are not available in wide layout.

## Formats

### `json`

A pretty-printed array of objects. Dates are ISO strings.

```json
[
  {
    "series_id": "UNRATE",
    "date": "2024-03-01",
    "value": 3.8
  }
]
```

### `jsonl`

One compact JSON object per line; ideal for streaming into `jq` or appending to
files.

### `csv`

RFC 4180 with a header row and `\n` line endings. Booleans are `true`/`false`,
nulls are empty strings, lists/dicts are JSON strings.

### `parquet`

Snappy-compressed, one row group. Types: strings as `string`, integers as
`int64`, floats as `double`, booleans as `bool`, dates as `date32[day]`;
columns that are entirely null are `string`. Writing to stdout emits the binary
file (`dismal fred data ... -f parquet > x.parquet`).

### `table`

A box-drawn table (rich). Colour only when stdout is a terminal and `NO_COLOR`
is unset. When piped, the table is rendered at its natural width with no ANSI
escapes. Intended for people, not parsers.

## `--raw`

Bypasses record flattening and prints the request parameters, any messages,
and each series' observations with their original string values (close to
the API's own shape, with the key removed):

```json
{
  "params": {"observation_start": "2024-11-01", "observation_end": "2024-12-31", "units": "pc1"},
  "messages": [],
  "series": [
    {
      "series_id": "UNRATE",
      "count": 2,
      "observations": [
        {"realtime_start": "2026-10-25", "realtime_end": "2026-10-25", "date": "2024-11-01", "value": "4.2"},
        {"realtime_start": "2026-10-25", "realtime_end": "2026-10-25", "date": "2024-12-01", "value": "4.1"}
      ]
    }
  ]
}
```

## Contract documents (ADR 0022)

Three commands emit, with `--format json`, a versioned document that a program
can land as it is ([ADR 0022](../adr/0022-fred-full-vintage-and-release-calendar-output.md)).
Each names itself by `contract` and an integer `contract_version`, carries the
`dismal_version` that wrote it, and ships a JSON Schema (Draft 2020-12) inside
the package:

| Command | `contract` | Version | Schema |
| --- | --- | --- | --- |
| `dismal fred data ID --vintages all`, or `--realtime-start D [--realtime-end D]` | `dismal.fred.vintages` | 1 | `src/dismal/fred/schemas/vintages.v1.schema.json` |
| `dismal fred series release ID` | `dismal.fred.series_release` | 1 | `src/dismal/fred/schemas/series_release.v1.schema.json` |
| `dismal fred releases calendar RELEASE_ID --start D --end D` | `dismal.fred.release_calendar` | 1 | `src/dismal/fred/schemas/release_calendar.v1.schema.json` |

From Python, `dismal.fred.contracts.schema_path(contract)` gives the installed
schema's path.

Rules every document keeps:

- **Values are FRED's text.** An observation's `value` is the string FRED sent,
  such as `"4.1"` or `"."` (FRED's mark for a missing value), never a JSON
  number: no value passes through a float. Dates are ISO strings; counts are
  integers.
- **The same responses give the same bytes.** A document holds no wall-clock
  time and no key; keys are written in a fixed order, UTF-8 whatever the
  locale, with one trailing newline. No command here fills in a date from
  today's: an omitted bound is FRED's own first or last real-time date
  (`1776-07-04`, `9999-12-31`), and the calendar takes both bounds or refuses.
- **Within a version, fields are only added**, each optional; readers ignore
  fields they do not know. Removing, renaming or retyping a field, or changing
  what one means, is a new `contract_version`, and a major release: the version
  gate (`scripts/check_version.py`) fails a pull request that changes a
  schema's `contract_version` without one.
- **Rows are refused, not repaired.** A row without a date, with an unparseable
  date or without a value, a response whose count disagrees with its rows, or
  one that echoes an `output_type` other than 1, stops the command with exit 3
  and nothing on stdout.

### `dismal.fred.vintages` v1

Every ALFRED real-time period of one series in a real-time window, from
`output_type=1` (ADR 0022 §3), asked for in chunks of vintage dates (§5):

| Field | Meaning |
| --- | --- |
| `series_id` | the id, upper-case |
| `request` | `endpoint` (`series/observations`), `output_type` (1), the real-time window, the observation window (`null` when not given), `units` (`lin`) |
| `vintage_dates` | every vintage date of the series inside the window, ascending |
| `chunks` | one object per real-time window dismal asked for: its bounds, how many vintage dates it covers, the requests it took (pages), the rows it returned, how many rows were rejoined with the previous chunk (`joined_rows`), and FRED's response fields other than the rows, keys sorted |
| `messages` | what dismal noticed: with an observation window, a vintage date that starts no row is listed here (§5); without one it stops the command, exit 3 (measured in issue #4) |
| `observations` | `date`, `realtime_start`, `realtime_end`, `value` (text); sorted by date, then real-time start. `realtime_end` `9999-12-31` means "still current" |

A period that runs across a boundary dismal chose between two chunks comes
back as two rows; they are rejoined into one (§5). A period that runs across a
boundary of the window the caller gave is kept as FRED clipped it, and the
request records that window. With `--format csv|jsonl|parquet|table` the same
rows are emitted as records (`series_id, date, value, realtime_start,
realtime_end`, `value` as text) without the document around them.

### `dismal.fred.series_release` v1

The release or releases that publish a series over a real-time window (§7):
`series_id`, `request` (`series/release` and the window), and `releases`, each
with `id`, `name`, `press_release`, `link` (`null` only where FRED sent none),
`realtime_start` and `realtime_end`, sorted by real-time start. A series that
moved between releases has a row for each. Other formats emit the rows with a
leading `series_id`.

### `dismal.fred.release_calendar` v1

One release's dates in a window (§8): `release_id`, `request` (`release/dates`,
the window, `include_release_dates_with_no_data: true`, `sort_order: asc`),
`filtered_by`, `messages` and `release_dates` (`release_id`, `date`), sorted
and not de-duplicated. `filtered_by` says who kept the dates to the window:
`fred` (the window was sent as the real-time parameters, and a date returned
outside it stops the command) or `dismal` (the release's whole list was asked
for and dismal kept the window's dates, saying so in `messages`). Which one
dismal uses is settled by the keyed probe, issue #4; it is `fred` until then.
Other formats emit `release_id, date`.

## Other commands

| Command | Columns |
| --- | --- |
| `search` | `kind, id, title, score, frequency, seasonal, units, source` |
| `series info`, `series search`, `series updates`, `releases series`, `categories series` | `id, title, frequency, units, seasonal_adjustment, observation_start, observation_end, last_updated, popularity` (+ `notes` with `--notes` on `series info`) |
| `series vintages` | `series_id, vintage_date` |
| `series release` | `series_id, id, name, press_release, link, realtime_start, realtime_end` (JSON: the `dismal.fred.series_release` document) |
| `releases` | `id, name, press_release, link` (+ `score` with `--query`) |
| `releases dates` | `date, release_id, release_name` |
| `releases calendar` | `release_id, date` (JSON: the `dismal.fred.release_calendar` document) |
| `categories`, `categories children` | `id, name, parent_id` (+ `score` with `--query`) |
| `cache info` | `file, bytes` |

`config`, `doctor` and `releases show` always print JSON objects.
