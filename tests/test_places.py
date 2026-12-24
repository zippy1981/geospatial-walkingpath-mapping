"""Tests for describing where photographs were taken (``walkpath photos describe``)."""

import json
import math
import time
from pathlib import Path
from typing import Any

import pytest
import requests

from tests.conftest import RunCli
from tests.photo_factory import make_photo
from walkingpath_mapping import places
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.places import Area, Way, area_around, compass, describe, load_ways
from walkingpath_mapping.project import project_database, work_dir

# Where make_photo puts its photographs.
ORIGIN = (40 + 39 / 60 + 57.6 / 3600, -(74 + 17 / 60 + 39.6 / 3600))


def at(east: float, north: float) -> tuple[float, float]:
    """The position this many meters east and north of ORIGIN."""
    latitude = ORIGIN[0] + math.degrees(north / 6_371_000)
    longitude = ORIGIN[1] + math.degrees(east / (6_371_000 * math.cos(math.radians(ORIGIN[0]))))
    return latitude, longitude


def element(
    highway: str, nodes: list[int], points: list[tuple[float, float]], **tags: str
) -> dict[str, Any]:
    """An Overpass way; points are meters east and north of ORIGIN."""
    return {
        "type": "way",
        "nodes": nodes,
        "geometry": [dict(zip(("lat", "lon"), at(*point), strict=True)) for point in points],
        "tags": {"highway": highway, **tags},
    }


# Elm Street runs east and west through ORIGIN and ends 30 m west of it. Oak Avenue crosses
# it 10 m east. A dirt footpath leaves Elm Street 25 m south-east and joins a paved path,
# which reaches Park Road far to the south. Birch Lane runs east and west 300 m north.
NEIGHBORHOOD = [
    element("residential", [1, 2, 3], [(-30, 0), (10, 0), (400, 0)], name="Elm Street"),
    element("residential", [4, 2, 5], [(10, 300), (10, 0), (10, -300)], name="Oak Avenue"),
    element("footway", [6, 7], [(20, -15), (60, -80)], surface="dirt"),
    element("path", [7, 8], [(60, -80), (60, -200)], surface="paved", name="Elm Street"),
    element("residential", [8, 9], [(60, -200), (300, -200)], name="Park Road"),
    element("residential", [10, 11], [(-500, 300), (500, 300)], name="Birch Lane"),
    element("path", [12, 13], [(200, 290), (200, 250)], name="Mill Trail", surface="paved"),
    element("service", [14, 15], [(0, 5), (5, 5)]),  # unnamed: never used for a place
    {"type": "node", "id": 99},
]
AREA = [40.6, -74.4, 40.7, -74.2]


def ways(elements: list[dict[str, Any]] = NEIGHBORHOOD, tmp: Path | None = None) -> list[Way]:
    path = (tmp or Path.cwd()) / "streets.json"
    path.write_text(json.dumps({"elements": elements, "area": AREA}), encoding="utf-8")
    return load_ways(path)[1]


def test_entrance_to_a_footpath_at_a_corner() -> None:
    text = describe(*at(0, 0), 190.0, ways())
    assert text == (
        "Entrance to the dirt footpath to Park Road from the end of Elm Street, looking south"
    )


def without_footpaths() -> list[dict[str, Any]]:
    return [w for w in NEIGHBORHOOD if w.get("tags", {}).get("highway") != "footway"]


def test_corner_without_a_path() -> None:
    assert describe(*at(12, 3), None, ways(without_footpaths())) == "Oak Avenue at Elm Street"


def test_end_of_a_street() -> None:
    assert (
        describe(*at(-28, 0), 90.0, ways(without_footpaths())) == "End of Elm Street, looking east"
    )


def test_side_of_a_street() -> None:
    assert describe(*at(-300, 290), 0.0, ways()) == "Birch Lane, south side, looking north"
    assert describe(*at(-300, 300), None, ways()) == "Birch Lane"


def test_named_path() -> None:
    text = describe(*at(200, 280), 180.0, ways())
    assert (
        text == "Entrance to the Mill Trail (paved path) from Birch Lane, south side, looking south"
    )


def test_far_from_every_street() -> None:
    assert describe(*at(0, 1000), 45.0, ways()) == "40.67499, -74.29433, looking north-east"


def test_compass() -> None:
    assert [compass(d) for d in (0, 22, 23, 180, 337.6, 360, -90)] == [
        "north",
        "north",
        "north-east",
        "south",
        "north",
        "north",
        "west",
    ]


