"""``walkpath export``: save finished pictures as GIMP files."""

from pathlib import Path

from cyclopts import App

from walkingpath_mapping.commands.bollards import photo_layers, preview_path, render_photo
from walkingpath_mapping.commands.markers import marker_layers
from walkingpath_mapping.composition import (
    Layer,
    background,
    load_placements,
    load_scene,
    photo_camera,
    photo_model,
)
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Database, Photograph, Status
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.gimp_export import export_xcf, gimp_command
from walkingpath_mapping.images import open_upright
from walkingpath_mapping.project import output_dir, project_database, work_dir
from walkingpath_mapping.signs import photo_files
from walkingpath_mapping.sizes import photo_measures, sizes_layer

app = App(name="export", help="Save finished pictures as GIMP files.")


def xcf_path(photo: Photograph) -> Path:
    """Where a photograph's GIMP file is saved."""
    return output_dir() / "gimp" / f"{photo.stem}.xcf"


def export_photo(database: Database, photo: Photograph, command: list[str]) -> Path:
    """Save a photograph's GIMP file and preview."""
    files = photo_files(photo, work_dir())
    layers = photo_layers(database, photo)
    if database.placements(photo.id):
        # Hidden: shown in GIMP to see the same place with the bollards out of the way.
        layers += photo_layers(
            database,
            photo,
            collapsed=True,
            groups=("Collapsed Bollard Shadows", "Collapsed Bollards"),
            visible=False,
            prefix="Collapsed ",
        )
    scene = load_scene(database, photo, files)
    measures = photo_measures(
        photo_camera(photo, scene),
        files,
        photo_model(database, photo),
        load_placements(database, photo),
        scene.clear_gap,
    )
    if measures:
        size = (photo.width, photo.height)
        layers.append(
            Layer(
                "Annotations", "Estimated Sizes", sizes_layer(size, measures), (0, 0), visible=False
            )
        )
    base = background(photo, files)
    # Under the bollards, which may stand in front of a post.
    layers[:0] = marker_layers(database, photo, base)
    if files.inpainted.exists():
        layers.insert(0, Layer("Signage Removal", "Inpainted Background", base, (0, 0)))
    destination = xcf_path(photo)
    export_xcf(open_upright(Path(photo.source_path)), layers, destination, command)
    preview = render_photo(database, photo)
    database.record_export(photo.id, destination, preview)
    return destination


@app.command
def xcf(photo: str | None = None) -> str:
    """Save layered GIMP files, with a preview of each.

    Parameters
    ----------
    photo
        File name or id of one photograph, whether or not it is approved. Defaults to every
        approved photograph.
    """
    command = gimp_command(get_settings().get("gimp"))
    with project_database() as database:
        if photo:
            chosen = [database.photograph(photo)]
        else:
            chosen = [p for p in database.photographs() if p.processing_status is Status.APPROVED]
        if not chosen:
            raise WalkingPathError("No photograph is approved yet. Name one to export it anyway.")
        for item in chosen:
            export_photo(database, item, command)
    return f"Exported {len(chosen)} GIMP files to {output_dir() / 'gimp'}"


def exported_files(photo: Photograph) -> dict[str, Path]:
    """Return the finished files a photograph has, for the map to link to."""
    files = {
        "Proposed view": preview_path(photo),
        "Bollards collapsed": preview_path(photo, collapsed=True),
        "GIMP file": xcf_path(photo),
    }
    return {name: path for name, path in files.items() if path.exists()}
