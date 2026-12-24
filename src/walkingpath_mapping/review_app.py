"""The review page. Streamlit runs this file; start it with ``walkpath review``."""

import re
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import streamlit as st
from PIL import Image, ImageDraw, ImageFont
from streamlit_image_coordinates import streamlit_image_coordinates

from walkingpath_mapping.bollards import (
    CATALOGUE,
    INCH,
    BollardKind,
    BollardModel,
    configured_model,
)
from walkingpath_mapping.commands.bollards import (
    preview_path,
    render_photo,
    suggested_row,
)
from walkingpath_mapping.commands.export import export_photo
from walkingpath_mapping.commands.markers import find as find_wood
from walkingpath_mapping.commands.markers import gets_bands, marker_layers, wooden_parts
from walkingpath_mapping.commands.photos import describe, map_photos
from walkingpath_mapping.commands.signs import process, surface
from walkingpath_mapping.composition import (
    LABEL,
    Placement,
    Scene,
    background,
    load_placements,
    load_scene,
    photo_camera,
    photo_model,
    save_composition,
    spaced_by_gap,
)
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Database, Photograph, Status
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.gimp_export import gimp_command
from walkingpath_mapping.layout import allowed
from walkingpath_mapping.project import output_dir, project_database, work_dir
from walkingpath_mapping.review import (
    draw_on_mask,
    mask_path,
    original_picture,
    read_mask,
    save_edited_mask,
    shrink,
    with_detections,
    with_masks,
    with_outlines,
    with_sizes,
)
from walkingpath_mapping.signs import MaskType, PhotoFiles, classify_surface, photo_files
from walkingpath_mapping.sizes import photo_measures
from walkingpath_mapping.surface import Surface

WIDTH = 1000
COLLAPSED = f"{LABEL}, bollards collapsed"
PHOTO_LINK = re.compile(r'href="[^"]*/\?photo=(\d+)"')
VIEWS = ["Original", "Detected signs", "Masks", "Without signs", LABEL, COLLAPSED]
MASKS: dict[str, MaskType | Surface | None] = {
    "Sign face": MaskType.FACE,
    "Signpost": MaskType.POST,
    "Mounting hardware": MaskType.HARDWARE,
    "Foreground (stays in front of bollards)": None,
    "Paved ground": Surface.PAVED,
    "Unpaved ground (gravel, packed earth)": Surface.UNPAVED,
}
SURFACE_NAMES = {
    Surface.PAVED: "Paved (asphalt, concrete)",
    Surface.UNPAVED: "Unpaved (gravel, packed earth)",
    Surface.UNKNOWN: "Unknown",
}
PAGES = ["Compare", "Signs", "Bollards", "Markers", "Map"]


@st.cache_data(max_entries=20, show_spinner=False)
def small_file(path: str, modified: int) -> Image.Image:
    """Load a picture for display, again whenever the file changes."""
    with Image.open(path) as image:
        return shrink(image.convert("RGB"), WIDTH)


def shown_file(path: Path) -> Image.Image | None:
    return small_file(str(path), path.stat().st_mtime_ns) if path.exists() else None


@st.cache_data(max_entries=20, show_spinner=False)
def shown_original(photo: Photograph) -> Image.Image:
    return original_picture(photo, WIDTH)


def pick(image: Image.Image, name: str, *, drag: bool = False) -> list[tuple[float, float]] | None:
    """Show a picture and return where it was newly clicked, or dragged, as fractions."""
    # A new key after each use, so the same click isn't handled twice.
    turn = st.session_state.setdefault("turn", 0)
    spot = streamlit_image_coordinates(
        image, key=f"{name}-{turn}", click_and_drag=drag, use_column_width="always"
    )
    if not spot:
        return None
    st.session_state["turn"] = turn + 1
    pairs = [("x1", "y1"), ("x2", "y2")] if drag else [("x", "y")]
    return [(spot[x] / spot["width"], spot[y] / spot["height"]) for x, y in pairs]


def rendered(database: Database, photo: Photograph, *, collapsed: bool) -> Path | None:
    """Return a finished picture, rendering it first if it is missing or out of date.

    Pictures rendered before collapsed bollards existed have no collapsed version yet.
    """
    wanted = database.placements(photo.id) or (not collapsed and gets_bands(database, photo))
    if not wanted:
        return None
    path = preview_path(photo, collapsed=collapsed)
    installed = preview_path(photo)
    stale = collapsed and installed.exists() and path.exists()
    if not path.exists() or (stale and path.stat().st_mtime < installed.stat().st_mtime):
        with st.spinner("Rendering the bollards"):
            render_photo(database, photo)
    return path


