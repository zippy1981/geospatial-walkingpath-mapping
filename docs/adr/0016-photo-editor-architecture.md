# 0016. Build the entrance photo editor as resumable stages around a SQLite database

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

The app visualizes proposed changes to footpath entrances: it removes the regulatory signs
from geotagged photographs, adds removable yellow bollards, and produces a map, layered GIMP
files and a review interface. The steps have very different costs (AI inference takes
minutes on a CPU, compositing takes seconds) and very different dependencies (PyTorch,
Blender, GIMP). The original specification also proposed a `footpath` command, `uv`-only
environments and `config.yaml`, which conflict with earlier ADRs.

## Decision

- Each stage is a module with its own command group, and communicates with the others only
  through the project database and files. The stages are index, map, signs (detect, segment,
  inpaint), bollards (render, place, composite), export and review.
- The database is SQLite through the standard library, in `work/walkpath.db`.
- `photos/` is read-only input, `work/` holds reproducible intermediates and `output/` holds
  finished files. All three are git-ignored, and none of the originals is ever written to.
- Heavy dependencies are optional extras, imported only by the command that needs them. The
  base install indexes photographs and draws the map with no AI model, Blender or GIMP.
- GIMP runs as a separate process, because its Python API only exists inside GIMP's own
  Python runtime.
- Models run locally, on the CPU by default. No hosted or paid service is used.
- Everything produced is labelled as a proposed visualization.
- Earlier ADRs win over the specification: `walkpath` stays the only command
  ([0003](0003-single-entry-point-with-subcommands.md)), pip and `requirements.txt` stay
  ([0005](0005-virtual-environments-for-development.md),
  [0012](0012-pinned-requirements-txt.md)), and settings come from Dynaconf
  ([0015](0015-download-photos-from-a-shared-album.md)) instead of `config.yaml`.

## Alternatives considered

- **ExifTool.** Reads more formats, but is a Perl program to install separately, above all on
  Windows. Pillow, needed anyway, reads every field we record from JPEGs.
- **GeoPandas and Shapely.** We only plot points, so they would add GDAL for nothing.
- **An ORM.** Too much for a handful of tables.

## Consequences

- Any stage can be rerun, or interrupted and resumed, without repeating the others.
- Changing a photograph's content sends it back to the first status. Moving it does not.
- Other photo formats, such as HEIC, need to be converted to JPEG first.
