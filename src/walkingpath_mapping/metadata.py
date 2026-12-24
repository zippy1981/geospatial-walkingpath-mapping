"""Read the metadata of a JPEG photograph without modifying it (see ADR 0016)."""

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, UnidentifiedImageError

from walkingpath_mapping.errors import WalkingPathError

JPEG_SUFFIXES = frozenset({".jpg", ".jpeg"})
# EXIF orientations 5-8 are rotated a quarter turn, which swaps width and height.
_SIDEWAYS = frozenset({5, 6, 7, 8})


@dataclass(frozen=True)
class PhotoMetadata:
    """What is recorded about a photograph. Width and height are as displayed (upright)."""

    filename: str
    source_path: str
    checksum: str
    width: int
    height: int
    orientation: int
    latitude: float | None = None
    longitude: float | None = None
    altitude: float | None = None
    capture_datetime: str | None = None
    camera_make: str | None = None
    camera_model: str | None = None
    heading: float | None = None  # degrees clockwise from north that the camera faced


def find_jpegs(directory: Path) -> list[Path]:
    """Return every JPEG under the directory, recursively and in a stable order."""
    if not directory.is_dir():
        raise WalkingPathError(f"{directory} is not a directory.")
    return sorted(
        p for p in directory.rglob("*") if p.suffix.lower() in JPEG_SUFFIXES and p.is_file()
    )


def file_checksum(path: Path) -> str:
    """Return the file's SHA-256 digest."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _coordinate(values: Any, ref: Any, limit: float) -> float | None:
    """Convert EXIF degrees, minutes and seconds to signed degrees; None if invalid."""
    try:
        degrees, minutes, seconds = (float(v) for v in values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    result = degrees + minutes / 60 + seconds / 3600
    if ref not in ("N", "S", "E", "W") or not math.isfinite(result) or not 0 <= result <= limit:
        return None
    return -result if ref in ("S", "W") else result


def _altitude(gps: dict[int, Any]) -> float | None:
    try:
        altitude = float(gps[ExifTags.GPS.GPSAltitude])
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    if not math.isfinite(altitude):
        return None
    below_sea_level = gps.get(ExifTags.GPS.GPSAltitudeRef) in (1, b"\x01")
    return -altitude if below_sea_level else altitude


def _text(value: Any) -> str | None:
    text = str(value).strip("\x00 ") if value else ""
    return text or None


def _capture_datetime(exif_ifd: dict[int, Any]) -> str | None:
    """Return DateTimeOriginal in ISO 8601, with its UTC offset when the camera recorded one."""
    original = _text(exif_ifd.get(ExifTags.Base.DateTimeOriginal))
    if original is None or len(original) != 19 or original.startswith("0000"):
        return None
    offset = _text(exif_ifd.get(ExifTags.Base.OffsetTimeOriginal)) or ""
    return f"{original[:10].replace(':', '-')}T{original[11:]}{offset}"


def _heading(gps: dict[int, Any]) -> float | None:
    """The camera's compass direction, magnetic or true as the phone recorded it."""
    try:
        heading = float(gps[ExifTags.GPS.GPSImgDirection])
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    return heading % 360 if math.isfinite(heading) else None


def read_metadata(path: Path) -> PhotoMetadata:
    """Read a photograph's metadata. Missing or invalid GPS coordinates are left empty."""
    try:
        with Image.open(path) as image:
            width, height = image.size
            exif = image.getexif()
            gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
            exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
    except UnidentifiedImageError as exc:
        raise WalkingPathError(f"{path} is not a readable image.") from exc
    orientation = exif.get(ExifTags.Base.Orientation, 1)
    if orientation in _SIDEWAYS:
        width, height = height, width
    tags = ExifTags.GPS
    latitude = _coordinate(gps.get(tags.GPSLatitude), gps.get(tags.GPSLatitudeRef), 90)
    longitude = _coordinate(gps.get(tags.GPSLongitude), gps.get(tags.GPSLongitudeRef), 180)
    if latitude is None or longitude is None:
        latitude = longitude = None
    return PhotoMetadata(
        filename=path.name,
        source_path=str(path.resolve()),
        checksum=file_checksum(path),
        width=width,
        height=height,
        orientation=orientation,
        latitude=latitude,
        longitude=longitude,
        altitude=_altitude(gps),
        capture_datetime=_capture_datetime(exif_ifd),
        camera_make=_text(exif.get(ExifTags.Base.Make)),
        camera_model=_text(exif.get(ExifTags.Base.Model)),
        heading=_heading(gps),
    )