def view(database: Database, photo: Photograph, files: PhotoFiles, name: str) -> Image.Image | None:
    """Return one of the pictures to compare."""
    original = shown_original(photo)
    if name == "Detected signs":
        return with_detections(original, files, original.width / photo.width)
    if name == "Masks":
        return with_masks(original, files)
    if name == "Without signs":
        return shown_file(files.inpainted)
    if name in (LABEL, COLLAPSED):
        path = rendered(database, photo, collapsed=name == COLLAPSED)
        return shown_file(path) if path else None
    return original


def measures_of(database: Database, photo: Photograph, files: PhotoFiles) -> list[Any]:
    """Return the estimated sizes to draw over the photograph."""
    scene = load_scene(database, photo, files)
    return photo_measures(
        photo_camera(photo, scene),
        files,
        photo_model(database, photo),
        load_placements(database, photo),
        scene.clear_gap,
    )


def sizes_toggle(key: str) -> bool:
    return st.toggle(
        "Show sizes",
        key=key,
        help="Estimated from the perspective. Red gaps would let a side-by-side through, "
        "or are narrower than the 36 inches a wheelchair needs.",
    )


def compare(database: Database, photo: Photograph, files: PhotoFiles) -> None:
    sizes = sizes_toggle("sizes-compare")
    measures = measures_of(database, photo, files) if sizes else []
    for column, default in zip(st.columns(2), (0, VIEWS.index(LABEL)), strict=True):
        with column:
            name = st.selectbox("Show", VIEWS, index=default, key=f"view-{default}")
            try:
                image = view(database, photo, files, name)
            except WalkingPathError as exc:
                st.error(str(exc))
                continue
            if image is None:
                st.info(
                    "No bollards placed yet. Place them on the Bollards page."
                    if name in (LABEL, COLLAPSED)
                    else "Not made yet."
                )
            else:
                st.image(with_sizes(image, measures, photo.width) if sizes else image)


def surface_controls(database: Database, photo: Photograph, files: PhotoFiles) -> None:
    """Show, and let the reviewer correct, what the road by the sign is made of."""
    saved = database.surface(photo.id)
    current = Surface(saved["label"]) if saved else Surface.UNKNOWN
    options: list[Surface] = list(SURFACE_NAMES)
    help_text = (
        "Bollards go on paved ground. If the sign is by gravel or packed earth, they go on "
        "the nearest paved ground instead."
    )
    chosen = st.selectbox(
        "The sign stands by",
        options,
        index=options.index(current),
        format_func=lambda option: SURFACE_NAMES[option],
        key=f"surface-{photo.id}",
        help=help_text,
    )
    if saved:
        by = "you" if saved["edited"] else f"detection, {saved['score']:.0%} of the road nearby"
        st.caption(f"Set by {by}.")
    if chosen is not None and chosen != current:
        database.save_surface(photo.id, chosen.value, 1.0, edited=True)
        st.rerun()
    left, right = st.columns(2)
    if left.button("Find the road again", help="Replaces surface masks that you changed."):
        with st.spinner("Finding the road surface. This takes about a minute."):
            surface(str(photo.id), redetect=True)
        st.rerun()
    if right.button("Decide from the masks", help="After correcting the ground masks."):
        classify_surface(database, photo, files)
        st.rerun()


def edit_signs(database: Database, photo: Photograph, files: PhotoFiles) -> None:
    controls, picture = st.columns([1, 3])
    with controls:
        name = st.radio("Mask", list(MASKS))
        add = st.radio("Drag on the picture to", ["Add", "Remove"], horizontal=True) == "Add"
        shape = st.radio("Shape", ["Line", "Rectangle"], horizontal=True)
        thickness = st.slider("Line thickness (%)", 0.2, 10.0, 1.5) / 100
        kind = MASKS[name]
        undo = st.session_state.get("undo")
        if st.button("Undo last change", disabled=undo is None or undo[0] != photo.id) and undo:
            save_edited_mask(database, photo, files, undo[1], undo[2])
            del st.session_state["undo"]
            st.rerun()
        st.divider()
        surface_controls(database, photo, files)
        st.divider()
        inpainter = st.radio("Reconstruct with", ["lama", "telea"], horizontal=True)
        if st.button(
            "Remove signs", type="primary", help="Finds signs first if there are no masks."
        ):
            with st.spinner("Removing signs. This takes about a minute."):
                process(str(photo.id), inpainter="lama" if inpainter == "lama" else "telea")
            st.rerun()
        if st.button("Find signs again", help="Replaces masks that you changed."):
            with st.spinner("Finding and removing signs. This takes about a minute."):
                process(str(photo.id), redetect=True)
            st.rerun()
    with picture:
        spots = pick(with_masks(shown_original(photo), files), f"mask-{photo.id}", drag=True)
    if spots:
        before = read_mask(mask_path(files, kind), photo)
        after = draw_on_mask(
            before,
            "Line" if shape == "Line" else "Rectangle",
            spots[0],
            spots[1],
            thickness=thickness,
            add=add,
        )
        st.session_state["undo"] = (photo.id, kind, before)
        save_edited_mask(database, photo, files, kind, after)
        st.rerun()


