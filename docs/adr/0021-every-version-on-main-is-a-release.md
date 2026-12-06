# 0021. Every version on main is a release

Date: 2026-12-06
Status: accepted (Gate B, 2026-12-06)

## Context

[ADR 0006](0006-version-from-git-tags.md) derives the version from `vX.Y.Z`
git tags (hatch-vcs) and releases by hand: a person runs the **Bump version**
workflow, or `make release` and pushes the tag. No tag has ever been made, so
every install reports a development version (`0.0.1.devN`), and nothing can be
pinned.

That now matters. fafnir runs `dismal` on its warehouse host for the Treasury
rates (fafnir ADR 0027), and Operation Fafnir: Economic Indicators makes fafnir's
indicator loader and its `duk macro` vendor modes depend on new dismal output
contracts ([ADR 0022](0022-fred-full-vintage-and-release-calendar-output.md)).
fafnir has to pin the dismal release whose contracts it parses, and record that
version in its lineage. A release process that waits for someone to remember it
leaves merged changes unreleased and fafnir with nothing to pin. The owner decided
at Gate A (fafnir's `doc/plans/indicators-decision-brief.md`, Q13) that dismal
adopts release-on-merge.

fafnir (its ADR 0022), alpha-tango, dorq, fu and portable already release this
way: the version is one constant in source, a pull request that changes what
ships raises it, a CI gate holds it to that, and the merge publishes it.

## Decision

1. **One number, in source.** `__version__ = "X.Y.Z"` in
   `src/dismal/__init__.py` is the only place the version is written.
   `pyproject.toml` keeps `dynamic = ["version"]` and reads it with hatch's
   `path` source. `hatch-vcs`, its build hook and the generated
   `src/dismal/_version.py` are removed. `dismal --version`, `dismal version`,
   every `dismal <source> version` and the distribution metadata report that
   number, as ADR 0006 required of the tag.
2. **What ships is `src/` and `pyproject.toml`.** That is what an install of the
   wheel runs. `docs/`, `examples/`, `tests/`, `.github/`, `scripts/`, the
   `Makefile`, `README.md` and `CHANGELOG.md` do not ship. The sdist also carries
   `docs/`, `examples/` and `tests/`, but a change to them changes nothing a user
   runs, and the next release's sdist picks it up.
3. **The pull request raises the version.** A pull request that changes what ships
   sets `__version__` above its base branch's, with
   `make bump BUMP=patch|minor|major` (`scripts/bump_version.py`). The bump counts
   from the version on `main`, so running it twice on one branch gives the same
   number; it also turns `CHANGELOG.md`'s `[Unreleased]` into the release's dated
   section. It refuses to run on `main` and never commits, tags or pushes. The
   SemVer rules of [releasing.md](../releasing.md) stand: a breaking change to a
   flag, an output column, an exit code or a contract is a major; a new command,
   flag or column is a minor; a fix is a patch. A fix that changes a value dismal
   emits is a minor at least.
4. **A CI version gate.** `scripts/check_version.py`, standard library only, run by
   `.github/workflows/version.yml` on every pull request against the base commit,
   fails the pull request when:
   - `__version__` is not `X.Y.Z`, or is below the base's;
   - it changes `src/` or `pyproject.toml` and keeps the base's version;
   - it changes the `contract_version` of a shipped contract schema (ADR 0022)
     and does not raise the major version. This is the one mechanical bump rule,
     as a migration is in fafnir's gate; every other choice of number is made in
     review.

   A pull request that changes nothing that ships passes with the version
   unchanged, and its merge releases nothing. Docs-only changes need no bump and
   no changelog entry.
5. **The merge publishes.** `.github/workflows/release.yml` runs on every push to
   `main`. If `v<__version__>` has a GitHub release, it stops in seconds.
   Otherwise it builds the sdist and wheel, installs the wheel in a clean
   environment, checks that `dismal version --short` and the distribution
   metadata say the number, runs the test suite against the installed wheel (as
   ADR 0006's release did), extracts the changelog section, and runs
   `gh release create vX.Y.Z --target <commit>` with the wheel and sdist
   attached. The release creates the tag, a lightweight one at the merge commit.
   A tag already present on another commit stops the release. One release runs at
   a time and is never cancelled half-way. A run started by hand publishes from
   `main` only. PyPI publishing stays opt-in through the `PYPI_PUBLISH`
   repository variable.
6. **Retired:** the **Bump version** workflow, `scripts/next_version.py`,
   `make release` and `make release-dry`, and the release workflow's tag-push
   trigger. A tag pushed by hand releases nothing.
7. **How fafnir pins a release.** dismal is not a Python dependency of fafnir; it
   is a separate command in its own environment on the host (fafnir's
   `doc/install_hetzner.md`). The operator installs a tag,
   `pip install "git+https://github.com/rtrimble13/dismal@vX.Y.Z"` (or the wheel
   from the GitHub release), into `/opt/dismal/.venv`. fafnir's documentation and
   its loader's issue name the dismal version and the contract versions it parses.
   fafnir records `dismal --version` in each ingestion run's parameters (it already
   does for the rates) and in each landing row, and refuses a document whose
   `contract` or `contract_version` it does not parse. A dismal upgrade on the host
   is an operator step, taken when fafnir's release notes ask for it.
8. **The first release under this ADR is v0.1.0**: the consolidated package as it
   stands, plus this machinery. It gives fafnir a real version for its existing
   rate loader before the new FRED modes land in v0.2.0.

This ADR supersedes [ADR 0006](0006-version-from-git-tags.md). ADR 0006 was
marked "superseded by 0021" when this ADR was accepted at Gate B (2026-12-06).
Until the pull request that implements this ADR merges
([#3](https://github.com/rtrimble13/dismal/issues/3)), the machinery and
`docs/releasing.md` still work as ADR 0006 describes.

## Consequences

- Releasing is merging. No version is chosen at a terminal, and no credentials
  outside CI are needed to tag.
- dismal releases often: every pull request that changes `src/` or
  `pyproject.toml` is a release. A release says what changed; nobody has to
  remember to cut one.
- The bump is a person's judgement, made in review. The gate checks only that a
  number was chosen, that it rose, and that a contract break is a major.
- Contributors now touch `__version__` and `CHANGELOG.md` in a pull request that
  ships, which ADR 0006 avoided. The cost is one line and one command.
- A shallow checkout reports the true version: it no longer needs tags to know
  it, so CI can drop `fetch-depth: 0` except where the gate needs the merge base.
- When accepted, `docs/releasing.md`, the README's Features and Versioning
  sections, `docs/development.md` and `CHANGELOG.md`'s preamble are rewritten in
  the implementing pull request, which is milestone EI-1's first item
  ([#3](https://github.com/rtrimble13/dismal/issues/3)).
