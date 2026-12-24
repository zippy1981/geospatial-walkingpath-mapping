# 0027. Describe where photos were taken from OpenStreetMap streets and paths

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

The review app listed photos by file name, such as `PXL_20261223_122229756.jpg`. Nobody can
tell from that which entrance a photo shows. Each photo has a GPS position, and the phone
records the compass direction the camera faced.

## Decision

- `walkpath photos describe` writes a description of where each located photo was taken, such
  as "Entrance to the dirt footpath from Wadsworth Terrace at Union Avenue North, looking
  south", into a `descriptions` table.
- The streets and paths come from OpenStreetMap through the Overpass API: every `highway`
  way in the box around the photos, widened by 400 m. They are saved in `work/streets.json`
  and downloaded again only when a photo falls outside that box, or with `--refresh`. A busy
  server is asked twice more, after 5 and 20 seconds.
- The description is built from the nearest named street within 60 m:
  - "the end of" it, if one of its ends within 40 m joins no other named street;
  - "at" another named street that shares a node with it within 30 m;
  - otherwise the side of it the photo was taken from, such as "south side".
- A footpath, path, bike path or track that starts within 40 m is the entrance the photo
  shows. Its surface and name are given, and "to" the first other named street or path
  reached by following the paths joined to it.
- The compass direction is given in eight points, as recorded. Phones record magnetic north,
  about 13° west of true north in New Jersey, which rarely changes the point.
- A description typed in the review app is marked as edited and kept by later runs, unless
  `--redescribe` is passed.
- The review app's list of photos, and the map's popups and tooltips, show the description
  before the file name. Both credit "© OpenStreetMap contributors", as the ODbL requires.

## Alternatives considered

- **New Jersey's road centerlines.** They name streets but not footpaths, which are what the
  entrances lead to.
- **Reverse geocoding (Nominatim).** Returns an address, not the path or the corner, and its
  usage policy discourages automated use.
- **Writing every description by hand.** Still possible in the review app, but slow for many
  photos.

## Consequences

- Describing needs an internet connection once, and sends the box around the photos to the
  Overpass server. It sends no photos.
- Paths missing from OpenStreetMap aren't named; the description then names the street only.
  Adding them to OpenStreetMap and running with `--refresh` improves the descriptions.
- Photos indexed before this change need `walkpath photos index` again to read their compass
  direction; their status is kept.
