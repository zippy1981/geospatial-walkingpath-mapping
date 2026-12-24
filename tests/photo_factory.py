"""Synthetic photographs for tests."""

from pathlib import Path

from PIL import ExifTags, Image

type Dms = tuple[float, float, float]

LATITUDE: Dms = (40.0, 39.0, 57.6)
LONGITUDE: Dms = (74.0, 17.0, 39.6)


def make_photo(
    path: Path,
    *,
    size: tuple[int, int] = (64, 48),
    color: str = "gray",
    latitude: Dms | None = LATITUDE,
    longitude: Dms | None = LONGITUDE,
    altitude: float | None = 9.0,
    altitude_ref: bytes = b"\x00",
    orientation: int = 1,
    taken: str | None = "2026:12:23 07:22:29",
    heading: float | None = None,
) -> Path:
    """Write a JPEG with EXIF metadata; coordinates are north and west."""
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = orientation
    exif[ExifTags.Base.Make] = "Google"
    exif[ExifTags.Base.Model] = "Pixel 7"
    if taken:
        ifd = exif.get_ifd(ExifTags.IFD.Exif)
        ifd[ExifTags.Base.DateTimeOriginal] = taken
        ifd[ExifTags.Base.OffsetTimeOriginal] = "-05:00"
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    if latitude:
        gps[ExifTags.GPS.GPSLatitudeRef] = "N"
        gps[ExifTags.GPS.GPSLatitude] = latitude
    if longitude:
        gps[ExifTags.GPS.GPSLongitudeRef] = "W"
        gps[ExifTags.GPS.GPSLongitude] = longitude
    if altitude is not None:
        gps[ExifTags.GPS.GPSAltitudeRef] = altitude_ref
        gps[ExifTags.GPS.GPSAltitude] = altitude
    if heading is not None:
        gps[ExifTags.GPS.GPSImgDirectionRef] = "M"
        gps[ExifTags.GPS.GPSImgDirection] = heading
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, exif=exif)
    return path
