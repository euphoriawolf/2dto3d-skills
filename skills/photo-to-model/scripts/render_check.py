"""Fixed render harness for the 2dto3D photo-to-model skill (v0.3). MIT licence.

The agent never edits this file. It owns the camera, the lights, the exposure and the view
transform, so every model is framed and lit the same way and the agent critiques geometry and
materials, not lighting (finding from docs/plans/2dto3d-agent.md section 13).

Usage:
  blender -t 4 --background --factory-startup --python render_check.py -- MODEL.glb OUT_DIR
  ... -- MODEL.glb OUT_DIR --only seat,back   show only these objects (and their .001 copies), lit
                                             views only: a fast check of one part
  ... -- MODEL.glb OUT_DIR --match chair.png=35,12 [side.png=90,0 ...]
                                             render the model lit from the angle of each photo
                                             (azimuth, elevation), to OUT_DIR/match_<photo>.png.
                                             Then run compare.py OUT_DIR --pairs PHOTO ...

It loads the exported GLB (the real shipped artifact, so it also tests that materials and scale
survive export) into an empty scene and writes:
  OUT_DIR/view_<azimuth>.png   4 lit views (front, left, back, right) plus a 3/4 view, 384 px
  OUT_DIR/view_top.png         straight down
  OUT_DIR/sil_<el>_<az>.png    silhouettes every 15 degrees at elevations 0, 15, 30, 60 and one
                               top view (sil_90_000), 160 px, for compare.py
  OUT_DIR/contact.png          the six lit views on one sheet: look at this every round
  OUT_DIR/report.json          size in cm, lowest point, triangles, materials with their values,
                               problems
"""
import json
import math
import os
import re
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
model_path, out_dir = os.path.abspath(argv[0]), os.path.abspath(argv[1])
only = argv[argv.index("--only") + 1].split(",") if "--only" in argv else None
match = argv[argv.index("--match") + 1:] if "--match" in argv else None
os.makedirs(out_dir, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=model_path)
scene = bpy.context.scene

if only:
    # Delete the rest, so the camera frames the part and not the whole product.
    for o in [o for o in scene.objects if o.type == "MESH"]:
        if o.name not in only and re.sub(r"\.\d{3}$", "", o.name) not in only:
            bpy.data.objects.remove(o)
    bpy.context.view_layer.update()
meshes = [o for o in scene.objects if o.type == "MESH"]
problems = []
if not meshes:
    problems.append("no mesh objects in the GLB")

# World-space bounds of every mesh vertex.
mins = Vector((math.inf,) * 3)
maxs = Vector((-math.inf,) * 3)
tris = 0
dg = bpy.context.evaluated_depsgraph_get()
for o in meshes:
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    me.calc_loop_triangles()
    tris += len(me.loop_triangles)
    for v in me.vertices:
        w = o.matrix_world @ v.co
        mins = Vector(map(min, mins, w))
        maxs = Vector(map(max, maxs, w))
    ev.to_mesh_clear()

size = maxs - mins
center = (maxs + mins) / 2
radius = max(size.length / 2, 1e-4)

def socket_value(bsdf, name):
    sock = bsdf.inputs.get(name) if bsdf else None
    if sock is None:
        return None
    if sock.is_linked:
        return "texture"
    v = sock.default_value
    try:
        return [round(x, 3) for x in v][:3]
    except TypeError:
        return round(v, 3)


materials = {}
for o in meshes:
    for slot in o.material_slots:
        m = slot.material
        if not m or m.name in materials:
            continue
        nodes = m.node_tree.nodes if m.node_tree else []
        textures = [n.image.name for n in nodes if n.type == "TEX_IMAGE" and n.image]
        bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
        materials[m.name] = {
            "image_textures": len(textures),
            "base_color": socket_value(bsdf, "Base Color"),
            "metallic": socket_value(bsdf, "Metallic"),
            "roughness": socket_value(bsdf, "Roughness"),
            "transmission": socket_value(bsdf, "Transmission Weight"),
        }
        if textures and not o.data.uv_layers:
            problems.append(f"material {m.name} has an image texture but object {o.name} has no UV map")
    if not o.material_slots:
        problems.append(f"object {o.name} has no material: it renders plain grey in the viewer")
if meshes and not materials:
    problems.append("no materials: the model renders plain grey in the viewer")
if meshes and not only and abs(mins.z) > 0.002:
    problems.append(f"the lowest point is at z = {mins.z * 100:.1f} cm, not 0: the model floats or sinks in AR")

# Blender's Z-up after glTF import: Z is height. glTF is metres, so these are real sizes.
report = {
    "model": model_path,
    "size_cm": {"width_x": round(size.x * 100, 2), "depth_y": round(size.y * 100, 2), "height_z": round(size.z * 100, 2)},
    "largest_dimension_cm": round(max(size) * 100, 2),
    "lowest_z_cm": round(mins.z * 100, 2) if meshes else None,
    "triangles": tris,
    "objects": len(meshes),
    "materials": materials,
    "file_mb": round(os.path.getsize(model_path) / 1e6, 2),
    "problems": problems,
}