def scene_controls(scene: Scene, key: str) -> Scene:
    """Return the scene as changed with the controls."""
    with st.expander("Perspective"):
        horizon = st.slider("Horizon (from the top)", 0.0, 0.9, scene.horizon, 0.005, key=f"h{key}")
        eye = st.slider("Camera height (m)", 0.5, 3.0, scene.eye_height, 0.05, key=f"e{key}")
    with st.expander("Light and shadows"):
        light = scene.light
        light = replace(
            light,
            sky=st.slider("Sky", 0.0, 2.0, light.sky, key=f"s{key}"),
            sun=st.slider("Sun", 0.0, 3.0, light.sun, key=f"u{key}"),
            sun_direction=st.slider(
                "Sun direction", 0.0, 360.0, light.sun_direction, key=f"d{key}"
            ),
            sun_elevation=st.slider("Sun height", 10.0, 90.0, light.sun_elevation, key=f"v{key}"),
        )
        contact = st.slider("Contact shadow", 0.0, 1.0, scene.contact_shadow, key=f"c{key}")
        cast = st.slider("Cast shadow", 0.0, 1.0, scene.cast_shadow, key=f"a{key}")
    return Scene(horizon, eye, light, contact, cast)


def model_picker(database: Database, photo: Photograph) -> BollardModel:
    """Choose the photograph's bollard model, from the catalogue and the settings."""
    settings = get_settings().get("bollard")
    configured = configured_model(settings)
    current = photo_model(database, photo)
    models = {m.name: m for m in [configured, *CATALOGUE.values()]}
    names = list(models)
    name = st.selectbox(
        "Bollard",
        names,
        index=names.index(current.name) if current.name in names else 0,
        key=f"model-{photo.id}",
    )
    model = configured_model(settings, name) if name != configured.name else configured
    kind = {
        BollardKind.RETRACTABLE: "lowers into the ground",
        BollardKind.REMOVABLE: "lifts out",
        BollardKind.FOLD_DOWN: "folds down",
    }[model.kind]
    st.caption(f"{model.diameter / INCH:.1f} in across, {model.height / INCH:.1f} in high; {kind}")
    return model


def bollard_controls(
    placements: list[Placement], chosen: int, photo: Photograph
) -> list[Placement]:
    """Change one bollard, or put them all up or down."""
    changed = list(placements)
    if chosen >= 0:
        current = placements[chosen]
        key = f"{photo.id}-{chosen}-{current.x}-{current.y}"
        changed[chosen] = replace(
            current,
            scale=st.slider("Size", 0.3, 3.0, current.scale, 0.05, key=f"size{key}"),
            rotation=st.slider("Rotation", 0.0, 360.0, current.rotation, key=f"turn{key}"),
            z_order=int(
                st.number_input("Order (higher is in front)", value=current.z_order, key=f"z{key}")
            ),
            collapsed=st.toggle("Collapsed", current.collapsed, key=f"down{key}"),
        )
        if st.button("Remove this bollard"):
            del changed[chosen]
    if placements:
        up, down = st.columns(2)
        if up.button("All installed"):
            changed = [replace(p, collapsed=False) for p in changed]
        if down.button("All collapsed"):
            changed = [replace(p, collapsed=True) for p in changed]
    return changed


