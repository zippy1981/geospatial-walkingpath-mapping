"""Estimated sizes of the road, the sign and the bollards, drawn over a picture.

Everything is measured with the photograph's estimated perspective (``camera.py``), so it
is only as good as that. The horizon is itself estimated from a sign assumed to be 24 inches
high, so the sign's height mostly shows whether that perspective was kept.
"""

import itertools
import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from walkingpath_mapping.bollards import INCH, NARROWEST_GAP, BollardModel
from walkingpath_mapping.camera import Camera
from walkingpath_mapping.composition import Placement
from walkingpath_mapping.images import Mask, load_mask
from walkingpath_mapping.layout import run_at, solid
from walkingpath_mapping.signs import MaskType, PhotoFiles
from walkingpath_mapping.surface import Surfaces, sign_foot

type Pixel = tuple[float, float]

GOOD = (90, 230, 90)
BAD = (255, 70, 70)
NOTE = (255, 255, 255)
# Gaps are only flagged when off by more than this.
TOLERANCE = 0.5 * INCH


@dataclass(frozen=True)
class Measure:
    """A labelled line between two image positions, in pixels of the photograph."""

    start: Pixel
    end: Pixel
    text: str
    color: tuple[int, int, int] = NOTE


def length(meters: float) -> str:
    """Write a length in inches, or in feet and inches from 8 feet."""
    inches = meters / INCH
    if inches < 96:
        whole = abs(inches - round(inches)) < 0.05
        return f"{round(inches)} in" if whole else f"{inches:.1f} in"
    feet, rest = divmod(round(inches), 12)
    return f"{feet} ft {rest} in"


