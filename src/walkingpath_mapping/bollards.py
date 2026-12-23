"""The bollard product and how each one is rendered (see ADR 0019)."""

import math
from dataclasses import asdict, dataclass, replace
from typing import Any

from walkingpath_mapping.camera import Camera
from walkingpath_mapping.errors import WalkingPathError

INCH = 0.0254

# Left, top, right, bottom in pixels.
type Region = tuple[int, int, int, int]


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


# Diameter, height, color and separate lid are from the manufacturer's specification. It gives
# no lid thickness or edge radius, so those two are estimates.
TRAFFICGUARD_RP3504 = BollardModel(
    name="TrafficGuard RP3504",
    diameter=4.5 * INCH,
    height=36 * INCH,
    color=(0.905, 0.397, 0.0),  # RAL 1028, about #F4A900
    lid_thickness=0.5 * INCH,
    edge_radius=0.125 * INCH,
)


def configured_model(overrides: dict[str, Any] | None) -> BollardModel:
    """Return the standard bollard with any changes from the ``bollard`` settings."""
    try:
        model = replace(TRAFFICGUARD_RP3504, **(overrides or {}))
        red, green, blue = (float(c) for c in model.color)
        model = replace(model, color=(red, green, blue))
    except (TypeError, ValueError) as exc:
        raise WalkingPathError(f"The bollard settings are not valid: {exc}") from exc
    if min(model.diameter, model.height) <= 0:
        raise WalkingPathError("The bollard's diameter and height must be more than 0.")
    return model


@dataclass(frozen=True)
class Light:
    """Lighting of a scene. The defaults suit an overcast day."""

    sky: float = 0.8
    sun: float = 0.3
    sun_elevation: float = 35.0  # degrees above the horizon
    sun_direction: float = 120.0  # degrees around the scene; 0 shines away from the camera
    sun_softness: float = 20.0  # apparent size in degrees; larger blurs the cast shadow


def _region(points: list[tuple[float, float]], camera: Camera, margin: float) -> Region | None:
    """Return the part of the image that contains the points, or None if none of it does."""
    left = max(0, math.floor(min(p[0] for p in points) - margin))
    top = max(0, math.floor(min(p[1] for p in points) - margin))
    right = min(camera.width, math.ceil(max(p[0] for p in points) + margin))
    bottom = min(camera.height, math.ceil(max(p[1] for p in points) + margin))
    return (left, top, right, bottom) if right - left > 1 and bottom - top > 1 else None


def render_job(
    model: BollardModel,
    camera: Camera,
    light: Light,
    foot: tuple[float, float],
    *,
    scale: float = 1.0,
    rotation: float = 0.0,
) -> dict[str, Any]:
    """Describe the rendering of a bollard whose foot is at an image position.

    The result holds everything that affects the rendering, so it also identifies it.
    """
    position = camera.ground(foot)
    if position is None:
        raise WalkingPathError("A bollard can't stand above the horizon.")
    x, y = position
    radius, height = model.diameter / 2 * scale, model.height * scale
    if y - radius < 0.3:
        raise WalkingPathError("A bollard can't stand this close to the camera.")
    corners = [(x + i * radius, y + j * radius) for i in (-1, 1) for j in (-1, 1)]
    body = _region([camera.project(*c, z) for c in corners for z in (0, height)], camera, 4)
    # Far enough for the soft shadow around the foot and for the sun's shadow.
    reach = min(height / math.tan(math.radians(max(light.sun_elevation, 15))), 3.0)
    around = 0.6 * scale
    turn = math.radians(light.sun_direction)
    tip = (x - reach * math.sin(turn), y + reach * math.cos(turn))
    spots = [
        (cx + i * around, max(cy + j * around, 0.2))
        for cx, cy in ((x, y), tip)
        for i in (-1, 1)
        for j in (-1, 1)
    ]
    shadow = _region([camera.project(*s, 0) for s in spots], camera, 4)
    if body is None or shadow is None:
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
        "regions": {"body": body, "shadow": shadow},
    }
