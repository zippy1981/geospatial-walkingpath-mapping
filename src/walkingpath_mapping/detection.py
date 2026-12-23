"""Find signs and their posts with Grounding DINO and SAM 2 (see ADR 0018)."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from PIL import Image

from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import Mask

type Box = tuple[float, float, float, float]

DETECTOR = ("IDEA-Research/grounding-dino-tiny", "a2bb814dd30d776dcf7e30523b00659f4f141c71")
SEGMENTER = ("facebook/sam2.1-hiera-tiny", "de431c4043854a71d8101e17995dfe596bf101a5")
# "wooden post" competes with "sign", so old wooden posts aren't taken for signs.
PROMPT = "metal road sign. wooden post."
THRESHOLD = 0.25
# A box this much of the photograph is the scene, not a sign.
MAX_SIGN_AREA = 0.25


@dataclass(frozen=True)
class Detection:
    """A labelled box in pixels of the upright photograph."""

    label: str
    score: float
    box: Box

    @property
    def is_sign(self) -> bool:
        return "sign" in self.label


class SignModels(Protocol):
    """The AI models, behind an interface so tests don't need them."""

    def detect(self, image: Image.Image) -> list[Detection]:
        """Return every sign and post found."""

    def segment(self, image: Image.Image, boxes: list[Box]) -> list[Mask]:
        """Return the mask of the object in each box."""


def _overlap(a: Box, b: Box) -> float:
    """Return the shared area as a fraction of the smaller box."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    return width * height / min((x[2] - x[0]) * (x[3] - x[1]) for x in (a, b))


def _is_post_of(post: Box, sign: Box) -> bool:
    """Whether a post starts at, or behind, the sign and stands under it."""
    middle = (post[0] + post[2]) / 2
    height = sign[3] - sign[1]
    return sign[0] <= middle <= sign[2] and (
        sign[1] - 0.1 * height <= post[1] <= sign[3] + 0.1 * height
    )


def group_signs(detections: list[Detection], size: tuple[int, int]) -> list[list[Box]]:
    """Group the boxes that belong to the same sign: its face, its post, or both together."""
    limit = MAX_SIGN_AREA * size[0] * size[1]
    groups: list[list[Box]] = []
    signs = [d.box for d in detections if d.is_sign]
    for box in sorted(signs, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])):
        if (box[2] - box[0]) * (box[3] - box[1]) > limit:
            continue
        for group in groups:
            if any(_overlap(box, other) > 0.8 for other in group):
                group.append(box)
                break
        else:
            groups.append([box])
    for detection in detections:
        if detection.is_sign:
            continue
        for group in groups:
            if _is_post_of(detection.box, group[0]):
                group.append(detection.box)
                break
    return groups


def split_sign(mask: Mask) -> tuple[Mask, Mask]:
    """Split the mask of a whole sign into its face and the post below it."""
    widths = mask.sum(axis=1)
    face = np.zeros_like(mask)
    if widths.any():
        bottom = np.flatnonzero(widths > 0.5 * np.percentile(widths[widths > 0], 95))[-1] + 1
        below = widths[bottom:]
        if below.any():
            # The face's rounded corners are narrower than the rest of it, but wider than the post.
            corners = np.flatnonzero(below > 1.5 * np.median(below[below > 0]))
            bottom += corners[-1] + 1 if corners.size else 0
        face[:bottom] = mask[:bottom]
    return face, mask & ~face


def find_signs(image: Image.Image, models: SignModels) -> tuple[list[Detection], Mask, Mask]:
    """Return the detections and the masks of all sign faces and of all signposts."""
    detections = models.detect(image)
    faces: Mask = np.zeros((image.height, image.width), dtype=np.bool_)
    posts = faces.copy()
    for boxes in group_signs(detections, image.size):
        whole = np.logical_or.reduce(models.segment(image, boxes))
        face, post = split_sign(whole)
        faces |= face
        posts |= post
    return detections, faces, posts


def save_detections(detections: list[Detection], path: Path) -> None:
    """Record the detections for the review app."""
    path.write_text(json.dumps([asdict(d) for d in detections], indent=2), encoding="utf-8")


def load_detections(path: Path) -> list[Detection]:
    """Read recorded detections."""
    items = json.loads(path.read_text(encoding="utf-8"))
    return [Detection(i["label"], i["score"], tuple(i["box"])) for i in items]


class LocalSignModels:  # pragma: no cover - needs the ai extra and model downloads
    """Grounding DINO and SAM 2 through transformers, loaded on first use."""

    def __init__(self, device: str = "cpu") -> None:
        try:
            import torch
            import transformers
        except ImportError as exc:
            raise WalkingPathError(
                "Finding signs needs the AI packages. Run: pip install -e '.[ai]'"
            ) from exc
        self.torch: Any = torch
        self.device = device
        name, revision = DETECTOR
        self.detect_inputs = transformers.AutoProcessor.from_pretrained(name, revision=revision)
        self.detector = (
            transformers.AutoModelForZeroShotObjectDetection.from_pretrained(
                name, revision=revision
            )
            .to(device)
            .eval()
        )
        name, revision = SEGMENTER
        self.segment_inputs = transformers.Sam2Processor.from_pretrained(name, revision=revision)
        self.segmenter = (
            transformers.Sam2Model.from_pretrained(name, revision=revision).to(device).eval()
        )

    def detect(self, image: Image.Image) -> list[Detection]:
        """Return every sign and post found."""
        # The model works at this size anyway; shrinking first saves time and memory.
        small = image.copy()
        small.thumbnail((1333, 1333))
        scale = image.width / small.width
        inputs = self.detect_inputs(images=small, text=PROMPT, return_tensors="pt").to(self.device)
        with self.torch.inference_mode():
            outputs = self.detector(**inputs)
        result = self.detect_inputs.post_process_grounded_object_detection(
            outputs,
            inputs.input_ids,
            threshold=THRESHOLD,
            text_threshold=0.2,
            target_sizes=[(small.height, small.width)],
        )[0]
        return [
            Detection(label, float(score), tuple(float(v) * scale for v in box))  # type: ignore[arg-type]
            for label, score, box in zip(
                result["text_labels"], result["scores"], result["boxes"], strict=True
            )
        ]

    def segment(self, image: Image.Image, boxes: list[Box]) -> list[Mask]:
        """Return the mask of the object in each box."""
        inputs = self.segment_inputs(
            images=image, input_boxes=[[list(b) for b in boxes]], return_tensors="pt"
        ).to(self.device)
        with self.torch.inference_mode():
            outputs = self.segmenter(**inputs, multimask_output=False)
        masks = self.segment_inputs.post_process_masks(
            outputs.pred_masks.cpu(), inputs["original_sizes"].cpu()
        )[0]
        return [np.asarray(mask[0]).astype(np.bool_) for mask in masks]
