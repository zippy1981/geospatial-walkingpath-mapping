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
from walkingpath_mapping.bollards import INCH, TRAFFICGUARD_RP3504
from walkingpath_mapping.commands.bollards import preview_path
from walkingpath_mapping.composition import (
    Placement,
    gaps,
    load_placements,
    load_scene,
    photo_camera,
    photo_model,
)
from walkingpath_mapping.database import Photograph, Status
from walkingpath_mapping.detection import Detection, save_detections
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import load_mask, save_mask
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.review import (
    draw_on_mask,
    with_detections,
    with_masks,
    with_outlines,
)
from walkingpath_mapping.signs import MaskType, photo_files
from walkingpath_mapping.surface import Surface

PAGE = Path(walkingpath_mapping.__file__).with_name("review_app.py")
VIEWS_LAST = "Proposed visualization, bollards collapsed"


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


def choose(app: AppTest, label: str, value: Any) -> None:
    next(b for b in app.selectbox if b.label == label).select(value).run()
    assert not app.exception


def spacing(photo: Photograph) -> list[float]:
    with project_database() as database:
        scene = load_scene(database, photo, photo_files(photo, work_dir()))
        camera = photo_camera(photo, scene)
        return gaps(camera, photo_model(database, photo), saved(photo))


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

    next(n for n in app.number_input if n.label.startswith("Widest gap")).set_value(30.0).run()
    press(app, "Space evenly")
    row = saved(photo)
    assert len(row) > 2
    assert [round(p.x, 2) for p in (row[0], row[-1])] == [0.2, 0.8]
    assert max(spacing(photo)) <= 30 * INCH + 1e-6

    choose(app, "Click on the picture to place", "Bollard 2")
    clicks.next = {"x": 50, "y": 90}
    app.run()
    assert (0.5, 0.9) in [(p.x, p.y) for p in saved(photo)]

    choose(app, "Click on the picture to place", "Bollard 1")
    count = len(saved(photo))
    press(app, "Remove this bollard")
    assert len(saved(photo)) == count - 1

    press(app, "All collapsed")
    assert all(p.collapsed for p in saved(photo))
    press(app, "Render")
    assert app.success
    assert preview_path(photo, collapsed=True).exists()
    press(app, "All installed")
    assert not any(p.collapsed for p in saved(photo))

    choose(app, "Bollard", TRAFFICGUARD_RP3504.name)
    with project_database() as database:
        assert photo_model(database, photo) == TRAFFICGUARD_RP3504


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


def ground(photo: Photograph, paved_from: float = 0.85) -> None:
    """Give the photograph gravel down to ``paved_from`` of its height, and asphalt below."""
    files = photo_files(photo, work_dir())
    paved = np.zeros((photo.height, photo.width), dtype=np.bool_)
    paved[int(paved_from * photo.height) :] = True
    unpaved = np.zeros_like(paved)
    unpaved[int(0.5 * photo.height) : int(paved_from * photo.height)] = True
    save_mask(paved, files.surface(Surface.PAVED))
    save_mask(unpaved, files.surface(Surface.UNPAVED))
    with project_database() as database:
        database.save_surface(photo.id, "unpaved", 0.9)


@pytest.mark.usefixtures("fake_blender")
def test_bollards_only_on_paved_ground(photo: Photograph, clicks: Clicks) -> None:
    ground(photo)
    app = open_app("Bollards")
    assert any("paved ground only" in c.value for c in app.caption)
    clicks.next = {"x": 50, "y": 70}  # gravel
    app.run()
    assert "unpaved ground" in app.warning[0].value
    assert saved(photo) == []
    clicks.next = {"x": 50, "y": 95}  # asphalt
    app.run()
    assert len(saved(photo)) == 1

    press(app, "Suggest positions")
    row = saved(photo)
    assert len(row) >= 2
    assert all(p.y > 0.85 for p in row)
    assert max(spacing(photo)) <= 48 * INCH + 1e-6

    app.toggle[0].set_value(True).run()  # Show sizes
    assert not app.exception


def test_suggest_without_surface(photo: Photograph) -> None:
    app = open_app("Bollards")
    press(app, "Suggest positions")
    assert "signs surface" in app.warning[0].value


