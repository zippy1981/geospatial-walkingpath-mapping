"""Find wooden posts and rails by the path, and add reflective bands where they lack them.

Pressure-treated posts and post-and-rail barriers are hard to see at night. Each one
without a reflective marker gets two 3-inch bands of reflective tape near its top, or, for
a rail, a band near each end (ADR 0025).

Grounding DINO finds the wood and scores each area for every word of the prompt, so a
metal sign post or a tree trunk is named as one and not taken for a wooden post. SAM 2
outlines each part. Only upright posts and rails across the path count: edging timbers
lying on the ground do not.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageColor

from walkingpath_mapping.bollards import INCH
from walkingpath_mapping.detection import Box, Detection, SignModels
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import Mask

# Naming metal poles, tree trunks and signs keeps them from being taken for wood.
WOOD_WORDS = (
    "wooden post",
    "wooden rail",
    "metal pole",
    "tree trunk",
    "reflective tape",
    "road sign",
)
WOOD_THRESHOLD = 0.3
# Boxes that share more than this much of the smaller one are the same thing.
SAME_THING = 0.6
# A post shorter than this share of the photograph's height is too far away to matter.
SMALLEST_POST = 0.08
# A post counts if its foot is within this many of its own widths of the road.
NEAR_ROAD = 6
# Rails are band-marked this far in from each end, and at most this far apart.
RAIL_END = 6 * INCH
RAIL_SPACING = 48 * INCH
# How much of a post, from the top, to look in for a marker it already has.
MARKER_SEARCH = 0.4


class WoodKind(StrEnum):
    POST = "post"
    RAIL = "rail"


@dataclass(frozen=True)
class WoodenPart:
    """A wooden post or rail, and whether it already has a reflective marker."""

    kind: WoodKind
    box: Box
    score: float
    marked: bool


@dataclass(frozen=True)
class Bands:
    """The reflective tape added to wood without a marker. Lengths are in meters."""

    color: tuple[int, int, int] = (0xF4, 0xA9, 0x00)  # safety yellow, like the bollards
    width: float = 3 * INCH
    gap: float = 3 * INCH
    margin: float = 2 * INCH  # from the top of the post to the first band
    count: int = 2
    # The bands are sized from how wide the wood looks, taking a post to be this wide
    # (round treated posts are mostly 6 to 8 inches) and a rail as thick.
    post_width: float = 7.5 * INCH


def configured_bands(settings: dict[str, Any] | None) -> Bands:
    """Return the ``markers`` settings: ``color`` (such as "#F4A900"), ``width``, ``gap``,
    ``margin``, ``post_width`` (in meters) and ``count``."""
    values = {k.lower(): v for k, v in dict(settings or {}).items()}
    bands = Bands()
    try:
        color = ImageColor.getrgb(str(values["color"])) if "color" in values else bands.color
        result = Bands(
            (color[0], color[1], color[2]),
            float(values.get("width", bands.width)),
            float(values.get("gap", bands.gap)),
            float(values.get("margin", bands.margin)),
            int(values.get("count", bands.count)),
            float(values.get("post_width", bands.post_width)),
        )
    except (TypeError, ValueError) as exc:
        raise WalkingPathError(f"Check the [markers] settings: {exc}") from exc
    if min(result.width, result.count, result.post_width) <= 0:
        raise WalkingPathError("[markers] width, count and post_width must be more than 0.")
    if min(result.gap, result.margin) < 0:
        raise WalkingPathError("[markers] gap and margin can't be less than 0.")
    return result


@dataclass(frozen=True)
class Axis:
    """The long axis of a part's outline, in pixels."""

    start: tuple[float, float]  # the top of a post, the left end of a rail
    direction: tuple[float, float]  # unit vector from the start along the part
    length: float
    thickness: float

    def along(self, rows: np.ndarray, columns: np.ndarray) -> np.ndarray:
        """Return how far each pixel is from the start, along the axis."""
        result: np.ndarray = (columns - self.start[0]) * self.direction[0] + (
            rows - self.start[1]
        ) * self.direction[1]
        return result

    @property
    def end(self) -> tuple[float, float]:
        return (
            self.start[0] + self.direction[0] * self.length,
            self.start[1] + self.direction[1] * self.length,
        )


