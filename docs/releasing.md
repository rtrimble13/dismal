# Versioning and releasing

Every version that reaches `main` is a release
([ADR 0021](adr/0021-every-version-on-main-is-a-release.md), which supersedes
[ADR 0006](adr/0006-version-from-git-tags.md)). There is nothing to cut by hand:
a pull request chooses the number, a CI gate holds it to the rules, and merging
publishes it.

## The version

One number covers the whole package. It is written once, as
`__version__ = "X.Y.Z"` in `src/dismal/__init__.py`; `pyproject.toml` reads that
line (hatch's `path` version source), and `dismal --version`,
`dismal version --short`, every `dismal <source> version` and the distribution
metadata report it. A checkout reports its true version with or without tags.

## In a pull request

What ships is `src/` and `pyproject.toml`: that is what an install of the wheel
runs. A pull request that changes either raises the version:

```bash
make bump BUMP=patch     # or minor, major, or an explicit X.Y.Z
make version             # this branch's version and main's
```

`make bump` (`scripts/bump_version.py`) counts from the version on `origin/main`,
so running it twice on one branch gives the same number. It rewrites the one
`__version__` line and turns `CHANGELOG.md`'s `[Unreleased]` section into
`## [X.Y.Z] - YYYY-MM-DD` (`scripts/changelog_release.py`); write the changes
under `[Unreleased]` first. It refuses to run on `main` and never commits, tags
or pushes: commit its two files with the change.

A pull request that changes nothing that ships (docs, tests, examples, scripts,
workflows, the README or this file) keeps the version, needs no changelog entry,
and its merge releases nothing.

### Choosing the number (SemVer)

- **major**: a breaking change to a command, flag, output column, exit code or
  output contract of any source. Changing a shipped contract's
  `contract_version` ([ADR 0022](adr/0022-fred-full-vintage-and-release-calendar-output.md) §9)
  is always a major.
- **minor**: a new command, flag, column or contract; a fix that changes a value
  dismal emits is a minor at least.
- **patch**: any other fix.

The number is a person's judgement, made in review.

### The version gate

`scripts/check_version.py` (standard library only) runs on every pull request in
`.github/workflows/version.yml`, against the pull request's base commit. It
fails when:

1. `__version__` is not `X.Y.Z`, or is below the base's;
2. the pull request changes `src/` or `pyproject.toml` and keeps the base's
   version;
3. it changes the `contract_version` of a shipped contract schema
   (`src/dismal/*/schemas/*.schema.json`), or removes one, and does not raise
   the major version.

Run it locally with `make version-check` (it is part of `make check`).

## On merge

`.github/workflows/release.yml` runs on every push to `main`. If
`v<__version__>` already has a GitHub release, it stops in seconds. Otherwise
it:

1. reads the version's section of `CHANGELOG.md` (`scripts/changelog_section.py`);
   without one it stops, and nothing is published;
2. builds the sdist and wheel with `uv build`;
3. installs the wheel in a clean environment and checks that
   `dismal version --short` and the distribution metadata both say the number;
4. runs the test suite against the installed wheel;
5. creates the tag `vX.Y.Z` (lightweight, at the merge commit) and the GitHub
   release at <https://github.com/rtrimble13/dismal/releases>, with the wheel and
   sdist attached and the changelog section as its text;
6. uploads to PyPI by trusted publishing, only if the repository variable
   `PYPI_PUBLISH` is `true`.

One release runs at a time and is never cancelled half-way. A tag already
present on another commit stops the release. A run started by hand from the
Actions tab (after a transient failure) publishes from `main` only. Only Linux
runners are used ([ADR 0007](adr/0007-linux-only-ci.md)).

## Rules

- Never tag by hand: a tag pushed by hand releases nothing, and the release
  workflow refuses a version whose tag names another commit.
- Never move or delete a published tag; publish a new patch instead.
- A change in one source releases the whole package.

## Installing a release

```bash
pip install "git+https://github.com/rtrimble13/dismal@vX.Y.Z"
# or the wheel attached to the GitHub release
```

fafnir installs a tagged release into its own environment on its host and
records `dismal --version` with every load (ADR 0021 §7).
