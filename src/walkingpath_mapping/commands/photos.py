"""``walkpath photos``: fetch and index the photographs of the entrances."""

from collections import Counter
from pathlib import Path

from cyclopts import App

from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Status
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.google_photos import download_album
from walkingpath_mapping.metadata import find_jpegs, read_metadata
from walkingpath_mapping.project import output_dir, photos_dir, project_database

app = App(name="photos", help="Fetch and index the photographs of the entrances.")


@app.command
def download(album_url: str | None = None, *, output: Path | None = None) -> str:
    """Download the original photos from a Google Photos shared album.

    Photos that are already in the output directory are skipped.

    Parameters
    ----------
    album_url
        Shared album link. Defaults to ``album_url`` in the settings.
    output
        Directory to save the photos in. Defaults to ``photos_dir`` in the settings.
    """
    album_url = album_url or get_settings().get("album_url")
    if not album_url:
        raise WalkingPathError(
            "No album. Pass its link, put album_url in .secrets.toml or set DYNACONF_ALBUM_URL."
        )
    output = output or photos_dir()
    summary = download_album(album_url, output)
    return f"Downloaded {summary.downloaded} photos to {output}; {summary.unchanged} already there."


@app.command
def index(directory: Path | None = None) -> str:
    """Record the EXIF metadata of every JPEG in a directory, recursively.

    The photographs are only read. Running it again picks up new, changed and moved files.

    Parameters
    ----------
    directory
        Directory to search. Defaults to ``photos_dir`` in the settings.
    """
    directory = directory or photos_dir()
    results: Counter[str] = Counter()
    problems = []
    with project_database() as database:
        for path in find_jpegs(directory):
            try:
                metadata = read_metadata(path)
            except (WalkingPathError, OSError) as exc:
                problems.append(f"Skipped: {exc}")
                continue
            results[database.save_metadata(metadata)] += 1
            if metadata.latitude is None:
                problems.append(f"No GPS position, so not on the map: {path}")
    summary = (
        f"Indexed {directory}: {results['added']} added, {results['updated']} updated, "
        f"{results['unchanged']} unchanged."
    )
    return "\n".join([*problems, summary])


@app.command(name="list")
def list_photos() -> str:
    """List the indexed photographs."""
    with project_database() as database:
        photographs = database.photographs()
    if not photographs:
        return "No photographs. Run 'walkpath photos index' first."
    lines = []
    for photo in photographs:
        position = (
            "no GPS position"
            if photo.latitude is None or photo.longitude is None
            else f"{photo.latitude:.6f}, {photo.longitude:.6f}"
        )
        lines.append(f"{photo.id:>3}  {photo.filename}  {position}  {photo.processing_status}")
    return "\n".join(lines)


@app.command
def status() -> str:
    """Count the indexed photographs in each processing status."""
    with project_database() as database:
        counts = Counter(photo.processing_status for photo in database.photographs())
    lines = [f"{state.value:<20}{counts[state]:>5}" for state in Status]
    return "\n".join([*lines, f"{'total':<20}{counts.total():>5}"])


@app.command(name="map")
def map_photos(*, review_url: str | None = None) -> str:
    """Draw the indexed photographs on an interactive map, ``output/map/index.html``.

    Parameters
    ----------
    review_url
        Where the map links to the review app. Defaults to ``review_url`` in the settings,
        or http://localhost:8501.
    """
    # Imported here so the other commands don't wait for folium.
    from walkingpath_mapping.commands.export import exported_files
    from walkingpath_mapping.mapping import build_map

    with project_database() as database:
        photographs = database.photographs()
    destination = output_dir() / "map" / "index.html"
    count = build_map(
        photographs,
        destination,
        exports={photo.id: exported_files(photo) for photo in photographs},
        review_url=review_url or get_settings().get("review_url", "http://localhost:8501"),
    )
    return f"Mapped {count} of {len(photographs)} photographs in {destination}"
