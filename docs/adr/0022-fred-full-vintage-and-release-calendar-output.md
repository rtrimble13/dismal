# 0022. FRED: full-vintage and release-calendar output

Date: 2026-12-06
Status: accepted (Gate B, 2026-12-06)

## Context

fafnir will store U.S. economic indicators with every vintage and read them point
in time (Operation Fafnir: Economic Indicators; fafnir's
`doc/plans/indicators-decision-brief.md`, Gate A Q3 and Q8). It reaches FRED only
by running `dismal` (fafnir ADR 0027). Its loader needs, per series, every ALFRED
real-time period: each value with the dates between which it was the published
one. It also needs to know which release publishes a series and when that release
comes out.

dismal has the pieces in its library and almost none on its command line:

- `FREDClient.observations()` accepts `realtime_start`, `realtime_end` and
  `output_type` and pages at 100,000 rows (`src/dismal/fred/client.py:252-303`),
  but the CLI exposes only `--as-of`, which sets `realtime_start = realtime_end`
  ([ADR 0018](0018-fred-server-side-windows-transformations-vintages.md)).
- `Observation.from_api` reads only `date` and `value`
  (`src/dismal/fred/models.py:54-66`), and a row whose date does not parse is
  dropped without a word (`models.py:56-58`, `client.py:298-300`).
- Nothing wraps `/series/release` or the per-release `/release/dates`;
  `releases dates` asks `/releases/dates` (every release) over `--days N` counted
  from today's date (`src/dismal/fred/cli/discover.py:442-470`).
- `--raw` is dismal's re-serialisation, not the API's document: FRED's response
  metadata is dropped (`models.py:184-198`). ADR 0018's last consequence, "`--raw`
  is close to the API's bytes", overstates it. Normal records hold `value` as a
  float (`src/dismal/fred/records.py:50`).

What FRED says (each labelled):

- `series/observations`: `output_type` 1 is "Observations by Real-Time Period"; 2
  and 3 are observations by vintage date (all, or new and revised only); 4 is
  "Initial Release Only". For types 2 and 3, field names start with the series id
  (stated for XML attribute names). `realtime_start` and `realtime_end` default
  to today's date. `limit` is at most 100,000. A query "will be limited to a
  specific number of vintage dates depending on the series_id, file_type and
  output_type", 2,000 for JSON in the general case. **DOCUMENTED** (FRED API
  reference, read 2026-12-06).
