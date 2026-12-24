"""Remove signs from photographs, repeating only the steps whose inputs changed."""

import hashlib
import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image

from walkingpath_mapping.database import Database, Photograph, Status
from walkingpath_mapping.detection import (
    DETECTOR,
    PROMPT,
    SEGMENTER,
    THRESHOLD,
    SignModels,
    find_signs,
    save_detections,
)
from walkingpath_mapping.images import Mask, load_mask, open_upright, save_mask
from walkingpath_mapping.inpainting import LAMA, Fill, inpaint
from walkingpath_mapping.markers import WOOD_THRESHOLD, WOOD_WORDS, find_wood, label_image
from walkingpath_mapping.surface import (
    SURFACE_THRESHOLD,
    SURFACE_WORDS,
    Surface,
    Surfaces,
    classify,
    find_surfaces,
    sign_foot,
)

type Inpainter = Literal["lama", "telea"]
# Increase when a change to the code should make existing results be redone.
DETECTION_VERSION = 1
INPAINTING_VERSION = 1
SURFACE_VERSION = 1
WOOD_VERSION = 1


class MaskType(StrEnum):
    """What a mask covers, from thinnest to thickest (the order they are inpainted in)."""

    HARDWARE = "hardware"
    POST = "post"
    FACE = "face"


@dataclass(frozen=True)
class PhotoFiles:
    """Where a photograph's intermediate files live."""

    directory: Path

    def mask(self, kind: MaskType) -> Path:
        return self.directory / f"mask-{kind.value}.png"

    def surface(self, kind: Surface) -> Path:
        """The mask of the paved, or the unpaved, ground."""
        return self.directory / f"mask-{kind.value}.png"

    def surfaces(self) -> Surfaces | None:
        """Return the paved and unpaved masks, if they were made."""
        paths = [self.surface(kind) for kind in (Surface.PAVED, Surface.UNPAVED)]
        if not all(path.exists() for path in paths):
            return None
        return Surfaces(load_mask(paths[0]), load_mask(paths[1]))

    @property
    def wood(self) -> Path:
        """The outlines of the wooden posts and rails, numbered as in the database."""
        return self.directory / "wood.png"

    def wood_masks(self, numbers: list[int]) -> list[Mask]:
        """Return the outline of each numbered wooden part; empty if none were saved."""
        if not self.wood.exists():
            return [np.zeros((0, 0), dtype=np.bool_) for _ in numbers]
        labels = np.asarray(Image.open(self.wood))
        return [labels == number for number in numbers]

    @property
    def foreground(self) -> Path:
        """Optional mask of things that stay in front of the bollards."""
        return self.directory / "mask-foreground.png"

    @property
    def detections(self) -> Path:
        return self.directory / "detections.json"

    @property
    def inpainted(self) -> Path:
        return self.directory / "inpainted.png"

    @property
    def steps(self) -> Path:
        return self.directory / "steps.json"

    def finished(self, step: str, key: str) -> bool:
        """Whether a step was already completed with the same inputs."""
        return self._steps().get(step) == key

    def finish(self, step: str, key: str) -> None:
        """Record that a step completed with these inputs."""
        self.steps.write_text(json.dumps(self._steps() | {step: key}, indent=2), encoding="utf-8")

    def _steps(self) -> dict[str, str]:
        if not self.steps.exists():
            return {}
        steps: dict[str, str] = json.loads(self.steps.read_text(encoding="utf-8"))
        return steps


def photo_files(photo: Photograph, work: Path) -> PhotoFiles:
    """Return the locations of a photograph's intermediate files."""
    return PhotoFiles(work / "photos" / photo.stem)


def _key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def detection_key(photo: Photograph) -> str:
    """Identify everything the detected masks depend on."""
    return _key(DETECTION_VERSION, photo.checksum, DETECTOR, SEGMENTER, PROMPT, THRESHOLD)


def surface_key(photo: Photograph) -> str:
    """Identify everything the surface masks depend on."""
    return _key(
        SURFACE_VERSION, photo.checksum, DETECTOR, SEGMENTER, SURFACE_WORDS, SURFACE_THRESHOLD
    )


SURFACE_MASKS = (Surface.PAVED.value, Surface.UNPAVED.value)


