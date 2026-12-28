"""Build the stylized presenter demo inside Blender through the official MCP.

The script is executed by the Blender MCP ``execute_blender_code`` tool.  It
sets ``result`` to a JSON-serialisable scene summary as required by the
official server.  Final animation rendering is intentionally a separate
background Blender step so the approved scene is deterministic.
"""

import math
import os

import bpy
from mathutils import Vector


OUT_DIR = os.environ.get("MAKER_BLENDER_DEMO_OUT") or os.path.abspath(
    os.path.join("output", "blender_mcp_demo")
)
BLEND_PATH = os.path.join(OUT_DIR, "mcp_humanoid_demo.blend")
MOVIE_PATH = os.path.join(OUT_DIR, "mcp_humanoid_demo.mp4")
os.makedirs(OUT_DIR, exist_ok=True)

scene = bpy.context.scene
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
for collection in list(bpy.data.collections):
    bpy.data.collections.remove(collection)
for material in list(bpy.data.materials):
    bpy.data.materials.remove(material)


def material(
    name,
    color,
    *,
    metallic=0.0,
    roughness=0.35,
    emission=None,
    emission_strength=0.0,
):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.diffuse_color = (*color, 1.0)
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if emission is not None:
        emission_input = bsdf.inputs.get("Emission Color") or bsdf.inputs.get("Emission")
        if emission_input is not None:
            emission_input.default_value = (*emission, 1.0)
        strength_input = bsdf.inputs.get("Emission Strength")
        if strength_input is not None:
            strength_input.default_value = emission_strength
    return mat


mat_body = material("Suit · midnight alloy", (0.018, 0.045, 0.095), metallic=0.58, roughness=0.28)
mat_graphite = material("Armor · graphite", (0.025, 0.032, 0.048), metallic=0.5, roughness=0.3)
mat_pearl = material("Shell · pearl ceramic", (0.64, 0.72, 0.77), metallic=0.35, roughness=0.22)
mat_teal = material("Armor · ion teal", (0.008, 0.29, 0.34), metallic=0.72, roughness=0.22)
mat_cyan = material(
    "Light · electric cyan",
    (0.0, 0.34, 0.5),
    metallic=0.1,
    roughness=0.18,
    emission=(0.0, 0.55, 1.0),
    emission_strength=7.0,
)
mat_orange = material(
    "Light · signal orange",
    (0.7, 0.075, 0.015),
    metallic=0.05,
    roughness=0.2,
    emission=(1.0, 0.12, 0.025),
    emission_strength=5.5,
)
mat_white_light = material(
    "Light · soft white",
    (0.55, 0.68, 0.76),
    emission=(0.55, 0.74, 1.0),
    emission_strength=2.5,
)
mat_visor = material("Visor · obsidian glass", (0.003, 0.006, 0.01), metallic=0.72, roughness=0.08)
mat_floor = material("Stage · basalt", (0.012, 0.018, 0.028), metallic=0.36, roughness=0.25)
mat_wall = material("Stage · wall", (0.009, 0.013, 0.022), metallic=0.12, roughness=0.44)


def assign(obj, mat):
    obj.data.materials.append(mat)
    return obj


def smooth(obj):
    if obj.type == "MESH":
        for poly in obj.data.polygons:
            poly.use_smooth = True


def parent(obj, pivot):
    bpy.context.view_layer.update()
    world = obj.matrix_world.copy()
    obj.parent = pivot
    obj.matrix_world = world
    return obj


def empty(name, location=(0, 0, 0), parent_obj=None):
    obj = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(obj)
    obj.empty_display_size = 0.18
    obj.location = location
    if parent_obj is not None:
        parent(obj, parent_obj)
    bpy.context.view_layer.update()
    return obj


def uv_sphere(name, location, scale, mat, *, segments=32, rings=20, parent_obj=None):
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=segments,
        ring_count=rings,
        radius=1.0,
        location=location,
    )
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    smooth(obj)
    assign(obj, mat)
    if parent_obj is not None:
        parent(obj, parent_obj)
    return obj


