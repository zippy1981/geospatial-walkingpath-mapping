# 0021. Let GIMP 3 itself write the layered files

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

The pictures must stay editable in GIMP, with the original, the sign removal, each bollard
and each shadow in separate layers. XCF is GIMP's internal format. It has no stable
specification for other programs to write.

## Decision

- `walkpath export xcf` hands the layers to GIMP 3 as PNG files. GIMP's console program,
  running a small Python script without a window, assembles and saves the file.
- The script only uses GIMP's own Python and imports nothing from this project, so the two
  Python versions don't need to match.
- GIMP reopens every file it saved and reports the size and layers. The export fails, and
  an existing file is kept, unless they are exactly as expected.
- Shadow strength is the layers' opacity, so it can still be changed in GIMP.
- The layer order, from the top: Bollards, Bollard Shadows, Signage Removal, Original
  Photograph.
- The `gimp` setting can be a program or a whole command, such as GIMP in a container.

## Alternatives considered

- **Writing XCF from Python directly.** Unofficial writers lag behind the format.
- **OpenRaster or layered TIFF.** Open formats, but they lose groups or opacity in GIMP.
- **GIMP 2.** Its Python support is Python 2 only.

## Consequences

- Exporting needs GIMP 3. Everything else, including the preview pictures, works without it.
- The integration test only runs where GIMP 3 is found, or `WALKPATH_TEST_GIMP` holds a
  command that starts it. CI has no GIMP 3, so it skips that test.
