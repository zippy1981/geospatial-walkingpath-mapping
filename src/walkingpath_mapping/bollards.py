"""The bollard products and how each one is rendered (see ADR 0019 and 0024)."""

import math
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from typing import Any

from walkingpath_mapping.camera import Camera
from walkingpath_mapping.errors import WalkingPathError

INCH = 0.0254

# Left, top, right, bottom in pixels.
type Region = tuple[int, int, int, int]


class BollardKind(StrEnum):
    """How a bollard is put out of the way, which decides how it looks collapsed."""

    RETRACTABLE = "retractable"  # sinks into the ground, closing flush
    REMOVABLE = "removable"  # lifts out, leaving a flush lid
    FOLD_DOWN = "fold-down"  # folds flat on a hinge at its base


@dataclass(frozen=True)
class BollardModel:
    """A bollard's visible dimensions, in meters."""

    name: str
    diameter: float
    height: float
    # Linear RGB, as Blender uses.
    color: tuple[float, float, float]
    lid_thickness: float
    edge_radius: float
    kind: BollardKind = BollardKind.REMOVABLE


SAFETY_YELLOW = (0.905, 0.397, 0.0)  # RAL 1028, about #F4A900

# Diameter, height, color and separate lid are from the manufacturer's specification. It gives
# no lid thickness or edge radius, so those two are estimates.
TRAFFICGUARD_RP3504 = BollardModel(
    name="TrafficGuard RP3504",
    diameter=4.5 * INCH,
    height=36 * INCH,
    color=SAFETY_YELLOW,
    lid_thickness=0.5 * INCH,
    edge_radius=0.125 * INCH,
)
# Key-locked, and closes flush with the ground when lowered. Diameter and height are from the
# seller's listing, which gives no color, top or edge details; those are estimates.
SOURCE4_4536RT = BollardModel(
    name="Source 4 4536RT",
    diameter=4.5 * INCH,
    height=35.5 * INCH,
    color=SAFETY_YELLOW,
    lid_thickness=0.5 * INCH,
    edge_radius=0.125 * INCH,
    kind=BollardKind.RETRACTABLE,
)
# Chosen with the ``model`` setting, by these short names.
CATALOGUE = {"4536RT": SOURCE4_4536RT, "RP3504": TRAFFICGUARD_RP3504}
DEFAULT_MODEL = "4536RT"

# The space between bollards: too narrow for a side-by-side (about 50 in wide) or a car,
# wide enough for bicycles, trailers and wheelchairs. The ADA asks for at least 36 in.
CLEAR_GAP = 48 * INCH
NARROWEST_GAP = 36 * INCH
# Settings in the ``bollard`` table that aren't part of the model.
_OTHER_SETTINGS = ("model", "clear_gap")


def catalogue_model(name: str) -> BollardModel | None:
    """Return a model by its short or full name, or None if there is none by that name."""
    return CATALOGUE.get(name) or next((m for m in CATALOGUE.values() if m.name == name), None)


def configured_model(settings: dict[str, Any] | None, name: str | None = None) -> BollardModel:
    """Return the bollard chosen with the ``bollard`` settings, with their changes applied.

    ``name`` picks another catalogue model; the changes are then only applied if it is
    the configured one, so a picture keeps the model it was made with.
    """
    values = {k.lower(): v for k, v in dict(settings or {}).items()}
    chosen = str(values.get("model", DEFAULT_MODEL))
    base = catalogue_model(chosen)
    if base is None:
        names = ", ".join(CATALOGUE)
        raise WalkingPathError(f"There is no bollard model {chosen!r}. Choose one of: {names}")
    if name is not None and name not in (chosen, base.name):
        other = catalogue_model(name)
        if other is not None:
            return other
    overrides = {k: v for k, v in values.items() if k not in _OTHER_SETTINGS}
    try:
        model = replace(base, **overrides)
        red, green, blue = (float(c) for c in model.color)
        model = replace(model, color=(red, green, blue), kind=BollardKind(model.kind))
    except (TypeError, ValueError) as exc:
        raise WalkingPathError(f"The bollard settings are not valid: {exc}") from exc
    if min(model.diameter, model.height) <= 0:
        raise WalkingPathError("The bollard's diameter and height must be more than 0.")
    return model


def configured_gap(settings: dict[str, Any] | None) -> float:
    """Return the ``bollard.clear_gap`` setting, in meters."""
    values = {k.lower(): v for k, v in dict(settings or {}).items()}
    try:
        gap = float(values.get("clear_gap", CLEAR_GAP))
    except (TypeError, ValueError) as exc:
        raise WalkingPathError(f"bollard.clear_gap must be a length in meters: {exc}") from exc
    if gap <= 0:
        raise WalkingPathError("bollard.clear_gap must be more than 0.")
    return gap


