"""Blender helpers for the 2dto3D photo-to-model skill. MIT licence. Tested on Blender 5.3.

Import it at the top of build.py:

    import sys; sys.dont_write_bytecode = True; sys.path.insert(0, "/path/to/photo-to-model/scripts")
    from bl_util import *

Everything here works in headless Blender (`--background`), where operators that need a 3D
viewport (for example UV "Project from View") fail with "poll() failed, context is incorrect".
"""
import json
import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def bake_modifiers(obj, name=None):
    """Return a new plain mesh object with every modifier applied. Use it before UV projection,
    so the UVs sit on the final smoothed surface, not on the cage. It removes obj: use what it returns."""
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(obj.evaluated_get(dg))
    name = name or obj.name
    new = bpy.data.objects.new(name, me)
    new.matrix_world = obj.matrix_world.copy()
    bpy.context.scene.collection.objects.link(new)
    bpy.data.objects.remove(obj)
    new.name = name  # the old object had this name until now, so Blender had put .001 on the new one
    return new


def clear_uvs(obj):
    """Remove every UV layer. Curve-to-mesh and some primitives add one; the glTF exporter writes
    the FIRST layer, so a projection added second is silently ignored."""
    me = obj.data
    while me.uv_layers:
        me.uv_layers.remove(me.uv_layers[0])


def _uv_layer(bm):
    return bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")


def _slot(obj, material):
    names = [s.material.name if s.material else None for s in obj.material_slots]
    if material.name not in names:
        obj.data.materials.append(material)
        names.append(material.name)
    return names.index(material.name)


def _photo_projection(objs, azimuth, elevation, prep_json, distance):
    """The camera of a photo taken at an angle. Returns the eye, the centre and radius of objs,
    the ray tree, the first tree face of each object, and world points -> UV in the photo crop."""
    bpy.context.view_layer.update()
    lo, hi = bounds(objs)
    centre, radius = (lo + hi) / 2, (hi - lo).length / 2
    az, el = math.radians(azimuth), math.radians(min(elevation, 89.9))
    back = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
    eye = centre + back * radius * distance
    right = Vector((math.cos(az), math.sin(az), 0))
    up = back.cross(right)
    with open(prep_json) as f:
        prep = json.load(f)
    left, top, crop_right, crop_bottom = prep["crop_box_px"]
    px0, py0, px1, py1 = prep["product_box_px"]
    w, h = crop_right - left, crop_bottom - top

    def flat(p):
        d = np.asarray(p, float) - np.array(eye)
        depth = -(d @ np.array(back))
        return np.stack([d @ np.array(right) / depth, d @ np.array(up) / depth], -1)

    verts, polys, first = [], [], []
    for o in objs:
        start = len(verts)
        first.append(len(polys))
        verts += [o.matrix_world @ v.co for v in o.data.vertices]
        polys += [[start + i for i in p.vertices] for p in o.data.polygons]
    outline = flat(verts)
    low, span = outline.min(0), np.ptp(outline, axis=0)

    def to_uv(p):
        t = (flat(p) - low) / span
        return np.stack([(px0 - left + t[..., 0] * (px1 - px0)) / w, 1 - (py1 - top - t[..., 1] * (py1 - py0)) / h], -1)

    return eye, centre, radius, BVHTree.FromPolygons(verts, polys), first, to_uv


