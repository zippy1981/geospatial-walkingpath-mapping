# Geospatial walking path mapping

[![CI](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/ci.yml/badge.svg)](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/ci.yml)
[![CodeQL](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/codeql.yml/badge.svg)](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/codeql.yml)
[![Lint Markdown](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/markdown-lint.yml/badge.svg)](https://github.com/zippy1981/geospatial-walkingpath-mapping/actions/workflows/markdown-lint.yml)

A Python app that will take photographs of the entrances to town-owned wooded land with
walking paths, and render improvements to them. It is packaged as one executable,
**`walkpath`**, built with [Cyclopts](https://cyclopts.readthedocs.io/).

## From photos to proposals

After the [development setup](#development-setup):

```sh
walkpath photos download                 # get the photos
walkpath photos index                    # read their positions
walkpath signs process                   # remove the signs
walkpath review                          # place bollards, correct and approve
walkpath export xcf                      # save GIMP files
walkpath photos map                      # draw the map
```

Every finished picture is labelled "Proposed visualization", because it doesn't show existing
conditions. The original photos are never modified.

What each step needs:

| Step | Needs |
| ---- | ----- |
| Photos and map | nothing extra |
| Signs | the `ai` extra, about 1 GB of models, 4 GB of free memory |
| Bollards | the `render` extra (Python 3.13 only), or Blender 5 |
| Review | the `review` extra |
| GIMP files | GIMP 3 |

On **Linux** and **Windows 11** with Python 3.13, this installs all of the extras (in
PowerShell, too):

```sh
python -m pip install -e '.[ai,render,review]' --extra-index-url https://download.pytorch.org/whl/cpu
```

Get GIMP 3 from your Linux distribution, or on Windows with `winget install GIMP.GIMP.3`. If
`walkpath` doesn't find it, or you use an installed Blender, set their locations as shown in
`settings.example.toml`.

## Getting the photos

The photos live in a Google Photos shared album and are never committed to this repository
([ADR 0015](docs/adr/0015-download-photos-from-a-shared-album.md)). After the
[development setup](#development-setup), put the album's link in `.secrets.toml`
(git-ignored), or set the `DYNACONF_ALBUM_URL` environment variable:

```toml
album_url = "https://photos.app.goo.gl/..."
```

Then download the originals into `photos/` (also git-ignored). Run it again to fetch only
new photos:

```sh
walkpath photos download
```

## Indexing the photos

```sh
walkpath photos index     # read EXIF metadata into work/walkpath.db; originals are never modified
walkpath photos list      # what was found
walkpath photos status    # how many photos are at each step
walkpath photos map       # draw output/map/index.html; open it in a browser
```

Photos without a usable GPS position are indexed, but won't appear on the map.
`settings.example.toml` shows the settings you can change; copy it to `settings.toml`.

## Removing the signs

This step uses AI models that run on your own computer. A GPU is not needed. Install the
extra packages once (the second line picks the smaller CPU-only build of PyTorch):

```sh
python -m pip install -e '.[ai]' \
  --extra-index-url https://download.pytorch.org/whl/cpu
```

Then:

```sh
walkpath signs process                       # every photo; finished work is skipped
walkpath signs process PXL_20261223_122229756.jpg
```

The first run downloads about 1 GB of models. The masks and the result are saved in
`work/photos/<photo>/`. Without the AI packages the signs can't be found automatically
([ADR 0018](docs/adr/0018-local-models-for-sign-removal.md)).

## The bollard

The bollard is a real product, the
[TrafficGuard RP3504](https://www.trafficguard.net/hubfs/Spec%20Sheets/Round-Post-Key-Lock-Specifications.pdf):
4.5 inches across, 36 inches high, yellow (RAL 1028), key-locked into a ground sleeve that is
flush with the ground when the bollard is out. It is drawn to scale with
[Blender](https://www.blender.org/)
([ADR 0019](docs/adr/0019-render-a-real-bollard-with-blender.md)). Either:

- on Python 3.13, run `python -m pip install -e '.[render]'`; or
- install Blender 5 and set `blender` in `settings.toml` to its program file.

```sh
walkpath bollards preview    # draws output/previews/bollard.png, to check that it works
```

## Placing bollards

Give the foot of each bollard as fractions of the photo's width and height, from the top
left corner:

```sh
walkpath bollards place PXL_20261223_122229756.jpg 0.35 0.72 0.65 0.72
walkpath bollards place 3 0.2 0.8 0.8 0.8 --count 4    # 4 in a row, evenly spaced
walkpath bollards render                               # draw every picture again
```

The pictures are saved in `output/previews/`, labelled "Proposed visualization". If the
bollards look too large or too small, correct `--horizon` (the height of the horizon, as a
fraction from the top) or `--eye-height` (how high the camera was held, in meters). To keep
something in front of the bollards, such as a tree, paint it white in a black image of the
same size and save that as `work/photos/<photo>/mask-foreground.png`.

## Reviewing in the browser

```sh
python -m pip install -e '.[review]'    # once
walkpath review
```

The review app shows each photo next to its result, and lets you:

- **Signs:** correct what gets removed by dragging lines and rectangles on the picture, then
  remove the signs again;
- **Bollards:** click where a bollard should stand, move, resize, turn and space them, and
  adjust the horizon, light and shadows;
- approve or reject the result, export its GIMP file and update the map.

Changes are saved at once. The app only accepts connections from your own computer
([ADR 0022](docs/adr/0022-review-in-a-local-streamlit-app.md)). To use it from another
computer on a trusted network, run `walkpath review --address 0.0.0.0`; the app has no login.

## GIMP files

```sh
walkpath export xcf                                 # every approved photo
walkpath export xcf PXL_20261223_122229756.jpg      # one photo, approved or not
walkpath photos map                                 # the map then links to these files
```

Each file in `output/gimp/` has the untouched photo at the bottom, the version without signs
above it, and every bollard and shadow in a layer of its own. This needs
[GIMP 3](https://www.gimp.org/downloads/); GIMP 2 doesn't work
([ADR 0021](docs/adr/0021-write-gimp-files-with-gimp.md)).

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
├── config.py           # Dynaconf settings (settings.toml, .secrets.toml, DYNACONF_*)
├── errors.py           # expected failures, reported without a traceback
├── blender.py          # runs Blender
├── blender_scene.py    # the 3D scene, runs inside Blender
├── bollards.py         # the bollard product and its render jobs
├── camera.py           # perspective of a photograph
├── composition.py      # combines photo and bollards
├── database.py         # SQLite project database
├── detection.py        # find and outline signs
├── images.py           # image and mask files
├── inpainting.py       # reconstruct the background
├── review.py           # what the review app does to pictures
├── review_app.py       # the review page, run by Streamlit
├── signs.py            # sign removal steps and their caching
├── mapping.py          # Folium map
├── metadata.py         # EXIF metadata, read-only
├── project.py          # locations of generated files
├── gimp_export.py      # runs GIMP
├── gimp_script.py      # assembles the layers, runs inside GIMP
├── google_photos.py    # shared album page parsing and photo downloads
└── commands/
    ├── bollards.py     # `walkpath bollards ...`
    ├── export.py       # `walkpath export ...`
    ├── review.py       # `walkpath review`
    ├── photos.py       # `walkpath photos ...`
    └── signs.py        # `walkpath signs ...`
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
