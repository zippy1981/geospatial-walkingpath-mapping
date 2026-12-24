"""The review page. Streamlit runs this file; start it with ``walkpath review``."""

from dataclasses import replace
from pathlib import Path

import streamlit as st
from PIL import Image
from streamlit_image_coordinates import streamlit_image_coordinates

from walkingpath_mapping.bollards import configured_model
from walkingpath_mapping.commands.bollards import preview_path, render_photo
from walkingpath_mapping.commands.export import export_photo
from walkingpath_mapping.commands.photos import map_photos
from walkingpath_mapping.commands.signs import process
from walkingpath_mapping.composition import (
    LABEL,
    Placement,
    Scene,
    load_placements,
    load_scene,
    photo_camera,
    save_composition,
    spaced_evenly,
)
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Database, Photograph, Status
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.gimp_export import gimp_command
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.review import (
    draw_on_mask,
    original_picture,
    read_mask,
    save_edited_mask,
    shrink,
    with_detections,
    with_masks,
    with_outlines,
)
from walkingpath_mapping.signs import MaskType, PhotoFiles, photo_files

WIDTH = 1000
VIEWS = ["Original", "Detected signs", "Masks", "Without signs", LABEL]
MASKS = {
    "Sign face": MaskType.FACE,
    "Signpost": MaskType.POST,
    "Mounting hardware": MaskType.HARDWARE,
    "Foreground (stays in front of bollards)": None,
}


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


def view(photo: Photograph, files: PhotoFiles, name: str) -> Image.Image | None:
    """Return one of the pictures to compare."""
    original = shown_original(photo)
    if name == "Detected signs":
        return with_detections(original, files, original.width / photo.width)
    if name == "Masks":
        return with_masks(original, files)
    if name == "Without signs":
        return shown_file(files.inpainted)
    if name == LABEL:
        return shown_file(preview_path(photo))
    return original


def compare(photo: Photograph, files: PhotoFiles) -> None:
    for column, default in zip(st.columns(2), (0, len(VIEWS) - 1), strict=True):
        with column:
            name = st.selectbox("Show", VIEWS, index=default, key=f"view-{default}")
            image = view(photo, files, name)
            if image is None:
                st.info("Not made yet.")
            else:
                st.image(image)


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
        path = files.foreground if kind is None else files.mask(kind)
        before = read_mask(path, photo)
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


def edit_bollards(database: Database, photo: Photograph, files: PhotoFiles) -> None:
    model = configured_model(get_settings().get("bollard"))
    scene = load_scene(database, photo, files)
    placements = load_placements(database, photo)
    changed_scene, changed = scene, list(placements)
    controls, picture = st.columns([1, 3])
    with controls:
        st.caption(f"{model.name}, {model.height / 0.0254:.0f} inches high")
        choices = ["New bollard", *(f"Bollard {n}" for n in range(1, len(placements) + 1))]
        chosen = choices.index(st.selectbox("Click on the picture to place", choices)) - 1
        if chosen >= 0:
            current = placements[chosen]
            key = f"{photo.id}-{chosen}-{current.x}-{current.y}"
            changed[chosen] = replace(
                current,
                scale=st.slider("Size", 0.3, 3.0, current.scale, 0.05, key=f"size{key}"),
                rotation=st.slider("Rotation", 0.0, 360.0, current.rotation, key=f"turn{key}"),
                z_order=int(
                    st.number_input(
                        "Order (higher is in front)", value=current.z_order, key=f"z{key}"
                    )
                ),
            )
            if st.button("Remove this bollard"):
                del changed[chosen]
        if len(placements) >= 2:
            count = int(st.number_input("Bollards in a row", 2, 20, len(placements)))
            if st.button("Space evenly", help="From the leftmost to the rightmost bollard."):
                ends = sorted(placements, key=lambda p: p.x)
                changed = spaced_evenly(photo_camera(photo, scene), ends[0], ends[-1], count)
        changed_scene = scene_controls(scene, str(photo.id))
        if st.button("Render", type="primary", disabled=not placements):
            with st.spinner("Rendering. New positions take about 10 seconds each."):
                render_photo(database, photo)
            st.success("Done. See the Compare tab.")
    with picture:
        base = shown_file(files.inpainted) or shown_original(photo)
        spots = pick(
            with_outlines(base, photo_camera(photo, scene), model, placements), f"place-{photo.id}"
        )
    if spots:
        x, y = spots[0]
        if y <= scene.horizon:
            st.warning("A bollard can't stand above the horizon, the blue line.")
        elif chosen >= 0:
            changed[chosen] = replace(changed[chosen], x=x, y=y)
        else:
            changed.append(Placement(x, y))
    if changed != placements or changed_scene != scene:
        save_composition(database, photo, changed_scene, changed, model)
        st.rerun()


def sidebar(database: Database, photo: Photograph, files: PhotoFiles) -> None:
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
        st.success(map_photos())
    st.caption("Processed pictures are proposals. They don't show existing conditions.")


def main() -> None:
    st.set_page_config("Footpath entrances", layout="wide")
    with project_database() as database:
        photographs = {photo.id: photo for photo in database.photographs()}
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
                format_func=lambda i: (
                    f"{photographs[i].filename} ({photographs[i].processing_status})"
                ),
            )
        photo = photographs[chosen]
        files = photo_files(photo, work_dir())
        try:
            with st.sidebar:
                sidebar(database, photo, files)
            # Not st.tabs, which would run, and draw, every page each time.
            page = st.segmented_control(
                "Page", ["Compare", "Signs", "Bollards"], default="Compare", key="page"
            )
            if page == "Signs":
                edit_signs(database, photo, files)
            elif page == "Bollards":
                edit_bollards(database, photo, files)
            else:
                compare(photo, files)
        except (WalkingPathError, OSError) as exc:
            st.error(str(exc))


main()