def axis(mask: Mask, kind: WoodKind) -> Axis | None:
    """Return the long axis of an outline: posts run downward, rails rightward."""
    rows, columns = np.nonzero(mask)
    if len(rows) < 10:
        return None
    points = np.stack([columns, rows], axis=1).astype(np.float64)
    center = points.mean(axis=0)
    _, vectors = np.linalg.eigh(np.cov((points - center).T))
    direction = vectors[:, 1]
    if (kind is WoodKind.POST and direction[1] < 0) or (kind is WoodKind.RAIL and direction[0] < 0):
        direction = -direction
    along = (points - center) @ direction
    across = (points - center) @ np.array([-direction[1], direction[0]])
    low, high = np.percentile(along, [0.5, 99.5])
    thickness = float(np.percentile(across, 95) - np.percentile(across, 5))
    start = center + direction * low
    return Axis(
        (float(start[0]), float(start[1])),
        (float(direction[0]), float(direction[1])),
        float(high - low),
        max(thickness, 1.0),
    )


def largest(mask: Mask) -> Mask:
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    if count < 2:
        return mask
    result: Mask = labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return result


def _shared(a: Box, b: Box) -> float:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return width * height / smaller if smaller > 0 else 0.0


def distinct(found: Iterable[Detection]) -> list[Detection]:
    """Keep the best-scoring box of each thing; signs and tape don't hide wood."""
    kept: list[Detection] = []
    for detection in sorted(found, key=lambda d: d.score, reverse=True):
        if detection.label in ("road sign", "reflective tape"):
            continue
        if all(_shared(detection.box, other.box) <= SAME_THING for other in kept):
            kept.append(detection)
    return kept


def _luminance(pixels: np.ndarray) -> np.ndarray:
    return np.asarray(pixels[..., :3], dtype=np.float64) @ (0.299, 0.587, 0.114)


def has_marker(image: np.ndarray, mask: Mask, kind: WoodKind) -> bool:
    """Whether the part already has a band of bright or yellow tape across it.

    Looks in the top of a post, or along a whole rail, for a stretch at least a quarter of
    the part's width long where most of the part is much brighter than the wood, or yellow.
    """
    part = axis(mask, kind)
    if part is None:
        return False
    rows, columns = np.nonzero(mask)
    along = part.along(rows, columns)
    pixels = image[rows, columns]
    light = _luminance(pixels)
    hsv = cv2.cvtColor(pixels.reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_RGB2HSV)[:, 0]
    reach = part.length * (MARKER_SEARCH if kind is WoodKind.POST else 1.0)
    wood = light[along > reach] if kind is WoodKind.POST and (along > reach).any() else light
    bright = (light > max(1.5 * float(np.median(wood)), 140)) | (
        (hsv[:, 0] >= 18) & (hsv[:, 0] <= 38) & (hsv[:, 1] > 115) & (hsv[:, 2] > 140)
    )
    step = max(1.0, part.thickness / 10)
    bins = np.floor(along / step).astype(int)
    inside = (along >= 0) & (along <= reach)
    totals = np.bincount(bins[inside], minlength=1)
    hits = np.bincount(bins[inside], weights=bright[inside].astype(float), minlength=1)
    banded = (totals > 0) & (hits >= 0.5 * np.maximum(totals, 1))
    needed = max(1, int(np.ceil(part.thickness / 4 / step)))
    run = 0
    for value in banded:
        run = run + 1 if value else 0
        if run >= needed:
            return True
    return False


def find_wood(
    image: Image.Image, models: SignModels, *, signs: Mask, road: Mask | None
) -> list[tuple[WoodenPart, Mask]]:
    """Return the wooden posts and rails by the path, each with its outline.

    ``signs`` covers the sign and its post, which are never wood. Without a ``road`` mask,
    posts anywhere count.
    """
    found = models.detect_words(image, WOOD_WORDS, WOOD_THRESHOLD)
    wood = [d for d in distinct(found) if d.label in ("wooden post", "wooden rail")]
    if not wood:
        return []
    tape = [d for d in found if d.label == "reflective tape"]
    pixels = np.asarray(image.convert("RGB"))
    near_sign = cv2.dilate(signs.astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)
    outlines = models.segment(image, [d.box for d in wood])
    posts: list[tuple[WoodenPart, Mask]] = []
    rails: list[tuple[Detection, Mask, Axis]] = []
    for detection, outline in zip(wood, outlines, strict=True):
        mask = largest(outline)
        if not mask.any() or (mask & near_sign).sum() > 0.3 * mask.sum():
            continue
        kind = WoodKind.POST if detection.label == "wooden post" else WoodKind.RAIL
        part = axis(mask, kind)
        if part is None:
            continue
        if kind is WoodKind.RAIL:
            if part.length >= 4 * part.thickness:
                rails.append((detection, mask, part))
            continue
        if part.length < 2 * part.thickness or part.length < SMALLEST_POST * image.height:
            continue
        if road is not None and road.any() and not _near(road, part, image.size):
            continue
        marked = has_marker(pixels, mask, kind) or _taped(tape, detection.box, top_only=True)
        posts.append((WoodenPart(kind, _box(mask), detection.score, marked), mask))
    found_rails = []
    for detection, mask, part in rails:
        reach = part.thickness
        touches = any(_shared(_grown(post.box, reach), detection.box) > 0 for post, _ in posts)
        if touches:
            marked = has_marker(pixels, mask, WoodKind.RAIL) or _taped(tape, detection.box)
            found_rails.append(
                (WoodenPart(WoodKind.RAIL, _box(mask), detection.score, marked), mask)
            )
    every = posts + found_rails
    return sorted(every, key=lambda item: (item[0].box[0], item[0].box[1]))


