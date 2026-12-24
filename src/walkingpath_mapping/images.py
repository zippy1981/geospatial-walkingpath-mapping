"""Shared image file helpers. Originals are only ever read."""

from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageOps

type Pixels = NDArray[np.uint8]
type Mask = NDArray[np.bool_]


def open_upright(path: Path) -> Image.Image:
    """Open a photograph as RGB, turned the right way up. Its color profile is kept."""
    with Image.open(path) as image:
        upright = ImageOps.exif_transpose(image).convert("RGB")
        upright.info = {k: v for k, v in image.info.items() if k == "icc_profile"}
    return upright


def load_mask(path: Path) -> Mask:
    """Read a mask file; light pixels are selected."""
    with Image.open(path) as image:
        return np.asarray(image.convert("L")) > 127


def save_mask(mask: Mask, path: Path) -> None:
    """Write a mask as a black and white PNG."""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(mask.astype(np.uint8) * 255).save(path)
