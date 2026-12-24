"""Describe where a photograph was taken from the streets and paths around it (see ADR 0027).

The streets and paths come from OpenStreetMap through the Overpass API, once for the area
around all the photographs, and are kept in a file so describing again needs no network.
"""

import json
import math
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

import requests

from walkingpath_mapping.errors import WalkingPathError

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# The public Overpass servers are often busy; wait this long, in seconds, between tries.
RETRY_WAITS = (5.0, 20.0)
CREDIT = "© OpenStreetMap contributors"
# How far around the photographs to fetch, in meters.
MARGIN = 400
# A street this close is the one the photograph was taken from.
STREET_NEAR = 60
# A dead end or a corner this close is where the photograph was taken.
END_NEAR = 40
CORNER_NEAR = 30
# A path that starts this close is the one the photograph shows the entrance to.
ENTRANCE_NEAR = 40
STREETS = frozenset(
    {
        "motorway",
        "trunk",
        "primary",
        "secondary",
        "tertiary",
        "unclassified",
        "residential",
        "living_street",
        "service",
    }
)
PATHS = {
    "footway": "footpath",
    "path": "path",
    "pedestrian": "pedestrian way",
    "cycleway": "bike path",
    "bridleway": "bridle path",
    "track": "track",
    "steps": "steps",
}
SURFACES = frozenset(
    {"asphalt", "concrete", "paved", "unpaved", "dirt", "gravel", "grass", "ground", "wood"}
)
COMPASS = (
    "north",
    "north-east",
    "east",
    "south-east",
    "south",
    "south-west",
    "west",
    "north-west",
)
_EARTH = 6_371_000.0

type Point = tuple[float, float]


@dataclass(frozen=True)
class Way:
    """A street or path: OpenStreetMap node ids and their positions, in degrees."""

    highway: str
    name: str | None
    surface: str | None
    nodes: tuple[int, ...]
    points: tuple[Point, ...]  # (latitude, longitude)

    @property
    def is_street(self) -> bool:
        """Cars use it. A path named after a street is still a path."""
        return self.highway in STREETS

    @property
    def is_path(self) -> bool:
        """People walk or ride along it."""
        return self.highway in PATHS


@dataclass(frozen=True)
class Area:
    """A box in degrees: south, west, north, east."""

    south: float
    west: float
    north: float
    east: float

    def contains(self, latitude: float, longitude: float) -> bool:
        """Whether the position is inside the box."""
        return self.south <= latitude <= self.north and self.west <= longitude <= self.east


def area_around(positions: Iterable[Point], margin: float = MARGIN) -> Area:
    """Return the box around the positions, widened by ``margin`` meters on every side."""
    latitudes, longitudes = zip(*positions, strict=True)
    middle = math.radians((min(latitudes) + max(latitudes)) / 2)
    dlat = math.degrees(margin / _EARTH)
    dlon = dlat / max(math.cos(middle), 0.01)
    return Area(
        min(latitudes) - dlat, min(longitudes) - dlon, max(latitudes) + dlat, max(longitudes) + dlon
    )


def fetch_ways(
    area: Area, destination: Path, url: str = OVERPASS_URL, waits: Iterable[float] = RETRY_WAITS
) -> None:
    """Download the streets and paths in the area from OpenStreetMap into a file.

    A busy server (429 or 5xx) is asked again after each of ``waits`` seconds.
    """
    box = f"{area.south},{area.west},{area.north},{area.east}"
    query = f"[out:json][timeout:90];way[highway]({box});out body geom;"
    pauses = [*waits, None]
    for pause in pauses:
        try:
            response = requests.post(
                url,
                data={"data": query},
                headers={"User-Agent": "walkingpath-mapping"},
                timeout=120,
            )
            busy = response.status_code == 429 or response.status_code >= 500
            if busy and pause is not None:
                time.sleep(pause)
                continue
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            break
        except (requests.RequestException, ValueError) as exc:
            raise WalkingPathError(f"Couldn't get the streets from OpenStreetMap: {exc}") from exc
    result["area"] = [area.south, area.west, area.north, area.east]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result), encoding="utf-8")


