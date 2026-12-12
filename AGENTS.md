# Agent Instructions

## Project Overview

- **fries** is a [Copier](https://copier.readthedocs.io/) template for Python
  command-line apps built on Click. Its default answers render **fries**, an app
  that shows opening times for burger places near a location, using
  OpenStreetMap data
  ([five-clis ADR 0002](https://github.com/mrsixw/five-clis/blob/main/docs/adr/0002-separate-template-repo-fries.md)).
- The whole repository is the template. The root holds what is about the
  template; `template/` holds what a generated app receives. See
  [ADR 0001](docs/adr/0001-template-layout.md).
- Work is tracked in the [v0.1 milestone](https://github.com/mrsixw/fries/milestone/1).
- The scaffolding comes from [five-clis](https://github.com/mrsixw/five-clis).
  Its runtime modules are copied into `template/src/{{package_name}}/` until the
  library replaces them (fries issue 8).

## Project Structure

- `copier.yml` — the questions, their validators, and the Copier settings
- `template/` — everything a generated app gets
  - `*.jinja` files are rendered; the suffix is removed. A file without it is
    copied as it is.
  - `src/{{package_name}}/` — the app's package: five-clis' runtime modules, and
    `{% if demo %}osm{% endif %}/`, the OpenStreetMap code
  - `tests/` — unit tests, `tests/e2e/`, `tests/bats/`; the demo's tests and
    fixtures carry `{% if demo %}...{% endif %}` in their names
  - `.github/workflows/ci.yml.jinja` — the generated app's pipeline
  - `{{_copier_conf.answers_file}}.jinja` — writes `.copier-answers.yml`, which
    `copier update` reads
- `.github/workflows/ci.yml` — this repository's CI: it renders the template and
  runs the generated app's tests
- `docs/adr/` — decisions about the template. The generated app has its own
  `template/docs/adr/`.
- `README.md`, `LICENSE`, this file — about the template, not rendered

## Environment

- Python >= 3.11
- Package manager: **uv** (not pip). Copier runs as `uvx copier ...`; CI pins
  the version.

## Common Commands

- Render the defaults: `uvx copier copy --defaults --vcs-ref=HEAD . /tmp/app`
  (without `--vcs-ref=HEAD` Copier renders the latest tag, not your edits)
- Render other answers: add `--data app_name=chips --data demo=false`
- In the render: `make format && make lint && make test && make bats && make e2e`
- Show your edits to a rendered file's source: edit under `template/`, never in
  the render.

## Rules for editing the template

- **Everything the app names is a variable.** No `fries`, `FRIES` or
  `mrsixw/fries` in `template/` outside the demo files' deliberate links. CI
  renders `app_name=chips` with `demo=false` and greps the result for leftovers.
- **Only add `.jinja` to a file that needs it.** Shell scripts use `${#var}`,
  which Jinja reads as the start of a comment; a file that can stay plain should.
- **GitHub Actions expressions** are `${{ ... }}`, which Jinja reads as its own.
  In `template/.github/workflows/ci.yml.jinja` each is wrapped in `raw` and
  `endraw` tags. Keep it that way for new ones.
- **A render that is not clean is a bug.** `make lint` must pass in a fresh
  render with the default answers, so check line lengths black would change.
- **A conditional file or directory** puts the condition in its name, such as
  `{% if demo %}osm{% endif %}`; it renders to nothing and Copier skips it.
- A question's default must render fries; the validator must reject answers that
  would produce a broken app.

## Testing

- The template's tests are the generated app's tests: CI renders it and runs
  `make test`, `make bats` and `make e2e` there.
- The generated app follows the house rules below, and its own `AGENTS.md`
  repeats them for people working on it.
- Live tests that touch Nominatim or Overpass sit behind the `live` marker, are
  deselected by default, and are never run by CI.

## Public servers

Nominatim and Overpass are shared public services with usage policies, and an
address that misbehaves can be banned (Overpass may have banned the address
that recorded this repo's fixtures, after answering 502 and timeouts).

- Record a fixture with `curl -A "fries/<version> (+https://github.com/mrsixw/fries)"`,
  one request at a time, a handful in total, and never repeat one you already
  have.
- Never run the live tests, or a future CLI, against the public servers without
  a persistent cache. Without one, every run is a fresh request.

## Code

- **No magic numbers.** Timeouts, radii, TTLs, status codes and rate limits are
  named module-level constants (`Final`), use `http.HTTPStatus` for status
  codes, and tests assert against the names. Plain `0`/`1` for counting is fine.
- **Constants go at the top**, in one block below the imports and `__all__`.
- Every module declares `__all__`. A leading `_` means "internal to this module".
- stdout for data; stderr for progress, warnings and errors.
- No bare `except Exception` — catch specific types.

## Decisions

- A pull request that makes a hard-to-reverse choice adds an ADR in `docs/adr/`.
  Never rewrite an accepted ADR; supersede it with a new one.

## Agent Instruction Files

`AGENTS.md` is the single source of truth. `CLAUDE.md` and `GEMINI.md` are
symlinks to it, so there is one file to edit. The generated app gets the same
two, plus `.github/copilot-instructions.md`, from `template/`.

## Commit Messages

- Use Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`, `ci:`).
- **A `!` after the type, or the words "BREAKING CHANGE" anywhere in the body,
  releases a new MAJOR version** under mkver, which scans every commit line for
  the marker as a substring. Use one only when you mean to change the first
  number. When you need to write about them, break the string.
- Template versions are this repository's git tags: a tag is what
  `copier update` moves apps to.

## Spelling

- **British English, wherever we choose the words:** prose, comments,
  docstrings, commit messages, PR text and our own identifiers (`colour`,
  `behaviour`, `initialise`, `artefact`). Names someone else chose keep their
  spelling.

## Code Quality

- **Before every commit:** render the defaults and run
  `make format && make lint && make test && make bats && make e2e` in the render.