def rounded_cube(name, location, size, mat, *, bevel=0.1, rotation=(0, 0, 0), parent_obj=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=location, rotation=rotation)
    obj = bpy.context.object
    obj.name = name
    obj.scale = size
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    assign(obj, mat)
    mod = obj.modifiers.new("Soft machined edges", "BEVEL")
    mod.width = bevel
    mod.segments = 3
    smooth(obj)
    if parent_obj is not None:
        parent(obj, parent_obj)
    return obj


def cylinder_between(name, start, end, radius, mat, *, parent_obj=None, vertices=24):
    a = Vector(start)
    b = Vector(end)
    delta = b - a
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=vertices,
        radius=radius,
        depth=delta.length,
        location=(a + b) * 0.5,
    )
    obj = bpy.context.object
    obj.name = name
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = delta.to_track_quat("Z", "Y")
    assign(obj, mat)
    bevel = obj.modifiers.new("Edge highlight", "BEVEL")
    bevel.width = radius * 0.14
    bevel.segments = 2
    smooth(obj)
    if parent_obj is not None:
        parent(obj, parent_obj)
    return obj


def torus(name, location, major, minor, mat, *, rotation=(0, 0, 0), parent_obj=None):
    bpy.ops.mesh.primitive_torus_add(
        major_radius=major,
        minor_radius=minor,
        major_segments=96,
        minor_segments=8,
        location=location,
        rotation=rotation,
    )
    obj = bpy.context.object
    obj.name = name
    assign(obj, mat)
    smooth(obj)
    if parent_obj is not None:
        parent(obj, parent_obj)
    return obj


def light(name, kind, location, energy, color, size, target=(0, 0, 1.5)):
    data = bpy.data.lights.new(name, kind)
    data.energy = energy
    data.color = color
    if kind == "AREA":
        data.shape = "DISK"
        data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    direction = Vector(target) - Vector(location)
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


scene.render.engine = "BLENDER_EEVEE"
scene.render.resolution_x = 960
scene.render.resolution_y = 540
scene.render.resolution_percentage = 100
scene.render.fps = 24
scene.render.fps_base = 1.0
scene.frame_start = 1
scene.frame_end = 96
scene.render.film_transparent = False
scene.render.image_settings.media_type = "VIDEO"
scene.render.image_settings.file_format = "FFMPEG"
scene.render.ffmpeg.format = "MPEG4"
scene.render.ffmpeg.codec = "H264"
scene.render.ffmpeg.constant_rate_factor = "HIGH"
try:
    scene.render.ffmpeg.ffmpeg_preset = "GOOD"
except TypeError:
    pass
scene.render.ffmpeg.audio_codec = "NONE"
scene.render.filepath = MOVIE_PATH
try:
    scene.view_settings.look = "AgX - Medium High Contrast"
except TypeError:
    pass
try:
    scene.eevee.taa_render_samples = 32
except AttributeError:
    pass

world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
background = world.node_tree.nodes.get("Background")
background.inputs["Color"].default_value = (0.004, 0.008, 0.02, 1.0)
background.inputs["Strength"].default_value = 0.22

# Stage and background.
bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, 0))
floor = bpy.context.object
floor.name = "Stage floor"
assign(floor, mat_floor)
rounded_cube("Circular dais", (0, 0, 0.055), (2.6, 2.6, 0.11), mat_graphite, bevel=0.28, rotation=(0, 0, math.radians(45)))
rounded_cube("Back wall", (0, 3.4, 2.5), (10.0, 0.12, 5.0), mat_wall, bevel=0.04)
torus("Dais light ring", (0, 0, 0.125), 1.38, 0.014, mat_cyan)

# Strong geometric shapes behind the presenter.
for side in (-1, 1):
    rounded_cube(
        f"Backdrop fin {side}",
        (side * 3.15, 2.9, 2.35),
        (0.12, 0.18, 3.8),
        mat_teal if side < 0 else mat_graphite,
        bevel=0.05,
    )
    rounded_cube(
        f"Backdrop neon {side}",
        (side * 2.86, 2.78, 2.20),
        (0.025, 0.03, 2.25),
        mat_cyan if side < 0 else mat_orange,
        bevel=0.01,
    )

