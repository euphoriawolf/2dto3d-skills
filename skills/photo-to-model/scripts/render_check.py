"""Fixed render harness for the 2dto3D photo-to-model skill (v0.6). MIT licence.

The agent never edits this file. It owns the camera, the lights, the exposure and the view
transform, so every model is framed and lit the same way and the agent critiques geometry and
materials, not lighting (finding from docs/plans/2dto3d-agent.md section 13).

Usage:
  blender -t 4 --background --factory-startup --python render_check.py -- MODEL.glb OUT_DIR
  ... -- MODEL.glb OUT_DIR --only seat,back   show only these objects (and their .001 copies), lit
                                             views only: a fast check of one part
  ... -- MODEL.glb OUT_DIR --hide Base,Stand  leave out these objects. Use it with --match for a part that you
                                             added and that the photo does not show
  ... -- MODEL.glb OUT_DIR --close           eight close pictures: the front half in OUT_DIR/close.png and
                                             the back half in OUT_DIR/close_back.png. Look at the seams,
                                             the edges and the surface. Add --only PART for a small part
                                             (a stone, a logo)
  ... -- MODEL.glb OUT_DIR --around          eight pictures of the whole model, to OUT_DIR/around.png: the
                                             four sides, then front and back from high and from low
  ... -- MODEL.glb OUT_DIR --fast            the normal views without the outline pictures. Use it when you
                                             know the angle of the photo already
  ... -- MODEL.glb OUT_DIR --below           one picture from below, to OUT_DIR/below.png
  ... -- MODEL.glb OUT_DIR --display display.json
                                             the pictures that the viewer shows for each display, to
                                             OUT_DIR/display.png: the first view, then the parts apart, the
                                             open position and each close stop, in the order of "show"
  ... -- MODEL.glb OUT_DIR --clay            the lit views in plain grey, to OUT_DIR/clay.png: look at
                                             the shape without the colour. It also works with --close
  ... -- MODEL.glb OUT_DIR --match chair.png=35,12 [side.png=90,0 ...]
                                             render the model lit from the angle of each photo
                                             (azimuth, elevation), to OUT_DIR/match_<photo>.png.
                                             Then run compare.py OUT_DIR --pairs PHOTO ...

--only, --clay, --close, --around, --below, --display and --match are fast checks. They do not write silhouettes. Run
--close, --below, --display and --match one at a time. You can add --clay and --only to each of them. A negative
elevation in --match looks up from below: low.png=0,-10.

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
import numpy as np
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
model_path, out_dir = os.path.abspath(argv[0]), os.path.abspath(argv[1])
fast = "--fast" in argv  # no outline pictures: they only help to find the angle of a photo
only = argv[argv.index("--only") + 1].split(",") if "--only" in argv else None
clay, close, below, around = (f"--{x}" in argv for x in ("clay", "close", "below", "around"))
plan = argv[argv.index("--display") + 1] if "--display" in argv else None
match = [a for a in argv[argv.index("--match") + 1:] if "=" in a] if "--match" in argv else None
asked = [n for n, on in (("--close", close), ("--below", below), ("--around", around), ("--display", plan), ("--match", match)) if on]
if len(asked) > 1:
    sys.exit(f"Run these checks one at a time: {', '.join(asked)}. One run writes one kind of picture.")
os.makedirs(out_dir, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=model_path)
scene = bpy.context.scene

hide = argv[argv.index("--hide") + 1].split(",") if "--hide" in argv else []
for o in [o for o in scene.objects if o.type == "MESH" and (o.name in hide or re.sub(r"\.\d{3}$", "", o.name) in hide)]:
    bpy.data.objects.remove(o)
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
        clear = materials[m.name]["transmission"]
        if isinstance(clear, float) and clear > 0.3:
            problems.append(f"material {m.name} uses transmission: a web viewer shows it as plain white on a white page. Use see_through() and edge_fins()")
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

# --- The light of the 2dto3D viewer: a grey room, a softbox above, a strip of light on each side,
# and one sun. The lights turn with the camera, as they do for a product on a turntable. A texture
# that looks right here looks right on the site. ---
PANELS = [(7, 5, 3.4, (-2, 7.5, 2)), (2.2, 7, 4.5, (-8, 2.5, 2.5)), (1.6, 7, 3.2, (8, 2.5, -1)),
          (0.9, 7, 0.04, (-5.5, 1.5, 6)), (0.9, 7, 0.04, (6.6, 1.5, 4)), (9, 1.6, 0.10, (0, 2.2, -8.5))]


def room_light(width=768):
    """Trace the room into a panorama. The axes are those of glTF: Y up, the front is +Z."""
    h = width // 2
    lon, lat = np.meshgrid((np.arange(width) + 0.5) / width * 2 * np.pi - np.pi, (np.arange(h) + 0.5) / h * np.pi - np.pi / 2)
    ray = np.stack([np.cos(lat) * np.cos(lon), np.sin(lat), np.cos(lat) * np.sin(lon)], -1)
    t = np.clip((ray[..., 1] + 0.6) / 1.2, 0, 1)
    out = 0.42 + 0.38 * t * t * (3 - 2 * t)
    near = np.full(out.shape, np.inf)
    for w, tall, value, centre in PANELS:
        c = np.array(centre, float)
        dist = np.linalg.norm(c)
        n = -c / dist
        right = np.cross((0, 1, 0), n)
        right /= np.linalg.norm(right)
        up = np.cross(n, right)
        cos = ray @ -n
        t = np.where(cos > 1e-6, dist / np.maximum(cos, 1e-6), np.inf)
        p = ray * np.where(np.isfinite(t), t, 0)[..., None] - c
        ok = np.isfinite(t) & (np.abs(p @ right) < w / 2) & (np.abs(p @ up) < tall / 2) & (t < near)
        out[ok], near[ok] = value, t[ok]
    return out


def shiny_light(width=1024):
    """The light tent that the viewer uses for metal, gems and glaze. studio.js has the same numbers."""
    h = width // 2
    lon, lat = np.meshgrid((np.arange(width) + 0.5) / width * 2 * np.pi - np.pi, (np.arange(h) + 0.5) / h * np.pi - np.pi / 2)
    x, z = np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon)
    az, el = np.degrees(np.arctan2(x, z)), np.degrees(lat)

    def s(a, b, v):
        t = np.clip((v - a) / (b - a), 0, 1)
        return t * t * (3 - 2 * t)

    def mix(a, b, t):
        return a + (b - a) * t

    v = mix(mix(1.05, 0.82, s(-50, -4, el)), 1.15, s(8, 60, el))
    v *= 1 - 0.35 * s(75, 10, abs(az)) * s(-30, -5, el) * s(38, 8, el)
    v = mix(v, 0.06, 0.35 * s(100, 60, abs(az)) * s(-24, -19, el) * s(-7, -13, el))
    for a, e, w, tall, f, c in ((-30, 62, 38, 14, 8, 4.2), (-72, 12, 8, 40, 4, 4.6), (100, 14, 7, 40, 4, 3.6), (-44, 8, 5, 50, 5, 0.08),
                                (52, 8, 3, 50, 3, 0.08), (180, 16, 70, 4, 5, 0.2), (-118, 8, 6, 46, 5, 0.12), (126, 8, 5, 46, 5, 0.12)):
        v = mix(v, c, s(w + f, w, abs((az - a + 540) % 360 - 180)) * s(tall + f, tall, abs(el - e)))
    return v


def picture(name, a):
    im = bpy.data.images.new(name, a.shape[1], a.shape[0], float_buffer=True)
    im.colorspace_settings.name = "Non-Color"
    im.pixels.foreach_set(np.dstack([a] * 3 + [np.ones_like(a)]).astype("float32").ravel())
    return im

world = bpy.data.worlds.new("room")
if world.node_tree is None:
    world.use_nodes = True
sky_node = world.node_tree.nodes.new("ShaderNodeTexEnvironment")
sky_node.image = picture("room", room_light())
sky_turn = world.node_tree.nodes.new("ShaderNodeMapping")
sky_place = world.node_tree.nodes.new("ShaderNodeTexCoord")
world.node_tree.links.new(sky_place.outputs["Generated"], sky_turn.inputs[0])
world.node_tree.links.new(sky_turn.outputs[0], sky_node.inputs[0])
links = world.node_tree.links
links.new(sky_node.outputs[0], world.node_tree.nodes["Background"].inputs[0])
world.node_tree.nodes["Background"].inputs[1].default_value = 0.8
# A sharp reflection sees the light tent. Soft light and rough reflections see the grey room.
tent = world.node_tree.nodes.new("ShaderNodeTexEnvironment")
tent.image = picture("tent", shiny_light())
links.new(sky_turn.outputs[0], tent.inputs[0])
tent_light = world.node_tree.nodes.new("ShaderNodeBackground")
links.new(tent.outputs[0], tent_light.inputs[0])
choose, path = world.node_tree.nodes.new("ShaderNodeMixShader"), world.node_tree.nodes.new("ShaderNodeLightPath")
links.new(path.outputs["Is Glossy Ray"], choose.inputs[0])
links.new(world.node_tree.nodes["Background"].outputs[0], choose.inputs[1])
links.new(tent_light.outputs[0], choose.inputs[2])
links.new(choose.outputs[0], next(n for n in world.node_tree.nodes if n.type == "OUTPUT_WORLD").inputs[0])
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy, sun.data.angle = 1.15, 0.25
scene.collection.objects.link(sun)
scene.world = world
scene.view_settings.view_transform = "Khronos PBR Neutral"
scene.view_settings.look = "None"
scene.view_settings.exposure = 0
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 16
scene.cycles.use_denoising = True
scene.render.film_transparent = True
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"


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
    turn = Matrix.Rotation(az, 3, "Z")
    sun.rotation_euler = (turn @ Vector((1.7, 2.9, -3.8))).to_track_quat("-Z", "Y").to_euler()
    sky_turn.inputs["Rotation"].default_value = (0, 0, -az)


def fill_frame(half=0):
    """Make the lens longer, so that the product fills the picture from the present angle. half -1 or 1: only the
    lower or upper half of it, or the left or right half if the product is wider than it is tall."""
    bpy.context.view_layer.update()
    turn = cam.matrix_world.inverted()
    pts = [turn @ (o.matrix_world @ Vector(c)) for o in meshes for c in o.bound_box]
    span = [[f(p[i] / -p.z for p in pts) for f in (min, max)] for i in (0, 1)]
    if half:
        axis = 0 if span[0][1] - span[0][0] > (span[1][1] - span[1][0]) * 1.15 else 1
        low, high = span[axis]
        mid, over = (low + high) / 2, (high - low) * 0.05
        span[axis] = [mid - over, high] if half > 0 else [low, mid + over]
    wide = max(b - a for a, b in span) * 1.04
    cam_data.lens = 36 / wide
    cam_data.shift_x, cam_data.shift_y = (sum(s) / 2 / wide for s in span)


def render(path, res):
    scene.render.resolution_x = scene.render.resolution_y = res
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


def sheet(paths, columns, name):
    """Put square pictures on one white sheet, row by row from the top left."""
    tiles = []
    for path in paths:
        im = bpy.data.images.load(path, check_existing=False)
        px = np.empty(im.size[0] * im.size[1] * 4, "float32")
        im.pixels.foreach_get(px)
        px = px.reshape(im.size[1], im.size[0], 4)
        px[..., :3] = px[..., :3] * px[..., 3:] + 1 - px[..., 3:]
        px[..., 3] = 1
        tiles.append(px)
    rows = [np.hstack(tiles[i:i + columns]) for i in range(0, len(tiles), columns)]
    page = np.vstack(rows[::-1])  # Blender keeps the bottom row first
    out = bpy.data.images.new("sheet", page.shape[1], page.shape[0], alpha=True)
    out.pixels.foreach_set(page.astype("float32").ravel())
    out.filepath_raw, out.file_format = os.path.join(out_dir, name), "PNG"
    out.save()


if clay:
    grey = bpy.data.materials.new("clay")
    if grey.node_tree is None:
        grey.use_nodes = True
    bsdf = next(n for n in grey.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.4, 0.4, 0.4, 1)
    bsdf.inputs["Roughness"].default_value = 0.6
    for o in meshes:
        o.data.materials.clear()
        o.data.materials.append(grey)

if meshes and close:
    # Two halves of the product from each of four corners: upper and lower, or left and right for a long product.
    # One half is seen from a low angle, because a gap below an edge does not show from above.
    for name, left, right in (("close.png", 325, 35), ("close_back.png", 215, 145)):
        paths = []
        for az, half in ((left, 1), (right, 1), (left, -1), (right, -1)):
            place(az, 18 if half > 0 else 4)
            fill_frame(half)
            paths.append(os.path.join(out_dir, f"close_{az}_{'a' if half > 0 else 'b'}.png"))
            render(paths[-1], 640)
        sheet(paths, 2, name)
    sys.exit(0)

if meshes and around:
    paths = []
    for az, el, label in ((0, 5, "front"), (90, 5, "right"), (180, 5, "back"), (270, 5, "left"), (20, 55, "front_high"),
                          (200, 55, "back_high"), (20, -35, "front_low"), (200, -35, "back_low")):
        place(az, el)
        fill_frame()
        paths.append(os.path.join(out_dir, f"around_{label}.png"))
        render(paths[-1], 640)
    sheet(paths, 4, "around.png")
    sys.exit(0)

if meshes and below:
    place(20, -50)
    render(os.path.join(out_dir, "below.png"), 640)
    sys.exit(0)

if meshes and plan:
    # The same movements as the viewer. The file uses the axes of the GLB: (x, y, z) is (x, -z, y) in Blender.
    with open(plan) as f:
        plan = json.load(f)
    clean = lambda n: re.sub(r"[\[\].:/]", "", re.sub(r"\s", "_", n)).lower()
    names = lambda o: clean(o.name + " " + (o.parent.name if o.parent else "")) + " " + clean(o.data.name)
    rule = lambda o, L: next((r for r in L or () if any(clean(w) in names(o) for w in r["part"])), None)
    turned = lambda v: Vector((v[0], -v[2], v[1]))
    home, whole = {o: o.matrix_world.copy() for o in meshes}, (center.copy(), dist)
    paths = []

    def corners(parts):
        p = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box]
        return Vector(map(min, zip(*p))), Vector(map(max, zip(*p)))

    def shot(at, box=None, reach=None):
        global center, dist
        center, dist = whole[0].copy(), whole[1]
        if box:
            center = (box[0] + box[1]) / 2
            dist = max((reach or (box[1] - box[0]).length / 2) / math.sin(fov / 2) * 1.1, whole[1] * 0.12)
        cam_data.clip_start = dist / 100
        place(*at)
        paths.append(os.path.join(out_dir, f"display_{len(paths)}.png"))
        render(paths[-1], 512)
    shot(plan["start"])
    for kind in plan["show"]:
        if kind == "close":
            for s in plan["close"]:
                if "point" in s:
                    shot(s["at"], (turned(s["point"]),) * 2, s["size"] / 2)
                else:
                    shot(s["at"], corners([o for o in meshes if rule(o, [s])]))
        if kind in ("apart", "open"):
            for o in meshes:
                r = rule(o, plan[kind])
                if not r:
                    continue
                if "out" in r:
                    low, high = corners([o])
                    away = ((low + high) / 2 - whole[0]) * Vector((1, 1, 0))
                    move = Matrix.Translation((away.normalized() * r["out"] + Vector((0, 0, r.get("up", 0)))) * radius)
                elif "to" in r:
                    move = Matrix.Translation(turned(r["to"]) * radius)
                elif "slide" in r:
                    move = Matrix.Translation(turned(r["slide"]))
                else:
                    about = Matrix.Translation(turned(r["about"]))
                    move = about @ Matrix.Rotation(math.radians(r["degrees"]), 4, turned(r["turn"])) @ about.inverted()
                o.matrix_world = move @ home[o]
            bpy.context.view_layer.update()
            shot((35, 16) if kind == "apart" else plan["start"], corners(meshes))
            for o in meshes:
                o.matrix_world = home[o]
            bpy.context.view_layer.update()
    sheet(paths + [paths[0]] * (-len(paths) % 3), 3, "display.png")
    sys.exit(0)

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
    prefix = "clay" if clay else "view"  # the grey pictures must not replace the coloured ones
    views = [(0, 12, "front"), (90, 12, "right"), (180, 12, "back"), (270, 12, "left"), (35, 12, "three_quarter"), (0, 90, "top")]
    for az, el, label in views:
        place(az, el)
        render(os.path.join(out_dir, f"{prefix}_{label}.png"), 384)

    # Silhouettes only need alpha: 1 sample, no denoise. One part has no photo to match.
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    for el in () if only or clay or fast else (0, 15, 30, 60):
        for az in range(0, 360, 15):
            place(az, el)
            render(os.path.join(out_dir, f"sil_{el:02d}_{az:03d}.png"), 160)
    for az in () if only or clay or fast else range(0, 360, 45):
        place(az, 90)
        render(os.path.join(out_dir, f"sil_90_{az:03d}.png"), 160)

    try:
        sheet([os.path.join(out_dir, f"{prefix}_{label}.png") for _, _, label in views], 3, "clay.png" if clay else "contact.png")
    except Exception as exc:  # the sheet is a convenience: the report must come
        print("contact sheet skipped:", exc)

if clay:
    sys.exit(0)  # the grey picture must not change the report
with open(os.path.join(out_dir, "report.json"), "w") as f:
    json.dump(report, f, indent=2)
print("REPORT", json.dumps(report))
