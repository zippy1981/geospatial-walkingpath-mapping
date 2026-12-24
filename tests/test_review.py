"""Tests for the review app."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

import walkingpath_mapping
from tests.conftest import RunCli
from tests.photo_factory import make_photo
from tests.test_bollards import fake_blender  # noqa: F401
from walkingpath_mapping.bollards import TRAFFICGUARD_RP3504
from walkingpath_mapping.composition import Placement, load_placements, load_scene, photo_camera
from walkingpath_mapping.database import Photograph, Status
from walkingpath_mapping.detection import Detection, save_detections
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import load_mask
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.review import (
    draw_on_mask,
    with_detections,
    with_masks,
    with_outlines,
)
from walkingpath_mapping.signs import MaskType, photo_files

PAGE = Path(walkingpath_mapping.__file__).with_name("review_app.py")


class Clicks:
    """Stands in for the clickable picture, which only works in a browser."""

    def __init__(self) -> None:
        self.next: dict[str, float] | None = None

    def __call__(self, image: Image.Image, **options: Any) -> dict[str, float] | None:
        spot, self.next = self.next, None
        return spot and {**spot, "width": 100, "height": 100}


@pytest.fixture
def clicks(monkeypatch: pytest.MonkeyPatch) -> Clicks:
    fake = Clicks()
    monkeypatch.setattr("streamlit_image_coordinates.streamlit_image_coordinates", fake)
    return fake


@pytest.fixture
def photo(run_cli: RunCli, tmp_path: Path) -> Photograph:
    make_photo(tmp_path / "photos" / "a.jpg", size=(300, 400))
    run_cli(["photos", "index"])
    with project_database() as database:
        return database.photograph("a.jpg")


def open_app(page: str | None = None) -> AppTest:
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    if page:
        app.session_state["page"] = page
    app.run()
    assert not app.exception
    return app


def press(app: AppTest, label: str) -> None:
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception


def saved(photo: Photograph) -> list[Placement]:
    with project_database() as database:
        return load_placements(database, photo)


def test_without_photographs() -> None:
    assert "photos index" in open_app().info[0].value


def test_approve_and_reject(photo: Photograph) -> None:
    app = open_app()
    for button, status in (("Approve", Status.APPROVED), ("Reject", Status.REJECTED)):
        press(app, button)
        with project_database() as database:
            assert database.photograph("a.jpg").processing_status is status


def test_photo_link_from_the_map(photo: Photograph, run_cli: RunCli, tmp_path: Path) -> None:
    second = make_photo(tmp_path / "photos" / "b.jpg", color="red", taken="2026:12:24 08:00:00")
    run_cli(["photos", "index"])
    with project_database() as database:
        wanted = database.photograph(second.name).id
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.query_params["photo"] = str(wanted)
    app.run()
    assert app.sidebar.selectbox[0].value == wanted


@pytest.mark.usefixtures("fake_blender")
def test_place_move_space_and_remove_bollards(photo: Photograph, clicks: Clicks) -> None:
    app = open_app("Bollards")
    for x in (20.0, 80.0):
        clicks.next = {"x": x, "y": 80}
        app.run()
    assert [(p.x, p.y) for p in saved(photo)] == [(0.2, 0.8), (0.8, 0.8)]

    clicks.next = {"x": 50, "y": 5}
    app.run()
    assert "horizon" in app.warning[0].value

    app.number_input[0].set_value(3)
    press(app, "Space evenly")
    assert [round(p.x, 2) for p in saved(photo)] == [0.2, 0.5, 0.8]

    app.main.selectbox[0].select("Bollard 2").run()
    clicks.next = {"x": 50, "y": 90}
    app.run()
    assert (0.5, 0.9) in [(p.x, p.y) for p in saved(photo)]

    app.main.selectbox[0].select("Bollard 1").run()
    press(app, "Remove this bollard")
    assert len(saved(photo)) == 2

    press(app, "Render")
    assert app.success


def test_scene_is_saved(photo: Photograph, clicks: Clicks) -> None:
    app = open_app("Bollards")
    next(s for s in app.slider if s.label.startswith("Horizon")).set_value(0.3).run()
    assert not app.exception
    with project_database() as database:
        assert load_scene(database, photo, photo_files(photo, work_dir())).horizon == 0.3


def test_edit_and_undo_masks(photo: Photograph, clicks: Clicks) -> None:
    app = open_app("Signs")
    app.radio[2].set_value("Rectangle").run()
    clicks.next = {"x1": 10, "y1": 10, "x2": 50, "y2": 50}
    app.run()
    assert not app.exception
    files = photo_files(photo, work_dir())
    assert load_mask(files.mask(MaskType.FACE))[100, 100]
    with project_database() as database:
        assert database.has_edited_masks(photo.id)

    app.radio[3].set_value("telea").run()
    press(app, "Remove signs")
    assert files.inpainted.exists()

    press(app, "Undo last change")
    assert not load_mask(files.mask(MaskType.FACE)).any()


def test_foreground_mask(photo: Photograph, clicks: Clicks) -> None:
    app = open_app("Signs")
    app.radio[0].set_value("Foreground (stays in front of bollards)").run()
    clicks.next = {"x1": 50, "y1": 10, "x2": 50, "y2": 90}
    app.run()
    assert load_mask(photo_files(photo, work_dir()).foreground)[200, 150]


def test_errors_are_shown(photo: Photograph, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: None)
    app = open_app()
    press(app, "Export GIMP file")
    assert "GIMP 3 was not found" in app.error[0].value
    press(app, "Update map")
    assert app.success[0].value.startswith("Mapped 1 of 1")


def test_draw_on_mask() -> None:
    empty = np.zeros((100, 200), dtype=np.bool_)
    box = draw_on_mask(empty, "Rectangle", (0.1, 0.1), (0.5, 0.5), thickness=0, add=True)
    assert box[30, 60]
    assert not box[80, 60]
    cut = draw_on_mask(box, "Line", (0.0, 0.3), (1.0, 0.3), thickness=0.02, add=False)
    assert not cut[30, 60]
    assert cut[15, 60]
    assert not empty.any()


def test_overlays(photo: Photograph) -> None:
    files = photo_files(photo, work_dir())
    files.directory.mkdir(parents=True)
    picture = Image.new("RGB", (150, 200), "gray")
    assert (np.asarray(with_masks(picture, files)) == np.asarray(picture)).all()
    save_detections([Detection("metal road sign", 0.5, (20, 20, 100, 100))], files.detections)
    assert with_detections(picture, files, 0.5).getpixel((10, 30)) == (255, 0, 0)
    with project_database() as database:
        camera = photo_camera(photo, load_scene(database, photo, files))
    placements = [Placement(0.5, 0.8), Placement(0.5, 0.01)]
    outlined = np.asarray(with_outlines(picture, camera, TRAFFICGUARD_RP3504, placements))
    assert (outlined == (255, 255, 0)).all(axis=2).any()


def test_review_command(run_cli: RunCli, monkeypatch: pytest.MonkeyPatch) -> None:
    commands = []

    class Result:
        returncode = 0

    def fake_run(command: list[str]) -> Result:
        commands.append(command)
        return Result()

    monkeypatch.setattr("subprocess.run", fake_run)
    run_cli(["review", "--port", "9000"])
    assert "--server.port=9000" in commands[0]
    assert "--server.address=localhost" in commands[0]
    run_cli(["review", "--address", "0.0.0.0"])
    assert "--server.address=0.0.0.0" in commands[1]
    Result.returncode = 1
    with pytest.raises(WalkingPathError, match="stopped"):
        run_cli(["review"])
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)
    with pytest.raises(WalkingPathError, match="needs Streamlit"):
        run_cli(["review"])