title_curve = bpy.data.curves.new("MCP title", "FONT")
title_curve.body = "BLENDER MCP"
title_curve.size = 0.29
title_curve.align_x = "CENTER"
title_curve.extrude = 0.025
title_curve.bevel_depth = 0.008
title = bpy.data.objects.new("BLENDER MCP title", title_curve)
bpy.context.collection.objects.link(title)
title.location = (0, 2.70, 3.12)
title.rotation_euler = (math.radians(90), 0, 0)
assign(title, mat_white_light)

sub_curve = bpy.data.curves.new("Demo subtitle", "FONT")
sub_curve.body = "AUTHORED WITH AI  /  RENDERED ON MAKER2"
sub_curve.size = 0.115
sub_curve.align_x = "CENTER"
subtitle = bpy.data.objects.new("Demo subtitle", sub_curve)
bpy.context.collection.objects.link(subtitle)
subtitle.location = (0, 2.67, 2.98)
subtitle.rotation_euler = (math.radians(90), 0, 0)
assign(subtitle, mat_white_light)

# Presenter hierarchy.
root = empty("Presenter root")
head_pivot = empty("Head pivot", (0, 0, 2.14), root)
arm_r = empty("Right arm pivot", (0.68, 0, 1.94), root)
arm_l = empty("Left arm pivot", (-0.68, 0, 1.94), root)

# Torso, waist and armor.
uv_sphere("Torso core", (0, 0, 1.54), (0.56, 0.35, 0.67), mat_body, parent_obj=root)
rounded_cube("Torso shell", (0, -0.245, 1.60), (0.84, 0.20, 0.94), mat_graphite, bevel=0.18, parent_obj=root)
rounded_cube("Chest plate", (0, -0.36, 1.68), (0.55, 0.10, 0.47), mat_teal, bevel=0.12, parent_obj=root)
rounded_cube("Chest inset", (0, -0.42, 1.67), (0.22, 0.035, 0.20), mat_visor, bevel=0.06, parent_obj=root)
rounded_cube("Chest signal", (0, -0.445, 1.67), (0.085, 0.018, 0.085), mat_orange, bevel=0.02, rotation=(0, math.radians(45), 0), parent_obj=root)
uv_sphere("Waist", (0, 0, 0.98), (0.34, 0.28, 0.25), mat_body, parent_obj=root)
rounded_cube("Belt buckle", (0, -0.31, 1.00), (0.22, 0.08, 0.13), mat_cyan, bevel=0.035, parent_obj=root)

# Neck, helmet and visor.
cylinder_between("Neck", (0, 0, 2.04), (0, 0, 2.31), 0.13, mat_graphite, parent_obj=head_pivot)
uv_sphere("Helmet shell", (0, 0, 2.52), (0.35, 0.31, 0.38), mat_pearl, segments=40, rings=24, parent_obj=head_pivot)
uv_sphere("Rear helmet armor", (0, 0.16, 2.55), (0.36, 0.22, 0.33), mat_teal, parent_obj=head_pivot)
rounded_cube("Black visor", (0, -0.275, 2.54), (0.50, 0.105, 0.19), mat_visor, bevel=0.085, parent_obj=head_pivot)
uv_sphere("Eye L", (-0.105, -0.336, 2.555), (0.045, 0.025, 0.027), mat_cyan, parent_obj=head_pivot)
uv_sphere("Eye R", (0.105, -0.336, 2.555), (0.045, 0.025, 0.027), mat_cyan, parent_obj=head_pivot)
for side in (-1, 1):
    bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=0.105, depth=0.055, location=(side * 0.345, 0, 2.52), rotation=(0, math.radians(90), 0))
    ear = bpy.context.object
    ear.name = f"Ear module {side}"
    assign(ear, mat_graphite)
    smooth(ear)
    parent(ear, head_pivot)
    uv_sphere(f"Ear light {side}", (side * 0.383, -0.005, 2.52), (0.018, 0.052, 0.052), mat_cyan, parent_obj=head_pivot)

# Shoulders and arms.
for side, pivot in ((1, arm_r), (-1, arm_l)):
    uv_sphere(f"Shoulder shell {side}", (side * 0.72, 0, 1.94), (0.25, 0.26, 0.25), mat_pearl, parent_obj=root)
    uv_sphere(f"Shoulder light {side}", (side * 0.86, -0.10, 2.00), (0.075, 0.13, 0.13), mat_teal, parent_obj=root)

