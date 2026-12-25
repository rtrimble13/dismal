# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

Every version that reaches `main` is a release
([ADR 0021](docs/adr/0021-every-version-on-main-is-a-release.md)). A pull request
that changes what ships writes its changes under *Unreleased* and runs
`make bump BUMP=patch|minor|major`, which raises `__version__` and turns
*Unreleased* into the release's dated section; merging it publishes the tag
`vX.Y.Z` and a GitHub release whose text is that section
([docs/releasing.md](docs/releasing.md)).

## [Unreleased]

## [0.2.2] - 2026-12-25

### Fixed

- Two entries of the curated FRED catalogue now match FRED's own series pages:
  the title of `W875RX1` uses FRED's capitals, and the source of `CMRMTSPL` is
  the St. Louis Fed, not BEA
  ([#10](https://github.com/rtrimble13/dismal/issues/10)).

## [0.2.1] - 2026-12-06

### Changed

- A vintage date that starts no row now stops `dismal fred data --vintages`
  with exit 3 and nothing on stdout, instead of being listed in `messages`.
  The keyed probe ([#4](https://github.com/rtrimble13/dismal/issues/4)) found
  that every vintage date starts at least one row on all eight windows it
  measured, so a gap means a truncated response
  ([ADR 0022](docs/adr/0022-fred-full-vintage-and-release-calendar-output.md#measurements-2026-12-06)).
  With an observation window the date is still listed in `messages`, because
  it may revise only rows outside the window. The chunk size stays 1,000
  vintage dates, and the release calendar stays filtered by FRED; both are
  now measured.

## [0.2.0] - 2026-12-06

### Added

- `dismal fred search` finds the fifteen FRED series that fafnir's economic
  indicators read and the catalogue lacked: `AWHMAN`, `ACOGNO`, `NEWORDER`,
  `T10YFF`, `NOCDFSA066MSFRBPHI`, `BAA10Y`, `W875RX1`, `CMRMTSPL`, `CFNAIMA3`,
  `USPHCI`, `UEMPMEAN`, `ULCMFG`, `MPRIME`, `CUSR0000SAS` and `USRECM`
  ([#10](https://github.com/rtrimble13/dismal/issues/10)). Their titles match
  fafnir's inventory; frequency, units and seasonal adjustment have not yet been
  checked against `dismal fred series info`, which needs a FRED key.

- `dismal fred data ID --vintages all`, or `--realtime-start D [--realtime-end D]`,
  emits every ALFRED real-time period of one series as the versioned
  `dismal.fred.vintages` v1 document, values as FRED's text, asked at
  `output_type=1` in chunks of 1,000 vintage dates, with the periods dismal's
  own chunk boundaries split rejoined and a vintage date that starts no row
  named in `messages` ([ADR 0022](docs/adr/0022-fred-full-vintage-and-release-calendar-output.md),
  [#5](https://github.com/rtrimble13/dismal/issues/5),
  [#6](https://github.com/rtrimble13/dismal/issues/6)). Other formats emit its
  rows. The chunk size and whether a missing vintage date is fatal are set
  from the keyed probe, [#4](https://github.com/rtrimble13/dismal/issues/4).
- `dismal fred series release ID` emits the release(s) that publish a series
  as `dismal.fred.series_release` v1
  ([#7](https://github.com/rtrimble13/dismal/issues/7)), and
  `dismal fred releases calendar RELEASE_ID --start D --end D` one release's
  dates in an explicit window as `dismal.fred.release_calendar` v1
  ([#8](https://github.com/rtrimble13/dismal/issues/8)). Neither reads today's
  date.
- Each document's JSON Schema ships in the package
  (`dismal/fred/schemas/*.v1.schema.json`), and contract tests replay
  synthetic, hand-written FRED exchanges and compare the output byte for byte
  ([#9](https://github.com/rtrimble13/dismal/issues/9)); see
  [docs/development.md](docs/development.md#contract-fixtures).

- `dismal bls data SERIES_ID... --document --start P --end P` emits the
  versioned `dismal.bls.values` v1 document: the request, the whole years
  asked of the API and dismal's filter on them, BLS's messages, and each
  series' values and footnotes as BLS's text, with no float on the path
  ([#11](https://github.com/rtrimble13/dismal/issues/11)). Its schema ships
  as `dismal/bls/schemas/values.v1.schema.json`.
- `dismal bea data DATASET ... --document` emits the versioned
  `dismal.bea.values` v1 document: the `GetData` parameters (never the
  `UserID`), dismal's filter, BEA's `Statistic` and `UTCProductionTime`, its
  notes, and each series' rows exactly as BEA sent them, `DataValue` as text
  ([#11](https://github.com/rtrimble13/dismal/issues/11)). The years come from
  `--start`/`--end` or an explicit `Year=`, never from today's date; a data row
  with no time period is counted in `messages`. Its schema ships as
  `dismal/bea/schemas/values.v1.schema.json`.

### Changed

- BLS data rows are parsed strictly: a row without a four-digit year, a
  value, or a period code BLS defines stops `dismal bls data` with exit 3
  (`BLSMalformedResponseError`) instead of an unhandled error.
- FRED rows are parsed strictly ([ADR 0022](docs/adr/0022-fred-full-vintage-and-release-calendar-output.md)
  §6, [#9](https://github.com/rtrimble13/dismal/issues/9)): an observation
  without a date, with a date that does not parse, or without a value, a
  vintage date that does not parse, and a release date without a valid
  `release_id` or date now stop `dismal fred data`, `series vintages` and
  `releases dates` with exit 3 (`FREDMalformedResponseError`) instead of being
  skipped or given a default. `FREDClient.observations` refuses an
  `output_type` other than 1 (ADR 0022 §3).

## [0.1.0] - 2026-12-06

### Added

- Release-on-merge ([ADR 0021](docs/adr/0021-every-version-on-main-is-a-release.md),
  [#3](https://github.com/rtrimble13/dismal/issues/3)): the version is written once,
  `__version__` in `src/dismal/__init__.py`, and `pyproject.toml` reads it with
  hatch's `path` source. A CI version gate (`scripts/check_version.py`,
  `.github/workflows/version.yml`) fails a pull request that changes `src/` or
  `pyproject.toml` and keeps or lowers the version, or that changes a shipped
  contract's `contract_version` without raising the major version.
  `make bump BUMP=patch|minor|major|X.Y.Z` sets the version from `main`'s and
  dates this file's *Unreleased* section; `make version` shows both versions.
  Each push to `main` publishes `v<__version__>` if it has no GitHub release yet,
  after building, installing and testing the wheel.
- `dismal`: one command-line client and Python package consolidating the
  former stand-alone `bls`, `bea` and `fred` tools
  ([ADR 0010](docs/adr/0010-one-cli-per-source-subcommands.md)). Each source
  is a subcommand that keeps every existing command, flag and output:
  `dismal bls ...`, `dismal bea ...`, `dismal fred ...`.
- Top-level maintenance commands aggregated across the sources:
  `dismal config`, `dismal doctor`, `dismal cache info|clear`,
  `dismal version`. The per-source variants (`dismal bls doctor`, ...) remain.
- `-v`/`-q` are accepted before or after the source (`dismal -q bls data ...`
  and `dismal bls -q data ...`).
- `dismal.core`: the code the sources share (file cache, output serialisers,
  settings base, `DismalError`/`ExitCode`, CLI plumbing), written once.
- Documentation: umbrella pages in `docs/`, the source-specific pages under
  `docs/bls/`, `docs/bea/`, `docs/fred/`, the ADRs of all three tools
  renumbered into one series, examples per source and one merged agent skill.

### Changed

- The version no longer comes from git tags: `hatch-vcs`, its build hook and the
  generated `src/dismal/_version.py` are gone, so a checkout with no tags reports
  the true version instead of a development one such as `0.0.1.dev4`.
- Console scripts: `bls`, `bea` and `fred` are replaced by `dismal <source>`.
- Python imports: `bls` -> `dismal.bls`, `bea` -> `dismal.bea`,
  `fred` -> `dismal.fred` (module paths move 1:1; class names are unchanged).
  `__version__` lives in `dismal`.
- Default cache directories: `~/.cache/dismal/<source>` instead of
  `~/.cache/<source>` (`<SOURCE>_CACHE_DIR` still overrides).
- Default User-Agent: `dismal/<version> (+https://github.com/rtrimble13/dismal)`.
- stderr diagnostics are prefixed with the source: `dismal bls: warning: ...`,
  `dismal fred: error: ...`.
- `version` prints `dismal X.Y.Z (python ...)` for every source; one version
  covers the whole package.
- `config` records carry a `source` field.
- BLS: `--series-file` reports an unreadable file as a usage error (exit 2),
  as `fred` already did.

### Removed

- The **Bump version** workflow, `scripts/next_version.py`, `make release`,
  `make release-dry`, and the release workflow's tag-push trigger
  ([ADR 0006](docs/adr/0006-version-from-git-tags.md), superseded). A tag pushed
  by hand releases nothing.

### Carried over

The functionality of the last releases of the three tools is included
unchanged: `bls` 0.1.0 plus its unreleased search improvements (tag synonyms,
catalog aliases, small-word skipping), `bea` 0.1.0, and the initial `fred`
release (data with units, frequency aggregation and ALFRED vintages; series,
releases and categories discovery). See the former changelogs in those
repositories for their histories.
