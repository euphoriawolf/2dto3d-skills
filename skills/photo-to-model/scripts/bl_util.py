"""Blender helpers for the 2dto3D photo-to-model skill. MIT licence. Tested on Blender 5.3.

Import it at the top of build.py:

    import sys; sys.path.insert(0, "/path/to/photo-to-model/scripts")
    from bl_util import *

Everything here works in headless Blender (`--background`), where operators that need a 3D
viewport (for example UV "Project from View") fail with "poll() failed, context is incorrect".
"""
import bmesh
import bpy
from mathutils import Vector


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def bake_modifiers(obj, name=None):
    """Return a new plain mesh object with every modifier applied. Use it before UV projection,
    so the UVs sit on the final smoothed surface, not on the cage."""
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(obj.evaluated_get(dg))
    new = bpy.data.objects.new(name or obj.name, me)
    new.matrix_world = obj.matrix_world.copy()
    bpy.context.scene.collection.objects.link(new)
    bpy.data.objects.remove(obj)
    new.name = name or new.name
    return new


def clear_uvs(obj):
    """Remove every UV layer. Curve-to-mesh and some primitives add one; the glTF exporter writes
    the FIRST layer, so a projection added second is silently ignored."""
    me = obj.data
    while me.uv_layers:
        me.uv_layers.remove(me.uv_layers[0])


def planar_uv(obj, axis_u, axis_v, u_range, v_range, faces=None, flip_u=False):
    """Project UVs along a world axis, like a photo taken straight at the product.

    axis_u, axis_v: "x", "y" or "z": world axes that map to the photo's horizontal and vertical.
    u_range, v_range: (min, max) world coordinates (metres) that the photo crop covers. Get them
        from measure.py / prep_texture.py: the crop box in pixels times metres_per_px.
    faces: optional predicate face -> bool; only those faces are projected (for example faces
        whose normal points at the camera). Other faces keep UV (0, 0).
    Replaces all UV layers with one layer named "UVMap".
    """
    idx = {"x": 0, "y": 1, "z": 2}
    clear_uvs(obj)
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = bm.loops.layers.uv.new("UVMap")
    mw = obj.matrix_world
    for f in bm.faces:
        if faces and not faces(f):
            continue
        for loop in f.loops:
            co = mw @ loop.vert.co
            u = (co[idx[axis_u]] - u_range[0]) / (u_range[1] - u_range[0])
            v = (co[idx[axis_v]] - v_range[0]) / (v_range[1] - v_range[0])
            loop[uv].uv = (1 - u if flip_u else u, v)  # Blender 5.3: assign .uv, not the loop item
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


def photo_material(name, color_png, orm_png=None, normal_png=None, roughness=0.5):
    """A material that the glTF exporter keeps: image base colour, optional packed ORM
    (G = roughness, B = metallic) and optional normal map."""
    mat = flat_material(name, (0.8, 0.8, 0.8), roughness)
    nt = mat.node_tree
    b = _bsdf(mat)
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(color_png)
    tex.extension = "EXTEND"
    nt.links.new(tex.outputs["Color"], b.inputs["Base Color"])
    if orm_png:
        orm = nt.nodes.new("ShaderNodeTexImage")
        orm.image = bpy.data.images.load(orm_png)
        orm.image.colorspace_settings.name = "Non-Color"
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(orm.outputs["Color"], sep.inputs["Color"])
        nt.links.new(sep.outputs["Green"], b.inputs["Roughness"])
        nt.links.new(sep.outputs["Blue"], b.inputs["Metallic"])
    if normal_png:
        nrm = nt.nodes.new("ShaderNodeTexImage")
        nrm.image = bpy.data.images.load(normal_png)
        nrm.image.colorspace_settings.name = "Non-Color"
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


def fit_to_size(axis, metres, objs=None):
    """Scale every mesh uniformly so the model measures `metres` along `axis` ("x", "y", "z"),
    then put its lowest point at z = 0 and centre it on x and y. Call it last, before export."""
    objs = objs or [o for o in bpy.context.scene.objects if o.type == "MESH"]
    lo, hi = bounds(objs)
    i = {"x": 0, "y": 1, "z": 2}[axis]
    k = metres / (hi[i] - lo[i])
    centre = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    for o in objs:
        o.location = (o.location - centre) * k
        o.scale = o.scale * k
    bpy.context.view_layer.update()


def export_glb(path):
    """Export the scene as GLB, metres, Y-up, modifiers applied."""
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_apply=True, export_yup=True)
