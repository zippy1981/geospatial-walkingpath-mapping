# 0020. Rebuild every picture from saved parameters and separate layers

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

Bollards get moved many times before a picture is right. That must not repeat the slow sign
removal, and the pictures must never be mistaken for photographs of existing conditions.

## Decision

- A bollard is saved as the position of its foot, a scale correction, a rotation and an
  order. The horizon, camera height, light and shadow strength are saved per photograph.
  Everything is in the database, and any picture can be drawn again from it.
- Positions are fractions of the photograph's size.
- The light is matched to how bright the ground is in the photograph, and can be changed.
- Rows of bollards are spaced evenly on the ground, not in the picture.
- The picture is a list of named layers. The preview and the GIMP file are both made from
  that list, so they always match.
- An optional foreground mask keeps things in the photograph in front of the bollards.
- Previews have a visible "Proposed visualization" label, and say so in their metadata too.
- Moving a bollard in an approved or rejected picture sends it back to review.

## Alternatives considered

- **Saving only the finished picture.** Any change would mean starting over.
- **Estimating depth with another AI model**, to put bollards behind trees automatically.
  Unreliable around thin branches. Few bollards stand behind anything.

## Consequences

- Moving a bollard takes seconds, because only that bollard is rendered again.
- The previews don't contain the original's GPS position.
