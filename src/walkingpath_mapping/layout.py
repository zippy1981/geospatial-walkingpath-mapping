"""Where bollards may stand, and a row of them across the road (see ADR 0023).

Bollards go on solid pavement. If the sign stands by gravel or packed earth, they go on
the paved ground nearest to it instead.
"""

import math

import cv2
import numpy as np

from walkingpath_mapping.bollards import NARROWEST_GAP, BollardModel, row_count
from walkingpath_mapping.camera import Camera
from walkingpath_mapping.composition import Placement
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import Mask
from walkingpath_mapping.surface import Surface, Surfaces

type Pixel = tuple[float, float]

# Paved patches smaller than this share of the photograph are ignored.
SMALLEST_AREA = 0.002


def allowed(surfaces: Surfaces | None, label: Surface, point: Pixel) -> bool:
    """Whether a bollard may stand at an image position (in pixels).

    Only refused on unpaved ground, and only when the sign stands by unpaved ground.
    """
    if surfaces is None or label is not Surface.UNPAVED:
        return True
    height, width = surfaces.paved.shape
    column = min(max(int(point[0]), 0), width - 1)
    row = min(max(int(point[1]), 0), height - 1)
    return not (surfaces.unpaved[row, column] and not surfaces.paved[row, column])


def target_ground(surfaces: Surfaces, label: Surface) -> Mask:
    """Return where a row of bollards should go: paved ground if there is any.

    Only if the sign doesn't stand by unpaved ground may a row go on whatever road there is.
    """
    if surfaces.paved.any() or label is Surface.UNPAVED:
        return surfaces.paved
    return surfaces.road


def solid(mask: Mask) -> Mask:
    """Return the mask without specks and slivers: whole stretches of ground only."""
    size = max(3, round(max(mask.shape) * 0.01)) | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    opened = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(opened)
    smallest = SMALLEST_AREA * mask.size
    keep = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= smallest]
    return np.isin(labels, keep)


def run_at(mask: Mask, row: int, column: int) -> tuple[int, int] | None:
    """Return the first and last column of the stretch of a mask's row nearest a column."""
    filled = np.flatnonzero(mask[row])
    if filled.size == 0:
        return None
    nearest = int(filled[np.argmin(np.abs(filled - column))])
    breaks = np.flatnonzero(np.diff(filled) > 1)
    starts = np.concatenate(([filled[0]], filled[breaks + 1]))
    ends = np.concatenate((filled[breaks], [filled[-1]]))
    index = int(np.searchsorted(ends, nearest))
    return int(starts[index]), int(ends[index])


def _nearest(mask: Mask, point: Pixel) -> tuple[int, int]:
    """Return the row and column of the mask's pixel nearest a position."""
    step = max(1, max(mask.shape) // 1000)  # searched at about 1000 pixels across
    rows, columns = np.nonzero(mask[::step, ::step])
    distances = (columns * step - point[0]) ** 2 + (rows * step - point[1]) ** 2
    index = int(np.argmin(distances))
    return int(rows[index] * step), int(columns[index] * step)


def suggest_row(
    camera: Camera,
    surfaces: Surfaces,
    label: Surface,
    foot: Pixel | None,
    model: BollardModel,
    gap: float,
) -> list[Placement]:
    """Return a row of bollards across the paved ground nearest the sign.

    The outer bollards stand at the edges of the road, so nothing gets around them, and
    there are enough of them that no gap is wider than ``gap``. A path too narrow for two
    bollards with 36 inches between them gets one, in the middle. Without a sign, the row
    goes across the road nearest the bottom middle of the photograph.
    """
    ground = solid(target_ground(surfaces, label))
    if not ground.any():
        raise WalkingPathError("No paved ground is visible, so place the bollards by hand.")
    anchor = foot if foot is not None else (camera.width / 2, camera.height - 1)
    row, column = _nearest(ground, anchor)
    _, labels = cv2.connectedComponents(ground.astype(np.uint8))
    area = labels == labels[row, column]
    rows = np.flatnonzero(area.any(axis=1))
    if foot is not None and rows[0] <= foot[1] <= rows[-1]:
        # Across the road level with the sign: the entrance it guards.
        row = int(anchor[1])
        filled = np.flatnonzero(area[row])
        column = int(filled[np.argmin(np.abs(filled - anchor[0]))])
    else:
        # Down the middle of the stretch below the nearest point, not on its edge.
        below = np.flatnonzero(~area[row:, column])
        depth = int(below[0]) if below.size else area.shape[0] - row
        row = min(row + min(depth // 2, area.shape[0] // 12), area.shape[0] - 1)
    ground = area
    horizon = math.ceil(camera.horizon * camera.height) + 1
    row = max(row, horizon)
    stretch = run_at(ground, row, column)
    if stretch is None:
        raise WalkingPathError("No paved ground is visible below the horizon.")
    ends = [camera.ground((edge, row + 0.5)) for edge in (stretch[0], stretch[1] + 1)]
    if ends[0] is None or ends[1] is None:
        raise WalkingPathError("The road is above the horizon; check the perspective.")
    width = math.dist(ends[0], ends[1])
    radius = model.diameter / 2
    if width < model.diameter:
        raise WalkingPathError("The paved ground there is too narrow for a bollard.")
    # The centers of the outer bollards, one radius in from each edge.
    (x0, y0), (x1, y1) = ends[0], ends[1]
    inset = radius / width
    x0, y0, x1, y1 = (
        x0 + (x1 - x0) * inset,
        y0 + (y1 - y0) * inset,
        x1 - (x1 - x0) * inset,
        y1 - (y1 - y0) * inset,
    )
    span = math.dist((x0, y0), (x1, y1))
    count = row_count(span, gap, model.diameter)
    if span - model.diameter < NARROWEST_GAP:
        # Too narrow for two with room for a wheelchair between: one, in the middle.
        count = 1
    row_of_bollards = []
    for index in range(count):
        part = index / (count - 1) if count > 1 else 0.5
        u, v = camera.project(x0 + (x1 - x0) * part, y0 + (y1 - y0) * part, 0)
        row_of_bollards.append(Placement(u / camera.width, v / camera.height))
    return row_of_bollards