def edit_bollards(database: Database, photo: Photograph, files: PhotoFiles) -> None:
    scene = load_scene(database, photo, files)
    placements = load_placements(database, photo)
    saved = database.surface(photo.id)
    label = Surface(saved["label"]) if saved else Surface.UNKNOWN
    changed_scene, changed = scene, list(placements)
    controls, picture = st.columns([1, 3])
    with controls:
        model = model_picker(database, photo)
        choices = ["New bollard", *(f"Bollard {n}" for n in range(1, len(placements) + 1))]
        chosen = choices.index(st.selectbox("Click on the picture to place", choices)) - 1
        changed = bollard_controls(placements, chosen, photo)
        gap = st.number_input(
            "Widest gap (inches)",
            24.0,
            72.0,
            round(scene.clear_gap / INCH, 1),
            1.0,
            help="Narrow enough to stop cars and side-by-sides (about 50 inches wide), "
            "wide enough for bicycles and wheelchairs (36 inches).",
        )
        changed_scene = replace(scene, clear_gap=round(gap * INCH, 5))
        if st.button(
            "Suggest positions",
            help="A row across the paved ground nearest the sign, with no gap wider than this.",
        ):
            try:
                changed = suggested_row(database, photo)
            except WalkingPathError as exc:
                st.warning(str(exc))
        if len(placements) >= 2 and st.button(
            "Space evenly",
            help="From the leftmost to the rightmost bollard, with no gap wider than this.",
        ):
            ends = sorted(placements, key=lambda p: p.x)
            camera = photo_camera(photo, scene)
            changed = spaced_by_gap(camera, ends[0], ends[-1], model, changed_scene.clear_gap)
        if label is Surface.UNPAVED:
            st.caption("The sign is by unpaved ground, so bollards go on paved ground only.")
        changed_scene = scene_controls(changed_scene, str(photo.id))
        if st.button("Render", type="primary", disabled=not placements):
            with st.spinner("Rendering. New positions take about 10 seconds each."):
                render_photo(database, photo)
            st.success("Done. See the Compare tab.")
    with picture:
        sizes = sizes_toggle("sizes-bollards")
        base = shown_file(files.inpainted) or shown_original(photo)
        camera = photo_camera(photo, scene)
        shown = with_outlines(base, camera, model, placements)
        if sizes:
            shown = with_sizes(shown, measures_of(database, photo, files), photo.width)
        spots = pick(shown, f"place-{photo.id}")
    if spots:
        x, y = spots[0]
        if y <= scene.horizon:
            st.warning("A bollard can't stand above the horizon, the blue line.")
        elif not allowed(files.surfaces(), label, (x * photo.width, y * photo.height)):
            st.warning(
                "That's unpaved ground. This sign is by gravel or packed earth, so bollards "
                "go on the nearest paved ground."
            )
        elif chosen >= 0:
            changed[chosen] = replace(changed[chosen], x=x, y=y)
        else:
            changed.append(Placement(x, y))
    if (
        changed != placements
        or changed_scene != scene
        or model.name != photo_model(database, photo).name
    ):
        save_composition(database, photo, changed_scene, changed, model)
        st.rerun()


