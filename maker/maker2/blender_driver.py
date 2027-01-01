"""Run exclusively via the installed Windows Blender binary, never from a bundle."""

import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def aim(obj, target):
    obj.rotation_euler = (
        (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()
    )


def build(scene, spec):
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    add = bpy.ops.mesh
    for body in spec["objects"]:
        {
            "cube": add.primitive_cube_add,
            "sphere": add.primitive_uv_sphere_add,
            "cylinder": add.primitive_cylinder_add,
            "torus": add.primitive_torus_add,
        }[body["shape"]]()
        obj = bpy.context.object
        obj.dimensions = body["size"]
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        if body["shape"] == "cube":
            bevel = obj.modifiers.new("Edge", "BEVEL")
            bevel.width = min(body["size"]) * 0.035
            bevel.segments = 3
        if body["shape"] in ("sphere", "torus"):
            bpy.ops.object.shade_smooth()
        mat = bpy.data.materials.new("Surface")
        mat.use_nodes = True
        inputs = mat.node_tree.nodes.get("Principled BSDF").inputs
        inputs["Base Color"].default_value = (*body["color"], 1)
        inputs["Roughness"].default_value = body["roughness"]
        inputs["Metallic"].default_value = body["metallic"]
        obj.data.materials.append(mat)
        for key in body["poses"]:
            obj.location = key["position"]
            obj.rotation_euler = tuple(math.radians(a) for a in key["rotation"])
            for attr in ("location", "rotation_euler"):
                obj.keyframe_insert(data_path=attr, frame=1 + key["frame"])
    bpy.ops.object.camera_add(location=spec["camera"])
    scene.camera = bpy.context.object
    scene.camera.data.lens = spec["lens"]
    aim(scene.camera, spec["target"])
    for position, power in [
        (spec["light"], 1100),
        ((-4, 2, 4), 650),
        ((0, -5, 2), 180),
    ]:
        bpy.ops.object.light_add(type="AREA", location=position)
        lamp = bpy.context.object
        lamp.data.energy = power
        lamp.data.size = 4
        aim(lamp, spec["target"])


def main():
    action, folder, output, width, height, samples = sys.argv[
        sys.argv.index("--") + 1 :
    ]
    folder, output = Path(folder), Path(output)
    job = json.loads((folder / "scene.json").read_text(encoding="utf8"))
    scene = bpy.context.scene
    spec = job["spec"]
    if action == "prepare" and not spec["source_sha256"]:
        build(scene, spec)
    if (
        not scene.camera
        or bpy.data.libraries
        or bpy.utils.blend_paths(absolute=True, packed=True)
    ):
        raise ValueError("Camera and self-contained packed dependencies required")
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.render.engine = "CYCLES"
    pref = bpy.context.preferences.addons["cycles"].preferences
    pref.compute_device_type = "OPTIX"
    pref.get_devices()
    if not any(d.type == "OPTIX" for d in pref.devices):
        raise RuntimeError("OptiX GPU unavailable")
    for d in pref.devices:
        d.use = d.type == "OPTIX"
    scene.cycles.device = "GPU"
    scene.frame_start = 1
    scene.frame_end = job["frames"]
    scene.frame_step = 1
    scene.render.fps = job["fps"]
    scene.render.fps_base = 1
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.resolution_percentage = 100
    scene.render.resolution_x = job["width"]
    scene.render.resolution_y = job["height"]
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.use_border = False
    scene.render.use_stamp = False
    scene.render.use_file_extension = True
    scene.render.use_overwrite = True
    scene.render.use_placeholder = False
    scene.render.use_multiview = False
    scene.cycles.samples = spec["samples"]
    if action == "prepare":
        bpy.ops.wm.save_as_mainfile(
            filepath=str(folder / "scene.blend"), check_existing=False
        )
    scene.render.resolution_x = int(width)
    scene.render.resolution_y = int(height)
    scene.cycles.samples = int(samples)
    if action == "prepare":
        for i, f in enumerate([1, (1 + job["frames"]) // 2, job["frames"]]):
            scene.frame_set(f)
            scene.render.filepath = str(output / f"probe{i}.png")
            bpy.ops.render.render(write_still=True)
    else:
        scene.render.filepath = str(output / "frame_######")
        bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
