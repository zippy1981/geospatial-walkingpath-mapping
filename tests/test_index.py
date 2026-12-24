"""Tests for metadata extraction, the database and ``walkpath photos index``."""

from pathlib import Path

import pytest

from tests.conftest import RunCli
from tests.photo_factory import Dms, make_photo
from walkingpath_mapping.database import Status
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.metadata import find_jpegs, read_metadata
from walkingpath_mapping.project import project_database


def test_reads_all_metadata(tmp_path: Path) -> None:
    metadata = read_metadata(make_photo(tmp_path / "a.jpg"))
    assert metadata.latitude == pytest.approx(40.666)
    assert metadata.longitude == pytest.approx(-74.2943333)
    assert metadata.altitude == 9
    assert metadata.capture_datetime == "2026-12-23T07:22:29-05:00"
    assert (metadata.camera_make, metadata.camera_model) == ("Google", "Pixel 7")
    assert metadata.source_path == str((tmp_path / "a.jpg").resolve())
    assert len(metadata.checksum) == 64


@pytest.mark.parametrize(("orientation", "size"), [(1, (64, 48)), (3, (64, 48)), (6, (48, 64))])
def test_size_is_as_displayed(tmp_path: Path, orientation: int, size: tuple[int, int]) -> None:
    metadata = read_metadata(make_photo(tmp_path / "a.jpg", orientation=orientation))
    assert (metadata.width, metadata.height) == size
    assert metadata.orientation == orientation


@pytest.mark.parametrize("latitude", [None, (95.0, 0.0, 0.0)])
def test_missing_or_invalid_gps_is_left_empty(tmp_path: Path, latitude: Dms | None) -> None:
    metadata = read_metadata(make_photo(tmp_path / "a.jpg", latitude=latitude, altitude=None))
    assert (metadata.latitude, metadata.longitude, metadata.altitude) == (None, None, None)


def test_altitude_below_sea_level(tmp_path: Path) -> None:
    metadata = read_metadata(make_photo(tmp_path / "a.jpg", altitude_ref=b"\x01"))
    assert metadata.altitude == -9


def test_compass_heading(tmp_path: Path) -> None:
    assert read_metadata(make_photo(tmp_path / "a.jpg")).heading is None
    assert read_metadata(make_photo(tmp_path / "b.jpg", heading=370.0)).heading == 10


def test_missing_date(tmp_path: Path) -> None:
    assert read_metadata(make_photo(tmp_path / "a.jpg", taken=None)).capture_datetime is None


def test_finds_jpegs_recursively(tmp_path: Path) -> None:
    make_photo(tmp_path / "b" / "2.JPEG")
    make_photo(tmp_path / "1.jpg")
    (tmp_path / "notes.txt").touch()
    assert [p.name for p in find_jpegs(tmp_path)] == ["1.jpg", "2.JPEG"]
    with pytest.raises(WalkingPathError, match="not a directory"):
        find_jpegs(tmp_path / "missing")


def test_index_does_not_touch_originals_and_is_repeatable(run_cli: RunCli, tmp_path: Path) -> None:
    photo = make_photo(tmp_path / "photos" / "a.jpg")
    before = (photo.read_bytes(), photo.stat().st_mtime_ns)
    assert "1 added, 0 updated, 0 unchanged" in run_cli(["photos", "index"])
    assert "0 added, 0 updated, 1 unchanged" in run_cli(["photos", "index"])
    assert (photo.read_bytes(), photo.stat().st_mtime_ns) == before


def test_index_reports_problems(run_cli: RunCli, tmp_path: Path) -> None:
    make_photo(tmp_path / "photos" / "nowhere.jpg", latitude=None)
    (tmp_path / "photos" / "broken.jpg").write_text("not a photo")
    result = run_cli(["photos", "index"])
    assert "broken.jpg is not a readable image" in result
    assert "No GPS position, so not on the map: photos" in result
    assert "1 added" in result


def test_changed_photo_starts_over_but_moved_photo_does_not(
    run_cli: RunCli, tmp_path: Path
) -> None:
    photo = make_photo(tmp_path / "photos" / "a.jpg")
    run_cli(["photos", "index"])
    with project_database() as database:
        database.set_status(1, Status.APPROVED)

    photo = photo.rename(photo.with_name("b.jpg"))
    assert "0 added, 1 updated" in run_cli(["photos", "index"])
    with project_database() as database:
        assert database.photograph("b.jpg").processing_status is Status.APPROVED

    make_photo(photo, color="red")
    assert "0 added, 1 updated" in run_cli(["photos", "index"])
    with project_database() as database:
        assert database.photograph("1").processing_status is Status.INDEXED


def test_identical_copies_are_separate_photographs(run_cli: RunCli, tmp_path: Path) -> None:
    make_photo(tmp_path / "photos" / "a.jpg")
    make_photo(tmp_path / "photos" / "copy" / "a.jpg")
    assert "2 added" in run_cli(["photos", "index"])
    with project_database() as database, pytest.raises(WalkingPathError, match="ambiguous"):
        database.photograph("a.jpg")


def test_list_and_status(run_cli: RunCli, tmp_path: Path) -> None:
    assert "photos index" in run_cli(["photos", "list"])
    make_photo(tmp_path / "photos" / "a.jpg")
    make_photo(tmp_path / "photos" / "b.jpg", latitude=None, taken=None)
    run_cli(["photos", "index"])
    listing = run_cli(["photos", "list"])
    assert "40.666000, -74.294333" in listing
    assert "no GPS position" in listing
    lines = run_cli(["photos", "status"]).splitlines()
    assert lines[0].split() == ["indexed", "2"]
    assert lines[-1].split() == ["total", "2"]


def test_unknown_photograph() -> None:
    with project_database() as database, pytest.raises(WalkingPathError, match="not indexed"):
        database.photograph("nope.jpg")