def wood_key(photo: Photograph) -> str:
    """Identify everything the wooden parts found depend on."""
    return _key(WOOD_VERSION, photo.checksum, DETECTOR, SEGMENTER, WOOD_WORDS, WOOD_THRESHOLD)


def inpainting_key(photo: Photograph, files: PhotoFiles, inpainter: Inpainter) -> str:
    """Identify everything the inpainted photograph depends on, including edited masks."""
    masks = [hashlib.sha256(files.mask(kind).read_bytes()).hexdigest() for kind in MaskType]
    model = LAMA if inpainter == "lama" else ()
    return _key(INPAINTING_VERSION, photo.checksum, inpainter, model, masks)


def save_image(image: Image.Image, path: Path) -> None:
    """Save an image completely or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        partial = Path(directory) / path.name
        image.save(partial, icc_profile=image.info.get("icc_profile"), compress_level=3)
        partial.replace(path)


def store_mask(
    database: Database, photo: Photograph, files: PhotoFiles, kind: MaskType, mask: Mask
) -> None:
    """Save a mask and record its new revision."""
    save_mask(mask, files.mask(kind))
    database.record_mask(photo.id, kind.value, files.mask(kind))


def detect_signs(
    database: Database, photo: Photograph, files: PhotoFiles, models: Callable[[], SignModels]
) -> None:
    """Find the signs in a photograph and store a mask for each part of them."""
    image = open_upright(Path(photo.source_path))
    detections, faces, posts = find_signs(image, models())
    files.directory.mkdir(parents=True, exist_ok=True)
    save_detections(detections, files.detections)
    store_mask(database, photo, files, MaskType.FACE, faces)
    store_mask(database, photo, files, MaskType.POST, posts)
    # Bolts and brackets are too small to detect reliably; this one is painted by hand.
    store_mask(database, photo, files, MaskType.HARDWARE, np.zeros_like(faces))
    files.finish("detection", detection_key(photo))


def classify_surface(database: Database, photo: Photograph, files: PhotoFiles) -> Surface:
    """Decide again, from the current masks, what the road by the sign is made of."""
    surfaces = files.surfaces()
    if surfaces is None:
        return Surface.UNKNOWN
    face, post = (files.mask(kind) for kind in (MaskType.FACE, MaskType.POST))
    foot = sign_foot(load_mask(face), load_mask(post)) if face.exists() and post.exists() else None
    label, score = classify(surfaces, foot)
    database.save_surface(photo.id, label.value, score)
    return label


def detect_surface(
    database: Database, photo: Photograph, files: PhotoFiles, models: Callable[[], SignModels]
) -> None:
    """Find the paved and unpaved ground, and what the sign stands by."""
    image = open_upright(Path(photo.source_path))
    _, surfaces = find_surfaces(image, models())
    files.directory.mkdir(parents=True, exist_ok=True)
    for kind, mask in ((Surface.PAVED, surfaces.paved), (Surface.UNPAVED, surfaces.unpaved)):
        save_mask(mask, files.surface(kind))
        database.record_mask(photo.id, kind.value, files.surface(kind))
    classify_surface(database, photo, files)
    files.finish("surface", surface_key(photo))


def detect_wood(
    database: Database, photo: Photograph, files: PhotoFiles, models: Callable[[], SignModels]
) -> None:
    """Find the wooden posts and rails by the path, and which lack a reflective marker."""
    image = open_upright(Path(photo.source_path))
    shape = (image.height, image.width)
    signs = np.zeros(shape, dtype=np.bool_)
    for kind in (MaskType.FACE, MaskType.POST):
        if files.mask(kind).exists():
            signs |= load_mask(files.mask(kind))
    surfaces = files.surfaces()
    found = find_wood(image, models(), signs=signs, road=surfaces.road if surfaces else None)
    files.directory.mkdir(parents=True, exist_ok=True)
    Image.fromarray(label_image([mask for _, mask in found], shape), "L").save(files.wood)
    database.save_wooden_parts(
        photo.id,
        [
            {"kind": part.kind.value, "box": part.box, "score": part.score, "marked": part.marked}
            for part, _ in found
        ],
    )
    files.finish("wood", wood_key(photo))


def wood_needed(database: Database, photo: Photograph, files: PhotoFiles, redetect: bool) -> bool:
    """Whether the wood has to be found: it is out of date and no choice was made by hand."""
    if redetect:
        return True
    chosen = any(part["edited"] for part in database.wooden_parts(photo.id))
    return not (chosen or (files.wood.exists() and files.finished("wood", wood_key(photo))))


def surface_needed(
    database: Database, photo: Photograph, files: PhotoFiles, redetect: bool
) -> bool:
    """Whether the surface has to be found: it is out of date and wasn't corrected by hand."""
    if redetect:
        return True
    corrected = database.has_edited_masks(photo.id, SURFACE_MASKS) or bool(
        (database.surface(photo.id) or {}).get("edited")
    )
    current = files.surfaces() is not None and files.finished("surface", surface_key(photo))
    return not (corrected or current)


