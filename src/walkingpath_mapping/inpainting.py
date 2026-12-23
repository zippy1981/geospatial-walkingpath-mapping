"""Reconstruct the background behind removed objects (see ADR 0018)."""

from collections.abc import Callable, Iterator
from typing import Any

import cv2
import numpy as np

from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import Mask, Pixels

TILE = 512
LAMA = ("Carve/LaMa-ONNX", "lama_fp32.onnx", "c3c0c9e468934d62e79c329e35d82dd09ff8c444")

# Fills the masked part of a TILE x TILE image.
type Fill = Callable[[Pixels, Mask], Pixels]


def telea_fill(image: Pixels, mask: Mask) -> Pixels:
    """Fill by smearing the surroundings inward. Needs no model, but looks blurry."""
    return np.asarray(cv2.inpaint(image, mask.astype(np.uint8), 5, cv2.INPAINT_TELEA), np.uint8)


def lama_fill() -> Fill:  # pragma: no cover - needs the ai extra and a model download
    """Load LaMa, which runs on the CPU."""
    try:
        import onnxruntime
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise WalkingPathError(
            "LaMa needs the AI packages. Run: pip install -e '.[ai]', "
            "or use --inpainter telea for a rough result."
        ) from exc
    repository, filename, revision = LAMA
    session: Any = onnxruntime.InferenceSession(
        hf_hub_download(repository, filename, revision=revision),
        providers=["CPUExecutionProvider"],
    )
    image_name, mask_name = (i.name for i in session.get_inputs())

    def fill(image: Pixels, mask: Mask) -> Pixels:
        tensors = {
            image_name: (image.transpose(2, 0, 1)[None] / 255).astype(np.float32),
            mask_name: mask[None, None].astype(np.float32),
        }
        output = session.run(None, tensors)[0][0]
        return np.asarray(output.transpose(1, 2, 0).clip(0, 255), np.uint8)

    return fill


def _slices(mask: Mask) -> Iterator[tuple[slice, slice, int]]:
    """Cut a mask into pieces about as long as they are thick, with a context size for each."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    for left, top, width, height, _ in stats[1:count].tolist():
        thickness = min(width, height)
        context = max(TILE, round(thickness * 2.5))
        step = max(thickness, context // 3)
        for y in range(top, top + height, step):
            for x in range(left, left + width, step):
                yield (
                    slice(y, min(y + step, top + height)),
                    slice(x, min(x + step, left + width)),
                    context,
                )


def _window(piece: slice, size: int, limit: int) -> slice:
    """Return a stretch of the given size centered on the piece, inside the image."""
    size = min(size, limit)
    start = (piece.start + piece.stop - size) // 2
    start = max(0, min(start, limit - size))
    return slice(start, start + size)


def inpaint(image: Pixels, masks: list[Mask], fill: Fill) -> Pixels:
    """Fill the masked areas, leaving every other pixel exactly as it was.

    Models work on small tiles, so each mask is filled piece by piece at the highest
    resolution its thickness allows: a thin signpost keeps full detail, even though the
    sign above it needs a scaled-down tile. Give the masks from thinnest to thickest.
    """
    height, width = image.shape[:2]
    margin = max(3, round(max(height, width) * 0.003))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * margin + 1, 2 * margin + 1))
    grown = [cv2.dilate(m.astype(np.uint8), kernel).astype(np.bool_) for m in masks]
    remaining: Mask = np.zeros((height, width), dtype=np.bool_)
    for mask in grown:
        remaining |= mask
    result = image.copy()
    for mask in grown:
        for rows, columns, context in _slices(mask):
            piece = remaining[rows, columns] & mask[rows, columns]
            if not piece.any():
                continue
            window = (_window(rows, context, height), _window(columns, context, width))
            crop = result[window]
            hole = remaining[window].astype(np.float32)
            tile = cv2.resize(crop, (TILE, TILE), interpolation=cv2.INTER_AREA)
            # Any partly masked pixel counts, or traces of the sign would bleed into the fill.
            tile_hole = cv2.resize(hole, (TILE, TILE), interpolation=cv2.INTER_AREA) > 0
            filled = cv2.resize(
                fill(np.asarray(tile, np.uint8), tile_hole),
                (crop.shape[1], crop.shape[0]),
                interpolation=cv2.INTER_CUBIC,
            )
            inner = filled[
                rows.start - window[0].start : rows.stop - window[0].start,
                columns.start - window[1].start : columns.stop - window[1].start,
            ]
            result[rows, columns][piece] = inner[piece]
            remaining[rows, columns][piece] = False
    return result
