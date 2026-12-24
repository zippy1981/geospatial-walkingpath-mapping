"""``walkpath markers``: reflective bands on wooden posts and rails that lack them (ADR 0025)."""

from functools import cache

from cyclopts import App
from PIL import Image

from walkingpath_mapping.composition import Layer
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Database, Photograph
from walkingpath_mapping.detection import LocalSignModels
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.images import Mask
from walkingpath_mapping.markers import Bands, WoodenPart, WoodKind, configured_bands, draw_bands
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.signs import PhotoFiles, photo_files, process_wood

app = App(name="markers", help="Add reflective bands to wooden posts and rails without them.")

GROUP = "Reflective Markers"


def wooden_parts(
    database: Database, photo: Photograph, files: PhotoFiles
) -> list[tuple[WoodenPart, bool, Mask]]:
    """Return each wooden part found, whether it gets bands, and its outline."""
    rows = database.wooden_parts(photo.id)
    masks = files.wood_masks([row["number"] for row in rows])
    return [
        (
            WoodenPart(WoodKind(row["kind"]), row["box"], row["score"], row["marked"]),
            row["bands"],
            mask,
        )
        for row, mask in zip(rows, masks, strict=True)
    ]


def gets_bands(database: Database, photo: Photograph) -> bool:
    """Whether any wooden part of the photograph gets reflective bands."""
    return any(row["bands"] for row in database.wooden_parts(photo.id))


def marker_layers(
    database: Database,
    photo: Photograph,
    base: Image.Image,
    bands: Bands | None = None,
) -> list[Layer]:
    """Return the reflective bands to add, as one layer; none if nothing gets bands."""
    files = photo_files(photo, work_dir())
    chosen = [
        (part, mask)
        for part, wanted, mask in wooden_parts(database, photo, files)
        if wanted and mask.shape == (base.height, base.width)
    ]
    if not chosen:
        return []
    bands = bands or configured_bands(get_settings().get("markers"))
    layer = draw_bands(base, chosen, bands)
    box = layer.getbbox()
    if box is None:
        return []
    return [Layer(GROUP, "Reflective Bands", layer.crop(box), (box[0], box[1]))]


def describe(database: Database, photo: Photograph) -> list[str]:
    """Return a line for each wooden part: what it is, and what it gets."""
    lines = []
    for row in database.wooden_parts(photo.id):
        state = "has a marker" if row["marked"] else "no marker"
        action = "gets bands" if row["bands"] else "left as it is"
        lines.append(f"  {row['number']}. {row['kind']}: {state}, {action}")
    return lines


@app.command
def find(photo: str | None = None, *, redetect: bool = False) -> str:
    """Find wooden posts and rails by the path, and which lack a reflective marker.

    ``walkpath signs process`` does this too. Choices made by hand are kept.

    Parameters
    ----------
    photo
        File name or id of one photograph. Defaults to all of them.
    redetect
        Find them again, replacing choices made by hand.
    """
    device = get_settings().get("device", "cpu")
    models = cache(lambda: LocalSignModels(device))
    lines = []
    with project_database() as database:
        photographs = [database.photograph(photo)] if photo else database.photographs()
        if not photographs:
            raise WalkingPathError("No photographs. Run 'walkpath photos index' first.")
        for item in photographs:
            process_wood(database, item, work_dir(), models=models, redetect=redetect)
            parts = describe(database, item)
            lines.append(f"{item.filename}: {len(parts)} wooden post(s) or rail(s)")
            lines.extend(parts)
    return "\n".join(lines)


@app.command(name="set")
def set_bands(photo: str, number: int, *, bands: bool = True) -> str:
    """Choose whether one wooden part gets reflective bands.

    Parameters
    ----------
    photo
        File name or id of the photograph.
    number
        The part's number, as ``walkpath markers find`` lists it.
    bands
        Add bands (``--bands``), or leave the part as it is (``--no-bands``).
    """
    with project_database() as database:
        item = database.photograph(photo)
        numbers = [row["number"] for row in database.wooden_parts(item.id)]
        if number not in numbers:
            raise WalkingPathError(
                f"{item.filename} has no wooden part {number}. Run 'walkpath markers find'."
            )
        database.set_bands(item.id, number, bands)
        return "\n".join([f"{item.filename}:", *describe(database, item)])
