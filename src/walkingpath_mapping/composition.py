"""Combine a photograph with its bollards (see ADR 0020)."""

import itertools
import math
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
from PIL import ExifTags, Image, ImageDraw, ImageFont

from walkingpath_mapping.blender import RenderedBollard, render_bollards
from walkingpath_mapping.bollards import (
    CLEAR_GAP,
    BollardModel,
    Light,
    configured_gap,
    configured_model,
    render_job,
    row_count,
)
from walkingpath_mapping.camera import (
    EYE_HEIGHT,
    HORIZON,
    Camera,
    estimate_horizon,
    focal_length,
)
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Database, Photograph, Status
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import load_mask, open_upright
from walkingpath_mapping.signs import MaskType, PhotoFiles

LABEL = "Proposed visualization"
AVERAGE_REFLECTANCE = 0.18
CONTACT_DEPTH = 4


@dataclass(frozen=True)
class Placement:
    """Where a bollard stands: its foot, as fractions of the photograph's width and height."""

    x: float
    y: float
    scale: float = 1.0
    rotation: float = 0.0
    # Bollards with a higher number are in front. By default, lower in the photograph is nearer.
    z_order: int = 0
    collapsed: bool = False  # lowered, lifted out or folded down, as the model allows


@dataclass(frozen=True)
class Scene:
    """What all of a photograph's bollards share."""

    horizon: float = HORIZON
    eye_height: float = EYE_HEIGHT
    light: Light = field(default_factory=Light)
    contact_shadow: float = 0.9  # opacity
    cast_shadow: float = 0.35  # opacity
    clear_gap: float = CLEAR_GAP  # meters between bollards, at most


@dataclass(frozen=True)
class Layer:
    """A transparent image at a position in the photograph."""

    group: str
    name: str
    image: Image.Image
    offset: tuple[int, int]
    opacity: float = 1.0
    visible: bool = True


def scene_from_dict(values: dict[str, Any]) -> Scene:
    """Rebuild a scene saved with :func:`dataclasses.asdict`."""
    return Scene(**{**values, "light": Light(**values["light"])})


def photo_camera(photo: Photograph, scene: Scene) -> Camera:
    """Return the geometry of a photograph."""
    focal = focal_length(Path(photo.source_path), photo.width, photo.height)
    return Camera(photo.width, photo.height, focal, scene.eye_height, scene.horizon)


