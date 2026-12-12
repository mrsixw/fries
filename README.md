# 🍟 fries

A [Copier](https://copier.readthedocs.io/) template for Python command-line
apps, built on Click, and the repository of the app its default answers render:
**fries**, which shows opening times for burger places near a location, using
OpenStreetMap data.

The template carries the scaffolding of
[five-clis](https://github.com/mrsixw/five-clis): themes, configuration, XDG
directories, caching, shell completions, update checks, a CI and release
pipeline, and the shell, end-to-end and unit test suites. See
[ADR 0001](docs/adr/0001-template-layout.md) for how the repository is laid out.

## Generate an app

You need [uv](https://docs.astral.sh/uv/). Copier runs without installing it:

```bash
uvx copier copy gh:mrsixw/fries my-app
```

Copier asks for these answers. The defaults render fries itself.

| Question | Default | What it is |
| --- | --- | --- |
| `app_name` | `fries` | Distribution name, titles and prose |
| `binary_name` | `app_name` | The executable, and the repository name |
| `package_name` | `app_name` with `-` as `_` | The Python import name |
| `envvar_prefix` | `binary_name` in capitals | Prefix of the variables the app reads, such as `FRIES_NO_COLOUR` |
| `github_owner` | `mrsixw` | Owner of the GitHub repository |
| `copyright_holder` | `Steve Williams` | Name on the MIT `LICENSE` |
| `copyright_year` | `2026` | Year on the `LICENSE` |
| `demo` | yes | Keep the burger and OpenStreetMap code, tests and ADR |
| `description` | from `demo` | One line for `pyproject.toml`, the README and `AGENTS.md` |

To answer without being asked, pass `--data name=value`, or `--defaults` to take
every default:

```bash
uvx copier copy --data app_name=chips --data demo=false gh:mrsixw/fries chips
```

Then:

```bash
cd my-app
git init && git add -A && git commit -m "feat: generate from the fries template"
make format && make lint && make test
```

## Update an app

The generated app keeps its answers in `.copier-answers.yml`. When the template
publishes a new tag, bring the app up to date from a clean working tree:

```bash
uvx copier update --skip-answered
```

Copier 9 asks every question again on `update`, showing the recorded answer as
the default. `--skip-answered` ("Skip questions that have already been answered")
keeps the recorded answers and asks only about questions the new version added.

Review the diff, resolve any conflict markers, and commit. `VERSION` is never
touched by an update, because the app's own release pipeline owns it.

## Try the template from a checkout

```bash
git clone https://github.com/mrsixw/fries && cd fries
uvx copier copy --defaults --vcs-ref=HEAD . /tmp/fries-app
cd /tmp/fries-app && make test && make bats && make e2e
```

`--vcs-ref=HEAD` renders the checked-out commit rather than the latest tag.
Uncommitted edits to the template are rendered too.

## Licence

MIT. See [LICENSE](LICENSE).