def photo_uv(objs, material, azimuth, elevation, prep_json, mirror=False, distance=6.0, min_dot=0.15):
    """Project a photo that was taken at an angle (a three-quarter photo) onto the model.

    objs: ALL the objects that the photo shows, in their final position and scale. Bake the
        modifiers first. The projected outline of these objects is fitted to the crop box.
    material: a photo_material() of OUT_PREFIX_color.png from prep_texture.py. Only faces that the
        camera sees get it. Give every object a flat_material() first: hidden faces keep it.
    azimuth, elevation: degrees, the same values as for render_check.py --match.
    prep_json: OUT_PREFIX.json from the same prep_texture.py call. It holds the crop.
    mirror: True for a product whose left and right sides are the same. The faces that the photo
        hides, but whose twin on the other side it shows, get the mirrored photo.
    distance: camera distance in product radii. 6 suits most product photos. Use 3 to 4 when the
        near side looks much larger than the far side.
    The outline of the model must match the photo first, or the photo lands on the wrong parts.
    The edge of the photo is hard. photo_blend() hides it.
    Returns the number of faces that got the photo.
    """
    eye, centre, radius, tree, _, to_uv = _photo_projection(objs, azimuth, elevation, prep_json, distance)

    def twin(p):
        return Vector((2 * centre.x - p.x, p.y, p.z))

    done = 0
    for o in objs:
        slot = _slot(o, material)
        bm = bmesh.new()
        bm.from_mesh(o.data)
        uv = _uv_layer(bm)
        mw = o.matrix_world
        turn = mw.to_3x3().inverted().transposed()
        for f in bm.faces:
            mid = mw @ f.calc_center_median()
            normal = (turn @ f.normal).normalized()
            for flip in (False, True) if mirror else (False,):
                viewer = twin(eye) if flip else eye
                to_eye = (viewer - mid).normalized()
                # The ray test skips a face that another part hides in the photo.
                if normal.dot(to_eye) >= min_dot and tree.ray_cast(mid + to_eye * radius * 0.004, to_eye)[0] is None:
                    break
            else:
                continue
            for loop in f.loops:
                p = mw @ loop.vert.co
                loop[uv].uv = to_uv(twin(p) if flip else p)
            f.material_index = slot
            done += 1
        bm.to_mesh(o.data)
        bm.free()
    return done