def matching_light(image: Image.Image) -> Light:
    """Return light about as strong as in the photograph.

    Assumes that the lower half of the picture is ground of average reflectance, the way a
    camera's light meter does.
    """
    ground = image.crop((0, image.height // 2, image.width, image.height)).resize((64, 64))
    encoded = np.asarray(ground.convert("RGB"), dtype=np.float64) / 255
    linear = np.where(encoded <= 0.04045, encoded / 12.92, ((encoded + 0.055) / 1.055) ** 2.4)
    brightness = float((linear @ (0.2126, 0.7152, 0.0722)).mean())
    sky = round(min(max(brightness / AVERAGE_REFLECTANCE, 0.15), 1.0), 3)
    return Light(sky=sky, sun=round(sky * 0.6, 3))


def default_scene(photo: Photograph, files: PhotoFiles, eye_height: float = EYE_HEIGHT) -> Scene:
    """Return a scene that matches the photograph's light and perspective.

    The horizon is estimated from the photograph's sign, if it has one.
    """
    light = matching_light(open_upright(Path(photo.source_path)))
    gap = configured_gap(get_settings().get("bollard"))
    face, post = files.mask(MaskType.FACE), files.mask(MaskType.POST)
    if not (face.exists() and post.exists()):
        return Scene(eye_height=eye_height, light=light, clear_gap=gap)
    focal = focal_length(Path(photo.source_path), photo.width, photo.height)
    horizon = estimate_horizon(load_mask(face), load_mask(post), focal, eye_height)
    return Scene(horizon=round(horizon, 4), eye_height=eye_height, light=light, clear_gap=gap)


def load_scene(database: Database, photo: Photograph, files: PhotoFiles) -> Scene:
    """Return the photograph's saved scene, or a default one."""
    saved = database.scene(photo.id)
    if not saved:
        return default_scene(photo, files)
    # Scenes saved before the gap could be set use the configured one.
    return scene_from_dict({"clear_gap": configured_gap(get_settings().get("bollard")), **saved})


def photo_model(database: Database, photo: Photograph) -> BollardModel:
    """Return the bollard model a photograph's bollards were placed as, or the configured one."""
    return configured_model(get_settings().get("bollard"), database.bollard_model(photo.id))


def load_placements(database: Database, photo: Photograph) -> list[Placement]:
    """Return the photograph's bollards from back to front."""
    placements = [Placement(**values) for values in database.placements(photo.id)]
    return sorted(placements, key=lambda p: (p.z_order, p.y))


def save_composition(
    database: Database,
    photo: Photograph,
    scene: Scene,
    placements: list[Placement],
    model: BollardModel,
) -> None:
    """Save a photograph's bollards. Changing them means it has to be reviewed again."""
    database.save_composition(photo.id, asdict(scene), [asdict(p) for p in placements], model.name)
    if photo.processing_status in (Status.APPROVED, Status.REJECTED):
        database.set_status(photo.id, Status.AWAITING_REVIEW)


def spaced_evenly(camera: Camera, first: Placement, last: Placement, count: int) -> list[Placement]:
    """Return a row of bollards the same distance apart on the ground."""
    if count < 2:
        return [first]
    ends = [camera.ground((p.x * camera.width, p.y * camera.height)) for p in (first, last)]
    if ends[0] is None or ends[1] is None:
        raise WalkingPathError("A bollard can't stand above the horizon.")
    (x0, y0), (x1, y1) = ends[0], ends[1]
    row = []
    for index in range(count):
        part = index / (count - 1)
        u, v = camera.project(x0 + (x1 - x0) * part, y0 + (y1 - y0) * part, 0)
        row.append(replace(first, x=u / camera.width, y=v / camera.height))
    return row


def spaced_by_gap(
    camera: Camera, first: Placement, last: Placement, model: BollardModel, gap: float
) -> list[Placement]:
    """Return a row from one bollard to another with no gap wider than ``gap``."""
    ends = [camera.ground((p.x * camera.width, p.y * camera.height)) for p in (first, last)]
    if ends[0] is None or ends[1] is None:
        raise WalkingPathError("A bollard can't stand above the horizon.")
    span = math.dist(ends[0], ends[1])
    count = row_count(span, gap, model.diameter * first.scale)
    return spaced_evenly(camera, first, last, count)


def gaps(camera: Camera, model: BollardModel, placements: list[Placement]) -> list[float]:
    """Return the clear space between neighbouring bollards, from left to right, in meters."""
    feet = [(camera.ground((p.x * camera.width, p.y * camera.height)), p.scale) for p in placements]
    standing = sorted(((f, s) for f, s in feet if f is not None), key=lambda item: item[0][0])
    return [
        math.dist(a, b) - model.diameter * (sa + sb) / 2
        for (a, sa), (b, sb) in itertools.pairwise(standing)
    ]


def _visible(image: Image.Image, offset: tuple[int, int], front: np.ndarray | None) -> Image.Image:
    """Hide the parts of a layer that are behind something in the photograph."""
    if front is None:
        return image
    left, top = offset
    pixels = np.array(image)
    pixels[..., 3][front[top : top + image.height, left : left + image.width]] = 0
    return Image.fromarray(pixels)


def _load(rendered: RenderedBollard, layer: str) -> tuple[Image.Image, tuple[int, int]]:
    left, top, right, bottom = rendered.regions[layer]
    size = (right - left, bottom - top)
    with Image.open(rendered.files[layer]) as image:
        result = image.convert("RGBA")
    if layer == "contact_shadow":
        # Physically right but too faint to see on grass and leaves, so deepen it.
        deeper = [round(255 * (1 - (1 - v / 255) ** CONTACT_DEPTH)) for v in range(256)]
        result.putalpha(result.getchannel("A").point(deeper))
    if result.size != size:  # Shadows are rendered smaller.
        result = result.resize(size, Image.Resampling.BICUBIC)
    return result, (left, top)


def bollard_layers(
    photo: Photograph,
    files: PhotoFiles,
    scene: Scene,
    placements: list[Placement],
    model: BollardModel,
    cache: Path,
    blender: str | None = None,
    *,
    collapsed: bool | None = None,
    groups: tuple[str, str] = ("Bollard Shadows", "Bollards"),
    visible: bool = True,
    prefix: str = "",
) -> list[Layer]:
    """Render the bollards and return their layers from bottom to top.

    ``collapsed`` shows every bollard collapsed, or every one installed, instead of each as
    it was placed. ``groups`` names the layer groups of the shadows and of the bollards,
    and ``prefix`` starts each layer's name (GIMP needs every name to be different).
    """
    camera = photo_camera(photo, scene)
    jobs = [
        render_job(
            model,
            camera,
            scene.light,
            (p.x * photo.width, p.y * photo.height),
            scale=p.scale,
            rotation=p.rotation,
            collapsed=p.collapsed if collapsed is None else collapsed,
        )
        for p in placements
    ]
    rendered = render_bollards(jobs, cache, blender)
    front = load_mask(files.foreground) if files.foreground.exists() else None
    layers = []
    for group, part, name, opacity in (
        (groups[0], "contact_shadow", "Contact Shadow", scene.contact_shadow),
        (groups[0], "cast_shadow", "Cast Shadow", scene.cast_shadow),
        (groups[1], "body", "Bollard", 1.0),
    ):
        for number, bollard in enumerate(rendered, start=1):
            image, offset = _load(bollard, part)
            image = _visible(image, offset, front)
            title = f"{prefix}{name} {number:02}"
            layers.append(Layer(group, title, image, offset, opacity, visible))
    return layers


def background(photo: Photograph, files: PhotoFiles) -> Image.Image:
    """Return the photograph without its signs, or the original if they weren't removed."""
    original = open_upright(Path(photo.source_path))
    if not files.inpainted.exists():
        return original
    with Image.open(files.inpainted) as image:
        result = image.convert("RGB")
    result.info = original.info
    return result


def flatten(base: Image.Image, layers: list[Layer]) -> Image.Image:
    """Return the finished picture, labelled as a proposal."""
    result = base.convert("RGBA")
    for layer in layers:
        if not layer.visible:
            continue
        image = layer.image
        if layer.opacity < 1:
            image = image.copy()
            alpha = image.getchannel("A").point([round(v * layer.opacity) for v in range(256)])
            image.putalpha(alpha)
        result.alpha_composite(image, layer.offset)
    size = max(12, round(min(result.size) * 0.022))
    draw = ImageDraw.Draw(result, "RGBA")
    font = ImageFont.load_default(size)
    left, top, right, bottom = draw.textbbox((0, 0), LABEL, font=font)
    pad = size // 2
    corner = (pad, result.height - (bottom - top) - 3 * pad)
    draw.rectangle(
        (*corner, corner[0] + right - left + 2 * pad, corner[1] + bottom - top + 2 * pad),
        fill=(0, 0, 0, 160),
    )
    draw.text((corner[0] + pad - left, corner[1] + pad - top), LABEL, font=font, fill="white")
    finished = result.convert("RGB")
    finished.info = base.info
    return finished


def save_preview(image: Image.Image, path: Path) -> None:
    """Save a finished picture as a JPEG whose metadata also says that it is a proposal."""
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif[ExifTags.Base.ImageDescription] = f"{LABEL}. Does not show existing conditions."
    exif[ExifTags.Base.Software] = "walkpath"
    image.save(path, quality=92, exif=exif, icc_profile=image.info.get("icc_profile"))
