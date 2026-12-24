"""Assemble a layered GIMP file. Runs inside GIMP 3's own Python, not this project's.

``gimp_export.py`` runs it with the path of a job file in ``JOB_FILE``. It must not import
anything else from this project.
"""

import json
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gimp", "3.0")
from gi.repository import Gimp, Gio  # noqa: E402


def describe(layers: list[Any]) -> list[Any]:
    """Return the names in a layer tree, from top to bottom."""
    return [
        [layer.get_name(), describe(layer.get_children())] if layer.is_group() else layer.get_name()
        for layer in layers
    ]


def build(job: dict[str, Any]) -> None:
    """Create the file, then open it again to report what it contains."""
    quiet = Gimp.RunMode.NONINTERACTIVE
    # Loading the photograph also gives the new file its size, resolution and color profile.
    image = Gimp.file_load(quiet, Gio.File.new_for_path(job["original"]))
    image.get_layers()[0].set_name("Original Photograph")
    groups: dict[str, Any] = {}
    for item in job["layers"]:  # from bottom to top
        group = groups.get(item["group"])
        if group is None:
            group = groups[item["group"]] = Gimp.GroupLayer.new(image, item["group"])
            image.insert_layer(group, None, 0)
        layer = Gimp.file_load_layer(quiet, image, Gio.File.new_for_path(item["path"]))
        layer.set_name(item["name"])
        image.insert_layer(layer, group, 0)
        layer.set_offsets(*item["offset"])
        layer.set_opacity(item["opacity"] * 100)
        layer.set_visible(item.get("visible", True))
    # A group whose layers are all hidden is hidden too, so it is easy to turn on.
    for group in groups.values():
        group.set_visible(any(child.get_visible() for child in group.get_children()))
    comment = job["comment"].encode()
    image.attach_parasite(Gimp.Parasite.new("gimp-comment", Gimp.PARASITE_PERSISTENT, comment))
    output = Gio.File.new_for_path(job["output"])
    Gimp.file_save(quiet, image, output, None)
    image.delete()

    saved = Gimp.file_load(quiet, output)
    report = {
        "gimp": Gimp.version(),
        "size": [saved.get_width(), saved.get_height()],
        "layers": describe(saved.get_layers()),
    }
    saved.delete()
    Path(job["report"]).write_text(json.dumps(report), encoding="utf-8")


build(json.loads(Path(globals()["JOB_FILE"]).read_text(encoding="utf-8")))
