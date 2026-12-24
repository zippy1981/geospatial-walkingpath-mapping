# 0017. Draw the map as a standalone Folium page

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

People who will never install this app need to see where the entrances are, what is proposed
at each and how far along it is. Several photographs are often taken from the same spot, and
the phone can record exactly the same position for them.

## Decision

- `walkpath photos map` writes `output/map/index.html` with Folium (Leaflet) from the
  database alone. It can be regenerated at any time, and needs no server.
- Each status is a layer with its own marker color, so the layer control is the status filter.
- All layers share one marker cluster, which fans out photographs at the same position.
- Thumbnails are embedded. Links to full-size files are relative, so the project folder can
  be moved as a whole.
- The basemaps are the USGS National Map's topographic map and aerial photos. They are public
  domain, need no key and work from a page opened from disk.
- The page always says that processed images are proposed visualizations.

## Alternatives considered

- **A map inside the review app only.** Needs a running server and a Python install.
- **OpenStreetMap's own tiles.** Its servers answer 403 to a page opened from disk, because
  the browser sends no Referer.
- **CARTO basemaps.** They now need an API key.
- **Nudging markers apart.** Would show positions that the camera did not record.

## Consequences

- Leaflet and the basemap tiles load from the internet, so viewing needs a connection.
- The USGS basemaps only cover the United States, and look coarse when zoomed in far.
  [0026](0026-new-jersey-aerial-photos.md) adds sharper New Jersey aerial photos.
- The page shows exact photo positions. `output/` is git-ignored; share it deliberately.