# Raised presenting arm.
cylinder_between("R upper arm", (0.70, 0, 1.94), (1.00, -0.06, 1.51), 0.165, mat_body, parent_obj=arm_r)
uv_sphere("R elbow", (1.00, -0.06, 1.51), (0.19, 0.18, 0.19), mat_graphite, parent_obj=arm_r)
cylinder_between("R forearm", (1.00, -0.06, 1.51), (1.29, -0.36, 1.94), 0.14, mat_teal, parent_obj=arm_r)
rounded_cube("R forearm display", (1.155, -0.21, 1.72), (0.20, 0.10, 0.25), mat_graphite, bevel=0.055, rotation=(0, math.radians(-28), 0), parent_obj=arm_r)
rounded_cube("R display light", (1.17, -0.27, 1.74), (0.10, 0.02, 0.08), mat_orange, bevel=0.01, rotation=(0, math.radians(-28), 0), parent_obj=arm_r)
uv_sphere("R wrist", (1.29, -0.36, 1.94), (0.145, 0.145, 0.145), mat_graphite, parent_obj=arm_r)
uv_sphere("R palm", (1.36, -0.46, 2.06), (0.16, 0.10, 0.18), mat_pearl, parent_obj=arm_r)
for index, offset in enumerate((-0.09, -0.03, 0.03, 0.09)):
    uv_sphere(
        f"R finger {index}",
        (1.45 + 0.01 * index, -0.46, 2.16 + offset),
        (0.105, 0.045, 0.038),
        mat_pearl,
        segments=24,
        rings=12,
        parent_obj=arm_r,
    )

# Relaxed arm.
cylinder_between("L upper arm", (-0.70, 0, 1.94), (-0.82, -0.06, 1.43), 0.165, mat_body, parent_obj=arm_l)
uv_sphere("L elbow", (-0.82, -0.06, 1.43), (0.18, 0.18, 0.18), mat_graphite, parent_obj=arm_l)
cylinder_between("L forearm", (-0.82, -0.06, 1.43), (-1.04, -0.35, 1.04), 0.135, mat_teal, parent_obj=arm_l)
uv_sphere("L wrist", (-1.04, -0.35, 1.04), (0.135, 0.135, 0.135), mat_graphite, parent_obj=arm_l)
uv_sphere("L palm", (-1.07, -0.39, 0.92), (0.15, 0.10, 0.18), mat_pearl, parent_obj=arm_l)
uv_sphere("L thumb", (-0.93, -0.43, 0.94), (0.095, 0.055, 0.055), mat_pearl, segments=24, rings=12, parent_obj=arm_l)

# Legs and boots.
for side in (-1, 1):
    cylinder_between(f"Leg {side} upper", (side * 0.28, 0, 0.91), (side * 0.30, -0.02, 0.52), 0.20, mat_body, parent_obj=root)
    uv_sphere(f"Knee armor {side}", (side * 0.30, -0.08, 0.52), (0.20, 0.18, 0.18), mat_teal, parent_obj=root)
    cylinder_between(f"Leg {side} lower", (side * 0.30, -0.02, 0.52), (side * 0.30, 0.02, 0.18), 0.16, mat_graphite, parent_obj=root)
    rounded_cube(f"Boot {side}", (side * 0.30, -0.14, 0.12), (0.38, 0.64, 0.20), mat_graphite, bevel=0.08, parent_obj=root)
    rounded_cube(f"Toe light {side}", (side * 0.30, -0.45, 0.13), (0.22, 0.035, 0.055), mat_cyan, bevel=0.02, parent_obj=root)