def test_correct_the_surface(photo: Photograph, clicks: Clicks) -> None:
    ground(photo)
    app = open_app("Signs")
    assert any("detection, 90%" in c.value for c in app.caption)
    choose(app, "The sign stands by", Surface.PAVED)
    with project_database() as database:
        assert database.surface(photo.id) == {"label": "paved", "score": 1.0, "edited": True}
    assert any("Set by you" in c.value for c in app.caption)

    app.radio[0].set_value("Paved ground").run()
    app.radio[2].set_value("Rectangle").run()
    clicks.next = {"x1": 0, "y1": 50, "x2": 100, "y2": 100}
    app.run()
    files = photo_files(photo, work_dir())
    surfaces = files.surfaces()
    assert surfaces is not None
    assert surfaces.paved[300, 150]
    with project_database() as database:
        assert database.has_edited_masks(photo.id, ["paved"])
    press(app, "Decide from the masks")
    with project_database() as database:
        assert database.surface(photo.id)["label"] == "paved"  # type: ignore[index]


def test_compare_sizes_and_collapsed_view(photo: Photograph) -> None:
    ground(photo)
    app = open_app()
    app.toggle[0].set_value(True).run()
    assert not app.exception
    app.selectbox[1].select(VIEWS_LAST).run()
    assert "No bollards placed yet" in app.info[0].value


@pytest.mark.usefixtures("fake_blender")
def test_missing_collapsed_picture_is_rendered(
    photo: Photograph, run_cli: RunCli, tmp_path: Path
) -> None:
    # Pictures rendered before collapsed bollards existed have only the installed one.
    run_cli(["bollards", "place", photo.filename, "0.5", "0.8"])
    (collapsed,) = (tmp_path / "output" / "previews").glob("*-collapsed.jpg")
    collapsed.unlink()
    app = open_app()
    app.selectbox[1].select(VIEWS_LAST).run()
    assert not app.exception
    assert collapsed.exists()
    assert not app.info


def test_map_page(photo: Photograph, monkeypatch: pytest.MonkeyPatch) -> None:
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.query_params["page"] = "Map"
    app.run()
    assert not app.exception
    assert "No map yet" in app.info[0].value
    press(app, "Update map")
    assert app.success[0].value.startswith("Mapped 1 of 1")
    assert (Path("output") / "map" / "index.html").exists()
    assert not app.get("link_button")


def test_map_links_open_this_app() -> None:
    from walkingpath_mapping.review_app import relinked

    page = '<a href="http://localhost:8501/?photo=7" target="_blank">Open in review app</a>'
    assert relinked(page, "http://walk.example:8501") == (
        '<a href="http://walk.example:8501/?photo=7" target="_blank">Open in review app</a>'
    )
    assert relinked('<a href="photos/a.jpg">', "http://x") == '<a href="photos/a.jpg">'


def test_descriptions_name_the_photographs(
    photo: Photograph, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_places import NEIGHBORHOOD, Response, serve

    app = open_app()
    assert app.sidebar.selectbox[0].format_func(photo.id) == "a.jpg (indexed)"
    serve(monkeypatch, Response(200, {"elements": NEIGHBORHOOD}))
    press(app, "Describe from the map")
    described = app.sidebar.selectbox[0].format_func(photo.id)
    assert described.startswith("Entrance to the dirt footpath to Park Road")
    assert described.endswith("(a.jpg, indexed)")

    app.sidebar.text_input[0].input("By the big oak").run()
    assert not app.exception
    with project_database() as database:
        assert database.descriptions()[photo.id] == "By the big oak"
        assert database.description_edited(photo.id)
    assert app.sidebar.selectbox[0].format_func(photo.id) == "By the big oak (a.jpg, indexed)"


def test_describing_fails_gracefully(photo: Photograph, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_places import Response, serve

    monkeypatch.setattr("walkingpath_mapping.places.RETRY_WAITS", ())
    serve(monkeypatch, Response(400))
    app = open_app()
    press(app, "Describe from the map")
    assert "OpenStreetMap" in app.error[0].value
