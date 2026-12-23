"""Tests for the camera geometry, the bollard model and running Blender."""

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from tests.conftest import RunCli
from tests.photo_factory import make_photo
from walkingpath_mapping import blender
from walkingpath_mapping.blender import render_bollards
from walkingpath_mapping.bollards import (
    TRAFFICGUARD_RP3504,
    Light,
    configured_model,
    render_job,
)
from walkingpath_mapping.camera import HORIZON, Camera, estimate_horizon, focal_length
from walkingpath_mapping.errors import WalkingPathError

CAMERA = Camera(width=1000, height=1000, focal_length=800, eye_height=1.4, horizon=0.35)

# Stands in for the scene script: writes blank images of the right size.
FAKE_SCENE = """
import json, sys
from pathlib import Path
from PIL import Image
for job in json.loads(Path(sys.argv[-1]).read_text()):
    for layer, path in job["outputs"].items():
        left, top, right, bottom = job["regions"]["body" if layer == "body" else "shadow"]
        Path(path).parent.mkdir(exist_ok=True)
        color = (244, 169, 0, 255) if layer == "body" else (0, 0, 0, 90)
        Image.new("RGBA", (right - left, bottom - top), color).save(path)
"""


@pytest.fixture
def fake_blender(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    script = tmp_path / "scene.py"
    script.write_text(FAKE_SCENE)
    monkeypatch.setattr(blender, "SCENE_SCRIPT", script)
    monkeypatch.setattr(blender, "blender_command", lambda _: [sys.executable, str(script)])
    return script


def test_ground_and_project_are_inverse() -> None:
    position = CAMERA.ground((700, 800))
    assert position is not None
    assert CAMERA.project(*position, 0) == pytest.approx((700, 800))


def test_horizon_is_where_the_ground_ends() -> None:
    assert CAMERA.ground((500, 349)) is None
    far = CAMERA.ground((500, 351))
    assert far is not None
    assert far[1] > 300


def test_farther_bollards_look_smaller() -> None:
    def height(v: float) -> float:
        position = CAMERA.ground((500, v))
        assert position is not None
        return v - CAMERA.project(*position, TRAFFICGUARD_RP3504.height)[1]

    assert height(900) > 1.5 * height(700) > 0


def test_horizon_is_recovered_from_a_sign() -> None:
    # Draw a sign of known size 4 m away, 1.5 m up on its post.
    def row(z: float) -> int:
        return round(CAMERA.project(0, 4, z)[1])

    face = np.zeros((1000, 1000), dtype=np.bool_)
    post = face.copy()
    face[row(1.5 + 0.6096) : row(1.5), 440:560] = True
    post[row(1.5) : row(0), 495:505] = True
    assert estimate_horizon(face, post, 800, 1.4) == pytest.approx(0.35, abs=0.02)


def test_horizon_without_a_usable_sign() -> None:
    nothing = np.zeros((100, 100), dtype=np.bool_)
    assert estimate_horizon(nothing, nothing, 800, 1.4) == HORIZON
    face = nothing.copy()
    face[10:20, 10:20] = True
    assert estimate_horizon(face, nothing, 800, 1.4) == HORIZON


def test_focal_length_falls_back_to_a_typical_phone(tmp_path: Path) -> None:
    photo = make_photo(tmp_path / "a.jpg")
    assert focal_length(photo, 3000, 4000) == pytest.approx(26 / math.hypot(36, 24) * 5000)


def test_render_job_frames_the_bollard() -> None:
    job = render_job(TRAFFICGUARD_RP3504, CAMERA, Light(), (500, 900))
    left, top, right, bottom = job["regions"]["body"]
    assert left < 500 < right
    assert bottom > 900
    head = CAMERA.project(job["position"][0], job["position"][1], TRAFFICGUARD_RP3504.height)
    assert 0 < head[1] - top < 40
    json.dumps(job)


@pytest.mark.parametrize(
    ("foot", "message"),
    [((500, 100), "horizon"), ((500, 5000), "close"), ((9000, 900), "outside")],
)
def test_impossible_positions(foot: tuple[float, float], message: str) -> None:
    with pytest.raises(WalkingPathError, match=message):
        render_job(TRAFFICGUARD_RP3504, CAMERA, Light(), foot)


def test_configured_model() -> None:
    assert configured_model(None) == TRAFFICGUARD_RP3504
    assert configured_model({"height": 1.0}).height == 1.0
    for wrong in ({"length": 1}, {"height": 0}):
        with pytest.raises(WalkingPathError):
            configured_model(wrong)


def test_renders_are_cached(fake_blender: Path, tmp_path: Path, monkeypatch: Any) -> None:
    jobs = [render_job(TRAFFICGUARD_RP3504, CAMERA, Light(), (x, 900)) for x in (300, 600)]
    first = render_bollards(jobs, tmp_path / "cache")
    with Image.open(first[0].files["body"]) as image:
        left, top, right, bottom = first[0].regions["body"]
        assert image.size == (right - left, bottom - top)
    assert first[0].files != first[1].files

    monkeypatch.setattr(blender, "_run", lambda command: pytest.fail("rendered again"))
    assert render_bollards(jobs, tmp_path / "cache") == first


def test_blender_failure_is_reported(fake_blender: Path, tmp_path: Path) -> None:
    fake_blender.write_text("raise SystemExit('no such engine')")
    job = render_job(TRAFFICGUARD_RP3504, CAMERA, Light(), (500, 900))
    with pytest.raises(WalkingPathError, match="no such engine"):
        render_bollards([job], tmp_path / "cache")
    assert not list((tmp_path / "cache").iterdir())


def test_blender_command(monkeypatch: pytest.MonkeyPatch) -> None:
    assert blender.blender_command("/opt/blender")[0] == "/opt/blender"
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)
    with pytest.raises(WalkingPathError, match="needs Blender"):
        blender.blender_command(None)
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    assert blender.blender_command(None)[0] == sys.executable
    with pytest.raises(WalkingPathError, match="Could not start"):
        blender._run(["/no/such/blender"])


def test_preview(run_cli: RunCli, fake_blender: Path, tmp_path: Path) -> None:
    assert "TrafficGuard RP3504" in run_cli(["bollards", "preview"])
    assert (tmp_path / "output" / "previews" / "bollard.png").exists()