def inpaint_signs(photo: Photograph, files: PhotoFiles, fill: Fill, inpainter: Inpainter) -> None:
    """Fill the masked parts of a photograph."""
    image = open_upright(Path(photo.source_path))
    key = inpainting_key(photo, files, inpainter)
    masks = [load_mask(files.mask(kind)) for kind in MaskType]
    result = Image.fromarray(inpaint(np.asarray(image), masks, fill))
    result.info = image.info
    save_image(result, files.inpainted)
    files.finish("inpainting", key)


def process_photo(
    database: Database,
    photo: Photograph,
    work: Path,
    *,
    models: Callable[[], SignModels],
    fill: Callable[[], Fill],
    inpainter: Inpainter = "lama",
    redetect: bool = False,
) -> bool:
    """Run the steps that are out of date; return False if there were none.

    Masks that were corrected by hand are kept unless ``redetect`` is set.
    """
    files = photo_files(photo, work)
    masks_exist = all(files.mask(kind).exists() for kind in MaskType)
    edited = masks_exist and database.has_edited_masks(photo.id, [k.value for k in MaskType])
    current = masks_exist and files.finished("detection", detection_key(photo))
    detect = redetect or not (edited or current)
    # Hand-edited masks only need inpainting, which works without the models; the
    # surface is found with "walkpath signs surface" or in the review app instead.
    surface = (detect or not edited) and surface_needed(database, photo, files, redetect)
    wood = (detect or not edited) and wood_needed(database, photo, files, redetect)
    inpainted = (
        not detect
        and files.inpainted.exists()
        and files.finished("inpainting", inpainting_key(photo, files, inpainter))
    )
    if inpainted and not (surface or wood):
        if photo.processing_status in (Status.PROCESSING, Status.FAILED):
            database.set_status(photo.id, Status.AWAITING_REVIEW)
        return False
    versions = {"detector": DETECTOR, "segmenter": SEGMENTER, "inpainter": inpainter, "lama": LAMA}
    configuration = {
        "prompt": PROMPT,
        "threshold": THRESHOLD,
        "surface_words": SURFACE_WORDS,
        "wood_words": WOOD_WORDS,
        "redetect": redetect,
    }
    with database.processing_run(photo.id, versions, configuration):
        if detect:
            detect_signs(database, photo, files, models)
        if surface:
            detect_surface(database, photo, files, models)
        elif detect and not (database.surface(photo.id) or {}).get("edited"):
            classify_surface(database, photo, files)  # the sign may have moved
        if wood:
            detect_wood(database, photo, files, models)
        if not inpainted:
            inpaint_signs(photo, files, fill(), inpainter)
    return True


def process_surface(
    database: Database,
    photo: Photograph,
    work: Path,
    *,
    models: Callable[[], SignModels],
    redetect: bool = False,
) -> bool:
    """Find only the road surface, if it is out of date; return False if it wasn't."""
    files = photo_files(photo, work)
    if not surface_needed(database, photo, files, redetect):
        return False
    detect_surface(database, photo, files, models)
    return True


def process_wood(
    database: Database,
    photo: Photograph,
    work: Path,
    *,
    models: Callable[[], SignModels],
    redetect: bool = False,
) -> bool:
    """Find only the wooden posts and rails, if out of date; return False if they weren't."""
    files = photo_files(photo, work)
    if not wood_needed(database, photo, files, redetect):
        return False
    detect_wood(database, photo, files, models)
    return True