def load_ways(path: Path) -> tuple[Area, list[Way]]:
    """Read a file written by ``fetch_ways``."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    ways = []
    for element in data.get("elements", []):
        tags = element.get("tags", {})
        geometry = element.get("geometry") or []
        if element.get("type") != "way" or len(geometry) < 2 or "highway" not in tags:
            continue
        ways.append(
            Way(
                highway=tags["highway"],
                name=tags.get("name"),
                surface=tags.get("surface"),
                nodes=tuple(element["nodes"]),
                points=tuple((point["lat"], point["lon"]) for point in geometry),
            )
        )
    return Area(*data["area"]), ways


class _Plane:
    """Meters east and north of a position; close enough to flat over a neighborhood."""

    def __init__(self, origin: Point) -> None:
        self.origin = origin
        self.scale = math.cos(math.radians(origin[0]))

    def __call__(self, point: Point) -> Point:
        return (
            math.radians(point[1] - self.origin[1]) * _EARTH * self.scale,
            math.radians(point[0] - self.origin[0]) * _EARTH,
        )


def _nearest_on(way: Way, plane: _Plane) -> tuple[float, Point]:
    """Distance from the plane's origin to the way, and the way's nearest point."""
    best: tuple[float, Point] = (math.inf, (0.0, 0.0))
    points = [plane(point) for point in way.points]
    for (ax, ay), (bx, by) in pairwise(points):
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length))
        nearest = (ax + t * dx, ay + t * dy)
        best = min(best, (math.hypot(*nearest), nearest))
    return best


def compass(degrees: float) -> str:
    """The nearest of eight compass directions."""
    return COMPASS[round(degrees % 360 / 45) % 8]


def _bearing(vector: Point) -> float:
    return math.degrees(math.atan2(vector[0], vector[1])) % 360


def _path_kind(way: Way, street_names: set[str]) -> str:
    kind = PATHS[way.highway]
    surface = way.surface if way.surface in SURFACES else None
    name = way.name if way.name and way.name not in street_names else None
    words = [w for w in (surface, kind) if w]
    return f"{name} ({' '.join(words)})" if name else " ".join(words)


def _destination(start: Way, ways: list[Way], skip: set[str]) -> str | None:
    """The first named street or path reached by following the paths joined to ``start``."""
    queue = deque([start])
    seen = {id(start)}
    while queue:
        way = queue.popleft()
        if way.name and way.name not in skip:
            return way.name
        joints = set(way.nodes)
        for other in ways:
            if id(other) in seen or not joints & set(other.nodes):
                continue
            seen.add(id(other))
            if other.is_path:
                queue.append(other)
            elif other.name and other.name not in skip:
                return other.name
    return None


def describe(latitude: float, longitude: float, heading: float | None, ways: list[Way]) -> str:
    """Describe where a photograph was taken, such as "Entrance to the dirt footpath from
    the end of Garden Street, looking north-west".
    """
    plane = _Plane((latitude, longitude))
    streets = sorted(
        ((*_nearest_on(way, plane), way) for way in ways if way.is_street and way.name),
        key=lambda item: item[0],
    )
    looking = f", looking {compass(heading)}" if heading is not None else ""
    if not streets or streets[0][0] > STREET_NEAR:
        return f"{latitude:.5f}, {longitude:.5f}{looking}"
    distance, nearest, street = streets[0]
    name = street.name or ""
    others = [way for way in ways if way.is_street and way.name]

    def joined(node: int) -> bool:
        return any(node in other.nodes for other in others if other is not street)

    dead_ends = [
        plane(point)
        for node, point in (
            (street.nodes[0], street.points[0]),
            (street.nodes[-1], street.points[-1]),
        )
        if not joined(node)
    ]
    corner = next(
        (
            other.name
            for d, _, other in streets[1:]
            if d <= CORNER_NEAR and other.name != name and set(other.nodes) & set(street.nodes)
        ),
        None,
    )
    if any(math.hypot(*end) <= END_NEAR for end in dead_ends):
        place = f"the end of {name}"
    elif corner:
        place = f"{name} at {corner}"
    elif distance > 3:
        place = f"{name}, {compass(_bearing((-nearest[0], -nearest[1])))} side"
    else:
        place = name
    entrances = sorted(
        (
            (math.hypot(*plane(way.points[index])), way)
            for way in ways
            if way.is_path
            for index in (0, -1)
        ),
        key=lambda item: item[0],
    )
    if entrances and entrances[0][0] <= ENTRANCE_NEAR:
        path = entrances[0][1]
        street_names = {name, corner or ""}
        leads = _destination(path, ways, street_names)
        towards = f" to {leads}" if leads and leads != path.name else ""
        return f"Entrance to the {_path_kind(path, street_names)}{towards} from {place}{looking}"
    return f"{place.removeprefix('the ')[0].upper()}{place.removeprefix('the ')[1:]}{looking}"
