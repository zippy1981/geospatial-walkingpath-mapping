"""``walkpath bollards``: add removable bollards to the photographs."""

import shutil
from dataclasses import replace
from pathlib import Path

from cyclopts import App

from walkingpath_mapping.blender import render_bollards
from walkingpath_mapping.bollards import Light, configured_model, render_job
from walkingpath_mapping.camera import EYE_HEIGHT, Camera
from walkingpath_mapping.composition import (
    Layer,
    Placement,
    background,
    bollard_layers,
    default_scene,
    flatten,
    load_placements,
    load_scene,
    photo_camera,
    save_composition,
    save_preview,
    spaced_evenly,
)
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Database, Photograph
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.project import output_dir, project_database, work_dir
from walkingpath_mapping.signs import photo_files

app = App(name="bollards", help="Add removable bollards to the photographs.")

PREVIEW_CAMERA = Camera(900, 1200, 1500, EYE_HEIGHT, 0.3)
PREVIEW_FOOT = (450.0, 1050.0)


def render_cache() -> Path:
    """Directory of rendered bollards, which can always be rendered again."""
    return work_dir() / "renders"


@app.command
def preview() -> str:
    """Render the bollard by itself, to check the model and the Blender installation."""
    settings = get_settings()
    model = configured_model(settings.get("bollard"))
    job = render_job(model, PREVIEW_CAMERA, Light(), PREVIEW_FOOT)
    rendered = render_bollards([job], render_cache(), settings.get("blender"))[0]
    destination = output_dir() / "previews" / "bollard.png"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(rendered.files["body"], destination)
    return f"Rendered a {model.name} to {destination}"


def preview_path(photo: Photograph) -> Path:
    """Where a photograph's finished picture is saved."""
    return output_dir() / "previews" / f"{photo.stem}.jpg"


def photo_layers(database: Database, photo: Photograph) -> list[Layer]:
    """Render a photograph's saved bollards as layers."""
    settings = get_settings()
    files = photo_files(photo, work_dir())
    return bollard_layers(
        photo,
        files,
        load_scene(database, photo, files),
        load_placements(database, photo),
        configured_model(settings.get("bollard")),
        render_cache(),
        settings.get("blender"),
    )


def render_photo(database: Database, photo: Photograph) -> Path:
    """Draw a photograph's finished picture."""
    files = photo_files(photo, work_dir())
    destination = preview_path(photo)
    picture = flatten(background(photo, files), photo_layers(database, photo))
    save_preview(picture, destination)
    return destination


@app.command
def place(
    photo: str,
    positions: list[tuple[float, float]],
    *,
    count: int | None = None,
    horizon: float | None = None,
    eye_height: float | None = None,
    scale: float = 1.0,
) -> str:
    """Put bollards in a photograph, replacing the ones it has, and draw the result.

    Give each bollard's foot as two fractions of the photograph's width and height, from
    the top left: ``0.5 0.8`` is centered, near the bottom.

    Parameters
    ----------
    photo
        File name or id of the photograph.
    positions
        Position of each bollard's foot.
    count
        Place this many bollards, evenly spaced on the ground between two positions.
    horizon
        Height of the horizon as a fraction from the top. Estimated from the sign by default.
    eye_height
        How high the camera was held, in meters.
    scale
        Correction of the bollards' size, if the estimated perspective is off.
    """
    if any(not 0 <= value <= 1 for position in positions for value in position):
        raise WalkingPathError("Positions are fractions between 0 and 1.")
    if count is not None and (len(positions) != 2 or count < 2):
        raise WalkingPathError("--count needs exactly two positions and at least 2 bollards.")
    with project_database() as database:
        item = database.photograph(photo)
        files = photo_files(item, work_dir())
        if eye_height is None:
            scene = load_scene(database, item, files)
        else:
            scene = default_scene(item, files, eye_height)
        if horizon is not None:
            scene = replace(scene, horizon=horizon)
        placements = [Placement(x, y, scale) for x, y in positions]
        if count is not None:
            first, last = placements
            placements = spaced_evenly(photo_camera(item, scene), first, last, count)
        model = configured_model(get_settings().get("bollard"))
        save_composition(database, item, scene, placements, model)
        destination = render_photo(database, item)
    return f"Placed {len(placements)} bollards in {item.filename}; see {destination}"


@app.command
def render(photo: str | None = None) -> str:
    """Draw the finished pictures again from the saved positions.

    Parameters
    ----------
    photo
        File name or id of one photograph. Defaults to every photograph with bollards.
    """
    with project_database() as database:
        photographs = [database.photograph(photo)] if photo else database.photographs()
        chosen = [p for p in photographs if photo or database.placements(p.id)]
        for item in chosen:
            render_photo(database, item)
    return f"Rendered {len(chosen)} pictures in {output_dir() / 'previews'}"