def photo_blend(objs, material, azimuth, elevation, prep_json, mirror=False, distance=6.0, size=4096):
    """photo_uv() without hard edges: the photo fades into its mirrored copy, and then into the
    plain colour, and the result is baked into one new texture. Use it on soft products (leather,
    fabric, shoes). Use photo_uv() when the photo must stay pixel for pixel (small print, labels).

    The arguments are the same as for photo_uv(). Give every object a flat_material() first: its
    colour goes on the sides that the photo does not show. Call it after fit_to_size().
    material: a photo_material(). Its images are replaced by the baked ones.
    size: width of the baked texture in pixels.
    """
    eye, centre, radius, tree, first, to_uv = _photo_projection(objs, azimuth, elevation, prep_json, distance)
    flip = np.array([-1.0, 1, 1])
    shift = np.array([2 * centre.x, 0, 0])
    for k, o in enumerate(objs):
        me, mw = o.data, o.matrix_world
        last = first[k] + len(me.polygons)
        points = np.array([mw @ v.co for v in me.vertices])
        turn = mw.to_3x3().inverted().transposed()
        normals = [(turn @ v.normal).normalized() for v in me.vertices]
        edges = np.array([e.vertices[:] for e in me.edges])
        length = np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1).mean()
        rounds = int(np.clip((0.03 * radius / length) ** 2, 2, 80))
        count = np.maximum(np.bincount(edges.ravel(), minlength=len(points)), 1)
        weights = []
        for viewer in (eye, Vector((2 * centre.x - eye.x, eye.y, eye.z))):
            w = np.zeros(len(points))
            for i, n in enumerate(normals):
                p = Vector(points[i])
                to_eye = (viewer - p).normalized()
                t = min(max((n.dot(to_eye) - 0.12) / 0.33, 0), 1)
                if t:
                    _, _, face, far = tree.ray_cast(p + (n + to_eye) * radius * 0.003, to_eye)
                    # A shallow fold of the same part does not count as hidden.
                    if face is None or (far < 0.12 * radius and first[k] <= face < last):
                        w[i] = t * t * (3 - 2 * t)
            for _ in range(rounds):
                total = np.bincount(edges[:, 0], w[edges[:, 1]], len(w)) + np.bincount(edges[:, 1], w[edges[:, 0]], len(w))
                w = (w + total / count) / 2
            weights.append(w)
        plain = [tuple(_bsdf(s.material).inputs["Base Color"].default_value) for s in o.material_slots]
        clear_uvs(o)
        loops = np.empty(len(me.loops), int)
        me.loops.foreach_get("vertex_index", loops)
        for name, p in (("photo", points), ("mirror", points * flip + shift)):
            me.uv_layers.new(name=name).data.foreach_set("uv", to_uv(p)[loops].ravel())
        me.uv_layers.new(name="UVMap")
        me.uv_layers.active = me.uv_layers["UVMap"]
        for name, w in zip(("w_photo", "w_mirror"), weights):
            me.attributes.new(name, "FLOAT", "POINT").data.foreach_set("value", w if name == "w_photo" or mirror else w * 0)
        colour = np.repeat([plain[p.material_index] for p in me.polygons], [p.loop_total for p in me.polygons], axis=0)
        me.attributes.new("plain", "FLOAT_COLOR", "CORNER").data.foreach_set("color", colour.ravel())
        me.materials.clear()
        me.materials.append(material)
        me.polygons.foreach_set("material_index", [0] * len(me.polygons))

    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.002)
    bpy.ops.object.mode_set(mode="OBJECT")

    nt = material.node_tree
    nodes, link = nt.nodes, nt.links.new
    bsdf = _bsdf(material)
    out = next(n for n in nodes if n.type == "OUTPUT_MATERIAL")

    def source(socket):
        return socket.links[0].from_node if socket.is_linked else None

    def attribute(name, output):
        n = nodes.new("ShaderNodeAttribute")
        n.attribute_name = name
        return n.outputs[output]

    def layer(image, name):
        uv, tex = nodes.new("ShaderNodeUVMap"), nodes.new("ShaderNodeTexImage")
        uv.uv_map, tex.image, tex.extension = name, image, "EXTEND"
        link(uv.outputs[0], tex.inputs[0])
        return tex.outputs[0]

    def mix(factor, a, b):
        n = nodes.new("ShaderNodeMix")
        n.data_type = "RGBA"
        link(factor, n.inputs[0])
        for socket, value in ((n.inputs[6], a), (n.inputs[7], b)):
            if isinstance(value, tuple):
                socket.default_value = value
            else:
                link(value, socket)
        return n.outputs[2]

    def blend(rest, get):
        return mix(attribute("w_photo", "Fac"), mix(attribute("w_mirror", "Fac"), rest, get("mirror")), get("photo"))

    scene = bpy.context.scene
    engine = scene.render.engine
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 4
    glow = nodes.new("ShaderNodeEmission")

    def bake(kind, name, data):
        image = bpy.data.images.new(f"{material.name}_{name}", size, size)
        if data:
            image.colorspace_settings.name = "Non-Color"
        target = nodes.new("ShaderNodeTexImage")
        target.image = image
        nodes.active = target
        bpy.ops.object.bake(type=kind, margin=12, use_clear=True)
        image.pack()
        return target

    colour_node = source(bsdf.inputs["Base Color"])
    split = source(bsdf.inputs["Roughness"])
    normal_node = source(bsdf.inputs["Normal"])
    link(glow.outputs[0], out.inputs["Surface"])
    link(blend(attribute("plain", "Color"), lambda n: layer(colour_node.image, n)), glow.inputs[0])
    baked = bake("EMIT", "color", False)
    if split:
        packed = source(split.inputs[0])
        link(blend((0, bsdf.inputs["Roughness"].default_value, 0, 1), lambda n: layer(packed.image, n)), glow.inputs[0])
        baked_orm = bake("EMIT", "orm", True)
        link(baked_orm.outputs[0], split.inputs[0])
    link(bsdf.outputs[0], out.inputs["Surface"])
    if normal_node:
        picture = source(normal_node.inputs["Color"]).image

        def bump(name):
            n = nodes.new("ShaderNodeNormalMap")
            n.uv_map = name
            link(layer(picture, name), n.inputs["Color"])
            return n.outputs[0]

        link(blend(nodes.new("ShaderNodeNewGeometry").outputs["Normal"], bump), bsdf.inputs["Normal"])
        baked_normal = bake("NORMAL", "normal", True)
        link(baked_normal.outputs[0], normal_node.inputs["Color"])
        link(normal_node.outputs[0], bsdf.inputs["Normal"])
    link(baked.outputs[0], bsdf.inputs["Base Color"])
    scene.render.engine = engine
    for o in objs:
        for name in ("photo", "mirror"):
            o.data.uv_layers.remove(o.data.uv_layers[name])
        for name in ("w_photo", "w_mirror", "plain"):
            o.data.attributes.remove(o.data.attributes[name])