# --- Fixed studio: white world + three area lights, Standard view transform. Calibrated so a
# diffuse colour renders close to its own sRGB value, and gold reads as gold, not olive. ---
world = bpy.data.worlds.new("studio")
world.use_nodes = True
W = float(os.environ.get("H_WORLD", "1.0"))
world.node_tree.nodes["Background"].inputs[0].default_value = (W, W, W, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = float(os.environ.get("H_WS", "0.45"))
scene.world = world
scene.view_settings.view_transform = "Standard"
scene.view_settings.look = "None"
scene.view_settings.exposure = 0
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 16
scene.cycles.use_denoising = True
scene.render.film_transparent = True
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"


def add_light(name, direction, energy):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = energy * radius * radius * float(os.environ.get("H_LK", "3"))
    data.size = radius * 2
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    obj.location = center + Vector(direction).normalized() * radius * 4
    obj.rotation_euler = (center - obj.location).to_track_quat("-Z", "Y").to_euler()


add_light("key", (1, -1.2, 1.2), 30)
add_light("fill", (-1.2, -0.8, 0.5), 12)
add_light("rim", (0, 1.4, 1.0), 15)

cam_data = bpy.data.cameras.new("cam")
cam_data.lens = 50
cam = bpy.data.objects.new("cam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
# Distance that fits the bounding sphere in a 50 mm lens (36 mm sensor), with a margin.
fov = 2 * math.atan(18 / 50)
dist = radius / math.sin(fov / 2) * 1.1
cam_data.clip_start = dist / 100
cam_data.clip_end = dist * 10


def place(azimuth_deg, elevation_deg):
    elevation_deg = min(elevation_deg, 89.9)  # straight down breaks the track-to rotation
    az, el = math.radians(azimuth_deg), math.radians(elevation_deg)
    # Azimuth 0 looks at the model's front (-Y side, the glTF +Z front after import).
    offset = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
    cam.location = center + offset * dist
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()


def render(path, res):
    scene.render.resolution_x = scene.render.resolution_y = res
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


if meshes and match:
    # A product photo has a longer lens than the fixed views. Use the camera of bl_util.photo_uv():
    # 6 product radii away, with a lens that frames the same sphere.
    dist = radius * 6
    cam_data.lens = 18 / math.tan(math.asin(1.1 / 6))
    cam_data.clip_end = dist * 10
    for item in match:
        photo, angles = item.rsplit("=", 1)
        az, el = (float(v) for v in angles.split(","))
        place(az, el)
        render(os.path.join(out_dir, f"match_{os.path.splitext(os.path.basename(photo))[0]}.png"), 1024)
    sys.exit(0)

if meshes:
    views = [(0, 12, "front"), (90, 12, "right"), (180, 12, "back"), (270, 12, "left"), (35, 12, "three_quarter"), (0, 90, "top")]
    for az, el, label in views:
        place(az, el)
        render(os.path.join(out_dir, f"view_{label}.png"), 384)

    # Silhouettes only need alpha: 1 sample, no denoise. One part has no photo to match.
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    for el in () if only else (0, 15, 30, 60):
        for az in range(0, 360, 15):
            place(az, el)
            render(os.path.join(out_dir, f"sil_{el:02d}_{az:03d}.png"), 160)
    for az in () if only else range(0, 360, 45):
        place(az, 90)
        render(os.path.join(out_dir, f"sil_90_{az:03d}.png"), 160)

    # One contact sheet of the lit views, so each round needs one look.
    try:
        sheet_img = bpy.data.images.new("contact", 384 * 3, 384 * 2, alpha=True)
        pixels = [1.0] * (384 * 3 * 384 * 2 * 4)
        for i, (_, _, label) in enumerate(views):
            im = bpy.data.images.load(os.path.join(out_dir, f"view_{label}.png"))
            src = list(im.pixels)
            ox, oy = (i % 3) * 384, (1 - i // 3) * 384
            for y in range(384):
                row = (oy + y) * 384 * 3 * 4 + ox * 4
                srow = y * 384 * 4
                for x in range(384):
                    a = src[srow + x * 4 + 3]
                    for c in range(3):
                        pixels[row + x * 4 + c] = src[srow + x * 4 + c] * a + (1 - a)
        sheet_img.pixels = pixels
        sheet_img.filepath_raw = os.path.join(out_dir, "contact.png")
        sheet_img.file_format = "PNG"
        sheet_img.save()
    except Exception as exc:  # the sheet is a convenience; never fail the check for it
        print("contact sheet skipped:", exc)

with open(os.path.join(out_dir, "report.json"), "w") as f:
    json.dump(report, f, indent=2)
print("REPORT", json.dumps(report))
