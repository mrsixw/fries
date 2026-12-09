# Agent Instructions

## Project Overview
- **fries** shows opening times for burger places near a location, using
  OpenStreetMap data. It is also the Copier template for apps built on the
  [fiveclis](https://github.com/mrsixw/five-clis) library
  ([five-clis ADR 0002](https://github.com/mrsixw/five-clis/blob/main/docs/adr/0002-separate-template-repo-fries.md)).
- Work is tracked in the [v0.1 milestone](https://github.com/mrsixw/fries/milestone/1).
- Domain code lives in `src/fries/osm/`, a subpackage that imports nothing from
  the rest of `fries`, so it can drop into whatever layout the template chooses.
  There is no CLI yet.

## Project Structure
- `src/fries/osm/` — OpenStreetMap domain code
  - `hours.py` — `opening_hours` parsing and "open now?" questions; the only
    module that imports the parser library
  - `http.py` — shared `requests` session and the identifying User-Agent
  - `cache.py` — the `Cache` protocol the clients take (the real cache comes
    from the fiveclis library, issue 8)
  - `nominatim.py` — place name to coordinates, throttled to one request per second
  - `overpass.py` — burger places within a radius of a point
- `tests/` — pytest suite mirroring the source modules; `tests/fixtures/` holds
  real responses recorded once with curl from the live services (see
  "Public servers" below); a hand-made fixture says in a comment that it is synthetic
- `docs/adr/` — architecture decision records
- `pyproject.toml` — project metadata, dependencies, tool config

## Environment
- Python >= 3.11
- Package manager: **uv** (not pip). Use `uv sync --locked --extra test --extra lint`, `uv run`.

## Common Commands
- `uv run pytest -v` — run tests
- `uv run ruff check .` and `uv run black --check .` — lint and formatting
- `uvx --from typos==1.48.0 typos . .github` — spell check, the version CI runs

## Module API contract
- A leading `_` means "internal to this module". Anything a sibling module
  imports must not have one, and must appear in that module's `__all__`.
- Every module in `src/fries/` declares `__all__`. Add new public names to it.
- Reach other modules through their public names only. If you need something a
  module keeps private, widen that module's API deliberately — rename it and add
  it to `__all__` — rather than reaching past the underscore.
- The same applies to third-party libraries: depend on their documented API, not
  on internals that can change in a patch release. Wrap a library so the rest of
  fries does not import it directly.
- `tests/test_public_api.py` enforces this.

## Code
- **No magic numbers.** Timeouts, radii, TTLs, status codes and rate limits are
  named module-level constants (`Final`), use `http.HTTPStatus` for status
  codes, and tests assert against the names. Plain `0`/`1` for counting is fine.
- **Constants go at the top**, in one block below the imports and `__all__`.

## Testing
- Drive the code through its public boundary — a module's public functions —
  and fake only what lies beyond it: HTTP (`requests-mock`), the clock
  (`freezegun`, or injected `clock`/`sleep` callables), the filesystem
  (`tmp_path`), the environment (`monkeypatch.setenv`). Never mock fries' own
  modules or private functions.
- Assert on what a caller can observe: return values, exceptions, requests sent.
- Live tests that touch real services sit behind the `live` marker, are
  deselected by default, and run only with `FRIES_LIVE=1 uv run pytest -m live`.
  Keep them to a handful of requests and respect the services' usage policies.

## Public servers
Nominatim and Overpass are shared public services with usage policies, and an
address that misbehaves can be banned (Overpass may have banned the address
that recorded this repo's fixtures, after answering 502 and timeouts).

- Record a fixture with `curl -A "fries/<version> (+https://github.com/mrsixw/fries)"`,
  one request at a time, a handful in total, and never repeat one you already
  have.
- Never run the live tests, or a future CLI, against the public servers without
  a persistent cache. Without one, every run is a fresh request.

## Decisions
- A pull request that makes a hard-to-reverse choice adds an ADR in `docs/adr/`.
  Never rewrite an accepted ADR; supersede it with a new one.

## Agent Instruction Files
`AGENTS.md` is the single source of truth. `CLAUDE.md` and `GEMINI.md` are
symlinks to it, so there is one file to edit.

## Commit Messages
- Use Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`, `ci:`).
- **A `!` after the type, or the words "BREAKING CHANGE" anywhere in the body,
  releases a new MAJOR version** under mkver, which scans every commit line for
  the marker as a substring. Use one only when you mean to change the first
  number. When you need to write about them, break the string.

## Spelling
- **British English, wherever we choose the words:** prose, comments,
  docstrings, commit messages, PR text and our own identifiers (`colour`,
  `behaviour`, `initialise`, `artefact`). Names someone else chose keep their
  spelling.
- The spell check runs `typos` with `locale = "en-gb"` in `pyproject.toml`. A
  name that someone else chose goes in its `extend-ignore-re` list, with a
  comment saying whose name it is.

## Code Quality
- **Before every commit:** `uv run ruff check . && uv run black --check . && uv run pytest -v`
  and the spell check.
- stdout for data; stderr for progress/warnings/errors
- No bare `except Exception` — catch specific types
