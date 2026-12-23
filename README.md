# Geospatial walking path mapping

[![CI](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/ci.yml/badge.svg)](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/ci.yml)
[![CodeQL](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/codeql.yml/badge.svg)](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/codeql.yml)
[![Lint Markdown](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/markdown-lint.yml/badge.svg)](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/markdown-lint.yml)

A Python app that will take photographs of the entrances to town-owned wooded land with
walking paths, and render improvements to them. It is packaged as one executable,
**`walkpath`**, built with [Cyclopts](https://cyclopts.readthedocs.io/).

This is the project skeleton. There are no subcommands yet.

## Development setup

You need Python 3.12 or newer (3.13 is the default; see `.python-version`). Always
work inside a virtual environment ([ADR 0005](docs/adr/0005-virtual-environments-for-development.md)).

```sh
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt -e .
```

`requirements.txt` pins every runtime and dev dependency and is generated from
`pyproject.toml`, so don't edit it by hand. After changing dependencies in `pyproject.toml`,
regenerate it (CI fails if it is out of date;
[ADR 0012](docs/adr/0012-pinned-requirements-txt.md)):

```sh
pip install uv
uv pip compile pyproject.toml --group dev --universal --python-version 3.12 -o requirements.txt
```

The dev container (`.devcontainer/`) has Python 3.13 and PowerShell, and runs the venv
setup above automatically ([ADR 0013](docs/adr/0013-dev-container-with-powershell.md)).

Common tasks (the same commands CI runs):

```sh
pytest                  # tests + coverage (terminal, coverage.xml, htmlcov/)
ruff check .            # lint
ruff format .           # format
mypy                    # strict type-check
walkpath --help         # try the CLI
```

## Project layout

```text
src/walkingpath_mapping/
├── cli.py              # root `walkpath` app; registers subcommand groups
├── errors.py           # expected failures, reported without a traceback
└── commands/           # one module per subcommand group
tests/                  # pytest suite (coverage gate: 90%)
docs/adr/               # architecture decision records
```

## Contributing

`main` is protected. Work on a branch and open a pull request, which is squash-merged once
CI is green. No review is required
([ADR 0014](docs/adr/0014-protect-main-with-squash-only-prs.md)).

## Adding a subcommand group

1. Create `src/walkingpath_mapping/commands/<name>.py` with an `app = App(name="<name>", help=...)`
   and `@app.command` functions that **return** their result.
2. Register it in `cli.py`:
   `app.command("walkingpath_mapping.commands.<name>:app", name="<name>", help="...")`.
3. Add tests in `tests/test_<name>.py` using the `run_cli` fixture.

See [ADR 0003](docs/adr/0003-single-entry-point-with-subcommands.md) for the reasoning.

## Architecture decisions

Significant decisions are recorded as ADRs in [`docs/adr/`](docs/adr/README.md).
