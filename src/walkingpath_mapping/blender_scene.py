"""Render one bollard and its shadows as transparent layers. Runs inside Blender.

Started as a separate process, either ``python blender_scene.py jobs.json`` with the ``bpy``
package or ``blender --background --python blender_scene.py -- jobs.json``, so it must not
import anything else from this project. ``bollards.render_job`` describes the jobs.
"""

import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy

# Shadows are soft, so they are rendered no larger than this and enlarged when used.
SHADOW_SIZE = 360  # pixels
BODY_SAMPLES = 32
SHADOW_SAMPLES = 24
SKY_COLOR = (0.9, 0.95, 1.0)
FLUSH_LID = 0.004  # meters above the ground; the same as in bollards.py


def material(name: str, color: list[float], roughness: float, metallic: float) -> Any:
    """Return a plain painted or metal surface."""
    result = bpy.data.materials.new(name)
    result.use_nodes = True
    shader = result.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    return result


def cylinder(name: str, radius: float, bottom: float, top: float, bevel: float) -> Any:
    """Return a smooth upright cylinder with rounded edges."""
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=128, radius=radius, depth=top - bottom, location=(0, 0, (top + bottom) / 2)
    )
    result = bpy.context.object
    result.name = name
    modifier = result.modifiers.new("Rounded edges", "BEVEL")
    modifier.width = bevel
    modifier.segments = 4
    bpy.ops.object.shade_auto_smooth(angle=math.radians(40))
    return result


def build_bollard(model: dict[str, Any], collapsed: bool) -> list[Any]:
    """Model the visible part of the bollard, with its foot at the origin.

    Lowered or lifted out, only its flush steel lid shows. Folded down, it lies along +Y.
    """
    radius, height = model["diameter"] / 2, model["height"]
    if collapsed and model["kind"] != "fold-down":
        steel = material("Steel", [0.55, 0.56, 0.57], 0.45, 1)
        lid = cylinder("Flush lid", radius, 0, FLUSH_LID, FLUSH_LID / 4)
        lid.data.materials.append(steel)
        return [lid]
    paint = material("Powder coat", model["color"], 0.35, 0)
    # The lid is a separate part on top of the post.
    seam = height - model["lid_thickness"]
    post = cylinder("Post", radius, 0, seam - 0.001, 0.001)
    lid = cylinder("Lid", radius, seam, height, model["edge_radius"])
    for part in (post, lid):
        part.data.materials.append(paint)
    return [post, lid]


def render_bollard(job: dict[str, Any]) -> None:
    """Render the body, the soft contact shadow and the sun's cast shadow."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    camera, light, image = job["camera"], job["light"], job["image"]

    collapsed = job.get("collapsed", False)
    parts = build_bollard(job["model"], collapsed)
    # Moved, sized and turned together, around the foot.
    holder = bpy.data.objects.new("Bollard", None)
    scene.collection.objects.link(holder)
    for part in parts:
        part.parent = holder
    holder.location = (*job["position"], 0)
    holder.scale = (job["scale"],) * 3
    holder.rotation_euler.z = math.radians(job["rotation"])
    if collapsed and job["model"]["kind"] == "fold-down":
        # Tipped over away from the camera, resting on its side.
        holder.rotation_euler.x = -math.pi / 2
        holder.location.z = job["model"]["diameter"] / 2 * job["scale"]

    # The camera stands at the origin of the ground plane, looking along +Y.
    lens = bpy.data.cameras.new("Camera")
    lens.sensor_fit = "HORIZONTAL"
    lens.sensor_width = 36
    lens.lens = camera["focal_length"] / image["width"] * 36
    lens.clip_start = 0.01
    eye = bpy.data.objects.new("Camera", lens)
    eye.location = (0, 0, camera["height"])
    eye.rotation_euler = (math.pi / 2 - camera["pitch"], 0, 0)
    scene.collection.objects.link(eye)
    scene.camera = eye

    bpy.ops.mesh.primitive_plane_add(size=200)
    ground = bpy.context.object
    ground.is_shadow_catcher = True

    world = bpy.data.worlds.new("Sky")
    world.use_nodes = True
    scene.world = world
    sky = world.node_tree.nodes["Background"]
    sky.inputs["Color"].default_value = (*SKY_COLOR, 1)
    lamp = bpy.data.lights.new("Sun", "SUN")
    lamp.angle = math.radians(light["sun_softness"])
    sun = bpy.data.objects.new("Sun", lamp)
    sun.rotation_euler = (
        math.radians(90 - light["sun_elevation"]),
        0,
        math.radians(light["sun_direction"]),
    )
    scene.collection.objects.link(sun)

    render = scene.render
    render.engine = "CYCLES"
    scene.cycles.use_denoising = True
    scene.cycles.seed = 0
    scene.cycles.max_bounces = 2
    scene.view_settings.view_transform = "Standard"
    render.film_transparent = True
    render.resolution_x, render.resolution_y = image["width"], image["height"]
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGBA"
    render.use_border = True
    render.use_crop_to_border = True

    def shoot(layer: str, sky_light: float, sun_light: float) -> None:
        body = layer == "body"
        region = job["regions"][layer]
        longest = max(region[2] - region[0], region[3] - region[1])
        reduced = max(1, min(100, 100 * SHADOW_SIZE // longest))
        render.resolution_percentage = 100 if body else reduced
        scene.cycles.samples = BODY_SAMPLES if body else SHADOW_SAMPLES
        render.border_min_x = region[0] / image["width"]
        render.border_max_x = region[2] / image["width"]
        render.border_min_y = 1 - region[3] / image["height"]
        render.border_max_y = 1 - region[1] / image["height"]
        sky.inputs["Strength"].default_value = sky_light
        lamp.energy = sun_light
        render.filepath = job["outputs"][layer]
        bpy.ops.render.render(write_still=True)

    ground.hide_render = True
    shoot("body", light["sky"], light["sun"])
    ground.hide_render = False
    for part in parts:
        part.visible_camera = False
    shoot("contact_shadow", 1, 0)
    shoot("cast_shadow", 0, 3)


if __name__ == "__main__":
    for item in json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8")):
        render_bollard(item)
