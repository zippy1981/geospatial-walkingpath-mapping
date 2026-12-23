"""Tests for ``walkpath photos``."""

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import requests

from tests.conftest import RunCli
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.google_photos import photo_urls

ALBUM = "https://photos.example/album"
PHOTO = "https://photos.example/one"


def album_page(*urls: str, next_page: str = "") -> str:
    data = json.dumps([None, [["id", [url, 3072, 4080]] for url in urls], next_page, []])
    return (
        "<script>AF_initDataCallback({key: 'ds:0', hash: '1', data:[], sideChannel: {}});</script>"
        f"<script>AF_initDataCallback({{key: 'ds:1', hash: '2', data:{data}, "
        "sideChannel: {}});</script>"
    )


def make_response(body: bytes, disposition: str | None = None, status: int = 200) -> Any:
    response = requests.Response()
    response.status_code = status
    response.raw = io.BytesIO(body)
    response.headers["Content-Length"] = str(len(body))
    if disposition:
        response.headers["Content-Disposition"] = disposition
    return response


type Serve = Callable[[dict[str, Any]], list[str]]


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch) -> Serve:
    """Answer requests from a URL-to-response mapping; returns the list of requested URLs."""

    def _install(responses: dict[str, Any]) -> list[str]:
        urls: list[str] = []

        def fake_get(self: requests.Session, url: str, **kwargs: Any) -> Any:
            urls.append(url)
            return responses[url]

        monkeypatch.setattr(requests.Session, "get", fake_get)
        return urls

    return _install


def test_download_saves_originals_then_skips_them(
    run_cli: RunCli, serve: Serve, tmp_path: Path
) -> None:
    urls = serve(
        {
            ALBUM: make_response(album_page(PHOTO).encode()),
            f"{PHOTO}=d": make_response(b"jpeg", 'attachment;filename="PXL_1.jpg"'),
        }
    )
    result = run_cli(["photos", "download", ALBUM])
    assert result == "Downloaded 1 photos to photos; 0 already there."
    assert urls == [ALBUM, f"{PHOTO}=d"]
    assert [p.name for p in (tmp_path / "photos").iterdir()] == ["PXL_1.jpg"]
    assert (tmp_path / "photos" / "PXL_1.jpg").read_bytes() == b"jpeg"

    result = run_cli(["photos", "download", ALBUM])
    assert result == "Downloaded 0 photos to photos; 1 already there."


def test_album_url_from_settings(
    run_cli: RunCli, serve: Serve, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DYNACONF_ALBUM_URL", ALBUM)
    urls = serve({ALBUM: make_response(album_page().encode())})
    run_cli(["photos", "download"])
    assert urls == [ALBUM]


def test_missing_album_url(run_cli: RunCli) -> None:
    with pytest.raises(WalkingPathError, match="album_url"):
        run_cli(["photos", "download"])


@pytest.mark.parametrize("name", ["../../evil.jpg", "..\\..\\evil.jpg"])
def test_file_name_cannot_escape_the_directory(
    run_cli: RunCli, serve: Serve, tmp_path: Path, name: str
) -> None:
    serve(
        {
            ALBUM: make_response(album_page(PHOTO).encode()),
            f"{PHOTO}=d": make_response(b"x", f"attachment;filename*=UTF-8''{name}"),
        }
    )
    run_cli(["photos", "download", ALBUM, "--output", "a/b/c"])
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [tmp_path / "a/b/c/evil.jpg"]


def test_photo_without_a_file_name(run_cli: RunCli, serve: Serve) -> None:
    serve(
        {ALBUM: make_response(album_page(PHOTO).encode()), f"{PHOTO}=d": make_response(b"x")},
    )
    with pytest.raises(WalkingPathError, match="without a file name"):
        run_cli(["photos", "download", ALBUM])


def test_http_error(run_cli: RunCli, serve: Serve) -> None:
    serve({ALBUM: make_response(b"", status=404)})
    with pytest.raises(WalkingPathError, match="Could not download the album: 404"):
        run_cli(["photos", "download", ALBUM])


@pytest.mark.parametrize(
    "page",
    ["<html></html>", album_page().replace('[null, [], "", []]', "[]")],
)
def test_unrecognized_page(page: str) -> None:
    with pytest.raises(WalkingPathError, match="Could not find any photos"):
        photo_urls(page)


def test_more_than_one_page_is_an_error() -> None:
    with pytest.raises(WalkingPathError, match="more than the 1 photos"):
        photo_urls(album_page(PHOTO, next_page="token"))