def planar_uv(obj, axis_u, axis_v, u_range, v_range, faces=None, flip_u=False, material=None):
    """Project UVs along a world axis, like a photo taken straight at the product.

    axis_u, axis_v: "x", "y" or "z": world axes that map to the photo's horizontal and vertical.
    u_range, v_range: (min, max) world coordinates (metres) that the photo crop covers. Get them
        from measure.py / prep_texture.py: the crop box in pixels times metres_per_px.
    faces: optional predicate face -> bool; only those faces are projected (for example faces
        whose normal points at the camera). Other faces keep UV (0, 0).
    material: optional. Give it to put this photo on these faces only, and to keep the UVs of the
        other faces: front photo with faces=facing((0, -1, 0)), then back photo with
        faces=facing((0, 1, 0)). Without it, the call replaces all UV layers.
    """
    idx = {"x": 0, "y": 1, "z": 2}
    slot = _slot(obj, material) if material else None
    if material is None:
        clear_uvs(obj)
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = _uv_layer(bm)
    mw = obj.matrix_world
    for f in bm.faces:
        if faces and not faces(f):
            continue
        for loop in f.loops:
            co = mw @ loop.vert.co
            u = (co[idx[axis_u]] - u_range[0]) / (u_range[1] - u_range[0])
            v = (co[idx[axis_v]] - v_range[0]) / (v_range[1] - v_range[0])
            loop[uv].uv = (1 - u if flip_u else u, v)  # Blender 5.3: assign .uv, not the loop item
        if slot is not None:
            f.material_index = slot
    bm.to_mesh(me)
    bm.free()


def facing(direction, min_dot=0.2):
    """Predicate for planar_uv: faces whose normal points along direction (a world vector)."""
    d = Vector(direction).normalized()
    return lambda f: f.normal.dot(d) > min_dot


def _bsdf(mat):
    nodes = mat.node_tree.nodes
    return next(n for n in nodes if n.type == "BSDF_PRINCIPLED")


def flat_material(name, rgb, roughness=0.5, metallic=0.0, transmission=0.0, ior=1.45):
    """A plain material. rgb is LINEAR (convert from a photo's sRGB with srgb_to_linear)."""
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True  # deprecated in Blender 6.0; new materials already have nodes in 5.x
    b = _bsdf(mat)
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = roughness
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Transmission Weight"].default_value = transmission
    b.inputs["IOR"].default_value = ior
    return mat


# Bare metal, as LINEAR base colours measured from the real metals (physicallybased.info).
METALS = {"gold": (1.0, 0.77, 0.34), "rose_gold": (0.96, 0.68, 0.55), "white_gold": (0.78, 0.74, 0.66), "silver": (0.97, 0.96, 0.91),
          "chrome": (0.55, 0.56, 0.55), "steel": (0.67, 0.64, 0.60), "aluminium": (0.91, 0.92, 0.92), "copper": (0.96, 0.64, 0.54),
          "brass": (0.91, 0.78, 0.42), "bronze": (0.71, 0.49, 0.28), "nickel": (0.66, 0.61, 0.53), "titanium": (0.54, 0.50, 0.45),
          "platinum": (0.68, 0.64, 0.58), "dark_chrome": (0.23, 0.235, 0.245), "aged_bronze": (0.18, 0.12, 0.065)}
FINISH = {"mirror": 0.04, "polished": 0.12, "satin": 0.28, "brushed": 0.38, "cast": 0.55}


def metal_material(name, metal, finish="polished", tint=(1, 1, 1), normal_png=None, orm_png=None):
    """Bare metal. metal: a name in METALS. finish: a name in FINISH, or a roughness.
    Never use a photo for the colour of metal: the photo shows the studio, and the reflection then stays
    in one place when a person turns the product. tint: a small change, for old or lacquered metal.
    normal_png and orm_png: the relief and the roughness, for example from tile_util.py brushed."""
    rgb = tuple(min(1.0, a * b) for a, b in zip(METALS[metal], tint))
    mat = flat_material(name, rgb, FINISH.get(finish, finish), metallic=1.0)
    nt, b = mat.node_tree, _bsdf(mat)

    def picture(path):
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(path)
        tex.image.colorspace_settings.name = "Non-Color"
        return tex.outputs["Color"]
    if normal_png:
        relief = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(picture(normal_png), relief.inputs["Color"])
        nt.links.new(relief.outputs["Normal"], b.inputs["Normal"])
    if orm_png:
        split = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(picture(orm_png), split.inputs[0])
        nt.links.new(split.outputs[1], b.inputs["Roughness"])
        nt.links.new(split.outputs[2], b.inputs["Metallic"])
    return mat


def gloss_material(name, rgb, roughness=0.45, coat=1.0, coat_roughness=0.04):
    """Lacquer, piano black, car paint, patent leather or shiny plastic: a colour below a clear, sharp coat.
    rgb is LINEAR. The GLB keeps the coat (KHR_materials_clearcoat)."""
    mat = flat_material(name, rgb, roughness)
    b = _bsdf(mat)
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = coat_roughness
    return mat


