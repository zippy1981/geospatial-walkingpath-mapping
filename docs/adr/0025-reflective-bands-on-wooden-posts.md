# 0025. Add reflective bands to wooden posts and rails that lack a marker

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

Many entrances already have pressure-treated wooden posts or post-and-rail barriers. Most
have no reflective marker, so a cyclist can't see them at night. The proposal should show
them marked, along with the new bollards.

## Decision

- **Finding the wood:** we use the Grounding DINO and SAM 2 models already used for signs and
  the road surface ([ADR 0018](0018-local-models-for-sign-removal.md),
  [ADR 0023](0023-bollards-on-paved-ground.md)), scoring each box for every word of
  "wooden post. wooden rail. metal pole. tree trunk. reflective tape. road sign." Naming
  metal poles and tree trunks keeps them from being taken for wood. Where boxes overlap,
  the best-scoring one wins.
- **What counts:** only upright posts and rails across the path, not edging timbers lying on
  the ground. A post counts if:
  - it isn't the sign's own post;
  - it is at least 8% of the photograph's height (closer ones matter, distant ones don't);
  - it stands within six of its own widths of the road.

  A rail counts only if it touches such a post, which rules out loose logs.
- **Already marked:** a post has a marker if, in its top 40%, a stretch at least a quarter
  of its width long is mostly much brighter than the wood, or yellow. It also has one if the
  model found reflective tape near its top. A rail is checked along its whole length.
- **The bands:** each part without a marker gets two 3-inch bands of reflective tape, 3
  inches apart, the first 2 inches below the top. A rail gets a band 6 inches in from each
  end, and more so that none are over 4 feet apart. The tape is safety yellow, like the
  bollards. The colour, sizes and number of bands are set in `[markers]`.
- **Scale:** the bands are sized from how wide the wood looks, taking a post to be 7.5 inches
  wide (`markers.post_width`). The perspective isn't used, because photographs without a sign
  have only a guessed horizon, which made bands on neighbouring posts differ in size.
- **Drawing:** the bands are drawn in 2D over the wood's outline, keeping its light and shade
  so the tape follows the grain and the curve of the post. They are a layer of their own,
  under the bollards, in both the installed and the collapsed picture and in the GIMP file
  ("Reflective Markers").
- **Storage and corrections:** the outlines are saved in one numbered image (`wood.png`). Each
  part is a row in a `wooden_parts` table, with whether it has a marker and whether it gets
  bands. Whether it gets bands can be changed in the review app (Markers page) or with
  `walkpath markers set`. Those choices are kept unless the wood is found again on purpose.
  `walkpath signs process` finds the wood too, except when the sign masks were corrected by
  hand, so inpainting them never needs the models.

## Consequences

- Nothing new to download, and no Blender render: the bands are quick to redraw.
- In the five test photographs, the three bare posts of one entrance are found and nothing
  else. The sign's metal post, a log and green flagging tape are ignored.
- A post wider or narrower than 7.5 inches gets bands a little too narrow or too wide.
- Parts the models miss can't yet be added by hand.