def test_area_around() -> None:
    area = area_around([at(0, 0), at(100, 100)], margin=50)
    assert area.contains(*at(-49, -49))
    assert area.contains(*at(149, 149))
    assert not area.contains(*at(-51, 0))
    assert not Area(0, 0, 1, 1).contains(2, 0.5)


class Response:
    def __init__(self, status: int, body: Any = None) -> None:
        self.status_code = status
        self.body = body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")

    def json(self) -> Any:
        if self.body is None:
            raise ValueError("not JSON")
        return self.body


class Overpass:
    """Stands in for the Overpass API: answers with ``replies`` in turn."""

    def __init__(self, *replies: Response) -> None:
        self.replies = list(replies)
        self.queries: list[str] = []

    def __call__(self, url: str, *, data: dict[str, str], **options: Any) -> Response:
        self.queries.append(data["data"])
        return self.replies.pop(0)


@pytest.fixture
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(places, "RETRY_WAITS", (0.0, 0.0))
    monkeypatch.setattr(time, "sleep", lambda seconds: None)


def serve(monkeypatch: pytest.MonkeyPatch, *replies: Response) -> Overpass:
    fake = Overpass(*replies)
    monkeypatch.setattr(requests, "post", fake)
    return fake


@pytest.mark.usefixtures("no_waiting")
def test_fetch_asks_a_busy_server_again(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = serve(
        monkeypatch, Response(504), Response(429), Response(200, {"elements": NEIGHBORHOOD})
    )
    destination = tmp_path / "work" / "streets.json"
    places.fetch_ways(Area(1, 2, 3, 4), destination, waits=(0.0, 0.0))
    assert len(fake.queries) == 3
    assert "(1,2,3,4)" in fake.queries[0]
    area, found = load_ways(destination)
    assert area == Area(1, 2, 3, 4)
    assert len(found) == 8


@pytest.mark.parametrize("last", [Response(502), Response(200), Response(400, {})])
def test_fetch_failures(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, last: Response) -> None:
    serve(monkeypatch, Response(503), last)
    with pytest.raises(WalkingPathError, match="OpenStreetMap"):
        places.fetch_ways(Area(1, 2, 3, 4), tmp_path / "streets.json", waits=(0.0,))


@pytest.mark.usefixtures("no_waiting")
def test_describe_command(monkeypatch: pytest.MonkeyPatch, run_cli: RunCli, tmp_path: Path) -> None:
    make_photo(tmp_path / "photos" / "a.jpg", heading=190.0)
    make_photo(tmp_path / "photos" / "nowhere.jpg", latitude=None)
    run_cli(["photos", "index"])
    body = {"elements": NEIGHBORHOOD}
    fake = serve(monkeypatch, Response(200, body), Response(200, body))

    result = run_cli(["photos", "describe"])

    assert "a.jpg: Entrance to the dirt footpath to Park Road" in result
    assert "nowhere.jpg" not in result
    assert "OpenStreetMap contributors" in result
    assert (work_dir() / "streets.json").exists()
    with project_database() as database:
        photo = database.photograph("a.jpg")
        assert photo.heading == 190.0
        assert database.descriptions()[photo.id].endswith("looking south")
        database.save_description(photo.id, "By the big oak", edited=True)

    # The streets are kept, and so are descriptions written by hand.
    assert "kept 'By the big oak'" in run_cli(["photos", "describe"])
    assert len(fake.queries) == 1
    assert "looking south" in run_cli(["photos", "describe", "--redescribe", "--refresh"])
    assert len(fake.queries) == 2


def test_describe_without_positions(run_cli: RunCli, tmp_path: Path) -> None:
    make_photo(tmp_path / "photos" / "nowhere.jpg", latitude=None)
    run_cli(["photos", "index"])
    assert run_cli(["photos", "describe"]).startswith("No photographs with a GPS position")


def test_clearing_a_description(run_cli: RunCli, tmp_path: Path) -> None:
    make_photo(tmp_path / "photos" / "a.jpg")
    run_cli(["photos", "index"])
    with project_database() as database:
        photo = database.photograph("a.jpg")
        database.save_description(photo.id, "  Somewhere  ", edited=True)
        assert database.descriptions() == {photo.id: "Somewhere"}
        assert database.description_edited(photo.id)
        database.save_description(photo.id, " ", edited=True)
        assert database.descriptions() == {}
        assert not database.description_edited(photo.id)