def photo_material(name, color_png, orm_png=None, normal_png=None, roughness=0.5, repeat=False):
    """A material that the glTF exporter keeps: image base colour, optional packed ORM
    (G = roughness, B = metallic) and optional normal map. repeat=True: the images are a small tile of
    cloth or leather that repeats across the UVs."""
    mat = flat_material(name, (0.8, 0.8, 0.8), roughness)
    nt = mat.node_tree
    b = _bsdf(mat)
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(color_png)
    tex.extension = "REPEAT" if repeat else "EXTEND"
    nt.links.new(tex.outputs["Color"], b.inputs["Base Color"])
    if orm_png:
        orm = nt.nodes.new("ShaderNodeTexImage")
        orm.image = bpy.data.images.load(orm_png)
        orm.image.colorspace_settings.name = "Non-Color"
        orm.extension = tex.extension
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(orm.outputs["Color"], sep.inputs["Color"])
        nt.links.new(sep.outputs["Green"], b.inputs["Roughness"])
        nt.links.new(sep.outputs["Blue"], b.inputs["Metallic"])
    if normal_png:
        nrm = nt.nodes.new("ShaderNodeTexImage")
        nrm.image = bpy.data.images.load(normal_png)
        nrm.image.colorspace_settings.name = "Non-Color"
        nrm.extension = tex.extension
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(nrm.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    return mat


def srgb_to_linear(rgb255):
    def c(v):
        v = v / 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return tuple(c(v) for v in rgb255)


def bounds(objs=None):
    objs = objs or [o for o in bpy.context.scene.objects if o.type == "MESH"]
    dg = bpy.context.evaluated_depsgraph_get()
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in objs:
        ev = o.evaluated_get(dg)
        for v in ev.to_mesh().vertices:
            w = o.matrix_world @ v.co
            lo = Vector(map(min, lo, w))
            hi = Vector(map(max, hi, w))
        ev.to_mesh_clear()
    return lo, hi


def fit_to_size(axis, metres, measure=None):
    """Scale every mesh uniformly so the model measures `metres` along `axis` ("x", "y", "z"),
    then put its lowest point at z = 0 and centre it on x and y. Call it last, before export.

    measure: optional list of the objects that the known size covers, for example only the bag body
        when a clip sticks out. Every mesh is scaled in all cases."""
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    i = {"x": 0, "y": 1, "z": 2}[axis]
    lo, hi = bounds(measure or objs)
    k = metres / (hi[i] - lo[i])
    lo, hi = bounds(objs)
    centre = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    for o in objs:
        o.location = (o.location - centre) * k
        o.scale = o.scale * k
    bpy.context.view_layer.update()


def export_glb(path):
    """Export the scene as GLB, metres, Y-up, modifiers applied. It also puts the rotation of each part into its points, because the
    viewer can take a product apart or open it only if no part has a rotation of its own."""
    turned = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.parent and not o.children and not o.animation_data
              and o.matrix_world.to_quaternion().angle > 1e-5]
    for o in turned:
        flat = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))  # a mirror needs the old axes
        place, turn, size = o.matrix_world.decompose()
        flat.transform((turn.to_matrix() @ Matrix.Diagonal(size)).to_4x4())
        if size.x * size.y * size.z < 0:
            flat.flip_normals()
        o.modifiers.clear()
        o.data = flat
        o.matrix_world = Matrix.Translation(place)
    bpy.context.view_layer.update()
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_apply=True, export_yup=True)


def crown(obj, degrees=5.0):
    """Make the flat faces of a metal, lacquer or glass part reflect as if they had a very small curve.
    Only the shading normals change: the shape and the outline stay the same. A truly flat plate reflects one
    point of the room, so it looks like grey or black card. Use it after bake_modifiers(), on parts with
    beveled edges. Each separate piece of the mesh, such as each letter, gets its own curve."""
    from math import radians, tan
    me = obj.data
    group = list(range(len(me.vertices)))

    def root(i):
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i
    for e in me.edges:
        a, b = root(e.vertices[0]), root(e.vertices[1])
        if a != b:
            group[a] = b
    piece = np.array([root(i) for i in range(len(group))])
    at = np.array([v.co[:] for v in me.vertices])
    middle, half = np.zeros_like(at), np.ones_like(at)
    for g in np.unique(piece):
        m = piece == g
        low, high = at[m].min(0), at[m].max(0)
        middle[m], half[m] = (low + high) / 2, np.maximum((high - low) / 2, 1e-9)
    lean = (at - middle) / half * tan(radians(degrees))
    out = []
    for loop, n in zip(me.loops, me.corner_normals):
        n, k = np.array(n.vector[:]), lean[loop.vertex_index]
        n = n + k - n * float(n @ k)
        out.append(tuple(n / np.linalg.norm(n)))
    me.normals_split_custom_set(out)
    return obj


