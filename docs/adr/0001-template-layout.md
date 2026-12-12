# 0001. The whole repository is the template

## Status

Accepted, 2026-12-12.

## Context

[five-clis ADR 0002](https://github.com/mrsixw/five-clis/blob/main/docs/adr/0002-separate-template-repo-fries.md)
put the Copier template in this repository, and said that with its default
answers it renders **fries**, a real app. Two shapes would satisfy that. The
repository could hold a runnable fries app with a template generated or copied
from it, or the template could be the repository's content with fries as what it
renders. Issues [1](https://github.com/mrsixw/fries/issues/1) and
[2](https://github.com/mrsixw/fries/issues/2) ask for the second: the template,
its default answers, and CI that renders it.

Before this decision the repository held fries' domain code, its tests, and a
stopgap CI. The decision decides where each of those goes.

## Decision

**The whole repository is the template.** `copier.yml` at the root sets
`_subdirectory: template` and `_templates_suffix: .jinja`. Everything a
generated app receives lives under `template/`. Nothing in the repository is
both a runnable app and a template, so there is no second copy to keep in step.

**What is templated.** Under `template/`, a file ending in `.jinja` is rendered
and loses the suffix; any other file is copied byte for byte. That covers the
scaffolding from five-clis (`Makefile`, the CI workflow, `install.sh`, `utils/`,
`tests/bats/`, `tests/e2e/`, `AGENTS.md` and its symlinks, `mkver.conf`,
`pyproject.toml` with its en-gb `typos` configuration, the docs and manual), the
app's runtime modules, and the fries demo. The questions are `app_name`,
`binary_name`, `package_name`, `envvar_prefix`, `github_owner`,
`copyright_holder`, `copyright_year`, `demo` and `description`. Each has a
validator, and a default that renders fries.

**What is fixed.** The root files describe the template, not an app, so they
are not rendered: `README.md`, `AGENTS.md`, `LICENSE`, `docs/adr/` and
`.github/workflows/ci.yml`. `utils/rename.py` is not in the template; the
questions replace it. `VERSION` is in `_skip_if_exists`, so an update never
resets a version the app's own release pipeline has moved on.

**The `demo` switch.** `demo` (default yes) keeps the burger and OpenStreetMap
code: `src/<package>/osm/`, its tests, its recorded fixtures, its ADR, the
`opening-hours-py` dependency, and the `live` test marker. The condition is in
the file or directory name, such as `{% if demo %}osm{% endif %}`. A name that
renders empty is skipped, so the files vanish without a conditional inside
each. Where a shared file mentions the demo (`pyproject.toml`, `AGENTS.md`) it
uses `{% if demo %}` blocks. The demo is therefore the template's default
content and also a worked example that other answers can drop.

**The delimiters.** Copier's default Jinja delimiters stay, `{{ }}` and `{% %}`.
The clash is GitHub Actions' `${{ ... }}` in `ci.yml.jinja`, and each such
expression is wrapped in `raw` and `endraw` tags. Shell has a second clash:
`${#var}` opens a Jinja comment, so a shell file that does not need a variable
is not given the `.jinja` suffix, and `tests/bats/helpers/common.bash` is plain
for that reason.

**Updates.** A generated app records its answers in `.copier-answers.yml`,
written by `template/{{_copier_conf.answers_file}}.jinja`. The app owner runs
`copier update --skip-answered` from a clean working tree when the template has
a new tag, reviews the three-way merge Copier produces, resolves conflicts, and
commits. Without `--skip-answered`, Copier 9 asks every question again on an
update, offering the recorded answer as the default; with it, only questions the
new version added are asked.

**Versions.** The template's versions are this repository's git tags, which is
what Copier reads. A tag is a promise that `copier update` to it is safe to
review. Until the first tag, `copier copy` renders the default branch's head.

## Evidence

- A render with the default answers, run with `make format`, `make lint`,
  `make test`, `make bats` and `make e2e`, passes, and its `src/fries/osm`,
  tests, fixtures and ADR are identical to the files this repository held
  before, apart from names that had to become variables.
- A render with `app_name=chips`, `envvar_prefix=CHIPS`, `package_name=chips` and
  `demo=false` passes the same targets. The CI added with this decision does both
  on every pull request, and fails if the second contains `fries` outside a short
  list of deliberate exceptions.
- Copier follows symlinks unless told otherwise, so `CLAUDE.md`, `GEMINI.md` and
  `.github/copilot-instructions.md` would become three copies of `AGENTS.md`.
  `_preserve_symlinks: true` keeps them links.
- Copier ships no clock without the `jinja2-time` extension, which is not
  installed with it, so `copyright_year` is a question with a fixed default.

## Alternatives considered

- **A runnable fries app at the root, with the template generated from it.**
  Rejected: the app and the template would be two sources of one truth, and
  turning app code into a template mechanically means deciding which words are
  names. Writing the template directly makes that decision once, in the open.
- **`_subdirectory` omitted, the repository root rendered.** Rejected: the
  template's own README, `AGENTS.md`, licence and CI would all need excluding or
  escaping, and a mistake would put them in someone else's app.
- **Custom delimiters, such as `[[ ]]`.** Rejected: bash's `[[` appears all over
  the shell scripts and bats tests, which would clash far more often than
  `${{ }}` does in one workflow. Changing only the comment delimiters would fix
  the `${#` case but leave every file in the repository with unfamiliar Jinja.
- **A `demo` that is a separate Copier template layered on top.** Rejected: two
  templates to version, and an app that began without the demo could not add it
  with `copier update`.
- **A separate question for the repository name.** Rejected for now. The
  repository is named after the binary. A question can be added without
  breaking apps that already have answers.

## Consequences

- An edit to a template file is checked by rendering, not by running the file in
  place, so CI is the safety net and the render is the check to run locally.
- `copier update` is only as good as the template's tags. A change to a rendered
  file that apps are likely to have edited should be rare, and described in the
  tag's release notes.
- The generated app carries its own copies of five-clis' runtime modules until
  [fries issue 8](https://github.com/mrsixw/fries/issues/8) replaces them with
  the library. Apps then move onto the library with a template update.
- `copyright_year` needs bumping by hand each year, or the answer given.
- Making the two render jobs required checks needs a change in the repository's
  Terraform, which is outside this repository.