- Whether that cap applies to an `output_type=1` request over a real-time range,
  and whether a request beyond it fails or is silently cut short, is
  **UNVERIFIED**: this repository's sessions have had no FRED key. What was
  **MEASURED** is that ALFRED's keyless graph download, a website and not the
  API, truncates at 12 vintages a request (fafnir's
  `doc/plans/indicators-current-state.md`, Measurements). Three approved core
  series have more than 2,000 vintages: T10Y3M 3,174, T10YFF 3,172, BAA10Y 3,013
  (MEASURED from ALFRED's vintage lists).
- FRED reports a period's `realtime_start` and `realtime_end` clipped to the
  requested window: dismal's own example of a current-vintage request shows
  today's date in both ([fred/output-formats.md](../fred/output-formats.md#--raw)).
  For a range rather than a single day, **UNVERIFIED**.
- `"."` is FRED's marker for a missing value. dismal's `parse_value` and fafnir's
  rate loader already treat it so; FRED's observations page does not say it.
  Observed, not DOCUMENTED.
- `/series/release` returns the release of a series, with `id`, `name`,
  `press_release`, `link`, `realtime_start`, `realtime_end`; its real-time
  parameters default to today's date. **DOCUMENTED.**
- `/release/dates` returns the release dates of one `release_id`; its real-time
  parameters default to `1776-07-04` and `9999-12-31`; `limit` is at most 10,000;
  `include_release_dates_with_no_data` defaults to false, which "excludes future
  release dates which may be available in the FRED release calendar"; and release
  dates "do not necessarily represent when data will be available" on FRED or
  ALFRED. **DOCUMENTED.** Whether the real-time parameters bound the dates listed,
  as they do for `/releases/dates`, is **UNVERIFIED**.
- 120 requests a minute per key: DOCUMENTED in dismal (`client.py:72-74`); the live
  figure is UNVERIFIED.

## Decision

1. **The CLI shape.** The vintage mode is a mode of `dismal fred data`, where
   ADR 0018 put `--as-of`; the two lookups sit beside their discovery commands.

   ```bash
   dismal fred data SERIES_ID --vintages all --format json
   dismal fred data SERIES_ID --realtime-start D [--realtime-end D] --format json
   dismal fred series release SERIES_ID [--realtime-start D --realtime-end D] --format json
   dismal fred releases calendar RELEASE_ID --start D --end D --format json
   ```

   - `--vintages all` is `--realtime-start 1776-07-04 --realtime-end 9999-12-31`.
     `--realtime-end` defaults to `9999-12-31`. No real-time bound is ever taken
     from today's date.
   - The vintage mode takes one series per call; `--start/--end` bound the
     observation dates, as elsewhere. Refused as usage errors (exit 2): a second
     series, `--as-of`, `--latest`, `--years`, `--units` other than `lin`,
     `--frequency`, `--aggregation`, `--layout wide`, `--raw`, `--meta`, and an
     end before its start. FRED's transformations within a vintage are fafnir's
     to compute on read; the series metadata is `series info`'s.
   - `releases calendar` uses `--start/--end`, the date bounds every dismal source
     uses, and both are required. The existing `releases dates --days N` is
     unchanged, for people.
   - `--format json` emits the contract documents below. Other formats emit the
     same rows for people (in the vintage mode with `value` as text), and are not
     contracts.

2. **Why `--as-of` is not enough.** It returns one date's view per request. All
   vintages through it would cost one request per vintage date (PAYEMS 862,
   T10Y3M 3,174; MEASURED), about 27 minutes of FRED's documented quota for T10Y3M
   alone, against one or a few requests here. It reports each row's real-time
   period clipped to that one day, so the date a value was first published, which
   is the availability date fafnir needs, is not in the answer and would have to
   be inferred by comparing snapshots. Snapshots are also bulky: PAYEMS is 528,176
   snapshot rows against 13,697 real-time periods (MEASURED). And its records hold
   floats, while `--raw` drops FRED's metadata. `--as-of` stays as it is.

3. **`output_type=1` only.** The vintage mode always sends `output_type=1`.
   `FREDClient.observations()` raises `ValueError` for any `output_type` other
   than `None` or `1`, and the CLI has no flag for it, until a type is parsed,
   fixture-tested and released (a minor release, with its own contract version if
   it changes the document). A FRED row with no `value` field, or with no date or
   an unparseable one, stops the command with a `FREDAPIError` (exit 3) naming the
   series and the row. Nothing on this path returns a null or skips a row it did
   not understand.

4. **Real-time fields and raw values.** Every row carries `date`,
   `realtime_start`, `realtime_end` and `value`, as FRED sent them. `9999-12-31`
   in `realtime_end` means the value is current. `value` is FRED's text: `"."`
   stays `"."`, distinct from `"0"` and from a missing field, and no float is
   computed anywhere on this path. Rows are sorted by `date`, then
   `realtime_start`. A row whose `realtime_start` equals the requested
   `realtime_start` may have begun earlier (the clipping above); the document
   names the window so a reader can tell, and what to do about it is the reader's
   rule (fafnir's vintage standard, its ADR 0032).

5. **Chunking by vintage date.** dismal first asks `/series/vintagedates` for the
   window (paged, as `vintage_dates()` already does). If the window holds no more
   vintage dates than the chunk size, one window is requested. Otherwise the
   vintage dates are cut into consecutive groups of at most the chunk size; chunk
   *k* runs from its group's first vintage date (the window's start, for the
   first) to the day before the next group's first vintage date (the window's
   end, for the last). Each chunk is paged at 100,000 rows.
   - The chunk size is 1,000 until the keyed probe
     ([#4](https://github.com/rtrimble13/dismal/issues/4)) measures the real limit.
     1,000 is a choice: half FRED's documented 2,000.
   - Where a chunk boundary clips a period, the period comes back as two rows: one
     in chunk *k* ending on its last day, one in chunk *k+1* starting on its first
     day, same `date`, same `value`. dismal joins such a pair into one row. Two rows
     whose values differ are two periods and are kept. Joins happen only at
     boundaries dismal made, never at the edges of the window the caller asked
     for, and each chunk records how many rows it joined.
   - After the join, every vintage date in the window should start at least one
     row. If the probe confirms that rule on the pilot series, a vintage date that
     starts no row fails the command (exit 3) and names the date; until then such
     dates are listed in `messages`. This is also what catches a silent
     truncation.

6. **The vintages document**, contract `dismal.fred.vintages`, version 1. The
   example is synthetic.

   ```json
   {
     "contract": "dismal.fred.vintages",
     "contract_version": 1,
     "dismal_version": "0.2.0",
     "series_id": "TESTM1",
     "request": {
       "endpoint": "series/observations",
       "output_type": 1,
       "realtime_start": "1776-07-04",
       "realtime_end": "9999-12-31",
       "observation_start": null,
       "observation_end": null,
       "units": "lin"
     },
     "vintage_dates": ["2020-02-07", "2020-03-06"],
     "chunks": [
       {
         "realtime_start": "1776-07-04",
         "realtime_end": "9999-12-31",
         "vintage_dates": 2,
         "requests": 1,
         "rows": 3,
         "joined_rows": 0,
         "response": {"realtime_start": "1776-07-04", "realtime_end": "9999-12-31",
                      "units": "lin", "output_type": 1, "count": 3}
       }
     ],
     "messages": [],
     "observations": [
       {"date": "2020-01-01", "realtime_start": "2020-02-07", "realtime_end": "2020-03-05", "value": "100.0"},
       {"date": "2020-01-01", "realtime_start": "2020-03-06", "realtime_end": "9999-12-31", "value": "100.2"},
       {"date": "2020-02-01", "realtime_start": "2020-03-06", "realtime_end": "9999-12-31", "value": "."}
     ]
   }
   ```

   `chunks[].response` is the metadata of the chunk's first page as FRED sent it,
   without `observations`. The document holds no wall-clock time and no key; the
   same FRED responses give the same bytes (fixed key order, UTF-8, one trailing
   newline). The consumer records when it ran.

7. **The series-release document**, `dismal.fred.series_release`, version 1:
   `contract`, `contract_version`, `dismal_version`, `series_id`, `request`
   (endpoint and the real-time window sent) and `releases`, a list of FRED's
   release rows (`id`, `name`, `press_release`, `link`, `realtime_start`,
   `realtime_end`), every row kept. The window is always sent: the full range by
   default, never FRED's today's-date default, so the answer does not depend on
   the day it is asked. Whether a series that moved between releases returns more
   than one row is UNVERIFIED; if it does, all are listed.

8. **The release-calendar document**, `dismal.fred.release_calendar`, version 1:
   `contract`, `contract_version`, `dismal_version`, `release_id`, `request`
   (endpoint, `realtime_start` and `realtime_end` from `--start/--end`,
   `include_release_dates_with_no_data: true`, `sort_order: "asc"`),
   `filtered_by`, `messages` and `release_dates` (`release_id`, `date`). Dates
   with no data are included because that is how FRED lists scheduled future
   dates. If the probe shows the real-time parameters do not bound the dates
   listed, dismal requests the release's whole list and keeps the window's dates
   itself, and `filtered_by` says `"dismal"` instead of `"fred"`, a stated
   departure from ADR 0018's rule that windows are the API's job. FRED's dates
   carry no time of day and, by FRED's own note, are a schedule rather than a
   guarantee of availability; a release time and the availability rule are
   fafnir's.

9. **Contract versioning.** Each document names its `contract` and an integer
   `contract_version`. Within a version, fields are only added, every addition is
   optional, and readers ignore fields they do not know. Removing, renaming or
   retyping a field, or changing what one means, is a new `contract_version` and a
   major dismal release, which ADR 0021's version gate enforces. dismal emits one
   version of each contract. Each has a JSON Schema in the package
   (`src/dismal/fred/schemas/vintages.v1.schema.json`,
   `series_release.v1.schema.json`, `release_calendar.v1.schema.json`), so a
   reader can validate against the installed copy. Today's `--raw` shape is not
   one of these contracts, but fafnir's rate loader parses it, so a test freezes
   it.

10. **Contract tests on synthetic recorded fixtures.** FRED-shaped responses,
    written by hand with invented series ids and values, are replayed through the
    test suite's fake API (`tests/fred/conftest.py`). Each produces a document that
    must equal a committed expected file byte for byte and validate against its
    schema. They cover revisions, an open period, `"."`, a chunked series with a
    joined boundary and an unjoined one, a clipped window, a truncated response,
    and each malformed row of §3. No response fetched from FRED is committed:
    FRED's terms govern its data. CI needs no key.

11. **What this is not.** dismal stores nothing: observations are never cached
    ([ADR 0020](0020-fred-discovery-through-the-api.md)), and nothing is written but
    the document. It knows nothing of the warehouse: no tables, registry,
    availability rule, next-session rule, lag rule, panel or composite. It does
    not compute vintages by comparing snapshots, and it does not pace requests
    ([ADR 0019](0019-fred-per-series-requests-pagination-retries.md)); the caller
    does.

## Consequences

- fafnir's loader runs one command per series and lands the document as it is;
  the nightly update asks `--realtime-start` from its watermark. `duk macro`'s
  vendor mode gets an as-of read as `--realtime-start D --realtime-end D`, with
  `D` supplied by `duk`.
- A series costs one `vintagedates` request plus one request per chunk and page:
  one or two for most series, about five for a daily spread at 1,000 vintage dates
  a chunk.
- The chunk size and the coverage rule rest on a measurement not yet made. Until
  the keyed probe runs, both are stated as UNVERIFIED, and v0.2.0 does not merge
  before it.
- The FRED Python API changes: `observations()` refuses `output_type` 2 to 4, and
  malformed rows raise instead of vanishing.
- New commands and flags make this a minor release (proposed v0.2.0); breaking a
  contract later is a major.
- ADR 0018's statement that `--raw` is close to the API's bytes is corrected here:
  neither `--raw` nor these documents are FRED's bytes. They are dismal's
  documents, defined by their schemas, that keep FRED's text values and, in the
  vintage document, its response metadata.