def glass_material(name, roughness=0.02, ior=1.5):
    """For renders only: a web viewer shows it as plain white on a white page, so use see_through() for a product.
    Clear glass or clear plastic (ior 1.49 acrylic, 1.58 polycarbonate). Model it as one closed, solid
    outer shape without an inner wall. After export_glb(), call add_glass(). Frosted glass: roughness 0.35."""
    return flat_material(name, (1, 1, 1), roughness, transmission=1.0, ior=ior)


def see_through(name, rgb=(0.55, 0.58, 0.57), alpha=0.035, roughness=0.05):
    """Clear or frosted glass and plastic that a person can see in a web viewer on a white page. rgb is LINEAR.
    Clear: alpha 0.035, and add edge_fins() for the dark outline. Frosted: alpha 0.55, roughness 0.5, the colour of
    the glass. Use it in place of glass_material(): a viewer shows a transmission material as plain white there."""
    mat = flat_material(name, rgb, roughness)
    _bsdf(mat).inputs["Alpha"].default_value = alpha
    try:
        mat.surface_render_method = "BLENDED"
    except AttributeError:
        mat.blend_method = "BLEND"
    return mat


def edge_fins(name, outer, wall, count=240, rgb=(0.07, 0.08, 0.08), alpha=0.03):
    """The dark outline of round clear glass: thin sheets that stand inside the glass wall and point to the axis.
    A person looks along them in the middle, so they do not show, and across them at the outline, where they add up.
    outer: rows of (radius, z) in metres on the outside, from the bottom to the top, about 1 mm apart on curves.
    wall: how wide the dark line is, in metres, about 6 % of the radius. A larger alpha gives a darker line."""
    from math import cos, pi, sin
    verts, faces = [], []
    for k in range(count):
        c, s, o = cos(2 * pi * k / count), sin(2 * pi * k / count), len(verts)
        for r, z in outer:
            r = r * 0.9985
            q = r - min(wall, r * 0.5)
            verts += [(r * c, r * s, z), (q * c, q * s, z)]
        faces += [(o + 2 * i, o + 2 * i + 1, o + 2 * i + 3, o + 2 * i + 2) for i in range(len(outer) - 1)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.materials.append(see_through(name, rgb, alpha, 1.0))
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def add_glass(path, names, thickness, tint=(1, 1, 1), depth=0.05):
    """Give glass its thickness and its colour in a finished GLB. Blender leaves both out.
    thickness: how far light goes through the glass, in metres (a tumbler wall 0.003, a solid bottle base 0.02).
    tint: LINEAR colour that white light has after it goes through `depth` metres of the glass."""
    def change(doc):
        for m in doc["materials"]:
            if m["name"] in names:
                m.setdefault("extensions", {})["KHR_materials_volume"] = {
                    "thicknessFactor": thickness, "attenuationColor": list(tint), "attenuationDistance": depth}
        return "KHR_materials_volume"
    _patch(path, change)


def _patch(path, change):
    """Change the JSON part of a GLB. change(doc) returns the name of the extension that it used."""
    import json
    import struct
    data = open(path, "rb").read()
    size = struct.unpack_from("<I", data, 12)[0]
    doc, rest = json.loads(data[20:20 + size]), data[20 + size:]
    name = change(doc)
    used = doc.setdefault("extensionsUsed", [])
    if name not in used:
        used.append(name)
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sIIII", b"glTF", 2, 20 + len(text) + len(rest), len(text), 0x4E4F534A) + text + rest)


def add_ior(path, ior, names):
    """Write the IOR of a stone into a finished GLB. Blender leaves it out when the transmission is 0,
    and a viewer then uses 1.5, which gives weak glints. names: a list of material names."""
    def change(doc):
        for m in doc["materials"]:
            if m["name"] in names:
                m.setdefault("extensions", {})["KHR_materials_ior"] = {"ior": ior}
        return "KHR_materials_ior"
    _patch(path, change)
