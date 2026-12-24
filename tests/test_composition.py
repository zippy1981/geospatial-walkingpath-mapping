"""Tests for placing bollards and combining them with a photograph."""

import sqlite3
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pytest
from PIL import ExifTags, Image

from tests.conftest import RunCli
from tests.photo_factory import make_photo
from tests.test_bollards import fake_blender  # noqa: F401
from walkingpath_mapping.camera import HORIZON
from walkingpath_mapping.composition import (
    LABEL,
    Layer,
    Scene,
    default_scene,
    flatten,
    load_placements,
    load_scene,
    matching_light,
    photo_camera,
)
from walkingpath_mapping.database import Status, open_database
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import save_mask
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.signs import MaskType, photo_files
from walkingpath_mapping.surface import Surface

pytestmark = pytest.mark.usefixtures("fake_blender")
YELLOW = (244, 169, 0)


@pytest.fixture
def photo_name(run_cli: RunCli, tmp_path: Path) -> str:
    make_photo(tmp_path / "photos" / "a.jpg", size=(600, 800), color="white")
    run_cli(["photos", "index"])
    return "a.jpg"


def preview(tmp_path: Path) -> Image.Image:
    (path,) = [
        p for p in (tmp_path / "output" / "previews").glob("a-*.jpg") if "collapsed" not in p.name
    ]
    with Image.open(path) as image:
        image.load()
    return image


def is_yellow(image: Image.Image, x: int, y: int) -> bool:
    pixel = np.asarray(image)[y, x].astype(int)
    return bool(np.abs(pixel - YELLOW).max() < 25)


def test_place_draws_and_saves_bollards(run_cli: RunCli, photo_name: str, tmp_path: Path) -> None:
    result = run_cli(["bollards", "place", photo_name, "0.3", "0.8", "0.7", "0.7"])
    assert result.startswith("Placed 2 bollards in a.jpg")
    image = preview(tmp_path)
    assert image.size == (600, 800)
    assert is_yellow(image, 180, 620)
    assert is_yellow(image, 420, 540)
    assert not is_yellow(image, 300, 620)
    assert LABEL in image.getexif()[ExifTags.Base.ImageDescription]
    assert not image.getexif().get_ifd(ExifTags.IFD.GPSInfo)
    with project_database() as database:
        placements = load_placements(database, database.photograph("1"))
    # From back to front.
    assert [(p.x, p.y) for p in placements] == [(0.7, 0.7), (0.3, 0.8)]


def test_rows_are_evenly_spaced_on_the_ground(run_cli: RunCli, photo_name: str) -> None:
    run_cli(["bollards", "place", photo_name, "0.2", "0.9", "0.7", "0.6", "--count", "4"])
    with project_database() as database:
        photo = database.photograph("1")
        camera = photo_camera(photo, load_scene(database, photo, photo_files(photo, work_dir())))
        feet = [camera.ground((p.x * 600, p.y * 800)) for p in load_placements(database, photo)]
    gaps = np.linalg.norm(np.diff(np.array(feet), axis=0), axis=1)
    assert len(gaps) == 3
    assert gaps == pytest.approx([gaps[0]] * 3, rel=1e-3)


def test_changes_need_a_new_review(run_cli: RunCli, photo_name: str) -> None:
    with project_database() as database:
        database.set_status(1, Status.APPROVED)
    arguments = ["bollards", "place", photo_name, "0.5", "0.8", "--horizon", "0.3"]
    run_cli([*arguments, "--eye-height", "1.6"])
    with project_database() as database:
        photo = database.photograph("1")
        scene = load_scene(database, photo, photo_files(photo, work_dir()))
    assert photo.processing_status is Status.AWAITING_REVIEW
    assert (scene.horizon, scene.eye_height) == (0.3, 1.6)


def test_foreground_stays_in_front(run_cli: RunCli, photo_name: str, tmp_path: Path) -> None:
    run_cli(["bollards", "place", photo_name, "0.5", "0.8"])
    assert is_yellow(preview(tmp_path), 300, 600)
    with project_database() as database:
        files = photo_files(database.photograph("1"), work_dir())
    mask = np.zeros((800, 600), dtype=np.bool_)
    mask[:610] = True
    save_mask(mask, files.foreground)
    assert run_cli(["bollards", "render"]).startswith("Rendered 1")
    assert not is_yellow(preview(tmp_path), 300, 600)
    assert is_yellow(preview(tmp_path), 300, 625)


def test_uses_the_photograph_without_signs(
    run_cli: RunCli, photo_name: str, tmp_path: Path
) -> None:
    with project_database() as database:
        files = photo_files(database.photograph("1"), work_dir())
    files.directory.mkdir(parents=True)
    Image.new("RGB", (600, 800), "blue").save(files.inpainted)
    run_cli(["bollards", "render", "1"])
    assert np.asarray(preview(tmp_path))[10, 10].tolist() == pytest.approx([0, 0, 254], abs=3)


