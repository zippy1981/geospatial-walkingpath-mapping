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
walkpath photos describe                 # name where each was taken, from OpenStreetMap
walkpath signs process                   # remove the signs, find the road and wooden posts
walkpath bollards suggest 3              # a row of bollards on paved ground
walkpath review                          # place bollards, correct and approve
walkpath export xcf                      # save GIMP files
walkpath photos map                      # draw the map
```

Every finished picture is labelled "Proposed visualization", because it doesn't show existing
conditions. The original photos are never modified.

What each step needs:

| Step | Needs |
| ---- | ----- |
| Photos and map | nothing extra; describing them needs an internet connection once |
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
walkpath photos describe  # name where each photo was taken from the streets and paths around it
walkpath photos map       # draw output/map/index.html; open it in a browser
```

Photos without a usable GPS position are indexed, but won't appear on the map.
The map opens on New Jersey's 1 ft aerial photos from 2020 (credit: NJ Office of GIS); the
USGS aerial photos and topographic map are in its layer list, for places outside New Jersey.
`settings.example.toml` shows the settings you can change; copy it to `settings.toml`.

`walkpath photos describe` names each photo by where it was taken, such as "Entrance to the
dirt footpath from Wadsworth Terrace at Union Avenue North, looking south". It uses the
streets and paths from OpenStreetMap around the photos' GPS positions, and the compass
direction the phone recorded. The streets are downloaded once into `work/streets.json`;
`--refresh` downloads them again. The descriptions name the photos in the review app and on
the map. Correct one in the review app, and describing again keeps it unless you pass
`--redescribe`. Street and path data © OpenStreetMap contributors, under the
[ODbL](https://www.openstreetmap.org/copyright).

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

The default bollard is a real product, the
[Source 4 Industries 4536RT](https://www.source4industries.com/products/stainless-steel-retractable-bollard-4536rt):
4.5 inches across and 35.5 inches high, key-locked, and lowered into the ground, where it
closes flush. It is drawn in safety yellow, to scale, with [Blender](https://www.blender.org/)
([ADR 0019](docs/adr/0019-render-a-real-bollard-with-blender.md),
[ADR 0024](docs/adr/0024-a-catalogue-of-bollard-models.md)). Either:

- on Python 3.13, run `python -m pip install -e '.[render]'`; or
- install Blender 5 and set `blender` in `settings.toml` to its program file.

```sh
walkpath bollards preview    # draws output/previews/bollard.png, to check that it works
```

The [TrafficGuard RP3504](https://www.trafficguard.net/hubfs/Spec%20Sheets/Round-Post-Key-Lock-Specifications.pdf),
which lifts out instead, can be chosen too. Set `model` in the `[bollard]` settings (see
`settings.example.toml`), or pick it for one photo on the review app's Bollards page. Other
products can be described with the same settings. Each photo keeps the model its bollards
were placed as.

## The road surface

Bollards go on solid pavement, not on gravel or packed earth
([ADR 0023](docs/adr/0023-bollards-on-paved-ground.md)). `walkpath signs process` also finds
the paved and unpaved ground in each photo, and which of them the sign stands by. To find
only that:

```sh
walkpath signs surface              # every photo; corrections made by hand are kept
walkpath signs surface 3 --redetect # one photo, replacing corrections
```

The models get this wrong sometimes. Leaf litter, for example, can be taken for gravel. Check
and correct it on the review app's Signs page.

## Reflective bands on wooden posts

Wooden posts and post-and-rail barriers by the path that have no reflective marker get two
3-inch bands of safety-yellow reflective tape near the top, or, on a rail, a band near each
end ([ADR 0025](docs/adr/0025-reflective-bands-on-wooden-posts.md)). Edging timbers lying
on the ground don't. `walkpath signs process` finds them too. To find only them, or to
change which get bands:

```sh
walkpath markers find                    # every photo; choices made by hand are kept
walkpath markers find 5 --redetect       # one photo, replacing choices
walkpath markers set 5 2 --no-bands      # leave part 2 of photo 5 as it is
```

The bands are drawn in every finished picture, under the bollards, and are a layer of their
own in the GIMP file. Change their colour, size and number in the `[markers]` settings.

## Placing bollards

The quickest way is to let `walkpath` suggest a row, then adjust it in the review app:

```sh
walkpath bollards suggest 3
```

The row goes across the paved ground nearest the sign. If the sign is by gravel or packed
earth, that is the nearest paved ground, not the road the sign is on. The outer bollards stand
at the edges, so nothing can drive around them. There are enough of them that no gap is wider
than 48 inches: too narrow for a side-by-side (about 50 inches wide) or a car, wide enough for
bicycles and wheelchairs. Change the gap with `clear_gap` in the `[bollard]` settings, or for one
photo on the Bollards page. A path too narrow for two bollards with 36 inches between them
gets one, in the middle.

Bollards can also be placed by hand. Give the foot of each as fractions of the photo's width
and height, from the top left corner:

```sh
walkpath bollards place PXL_20261223_122229756.jpg 0.35 0.72 0.65 0.72
walkpath bollards place 3 0.2 0.8 0.8 0.8 --count 4    # 4 in a row, evenly spaced
walkpath bollards render                               # draw every picture again
```

The pictures are saved in `output/previews/`, labelled "Proposed visualization". Each one
comes in two versions: `<photo>.jpg` with the bollards as placed, and `<photo>-collapsed.jpg`
with all of them lowered. If the bollards look too large or too small, correct `--horizon`
(the height of the horizon, as a fraction from the top) or `--eye-height` (how high the
camera was held, in meters). To keep something in front of the bollards, such as a tree,
paint it white in a black image of the same size and save that as
`work/photos/<photo>/mask-foreground.png`.

## Reviewing in the browser

```sh
python -m pip install -e '.[review]'    # once
walkpath review
```

The review app lists the photos by where they were taken, shows each next to its result, and
lets you:

- **Where it was taken:** correct the photo's description, or describe every photo from the
  map;

- **Signs:** correct what gets removed by dragging lines and rectangles on the picture, then
  remove the signs again. Correct the paved and unpaved ground the same way, and what the
  sign stands by;
- **Bollards:** choose the model, have a row suggested, or click where a bollard should
  stand. Move, resize, turn, space, raise and lower them, and adjust the horizon, light and
  shadows. Clicks on unpaved ground are refused when the sign stands by unpaved ground;
- **Markers:** see which wooden posts and rails were found, which already have a marker,
  and choose which get reflective bands;
- **Show sizes:** draw the estimated road width, sign size and every gap between bollards.
  A gap is red if a side-by-side could get through or a wheelchair couldn't;
- **Map:** the map of all the photos. Each marker links back to its photo;
- approve or reject the result, export its GIMP file and update the map.

Changes are saved at once. The app only accepts connections from your own computer
([ADR 0022](docs/adr/0022-review-in-a-local-streamlit-app.md)). To use it from another
computer on a trusted network, run `walkpath review --address 0.0.0.0`; the app has no login.
A map updated from the app links back to the address it was opened at. A map drawn with
`walkpath photos map` links to `review_url` in the settings, or `--review-url`.

## GIMP files

```sh
walkpath export xcf                                 # every approved photo
walkpath export xcf PXL_20261223_122229756.jpg      # one photo, approved or not
walkpath photos map                                 # the map then links to these files
```

Each file in `output/gimp/` has the untouched photo at the bottom, the version without signs
above it, the reflective bands, and every bollard and shadow in a layer of its own. This needs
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
├── bollards.py         # the bollard models, spacing and render jobs
├── camera.py           # perspective of a photograph
├── composition.py      # combines photo and bollards
├── database.py         # SQLite project database
├── detection.py        # find and outline signs
├── images.py           # image and mask files
├── inpainting.py       # reconstruct the background
├── layout.py           # where bollards may stand; a suggested row
├── markers.py          # wooden posts and rails, and their reflective bands
├── review.py           # what the review app does to pictures
├── review_app.py       # the review page, run by Streamlit
├── signs.py            # sign removal, surface and wood steps, and their caching
├── sizes.py            # estimated sizes, drawn over a picture
├── surface.py          # paved and unpaved ground
├── mapping.py          # Folium map
├── places.py           # describes where a photo was taken, from OpenStreetMap streets
├── metadata.py         # EXIF metadata, read-only
├── project.py          # locations of generated files
├── gimp_export.py      # runs GIMP
├── gimp_script.py      # assembles the layers, runs inside GIMP
├── google_photos.py    # shared album page parsing and photo downloads
└── commands/
    ├── bollards.py     # `walkpath bollards ...`
    ├── export.py       # `walkpath export ...`
    ├── markers.py      # `walkpath markers ...`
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
