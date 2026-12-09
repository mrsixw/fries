# 0001. Parse opening hours with opening-hours-py

## Status

Accepted, 2026-12-09.

## Context

OpenStreetMap's [`opening_hours`](https://wiki.openstreetmap.org/wiki/Key:opening_hours)
tag has a rich syntax (`Mo-Fr 11:00-23:00; Sa,Su 12:00-24:00; PH off`). fries
must answer "open now?", "closes at?" and "opens next at?" from it, and
[issue 5](https://github.com/mrsixw/fries/issues/5) asks for a parser to be
chosen rather than one written.

Constraints that matter here:

- **Syntax coverage**: `PH off`, `24/7`, ranges past midnight (`18:00-02:00`),
  week numbers, comments, `off`.
- **Licence**: fries is public and will be the template other apps are
  generated from, so a copyleft dependency would bind every generated app.
- **Maintenance**: OSM syntax keeps evolving.
- **Wheels** for macOS (arm64 and x86_64) and Linux, so installs do not need a
  compiler.
- **Shiv**: [five-clis](https://github.com/mrsixw/five-clis) ships one shiv
  zipapp, built on Linux and also run on macOS. A compiled extension inside it
  makes the artefact platform-specific.

## Decision

Use [`opening-hours-py`](https://pypi.org/project/opening-hours-py/) (import
name `opening_hours`), a PyO3 binding of the Rust crate
[`opening-hours-rs`](https://github.com/remi-dupre/opening-hours-rs).

It is wrapped by `src/fries/osm/hours.py`, the only module allowed to import it
(`tests/test_public_api.py` enforces that). The rest of fries sees
`parse_hours`, `KnownHours`, `UnknownHours` and `OpenStatus`, so the parser can
be replaced without touching a caller.

## Evidence

Tried on 2026-12-09 with `uv pip install opening-hours-py` (version 2.1.6,
Python 3.11) and parsed against sample values, then covered by `tests/test_hours.py`.

| Candidate | Licence | Last release | Wheels | Verdict |
| --- | --- | --- | --- | --- |
| `opening-hours-py` 2.1.6 | MIT OR Apache-2.0 | 2026-11-14 (repo pushed the same day) | `abi3` (CPython 3.10+): macOS x86_64 and arm64, manylinux and musllinux for x86_64, aarch64 and others, Windows | Chosen |
| `osm-humanized-opening-hours` 1.0.0b3 (`humanized_opening_hours`) | AGPL-3.0 | 2018-12 (repo last pushed 2021-10) | pure Python | Rejected: AGPL, abandoned, beta, depends on the unmaintained `lark-parser` |
| `pyopening_hours` 0.3.0 | GPLv3 | 2015-10 | none (sdist; embeds opening_hours.js) | Rejected: GPL, abandoned, needs a JavaScript runtime |
| `opening-hours` 0.1.1, `osm-opening-hours` 0.1.1 | none declared | 2016 | none (sdist only) | Rejected: abandoned, no licence, partial syntax |

Behaviour observed with `opening-hours-py`:

- `Mo-Fr 11:00-23:00; Sa,Su 12:00-24:00; PH off`, `24/7`, `off`,
  `Mo-Su 18:00-02:00` (open at 01:00 the following morning),
  `week 1-53/2 Mo-Fr 09:00-17:00` and quoted comments all parse and answer
  correctly.
- `Mo-Su 18:00-02:00` and `Su 18:00-02:00` carry over midnight and across the
  Sunday to Monday boundary.
- `unknown "call ahead"` gives a distinct `UNKNOWN` state, which the wrapper
  surfaces as `OpenStatus.UNKNOWN`.
- `PH off` takes effect only when constructed with a `country`
  (`country="GB"` closed the place on 2026-12-25). Without one, public
  holidays are silently ignored.
- Garbage input raises `ParserError` with a located message, which the wrapper
  turns into `UnknownHours`.
- Results keep the timezone of the datetime passed in; with a `ZoneInfo`
  supplied, they follow daylight-saving changes.
- Rust-native, so it is fast, and it is the actively maintained option.

**Shiv.** A shiv build of a project depending on it
(`shiv -o oh.pyz opening-hours-py`) bundles
`site-packages/opening_hours/opening_hours.abi3.so`. On the build machine
(macOS arm64) that file is a Mach-O arm64 library. Installing the Linux
x86_64 wheel and importing it on macOS fails with
`ImportError: ... (slice is not valid mach-o file)`. So a zipapp built on Linux
runs on Linux only, and the one-binary-for-all-platforms property of five-clis'
current build is lost. The `abi3` tag means one wheel per platform covers every
Python from 3.10, so the build matrix is by operating system and CPU, not by
Python version.

## Alternatives considered

- **`humanized_opening_hours`**: pure Python, which would keep the shiv
  artefact portable, but AGPL-3.0 licensed, last released in 2018 as a beta, and
  built on a `lark-parser` that is itself unmaintained. Its syntax coverage is
  partial and its API centres on French-language output.
- **`opening_hours.js` via a bridge** (for example `pyopening_hours`): the
  reference implementation of the syntax, but it needs a JavaScript runtime and
  the Python bridges are abandoned and GPL.
- **Writing a parser**: rejected by the issue, and the grammar (week numbers,
  holidays, sun events, `+` open ends) is large enough that a partial parser
  would be a liability.

## Consequences

- **A shiv zipapp built on Linux would not run on macOS, but that is one
  distribution route, not a requirement.** fries itself is pure Python, so
  installing it from PyPI with `uv tool install` or `pipx` makes the installer
  pick the right `opening-hours-py` wheel for each machine. The distribution
  choice is open and tracked in
  [five-clis issue 106](https://github.com/mrsixw/five-clis/issues/106). The two
  routes are:
  - *Per-platform zipapps:* the template builds one zipapp per target (macOS
    arm64, macOS x86_64, Linux x86_64 and aarch64 as needed) on matching
    runners, names the artefacts by platform, has the installer choose by
    `uname -sm`, and runs the end-to-end suite on each artefact's own platform.
    A "build once on Linux" release job is not enough on this route.
  - *PyPI install:* publish the package and install with `uv tool install` or
    `pipx`; wheels do the platform selection and no zipapp is shipped.

  If a single portable file is a hard requirement, supersede this ADR with a
  pure-Python parser.
- fries depends on a compiled wheel, so a platform without one (for example a
  platform outside the published list) needs a Rust toolchain to install.
- **Public holidays need a country.** `PH off` is only honoured when
  `parse_hours` is given an ISO 3166-1 country code. Where that code comes from
  (a config setting, or the country in the Nominatim result) is decided with the
  CLI.
- **Open question: time zones.** Opening hours are local wall-clock times, so
  answers are only right if the datetime is in the place's own zone. The
  library can infer a zone from coordinates, but fries does not use that: the
  domain model takes an aware `datetime` from the caller and never looks zones
  up. Who supplies the place's zone (and what happens for a search that crosses
  zones) remains open for the CLI work in
  [issue 6](https://github.com/mrsixw/fries/issues/6).
- Unparsable and missing values are an ordinary outcome, `UnknownHours`, not an
  error, because real OSM data contains both.