def _largest(mask: Mask) -> tuple[int, int, int, int] | None:
    """Return the left, top, right and bottom of the mask's largest part."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    if count < 2:
        return None
    left, top, width, height = (int(v) for v in stats[1 + int(np.argmax(stats[1:, 4]))][:4])
    return left, top, left + width, top + height


def _height_at(camera: Camera, ground: Pixel, row: float) -> float:
    """Return how high above a place on the ground an image row is, in meters."""
    low, high = 0.0, 30.0
    for _ in range(40):
        middle = (low + high) / 2
        if camera.project(*ground, middle)[1] > row:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _across(camera: Camera, ground: Pixel, height: float, pixels: float) -> float:
    """Return how wide a number of pixels is, at a height above a place on the ground."""
    sine, cosine = math.sin(camera.pitch), math.cos(camera.pitch)
    depth = ground[1] * cosine - (height - camera.eye_height) * sine
    return pixels * depth / camera.focal_length


def sign_measures(camera: Camera, face: Mask, post: Mask) -> list[Measure]:
    """Measure the sign's face and how high it stands on its post."""
    box = _largest(face)
    if box is None:
        return []
    left, top, right, bottom = box
    post_box = _largest(post)
    foot_row = post_box[3] if post_box else bottom
    foot = camera.ground(((left + right) / 2, foot_row))
    if foot is None:
        return []
    lower, upper = _height_at(camera, foot, bottom), _height_at(camera, foot, top)
    width = _across(camera, foot, (lower + upper) / 2, right - left)
    side = right + max(6, (right - left) // 10)
    measures = [
        Measure((left, top), (right, top), f"Sign ≈ {length(width)} wide"),
        Measure((side, top), (side, bottom), f"≈ {length(upper - lower)} high"),
    ]
    if post_box:
        measures.append(Measure((side, bottom), (side, foot_row), f"Bottom ≈ {length(lower)} up"))
    return measures


def road_measure(camera: Camera, surfaces: Surfaces, foot: Pixel | None) -> list[Measure]:
    """Measure the road across, level with the sign's foot (or near the bottom)."""
    x, y = foot if foot is not None else (camera.width / 2, camera.height * 0.9)
    row = int(min(max(y, camera.horizon * camera.height + 2), camera.height - 1))
    stretch = run_at(solid(surfaces.road), row, int(x))
    if stretch is None:
        return []
    ends = [camera.ground((edge, row + 0.5)) for edge in (stretch[0], stretch[1] + 1)]
    if ends[0] is None or ends[1] is None:
        return []
    text = f"Road ≈ {length(math.dist(ends[0], ends[1]))}"
    return [Measure((stretch[0], row), (stretch[1] + 1, row), text)]


def bollard_measures(
    camera: Camera, model: BollardModel, placements: list[Placement], gap: float
) -> list[Measure]:
    """Measure each bollard, and the gaps between neighbours: red if a gap is wrong.

    A gap is wrong if a side-by-side could get through (wider than ``gap``) or a
    wheelchair couldn't (narrower than 36 inches).
    """
    standing = []
    for placement in placements:
        foot = camera.ground((placement.x * camera.width, placement.y * camera.height))
        if foot is not None:
            standing.append((foot, placement))
    standing.sort(key=lambda item: item[0][0])
    measures = []
    for foot, placement in standing:
        if placement.collapsed:
            continue
        top = camera.project(*foot, model.height * placement.scale)
        bottom = camera.project(*foot, 0)
        measures.append(Measure(bottom, top, length(model.height * placement.scale)))
    if standing:
        foot, placement = standing[0]
        diameter = model.diameter * placement.scale
        left = camera.project(foot[0] - diameter / 2, foot[1], model.height * placement.scale)
        right = camera.project(foot[0] + diameter / 2, foot[1], model.height * placement.scale)
        measures.append(Measure(left, right, f"⌀ {length(diameter)}"))
    for (a, pa), (b, pb) in itertools.pairwise(standing):
        distance = math.dist(a, b)
        if distance == 0:
            continue
        ra, rb = model.diameter * pa.scale / 2, model.diameter * pb.scale / 2
        clear = distance - ra - rb
        ux, uy = (b[0] - a[0]) / distance, (b[1] - a[1]) / distance
        start = camera.project(a[0] + ux * ra, a[1] + uy * ra, 0)
        end = camera.project(b[0] - ux * rb, b[1] - uy * rb, 0)
        wrong = clear > gap + TOLERANCE or clear < NARROWEST_GAP - TOLERANCE
        measures.append(Measure(start, end, length(clear), BAD if wrong else GOOD))
    return measures


def draw_measures(image: Image.Image, measures: list[Measure], scale: float) -> Image.Image:
    """Draw the measures on a picture that is ``scale`` times the photograph's size."""
    result = image.convert("RGBA")
    overlay = Image.new("RGBA", result.size)
    draw = ImageDraw.Draw(overlay)
    size = max(11, round(min(result.size) * 0.022))
    font = ImageFont.load_default(size)
    line = max(2, size // 6)
    for measure in measures:
        start = (measure.start[0] * scale, measure.start[1] * scale)
        end = (measure.end[0] * scale, measure.end[1] * scale)
        draw.line((start, end), fill=(*measure.color, 255), width=line)
        length_ = math.dist(start, end) or 1
        nx, ny = -(end[1] - start[1]) / length_, (end[0] - start[0]) / length_
        tick = size * 0.4
        for x, y in (start, end):
            draw.line(
                (x - nx * tick, y - ny * tick, x + nx * tick, y + ny * tick),
                fill=(*measure.color, 255),
                width=line,
            )
        middle = ((start[0] + end[0]) / 2 + size * 0.3, (start[1] + end[1]) / 2 - size * 1.4)
        box = draw.textbbox(middle, measure.text, font=font)
        pad = size // 4
        draw.rectangle(
            (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad), fill=(0, 0, 0, 170)
        )
        draw.text(middle, measure.text, font=font, fill=(*measure.color, 255))
    result.alpha_composite(overlay)
    return result


def sizes_layer(size: tuple[int, int], measures: list[Measure]) -> Image.Image:
    """Return the measures alone, on a transparent image the photograph's size."""
    return draw_measures(Image.new("RGBA", size), measures, 1.0)


def photo_measures(
    camera: Camera,
    files: PhotoFiles,
    model: BollardModel,
    placements: list[Placement],
    gap: float,
) -> list[Measure]:
    """Return every measure that the photograph's masks and bollards allow."""
    measures = []
    paths = [files.mask(MaskType.FACE), files.mask(MaskType.POST)]
    face, post = (load_mask(p) for p in paths) if all(p.exists() for p in paths) else (None, None)
    foot = sign_foot(face, post) if face is not None and post is not None else None
    surfaces = files.surfaces()
    if surfaces is not None:
        measures += road_measure(camera, surfaces, foot)
    if face is not None and post is not None:
        measures += sign_measures(camera, face, post)
    return measures + bollard_measures(camera, model, placements, gap)