def with_bands(database: Database, photo: Photograph, files: PhotoFiles) -> Image.Image:
    """Return the photograph with the chosen reflective bands, and every part numbered."""
    base = background(photo, files)
    result = base.convert("RGBA")
    for layer in marker_layers(database, photo, base):
        result.alpha_composite(layer.image, layer.offset)
    shown = shrink(result.convert("RGB"), WIDTH)
    draw = ImageDraw.Draw(shown)
    scale = shown.width / base.width
    font = ImageFont.load_default(max(12, shown.width // 45))
    for number, (part, wanted, _) in enumerate(wooden_parts(database, photo, files), start=1):
        box = [v * scale for v in part.box]
        color = "lime" if part.marked else ("yellow" if wanted else "red")
        draw.rectangle(box, outline=color, width=2)
        draw.text((box[0] + 3, box[1] + 2), str(number), fill=color, font=font)
    return shown


def edit_markers(database: Database, photo: Photograph, files: PhotoFiles) -> None:
    """Choose which wooden posts and rails get reflective bands."""
    controls, picture = st.columns([1, 3])
    parts = wooden_parts(database, photo, files)
    with controls:
        st.caption(
            "Wooden posts and rails by the path without a reflective marker get two bands of "
            "reflective tape. Green: already marked. Yellow: gets bands. Red: left as it is."
        )
        if not parts:
            st.info(
                "No wooden posts or rails were found by the path."
                if files.wood.exists()
                else "Not looked for yet. Press 'Find posts and rails'."
            )
        for number, (part, wanted, _) in enumerate(parts, start=1):
            state = "already has a reflective marker" if part.marked else "has no marker"
            chosen = st.checkbox(
                f"{number}. {part.kind.value.capitalize()}: add bands",
                value=wanted,
                key=f"bands-{photo.id}-{number}",
                help=f"Detection says it {state}.",
            )
            if chosen != wanted:
                database.set_bands(photo.id, number, chosen)
                st.rerun()
        if st.button("Find posts and rails", help="Replaces the choices above."):
            with st.spinner("Finding wooden posts and rails. This takes about a minute."):
                find_wood(str(photo.id), redetect=True)
            st.rerun()
        if st.button("Render", type="primary", key="render-markers"):
            with st.spinner("Rendering"):
                render_photo(database, photo)
            st.success("Done. See the Compare tab.")
    with picture:
        st.image(with_bands(database, photo, files))


def show_map(database: Database) -> None:
    """Show the map of the photographs, made again if asked."""
    path = output_dir() / "map" / "index.html"
    if st.button("Update map", key="update-map-page"):
        st.success(map_photos(review_url=app_url()))
    if not path.exists():
        st.info("No map yet. Press 'Update map'.")
        return
    st.caption("Click a photograph's marker, then 'Open in review app'.")
    url = app_url()
    if url is None:
        st.iframe(path, height=720)
    else:
        # A map drawn elsewhere links to localhost; here it should open this app.
        st.iframe(relinked(path.read_text(encoding="utf-8"), url), height=720)


def relinked(page: str, url: str) -> str:
    """Point a map's 'Open in review app' links at ``url``."""
    return PHOTO_LINK.sub(lambda match: f'href="{url}/?photo={match[1]}"', page)


def app_url() -> str | None:
    """Return the address this app was opened at, for the map to link back to."""
    if get_settings().get("review_url"):
        return None
    try:
        url = st.context.url
    except (AttributeError, RuntimeError):  # pragma: no cover - older Streamlit
        return None
    if not url:
        return None
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None


def label(photo: Photograph, description: str | None) -> str:
    """How a photograph is named in the list: where it was taken, then its file."""
    if description:
        return f"{description} ({photo.filename}, {photo.processing_status})"
    return f"{photo.filename} ({photo.processing_status})"


def edit_description(database: Database, photo: Photograph) -> None:
    """Where the photograph was taken, as shown in the list of photographs."""
    key = f"description-{photo.id}"
    current = database.descriptions().get(photo.id, "")
    text = st.text_input("Where it was taken", current, key=key, placeholder="Not described yet")
    if text != current:
        database.save_description(photo.id, text, edited=True)
        st.rerun()
    if st.button(
        "Describe from the map",
        help="Describes every photograph from the OpenStreetMap streets and paths around it. "
        "Descriptions typed here are kept.",
    ):
        try:
            with st.spinner("Describing"):
                describe()
        except WalkingPathError as exc:
            st.error(str(exc))
            return
        st.session_state.pop(key, None)
        st.rerun()


def sidebar(database: Database, photo: Photograph, files: PhotoFiles) -> None:
    edit_description(database, photo)
    st.write(f"Status: **{photo.processing_status}**")
    approve, reject = st.columns(2)
    if approve.button("Approve", type="primary"):
        database.set_status(photo.id, Status.APPROVED)
        st.rerun()
    if reject.button("Reject"):
        database.set_status(photo.id, Status.REJECTED)
        st.rerun()
    if st.button("Export GIMP file"):
        try:
            with st.spinner("Exporting"):
                command = gimp_command(get_settings().get("gimp"))
                st.success(f"Saved {export_photo(database, photo, command)}")
        except WalkingPathError as exc:
            st.error(str(exc))
    if st.button("Update map"):
        st.success(map_photos(review_url=app_url()))
    st.caption("Processed pictures are proposals. They don't show existing conditions.")


def main() -> None:
    st.set_page_config("Footpath entrances", layout="wide")
    with project_database() as database:
        photographs = {photo.id: photo for photo in database.photographs()}
        descriptions = database.descriptions()
        if not photographs:
            st.info("No photographs. Run 'walkpath photos index' first.")
            return
        wanted = st.query_params.get("photo", "")
        ids = list(photographs)
        start = ids.index(int(wanted)) if wanted.isdecimal() and int(wanted) in ids else 0
        with st.sidebar:
            chosen = st.selectbox(
                "Photograph",
                ids,
                index=start,
                format_func=lambda i: label(photographs[i], descriptions.get(i)),
            )
        photo = photographs[chosen]
        files = photo_files(photo, work_dir())
        try:
            with st.sidebar:
                sidebar(database, photo, files)
            # Not st.tabs, which would run, and draw, every page each time.
            asked = st.query_params.get("page", "")
            page = st.segmented_control(
                "Page", PAGES, default=asked if asked in PAGES else "Compare", key="page"
            )
            if page == "Signs":
                edit_signs(database, photo, files)
            elif page == "Bollards":
                edit_bollards(database, photo, files)
            elif page == "Markers":
                edit_markers(database, photo, files)
            elif page == "Map":
                show_map(database)
            else:
                compare(database, photo, files)
        except (WalkingPathError, OSError) as exc:
            st.error(str(exc))


main()
