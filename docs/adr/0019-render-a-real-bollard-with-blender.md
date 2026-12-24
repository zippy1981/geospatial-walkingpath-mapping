# 0019. Render a real bollard product to scale with Blender

- **Status:** Accepted. The choice of product is superseded by
  [0024](0024-a-catalogue-of-bollard-models.md).
- **Date:** 2026-12-23

## Context

The pictures propose something that could really be bought and installed, so the bollard must
be a real product, look the same in every photograph and have the right size in each.

## Decision

- **Product:** the TrafficGuard RP3504 round post key lock bollard. Its
  [specification](https://www.trafficguard.net/hubfs/Spec%20Sheets/Round-Post-Key-Lock-Specifications.pdf)
  gives a 4.5 inch outside diameter, 36 inch height, RAL 1028 yellow powder coat as the
  standard finish, an internal cam lock, a removable lid and a galvanized filler piece that
  leaves a flush surface when the bollard is taken out.
- **Model:** built in Blender from those dimensions. We found no CAD model to download. The
  specification doesn't give the lid's thickness, the edge radius or where the keyhole is.
  The first two are small estimates, and the keyhole is left out rather than guessed.
- **Size and perspective:** the photograph's focal length (from EXIF), the height the camera
  was held at and the horizon place the bollard on the ground in three dimensions. Its size
  follows from its position, instead of being adjusted by eye.
- **Horizon:** estimated from the removed sign when there is one. "No Motor Vehicles" (R5-3)
  signs are 24 inches square, which gives the distance to the sign.
- **Layers:** the body, the soft contact shadow and the sun's cast shadow are separate
  transparent images. Shadows are rendered small and enlarged, because they are soft.
- Blender runs as a separate process: either the `bpy` package from the `render` extra, or an
  installed Blender named by the `blender` setting. Renders are cached by a hash of
  everything that affects them.

## Alternatives considered

- **Ideal Shield and Reliance Foundry bollards.** Also suitable. TrafficGuard's
  specification was the one we found that states the size, color and lock together.
- **Generative AI.** Draws a different bollard each time, at no particular size.
- **Stretching one ready-made picture of a bollard.** Gets the view of the lid and the shadows
  wrong as soon as the camera angle changes.

## Consequences

- The size is only as good as the flat ground, sign size and camera height assumptions.
  The horizon and each bollard's scale can be corrected by hand.
- `bpy` only supports one Python version per release, currently 3.13. Other versions need an
  installed Blender.
- Blender and `bpy` are GPL software. The images they render are not affected by that license.
