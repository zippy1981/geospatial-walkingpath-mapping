"""Tests for ``walkpath photos map``."""

import re
from pathlib import Path

from tests.conftest import RunCli
from tests.photo_factory import make_photo
from walkingpath_mapping.database import Status
from walkingpath_mapping.mapping import DISCLAIMER, NJ_CREDIT, NJ_TILES, STATUS_COLORS, build_map
from walkingpath_mapping.project import project_database


def test_map_shows_located_photographs(run_cli: RunCli, tmp_path: Path) -> None:
    make_photo(tmp_path / "photos" / "a photo.jpg")
    make_photo(tmp_path / "photos" / "b.jpg", color="red")
    make_photo(tmp_path / "photos" / "nowhere.jpg", latitude=None)
    run_cli(["photos", "index"])
    with project_database() as database:
        database.set_status(database.photograph("b.jpg").id, Status.APPROVED)

    result = run_cli(["photos", "map"])

    assert result.startswith("Mapped 2 of 3 photographs")
    html = (tmp_path / "output" / "map" / "index.html").read_text(encoding="utf-8")
    assert html.count("L.marker(") == 2
    assert "40.666" in html
    assert "../../photos/a%20photo.jpg" in html
    assert "Indexed (1)" in html
    assert "Approved (1)" in html
    assert "data:image/jpeg;base64," in html
    assert "/?photo=" in html
    assert "nowhere.jpg" not in html
    assert DISCLAIMER in html


def test_map_links_exports_and_survives_a_missing_original(run_cli: RunCli, tmp_path: Path) -> None:
    photo = make_photo(tmp_path / "photos" / "a.jpg")
    run_cli(["photos", "index"])
    photo.unlink()
    with project_database() as database:
        photographs = database.photographs()
    destination = tmp_path / "map.html"
    exports = {photographs[0].id: {"GIMP file": tmp_path / "gimp" / "a.xcf"}}
    assert build_map(photographs, destination, exports=exports) == 1
    html = destination.read_text(encoding="utf-8")
    assert "gimp/a.xcf" in html
    assert "data:image/jpeg" not in html


def test_new_jersey_aerial_photos_are_the_first_basemap(tmp_path: Path) -> None:
    destination = tmp_path / "map.html"
    build_map([], destination)
    html = destination.read_text(encoding="utf-8")
    assert NJ_TILES in html
    assert NJ_CREDIT in html
    assert "USGSImageryOnly" in html
    assert "USGSTopo" in html
    # Only the first basemap is added to the map at first; the others wait in the layer control.
    assert html.index(NJ_TILES) < html.index("USGSImageryOnly")
    added = re.findall(r"(tile_layer_\w+)\.addTo\(map_", html)
    assert len(added) == 1
    first = html.index(f"var {added[0]} = L.tileLayer(")
    assert first < html.index(NJ_TILES) < html.index("USGSImageryOnly")


def test_descriptions_are_shown_and_credited(run_cli: RunCli, tmp_path: Path) -> None:
    make_photo(tmp_path / "photos" / "a.jpg")
    run_cli(["photos", "index"])
    destination = tmp_path / "map.html"
    with project_database() as database:
        photographs = database.photographs()
        build_map(photographs, destination)
        assert "OpenStreetMap" not in destination.read_text(encoding="utf-8")
        build_map(photographs, destination, descriptions={photographs[0].id: "End of Elm & Oak"})
    html = destination.read_text(encoding="utf-8")
    assert "End of Elm &amp; Oak" in html
    assert "OpenStreetMap contributors" in html


def test_empty_map(run_cli: RunCli) -> None:
    assert run_cli(["photos", "map"]).startswith("Mapped 0 of 0")


def test_every_status_has_a_color() -> None:
    assert set(STATUS_COLORS) == set(Status)
