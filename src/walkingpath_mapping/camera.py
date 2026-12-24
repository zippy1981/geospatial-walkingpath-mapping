"""The geometry of a photograph: where a point on the ground appears (see ADR 0019)."""

import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import ExifTags, Image

from walkingpath_mapping.images import Mask

EYE_HEIGHT = 1.4  # meters; a phone held in front of the chest or face
HORIZON = 0.38  # fraction of the image height, when there is nothing to estimate it from
SIGN_HEIGHT = 0.6096  # meters; "No Motor Vehicles" (R5-3) signs are 24 inches square
FOCAL_LENGTH_35MM = 26.0  # a typical phone, when the photograph doesn't say
_FILM_DIAGONAL = math.hypot(36, 24)

type Point = tuple[float, float]


@dataclass(frozen=True)
class Camera:
    """A level camera above flat ground. Lengths are in meters, image positions in pixels.

    On the ground, x is to the right of the camera and y is away from it.
    """

    width: int
    height: int
    focal_length: float
    eye_height: float
    horizon: float  # fraction of the image height, from the top

    @property
    def pitch(self) -> float:
        """How far the camera looks down, in radians."""
        return math.atan((0.5 - self.horizon) * self.height / self.focal_length)

    def ground(self, point: Point) -> Point | None:
        """Return the place on the ground seen at an image position; None above the horizon."""
        across = (point[0] - self.width / 2) / self.focal_length
        down = (point[1] - self.height / 2) / self.focal_length
        sine, cosine = math.sin(self.pitch), math.cos(self.pitch)
        falling = sine + down * cosine
        if falling <= 1e-6:
            return None
        distance = self.eye_height / falling
        return across * distance, (cosine - down * sine) * distance

    def project(self, x: float, y: float, z: float) -> Point:
        """Return the image position of a point in front of the camera, z above the ground."""
        sine, cosine = math.sin(self.pitch), math.cos(self.pitch)
        up = z - self.eye_height
        depth = max(y * cosine - up * sine, 0.05)
        scale = self.focal_length / depth
        return self.width / 2 + x * scale, self.height / 2 - (up * cosine + y * sine) * scale


def focal_length(path: Path, width: int, height: int) -> float:
    """Return the focal length in pixels, from the 35 mm equivalent in the EXIF metadata."""
    with Image.open(path) as image:
        ifd = image.getexif().get_ifd(ExifTags.IFD.Exif)
    equivalent = float(ifd.get(ExifTags.Base.FocalLengthIn35mmFilm) or FOCAL_LENGTH_35MM)
    return equivalent / _FILM_DIAGONAL * math.hypot(width, height)


def estimate_horizon(
    face: Mask, post: Mask, focal: float, eye_height: float, sign_height: float = SIGN_HEIGHT
) -> float:
    """Estimate the horizon from a sign of known size standing on the ground.

    The sign's size in the photograph gives its distance, and the foot of its post then
    gives how far the camera was looking down.
    """
    count, _, stats, _ = cv2.connectedComponentsWithStats((face | post).astype(np.uint8))
    if count < 2:
        return HORIZON
    largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    left, top, width, height = (int(v) for v in stats[largest][:4])
    inside = (slice(top, top + height), slice(left, left + width))
    face_rows = np.flatnonzero(face[inside].any(axis=1))
    if not post[inside].any() or face_rows.size == 0:
        return HORIZON
    distance = focal * sign_height / (face_rows[-1] - face_rows[0] + 1)
    image_height = face.shape[0]
    foot = math.atan((top + height - image_height / 2) / focal)
    pitch = math.atan(eye_height / distance) - foot
    horizon = 0.5 - math.tan(pitch) * focal / image_height
    return horizon if 0 < horizon < 0.9 else HORIZON