def test_default_scene_uses_the_sign(run_cli: RunCli, photo_name: str) -> None:
    with project_database() as database:
        photo = database.photograph("1")
    files = photo_files(photo, work_dir())
    assert default_scene(photo, files).horizon == HORIZON
    face = np.zeros((800, 600), dtype=np.bool_)
    post = face.copy()
    face[300:400, 250:350] = True
    post[400:620, 295:305] = True
    save_mask(face, files.mask(MaskType.FACE))
    save_mask(post, files.mask(MaskType.POST))
    assert default_scene(photo, files).horizon not in (HORIZON, 0)


@pytest.mark.parametrize(
    "arguments", [["0.5", "1.5"], ["0.5", "0.8", "--count", "3"], ["0.5", "0.1"]]
)
def test_invalid_positions(run_cli: RunCli, photo_name: str, arguments: list[str]) -> None:
    with pytest.raises(WalkingPathError):
        run_cli(["bollards", "place", photo_name, *arguments])


def test_flatten_applies_opacity() -> None:
    base = Image.new("RGB", (100, 100), "white")
    black = Image.new("RGBA", (20, 20), "black")
    result = flatten(base, [Layer("Shadows", "Shadow", black, (40, 10), 0.5)])
    assert result.getpixel((50, 20)) == pytest.approx((127, 127, 127), abs=2)
    assert result.getpixel((10, 20)) == (255, 255, 255)


def test_light_matches_the_photograph() -> None:
    def sky(color: tuple[int, int, int]) -> float:
        return matching_light(Image.new("RGB", (100, 100), color)).sky

    assert sky((118, 118, 118)) == pytest.approx(1, abs=0.02)  # an 18% gray card
    assert sky((75, 75, 75)) == pytest.approx(0.39, abs=0.03)
    assert sky((0, 0, 0)) == 0.15


def test_collapsed_preview(run_cli: RunCli, photo_name: str, tmp_path: Path) -> None:
    run_cli(["bollards", "place", photo_name, "0.5", "0.8"])
    previews = tmp_path / "output" / "previews"
    (collapsed,) = previews.glob("a-*-collapsed.jpg")
    with project_database() as database:
        photo = database.photograph(photo_name)
        database.save_composition(photo.id, {"light": {}}, [], "x")
    run_cli(["bollards", "render", photo_name])
    assert not collapsed.exists()  # no bollards, so nothing to collapse


def test_suggest(run_cli: RunCli, photo_name: str) -> None:
    with pytest.raises(WalkingPathError, match="signs surface"):
        run_cli(["bollards", "suggest", photo_name])
    with project_database() as database:
        photo = database.photograph(photo_name)
        files = photo_files(photo, work_dir())
        paved = np.zeros((800, 600), dtype=np.bool_)
        paved[650:] = True
        save_mask(paved, files.surface(Surface.PAVED))
        save_mask(np.zeros_like(paved), files.surface(Surface.UNPAVED))
        database.save_surface(photo.id, "paved", 1.0)
    assert run_cli(["bollards", "suggest", photo_name]).startswith("Placed ")
    with project_database() as database:
        row = load_placements(database, photo)
        assert len(row) >= 2
        assert all(p.y > 0.8 for p in row)
        assert database.bollard_model(photo.id) == "Source 4 4536RT"


def test_old_databases_are_upgraded(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE bollard_placements (id INTEGER PRIMARY KEY, photograph_id INTEGER, "
            "bollard_model TEXT, x REAL, y REAL, scale REAL, rotation REAL, z_order INTEGER)"
        )
        connection.execute(
            "INSERT INTO bollard_placements VALUES (1, 1, 'TrafficGuard RP3504', 0.5, 0.8, 1, 0, 0)"
        )
    connection.close()
    with open_database(path) as database:
        assert database.placements(1)[0]["collapsed"] is False
        assert database.bollard_model(1) == "TrafficGuard RP3504"
        assert database.bollard_model(2) is None
    with open_database(path) as database:  # and only once
        assert database.surface(1) is None


def test_old_scenes_get_the_configured_gap(run_cli: RunCli, photo_name: str) -> None:
    with project_database() as database:
        photo = database.photograph(photo_name)
        files = photo_files(photo, work_dir())
        old = {k: v for k, v in asdict(Scene()).items() if k != "clear_gap"}
        database.save_composition(photo.id, old, [], "x")
        assert load_scene(database, photo, files).clear_gap == pytest.approx(1.2192)
