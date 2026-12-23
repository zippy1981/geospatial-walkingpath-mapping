"""Draw the photographs on a standalone interactive map (see ADR 0017)."""

import base64
import io
import os
from html import escape
from pathlib import Path
from urllib.parse import quote

import folium
from folium.plugins import FeatureGroupSubGroup, MarkerCluster
from PIL import Image, ImageOps

from walkingpath_mapping.database import Photograph, Status

STATUS_COLORS = {
    Status.INDEXED: "gray",
    Status.AWAITING_PROCESSING: "gray",
    Status.PROCESSING: "blue",
    Status.AWAITING_REVIEW: "orange",
    Status.APPROVED: "green",
    Status.REJECTED: "black",
    Status.FAILED: "red",
}
DISCLAIMER = "Proposed visualization. Processed images do not show existing conditions."
USGS_IMAGERY = (
    "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer"
    "/tile/{z}/{y}/{x}"
)
THUMBNAIL_SIZE = (240, 240)


def _thumbnail(path: Path) -> str:
    """Return a small upright copy of the photograph as a data URI."""
    with Image.open(path) as image:
        image.draft("RGB", THUMBNAIL_SIZE)
        thumbnail = ImageOps.exif_transpose(image).convert("RGB")
    thumbnail.thumbnail(THUMBNAIL_SIZE)
    buffer = io.BytesIO()
    thumbnail.save(buffer, "JPEG", quality=80)
    return f"data:image/jpeg;base64,{base64.b64encode(buffer.getvalue()).decode()}"


def _link(target: Path, directory: Path, text: str) -> str:
    """Link to a file relative to the map, so the project folder can be moved."""
    try:
        url = quote(Path(os.path.relpath(target.resolve(), directory.resolve())).as_posix())
    except ValueError:  # On another Windows drive, so there is no relative path.
        url = target.resolve().as_uri()
    return f'<a href="{url}" target="_blank">{escape(text)}</a>'


def _popup(photo: Photograph, directory: Path, exports: dict[str, Path], review_url: str) -> str:
    source = Path(photo.source_path)
    lines = [f"<b>{escape(photo.filename)}</b>"]
    if source.exists():
        lines.append(f'<img src="{_thumbnail(source)}" alt="">')
    lines += [
        f"Taken: {escape(photo.capture_datetime or 'unknown')}",
        f"Position: {photo.latitude:.6f}, {photo.longitude:.6f}",
        f"Status: {photo.processing_status}",
        _link(source, directory, "Original photograph"),
        *(_link(path, directory, text) for text, path in exports.items()),
        f'<a href="{escape(review_url)}/?photo={photo.id}" target="_blank">Open in review app</a>',
    ]
    return "<br>".join(lines)


def build_map(
    photographs: list[Photograph],
    destination: Path,
    *,
    exports: dict[int, dict[str, Path]] | None = None,
    review_url: str = "http://localhost:8501",
) -> int:
    """Write the map as one HTML file and return how many photographs are on it.

    ``exports`` maps a photograph's id to link texts and files, such as its GIMP file.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    chart = folium.Map(tiles=None)
    # OpenStreetMap's own tile servers refuse pages opened from disk, which send no Referer.
    folium.TileLayer(
        USGS_IMAGERY,
        name="Aerial photo",
        attr="USGS The National Map",
        max_zoom=22,
        max_native_zoom=16,
        show=False,
    ).add_to(chart)
    folium.TileLayer("CartoDB Voyager", name="Streets", max_zoom=22, max_native_zoom=20).add_to(
        chart
    )
    # One shared cluster fans out photographs taken from the same spot.
    cluster = MarkerCluster(control=False).add_to(chart)
    points = []
    for status, color in STATUS_COLORS.items():
        located = [
            (photo, (photo.latitude, photo.longitude))
            for photo in photographs
            if photo.processing_status is status
            and photo.latitude is not None
            and photo.longitude is not None
        ]
        if not located:
            continue
        name = f"{status.value.capitalize()} ({len(located)})"
        group = FeatureGroupSubGroup(cluster, name).add_to(chart)
        for photo, point in located:
            popup = _popup(photo, destination.parent, (exports or {}).get(photo.id, {}), review_url)
            folium.Marker(
                point,
                popup=folium.Popup(popup, max_width=300),
                tooltip=escape(photo.filename),
                icon=folium.Icon(color=color, icon="camera"),
            ).add_to(group)
            points.append(point)
    if points:
        chart.fit_bounds(points, max_zoom=19)
    folium.LayerControl(collapsed=False).add_to(chart)
    banner = (
        '<div style="position:fixed;bottom:24px;left:12px;z-index:1000;background:#fff;'
        f'padding:6px 10px;border:1px solid #888;font:13px sans-serif">{DISCLAIMER}</div>'
    )
    root = chart.get_root()
    root.html.add_child(folium.Element(banner))  # type: ignore[attr-defined]
    chart.save(str(destination))
    return len(points)
