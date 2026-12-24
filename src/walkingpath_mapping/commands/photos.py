"""``walkpath photos``: fetch the photographs of the entrances."""

from pathlib import Path

from cyclopts import App

from walkingpath_mapping.config import get_settings
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.google_photos import download_album

app = App(name="photos", help="Fetch the photographs of the entrances.")


@app.command
def download(album_url: str | None = None, *, output: Path = Path("photos")) -> str:
    """Download the original photos from a Google Photos shared album.

    Photos that are already in the output directory are skipped.

    Parameters
    ----------
    album_url
        Shared album link. Defaults to ``album_url`` in the settings.
    output
        Directory to save the photos in.
    """
    album_url = album_url or get_settings().get("album_url")
    if not album_url:
        raise WalkingPathError(
            "No album. Pass its link, put album_url in .secrets.toml or set DYNACONF_ALBUM_URL."
        )
    summary = download_album(album_url, output)
    return f"Downloaded {summary.downloaded} photos to {output}; {summary.unchanged} already there."
