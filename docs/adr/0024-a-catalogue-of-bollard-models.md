# 0024. Choose from a catalogue of bollard models; default to a retractable one

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

[ADR 0019](0019-render-a-real-bollard-with-blender.md) chose the TrafficGuard RP3504, a
removable bollard: it is unlocked and lifted out, leaving a flush lid, and has to be carried
away. The proposal is better served by a bollard that is lowered into the ground with a key
and closes flush, with nothing to carry. Other products may be wanted later, and the
pictures should show the entrance both with the bollards up and with them out of the way.

## Decision

- `bollards.py` keeps a catalogue of models, each with its dimensions, color and kind:
  retractable (sinks into the ground), removable (lifts out) or fold-down (folds flat on a
  hinge at its base).
- The default is the **Source 4 Industries 4536RT**: 4.5 inches across, 35.5 inches high,
  steel, key-locked, retracting fully below ground and closing flush. The seller's listing
  gives no color, so it is drawn in safety yellow, the same as the RP3504.
- The RP3504 stays in the catalogue. The `bollard.model` setting picks a model by its short
  name ("4536RT", "RP3504") or its full name. The other `[bollard]` settings (diameter,
  height, color, kind…) change the chosen model, so another product can be described
  without changing the code.
- Each photograph keeps the model its bollards were placed as. Changing the default doesn't
  change existing pictures. The Bollards page can switch a photograph to another model.
- Each bollard can be **installed** or **collapsed**. A collapsed retractable or removable
  bollard shows as its flush steel lid. A collapsed fold-down bollard lies flat, in the
  direction of its rotation. Every picture is also rendered with all its bollards
  collapsed (`<photo>-collapsed.jpg`), and the GIMP file has those layers as hidden groups.

## Alternatives considered

- **Ameristar RMB and Calpipe LBMR.** Also retractable with flush lids, and with lift
  assist, but 5 to 8 inches across. Either can be added to the catalogue if wanted.
- **TrafficGuard's collapsible bollards.** They fold down, but leave a 3 to 4 inch hump
  rather than a flat surface, and are locked with a padlock or pin.

## Consequences

- The model's kind and the collapsed state are part of each render job, so the first render
  after this change renders every bollard again.
- A retractable bollard needs a hole about 4 to 5 feet deep with drainage under it, which is
  one more reason it goes on pavement ([ADR 0023](0023-bollards-on-paved-ground.md)).
- The 4536RT's top and edge details are estimates, as the RP3504's were.
