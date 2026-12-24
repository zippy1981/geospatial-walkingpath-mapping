"""What the review app does to pictures and masks, apart from the page itself."""

import math
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from PIL import Image, ImageDraw

from walkingpath_mapping.bollards import FLUSH_LID, BollardKind, BollardModel, collapsed_extent
from walkingpath_mapping.camera import Camera
from walkingpath_mapping.composition import Placement
from walkingpath_mapping.database import Database, Photograph
from walkingpath_mapping.detection import load_detections
from walkingpath_mapping.images import Mask, load_mask, open_upright, save_mask
from walkingpath_mapping.signs import MaskType, PhotoFiles
from walkingpath_mapping.sizes import Measure, draw_measures
from walkingpath_mapping.surface import Surface

type Point = tuple[float, float]
type Shape = Literal["Line", "Rectangle"]

MASK_COLORS = {
    MaskType.FACE: (255, 60, 60),
    MaskType.POST: (60, 200, 255),
    MaskType.HARDWARE: (255, 230, 60),
}
FOREGROUND_COLOR = (90, 255, 90)
# Fainter, because they cover much of the picture.
SURFACE_COLORS = {Surface.PAVED: (70, 120, 255), Surface.UNPAVED: (255, 150, 40)}


def shrink(image: Image.Image, width: int) -> Image.Image:
    """Return a copy no wider than this."""
    if image.width <= width:
        return image.copy()
    return image.resize((width, round(image.height * width / image.width)))


def draw_on_mask(
    mask: Mask, shape: Shape, start: Point, end: Point, *, thickness: float, add: bool
) -> Mask:
    """Add a shape to a mask, or remove it. Positions and thickness are fractions of the image.

    A line without length is a dot.
    """
    height, width = mask.shape
    corners = [(round(x * width), round(y * height)) for x, y in (start, end)]
    canvas = mask.astype(np.uint8)
    if shape == "Rectangle":
        cv2.rectangle(canvas, corners[0], corners[1], int(add), -1)
    else:
        size = max(1, round(thickness * max(width, height)))
        cv2.line(canvas, corners[0], corners[1], int(add), size)
    return canvas.astype(np.bool_)


def read_mask(path: Path, photo: Photograph) -> Mask:
    """Return a mask, or an empty one if it doesn't exist yet."""
    if path.exists():
        return load_mask(path)
    return np.zeros((photo.height, photo.width), dtype=np.bool_)


def save_edited_mask(
    database: Database,
    photo: Photograph,
    files: PhotoFiles,
    kind: MaskType | Surface | None,
    mask: Mask,
) -> None:
    """Save a mask changed by hand; ``None`` is the foreground mask.

    Removing signs needs all of its masks, and placing bollards both surface masks, so
    missing ones are saved empty.
    """
    if kind is None:
        save_mask(mask, files.foreground)
        return
    if isinstance(kind, Surface):
        for ground in (Surface.PAVED, Surface.UNPAVED):
            if ground is not kind and not files.surface(ground).exists():
                save_mask(np.zeros_like(mask), files.surface(ground))
        save_mask(mask, files.surface(kind))
        database.record_mask(photo.id, kind.value, files.surface(kind), edited=True)
        return
    for other in MaskType:
        if other is not kind and not files.mask(other).exists():
            save_mask(np.zeros_like(mask), files.mask(other))
    save_mask(mask, files.mask(kind))
    database.record_mask(photo.id, kind.value, files.mask(kind), edited=True)


def mask_path(files: PhotoFiles, kind: MaskType | Surface | None) -> Path:
    """Return where a mask is saved; ``None`` is the foreground mask."""
    if kind is None:
        return files.foreground
    return files.surface(kind) if isinstance(kind, Surface) else files.mask(kind)


def _tint(
    pixels: np.ndarray, path: Path, size: tuple[int, int], color: tuple[int, ...], amount: float
) -> None:
    if path.exists():
        with Image.open(path) as mask_image:
            mask = np.asarray(mask_image.convert("L").resize(size)) > 100
        pixels[mask] = pixels[mask] * (1 - amount) + np.array(color, dtype=np.float32) * amount


def with_masks(image: Image.Image, files: PhotoFiles, *, surfaces: bool = True) -> Image.Image:
    """Tint the masked parts of a picture, which may be smaller than the photograph."""
    pixels = np.asarray(image.convert("RGB")).astype(np.float32)
    if surfaces:
        for kind, color in SURFACE_COLORS.items():
            _tint(pixels, files.surface(kind), image.size, color, 0.35)
    paths = [(files.mask(kind), color) for kind, color in MASK_COLORS.items()]
    for path, color in [*paths, (files.foreground, FOREGROUND_COLOR)]:
        _tint(pixels, path, image.size, color, 0.6)
    return Image.fromarray(pixels.astype(np.uint8))


def with_sizes(image: Image.Image, measures: list[Measure], photo_width: int) -> Image.Image:
    """Draw estimated sizes on a picture, which may be smaller than the photograph."""
    return draw_measures(image, measures, image.width / photo_width).convert("RGB")


def with_detections(image: Image.Image, files: PhotoFiles, scale: float) -> Image.Image:
    """Draw the boxes that sign detection found."""
    result = image.convert("RGB")
    draw = ImageDraw.Draw(result)
    if files.detections.exists():
        for found in load_detections(files.detections):
            left, top, right, bottom = (v * scale for v in found.box)
            color = "red" if found.is_sign else "cyan"
            draw.rectangle((left, top, right, bottom), outline=color, width=3)
            draw.text((left + 5, top + 3), f"{found.label} {found.score:.0%}", fill=color)
    return result


def with_outlines(
    image: Image.Image, camera: Camera, model: BollardModel, placements: list[Placement]
) -> Image.Image:
    """Draw the horizon and an outline of each bollard at once, without rendering them."""
    result = image.convert("RGB")
    draw = ImageDraw.Draw(result)
    scale = image.width / camera.width
    level = camera.horizon * result.height
    draw.line((0, level, result.width, level), fill="cyan", width=1)
    for number, placement in enumerate(placements, start=1):
        foot = camera.ground((placement.x * camera.width, placement.y * camera.height))
        if foot is None:
            continue
        radius = model.diameter / 2 * placement.scale
        turns = [2 * math.pi * i / 24 for i in range(24)]
        if placement.collapsed:
            across, away = collapsed_extent(model, placement.scale, placement.rotation)
            ends = [foot, (foot[0] + across, foot[1] + away)]
            top = 2 * radius if model.kind is BollardKind.FOLD_DOWN else FLUSH_LID
        else:
            ends, top = [foot], model.height * placement.scale
        rings = [
            [camera.project(x + radius * math.cos(a), y + radius * math.sin(a), z) for a in turns]
            for x, y in ends
            for z in (0, top)
        ]
        points = np.array([p for ring in rings for p in ring], dtype=np.float32) * scale
        outline = [(float(x), float(y)) for x, y in cv2.convexHull(points)[:, 0]]
        color = "silver" if placement.collapsed else "yellow"
        draw.polygon(outline, outline=color, width=2)
        draw.text((outline[0][0] + 6, outline[0][1] - 12), str(number), fill=color)
    return result


def original_picture(photo: Photograph, width: int) -> Image.Image:
    """Return the photograph, small enough to show."""
    return shrink(open_upright(Path(photo.source_path)), width)
