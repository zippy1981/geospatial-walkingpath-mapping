# 0023. Find the road surface and put bollards on paved ground only

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

Bollards need solid ground. They can't be anchored in gravel or packed earth, so when a sign
stands by an unpaved road, the proposal has to put the bollards on the nearest paved ground
instead. They must also be spaced to stop cars and side-by-sides (UTVs, about 50 inches
wide) while letting bicycles, trailers and wheelchairs through.

## Decision

- **Finding the surface:** we use the Grounding DINO and SAM 2 models already used for signs
  ([ADR 0018](0018-local-models-for-sign-removal.md)), so there is nothing new to download.
  Grounding DINO is asked for "asphalt. concrete. gravel. dirt. grass. leaves." Its own
  labels run the words together ("asphalt road concrete pavement gravel road"), so instead
  each box is scored for each word from the model's token scores, and the best word names it.
  SAM 2 outlines each box. Where outlines overlap, the higher score wins. The result is
  saved as two masks, `mask-paved.png` and `mask-unpaved.png`.
- **The sign's surface:** decided from the road around the foot of the signpost, with road
  pixels counting for less the farther they are from the foot. It is saved in a `surfaces`
  table as paved, unpaved or unknown, with how sure it is. Without a sign, the road nearest
  where the photographer stood is used.
- **Corrections:** the review app shows the masks and the label, and both can be corrected
  by hand. Corrections are kept unless the surface is found again on purpose (`--redetect`).
- **Placing:** if the sign stands by unpaved ground, clicks on unpaved ground are refused.
  "Suggest positions" (and `walkpath bollards suggest`) puts a row across the paved ground
  nearest the sign. It crosses level with the sign's foot if the paved ground reaches that
  far, or the middle of the nearest paved stretch if it doesn't. Specks and slivers of mask
  are ignored.
- **Spacing:** the outer bollards stand at the road's edges, so nothing gets around them.
  There are as many as needed for no gap to be wider than the clear gap: 48 inches by
  default, set with `bollard.clear_gap` or on the Bollards page. A path too narrow for two
  bollards with 36 inches between them gets one bollard, in the middle.
- **Checking:** a "Show sizes" layer draws the estimated road width, the sign's size and
  height, the bollards' size and every gap, in red if it is wider than the clear gap or
  narrower than 36 inches (the ADA minimum). It is also in the GIMP file, hidden.

## Alternatives considered

- **A separate image classifier (such as CLIP) for the surface.** Possibly more accurate,
  but another large model to download and pin. Close-up crops around the sign, tried with
  Grounding DINO, didn't fix its mistakes either.
- **Telling gravel from leaf litter by color.** Winter leaf litter turned out to be as
  grey as gravel (median saturation 0.09 against 0.11), so color doesn't separate them.
- **Gaps that end at the road's edges, without bollards there.** Fewer bollards, but a
  side-by-side could drive around the outer ones on the verge.

## Consequences

- The models mistake some surfaces. In the first five photographs, leaf litter beside an
  asphalt path was taken for gravel, so that sign was marked as unpaved. Every result needs
  checking in the review app, which is quick to correct.
- Sizes are only as good as the estimated perspective, and the perspective is itself based
  on the sign being 24 inches high. They are labelled as estimates.
- When the paved ground runs past the edge of the photograph, the row ends at the edge.
- `walkpath signs process` now also finds the surface, which takes about as long again as
  finding the signs.