def row_count(span: float, gap: float, diameter: float) -> int:
    """Return how many bollards a row needs so that no gap is wider than ``gap``.

    ``span`` is the distance between the centers of the outermost two.
    """
    return max(2, math.ceil(span / (gap + diameter) - 1e-9) + 1)


@dataclass(frozen=True)
class Light:
    """Lighting of a scene. The defaults suit an overcast day."""

    sky: float = 0.8
    sun: float = 0.3
    sun_elevation: float = 35.0  # degrees above the horizon
    sun_direction: float = 60.0  # degrees around the scene; 0 shines away from the camera
    sun_softness: float = 20.0  # apparent size in degrees; larger blurs the cast shadow


def _region(points: list[tuple[float, float]], camera: Camera, margin: float) -> Region | None:
    """Return the part of the image that contains the points, or None if none of it does."""
    left = max(0, math.floor(min(p[0] for p in points) - margin))
    top = max(0, math.floor(min(p[1] for p in points) - margin))
    right = min(camera.width, math.ceil(max(p[0] for p in points) + margin))
    bottom = min(camera.height, math.ceil(max(p[1] for p in points) + margin))
    return (left, top, right, bottom) if right - left > 1 and bottom - top > 1 else None


def _square(camera: Camera, x: float, y: float, half: float) -> list[tuple[float, float]]:
    """Return where the corners of a square on the ground appear."""
    return [camera.project(x + i, max(y + j, 0.2), 0) for i in (-half, half) for j in (-half, half)]


# How thick a flush lid shows above the ground.
FLUSH_LID = 0.004


def collapsed_extent(model: BollardModel, scale: float, rotation: float) -> tuple[float, float]:
    """Return how far a collapsed bollard reaches from its foot, across and away (meters).

    A fold-down bollard lies along its rotation; 0 points away from the camera.
    """
    if model.kind is not BollardKind.FOLD_DOWN:
        return 0.0, 0.0
    turn = math.radians(rotation)
    return -model.height * scale * math.sin(turn), model.height * scale * math.cos(turn)


def render_job(
    model: BollardModel,
    camera: Camera,
    light: Light,
    foot: tuple[float, float],
    *,
    scale: float = 1.0,
    rotation: float = 0.0,
    collapsed: bool = False,
) -> dict[str, Any]:
    """Describe the rendering of a bollard whose foot is at an image position.

    A collapsed bollard is lowered, lifted out or folded down, as its kind allows. The
    result holds everything that affects the rendering, so it also identifies it.
    """
    position = camera.ground(foot)
    if position is None:
        raise WalkingPathError("A bollard can't stand above the horizon.")
    x, y = position
    radius, height = model.diameter / 2 * scale, model.height * scale
    if y - radius < 0.3:
        raise WalkingPathError("A bollard can't stand this close to the camera.")
    ends = [(x, y)]
    if collapsed:
        across, away = collapsed_extent(model, scale, rotation)
        ends.append((x + across, y + away))
        height = 2 * radius if model.kind is BollardKind.FOLD_DOWN else FLUSH_LID
    corners = [
        (ex + i * radius, ey + j * radius) for ex, ey in ends for i in (-1, 1) for j in (-1, 1)
    ]
    corners = [(cx, max(cy, 0.2)) for cx, cy in corners]
    body = _region([camera.project(*c, z) for c in corners for z in (0, height)], camera, 4)
    reach = min(height / math.tan(math.radians(max(light.sun_elevation, 15))), 3.0)
    turn = math.radians(light.sun_direction)
    tips = [(ex - reach * math.sin(turn), ey + reach * math.cos(turn)) for ex, ey in ends]
    # Around the foot for the soft shadow, and on to the shadow of the top for the sun's.
    contact = _region(
        [p for ex, ey in ends for p in _square(camera, ex, ey, 0.5 * scale)], camera, 4
    )
    blur = 0.25 * scale
    cast = _region(
        [p for ex, ey in [*ends, *tips] for p in _square(camera, ex, ey, blur)], camera, 4
    )
    if body is None or contact is None or cast is None:
        raise WalkingPathError("The bollard is outside the photograph.")
    return {
        "model": asdict(model),
        "camera": {
            "focal_length": camera.focal_length,
            "height": camera.eye_height,
            "pitch": camera.pitch,
        },
        "image": {"width": camera.width, "height": camera.height},
        "light": asdict(light),
        "position": [x, y],
        "scale": scale,
        "rotation": rotation,
        "collapsed": collapsed,
        "regions": {"body": body, "contact_shadow": contact, "cast_shadow": cast},
    }
