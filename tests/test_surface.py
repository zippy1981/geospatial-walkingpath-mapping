"""Tests for the road surface, placing bollards on paved ground, and estimated sizes."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tests.conftest import RunCli
from tests.test_signs import FakeModels, models  # noqa: F401
from walkingpath_mapping.bollards import CLEAR_GAP, INCH, SOURCE4_4536RT
from walkingpath_mapping.camera import Camera
from walkingpath_mapping.composition import Placement, gaps
from walkingpath_mapping.detection import Detection
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import save_mask
from walkingpath_mapping.layout import allowed, run_at, suggest_row, target_ground
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.signs import photo_files
from walkingpath_mapping.sizes import (
    BAD,
    GOOD,
    bollard_measures,
    draw_measures,
    length,
    photo_measures,
    road_measure,
    sign_measures,
    sizes_layer,
)
from walkingpath_mapping.surface import Surface, Surfaces, classify, find_surfaces, sign_foot

CAMERA = Camera(width=1000, height=1000, focal_length=800, eye_height=1.4, horizon=0.35)


def ground_mask(left: float, right: float, near: float, far: float) -> np.ndarray:
    """Return a mask of a rectangle on the ground, given in meters."""
    mask = np.zeros((CAMERA.height, CAMERA.width), dtype=np.bool_)
    for row in range(CAMERA.height):
        for column in range(0, CAMERA.width, 4):
            spot = CAMERA.ground((column + 2, row + 0.5))
            if spot and left <= spot[0] <= right and near <= spot[1] <= far:
                mask[row, column : column + 4] = True
    return mask


@pytest.fixture(scope="module")
def road() -> Surfaces:
    """A 12 foot asphalt road 3 to 6 meters ahead, with gravel beyond it."""
    paved = ground_mask(-1.8288, 1.8288, 3, 6)
    unpaved = ground_mask(-5, 5, 6, 15)
    return Surfaces(paved, unpaved & ~paved)


def test_overlapping_areas_go_to_the_best_word() -> None:
    class Models(FakeModels):
        def detect_words(self, image, words, threshold):  # type: ignore[no-untyped-def]
            return [
                Detection("asphalt", 0.5, (0, 60, 100, 100)),
                Detection("gravel", 0.3, (0, 0, 100, 80)),
                Detection("grass", 0.6, (0, 0, 20, 100)),
            ]

    found, surfaces = find_surfaces(Image.new("RGB", (100, 100)), Models())
    assert len(found) == 3
    assert surfaces.paved[70, 50]
    assert not surfaces.unpaved[70, 50]
    assert surfaces.unpaved[30, 50]
    assert not surfaces.road[50, 10]  # grass

    class Nothing(FakeModels):
        def detect_words(self, image, words, threshold):  # type: ignore[no-untyped-def]
            return []

    _, empty = find_surfaces(Image.new("RGB", (10, 10)), Nothing())
    assert not empty.road.any()


def test_sign_foot() -> None:
    face = np.zeros((100, 100), dtype=np.bool_)
    post = face.copy()
    face[10:30, 40:60] = True
    post[30:80, 48:52] = True
    post[5:8, 5:8] = True  # a speck, ignored
    assert sign_foot(face, post) == (49.5, 79.0)
    assert sign_foot(face, np.zeros_like(post)) == (49.5, 29.0)
    assert sign_foot(np.zeros_like(face), np.zeros_like(post)) is None


def test_classify(road: Surfaces) -> None:
    on_gravel = CAMERA.project(2.5, 8, 0)
    on_asphalt = CAMERA.project(0, 4, 0)
    label, score = classify(road, on_gravel)
    assert label is Surface.UNPAVED
    assert 0.5 < score <= 1
    assert classify(road, on_asphalt)[0] is Surface.PAVED
    # Without a sign: the road nearest where the photographer stood.
    assert classify(road, None)[0] is Surface.PAVED
    nothing = Surfaces(np.zeros_like(road.paved), np.zeros_like(road.paved))
    assert classify(nothing, on_gravel) == (Surface.UNKNOWN, 0.0)


def test_only_paved_ground_for_a_sign_on_gravel(road: Surfaces) -> None:
    gravel = CAMERA.project(0, 10, 0)
    asphalt = CAMERA.project(0, 4, 0)
    assert not allowed(road, Surface.UNPAVED, gravel)
    assert allowed(road, Surface.UNPAVED, asphalt)
    assert allowed(road, Surface.PAVED, gravel)
    assert allowed(None, Surface.UNPAVED, gravel)
    assert allowed(road, Surface.UNPAVED, (-5, 5000))  # off the picture is clamped


def test_suggested_row_crosses_the_paved_road(road: Surfaces) -> None:
    sign = CAMERA.project(2.5, 8, 0)  # on the gravel
    row = suggest_row(CAMERA, road, Surface.UNPAVED, sign, SOURCE4_4536RT, CLEAR_GAP)
    feet = [CAMERA.ground((p.x * CAMERA.width, p.y * CAMERA.height)) for p in row]
    assert all(f is not None and 3 <= f[1] <= 6 for f in feet)  # on the asphalt
    assert len(row) == 4  # 12 feet across, no gap over 48 inches
    clear = gaps(CAMERA, SOURCE4_4536RT, row)
    assert max(clear) <= CLEAR_GAP + 1e-6
    assert min(clear) > 36 * INCH
    # The outer bollards stand at the edges, with nothing to get around them.
    xs = sorted(f[0] for f in feet if f)
    radius = SOURCE4_4536RT.diameter / 2
    assert xs[0] - radius == pytest.approx(-1.8288, abs=0.05)
    assert xs[-1] + radius == pytest.approx(1.8288, abs=0.05)
    # A narrower gap needs more bollards.
    assert len(suggest_row(CAMERA, road, Surface.PAVED, None, SOURCE4_4536RT, 0.9)) > 4


def test_no_paved_ground(road: Surfaces) -> None:
    gravel_only = Surfaces(np.zeros_like(road.paved), road.unpaved)
    with pytest.raises(WalkingPathError, match="No paved ground"):
        suggest_row(CAMERA, gravel_only, Surface.UNPAVED, None, SOURCE4_4536RT, CLEAR_GAP)
    # If the sign isn't by gravel, any road will do.
    assert (target_ground(gravel_only, Surface.UNKNOWN) == gravel_only.road).all()
    assert suggest_row(CAMERA, gravel_only, Surface.UNKNOWN, None, SOURCE4_4536RT, CLEAR_GAP)
    # Specks are ignored; a strip narrower than a bollard is too narrow.
    speck = np.zeros_like(road.paved)
    speck[900, 500] = True
    with pytest.raises(WalkingPathError, match="No paved ground"):
        suggest_row(CAMERA, Surfaces(speck, speck & False), Surface.PAVED, None, SOURCE4_4536RT, 1)
    strip = np.zeros_like(road.paved)
    strip[600:, 495:515] = True
    with pytest.raises(WalkingPathError, match="too narrow"):
        suggest_row(CAMERA, Surfaces(strip, strip & False), Surface.PAVED, None, SOURCE4_4536RT, 1)


def test_a_narrow_path_gets_one_bollard() -> None:
    path = ground_mask(-0.5, 0.5, 2, 8)  # 39 inches: two would leave less than 36 between
    row = suggest_row(
        CAMERA, Surfaces(path, path & False), Surface.PAVED, None, SOURCE4_4536RT, CLEAR_GAP
    )
    assert len(row) == 1
    foot = CAMERA.ground((row[0].x * CAMERA.width, row[0].y * CAMERA.height))
    assert foot is not None
    assert foot[0] == pytest.approx(0, abs=0.05)


def test_run_at() -> None:
    row = np.zeros((1, 20), dtype=np.bool_)
    assert run_at(row, 0, 5) is None
    row[0, 2:5] = row[0, 10:15] = True
    assert run_at(row, 0, 3) == (2, 4)
    assert run_at(row, 0, 8) == (10, 14)
    assert run_at(row, 0, 19) == (10, 14)


def test_lengths() -> None:
    assert length(4.5 * INCH) == "4.5 in"
    assert length(48 * INCH) == "48 in"
    assert length(144 * INCH) == "12 ft 0 in"
    assert length(100 * INCH) == "8 ft 4 in"


def test_road_and_bollard_sizes(road: Surfaces) -> None:
    foot = CAMERA.project(0, 4, 0)
    (width,) = road_measure(CAMERA, road, foot)
    assert width.text.startswith("Road ≈ 12 ft")
    assert road_measure(CAMERA, Surfaces(road.paved & False, road.paved & False), foot) == []

    def at(x: float, collapsed: bool = False) -> Placement:
        u, v = CAMERA.project(x, 4, 0)
        return Placement(u / CAMERA.width, v / CAMERA.height, collapsed=collapsed)

    diameter = SOURCE4_4536RT.diameter
    good, wide = 48 * INCH + diameter, 60 * INCH + diameter
    row = [at(0), at(good), at(good + wide, collapsed=True)]
    measures = bollard_measures(CAMERA, SOURCE4_4536RT, row, CLEAR_GAP)
    texts = [m.text for m in measures]
    assert texts.count("35.5 in") == 2  # not the collapsed one
    assert "⌀ 4.5 in" in texts
    gap_colors = {m.text: m.color for m in measures if m.color in (GOOD, BAD)}
    assert gap_colors == {"48 in": GOOD, "60 in": BAD}
    narrow = bollard_measures(CAMERA, SOURCE4_4536RT, [at(0), at(30 * INCH + diameter)], 1.2)
    assert narrow[-1].color == BAD


def test_sign_sizes() -> None:
    """A 24 inch sign, 1.5 m up, 4 m away, measures as that."""

    def row(z: float) -> int:
        return round(CAMERA.project(0, 4, z)[1])

    def column(x: float) -> int:
        return round(CAMERA.project(x, 4, 1.8)[0])

    face = np.zeros((1000, 1000), dtype=np.bool_)
    post = face.copy()
    face[row(1.5 + 0.6096) : row(1.5), column(-0.3048) : column(0.3048)] = True
    post[row(1.5) : row(0), 495:505] = True
    wide, high, bottom = (m.text for m in sign_measures(CAMERA, face, post))
    assert wide in ("Sign ≈ 24 in wide", "Sign ≈ 23.9 in wide")
    assert high == "≈ 24 in high"
    assert bottom == "Bottom ≈ 59.1 in up"  # 1.5 m
    assert sign_measures(CAMERA, np.zeros_like(face), post) == []
    # Without a post, the sign's height above the ground is unknown.
    assert sign_measures(CAMERA, face, np.zeros_like(post)) == []


def test_drawing_sizes(road: Surfaces) -> None:
    measures = road_measure(CAMERA, road, CAMERA.project(0, 4, 0))
    assert measures
    layer = sizes_layer((1000, 1000), measures)
    assert layer.mode == "RGBA"
    assert layer.getchannel("A").getbbox()
    small = draw_measures(Image.new("RGB", (500, 500), "gray"), measures, 0.5)
    assert small.size == (500, 500)
    assert np.asarray(small)[..., :3].std() > 0


def test_photo_measures(run_cli: RunCli, models: FakeModels, tmp_path: Path) -> None:  # noqa: F811
    run_cli(["signs", "process", "--inpainter", "telea"])
    with project_database() as database:
        photo = database.photograph("a.jpg")
    camera = Camera(160, 120, 130, 1.4, 0.3)
    files = photo_files(photo, work_dir())
    texts = [m.text for m in photo_measures(camera, files, SOURCE4_4536RT, [], CLEAR_GAP)]
    assert any(t.startswith("Road") for t in texts)
    assert any(t.startswith("Sign") for t in texts)
    empty = photo_files(photo, tmp_path / "elsewhere")
    assert photo_measures(camera, empty, SOURCE4_4536RT, [], CLEAR_GAP) == []


def test_surface_command(run_cli: RunCli, models: FakeModels) -> None:  # noqa: F811
    # Before the sign is found, it's the road where the photographer stood: the asphalt.
    assert run_cli(["signs", "surface"]) == "a.jpg: paved"
    assert models.surface_calls == 1
    # Finding the sign decides again, from the ground it stands on, without the models.
    run_cli(["signs", "process", "--inpainter", "telea"])
    assert run_cli(["signs", "surface", "a.jpg"]) == "a.jpg: unpaved"
    assert models.surface_calls == 1
    with project_database() as database:
        database.save_surface(1, "paved", 1.0, edited=True)
    run_cli(["signs", "process", "--inpainter", "telea", "--redetect"][:4])
    assert run_cli(["signs", "surface"]) == "a.jpg: paved"
    assert run_cli(["signs", "surface", "--redetect"]) == "a.jpg: unpaved"
    assert models.surface_calls == 2


def test_edited_surface_masks_are_kept(run_cli: RunCli, models: FakeModels) -> None:  # noqa: F811
    run_cli(["signs", "process", "--inpainter", "telea"])
    with project_database() as database:
        photo = database.photograph("a.jpg")
        files = photo_files(photo, work_dir())
        everything = np.ones((120, 160), dtype=np.bool_)
        save_mask(everything, files.surface(Surface.PAVED))
        database.record_mask(photo.id, "paved", files.surface(Surface.PAVED), edited=True)
        # Edited surface masks don't count as edited sign masks.
        assert not database.has_edited_masks(photo.id, ["face", "post", "hardware"])
    run_cli(["signs", "process", "--inpainter", "telea", "--redetect"][:4])
    surfaces = files.surfaces()
    assert surfaces is not None
    assert surfaces.paved.all()
    assert models.surface_calls == 1
    run_cli(["signs", "process", "--inpainter", "telea", "--redetect"])
    surfaces = files.surfaces()
    assert surfaces is not None
    assert not surfaces.paved.all()
    assert models.surface_calls == 2
