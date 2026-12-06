# Roadmap: economic indicators (Operation Fafnir)

- Status: **proposed**, awaiting the owner's Gate B approval. Nothing here is built,
  and no issue, label or milestone has been created. ADR numbers are proposed and are
  claimed when their pull request merges.
- Date: 2026-12-06.
- Decisions it follows: the Gate A table of fafnir's
  `doc/plans/indicators-decision-brief.md` (rtrimble13/fafnir), in particular Q3 (a
  full-vintage dismal mode), Q10 (FRED first; BLS and BEA only where FRED lacks a
  series, and as a cross-check) and Q13 (dismal adopts release-on-merge).
- ADRs proposed with it: [0021](adr/0021-every-version-on-main-is-a-release.md)
  (every version on main is a release; supersedes 0006 on acceptance) and
  [0022](adr/0022-fred-full-vintage-and-release-calendar-output.md) (FRED: full-vintage
  and release-calendar output).

## Contents

- [Why dismal is in this effort](#why-dismal-is-in-this-effort)
- [Where dismal stands](#where-dismal-stands)
- [Milestone EI-1 in detail](#milestone-ei-1-in-detail)
- [How dismal supports later milestones](#how-dismal-supports-later-milestones)
- [Exit checks](#exit-checks)
- [Dependencies on fafnir milestones](#dependencies-on-fafnir-milestones)
- [Who does what](#who-does-what)
- [Risks](#risks)
- [Draft issues](#draft-issues)

Vendor claims are labelled **DOCUMENTED** (the vendor's own reference says so),
**MEASURED** (observed and recorded) or **UNVERIFIED** (believed, not checked).

## Why dismal is in this effort

Operation Fafnir: Economic Indicators stores U.S. leading, coincident and lagging
indicators in the fafnir warehouse with every vintage, read point in time. fafnir keeps
no client of its own for FRED, BLS or BEA: it runs the `dismal` command (fafnir ADR
0027), and Gate A kept that path (Q3). So fafnir's loader, its `duk macro` vendor modes
and its lineage all depend on what dismal can emit and on a dismal version fafnir can
pin. dismal stays a client: it stores nothing and knows nothing about the warehouse.

## Where dismal stands

What the Phase 0 survey found (fafnir's `doc/plans/indicators-current-state.md`, the
dismal section), checked again against this repository at `ae52e2a`:

| Finding | Evidence |
|---|---|
| The library can ask FRED for a real-time range (`realtime_start`, `realtime_end`, `output_type`) and pages at 100,000 rows | `src/dismal/fred/client.py:252-303` |
| The CLI exposes only `--as-of`, which sets `realtime_start = realtime_end` | `src/dismal/fred/client.py:345-362`; [ADR 0018](adr/0018-fred-server-side-windows-transformations-vintages.md) |
| `Observation.from_api` reads only `date` and `value` | `src/dismal/fred/models.py:54-66` |
| A row without a parseable date is dropped without a word | `src/dismal/fred/models.py:56-58`, `src/dismal/fred/client.py:298-300` |
| No command maps a series to its release; `releases dates` asks `/releases/dates` (every release) over `--days N` counted from today's date | `src/dismal/fred/cli/discover.py:442-470`, `src/dismal/fred/client.py:476-506,547` |
| `--raw` is dismal's own re-serialisation, not the API's document; normal records hold `value` as a float | `src/dismal/fred/models.py:184-198`, `src/dismal/fred/records.py:50` |
| The version comes from git tags (hatch-vcs), releases are cut by hand, and no tag exists, so an install reports a development version (`0.0.1.devN`) | `pyproject.toml:63-74`; [ADR 0006](adr/0006-version-from-git-tags.md); [releasing.md](releasing.md) |
| No output contract and no contract tests; shapes are asserted ad hoc in CLI tests | `tests/fred/test_cli.py` |
| API keys come only from the environment | [ADR 0003](adr/0003-api-key-from-environment.md) |
| fafnir already parses `dismal fred data --raw` for the Treasury rates | fafnir `src/fafnir/sources/fred.py:1-22` |

## Milestone EI-1 in detail

EI-1 is dismal's whole share of the first phase. It has seven parts. The first, the
release process, comes first because everything after it is a release fafnir pins.

### 1. Release-on-merge (ADR 0021)

The version becomes one constant in source, `__version__` in
`src/dismal/__init__.py`. A pull request that changes what ships (`src/` or
`pyproject.toml`) raises it, and a CI gate holds it to that. Merging to `main`
publishes the tag `vX.Y.Z` and the GitHub release with the wheel and sdist. A
docs-only change keeps the version and its merge releases nothing. The **Bump
version** workflow, `scripts/next_version.py` and `make release` are retired; `make
bump BUMP=patch|minor|major` sets the version on a branch.

The first release under ADR 0021 is **v0.1.0**: the consolidated package as it stands
today, plus the release machinery. It gives fafnir a real version to pin for its
existing Treasury-rate loader before any new mode lands.

### 2. Full-vintage FRED mode (ADR 0022)

`dismal fred data SERIES_ID --vintages all --format json` returns every ALFRED real-time
period of one series: FRED's `output_type=1` over `realtime_start=1776-07-04` to
`realtime_end=9999-12-31`. `--realtime-start D --realtime-end D` asks for an explicit
window instead, which serves the nightly update and the as-of reads of `duk macro`'s
vendor mode. The output is a versioned JSON document (`dismal.fred.vintages`, contract
version 1) in which every value is FRED's text, `"."` included, and every row carries
its `realtime_start` and `realtime_end`. Requests are chunked by vintage date when a
series has more vintages than one request is known to serve (ADR 0022 §5). No other
`output_type` is accepted: the library and the CLI refuse 2, 3 and 4 until dismal
parses them, rather than return nulls.

### 3. Series-to-release lookup and the per-release calendar (ADR 0022)

- `dismal fred series release SERIES_ID --format json` wraps FRED's `/series/release`:
  which release publishes a series.
- `dismal fred releases calendar RELEASE_ID --start D --end D --format json` wraps
  `/release/dates` for one release over an explicit window. Both dates are required;
  nothing is counted from today's date, so the same request gives the same document.
  The existing `releases dates --days N` stays as it is, for people.

Both emit versioned documents (`dismal.fred.series_release`,
`dismal.fred.release_calendar`, version 1).

### 4. Contract tests on synthetic recorded fixtures

Each contract has a JSON Schema shipped in the package and a set of recorded fixtures:
FRED-shaped responses written by hand, with invented series ids and values, replayed
through the test suite's fake API (`tests/fred/conftest.py`). The tests compare the
emitted document byte for byte with a committed expected file, and validate it against
its schema. No vendor data is committed: FRED's terms govern its data, and a fixture
copied from a live response would be vendor data on GitHub. The same harness freezes
today's `dismal fred data --raw` shape, which fafnir's rate loader parses, so that
nothing in EI-1 breaks it.

### 5. Catalogue entries for the approved series

The curated FRED catalogue (`src/dismal/fred/data/series_catalog.json`, 154 entries)
drives `dismal fred search`; it does not drive loads (fafnir's inventory file does).
Of the 27 core series, the 2 labels and the supporting inputs approved at Gate A
(`PI` and a fed funds series), these are already in it: ICSA, PERMIT, T10Y3M, T10Y2Y,
UMCSENT, NFCI, PAYEMS, INDPRO, GDPC1, UNRATE, ISRATIO, BUSLOANS, TOTALSL, USREC, PI,
and both FEDFUNDS and DFF; so are DGS10, DGS3MO and DGS2, from which fafnir derives
the term spreads. These are not, and get entries: AWHMAN, ACOGNO, NEWORDER, T10YFF,
NOCDFSA066MSFRBPHI, BAA10Y, W875RX1, CMRMTSPL, CFNAIMA3, USPHCI, UEMPMEAN, ULCMFG,
MPRIME, CUSR0000SAS, USRECM. Each is verified with `dismal fred series info` before it
is committed ([development.md](development.md#adding-a-series-to-the-curated-catalog)).
The extended list (12 series) gets entries when fafnir's add-series workflow takes it
up, not now.

### 6. BLS and BEA paths for series FRED lacks

Gate A (Q10) reads BLS and BEA directly only where FRED lacks a series, and as a
cross-check. Every series of the approved core inventory has a FRED id, so in v1 this
path serves fafnir's cross-check (for example BLS's payrolls against PAYEMS, BEA's
NIPA table against GDPC1) and the extended list's future needs, not a core load. The
work is a versioned current-value document for `dismal bls data` and `dismal bea data`
on the pattern of ADR 0022: the values as the agency's text, the request, and the
dismal version. Both APIs serve current values only (DOCUMENTED in the practitioners'
guides), so fafnir dates a BLS or BEA value by observation or by rule, never as an
ALFRED vintage. If the work changes a BLS or BEA decision (ADRs 0011 to 0017), it
carries its own ADR. It is not on the path to fafnir's pilot, which is all FRED.

### 7. The first EI-1 release

The vintage mode, the two release outputs and their contract tests merge as one minor
release (proposed **v0.2.0**; new commands and flags are a minor, per
[releasing.md](releasing.md)). That is the version fafnir's EI-3 pins. The BLS and BEA
contract follows as a later minor inside EI-1. Before v0.2.0 merges, the FRED probe
(issue D2) has run, so the chunk size and the refusals are set from measurement rather
than belief.

## How dismal supports later milestones

| Milestone | What fafnir does | What dismal provides | New dismal work |
|---|---|---|---|
| EI-3, the loader | Runs one dismal call per series, lands the document as one landing row with its hash and the dismal version, inserts new `(series, obs_date, realtime_start)` rows | `dismal fred data ID --vintages all` for the backfill; `--realtime-start D --realtime-end 9999-12-31` for the nightly; `series release` and `releases calendar` for availability dates; the dismal version in every document | None beyond EI-1. Defects found in the pilot (EI-8) are patch releases |
| EI-6, `duk macro` vendor modes | `duk -S fred|bls|bea macro …` runs dismal and stores nothing | The same commands: `vintages` maps to `--vintages all`, an as-of read to `--realtime-start D --realtime-end D` with `D` given by `duk`, `calendar` to `releases calendar` | None, if the contracts hold. dismal never fills in a date from its own clock in a contract command; `duk` passes it |
| EI-5, DQ | A cross-check of FRED values against BLS or BEA | The BLS and BEA current-value documents (part 6) | Part 6 |
| EI-P1, operator readiness | The operator installs a pinned dismal release on the host | A tagged release with its wheel | Part 1 and part 7 |
| EI-L2, the Real-Time Data Set (later, not scheduled) | Loads the Philadelphia Fed's vintages before ALFRED's coverage, as `vintage_source = 'rtdsm'` | Possibly a fourth source, `dismal rtdsm`, on ADR 0010's pattern, emitting the same vintage document. It is not an API but published files, so whether dismal or fafnir reads it is that milestone's first decision, in its own ADR | Not scheduled |

## Exit checks

### EI-1

1. A pull request that changes `src/` without raising `__version__` fails the
   `version` check; one that changes only `docs/` passes and releases nothing.
2. v0.1.0 is published by a merge, with its wheel; installing it reports `0.1.0`
   from `dismal --version`, `dismal version --short` and the distribution metadata.
3. FRED's limits are recorded from a keyed probe (issue D2), each labelled MEASURED,
   in ADR 0022's consequences and the FRED practitioner's guide.
4. On synthetic fixtures: the vintage document for a series with more vintages than
   one chunk equals the document for the same series served unchunked; every value is
   text and `"."` stays `"."`; the same fixture gives identical bytes twice.
5. `output_type` 2, 3 and 4 are refused by the library and the CLI with a usage error;
   a FRED row without a date or without a `value` stops the command with a non-zero
   exit instead of being dropped or read as null.
6. `releases calendar` without `--start` or `--end` is a usage error; with both it
   names its window in the document.
7. Every contract has a schema in the package, and every document the test suite
   emits validates against it.
8. Today's `fred data --raw` shape is frozen by a test and unchanged.
9. `dismal fred search` finds each approved core id by its id and title.
10. No file under version control holds a value fetched from FRED, BLS or BEA.
11. v0.2.0 is published, and fafnir's EI-3 pull request pins it.
12. BLS and BEA current-value documents, with their schemas and tests, are in a
    published release.

### dismal's part of EI-3, EI-6 and EI-8

No new feature. The check is that fafnir's pilot (six series: PAYEMS, GDPC1, ICSA,
INDPRO, UMCSENT, BAA10Y) runs on a published dismal release with no local patch, and
that every defect it finds is fixed by a dismal release, not worked around in fafnir.

## Dependencies on fafnir milestones

| dismal work | Depends on | Blocks |
|---|---|---|
| Part 1, release-on-merge (v0.1.0) | Gate B | EI-P1's pinned install |
| Parts 2 to 4 and 7 (v0.2.0) | Gate B; the FRED probe (D2), which needs a key | EI-3 (the loader), EI-6 (vendor modes), EI-8 (pilot) |
| Part 5, catalogue | The Gate A inventory (fafnir's inventory file under EI-2 restates it; dismal does not wait for that file) | Nothing |
| Part 6, BLS and BEA | EI-P1's `BLS_API_KEY` and `BEA_API_KEY` for any live check | EI-5's cross-check |

dismal depends on no fafnir code. fafnir depends on dismal only through the command
line and the published contracts.

## Who does what

| Who | What |
|---|---|
| Owner | Approves this plan and the ADRs at Gate B; reviews and merges each pull request, which under ADR 0021 publishes a release; chooses the version in review |
| Operator | Holds the keys: `FRED_API_KEY` (already on the host), `BLS_API_KEY` and `BEA_API_KEY` in `/etc/fafnir/fafnir.env` (EI-P1); runs the keyed FRED probe (D2) if no keyed session is available; installs the pinned dismal release on the host |
| Agent sessions | Write the code, the tests, the schemas and the docs on a branch, and open pull requests; never hold a key in a file, and never commit a fetched value |

**Keys come only from the environment** (ADR 0003): `FRED_API_KEY`, `BLS_API_KEY`,
`BEA_API_KEY`. No flag, no configuration file, no fixture and no CI secret carries one.
CI runs offline against synthetic fixtures and needs no key. A keyed probe writes
counts and shapes to its output, never values, and its output is not committed.

## Risks

| Risk | Label | Response |
|---|---|---|
| `output_type` 2 to 4 return silent nulls. FRED names the value fields of output types 2 and 3 after the series and vintage date (DOCUMENTED for XML attribute names on FRED's `series/observations` page), and `Observation.from_api` reads only `value` (`src/dismal/fred/models.py:54-66`), so such rows would read as empty, not fail. The test fake always answers `output_type: 1` (`tests/fred/conftest.py:436`) | The null behaviour is UNVERIFIED | Refuse every `output_type` except 1 in the library and the CLI until it is parsed and tested (ADR 0022 §3); a row with no `value` field stops the command |
| A row with an unparseable date is dropped without a message | DOCUMENTED (code) | The vintage path raises instead (D3) |
| FRED caps the vintage dates one request may cover. FRED's page states 2,000 for JSON (DOCUMENTED); whether an `output_type=1` real-time range counts against it, and whether an excess is an error or a silent truncation, is UNVERIFIED. ALFRED's keyless graph download truncates at 12 vintages a request (MEASURED, a website, not the API). Three core series have over 3,000 vintages (T10Y3M 3,174, T10YFF 3,172, BAA10Y 3,013; MEASURED from ALFRED) | UNVERIFIED for the API | Chunk by vintage date below the documented cap; check that every vintage date in the window starts at least one row; probe it with a key before v0.2.0 (D2) |
| FRED clips a period's `realtime_start` and `realtime_end` to the requested window. dismal's own example of a current-vintage request shows today's date in both ([fred/output-formats.md](fred/output-formats.md#--raw)) | UNVERIFIED for a range | The full range is the default; a window is named in the document; chunk boundaries are joined by a stated rule (ADR 0022 §5) |
| The rate limit: 120 requests a minute | DOCUMENTED in dismal (`client.py:72-74`); live figure UNVERIFIED | One series is one or a few requests; the backfill's pace is fafnir's |
| fafnir's rate loader breaks on a change to `--raw` | — | The shape is frozen by a test (D7) |
| A release is published by every merge that touches `src/` | — | The gate names the rule; the bump is chosen in review |
| Release dates carry no time of day | The fields FRED documents for `/release/dates` are a release id, name and date | fafnir's release time (Gate A Q8) comes from its registry, not from dismal |

## Draft issues

These are drafts for Gate B. None is filed. Labels: dismal has GitHub's default labels
only, so the labels below are **proposed**, on fafnir's scheme: `type:feature`,
`type:release`, `type:test`, `type:measure`, `source:fred`, `source:bls`,
`source:bea`, `owner:operator`, `critical-path`, `size:S|M|L`. Milestone `EI-1` is
created at Gate B.

### D1. Adopt release-on-merge and publish v0.1.0

- **Goal:** every version on `main` is a release (ADR 0021), so fafnir can pin one.
- **Acceptance criteria:**
  - `__version__ = "0.1.0"` in `src/dismal/__init__.py` is the only place the number
    is written; `pyproject.toml` reads it (hatch's `path` version source), and
    `hatch-vcs` and `src/dismal/_version.py` are gone.
  - `scripts/check_version.py` and `.github/workflows/version.yml` fail a pull request
    that changes `src/` or `pyproject.toml` and keeps the version, or lowers it, or
    changes a contract's `contract_version` without raising the major version; they
    pass a docs-only pull request. Unit tests cover each rule.
  - `.github/workflows/release.yml` runs on push to `main`: if `v<__version__>` has no
    GitHub release, it builds, installs the wheel in a clean environment, checks
    `dismal version --short` and the metadata say the number, runs the tests against
    the wheel, and creates the tag and the release at that commit with the wheel and
    sdist; otherwise it finishes in seconds.
  - `make bump BUMP=…` sets the version from `main`'s and dates `CHANGELOG.md`'s
    `[Unreleased]`; it refuses to run on `main` and never commits, tags or pushes.
  - The Bump version workflow, `scripts/next_version.py`, `make release` and
    `make release-dry` are removed; the tag-push trigger is removed.
  - ADR 0021 accepted; ADR 0006 marked "superseded by 0021".
  - Merging publishes v0.1.0.
- **Dependencies:** Gate B.
- **Milestone:** EI-1.
- **R-IDs:** EI-R4, EI-R9, EI-R11.
- **Files likely touched:** `src/dismal/__init__.py`, `pyproject.toml`,
  `scripts/check_version.py`, `scripts/bump_version.py`, `scripts/changelog_release.py`,
  `scripts/next_version.py` (removed), `Makefile`, `.github/workflows/version.yml`,
  `.github/workflows/release.yml`, `.github/workflows/bump-version.yml` (removed),
  `tests/test_check_version.py`, `tests/test_version.py`.
- **Docs to update:** `docs/releasing.md`, `README.md` (Features, Versioning),
  `docs/development.md`, `CHANGELOG.md`, `docs/adr/0006-version-from-git-tags.md`,
  `docs/adr/0021-every-version-on-main-is-a-release.md`, `docs/adr/README.md`.
- **Labels:** `type:release`, `critical-path`, `size:M`.

### D2. Probe FRED's vintage limits with a key

- **Goal:** replace the UNVERIFIED limits in ADR 0022 with measurements before the
  vintage mode is released.
- **Acceptance criteria:**
  - With `FRED_API_KEY` from the environment, one `output_type=1` request over
    `1776-07-04`..`9999-12-31` is made for each of T10Y3M (over 3,000 vintages),
    PAYEMS and GDPC1; recorded per series: HTTP status, error text if any, rows, distinct
    `realtime_start` values, and the number of `/series/vintagedates` dates in the
    window that start no row.
  - The same for a window `[D, 9999-12-31]` with `D` inside a period, recording whether
    the period's reported `realtime_start` is `D` (clipping).
  - One `output_type=2` request recorded for its field names only, confirming or
    refuting the silent-null risk.
  - One `/release/dates` request with a narrow `realtime_start`/`realtime_end`,
    recording whether the window bounds the release dates returned.
  - The results (counts, field names, status codes; no values) are written into ADR
    0022's consequences and `docs/fred/practitioners-guide.md`, each labelled MEASURED
    with its date.
- **Dependencies:** a FRED key in a session or on the host.
- **Milestone:** EI-1.
- **R-IDs:** EI-R2, EI-R10, EI-R14.
- **Files likely touched:** none in `src/`; a throwaway script outside the repository.
- **Docs to update:** `docs/adr/0022-fred-full-vintage-and-release-calendar-output.md`,
  `docs/fred/practitioners-guide.md`.
- **Labels:** `type:measure`, `source:fred`, `owner:operator` (unless a keyed session
  runs it), `critical-path`, `size:S`.

### D3. Refuse unparsed `output_type` values and stop dropping rows

- **Goal:** the FRED observations path never returns a null or skips a row it did not
  understand.
- **Acceptance criteria:**
  - `FREDClient.observations(output_type=2|3|4)` raises `ValueError` naming ADR 0022;
    the CLI has no way to send them.
  - A row without a `date`, with an unparseable date, or without a `value` field raises
    a `FREDAPIError` (exit 3) naming the series and the row's position, in the vintage
    path; whether the existing `data` path does the same is decided in the pull request
    and recorded in `CHANGELOG.md`.
  - `ReleaseDate.from_api` no longer defaults a missing `release_id` to `0`.
  - Tests with fixtures that carry each malformed row.
- **Dependencies:** none.
- **Milestone:** EI-1.
- **R-IDs:** EI-R10.
- **Files likely touched:** `src/dismal/fred/client.py`, `src/dismal/fred/models.py`,
  `tests/fred/test_client.py`, `tests/fred/conftest.py`.
- **Docs to update:** `docs/fred/python-api.md`, `CHANGELOG.md`.
- **Labels:** `type:feature`, `source:fred`, `critical-path`, `size:S`.

### D4. Full-vintage FRED mode with the `dismal.fred.vintages` contract

- **Goal:** one command returns every real-time period of a series, as FRED's text,
  in a versioned document fafnir can land as it is.
- **Acceptance criteria:**
  - `dismal fred data ID --vintages all --format json` and
    `dismal fred data ID --realtime-start D --realtime-end D --format json` emit the
    document of ADR 0022 §6, one series per call.
  - Refused with exit 2: more than one series; `--as-of`, `--latest`, `--years`,
    `--units` other than `lin`, `--frequency`, `--aggregation`, `--layout wide`,
    `--raw`; a window whose end precedes its start.
  - Chunking by vintage date (ADR 0022 §5) with the chunk size from D2; the chunks
    are named in the document; boundary periods are joined by the stated rule.
  - Every vintage date in the window starts at least one row, or the command fails
    (exit 3) naming the dates, if D2 confirms the rule holds; otherwise the dates are
    listed in `messages`.
  - Values are FRED's text; no float is computed on this path.
  - Rows are sorted by `(date, realtime_start)`; the document holds no wall-clock time.
- **Dependencies:** D2, D3.
- **Milestone:** EI-1.
- **R-IDs:** EI-R2, EI-R3, EI-R4, EI-R5.
- **Files likely touched:** `src/dismal/fred/cli/data.py`, `src/dismal/fred/client.py`,
  `src/dismal/fred/models.py`, `src/dismal/fred/contracts.py` (new),
  `src/dismal/fred/schemas/vintages.v1.schema.json` (new), `tests/fred/`.
- **Docs to update:** `docs/fred/usage.md`, `docs/fred/output-formats.md`,
  `docs/fred/agents.md`, `docs/agents.md`, `docs/fred/practitioners-guide.md`,
  `CHANGELOG.md`.
- **Labels:** `type:feature`, `source:fred`, `critical-path`, `size:L`.

### D5. Series-to-release lookup

- **Goal:** fafnir can learn which release publishes a series, to join it to the
  release calendar.
- **Acceptance criteria:**
  - `dismal fred series release ID --format json` emits `dismal.fred.series_release`
    version 1 (ADR 0022 §7); other formats emit the rows for people.
  - An unknown series exits 3 with FRED's message; a series with more than one release
    row in the window lists every one.
- **Dependencies:** D7 (the harness).
- **Milestone:** EI-1.
- **R-IDs:** EI-R3, EI-R4.
- **Files likely touched:** `src/dismal/fred/cli/discover.py`,
  `src/dismal/fred/client.py`, `src/dismal/fred/schemas/series_release.v1.schema.json`
  (new), `tests/fred/`.
- **Docs to update:** `docs/fred/usage.md`, `docs/fred/output-formats.md`,
  `docs/fred/agents.md`, `CHANGELOG.md`.
- **Labels:** `type:feature`, `source:fred`, `critical-path`, `size:S`.

### D6. The per-release calendar over an explicit window

- **Goal:** release dates for one release between two given dates, with nothing
  counted from today.
- **Acceptance criteria:**
  - `dismal fred releases calendar RELEASE_ID --start D --end D --format json` emits
    `dismal.fred.release_calendar` version 1 (ADR 0022 §8); both dates are required
    (exit 2 otherwise).
  - It asks `/release/dates` with `include_release_dates_with_no_data=true`, so
    scheduled future dates are included, and records that choice in the document.
  - If D2 shows the real-time parameters do not bound the dates returned, dismal asks
    for the release's full list and keeps the window's dates, and the document says
    so (`filtered_by: "dismal"`).
  - `releases dates --days N` is unchanged.
- **Dependencies:** D2, D7.
- **Milestone:** EI-1.
- **R-IDs:** EI-R3, EI-R4, EI-R5.
- **Files likely touched:** `src/dismal/fred/cli/discover.py`,
  `src/dismal/fred/client.py`, `src/dismal/fred/models.py`,
  `src/dismal/fred/schemas/release_calendar.v1.schema.json` (new), `tests/fred/`.
- **Docs to update:** `docs/fred/usage.md`, `docs/fred/output-formats.md`,
  `docs/fred/agents.md`, `CHANGELOG.md`.
- **Labels:** `type:feature`, `source:fred`, `critical-path`, `size:M`.

### D7. Contract tests on synthetic recorded fixtures

- **Goal:** every contract is held, byte for byte and by schema, by tests that need no
  network and hold no vendor data.
- **Acceptance criteria:**
  - Fixture responses under `tests/fred/fixtures/contracts/`, written by hand, with
    invented ids (`TESTM1`, `TESTD1`, …) and invented values, each with a comment field
    saying so; they cover: a monthly series with revisions, a daily series with more
    vintages than one chunk, a `"."` value, an open period (`9999-12-31`), a clipped
    window, and each malformed row of D3.
  - Each fixture's emitted document equals a committed expected file and validates
    against the shipped schema; running it twice gives identical bytes.
  - A test freezes today's `dismal fred data --raw` shape, which fafnir's rate loader
    parses.
  - A test fails if a file under `tests/` holds a known real FRED series id together
    with an observation value (a guard against committing vendor data).
- **Dependencies:** none; D4 to D6 add their fixtures to it.
- **Milestone:** EI-1.
- **R-IDs:** EI-R10.
- **Files likely touched:** `tests/fred/conftest.py`, `tests/fred/test_contracts.py`
  (new), `tests/fred/fixtures/contracts/` (new), `pyproject.toml` (a schema validator
  in the `dev` extra).
- **Docs to update:** `docs/development.md` (how to add a fixture).
- **Labels:** `type:test`, `source:fred`, `critical-path`, `size:M`.

### D8. Catalogue entries for the approved inventory

- **Goal:** `dismal fred search` finds every approved core series and input.
- **Acceptance criteria:** entries for AWHMAN, ACOGNO, NEWORDER, T10YFF,
  NOCDFSA066MSFRBPHI, BAA10Y, W875RX1, CMRMTSPL, CFNAIMA3, USPHCI, UEMPMEAN, ULCMFG,
  MPRIME, CUSR0000SAS and USRECM, each verified with `dismal fred series info`; the
  search tests find each by id and title and create no new match for the existing
  pinned queries.
- **Dependencies:** Gate B's approved inventory.
- **Milestone:** EI-1.
- **R-IDs:** EI-R8.
- **Files likely touched:** `src/dismal/fred/data/series_catalog.json`,
  `tests/fred/test_search_catalog.py`.
- **Docs to update:** `docs/fred/series-ids.md`, `CHANGELOG.md`.
- **Labels:** `type:feature`, `source:fred`, `size:S`.

### D9. BLS and BEA current-value contracts

- **Goal:** fafnir can read a BLS or BEA series FRED lacks, and cross-check a FRED
  series against its agency, through a versioned document with the agency's text
  values.
- **Acceptance criteria:**
  - `dismal bls data` and `dismal bea data` can emit `dismal.bls.values` and
    `dismal.bea.values` version 1: the request, the agency's text values, footnotes,
    and the dismal version; no float on the path.
  - Schemas, synthetic fixtures and contract tests as in D7.
  - A live check of each with its key, recorded as counts only.
  - An ADR if a BLS or BEA decision (ADRs 0011 to 0017) changes.
- **Dependencies:** D7; EI-P1's `BLS_API_KEY` and `BEA_API_KEY` for the live check.
- **Milestone:** EI-1.
- **R-IDs:** EI-R4, EI-R13, EI-R15.
- **Files likely touched:** `src/dismal/bls/cli/data.py`, `src/dismal/bls/models.py`,
  `src/dismal/bea/cli/data.py`, `src/dismal/bea/models.py`, `src/dismal/core/`,
  schemas under each source, `tests/bls/`, `tests/bea/`.
- **Docs to update:** `docs/bls/output-formats.md`, `docs/bea/output-formats.md`,
  `docs/bls/agents.md`, `docs/bea/agents.md`, `CHANGELOG.md`.
- **Labels:** `type:feature`, `source:bls`, `source:bea`, `size:M`.

### D10. Release v0.2.0 and hand the pin to fafnir

- **Goal:** the version fafnir's EI-3 depends on is published and installed.
- **Acceptance criteria:**
  - D3 to D7 merged; the pull request that completes them raises the version to
    0.2.0, and its merge publishes v0.2.0.
  - fafnir's EI-3 issue names v0.2.0 and the three contract versions it parses.
  - The operator installs v0.2.0 into `/opt/dismal/.venv` on the host and records
    `dismal --version` (EI-P1).
- **Dependencies:** D1 to D7.
- **Milestone:** EI-1.
- **R-IDs:** EI-R4, EI-R9.
- **Files likely touched:** `src/dismal/__init__.py`, `CHANGELOG.md`.
- **Docs to update:** `CHANGELOG.md`.
- **Labels:** `type:release`, `owner:operator` (the host install), `critical-path`,
  `size:S`.
