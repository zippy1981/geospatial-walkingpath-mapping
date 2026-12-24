"""Tests for sign detection, inpainting and ``walkpath signs process``, with fake models."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from tests.conftest import RunCli
from tests.photo_factory import make_photo
from walkingpath_mapping.commands import signs as signs_command
from walkingpath_mapping.database import Status
from walkingpath_mapping.detection import (
    Box,
    Detection,
    group_signs,
    load_detections,
    split_sign,
)
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import Mask, load_mask
from walkingpath_mapping.inpainting import inpaint, telea_fill
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.signs import MaskType, photo_files, store_mask

FACE: Box = (40, 20, 80, 50)
POST: Box = (57, 50, 63, 110)


GRAVEL: Box = (0, 70, 160, 112)
ASPHALT: Box = (0, 112, 160, 120)


class FakeModels:
    """Finds one sign at a fixed place, standing on gravel with asphalt in front of it.

    Boxes are segmented as filled rectangles.
    """

    def __init__(self, *args: Any) -> None:
        self.calls = 0
        self.surface_calls = 0
        self.wood_calls = 0
        self.wood: list[Detection] = []  # what the wooden-post prompt finds

    def detect(self, image: Image.Image, prompt: str = "") -> list[Detection]:
        self.calls += 1
        return [Detection("metal road sign", 0.5, FACE), Detection("wooden post", 0.4, POST)]

    def detect_words(
        self, image: Image.Image, words: tuple[str, ...], threshold: float
    ) -> list[Detection]:
        if "wooden post" in words:
            self.wood_calls += 1
            return list(self.wood)
        self.surface_calls += 1
        return [Detection("asphalt", 0.5, ASPHALT), Detection("gravel", 0.4, GRAVEL)]

    def segment(self, image: Image.Image, boxes: list[Box]) -> list[Mask]:
        masks = []
        for box in boxes:
            left, top, right, bottom = (int(v) for v in box)
            mask = np.zeros((image.height, image.width), dtype=np.bool_)
            mask[top:bottom, left:right] = True
            masks.append(mask)
        return masks


@pytest.fixture
def models(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_cli: RunCli) -> FakeModels:
    """Index one photograph and replace the AI models."""
    fake = FakeModels()
    monkeypatch.setattr(signs_command, "LocalSignModels", lambda device: fake)
    make_photo(tmp_path / "photos" / "a.jpg", size=(160, 120))
    run_cli(["photos", "index"])
    return fake


PROCESS = ["signs", "process", "--inpainter", "telea"]


def test_group_signs_ignores_unrelated_boxes() -> None:
    whole: Box = (38, 18, 82, 112)
    detections = [
        Detection("metal road sign", 0.5, FACE),
        Detection("metal road sign", 0.3, whole),
        Detection("wooden post", 0.4, POST),
        Detection("wooden post", 0.4, (120, 40, 130, 110)),
        Detection("wooden post", 0.4, (57, 90, 63, 118)),
        Detection("metal road sign", 0.3, (0, 0, 155, 115)),
        Detection("metal road sign", 0.3, (100, 20, 115, 30)),
    ]
    groups = group_signs(detections, (160, 120))
    assert groups == [[(100, 20, 115, 30)], [FACE, whole, POST]]


def test_split_sign_separates_face_and_post() -> None:
    masks = FakeModels().segment(Image.new("RGB", (160, 120)), [FACE, POST])
    face, post = split_sign(masks[0] | masks[1])
    assert (face == masks[0]).all()
    assert (post == masks[1]).all()
    # Rounded corners belong to the face.
    masks[0][20:23, 40:55] = masks[0][20:23, 65:80] = False
    masks[0][47:50, 40:55] = masks[0][47:50, 65:80] = False
    face, _ = split_sign(masks[0] | masks[1])
    assert (face == masks[0]).all()
    nothing = np.zeros((5, 5), dtype=np.bool_)
    assert not any(part.any() for part in split_sign(nothing))


def test_inpaint_only_changes_the_masked_area() -> None:
    rng = np.random.default_rng(1)
    image = rng.integers(90, 110, (700, 900, 3), dtype=np.uint8)
    face = np.zeros((700, 900), dtype=np.bool_)
    post = face.copy()
    face[100:300, 300:520] = True
    post[300:690, 400:420] = True
    image[face | post] = 255
    result = inpaint(image, [post, face], telea_fill)
    assert result[face | post].max() < 130
    changed = (result != image).any(axis=2)
    assert not changed[:, :280].any()
    assert not changed[:80].any()
    assert not changed[320:, 440:].any()


def test_process_stores_masks_and_results(
    run_cli: RunCli, models: FakeModels, tmp_path: Path
) -> None:
    original = (tmp_path / "photos" / "a.jpg").read_bytes()
    assert run_cli(PROCESS) == "Processed 1 photographs; 0 were already up to date."
    with project_database() as database:
        photo = database.photograph("a.jpg")
        run = database.connection.execute("SELECT * FROM processing_runs").fetchone()
        assert database.connection.execute("SELECT COUNT(*) FROM masks").fetchone()[0] == 5
        assert database.surface(photo.id) == {"label": "unpaved", "score": 0.726, "edited": False}
    assert photo.processing_status is Status.AWAITING_REVIEW
    assert run["status"] == "completed"
    assert "grounding-dino" in run["model_versions"]
    files = photo_files(photo, work_dir())
    assert load_mask(files.mask(MaskType.FACE))[30, 50]
    assert load_mask(files.mask(MaskType.POST))[90, 60]
    assert not load_mask(files.mask(MaskType.HARDWARE)).any()
    assert load_detections(files.detections)[0].box == FACE
    with Image.open(files.inpainted) as image:
        assert image.size == (160, 120)
    assert (tmp_path / "photos" / "a.jpg").read_bytes() == original


def test_finished_work_is_not_repeated(run_cli: RunCli, models: FakeModels) -> None:
    run_cli(PROCESS)
    with project_database() as database:
        database.set_status(1, Status.PROCESSING)  # as if interrupted at the very end
    assert run_cli(PROCESS) == "Processed 0 photographs; 1 were already up to date."
    assert models.calls == 1
    with project_database() as database:
        assert database.photograph("1").processing_status is Status.AWAITING_REVIEW


def test_edited_masks_are_kept_unless_redetecting(run_cli: RunCli, models: FakeModels) -> None:
    run_cli(PROCESS)
    with project_database() as database:
        photo = database.photograph("1")
        files = photo_files(photo, work_dir())
        mask = np.zeros((120, 160), dtype=np.bool_)
        mask[5:10, 5:10] = True
        store_mask(database, photo, files, MaskType.FACE, mask)
        database.record_mask(photo.id, "face", files.mask(MaskType.FACE), edited=True)
    # Only the inpainting is redone.
    assert run_cli(PROCESS).startswith("Processed 1")
    assert models.calls == 1
    assert (load_mask(files.mask(MaskType.FACE)) == mask).all()

    run_cli([*PROCESS, "--redetect"])
    assert models.calls == 2
    assert load_mask(files.mask(MaskType.FACE))[30, 50]


def test_interrupted_detection_resumes_at_inpainting(
    run_cli: RunCli, models: FakeModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any) -> Any:
        raise RuntimeError("out of memory")

    with monkeypatch.context() as patch:
        patch.setattr(signs_command, "telea_fill", fail)
        with pytest.raises(WalkingPathError, match=r"a\.jpg: out of memory"):
            run_cli(PROCESS)
    with project_database() as database:
        assert database.photograph("1").processing_status is Status.FAILED
        run = database.connection.execute("SELECT * FROM processing_runs").fetchone()
    assert (run["status"], run["error_message"]) == ("failed", "out of memory")

    assert run_cli([*PROCESS, "a.jpg"]).startswith("Processed 1")
    assert models.calls == 1


def test_process_without_photographs(run_cli: RunCli) -> None:
    with pytest.raises(WalkingPathError, match="photos index"):
        run_cli(PROCESS)
