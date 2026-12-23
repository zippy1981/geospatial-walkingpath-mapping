"""Download the photos in a Google Photos shared album (see ADR 0015).

The Google Photos API can't read a shared album by its link, so this reads the photo list
that the album's public web page embeds as JSON.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from email.message import Message
from pathlib import Path

import requests

from walkingpath_mapping.errors import WalkingPathError

TIMEOUT = 60
_ALBUM_DATA = re.compile(
    r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel: \{\}\}\);</script>", re.DOTALL
)


@dataclass
class DownloadSummary:
    """How many photos were downloaded, and how many were already there."""

    downloaded: int = 0
    unchanged: int = 0


def photo_urls(page: str) -> list[str]:
    """Return the base URL of each photo listed in a shared album's page."""
    match = _ALBUM_DATA.search(page)
    try:
        if match is None:
            raise ValueError("no album data")
        data = json.loads(match[1])
        urls = [str(item[1][0]) for item in data[1] or []]
        next_page = data[2]
    except (ValueError, LookupError, TypeError) as exc:
        raise WalkingPathError(
            "Could not find any photos in the album page. Check that the link is a Google Photos "
            "shared album; if it is, Google may have changed the page format."
        ) from exc
    if next_page:
        raise WalkingPathError(
            f"The album has more than the {len(urls)} photos on its first page, "
            "and reading further pages is not supported."
        )
    return urls


def _file_name(response: requests.Response) -> str:
    """Return the photo's original file name, without any directory."""
    headers = Message()
    headers["Content-Disposition"] = response.headers.get("Content-Disposition", "")
    name = Path((headers.get_filename() or "").replace("\\", "/")).name
    if not name:
        raise WalkingPathError("Google Photos sent a photo without a file name.")
    return name


def _download(session: requests.Session, url: str, directory: Path) -> bool:
    """Download one original; return False if it is already in the directory."""
    # "=d" asks for the original file, with its EXIF data (including GPS), not a resized copy.
    with session.get(f"{url}=d", timeout=TIMEOUT, stream=True) as response:
        response.raise_for_status()
        target = directory / _file_name(response)
        size = response.headers.get("Content-Length")
        if target.exists() and size is not None and target.stat().st_size == int(size):
            return False
        # Write to a temporary name, so an interrupted download never looks complete.
        partial = target.with_name(f"{target.name}.part")
        with partial.open("wb") as file:
            chunks: Iterator[bytes] = response.iter_content(chunk_size=1 << 20)
            file.writelines(chunks)
        partial.replace(target)
        return True


def download_album(album_url: str, directory: Path) -> DownloadSummary:
    """Download every photo in a shared album that isn't in the directory yet."""
    summary = DownloadSummary()
    try:
        with requests.Session() as session:
            page = session.get(album_url, timeout=TIMEOUT)
            page.raise_for_status()
            urls = photo_urls(page.text)
            directory.mkdir(parents=True, exist_ok=True)
            for url in urls:
                if _download(session, url, directory):
                    summary.downloaded += 1
                else:
                    summary.unchanged += 1
    except requests.RequestException as exc:
        raise WalkingPathError(f"Could not download the album: {exc}") from exc
    return summary
