"""Tests for reflective bands on wooden posts and rails that lack a marker."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

import walkingpath_mapping
from tests.conftest import RunCli
from tests.test_bollards import fake_blender  # noqa: F401
from tests.test_export import fake_gimp
from tests.test_signs import FakeModels, models  # noqa: F401
from walkingpath_mapping.commands import markers as markers_command
from walkingpath_mapping.commands.bollards import preview_path
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Status
from walkingpath_mapping.detection import Box, Detection
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.markers import (
    Bands,
    WoodenPart,
    WoodKind,
    axis,
    band_spans,
    configured_bands,
    distinct,
    draw_bands,
    find_wood,
    has_marker,
    label_image,
)
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.signs import photo_files

PAGE = Path(walkingpath_mapping.__file__).with_name("review_app.py")
WOOD: Box = (120, 50, 128, 112)  # a post beside the asphalt in the fake photograph
WOOD_COLOR = (90, 70, 50)


class Scene(FakeModels):
    """Finds what it is told to, and segments boxes as filled rectangles."""

    def __init__(self, found: list[Detection]) -> None:
        super().__init__()
        self.wood = found


def post_picture(
    size: tuple[int, int] = (200, 200), band: tuple[int, int, int] | None = None
) -> tuple[Image.Image, np.ndarray]:
    """A dark post from (90, 40) to (110, 190) on a gray background."""
    pixels = np.full((size[1], size[0], 3), 128, dtype=np.uint8)
    pixels[40:190, 90:110] = WOOD_COLOR
    if band:
        pixels[50:60, 90:110] = band
    mask = np.zeros((size[1], size[0]), dtype=np.bool_)
    mask[40:190, 90:110] = True
    return Image.fromarray(pixels), mask


def test_configured_bands() -> None:
    assert configured_bands(None) == Bands()
    bands = configured_bands({"Color": "#FFFFFF", "count": 3, "width": 0.05})
    assert bands.color == (255, 255, 255)
    assert (bands.count, bands.width) == (3, 0.05)
    with pytest.raises(WalkingPathError, match="markers"):
        configured_bands({"color": "not a color"})
    with pytest.raises(WalkingPathError, match="more than 0"):
        configured_bands({"count": 0})
    with pytest.raises(WalkingPathError, match="less than 0"):
        configured_bands({"gap": -1})


def test_axis() -> None:
    _, post = post_picture()
    line = axis(post, WoodKind.POST)
    assert line is not None
    assert line.direction[1] == pytest.approx(1, abs=0.01)  # downward
    assert line.start[1] == pytest.approx(40, abs=2)
    assert line.length == pytest.approx(150, abs=3)
    assert line.thickness == pytest.approx(18, abs=3)
    rail = post.T.copy()
    line = axis(rail, WoodKind.RAIL)
    assert line is not None
    assert line.direction[0] == pytest.approx(1, abs=0.01)  # rightward
    assert axis(np.zeros((5, 5), dtype=np.bool_), WoodKind.POST) is None


def test_has_marker() -> None:
    image, mask = post_picture()
    assert not has_marker(np.asarray(image), mask, WoodKind.POST)
    for color in [(250, 250, 250), (240, 180, 10)]:
        image, mask = post_picture(band=color)
        assert has_marker(np.asarray(image), mask, WoodKind.POST)
    assert not has_marker(np.asarray(image), np.zeros_like(mask), WoodKind.POST)


def test_distinct() -> None:
    post = Detection("wooden post", 0.3, (0, 0, 10, 50))
    trunk = Detection("tree trunk", 0.4, (0, 0, 11, 52))
    sign = Detection("road sign", 0.9, (0, 0, 10, 50))
    assert distinct([post, trunk, sign]) == [trunk]
    assert distinct([post, sign]) == [post]


def test_find_wood() -> None:
    image = Image.new("RGB", (400, 400), (128, 128, 128))
    road = np.zeros((400, 400), dtype=np.bool_)
    road[300:] = True
    signs = np.zeros_like(road)
    signs[100:300, 300:320] = True
    near = Detection("wooden post", 0.4, (100, 150, 120, 300))
    far = Detection("wooden post", 0.4, (200, 50, 215, 150))  # nowhere near the road
    sign_post = Detection("wooden post", 0.4, (300, 100, 320, 300))
    tiny = Detection("wooden post", 0.4, (50, 290, 55, 300))
    rail = Detection("wooden rail", 0.35, (118, 170, 250, 180))  # meets the near post
    log = Detection("wooden rail", 0.35, (0, 380, 90, 390))  # touches no post
    tape = Detection("reflective tape", 0.5, (100, 155, 120, 165))
    found = find_wood(
        image,
        Scene([near, far, sign_post, tiny, rail, log, tape]),
        signs=signs,
        road=road,
    )
    assert [(p.kind, p.marked) for p, _ in found] == [
        (WoodKind.POST, True),  # the tape is near its top
        (WoodKind.RAIL, False),
    ]
    assert found[0][1].sum() == 20 * 150
    # Without a road mask, the far post counts too.
    found = find_wood(image, Scene([near, far]), signs=signs, road=None)
    assert len(found) == 2
    assert find_wood(image, Scene([]), signs=signs, road=road) == []


def test_band_spans() -> None:
    _, post = post_picture()
    line = axis(post, WoodKind.POST)
    assert line is not None
    bands = Bands(width=0.1, gap=0.1, margin=0.05, count=3)
    spans = band_spans(line, WoodKind.POST, bands, 100)
    assert [value for span in spans for value in span] == pytest.approx([5, 15, 25, 35, 45, 55])
    # Bands that would fall off the bottom of a short post are left out.
    assert len(band_spans(line, WoodKind.POST, Bands(count=50), 100)) < 50
    rail = axis(post.T.copy(), WoodKind.RAIL)
    assert rail is not None
    spans = band_spans(rail, WoodKind.RAIL, Bands(), 20 / 0.0254)  # 150 px is 7.5 inches
    assert len(spans) == 1  # too short for one band at each end
    spans = band_spans(rail, WoodKind.RAIL, Bands(), 1 / 0.0254)  # 150 inches long
    assert len(spans) == 4
    assert spans[0][0] == pytest.approx(4.5, abs=0.5)  # six inches in, minus half a band


def test_draw_bands() -> None:
    image, mask = post_picture()
    part = WoodenPart(WoodKind.POST, (90, 40, 110, 190), 0.4, False)
    # The post is 20 px wide, taken to be 7.5 inches: so 8/3 px an inch.
    layer = np.asarray(draw_bands(image, [(part, mask)], Bands()))
    alpha = layer[:, 100, 3]
    covered = np.nonzero(alpha > 128)[0]
    assert covered.min() == pytest.approx(40 + 2 * 8 / 3, abs=2)
    assert len(covered) == pytest.approx(2 * 3 * 8 / 3, abs=3)
    assert layer[covered[0], 100, 0] > layer[covered[0], 100, 2]  # yellow
    assert not layer[:, :90, 3].any()  # only on the post
    empty = draw_bands(image, [(part, np.zeros_like(mask))], Bands())
    assert empty.getbbox() is None


def test_label_image() -> None:
    first = np.zeros((4, 4), dtype=np.bool_)
    first[0] = True
    second = np.zeros_like(first)
    second[:2] = True
    labels = label_image([first, second], (4, 4))
    assert labels[0].tolist() == [1, 1, 1, 1]
    assert labels[1].tolist() == [2, 2, 2, 2]
    assert not labels[2:].any()


def test_markers_commands(
    run_cli: RunCli,
    models: FakeModels,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(markers_command, "LocalSignModels", lambda device: models)
    models.wood = [Detection("wooden post", 0.4, WOOD)]
    run_cli(["signs", "surface"])  # the post must stand by the road
    out = run_cli(["markers", "find"])
    assert out == "a.jpg: 1 wooden post(s) or rail(s)\n  1. post: no marker, gets bands"
    assert models.wood_calls == 1
    run_cli(["markers", "find"])
    assert models.wood_calls == 1  # up to date
    out = run_cli(["markers", "set", "a.jpg", "1", "--no-bands"])
    assert out.endswith("1. post: no marker, left as it is")
    run_cli(["markers", "find"])
    assert models.wood_calls == 1  # a choice made by hand is kept
    run_cli(["markers", "find", "a.jpg", "--redetect"])
    assert models.wood_calls == 2
    with pytest.raises(WalkingPathError, match="no wooden part 7"):
        run_cli(["markers", "set", "a.jpg", "7"])


def test_no_photographs(run_cli: RunCli) -> None:
    with pytest.raises(WalkingPathError, match="photos index"):
        run_cli(["markers", "find"])


def test_process_finds_the_wood(run_cli: RunCli, models: FakeModels) -> None:  # noqa: F811
    models.wood = [Detection("wooden post", 0.4, WOOD)]
    run_cli(["signs", "process", "--inpainter", "telea"])
    assert models.wood_calls == 1
    with project_database() as database:
        photo = database.photograph("a.jpg")
        (row,) = database.wooden_parts(photo.id)
        assert (row["kind"], row["marked"], row["bands"], row["edited"]) == (
            "post",
            False,
            True,
            False,
        )
        files = photo_files(photo, work_dir())
        (mask,) = files.wood_masks([1])
        assert mask[80, 124]
        assert files.wood_masks([1, 2])[1].sum() == 0
    run_cli(["signs", "process", "--inpainter", "telea"])
    assert models.wood_calls == 1


@pytest.mark.usefixtures("fake_blender")
def test_bands_are_rendered_and_exported(
    run_cli: RunCli,
    models: FakeModels,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models.wood = [Detection("wooden post", 0.4, WOOD)]
    run_cli(["signs", "process", "--inpainter", "telea"])
    assert run_cli(["bollards", "render"]).startswith("Rendered 1 pictures")
    with project_database() as database:
        photo = database.photograph("a.jpg")
        database.set_status(photo.id, Status.APPROVED)
    preview = np.asarray(Image.open(preview_path(photo)))
    red, green, blue = preview[int(WOOD[1]) + 3, 124].astype(int)  # tape near the top
    assert red > blue + 60
    assert green > blue + 30
    assert not preview_path(photo, collapsed=True).exists()  # no bollards to lower

    monkeypatch.setenv("DYNACONF_GIMP", json.dumps(fake_gimp(tmp_path, (160, 120))))
    get_settings.cache_clear()
    run_cli(["export", "xcf"])
    job = json.loads((tmp_path / "last-job.json").read_text())
    names = [(item["group"], item["name"]) for item in job["layers"]]
    assert ("Reflective Markers", "Reflective Bands") in names

    with project_database() as database:
        database.set_bands(photo.id, 1, False)
    assert run_cli(["bollards", "render"]).startswith("Rendered 0 pictures")


@pytest.mark.usefixtures("fake_blender")
def test_markers_page(
    run_cli: RunCli,
    models: FakeModels,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(markers_command, "LocalSignModels", lambda device: models)
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.session_state["page"] = "Markers"
    app.run()
    assert not app.exception
    assert "Not looked for yet" in app.info[0].value

    models.wood = [Detection("wooden post", 0.4, WOOD)]
    run_cli(["signs", "surface"])
    next(b for b in app.button if b.label == "Find posts and rails").click().run()
    assert not app.exception
    (box,) = app.checkbox
    assert box.label == "1. Post: add bands"
    assert box.value
    box.uncheck().run()
    with project_database() as database:
        photo = database.photograph("a.jpg")
        assert not database.wooden_parts(photo.id)[0]["bands"]
    next(b for b in app.button if b.label == "Render").click().run()
    assert not app.exception
    assert app.success[0].value.startswith("Done")

    models.wood = []
    next(b for b in app.button if b.label == "Find posts and rails").click().run()
    assert "No wooden posts or rails" in app.info[0].value


@pytest.mark.usefixtures("fake_blender")
def test_compare_renders_bands_without_bollards(
    run_cli: RunCli,
    models: FakeModels,  # noqa: F811
) -> None:
    models.wood = [Detection("wooden post", 0.4, WOOD)]
    run_cli(["signs", "process", "--inpainter", "telea"])
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.run()
    assert not app.exception
    assert not app.info  # the proposal shows the bands, though no bollards were placed
    with project_database() as database:
        photo = database.photograph("a.jpg")
    assert preview_path(photo).exists()
