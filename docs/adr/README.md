# Architecture Decision Records

This directory records the significant decisions made for this project, using
the lightweight format described in [ADR 0001](0001-record-architecture-decisions.md).
ADRs 0001–0013 were adopted from the sibling
[christmas-cards](https://github.com/zippy1981/christmas-cards) project.

| ADR | Title | Status |
| --- | ----- | ------ |
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-use-cyclopts-for-the-cli.md) | Use Cyclopts for the command-line interface | Accepted |
| [0003](0003-single-entry-point-with-subcommands.md) | Expose every command as a subcommand of a single `walkpath` entry point | Accepted |
| [0004](0004-packaging-and-project-layout.md) | Use a `src` layout, `pyproject.toml`, Hatchling and PEP 735 dependency groups | Accepted (amended by 0012) |
| [0005](0005-virtual-environments-for-development.md) | Use standard-library virtual environments and pip for development | Accepted (lock file: superseded by 0012) |
| [0006](0006-supported-python-versions.md) | Support Python 3.12 and newer | Accepted |
| [0007](0007-linting-formatting-and-type-checking.md) | Use Ruff for linting/formatting and mypy (strict) for type checking | Accepted |
| [0008](0008-testing-and-code-coverage.md) | Test with pytest and report coverage from coverage.py inside GitHub | Accepted |
| [0009](0009-ci-with-github-actions.md) | Run CI on GitHub Actions, preferring first-party actions | Accepted |
| [0010](0010-release-process.md) | Release by tag to GitHub Releases with build provenance | Accepted |
| [0011](0011-dependency-management-with-dependabot.md) | Keep dependencies current with Dependabot, guarded by dependency review and CodeQL | Accepted |
| [0012](0012-pinned-requirements-txt.md) | Pin the development environment in a generated `requirements.txt` | Accepted |
| [0013](0013-dev-container-with-powershell.md) | Provide a Python dev container with PowerShell | Accepted |
| [0014](0014-protect-main-with-squash-only-prs.md) | Protect `main` and merge only squashed pull requests | Accepted |
| [0015](0015-download-photos-from-a-shared-album.md) | Download photos from a Google Photos shared album, and never commit them | Accepted |
| [0016](0016-photo-editor-architecture.md) | Build the entrance photo editor as resumable stages around a SQLite database | Accepted |
| [0017](0017-standalone-folium-map.md) | Draw the map as a standalone Folium page | Accepted |
| [0018](0018-local-models-for-sign-removal.md) | Remove signs with Grounding DINO, SAM 2 and LaMa, run locally | Accepted |
| [0019](0019-render-a-real-bollard-with-blender.md) | Render a real bollard product to scale with Blender | Accepted; product superseded by [0024](0024-a-catalogue-of-bollard-models.md) |
| [0020](0020-composite-from-saved-parameters.md) | Rebuild every picture from saved parameters and separate layers | Accepted |
| [0021](0021-write-gimp-files-with-gimp.md) | Let GIMP 3 itself write the layered files | Accepted |
| [0022](0022-review-in-a-local-streamlit-app.md) | Review and correct pictures in a local Streamlit app | Accepted |
| [0023](0023-bollards-on-paved-ground.md) | Find the road surface and put bollards on paved ground only | Accepted |
| [0024](0024-a-catalogue-of-bollard-models.md) | Choose from a catalogue of bollard models; default to a retractable one | Accepted |
| [0025](0025-reflective-bands-on-wooden-posts.md) | Add reflective bands to wooden posts and rails that lack a marker | Accepted |
| [0026](0026-new-jersey-aerial-photos.md) | Show New Jersey's own aerial photos on the map | Accepted |
| [0027](0027-describe-photos-from-openstreetmap.md) | Describe where photos were taken from OpenStreetMap streets and paths | Accepted |

## Adding a new ADR

1. Copy [`template.md`](template.md) to `NNNN-short-title.md`, using the next free number.
2. Fill it in and set the status to **Proposed** in your pull request.
3. Change the status to **Accepted** when the PR merges, and add a row to the table above.
4. Never rewrite an accepted ADR's decision. To change course, write a new ADR and mark
   the old one **Superseded by NNNN**.
