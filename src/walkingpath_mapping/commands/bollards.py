"""``walkpath bollards``: add bollards to the photographs."""

import shutil
from dataclasses import replace
from pathlib import Path

from cyclopts import App

from walkingpath_mapping.blender import render_bollards
from walkingpath_mapping.bollards import Light, configured_model, render_job
from walkingpath_mapping.camera import EYE_HEIGHT, Camera
from walkingpath_mapping.commands.markers import gets_bands, marker_layers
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
    photo_model,
    save_composition,
    save_preview,
    spaced_evenly,
)
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Database, Photograph
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import load_mask
from walkingpath_mapping.layout import suggest_row
from walkingpath_mapping.project import output_dir, project_database, work_dir
from walkingpath_mapping.signs import MaskType, PhotoFiles, photo_files
from walkingpath_mapping.surface import Surface, sign_foot

app = App(name="bollards", help="Add bollards to the photographs.")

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


def preview_path(photo: Photograph, *, collapsed: bool = False) -> Path:
    """Where a photograph's finished picture is saved; ``collapsed`` with every bollard down."""
    suffix = "-collapsed" if collapsed else ""
    return output_dir() / "previews" / f"{photo.stem}{suffix}.jpg"


def photo_layers(
    database: Database,
    photo: Photograph,
    *,
    collapsed: bool | None = None,
    groups: tuple[str, str] = ("Bollard Shadows", "Bollards"),
    visible: bool = True,
    prefix: str = "",
) -> list[Layer]:
    """Render a photograph's saved bollards as layers; see ``bollard_layers``."""
    settings = get_settings()
    files = photo_files(photo, work_dir())
    return bollard_layers(
        photo,
        files,
        load_scene(database, photo, files),
        load_placements(database, photo),
        photo_model(database, photo),
        render_cache(),
        settings.get("blender"),
        collapsed=collapsed,
        groups=groups,
        visible=visible,
        prefix=prefix,
    )


def render_photo(database: Database, photo: Photograph) -> Path:
    """Draw a photograph's finished picture, and the same with every bollard collapsed.

    Reflective bands on wooden posts and rails are drawn in both.
    """
    files = photo_files(photo, work_dir())
    destination = preview_path(photo)
    base = background(photo, files)
    markers = marker_layers(database, photo, base)
    save_preview(flatten(base, markers + photo_layers(database, photo)), destination)
    if database.placements(photo.id):
        lowered = flatten(base, markers + photo_layers(database, photo, collapsed=True))
        save_preview(lowered, preview_path(photo, collapsed=True))
    else:
        preview_path(photo, collapsed=True).unlink(missing_ok=True)
    return destination


def sign_position(files: PhotoFiles) -> tuple[float, float] | None:
    """Return where the sign's post meets the ground, if the sign was found."""
    face, post = files.mask(MaskType.FACE), files.mask(MaskType.POST)
    if not (face.exists() and post.exists()):
        return None
    return sign_foot(load_mask(face), load_mask(post))


def suggested_row(database: Database, photo: Photograph) -> list[Placement]:
    """Return a row of bollards across the paved ground nearest the sign."""
    files = photo_files(photo, work_dir())
    surfaces = files.surfaces()
    if surfaces is None:
        raise WalkingPathError(
            f"The road surface of {photo.filename} wasn't found yet. "
            "Run 'walkpath signs surface' first."
        )
    scene = load_scene(database, photo, files)
    label = Surface((database.surface(photo.id) or {}).get("label", Surface.UNKNOWN))
    return suggest_row(
        photo_camera(photo, scene),
        surfaces,
        label,
        sign_position(files),
        photo_model(database, photo),
        scene.clear_gap,
    )


@app.command
def suggest(photo: str) -> str:
    """Put a row of bollards across the paved ground nearest the sign, and draw the result.

    There are enough bollards that no gap is wider than the clear gap (48 inches unless
    ``bollard.clear_gap`` says otherwise). If the sign stands by gravel or packed earth,
    the row goes on the nearest paved ground.

    Parameters
    ----------
    photo
        File name or id of the photograph.
    """
    with project_database() as database:
        item = database.photograph(photo)
        placements = suggested_row(database, item)
        files = photo_files(item, work_dir())
        scene = load_scene(database, item, files)
        save_composition(database, item, scene, placements, photo_model(database, item))
        destination = render_photo(database, item)
    count = len(placements)
    return (
        f"Placed {count} bollard{'' if count == 1 else 's'} in {item.filename}; see {destination}"
    )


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
        save_composition(database, item, scene, placements, photo_model(database, item))
        destination = render_photo(database, item)
    count = len(placements)
    return (
        f"Placed {count} bollard{'' if count == 1 else 's'} in {item.filename}; see {destination}"
    )


@app.command
def render(photo: str | None = None) -> str:
    """Draw the finished pictures again from the saved positions.

    Parameters
    ----------
    photo
        File name or id of one photograph. Defaults to every photograph with bollards or
        reflective bands.
    """
    with project_database() as database:
        photographs = [database.photograph(photo)] if photo else database.photographs()
        chosen = [
            p for p in photographs if photo or database.placements(p.id) or gets_bands(database, p)
        ]
        for item in chosen:
            render_photo(database, item)
    return f"Rendered {len(chosen)} pictures in {output_dir() / 'previews'}"
