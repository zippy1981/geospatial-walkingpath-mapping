# 0022. Review and correct pictures in a local Streamlit app

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

Every mask and bollard position needs a person to check it, and often to correct it with the
picture in view. The command line can't do that.

## Decision

- `walkpath review` starts a [Streamlit](https://streamlit.io/) app that only listens on
  `localhost`. It is in the optional `review` extra.
- The page (`review_app.py`) only handles controls. What it does to pictures and masks is in
  `review.py`, and everything else uses the same functions as the command line.
- Changes are saved to the database at once. The page keeps nothing of its own except one
  step of undo for masks.
- Moving a bollard shows an outline immediately. Blender only runs when asked to.
- `streamlit-image-coordinates` reports clicks and drags on the picture. Masks are corrected
  by dragging lines and rectangles.
- The map links to `?photo=<id>` to open a photograph in the app.

## Alternatives considered

- **`streamlit-drawable-canvas`.** Offers freehand painting, but it would be a second
  component for something lines and rectangles do well enough for signs and posts.
- **A custom JavaScript app.** Smoother, but a second language and toolchain to maintain.
- **Correcting masks in GIMP.** Still possible, because masks are ordinary PNG files.

## Consequences

- The app is for one person at a time, on their own computer. It has no login.
- Tests run the page without a browser, with clicks simulated.
