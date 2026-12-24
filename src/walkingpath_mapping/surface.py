"""Find the road surface, and whether a sign stands by a paved or an unpaved one (ADR 0023).

Grounding DINO finds areas of ground, and scores each one for every word of the prompt. The
best-scoring word decides what that area is, so "gravel" and "asphalt" are told apart even
when the model's own label runs them together. SAM 2 then outlines each area.
"""

from dataclasses import dataclass
from enum import StrEnum

import cv2
import numpy as np
from PIL import Image

from walkingpath_mapping.detection import Detection, SignModels
from walkingpath_mapping.images import Mask

# Each word is scored separately. Grass and leaves aren't road, but naming them keeps
# the verges from being taken for one.
SURFACE_WORDS = ("asphalt", "concrete", "gravel", "dirt", "grass", "leaves")
PAVED_WORDS = frozenset({"asphalt", "concrete"})
UNPAVED_WORDS = frozenset({"gravel", "dirt"})
SURFACE_THRESHOLD = 0.25
# How far from the sign's foot to look for the road it guards, as a fraction of the
# photograph's longer side.
REACH = 0.25
# Less road than this share of that area, and the surface is unknown.
MINIMUM_SHARE = 0.02
# Road this far from the foot (as a fraction of the longer side) counts a third as much.
NEARBY = 0.05


class Surface(StrEnum):
    """What the road by a sign is made of."""

    PAVED = "paved"
    UNPAVED = "unpaved"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Surfaces:
    """The paved and unpaved parts of a photograph."""

    paved: Mask
    unpaved: Mask

    @property
    def road(self) -> Mask:
        return self.paved | self.unpaved


def find_surfaces(image: Image.Image, models: SignModels) -> tuple[list[Detection], Surfaces]:
    """Return the areas of ground found, and the paved and unpaved masks.

    Where areas overlap, the one whose word scored higher wins.
    """
    found = models.detect_words(image, SURFACE_WORDS, SURFACE_THRESHOLD)
    shape = (image.height, image.width)
    best = np.zeros(shape, dtype=np.float32)
    winner = np.full(shape, -1, dtype=np.int16)
    if found:
        for index, mask in enumerate(models.segment(image, [d.box for d in found])):
            better = mask & (found[index].score > best)
            best[better] = found[index].score
            winner[better] = index
    paved_ids = [i for i, d in enumerate(found) if d.label in PAVED_WORDS]
    unpaved_ids = [i for i, d in enumerate(found) if d.label in UNPAVED_WORDS]
    return found, Surfaces(np.isin(winner, paved_ids), np.isin(winner, unpaved_ids))


def sign_foot(face: Mask, post: Mask) -> tuple[float, float] | None:
    """Return where the sign's post meets the ground, in pixels; None without a sign.

    Without a post, the bottom of the face is used.
    """
    for part in (post, face):
        count, labels, stats, _ = cv2.connectedComponentsWithStats(part.astype(np.uint8))
        if count < 2:
            continue
        largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        rows, columns = np.nonzero(labels == largest)
        bottom = rows.max()
        return float(columns[rows >= bottom - 2].mean()), float(bottom)
    return None


def classify(surfaces: Surfaces, foot: tuple[float, float] | None) -> tuple[Surface, float]:
    """Return what the road nearest the sign is made of, and how sure that is (0.5 to 1).

    Road pixels count for less the farther they are from the sign's foot, so the ground it
    stands on outweighs a road a few meters away. Without a sign, the road nearest the
    bottom middle of the photograph is used, which is where the photographer stood.
    """
    height, width = surfaces.paved.shape
    x, y = foot if foot is not None else (width / 2, height - 1)
    longest = max(width, height)
    rows, columns = np.ogrid[:height, :width]
    distance = np.sqrt((columns - x) ** 2 + (rows - y) ** 2)
    # Without a sign, the road may be anywhere; the nearest still counts the most.
    near = distance <= (REACH if foot is not None else 2.0) * longest
    weight = np.where(near, np.exp(-distance / (NEARBY * longest)), 0.0)
    paved = float(weight[surfaces.paved].sum())
    unpaved = float(weight[surfaces.unpaved].sum())
    total = paved + unpaved
    if int((surfaces.road & near).sum()) < MINIMUM_SHARE * int(near.sum()) or total == 0:
        return Surface.UNKNOWN, 0.0
    if paved >= unpaved:
        return Surface.PAVED, round(paved / total, 3)
    return Surface.UNPAVED, round(unpaved / total, 3)