def _near(road: Mask, part: Axis, size: tuple[int, int]) -> bool:
    foot_x, foot_y = (round(v) for v in part.end)
    reach = max(1, round(NEAR_ROAD * part.thickness))
    top, bottom = max(0, foot_y - reach), min(size[1], foot_y + reach + 1)
    left, right = max(0, foot_x - reach), min(size[0], foot_x + reach + 1)
    return bool(road[top:bottom, left:right].any())


def _grown(box: Box, by: float) -> Box:
    return (box[0] - by, box[1] - by, box[2] + by, box[3] + by)


def _taped(tape: list[Detection], box: Box, *, top_only: bool = False) -> bool:
    bottom = (box[1] + box[3]) / 2 if top_only else box[3]
    for detection in tape:
        x = (detection.box[0] + detection.box[2]) / 2
        y = (detection.box[1] + detection.box[3]) / 2
        if box[0] <= x <= box[2] and box[1] <= y <= bottom:
            return True
    return False


def _box(mask: Mask) -> Box:
    rows, columns = np.nonzero(mask)
    return (
        float(columns.min()),
        float(rows.min()),
        float(columns.max() + 1),
        float(rows.max() + 1),
    )


def band_spans(part: Axis, kind: WoodKind, bands: Bands, scale: float) -> list[tuple[float, float]]:
    """Return where each band starts and ends along a part, in pixels from its start."""
    width = bands.width * scale
    if kind is WoodKind.POST:
        pitch = bands.width + bands.gap
        starts = [(bands.margin + i * pitch) * scale for i in range(bands.count)]
        return [(s, s + width) for s in starts if s + width <= part.length]
    length = part.length / scale
    inner = max(0.0, length - 2 * RAIL_END)
    count = max(2, int(np.ceil(inner / RAIL_SPACING)) + 1) if inner > 0 else 1
    centers = [RAIL_END + inner * i / max(1, count - 1) for i in range(count)]
    if inner == 0:
        centers = [length / 2]
    return [((c - bands.width / 2) * scale, (c + bands.width / 2) * scale) for c in centers]


def draw_bands(
    image: Image.Image, parts: list[tuple[WoodenPart, Mask]], bands: Bands
) -> Image.Image:
    """Return a transparent layer with reflective bands on each given part.

    The bands are sized from the width of the wood, not the perspective, which is only a
    guess in photographs without a sign. The tape keeps the light and shade of the wood
    beneath it, so it wraps round the post.
    """
    pixels = np.asarray(image.convert("RGB"))
    layer = np.zeros((image.height, image.width, 4), dtype=np.uint8)
    color = np.array(bands.color, dtype=np.float64)
    for part, mask in parts:
        line = axis(mask, part.kind)
        if line is None:
            continue
        scale = line.thickness / bands.post_width
        rows, columns = np.nonzero(mask)
        along = line.along(rows, columns)
        light = _luminance(pixels[rows, columns])
        middle = max(float(np.median(light)), 1.0)
        shade = np.clip(light / middle, 0.55, 1.3) ** 0.7 * 0.92
        for start, end in band_spans(line, part.kind, bands, scale):
            # Soft by one pixel at each edge.
            alpha = np.clip(np.minimum(along - start, end - along) + 0.5, 0, 1)
            inside = alpha > 0
            rgb = np.clip(color * shade[inside, None], 0, 255)
            layer[rows[inside], columns[inside], :3] = rgb.astype(np.uint8)
            layer[rows[inside], columns[inside], 3] = np.maximum(
                layer[rows[inside], columns[inside], 3], (alpha[inside] * 255).astype(np.uint8)
            )
    return Image.fromarray(layer, "RGBA")


def label_image(masks: list[Mask], shape: tuple[int, int]) -> np.ndarray:
    """Return one image numbering every part's outline from 1; 0 is no part."""
    labels = np.zeros(shape, dtype=np.uint8)
    for number, mask in enumerate(masks, start=1):
        labels[mask & (labels == 0)] = number
    return labels
