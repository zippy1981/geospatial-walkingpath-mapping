# 0018. Remove signs with Grounding DINO, SAM 2 and LaMa, run locally

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

Metal signs and their posts have to be removed from the photographs, and the background
behind them reconstructed. It must work without a GPU, without hosted services, and allow
every automatic decision to be corrected by hand.

## Decision

- **Detection:** Grounding DINO tiny finds signs from a text prompt. The prompt also names
  wooden posts, so that old posts are not mistaken for signs.
- **Segmentation:** SAM 2.1 tiny outlines what is in each box. The outline is split into the
  sign face (its wide rows) and the post.
- **Inpainting:** LaMa, as an ONNX model, fills the masked area. Its input is a fixed
  512 × 512 pixels, so the mask is filled piece by piece, each at the highest resolution its
  thickness allows. Pixels outside the (slightly grown) masks are never changed.
- Masks for the sign face, post and mounting hardware are separate PNG files, white where
  something is to be removed. Hardware is left empty for hand painting, because bolts and
  brackets are too small to detect reliably.
- Each step records a hash of everything it depends on: photograph, model revisions,
  settings and, for inpainting, the masks. A step only runs again when that hash changes.
  Hand-edited masks are never overwritten unless `--redetect` is given.
- The packages are in the optional `ai` extra. Tests use fake models.

| Model | Pinned download | License |
| ----- | --------------- | ------- |
| Grounding DINO tiny | `IDEA-Research/grounding-dino-tiny`, 0.7 GB | Apache-2.0 |
| SAM 2.1 Hiera tiny | `facebook/sam2.1-hiera-tiny`, 0.2 GB | Apache-2.0 |
| LaMa (big-lama) | `Carve/LaMa-ONNX`, 0.2 GB | Apache-2.0 |

All three licenses allow commercial use. Models are downloaded from Hugging Face on first
use, pinned to a revision, and are not redistributed with this project.

## Alternatives considered

- **OpenCV's Telea inpainting only.** Needs no model but smears large areas. It is kept as
  `--inpainter telea`, for when LaMa can't be installed.
- **Larger model variants.** The tiny ones already find every sign in our photographs, and
  take seconds instead of minutes on a CPU.
- **Diffusion inpainting.** Sharper, but slow without a GPU, and it invents objects that were
  never there. That would mislead in a picture of a real place.

## Consequences

- The filled background is a plausible reconstruction, not what is really behind the sign.
- LaMa always runs on the CPU. The `device` setting moves the other two models to a GPU.
