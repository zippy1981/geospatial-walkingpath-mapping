# 0026. Show New Jersey's own aerial photos on the map

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

The USGS aerial photos on the map (see [0017](0017-standalone-folium-map.md)) stop at about
2 m a pixel. Zoomed in to an entrance, houses and paths blur into blocks, so the map can't
show where a bollard or post stands.

## Decision

- The map's first basemap, shown when it opens, is the NJ Office of GIS's 2020 natural color
  orthophotos, from their cached tile service at `maps.nj.gov`. They are 1 ft a pixel
  (tiles to zoom 20) and were taken in April 2020, with the leaves off.
- The state offers them free and "as is". It asks for credit to the NJ Office of Information
  Technology, Office of GIS, with 2020 as the reference date; the map's attribution says so.
- The service needs no key and works from a page opened from disk.
- The USGS aerial photos and topographic map stay in the layer control.

## Alternatives considered

- **Esri World Imagery.** Its current service needs an ArcGIS account and API key, which
  would sit in the map file. Its terms need Esri's and its providers' credit. The old keyless
  address is no longer updated and may be turned off.
- **USGS NAIP.** Public domain, but no sharper than the USGS layer already on the map.
- **Newer NJ imagery from `img.nj.gov`.** It answers automated requests with a bot check.

## Consequences

- Outside New Jersey this layer is blank; switch to a USGS layer.
- The photos are from 2020, so recent changes don't show. The state may stop or move the
  service without notice; then the USGS layers remain.