# Floating orbital system.
orbit_a = empty("Orbit A", parent_obj=root)
orbit_b = empty("Orbit B", parent_obj=root)
torus("Halo orbit A", (0, 0, 1.54), 1.42, 0.011, mat_cyan, rotation=(math.radians(74), 0, 0), parent_obj=orbit_a)
torus("Halo orbit B", (0, 0, 1.48), 1.68, 0.008, mat_orange, rotation=(math.radians(58), math.radians(24), 0), parent_obj=orbit_b)
for index in range(18):
    angle = 2.0 * math.pi * index / 18
    radius = 1.42 if index % 2 == 0 else 1.68
    z = 1.54 + 0.37 * math.sin(angle * 2.0 + index * 0.7)
    node_mat = mat_cyan if index % 3 else mat_orange
    node = uv_sphere(
        f"Data node {index:02d}",
        (radius * math.cos(angle), radius * math.sin(angle), z),
        (0.037, 0.037, 0.037),
        node_mat,
        segments=16,
        rings=10,
        parent_obj=orbit_a if index % 2 == 0 else orbit_b,
    )
    node.rotation_euler = (angle, angle * 0.5, 0)

# Camera and studio lighting.
camera_data = bpy.data.cameras.new("Demo camera")
camera = bpy.data.objects.new("Demo camera", camera_data)
bpy.context.collection.objects.link(camera)
scene.camera = camera
camera_data.lens = 52
camera.location = (4.35, -8.7, 3.15)
camera_target = empty("Camera target", (0, 0, 1.55))
track = camera.constraints.new(type="TRACK_TO")
track.target = camera_target
track.track_axis = "TRACK_NEGATIVE_Z"
track.up_axis = "UP_Y"

light("Key · softbox", "AREA", (4.0, -4.8, 6.2), 1050, (0.80, 0.90, 1.0), 4.5)
light("Fill · cyan", "AREA", (-4.2, -3.0, 3.3), 850, (0.05, 0.48, 1.0), 4.0)
light("Rim · warm", "AREA", (2.3, 2.5, 5.0), 1350, (1.0, 0.28, 0.08), 3.0)
light("Front eye light", "AREA", (0, -4.0, 3.0), 280, (0.65, 0.85, 1.0), 2.0)


def key_euler(obj, frame, values):
    obj.rotation_euler = values
    obj.keyframe_insert(data_path="rotation_euler", frame=frame)


def key_location(obj, frame, values):
    obj.location = values
    obj.keyframe_insert(data_path="location", frame=frame)


# Presenter motion: turn, breathe, nod and gesture.
for frame, value in ((1, -0.16), (28, -0.06), (56, 0.03), (96, -0.03)):
    key_euler(root, frame, (0, 0, value))
for frame, value in ((1, 0.0), (24, 0.05), (48, -0.07), (72, 0.04), (96, 0.0)):
    key_euler(head_pivot, frame, (value * 0.25, value, value * 0.55))
for frame, value in ((1, -0.04), (24, -0.13), (48, -0.02), (72, -0.10), (96, -0.05)):
    key_euler(arm_r, frame, (0, value, value * 0.35))
for frame, value in ((1, 0.02), (32, -0.055), (64, 0.035), (96, -0.02)):
    key_euler(arm_l, frame, (0, value, -value * 0.35))
key_euler(orbit_a, 1, (0, 0, 0))
key_euler(orbit_a, 96, (0, 0, 0.9))
key_euler(orbit_b, 1, (0, 0, 0))
key_euler(orbit_b, 96, (0, 0, -0.62))

# Slow camera move and reframing.
for frame, location in ((1, (4.55, -9.1, 3.25)), (48, (3.62, -8.62, 3.00)), (96, (2.90, -8.40, 2.85))):
    key_location(camera, frame, location)
for frame, value in ((1, 50.0), (48, 53.0), (96, 56.0)):
    camera_data.lens = value
    camera_data.keyframe_insert(data_path="lens", frame=frame)
for frame, location in ((1, (0, 0, 1.48)), (48, (0, 0, 1.54)), (96, (0, 0, 1.58))):
    key_location(camera_target, frame, location)

scene.frame_set(32)
bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH)

result = {
    "status": "ok",
    "blend_path": BLEND_PATH,
    "movie_path": MOVIE_PATH,
    "objects": len(scene.objects),
    "materials": len(bpy.data.materials),
    "frames": [scene.frame_start, scene.frame_end],
    "fps": scene.render.fps,
    "resolution": [scene.render.resolution_x, scene.render.resolution_y],
    "engine": scene.render.engine,
}
