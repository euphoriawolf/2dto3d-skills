"""Wrap several photos around a model and give the surface depth. Part of the 2dto3D
photo-to-model skill. MIT licence. Runs inside Blender (numpy only). Tested on Blender 5.3.

    from bl_util import *
    from wrap_util import *

    fit_to_size("x", 0.30)                       # the real size first: every depth is in metres
    wrap = wrap_photos([body], [
        Photo("side.png", 0, 0), Photo("other.png", 180, 0), Photo("top.png", -90, 90)],
        pins=[{"side": (253, 181), "top": (222, 310)}],
        weave=[Weave("mesh", 0.0011, 0.00012)])
    ink = flat_material("ink", srgb_to_linear((40, 40, 42)), 0.5)
    raise_print(wrap, height=0.0007, ink=ink)    # printed stripes and logos get real thickness
    add_depth(wrap, parts=[laces, lining])       # soft shadows in the creases, for every part
    export_glb("model.glb")

Where the methods come from:
  - Two bands, a wide blend for colour and a narrow one for detail: Burt and Adelson 1983,
    Baumberg 2002. Prints stay sharp and the light changes slowly.
  - Pins move each photo a little, so that prints meet: the non-rigid correction of Zhou and
    Koltun 2014. Pixels near an outline are not used (their section 3).
  - Height from one photo, dark is deep, at several scales: Glencross et al. 2008, equations
    13 and 14. It is an estimate. Printed areas are left out, or a black logo becomes a pit.
"""
import math
import os
from dataclasses import dataclass, replace
from typing import Callable, Optional

import bmesh
import bpy
import numpy as np
from mathutils import Vector, geometry

from bl_util import _bsdf, bounds


@dataclass
class Photo:
    """One photo. azimuth and elevation are those of render_check.py --match. A photo from above
    with the +X end of the product at its top edge has azimuth -90 and elevation 90."""
    path: str
    azimuth: float
    elevation: float = 0
    distance: float = 8.0           # camera distance in product radii
    box: Optional[tuple] = None     # (x0, y0, x1, y1) of the product in pixels; found if absent
    background: float = 247         # a pixel brighter than this is background
    weight: float = 1.0             # above 1: prefer this photo
    zone: Optional[Callable] = None # points (metres) -> 0..1: where this photo can be used
    hide: tuple = ()                # outlines in pixels, each a list of (x, y): do not use this part.
                                    # For a thing that is its own part in the model: laces, a strap, a tag


@dataclass
class Weave:
    """A fabric pattern that the photo is too small to show. kind: mesh, knit, canvas or leather.
    pitch: size of one repeat in metres. depth: height in metres. where: optional function
    (points, normals, colour 0..255) -> 0..1. The default is every surface without print.
    calm: how much of the fine detail of the photo to remove there, 0 to 1. A small photo shows a
    mesh as dirt. shade: how much darker the holes are."""
    kind: str
    pitch: float
    depth: float
    where: Optional[Callable] = None
    calm: float = 0.0
    shade: float = 0.07


# ---------- small image tools

def read_image(path):
    """Pixels as float32, 0..255, sRGB as stored, first row at the BOTTOM of the picture."""
    im = bpy.data.images.load(os.path.abspath(path), check_existing=False)
    a = np.empty(len(im.pixels), "float32")
    im.pixels.foreach_get(a)
    a = a.reshape(im.size[1], im.size[0], im.channels)
    bpy.data.images.remove(im)
    if a.shape[2] == 4:
        a = a[..., :3] * a[..., 3:] + 1 - a[..., 3:]
    return a[..., :3] * 255


def write_image(name, a, path, data=False):
    """Save an array of 0..255 (first row at the bottom) and return the Blender image."""
    im = bpy.data.images.new(name, a.shape[1], a.shape[0])
    if data:
        im.colorspace_settings.name = "Non-Color"
    rgba = np.ones(a.shape[:2] + (4,), "float32")
    rgba[..., :3] = np.clip(a, 0, 255) / 255
    im.pixels.foreach_set(rgba.ravel())
    im.filepath_raw = os.path.abspath(path)
    im.file_format = "JPEG" if path.endswith(".jpg") else "PNG"
    im.save(quality=93)
    bpy.data.images.remove(im)
    im = bpy.data.images.load(os.path.abspath(path), check_existing=False)
    im.name = name
    if data:
        im.colorspace_settings.name = "Non-Color"
    return im


def blur(a, sigma, wrap=(False, False), axes=(0, 1)):
    """Gaussian blur of the first two axes, or of one of them (three box passes)."""
    a = np.asarray(a, "float32")
    r = max(int(round(sigma * 1.88 / 2)), 1) if sigma > 0.35 else 0
    if not r:
        return a
    for ax in axes:
        pad = [(0, 0)] * a.ndim
        n = min(3 * r, a.shape[ax]) if wrap[ax] else 3 * r
        pad[ax] = (n + 1, n)
        b = np.pad(a, pad, "wrap" if wrap[ax] else "edge")
        for _ in range(3):
            c = np.cumsum(b, ax, dtype="float64")
            hi = np.take(c, np.minimum(np.arange(c.shape[ax]) + r, c.shape[ax] - 1), ax)
            lo = np.take(c, np.maximum(np.arange(c.shape[ax]) - r - 1, 0), ax)
            b = ((hi - lo) / (2 * r + 1)).astype("float32")
        a = np.take(b, np.arange(n + 1, n + 1 + a.shape[ax]), ax)
    return a


def sample(a, x, y, sharp=False):
    """Read picture a at pixel positions. sharp: Catmull-Rom instead of linear."""
    h, w = a.shape[:2]
    x, y = np.clip(x, 0, w - 1.001), np.clip(y, 0, h - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = (x - x0).astype("float32"), (y - y0).astype("float32")

    def kernel(t):
        if not sharp:
            return ((0, 1 - t), (1, t))
        return ((-1, ((-t + 2) * t - 1) * t / 2), (0, ((3 * t - 5) * t * t + 2) / 2),
                (1, ((-3 * t + 4) * t + 1) * t / 2), (2, (t - 1) * t * t / 2))
    out = 0
    for j, wy in kernel(fy):
        row = np.clip(y0 + j, 0, h - 1)
        for i, wx in kernel(fx):
            k = wx * wy
            out = out + a[row, np.clip(x0 + i, 0, w - 1)] * (k[..., None] if a.ndim == 3 else k)
    return out


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def grow(mask, r):
    return blur(mask.astype("float32"), max(r / 1.6, 0.6)) > 0.02


# ---------- photo and camera

class _Shot:
    def __init__(self, photo, objs):
        self.photo = photo
        self.name = os.path.splitext(os.path.basename(photo.path))[0]
        self.rgb = read_image(photo.path)
        h, w = self.rgb.shape[:2]
        m = self.rgb.min(-1) < photo.background
        m = blur(m, 1) > 0.5
        # Holes inside the outline belong to the product: a white part on a white background.
        ys, xs = np.arange(h)[:, None], np.arange(w)[None]
        big = 10 ** 6
        left = np.where(m, xs, big).min(1, keepdims=True)
        right = np.where(m, xs, -big).max(1, keepdims=True)
        low = np.where(m, ys, big).min(0, keepdims=True)
        high = np.where(m, ys, -big).max(0, keepdims=True)
        self.mask = (xs >= left) & (xs <= right) & (ys >= low) & (ys <= high)
        if photo.box:
            x0, y0, x1, y1 = photo.box
            self.box = (x0, h - y1, x1, h - y0)
        else:
            y, x = np.nonzero(self.mask)
            self.box = (x.min(), y.min(), x.max() + 1, y.max() + 1)
        lo, hi = bounds(objs)
        centre, radius = np.array((lo + hi) / 2), (hi - lo).length / 2
        az, el = math.radians(photo.azimuth), math.radians(photo.elevation)
        self.back = np.array([math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)])
        self.right = np.array([math.cos(az), math.sin(az), 0])
        self.up = np.cross(self.back, self.right)
        self.eye = centre + self.back * radius * photo.distance
        self.radius = radius
        self.shift = None
        pts = np.concatenate([_world(o) for o in objs])
        flat, _ = self._flat(pts)
        self.low, self.span = flat.min(0), np.ptp(flat, axis=0)
        self.metres = radius * photo.distance * self.span[0] / (self.box[2] - self.box[0])  # per pixel

    def _flat(self, p):
        d = np.asarray(p, float) - self.eye
        depth = -(d @ self.back)
        return np.stack([d @ self.right / depth, d @ self.up / depth], -1), depth

    def project(self, p, warp=True):
        """World points -> pixel x, pixel y (from the bottom), distance."""
        flat, depth = self._flat(p)
        t = (flat - self.low) / self.span
        x = self.box[0] + t[..., 0] * (self.box[2] - self.box[0])
        y = self.box[1] + t[..., 1] * (self.box[3] - self.box[1])
        if warp and self.shift is not None:
            at, move, sigma = self.shift
            dx, dy = 0, 0
            for (ax, ay), (mx, my) in zip(at, move):
                k = np.exp(-((x - ax) ** 2 + (y - ay) ** 2) / (2 * sigma ** 2))
                dx, dy = dx + k * mx, dy + k * my
            x, y = x + dx, y + dy
        return x, y, depth

    def ray(self, px, py):
        """Pixel (from the TOP, as an image program shows it) -> direction from the eye."""
        y = self.rgb.shape[0] - py
        t = np.array([(px - self.box[0]) / (self.box[2] - self.box[0]), (y - self.box[1]) / (self.box[3] - self.box[1])])
        f = self.low + t * self.span
        d = -self.back + self.right * f[0] + self.up * f[1]
        return d / np.linalg.norm(d)


def _world(o):
    v = np.empty(len(o.data.vertices) * 3)
    o.data.vertices.foreach_get("co", v)
    m = np.array(o.matrix_world)
    return v.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def pull_to_pins(obj, photos, pins, reach=0.1, all_objs=None, keep=None):
    """Move the surface onto points that two photos show. pins: dicts of photo name -> (x, y) in
    pixels from the top left. reach: radius of the pull in metres. keep: optional function
    points -> 0..1, 0 where the surface must not move. Prints how far each point was away."""
    shots = {s.name: s for s in (_Shot(p, all_objs or [obj]) for p in photos)}
    points = _world(obj)
    goals = []
    for pin in pins:
        goal, gap = _triangulate(shots, pin)
        if goal is None:
            continue
        j = np.argmin(((points - goal) ** 2).sum(1))
        near = np.linalg.norm(points[j] - goal)
        eyes = np.mean([shots[n].back for n in pin if n in shots], axis=0)
        side = "outside" if (points[j] - goal) @ eyes > 0 else "inside"
        goals.append(goal)
        print(f"PIN {pin} rays miss by {gap * 1000:.1f} mm, the surface is {near * 1000:.1f} mm {side}")
    goals = np.array(goals)
    hold = 1 if keep is None else keep(points)[:, None]
    for _ in range(12):
        move, total = np.zeros_like(points), np.zeros(len(points))
        for goal in goals:
            j = np.argmin(((points - goal) ** 2).sum(1))
            k = np.exp(-((points - points[j]) ** 2).sum(1) / (2 * reach ** 2))
            move += k[:, None] * (goal - points[j])
            total += k
        points = points + move / np.maximum(total, 1)[:, None] * hold
    inverse = np.array(obj.matrix_world.inverted())
    obj.data.vertices.foreach_set("co", (points @ inverse[:3, :3].T + inverse[:3, 3]).ravel())
    obj.data.update()


def _triangulate(shots, pin):
    a, b, rays = np.zeros((3, 3)), np.zeros(3), []
    for name, (px, py) in pin.items():
        if name in shots:
            s = shots[name]
            d = s.ray(px, py)
            m = np.eye(3) - np.outer(d, d)
            a, b = a + m, b + m @ s.eye
            rays.append((s.eye, m))
    if len(rays) < 2:
        return None, 0
    p = np.linalg.solve(a, b)
    return p, max(np.linalg.norm(m @ (p - e)) for e, m in rays)


def trace_on(photo, pixels, objs, lift=0.0, steps=0):
    """Points that you read off a photo -> points on the model: a ray from the camera through each
    pixel, to the first surface of objs. pixels: (x, y) from the top left. lift: metres above the
    surface. steps: follow the line through the pixels with this number of points, so that it goes over
    edges and does not cut through them. Use it for laces, seams and straps. Call it when the outline of the model is final."""
    from mathutils.bvhtree import BVHTree
    shot = _Shot(photo, [o for o in bpy.context.scene.objects if o.type == "MESH"])
    verts, faces = [], []
    for o in objs:
        n = len(verts)
        verts += _world(o).tolist()
        faces += [[n + i for i in p.vertices] for p in o.data.polygons]
    tree = BVHTree.FromPolygons(verts, faces)
    pixels = np.array(pixels, float)
    if steps:
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pixels, axis=0), axis=1))]
        pixels = np.stack([np.interp(np.linspace(0, s[-1], steps), s, pixels[:, c]) for c in (0, 1)], 1)
    rays = [shot.ray(px, py) for px, py in pixels]
    hits = [tree.ray_cast(Vector(shot.eye), Vector(d)) for d in rays]
    far = np.array([h[3] if h[0] is not None else np.nan for h in hits])
    lost = np.isnan(far)
    if lost.all() or (lost.any() and not steps):
        for (px, py), gone in zip(pixels, lost):
            if gone:
                print(f"TRACE no surface at pixel {px:.0f}, {py:.0f}")
    if lost.all():
        return np.empty((0, 3))
    if steps:       # a lace is tight: over a gap or a step it keeps the height of its neighbours
        far[lost] = np.interp(np.flatnonzero(lost), np.flatnonzero(~lost), far[~lost])
        wide = np.pad(far, 2, "edge")
        near = np.min([wide[i:i + len(far)] for i in range(5)], axis=0)
        near = np.pad(near, 2, "edge")
        far = np.minimum(far, np.max([near[i:i + len(far)] for i in range(5)], axis=0))
    out = []
    for d, t, (at, normal, _, _), gone in zip(rays, far, hits, lost):
        if gone and not steps:
            continue
        normal = Vector(shot.back) if gone else normal if normal.dot(Vector(d)) < 0 else -normal
        out.append(shot.eye + d * t + np.array(normal) * lift)
    out = np.array(out)
    if steps and len(out) > 4:
        for _ in range(3):                      # smooth, then lift each point clear of the surface
            out[1:-1] = out[1:-1] / 2 + (out[:-2] + out[2:]) / 4
            for i, q in enumerate(out):
                at, normal, _, _ = tree.find_nearest(Vector(q))
                normal = normal if normal.dot(Vector(shot.back)) > -0.2 else -normal
                rise = (Vector(q) - at).dot(normal)
                if rise < lift:
                    out[i] = q + np.array(normal) * (lift - rise)
    return out


# ---------- surface maps

class _joined:
    """One temporary mesh of several objects, in world space, with their UV maps. A bake of one mesh
    is much faster than a bake of each lace. The originals are hidden from the render."""

    def __init__(self, objs):
        self.objs = objs

    def __enter__(self):
        verts, faces, uvs, soft = [], [], [], []
        for o in self.objs:
            me, n = o.data, len(verts)
            verts += _world(o).tolist()
            faces += [[n + i for i in p.vertices] for p in me.polygons]
            soft += [p.use_smooth for p in me.polygons]
            uv = np.empty(len(me.loops) * 2, "float32")
            me.uv_layers[0].data.foreach_get("uv", uv)
            uvs.append(uv)
        me = bpy.data.meshes.new("_joined")
        me.from_pydata(verts, [], faces)
        me.uv_layers.new(name="UVMap").data.foreach_set("uv", np.concatenate(uvs))
        me.polygons.foreach_set("use_smooth", soft)
        self.mesh = bpy.data.objects.new("_joined", me)
        bpy.context.scene.collection.objects.link(self.mesh)
        self.was = [o.hide_render for o in self.objs]
        for o in self.objs:
            o.hide_render = True
        return self.mesh

    def __exit__(self, *error):
        for o, hidden in zip(self.objs, self.was):
            o.hide_render = hidden
        bpy.data.meshes.remove(self.mesh.data)


def _bake(objs, images, kind, samples=1, **settings):
    """Bake into one image per material. images: material -> image."""
    scene = bpy.context.scene
    engine, scene.render.engine = scene.render.engine, "CYCLES"
    scene.cycles.samples = samples
    nodes = []
    for m, im in images.items():
        n = m.node_tree.nodes.new("ShaderNodeTexImage")
        n.image = im
        m.node_tree.nodes.active = n
        nodes.append((m, n))
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.bake(type=kind, use_clear=True, **settings)
    for m, n in nodes:
        m.node_tree.nodes.remove(n)
    scene.render.engine = engine


def _surface(objs, w, h):
    """World point and normal of each texel, and a mask of the texels in use."""
    out = {}
    mat = _material("_surface")
    nt = mat.node_tree
    glow, geo = nt.nodes.new("ShaderNodeEmission"), nt.nodes.new("ShaderNodeNewGeometry")
    target = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    nt.links.new(glow.outputs[0], target.inputs["Surface"])
    with _joined(objs) as mesh:
        mesh.data.materials.append(mat)
        for name in ("Position", "Normal"):
            nt.links.new(geo.outputs[name], glow.inputs[0])
            im = bpy.data.images.new("_s", w, h, float_buffer=True, alpha=True)
            im.colorspace_settings.name = "Non-Color"
            im.generated_color = (0, 0, 0, 0)
            _bake([mesh], {mat: im}, "EMIT", margin=6)
            a = np.empty(w * h * 4, "float32")
            im.pixels.foreach_get(a)
            out[name] = a.reshape(h, w, 4)
            bpy.data.images.remove(im)
    bpy.data.materials.remove(mat)
    n = out["Normal"][..., :3]
    size = np.linalg.norm(n, axis=-1)
    return out["Position"][..., :3], n / np.maximum(size, 1e-6)[..., None], size > 0.5


def _steps(pos, wrap):
    """Metres per texel along u and v, and a mask that is 0 at the edge of a UV island."""
    du = (np.roll(pos, -1, 1) - np.roll(pos, 1, 1)) / 2
    dv = (np.roll(pos, -1, 0) - np.roll(pos, 1, 0)) / 2
    if not wrap:
        du[:, 0], du[:, -1] = du[:, 1], du[:, -2]
    dv[0], dv[-1] = dv[1], dv[-2]
    lu, lv = np.linalg.norm(du, axis=-1), np.linalg.norm(dv, axis=-1)
    mu, mv = np.median(lu[lu > 0]), np.median(lv[lv > 0])
    good = (lu < 8 * mu) & (lv < 8 * mv)
    return np.clip(lu, mu / 6, 8 * mu), np.clip(lv, mv / 6, 8 * mv), good


def normal_map(height, pos, wrap=False, used=None):
    """Height in metres -> tangent-space normal map (0..255, +Y up, as glTF needs)."""
    lu, lv, good = _steps(pos, wrap)
    hu = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) / 2 / lu
    hv = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) / 2 / lv
    hv[0] = hv[-1] = 0
    if not wrap:
        hu[:, 0] = hu[:, -1] = 0
    ok = good if used is None else good & used
    n = np.stack([-np.clip(hu, -1.5, 1.5) * ok, -np.clip(hv, -1.5, 1.5) * ok, np.ones_like(hu)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return (n * 0.5 + 0.5) * 255


def weave_height(kind, pitch, points, normals):
    """A fabric pattern, 0 (deep) to 1 (high), at a constant real size on any surface."""
    def pattern(a, b):
        a, b = a / pitch, b / pitch
        if kind == "mesh":      # rows of small round holes, each row moved by half a hole
            row = np.floor(b)
            x, y = (a + 0.5 * (row % 2)) % 1 - 0.5, b % 1 - 0.5
            return smooth((np.hypot(x, y * 1.15) - 0.16) / 0.22)
        if kind == "knit":      # columns of V stitches
            x = a % 1 - 0.5
            y = (b * 1.3 + np.abs(x) * 0.9) % 1 - 0.5
            return np.clip(1 - (y * 2) ** 2, 0, 1) * np.clip(np.sin(np.pi * np.abs(x) * 2) * 1.6, 0, 1)
        if kind == "canvas":    # over and under threads
            over = (np.floor(a) + np.floor(b)) % 2
            u, v = np.abs(np.sin(np.pi * a)), np.abs(np.sin(np.pi * b))
            return np.where(over > 0.5, v * (0.55 + 0.45 * u), u * (0.55 + 0.45 * v))
        if kind == "leather":   # cells of different sizes: distance to the nearest of random points
            best = np.full(a.shape, 9.0, "float32")
            second = best.copy()
            ca, cb = np.floor(a), np.floor(b)
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    s = np.sin((ca + i) * 127.1 + (cb + j) * 311.7) * 43758.5453
                    t = np.sin((ca + i) * 269.5 + (cb + j) * 183.3) * 43758.5453
                    d = np.hypot(ca + i + s % 1 - a, cb + j + t % 1 - b)
                    second = np.minimum(np.maximum(d, best), second)
                    best = np.minimum(best, d)
            return smooth((second - best) / 0.35)
        raise ValueError(f"no such weave: {kind}")
    out, total = 0, 1e-6
    for ax, (i, j) in enumerate(((1, 2), (0, 2), (0, 1))):
        w = np.abs(normals[..., ax]) ** 10
        out, total = out + w * pattern(points[..., i], points[..., j]), total + w
    return (out / total).astype("float32")


def photo_height(lum, valid, metres, scales=(1.5, 4.5, 13)):
    """Height in metres from brightness: dark is deep (Glencross et al. 2008, equations 13, 14).
    valid: 1 on one plain material. Print and background are 0 and get no height."""
    total = np.zeros_like(lum)
    v = valid.astype("float32")
    levels = []
    for s in (0.7,) + tuple(scales):
        levels.append(blur(lum * v, s) / np.maximum(blur(v, s), 1e-3))
    for i, s in enumerate(scales):
        shade = np.clip(levels[i] / np.maximum(levels[i + 1], 1) * 0.5, 0.2, 0.8)
        depth = np.where(shade <= 0.5, np.sqrt(1 / shade - 1), 2 * (1 - shade))
        total -= s * (depth - 1)
    # A hole at the edge of a print is the print, not a hole.
    return total * metres * smooth((blur(v, 2.5) - 0.7) / 0.3)


# ---------- the wrap

class Wrap:
    """What wrap_photos() made. raise_print() and add_depth() use it."""


def wrap_photos(objs, photos, pins=(), weave=(), out="wrap", size=(3072, 1536), relief=0.6, white=236,
                flatten=0.5, plain=None, copies=(), print_ratio=0.5, roughness=0.82, print_roughness=0.5,
                metal=None, keep_uv=False, wrap_u=False, fill=None, carve=None):
    """Put all the photos on objs as one texture, with relief and roughness.

    pins: dicts of photo name -> (x, y) pixels from the top left, one for each point that you see
        in one or more photos. Corners of a logo or a stripe are best.
    weave: Weave patterns for fabric or leather.
    out: file prefix. It writes _color.jpg, _normal.png and _orm.jpg.
    relief: strength of the height that is read from the photo (0 = off).
    white: the brightest value (sRGB) of a white product. White at 240 has no room for shading.
    flatten: how much of the slow light change in the photo to remove (0 to 1).
    copies: for sides that no photo shows: "x" or "y" (mirror), or "turn" (half turn).
    plain: sRGB colour for the rest. If absent, the colour of the nearest visible surface is used.
    metal: "gold" or "silver" if the photo shows print, trim or hardware in that metal, or a function
        (colour 0..255) -> 0..1.
    keep_uv: the objects have UVs with no overlap (lathe() and shoe() make them). wrap_u: the
        texture joins at its left and right edges.
    fill: optional function (points, normals) -> (colour array, weight array) for a part that the
        photos show wrongly.
    carve: optional function (points, normals) -> height in metres, for relief that you know but that the
        photos do not show: a seam, a groove, an overlay. See decal(metres=...).
    """
    w, h = size
    if not keep_uv:
        _unwrap(objs)
    shots = [_Shot(p, [o for o in bpy.context.scene.objects if o.type == "MESH"]) for p in photos]
    pos, nor, used = _surface(objs, w // 2, h // 2)
    byname = {s.name: s for s in shots}
    flat_pos, flat_nor = pos[used], nor[used]

    # Pins: find the surface point, then move each photo so that the print lands on it.
    moves = {s.name: ([], []) for s in shots}
    for pin in pins:
        goal, _ = _triangulate(byname, pin)
        if goal is None:
            continue
        near = flat_pos[np.argmin(((flat_pos - goal) ** 2).sum(1))]
        for name, (px, py) in pin.items():
            s = byname.get(name)
            if s:
                x, y, _ = s.project(near)
                moves[name][0].append((x, y))
                moves[name][1].append((px - x, s.rgb.shape[0] - py - y))
    for s in shots:
        at, mv = moves[s.name]
        if at:
            # Solve for weights, so that the smooth move is exact at the pins, not an average of them.
            at, mv, sigma = np.array(at), np.array(mv), 0.09 * (s.box[2] - s.box[0])
            k = np.exp(-((at[:, None] - at[None]) ** 2).sum(-1) / (2 * sigma ** 2))
            weights = np.linalg.solve(k + 0.04 * np.eye(len(at)), mv)
            s.shift = (at, weights, sigma)
            left = np.linalg.norm(mv - k @ weights, axis=1).max()
            print(f"PINS {s.name}: moved by {np.linalg.norm(mv, axis=1).max():.1f} px at most, {left:.1f} px left")

    # Prepare each photo: low band, detail band, height, print.
    for s in shots:
        lum = s.rgb.max(-1)
        inside = s.mask & ~grow(~s.mask, 2)
        typical = np.median(lum[inside])
        near = blur(lum * inside, 24) / np.maximum(blur(inside, 24), 1e-3)
        s.print = inside & (lum < print_ratio * np.maximum(typical, near * 0.9))
        valid = inside & ~grow(s.print, 2)
        # Any drawing or colour that is not the plain material: blend it narrowly, or it shows double.
        chroma = (s.rgb - s.rgb.mean(-1, keepdims=True)) / np.maximum(lum, 1)[..., None]
        plain_c = np.median(chroma[valid], 0) if valid.any() else 0
        drawn = s.print | (inside & (np.linalg.norm(chroma - plain_c, axis=-1) > 0.13))
        s.drawn = np.clip(blur(drawn, 7) * 4, 0, 1)
        # Take the light out slowly: compare the plain material with its own average.
        light = blur(lum * valid, 18) / np.maximum(blur(valid, 18), 1e-3)
        light = np.where(blur(valid, 18) > 0.03, light, typical)
        s.gain = np.clip((np.median(light[valid]) if valid.any() else typical) / np.maximum(light, 1), 0.75, 1.3) ** flatten
        body = s.rgb * s.gain[..., None]
        body = _extend(body, inside)
        s.low_band = blur(body, 5)
        s.high_band = body - s.low_band
        s.height = photo_height(lum, valid, s.metres) * relief
        s.white = np.percentile(body.max(-1)[valid], 85) if valid.any() else 255
        # The last pixels before the outline are seen from the side: dark, stretched, mixed with background.
        edge = 0.014 * (s.box[2] - s.box[0])
        s.safe = smooth((blur(s.mask, edge) - 0.62) / 0.3) * blur(inside, 1.2)
        s.printed = blur(s.print, 0.7)
        # A photo of 600 pixels gives a stripe a soft edge. The grey of its edge pixels tells where the
        # edge is, so draw it again: one colour on each side, with a sharp line between them.
        core = ~grow(~s.print, 2)
        large = s.print & grow(core, 4)
        s.ink = blur(_extend(body, core), 12)
        s.paper = blur(_extend(body, inside & ~grow(s.print, 3)), 3)
        a, b = s.paper.max(-1), s.ink.max(-1)
        s.tone = np.clip((a - s.rgb.max(-1) * s.gain) / np.maximum(a - b, 20), -0.3, 1.3)
        s.edge = np.clip(blur(grow(large, 2) & ~(large & ~grow(~large, 2)), 0.8) * 1.3, 0, 1)
        s.edge = np.maximum(s.edge, 0.7 * blur(large & ~grow(~large, 1), 1)) * blur(inside, 1)
        for line in s.photo.hide:
            y, x = np.mgrid[0:s.rgb.shape[0], 0:s.rgb.shape[1]]
            line = np.array(line, float) * (1, -1) + (0, s.rgb.shape[0])
            inner = _inside(np.stack([x.ravel(), y.ravel()], 1), line).reshape(x.shape)
            s.safe = s.safe * (1 - blur(inner, 1.5))

    def look(points, normals):
        """Blend all photos at these points."""
        n = len(points)
        low, high = np.zeros((n, 3), "float32"), np.zeros((n, 3), "float32")
        height, printed = np.zeros(n, "float32"), np.zeros(n, "float32")
        wl, wh, cover = np.zeros(n, "float32"), np.zeros(n, "float32"), np.zeros(n, "float32")
        line, redraw = np.zeros((n, 3), "float32"), np.zeros(n, "float32")
        for s in shots:
            to_eye = s.eye - points
            to_eye /= np.linalg.norm(to_eye, axis=1)[:, None]
            face = (normals * to_eye).sum(1)
            x, y, depth = s.project(points)
            ok = smooth((face - 0.28) / 0.25) * s.seen(points, depth) * sample(s.safe, x, y)
            if s.photo.zone:
                ok = ok * s.photo.zone(points)
            k = np.flatnonzero(ok > 0.01)
            f, o = np.clip(face[k], 0, 1) * s.photo.weight, ok[k]
            narrow = o * f ** 22 + 1e-9
            d = np.clip(sample(s.drawn, x[k], y[k]), 0, 1)
            a, b = o * f ** 3 * (1 - d) + narrow * d, narrow
            cover[k] += o * f ** 3
            low[k] += sample(s.low_band, x[k], y[k]) * a[:, None] * s.level
            high[k] += sample(s.high_band, x[k], y[k], True) * b[:, None] * s.level
            height[k] += sample(s.height, x[k], y[k], True) * b
            e = np.clip(sample(s.edge, x[k], y[k]), 0, 1)
            t = smooth((sample(s.tone, x[k], y[k], True) - 0.36) / 0.28)
            line[k] += (sample(s.ink, x[k], y[k]) * t[:, None] + sample(s.paper, x[k], y[k]) * (1 - t)[:, None]) * (b * e)[:, None] * s.level
            redraw[k] += b * e
            printed[k] += (sample(s.printed, x[k], y[k]) * (1 - e) + t * e) * b
            wl[k] += a
            wh[k] += b
        c = low / np.maximum(wl, 1e-12)[:, None] + high / np.maximum(wh, 1e-9)[:, None]
        e = redraw / np.maximum(wh, 1e-9)
        c = c * (1 - e)[:, None] + line / np.maximum(redraw, 1e-9)[:, None] * e[:, None]
        return c, height / np.maximum(wh, 1e-9), printed / np.maximum(wh, 1e-9), smooth(cover / 0.06), np.minimum(cover, 1) ** 2, low / np.maximum(wl, 1e-12)[:, None]

    scene_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    cloud = _cloud(scene_objs, min(s.metres for s in shots))
    for s in shots:
        s.see(cloud)
        s.level = min(1.12, white / max(s.white, 1))
        s.level = 1.0 if s.white < 150 else s.level
    full_pos, full_nor = _double(pos), _double(nor)
    full_nor /= np.maximum(np.linalg.norm(full_nor, axis=-1, keepdims=True), 1e-6)
    mask = np.repeat(np.repeat(used, 2, 0), 2, 1)
    index = np.flatnonzero(mask.ravel())
    p, n = full_pos.reshape(-1, 3)[index], full_nor.reshape(-1, 3)[index]

    colour, height, printed, weight, front, soft_c = _chunks(look, p, n)
    for item in weave:
        if item.calm:
            k = item.calm * (1 - smooth(printed * 3)) * (item.where(p, n, colour) if item.where else 1)
            colour, height = colour * (1 - k[:, None]) + soft_c * k[:, None], height * (1 - k)
    lo, hi = bounds(objs)
    centre = np.array((lo + hi) / 2)
    for c in copies:
        flip = {"x": (-1, 1, 1), "y": (1, -1, 1), "turn": (-1, -1, 1)}[c]
        rest = np.flatnonzero(weight < 0.99)
        if not len(rest):
            break
        q = (p[rest] - centre * (1, 1, 0)) * flip + centre * (1, 1, 0)
        got = _chunks(look, q, n[rest] * flip)
        t = (1 - weight[rest]) * got[3]
        total = np.maximum(weight[rest] + t, 1e-6)
        for a, b in ((colour, got[0]), (height, got[1]), (printed, got[2])):
            u, v = weight[rest] / total, t / total
            a[rest] = a[rest] * (u[:, None] if a.ndim == 2 else u) + b * (v[:, None] if b.ndim == 2 else v)
        weight[rest] = np.minimum(weight[rest] + t, 1)
    # The rest: the average colour of the plain surface nearby, with no print.
    base = np.array(plain, float) if plain is not None else _nearby(p, colour, weight * (1 - np.clip(printed * 3, 0, 1)), (hi - lo).length)
    if wrap_u and plain is None:
        base = _along_rows(index, (h, w), colour, front * (1 - np.clip(printed * 3, 0, 1)), base)
        colour *= _lift_shade(index, (h, w), colour, printed, weight, front, base)[:, None]
    colour, printed, near = _close_gaps(index, (h, w), colour, printed, weight, w / 340, wrap_u)
    colour = colour * near[:, None] + base * (1 - near[:, None])
    height, printed = height * weight, printed * near
    if fill:
        c, k = fill(p, n)
        colour, height, printed = colour * (1 - k[:, None]) + c * k[:, None], height * (1 - k), printed * (1 - k)

    rough = np.full(len(p), roughness, "float32")
    rough += (print_roughness - roughness) * smooth(printed * 1.6 - 0.3)
    for item in weave:
        k = 1 - smooth(printed * 3)
        if item.where:
            k = k * item.where(p, n, colour)
        v = _chunks(lambda a, b: (weave_height(item.kind, item.pitch, a, b),), p, n)[0]
        height += (v - 0.6) * item.depth * k
        colour *= (1 - item.shade * (1 - v) * k)[:, None]     # less light gets into a hole
        rough += 0.06 * (0.5 - v) * k
    if carve:
        height = height + _chunks(lambda a, b: (np.asarray(carve(a, b), "float32"),), p, n)[0]
    shiny = np.zeros(len(p), "float32")
    if metal:
        top_c, low_c = colour.max(1), colour.min(1)
        if metal == "gold":     # warm and saturated
            warm = (top_c - low_c) / np.maximum(top_c, 1)
            # Gold is yellow. The glow round a bright reflection is pink: it has less green.
            yellow = smooth(((colour[:, 1] - colour[:, 2]) / np.maximum(colour[:, 0] - colour[:, 2], 1) - 0.34) / 0.12)
            shiny = smooth((warm - 0.07) / 0.09) * yellow * (colour[:, 0] >= colour[:, 2])
        elif metal == "silver":
            shiny = smooth((205 - top_c) / 40)
        else:
            shiny = metal(colour)
        shiny = (shiny * np.clip(weight * 4, 0, 1)).astype("float32")
        rough += (0.24 - rough) * shiny
        # The photo of a metal is its colour and what it reflected. Keep the colour bright.
        colour *= 1 + shiny[:, None] * (np.clip(200 / np.maximum(top_c, 40), 1, 1.7)[:, None] - 1)
        if metal == "gold":
            # A pale gold in the photo is gold that reflects a white room. The scene adds that again.
            tone = np.clip(colour.max(1) / 232, 0.4, 1.05)[:, None] * np.array([222, 180, 108], "float32")
            colour += (shiny * 0.65)[:, None] * (tone - colour)
            grey = colour.mean(1, keepdims=True)
            colour += ((1 - shiny) * smooth((top_c - 185) / 30) * (warm < 0.3) * 0.85)[:, None] * (grey - colour)
    # No surface has one shine everywhere: handling and mouldings change it slowly.
    rough += 0.035 * np.sin(p[:, 0] * 90 + 3 * np.sin(p[:, 2] * 70)) * np.sin(p[:, 1] * 80 + 2 * np.sin(p[:, 0] * 50))

    def full(a, empty):
        r = np.full((w * h,) + a.shape[1:], empty, "float32")
        r[index] = a
        return r.reshape((h, w) + a.shape[1:])
    r = Wrap()
    r.objs, r.out, r.size, r.wrap_u = list(objs), out, (w, h), wrap_u
    r.pos, r.nor, r.used = full_pos, full_nor, mask
    r.colour, r.height, r.printed = full(colour, 200), full(height, 0), full(printed, 0)
    r.rough = np.clip(full(rough, roughness), 0.05, 1)
    r.metal = full(shiny, 0)
    r.raised, r.shots = [], shots
    r.material = _material(os.path.basename(out))
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(r.material)
        o.data.polygons.foreach_set("material_index", [0] * len(o.data.polygons))
    print(f"WRAP {len(p)} texels, {100 * (weight > 0.5).mean():.0f} % from photos, print {100 * (printed > 0.5).mean():.0f} %, "
          f"relief {np.percentile(np.abs(height), 95) * 1000:.2f} mm")
    return r


def _see(self, points):
    """Depth picture of the whole scene: the nearest surface in each cell, one cell larger than it is,
    so that the print of a lace does not land on the tongue beside the lace."""
    x, y, depth = self.project(points, warp=False)
    self.cell = k = 0.5
    w, h = int(self.rgb.shape[1] * k) + 2, int(self.rgb.shape[0] * k) + 2
    i = np.clip((y * k).astype(int), 0, h - 1) * w + np.clip((x * k).astype(int), 0, w - 1)
    z = np.full(w * h, np.inf)
    np.minimum.at(z, i, depth)
    self.exact = z.reshape(h, w)
    z = np.pad(self.exact, 1, constant_values=np.inf)
    self.depth = np.min([z[1 + a:h + 1 + a, 1 + b:w + 1 + b] for a in (-1, 0, 1) for b in (-1, 0, 1)], axis=0)


def _cloud(objs, spacing):
    """Points that cover every face of objs."""
    out = []
    for o in objs:
        me = o.data
        me.calc_loop_triangles()
        t = np.empty(len(me.loop_triangles) * 3, int)
        me.loop_triangles.foreach_get("vertices", t)
        q = _world(o)[t].reshape(-1, 3, 3)
        n = np.ceil(np.linalg.norm(q - np.roll(q, 1, 1), axis=2).max(1) / spacing).astype(int).clip(1, 200)
        for m in np.unique(n):
            i, j = np.meshgrid(np.arange(m + 1), np.arange(m + 1))
            k = i + j <= m
            a, b = i[k] / m, j[k] / m
            f = q[n == m]
            out.append((f[:, None, 0] * (1 - a - b)[None, :, None] + f[:, None, 1] * a[None, :, None] + f[:, None, 2] * b[None, :, None]).reshape(-1, 3))
    return np.concatenate(out)


def _seen(self, points, depth):
    x, y, _ = self.project(points, warp=False)
    h, w = self.depth.shape
    i, j = np.clip((y * self.cell).astype(int), 0, h - 1), np.clip((x * self.cell).astype(int), 0, w - 1)
    strict = smooth(2 - (depth - self.depth[i, j]) / (0.012 * self.radius))
    # A narrow strip beside a nearer part: use this photo only if no other photo shows it.
    return np.maximum(strict, 0.12 * smooth(2 - (depth - self.exact[i, j]) / (0.03 * self.radius)))


_Shot.see, _Shot.seen = _see, _seen


def _chunks(f, p, n, size=400000):
    parts = [f(p[i:i + size], n[i:i + size]) for i in range(0, len(p), size)]
    return [np.concatenate(x) for x in zip(*parts)]


def _double(a):
    """Twice the size, linear. Island borders have a margin, so nothing leaks in."""
    h, w = a.shape[:2]
    y, x = np.meshgrid((np.arange(h * 2) - 0.5) / 2, (np.arange(w * 2) - 0.5) / 2, indexing="ij")
    return sample(a, x, y).astype("float32")


def _extend(rgb, inside):
    """Push product colour over the background, so that the edge of the photo is not white."""
    out, known = rgb.copy(), inside.copy()
    for s in (1.5, 3, 6, 12, 24, 48):
        k = blur(known, s)
        new = ~known & (k > 0.02)
        out[new] = (blur(out * known[..., None], s) / np.maximum(k, 1e-3)[..., None])[new]
        known |= new
    return out


def _close_gaps(index, shape, colour, printed, weight, reach, wrap_u):
    """A groove that no photo shows takes the colour and the print of the texels beside it."""
    h, w = shape
    c, k = np.zeros((h * w, 4), "float32"), np.zeros(h * w, "float32")
    c[index] = np.c_[colour, printed] * weight[:, None]
    k[index] = weight
    c, k = c.reshape(h, w, 4), k.reshape(h, w)
    out, got = c.copy(), k.copy()
    for s in (reach / 6, reach / 3, reach / 1.5):
        a, b = blur(c, s, (False, wrap_u)), blur(k, s, (False, wrap_u))
        t = smooth(b / 0.25) * (1 - got)
        out += a / np.maximum(b, 1e-4)[..., None] * t[..., None]
        got += t
    out = (out / np.maximum(got, 1e-6)[..., None]).reshape(-1, 4)[index]
    return out[:, :3], out[:, 3], got.ravel()[index]


def _along_rows(index, shape, colour, weight, base):
    """On a shoe or a round product, one row of the texture goes around the product at one height.
    So a side that no photo shows gets the plain colour of its own row: sole stays sole."""
    h, w = shape
    c, k = np.zeros((h * w, 3), "float32"), np.zeros(h * w, "float32")
    c[index], k[index] = colour * weight[:, None], weight
    c, k = c.reshape(h, w, 3), k.reshape(h, w)
    out, got = np.zeros_like(c), np.zeros_like(k)
    for s in (w / 24, w / 12, w / 6):
        a, b = blur(c, s, (False, True), (1,)), blur(k, s, (False, True), (1,))
        t = smooth(b / 0.12) * (1 - got)
        out += a / np.maximum(b, 1e-4)[..., None] * t[..., None]
        got += t
    out = blur(out, h / 250, axes=(0,)).reshape(-1, 3)[index]
    got = blur(got, h / 250, axes=(0,)).ravel()[index][:, None]
    return out / np.maximum(got, 1e-6) * np.minimum(got, 1) + base * (1 - np.minimum(got, 1))


def _lift_shade(index, shape, colour, printed, weight, front, base):
    """A photo gets darker where the surface turns away from the camera. The model has its own light,
    so bring those parts up to the colour that the same row has where the camera saw it well."""
    h, w = shape
    c, k = np.zeros(h * w, "float32"), np.zeros(h * w, "float32")
    k[index] = weight * (1 - np.clip(printed * 3, 0, 1))
    c[index] = colour.max(1)
    c, k = c.reshape(h, w), k.reshape(h, w)
    size = w / 110
    low, total = blur(c * k, size, (False, True)), blur(k, size, (False, True))
    low = (low / np.maximum(total, 1e-4)).ravel()[index]
    gain = np.clip(base.max(1) / np.maximum(low, 1), 1, 1.6)
    return 1 + (gain - 1) * (1 - smooth(front / 0.10)) * smooth(total.ravel()[index] / 0.2)


def _nearby(p, colour, weight, size):
    """Colour of the visible surface around each point, from cells of growing size."""
    low, every = p.min(0), max(len(p) // 1000000, 1)
    q, c, w = p[::every], colour[::every], weight[::every].astype(float) * every
    levels = []
    for cell in (size / 24, size / 12, size / 6, size / 3, size):
        n = int(math.ceil(size / cell)) + 4
        i = np.floor((q - low) / cell).astype(int) + 1
        k = (i[:, 0] * n + i[:, 1]) * n + i[:, 2]
        levels.append((cell, n, np.stack([np.bincount(k, w, n ** 3)] + [np.bincount(k, w * c[:, j], n ** 3) for j in range(3)], 1)))

    def look(q, _):
        out, got = np.zeros((len(q), 3), "float32"), np.zeros(len(q), "float32")
        for cell, n, sums in levels:
            f = (q - low) / cell - 0.5
            i0 = np.floor(f).astype(int)
            f, total = f - i0, 0
            for d in np.ndindex(2, 2, 2):
                j = i0 + np.array(d) + 1
                total = total + sums[(j[:, 0] * n + j[:, 1]) * n + j[:, 2]] * np.prod(np.where(d, f, 1 - f), axis=1)[:, None]
            ok = smooth(total[:, 0] / 40) * (1 - got)
            out += total[:, 1:] / np.maximum(total[:, :1], 1e-9) * ok[:, None]
            got += ok
        return (out / np.maximum(got, 1e-6)[:, None],)
    return _chunks(look, p, p)[0]


def _unwrap(objs, margin=0.004):
    for o in objs:
        thread = o.data.uv_layers.get("Fabric")      # cord() made it: it must stay, as the second map
        if thread:
            keep = np.empty(len(o.data.loops) * 2, "float32")
            thread.data.foreach_get("uv", keep)
        while o.data.uv_layers:
            o.data.uv_layers.remove(o.data.uv_layers[0])
        o.data.uv_layers.new(name="UVMap")
        if thread:
            o.data.uv_layers.new(name="Fabric", do_init=False).data.foreach_set("uv", keep)
        o.data.uv_layers.active_index = 0
        o.data.uv_layers["UVMap"].active_render = True
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")


# ---------- raised print

def raise_print(wrap, height=0.0007, bevel=0.0008, min_area=0.00004, where=None, grid=1536, spacing=0.003, ink=None):
    """Give printed stripes and logos real thickness: a thin part with a rounded edge on top of the
    surface. It needs one continuous UV layout (keep_uv=True). Small print stays flat.

    height, bevel: metres. min_area: square metres; a smaller print is not raised. where: optional
    function points -> 0..1. Returns the new object, or None.
    ink: a flat_material() for the print. Use it for a print of one colour: a photo leaves its own light,
        blur and rough pixels on the print. Then the photo gives only the outline, and the light of the
        viewer makes the shine."""
    gw, gh = grid, max(int(grid * wrap.size[1] / wrap.size[0]), 64)
    y, x = np.meshgrid((np.arange(gh) + 0.5) / gh * wrap.size[1] - 0.5, (np.arange(gw) + 0.5) / gw * wrap.size[0] - 0.5, indexing="ij")
    m = sample(blur(wrap.printed, wrap.size[0] / gw * 0.8, (False, wrap.wrap_u)), x, y)
    pos = sample(wrap.pos, x, y)
    if where:
        m = m * where(pos.reshape(-1, 3)).reshape(m.shape)
    m[0] = m[-1] = 0
    m[:, 0] = m[:, -1] = 0
    lu, lv, _ = _steps(pos, wrap.wrap_u)
    verts, faces, uvs, metres, flat_top, done = [], [], [], [], [], 0
    cover = np.zeros((gh, gw), bool)
    loops, lines = [], []
    for loop in _contours(m, 0.5):
        q = np.array(loop)                              # (column, row) in grid cells
        i, j = np.clip(q[:, 1].astype(int), 0, gh - 1), np.clip(q[:, 0].astype(int), 0, gw - 1)
        unit = np.array([np.median(lu[i, j]), np.median(lv[i, j])])
        flat = q * unit
        area = 0.5 * abs(np.sum(flat[:, 0] * np.roll(flat[:, 1], -1) - flat[:, 1] * np.roll(flat[:, 0], -1)))
        if area >= min_area:
            loops.append(q)
            lines.append((_even(flat, 0.0009), unit))
    if ink and loops:
        x, y = np.meshgrid((np.arange(gw) + 0.5) / gw * wrap.size[0] - 0.5, (np.arange(gh) + 0.5) / gh * wrap.size[1] - 0.5)
        lines = _photo_outlines(wrap.shots, loops, pos, sample(wrap.nor, x, y), (lu, lv), 0.0009)
    for line, (mu, mv) in lines:
        count = len(line)
        if ink:
            _fill_outline(cover, line / (mu, mv))
        lo, hi = line.min(0), line.max(0)
        gx, gy = np.meshgrid(np.arange(lo[0], hi[0], spacing), np.arange(lo[1], hi[1], spacing))
        inner = np.stack([gx.ravel(), gy.ravel()], 1)
        rings = [line]
        t = np.roll(line, -1, 0) - np.roll(line, 1, 0)
        t /= np.linalg.norm(t, axis=1)[:, None] + 1e-12
        side = np.stack([-t[:, 1], t[:, 0]], 1)
        if np.sum(line[:, 0] * np.roll(line[:, 1], -1) - line[:, 1] * np.roll(line[:, 0], -1)) < 0:
            side = -side
        for k in (0.35, 1.0, 1.7):
            ring = line + side * bevel * k
            rings.append(ring[_inside(ring, line) & (_distance(ring, line) > bevel * k * 0.8)])
        inner = inner[_inside(inner, line)]
        inner = inner[_distance(inner, line) > bevel * 2.4]
        pts = np.vstack(rings + [inner])
        got = geometry.delaunay_2d_cdt([Vector(p) for p in pts], [(k, (k + 1) % count) for k in range(count)], [], 0, 1e-7)
        pts = np.array([tuple(v) for v in got[0]])
        tri = np.array([f for f in got[2] if len(f) == 3])
        tri = tri[_inside(pts[tri].mean(1), line)]
        d = _distance(pts, line)
        rise = height * np.sqrt(np.clip(1 - (1 - np.clip(d / bevel, 0, 1)) ** 2, 0, 1)) - 0.00008 * (d < 1e-6)
        cx, cy = pts[:, 0] / mu, pts[:, 1] / mv
        world = sample(pos, cx, cy)
        nn = sample(wrap.nor, (cx + 0.5) / gw * wrap.size[0] - 0.5, (cy + 0.5) / gh * wrap.size[1] - 0.5)
        nn /= np.linalg.norm(nn, axis=1)[:, None]
        world = world + nn * rise[:, None]
        # Keep the outside of each triangle outside.
        a, b, c = world[tri[:, 0]], world[tri[:, 1]], world[tri[:, 2]]
        wrong = (np.cross(b - a, c - a) * nn[tri[:, 0]]).sum(1) < 0
        tri[wrong] = tri[wrong][:, ::-1]
        faces += (tri + len(verts)).tolist()
        verts += world.tolist()
        uvs += np.stack([(cx + 0.5) / gw, (cy + 0.5) / gh], 1).tolist()
        metres += pts.tolist()
        flat_top += np.where((d > bevel * 0.95)[:, None], nn, 0).tolist()
        done += 1
    if not done:
        print("RAISED nothing: no print is large enough")
        return None
    me = bpy.data.meshes.new("raised_print")
    me.from_pydata(verts, [], faces)
    me.materials.append(ink or wrap.material)
    layer = me.uv_layers.new(name="UVMap")
    loops = np.empty(len(me.loops), int)
    me.loops.foreach_get("vertex_index", loops)
    layer.data.foreach_set("uv", np.array(uvs)[loops].ravel())
    if ink:
        me.uv_layers.new(name="Fabric", do_init=False).data.foreach_set("uv", np.array(metres)[loops].ravel())
        me.uv_layers.active_index = 0
        _clear_round(wrap, cover, ink)
    me.shade_smooth()
    # The top has the normals of the surface below. The bevel does not change the shading of the top.
    normal, flat_top = np.empty(len(me.vertices) * 3), np.array(flat_top)
    me.vertex_normals.foreach_get("vector", normal)
    normal = normal.reshape(-1, 3)
    me.normals_split_custom_set_from_vertices(np.where(np.abs(flat_top).sum(1)[:, None] > 0, flat_top, normal))
    o = bpy.data.objects.new("raised_print", me)
    bpy.context.scene.collection.objects.link(o)
    wrap.raised.append(o)
    print(f"RAISED {done} prints by {height * 1000:.1f} mm, {len(faces)} triangles")
    return o


def _photo_outlines(shots, loops, pos, nor, metres, step):
    """Trace each print where its edge is sharp: in the photo that sees it best. A side that is straight in
    the photo is a curve on the unwrapped surface, so make it straight in the photo, then put it on the
    surface. One print that a fold cuts in two is one piece again.
    loops: rough outlines on the grid of pos, in cells. metres: size of a cell along each axis, as two grids.
    Returns a list of (outline in metres, size of one cell in metres)."""
    out, done = [], set()
    h, w = pos.shape[:2]
    flat_pos, flat_nor = pos.reshape(-1, 3), nor.reshape(-1, 3)
    views = {}

    def view(s):         # where each cell of the surface is in this photo, if the photo sees it
        if s.name not in views:
            to_eye = s.eye - flat_pos
            face = (flat_nor * to_eye).sum(1) / np.maximum(np.linalg.norm(to_eye, axis=1) * np.linalg.norm(flat_nor, axis=1), 1e-9)
            x, y, depth = s.project(flat_pos)
            k = np.flatnonzero((face > 0.2) & (np.abs(flat_nor).sum(1) > 0.1))
            k = k[s.seen(flat_pos[k], depth[k]) > 0.5]
            edges = [np.array(e) - 1 for e in _contours(np.pad(s.printed, 1), 0.5)]       # closed, also at the edge of the photo
            views[s.name] = k, np.stack([x[k], y[k]], 1), face[k], edges
        return views[s.name]
    for cell in loops:
        i, j = np.clip(cell[:, 1].astype(int), 0, h - 1), np.clip(cell[:, 0].astype(int), 0, w - 1)
        unit = np.array([np.median(metres[0][i, j]), np.median(metres[1][i, j])])
        p, n = sample(pos, *cell.T), sample(nor, *cell.T)
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]
        best, shot = 0.35, None
        for s in shots:
            to_eye = s.eye - p
            x, y, _ = s.project(p)
            score = np.mean(np.clip((n * to_eye).sum(1) / np.linalg.norm(to_eye, axis=1), 0, 1) * (sample(s.printed, x, y) > 0.02)) * s.photo.weight
            if s.photo.zone:
                score *= np.mean(s.photo.zone(p))
            if score > best:
                best, shot = score, s
        edge = None
        if shot:
            q = np.stack(shot.project(p)[:2], 1)
            cells, at_px, face, edges = view(shot)
            near = [np.mean(np.linalg.norm(q[:, None] - e[None, ::2], axis=2).min(1) * shot.metres < 0.004) for e in edges]
            if near and max(near) > 0.5:
                name = (shot.name, int(np.argmax(near)))
                if name in done:
                    continue
                done.add(name)
                edge = edges[name[1]]
        if edge is None:
            line = cell * unit
            out.append((_clean_outline(_even(line, step), step), unit))
            continue
        clean = _clean_outline(_even(edge * shot.metres, step), step) / shot.metres
        # On the surface: start at the nearest cell that the photo sees, then a few Newton steps.
        lo, hi = clean.min(0) - 12, clean.max(0) + 12
        k = np.flatnonzero(((at_px > lo) & (at_px < hi)).all(1))
        start = np.array([np.argmin(((at_px[k] - c) ** 2).sum(1)) for c in clean])
        begin = np.stack([cells[k[start]] % w, cells[k[start]] // w], 1).astype(float)
        at = begin.copy()

        def see(c):
            return np.stack(shot.project(sample(pos, *c.T))[:2], 1)
        for _ in range(8):
            miss = clean - see(at)
            a, b = see(at + (0.5, 0)) - see(at - (0.5, 0)), see(at + (0, 0.5)) - see(at - (0, 0.5))
            det = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
            thin = np.abs(det) < 0.1 * np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1) + 1e-9
            move = np.stack([miss[:, 0] * b[:, 1] - miss[:, 1] * b[:, 0], a[:, 0] * miss[:, 1] - a[:, 1] * miss[:, 0]], 1) / np.where(thin, 1, det)[:, None]
            move[thin] = 0
            at += move * np.minimum(1, 0.001 / np.maximum(np.linalg.norm(move * unit, axis=1), 1e-9))[:, None]
        left = np.linalg.norm(clean - see(at), axis=1) * shot.metres
        lost = (left > 0.0005) | (np.linalg.norm((at - begin) * unit, axis=1) > 0.0025)
        at[lost] = begin[lost]               # the photo sees no surface there: the nearest place that it sees
        off = np.linalg.norm(clean - see(at), axis=1) * shot.metres * 1000
        print(f"PRINT from {shot.name}: {np.median(off):.1f} mm from the photo, {off.max():.1f} mm at most")
        line = at * unit
        line = _even(line, step)
        for _ in range(2):
            line = line / 2 + (np.roll(line, 1, 0) + np.roll(line, -1, 0)) / 4
        out.append((line, unit))
    return out


def _even(line, step):
    """The same closed outline with points at equal steps, lightly smoothed."""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.vstack([line, line[:1]]), axis=0), axis=1))]
    t = np.linspace(0, s[-1], max(int(s[-1] / step), 12), endpoint=False)
    line = np.stack([np.interp(t, s, np.r_[line[:, c], line[0, c]]) for c in (0, 1)], 1)
    for _ in range(2):
        line = line / 2 + (np.roll(line, 1, 0) + np.roll(line, -1, 0)) / 4
    return line


def _clean_outline(line, step):
    """Trace a closed outline again as a few simple curves with sharp corners between them. A photo makes
    corners round, edges rough, and small steps where two photos meet. step: distance of the points, metres."""
    mm = max(int(round(0.001 / step)), 1)
    line = np.asarray(line, float)
    # A spur: the outline goes away and comes back to almost the same place.
    n, k = len(line), 0
    while k < n:
        for far in range(min(22 * mm, n // 4), 3 * mm, -1):
            p, q = line[k % n], line[(k + far) % n]
            if np.hypot(*(p - q)) < 0.45 * far * step:
                part = line[np.arange(k, k + far + 1) % n]
                off = np.abs((part[:, 0] - p[0]) * (q[1] - p[1]) - (part[:, 1] - p[1]) * (q[0] - p[0])) / (np.hypot(*(q - p)) + 1e-12)
                ends = line[np.array([k - 5 * mm, k, k + far, k + far + 5 * mm]) % n]
                if off.max() < 0.007 and np.dot(ends[1] - ends[0], ends[3] - ends[2]) > 0.3 * (5 * mm * step) ** 2:
                    line[np.arange(k, k + far + 1) % n] = p + (q - p) * np.linspace(0, 1, far + 1)[:, None]
                    break
        k += 1
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.vstack([line, line[:1]]), axis=0), axis=1))]
    n = max(int(s[-1] / step), 12)
    line = np.stack([np.interp(np.arange(n) * s[-1] / n, s, np.r_[line[:, c], line[0, c]]) for c in (0, 1)], 1)
    # Corners: where the direction before and the direction after are different.
    at = lambda k: np.roll(line, -k, 0)
    corners, way = [], 0

    def bend(arm):
        into, out = at(-1 * mm) - at(-arm * mm), at(arm * mm) - at(1 * mm)
        return np.arctan2(into[:, 0] * out[:, 1] - into[:, 1] * out[:, 0], (into * out).sum(1))
    # A sharp corner first. Then a corner that the photo made round: look from farther away. On a circle
    # half the distance gives half the turn, and that is not a corner.
    close = np.max([np.roll(np.abs(bend(7)), k) for k in range(-4 * mm, 4 * mm + 1)], 0)
    for arm, least in ((7, 0.4), (16, 0.45)):
        turn = bend(arm)
        turn = turn * (close > 0.62 * np.abs(turn))
        near = np.max([np.roll(np.abs(turn), k) for k in range(-arm * mm, arm * mm + 1)], 0)
        for i in np.flatnonzero((np.abs(turn) > least) & (np.abs(turn) >= near)):
            if all(min((i - c) % n, (c - i) % n) > (5 if arm == 7 else 13) * mm for c in corners):
                corners.append(int(i))
        way = bend(7)
    corners.sort()
    # Two corners near each other, one to the left and one to the right: a step between two photos.
    step_ = [i for i, c in enumerate(corners) for d in [corners[(i + 1) % len(corners)]]
             if (d - c) % n < 11 * mm and way[c] * way[d] < 0]
    drop = {k % len(corners) for i in step_ for k in (i, i + 1)}
    corners = [c for i, c in enumerate(corners) if i not in drop]
    if len(corners) < 2:
        i = int(np.argmax(((line - line.mean(0)) ** 2).sum(1)))
        corners = sorted([i, (i + n // 2) % n])
    sides = []
    for c, d in zip(corners, corners[1:] + [corners[0] + n]):
        q = line[np.arange(c, d + 1) % n]
        m = len(q) - 1
        cut = min(int(2.5 * mm), m // 5)
        t = np.linspace(-1, 1, m + 1)
        more = 5 * mm * 2 / m                # a little longer than the side, to meet its neighbour
        wide = np.linspace(-1 - more, 1 + more, m + 1 + 10 * mm)
        for degree in ((1, 2, 3) if m < 30 * mm else (2, 3, 4, 5)):
            fit = [np.polynomial.chebyshev.chebfit(t[cut:m + 1 - cut], q[cut:m + 1 - cut, a], degree) for a in (0, 1)]
            miss = np.stack([np.polynomial.chebyshev.chebval(t[cut:m + 1 - cut], f) for f in fit], 1) - q[cut:m + 1 - cut]
            if np.sqrt((miss ** 2).sum(1).mean()) < 0.0005:
                break
        # Straight on after the last point: a polynomial is wild there.
        curve = np.stack([np.polynomial.chebyshev.chebval(np.clip(wide, -1, 1), f) for f in fit], 1)
        curve = curve[5 * mm: -5 * mm]
        k = max(cut, 2)
        a, b = curve[k] - curve[2 * k], curve[-1 - k] - curve[-1 - 2 * k]
        a, b = a / np.hypot(*a), b / np.hypot(*b)
        tail = np.arange(1, k + 5 * mm + 1)[:, None] * step
        sides.append(np.vstack([(curve[k] + a * tail)[::-1], curve[k:len(curve) - k], curve[-1 - k] + b * tail]))
    begin, end = [0] * len(sides), [len(q) for q in sides]
    points = []
    for i in range(len(sides)):
        a, b = sides[i - 1], sides[i]
        ka, kb = max(len(a) - 14 * mm, len(a) // 2), min(14 * mm, len(b) // 2)
        gap = np.linalg.norm(a[ka:, None] - b[None, :kb], axis=2)
        u, v = np.unravel_index(np.argmin(gap), gap.shape)
        meet = (a[ka + u] + b[v]) / 2
        if gap[u, v] < 1.5 * step and np.hypot(*(meet - line[corners[i]])) < 0.0035:
            end[i - 1], begin[i] = ka + u, v + 1
            points.append(meet)
        else:                                # the sides do not meet: use the corner of the photo
            meet = line[corners[i]]
            end[i - 1] = ka + int(np.argmin(np.linalg.norm(a[ka:] - meet, axis=1)))
            begin[i] = int(np.argmin(np.linalg.norm(b[:kb] - meet, axis=1))) + 1
            points.append(meet)
    out = np.vstack([np.vstack([p[None], q[a:b]]) for p, q, a, b in zip(points, sides, begin, end)])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.vstack([out, out[:1]]), axis=0), axis=1))]
    out = np.stack([np.interp(np.arange(n) * s[-1] / n, s, np.r_[out[:, c], out[0, c]]) for c in (0, 1)], 1)
    return out / 2 + (np.roll(out, 1, 0) + np.roll(out, -1, 0)) / 4


def _fill_outline(mask, line):
    """Set the cells of mask inside a closed outline of (column, row) points."""
    a, b = line, np.roll(line, -1, 0)
    for row in range(max(int(line[:, 1].min()), 0), min(int(line[:, 1].max()) + 2, mask.shape[0])):
        k = (a[:, 1] > row) != (b[:, 1] > row)
        x = np.sort(a[k, 0] + (row - a[k, 1]) * (b[k, 0] - a[k, 0]) / (b[k, 1] - a[k, 1]))
        for u, v in zip(x[::2], x[1::2]):
            mask[row, max(int(np.ceil(u)), 0): int(np.floor(v)) + 1] = True


def _clear_round(wrap, cover, ink):
    """The raised print covers the photo of the print. Put plain fabric where that photo looks out."""
    w, h = wrap.size
    y, x = np.meshgrid((np.arange(h) + 0.5) / h * cover.shape[0] - 0.5, (np.arange(w) + 0.5) / w * cover.shape[1] - 0.5, indexing="ij")
    near = sample(blur(cover, 5), x, y)    # 0 far, 0.5 on the outline, 1 inside
    r = w / 1536
    spoiled = (blur(wrap.printed, 2.0 * r) > 0.02) & (near > 0.002)
    good = (~spoiled & (wrap.printed < 0.05)).astype("float32")
    colour, weight = wrap.colour * good[..., None], good
    a, b = blur(colour, 9 * r), blur(weight, 9 * r)
    a2, b2 = blur(colour, 30 * r), blur(weight, 30 * r)
    fill = (a + a2 * 0.02) / np.maximum(b + b2 * 0.02, 1e-6)[..., None]
    k = blur(spoiled, 1.2 * r)[..., None]
    wrap.colour = wrap.colour * (1 - k) + fill * k
    wrap.height = wrap.height * (1 - k[..., 0])
    wrap.printed = wrap.printed * (1 - k[..., 0])


def _contours(m, level):
    """Closed outlines of m > level (marching squares). Points are (column, row)."""
    b = m > level
    code = b[:-1, :-1] * 1 + b[:-1, 1:] * 2 + b[1:, 1:] * 4 + b[1:, :-1] * 8
    table = {1: [(3, 0)], 2: [(0, 1)], 3: [(3, 1)], 4: [(1, 2)], 5: [(3, 2), (1, 0)], 6: [(0, 2)], 7: [(3, 2)], 8: [(2, 3)],
             9: [(2, 0)], 10: [(0, 3), (2, 1)], 11: [(2, 1)], 12: [(1, 3)], 13: [(1, 0)], 14: [(0, 3)]}
    follow = {}

    def key(r, c, e):     # each grid edge has one name, shared by its two cells
        return ((r, c, 0), (r, c + 1, 1), (r + 1, c, 0), (r, c, 1))[e]
    for r, c in zip(*np.nonzero((code > 0) & (code < 15))):
        for a, z in table[int(code[r, c])]:
            follow[key(r, c, a)] = key(r, c, z)

    def point(k):
        r, c, upright = k
        a, z = (m[r, c], m[r + 1, c]) if upright else (m[r, c], m[r, c + 1])
        t = float((level - a) / (z - a)) if z != a else 0.5
        return (c, r + t) if upright else (c + t, r)
    while follow:
        start, k = next(iter(follow.items()))
        loop = [start]
        del follow[start]
        while k != start and k in follow:
            loop.append(k)
            k = follow.pop(k)
        if len(loop) > 8:
            yield [point(k) for k in loop]


def _inside(p, line):
    a, b = line, np.roll(line, -1, 0)
    out = np.zeros(len(p), bool)
    for i in range(0, len(p), 4000):
        q = p[i:i + 4000]
        cross = (a[None, :, 1] > q[:, None, 1]) != (b[None, :, 1] > q[:, None, 1])
        dy = b[:, 1] - a[:, 1]
        x = a[None, :, 0] + (q[:, None, 1] - a[None, :, 1]) * ((b[:, 0] - a[:, 0]) / np.where(dy == 0, 1e-12, dy))[None]
        out[i:i + 4000] = (cross & (q[:, None, 0] < x)).sum(1) % 2 == 1
    return out


def _distance(p, line):
    a, d = line, np.roll(line, -1, 0) - line
    size = np.maximum((d ** 2).sum(1), 1e-18)
    out = np.empty(len(p))
    for i in range(0, len(p), 3000):
        q = p[i:i + 3000, None] - a[None]
        t = np.clip((q * d[None]).sum(-1) / size, 0, 1)
        out[i:i + 3000] = np.sqrt(((q - t[..., None] * d[None]) ** 2).sum(-1).min(1))
    return out


# ---------- soft shadows, and the files

def _material(name):
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    return m


def _occlusion_group():
    """The node group in which the glTF exporter looks for the occlusion map."""
    name = "glTF Material Output"
    g = bpy.data.node_groups.get(name)
    if not g:
        g = bpy.data.node_groups.new(name, "ShaderNodeTree")
        g.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
        g.nodes.new("NodeGroupInput")
    return g


def fabric(material, out, kind="braid", pitch=0.0008, depth=0.00012, repeat=4, shade=0.16, unit=1.0, size=512):
    """Put a small fabric picture that repeats on a material. It uses the second UV map, "Fabric", so the
    threads follow the lace or the strap, and they stay sharp from near. Call it before add_depth().

    kind: braid (laces, cords), rib (rubber, film: the lines go along the first axis of the map), canvas
    or knit. pitch: one thread in metres. repeat: threads in the picture. unit: metres for one unit of the UV map, for a model that changes size after cord()."""
    y, x = (np.mgrid[0:size, 0:size] + 0.5) / size * repeat
    if kind == "braid":                      # threads at an angle, over two and under two
        a, b = x + y, x - y
        k = (np.floor(a) + 0 * b) + np.floor(b)
        u, v = np.sin(np.pi * (a % 1)), np.sin(np.pi * (b % 1))
        h = np.where(k % 2 > 0.5, v ** 0.7 * (0.62 + 0.38 * u), u ** 0.7 * (0.62 + 0.38 * v))
    elif kind == "rib":
        h = np.abs(np.sin(np.pi * y)) ** 0.6
    elif kind == "canvas":
        u, v = np.abs(np.sin(np.pi * x)), np.abs(np.sin(np.pi * y))
        h = np.where((np.floor(x) + np.floor(y)) % 2 > 0.5, v * (0.55 + 0.45 * u), u * (0.55 + 0.45 * v))
    else:
        q = x % 1 - 0.5
        w = (y + np.abs(q) * 0.9) % 1 - 0.5
        h = np.clip(1 - (w * 2) ** 2, 0, 1) * np.clip(np.sin(np.pi * np.abs(q) * 2) * 1.6, 0, 1)
    step = pitch * repeat / size
    z = h * depth
    n = np.stack([-(np.roll(z, -1, 1) - np.roll(z, 1, 1)) / 2 / step, -(np.roll(z, -1, 0) - np.roll(z, 1, 0)) / 2 / step, np.ones_like(z)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    normal = write_image(material.name + "_fabric", (n * 0.5 + 0.5) * 255, f"{out}_{material.name}_fabric_normal.png", True)
    nt, b = material.node_tree, _bsdf(material)
    base = np.array(b.inputs["Base Color"].default_value[:3])
    srgb = np.where(base <= 0.0031308, base * 12.92, 1.055 * np.maximum(base, 1e-9) ** (1 / 2.4) - 0.055) * 255
    colour = write_image(material.name + "_colour", srgb * (1 - shade * (1 - h[..., None])), f"{out}_{material.name}_fabric_color.jpg")
    uv, place = nt.nodes.new("ShaderNodeUVMap"), nt.nodes.new("ShaderNodeMapping")
    uv.uv_map = "Fabric"
    place.inputs["Scale"].default_value = (unit / pitch / repeat,) * 3
    nt.links.new(uv.outputs[0], place.inputs[0])
    for im, slot in ((normal, "Normal"), (colour, "Base Color")):
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = im
        nt.links.new(place.outputs[0], t.inputs[0])
        if slot == "Normal":
            q = nt.nodes.new("ShaderNodeNormalMap")
            q.uv_map = "Fabric"
            nt.links.new(t.outputs[0], q.inputs["Color"])
            t = q
        nt.links.new(t.outputs[0], b.inputs[slot])
    return material


def _wire(m, colour=None, normal=None, orm=None, metal=True):
    nt, b = m.node_tree, _bsdf(m)

    def tex(im):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = im
        return n
    if colour:
        nt.links.new(tex(colour).outputs[0], b.inputs["Base Color"])
    if normal:
        n = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(tex(normal).outputs[0], n.inputs["Color"])
        nt.links.new(n.outputs[0], b.inputs["Normal"])
    if orm:
        s = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(tex(orm).outputs[0], s.inputs[0])
        g = nt.nodes.new("ShaderNodeGroup")
        g.node_tree = _occlusion_group()
        nt.links.new(s.outputs[0], g.inputs["Occlusion"])
        nt.links.new(s.outputs[1], b.inputs["Roughness"])
        if metal:
            nt.links.new(s.outputs[2], b.inputs["Metallic"])


def _shadow(objs, w, h, reach, samples):
    """How much open space each texel sees, 0 to 1."""
    scene = bpy.context.scene
    if not scene.world:
        scene.world = bpy.data.worlds.new("world")
    scene.world.light_settings.distance = reach
    im = bpy.data.images.new("_ao", w, h, float_buffer=True)
    im.colorspace_settings.name = "Non-Color"
    mat = _material("_shadow")
    with _joined(objs) as mesh:
        mesh.data.materials.append(mat)
        _bake([mesh], {mat: im}, "AO", samples, margin=8)
    a = np.empty(w * h * 4, "float32")
    im.pixels.foreach_get(a)
    bpy.data.images.remove(im)
    bpy.data.materials.remove(mat)
    return a.reshape(h, w, 4)[..., 0].copy()


def bounce(ao, albedo):
    """Light goes from one side of a crease to the other, so a crease in a white material is grey and a
    crease in a black material is black. ao: the baked value. albedo: linear, 0 to 1. The formula is
    from Jimenez and others, "Practical Realtime Strategies for Accurate Indirect Occlusion", 2016."""
    a, b, c = 2.0404 * albedo - 0.3324, 0.6417 - 4.7951 * albedo, 2.7552 * albedo + 0.6903
    return np.clip(np.maximum(np.maximum(ao, ((ao * a + b) * ao + c) * ao), 0.22 * albedo ** 2), 0, 1)


def add_depth(wraps=(), parts=(), reach=None, samples=48, weave=None, size=2048, out=None):
    """Bake the soft shadows of the creases into the occlusion map, and write all textures. Call it
    last, after fit_to_size(). A viewer uses the map for the light that comes from all sides, so the
    colour of the product does not change.

    wraps: what wrap_photos() returned, or a list of them.
    parts: every other object: laces, lining, straps, clips. They keep their flat_material() and
        get one shared texture for shadow, roughness and fabric.
    reach: how far a shadow reaches, in metres. The default is 8 % of the largest dimension.
    weave: dict of object name -> Weave for the parts, for example {"lace": Weave("canvas", 0.001, 0.0001)}.
        The first name that the object name starts with is used."""
    lo, hi = bounds()
    reach = reach or 0.08 * max(hi - lo)
    wraps = [wraps] if isinstance(wraps, Wrap) else list(wraps)
    for wrap in wraps:
        w, h = wrap.size
        for o in wrap.raised:
            o.hide_render = True
        ao = _shadow(wrap.objs, w // 2, h // 2, reach, samples)
        for o in wrap.raised:
            o.hide_render = False
        ao = _double(blur(ao, 1.2, (False, wrap.wrap_u)))
        ao = np.clip(ao / max(np.percentile(ao[wrap.used], 95), 0.3), 0, 1)
        # A deep place in the relief also gets less light.
        ao *= np.clip(1 + (wrap.height - blur(wrap.height, 6)) / 0.0006, 0.72, 1)
        ao = bounce(ao, (np.clip(wrap.colour.mean(-1) / 255, 0, 1) ** 2.2).astype("float32"))
        height = wrap.height * (1 - smooth(wrap.printed * 3))
        _wire(wrap.material, write_image("color", wrap.colour, wrap.out + "_color.jpg"),
              write_image("normal", normal_map(height, wrap.pos, wrap.wrap_u, wrap.used), wrap.out + "_normal.png", True),
              write_image("orm", np.dstack([ao, wrap.rough, wrap.metal]) * 255, wrap.out + "_orm.jpg", True))
        print(f"DEPTH {os.path.basename(wrap.out)}: darkest crease {np.percentile(ao[wrap.used], 1):.2f}, typical {np.median(ao[wrap.used]):.2f}")
    parts = [o for o in parts if o]
    if not parts:
        return
    # One atlas for all the parts. Each material keeps its own colour.
    _unwrap(parts, 0.006)
    mats = {s.material for o in parts for s in o.material_slots if s.material}
    ao = _shadow(parts, size, size, reach, samples)
    pos, nor, used = _surface(parts, size, size)
    height, rough = np.zeros((size, size), "float32"), np.full((size, size), 0.8, "float32")
    for o in parts:
        weav = next((v for k, v in (weave or {}).items() if o.name.startswith(k)), None)
        b = _bsdf(o.material_slots[0].material).inputs["Roughness"].default_value
        near = _texels(o, size)
        rough[near] = b
        if weav:
            height[near] = (weave_height(weav.kind, weav.pitch, pos[near], nor[near]) - 0.6) * weav.depth
    ao = np.clip(blur(ao, 1) / max(np.percentile(ao[used], 95), 0.3), 0, 1)
    for o in parts:
        near = _texels(o, size)
        ao[near] = bounce(ao[near], float(np.mean(_bsdf(o.material_slots[0].material).inputs["Base Color"].default_value[:3])))
    prefix = (out or (wraps[0].out if wraps else "model")) + "_parts"
    normal = write_image("parts_normal", normal_map(height, pos, False, used), prefix + "_normal.png", True) if weave else None
    orm = write_image("parts_orm", np.dstack([ao, rough, 0 * ao]) * 255, prefix + "_orm.jpg", True)
    for m in mats:
        _wire(m, None, None if _bsdf(m).inputs["Normal"].links else normal, orm, metal=False)


def _texels(o, size):
    """Mask of the texels of one object: each UV triangle, filled."""
    me = o.data
    me.calc_loop_triangles()
    uv = np.empty(len(me.loops) * 2)
    me.uv_layers[0].data.foreach_get("uv", uv)
    tri = np.empty(len(me.loop_triangles) * 3, int)
    me.loop_triangles.foreach_get("loops", tri)
    t = uv.reshape(-1, 2)[tri].reshape(-1, 3, 2) * size
    out = np.zeros((size, size), bool)
    n = int(min(np.ceil(np.ptp(t, axis=1).max()) * 1.5, 400)) + 2
    a, b = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n))
    k = a + b <= 1.0001
    a, b = a[k], b[k]
    for i in range(0, len(t), 2000):
        q = t[i:i + 2000]
        p = q[:, None, 0] * (1 - a - b)[None, :, None] + q[:, None, 1] * a[None, :, None] + q[:, None, 2] * b[None, :, None]
        out[np.clip(p[..., 1].astype(int), 0, size - 1), np.clip(p[..., 0].astype(int), 0, size - 1)] = True
    return blur(out, 1.5) > 0.01


def _model_mask(s, cloud):
    """The outline of the points in photo s, filled."""
    h, w = s.mask.shape
    x, y, _ = s.project(cloud)
    m = np.zeros((h, w), bool)
    ok = (x > -1) & (x < w) & (y > -1) & (y < h)
    m[np.clip(y[ok], 0, h - 1).astype(int), np.clip(x[ok], 0, w - 1).astype(int)] = True
    m = blur(m, 0.8) > 0.25
    ys, xs = np.arange(h)[:, None], np.arange(w)[None]
    left, right, low, high = m.argmax(1), w - 1 - m[:, ::-1].argmax(1), m.argmax(0), h - 1 - m[::-1].argmax(0)
    return m.any(1)[:, None] & m.any(0)[None] & (xs >= left[:, None]) & (xs <= right[:, None]) & (ys >= low[None]) & (ys <= high[None])


def _edge(m):
    """Pixels (x, y) on the edge of a mask."""
    e = m & ~(np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1))
    y, x = np.nonzero(e)
    return np.c_[x, y].astype(float)


def find_camera(photo, objs, azimuths, elevations, distances=(3, 4, 6, 9)):
    """The camera of a photo, for example of a view that an image generator made. Tries each value
    and returns a copy of photo with the best camera. Give a narrow range round your own guess."""
    pts = np.concatenate([_world(o) for o in objs])
    pts = pts[:: max(len(pts) // 60000, 1)]
    best = (9, None)
    for a in azimuths:
        for e in elevations:
            for d in distances:
                p = replace(photo, azimuth=a, elevation=e, distance=d)
                s = _Shot(p, objs)
                m = np.zeros(s.mask.shape, bool)
                x, y, _ = s.project(pts)
                m[np.clip(y, 0, m.shape[0] - 1).astype(int), np.clip(x, 0, m.shape[1] - 1).astype(int)] = True
                m = blur(m, 2.5) > 0.12
                w, h = np.ptp(s.box[0::2]), np.ptp(s.box[1::2])
                shape = abs(math.log((s.span[0] / s.span[1]) / (w / h)))   # width against height
                bad = (s.mask ^ m).sum() / s.mask.sum() + shape
                best = min(best, (bad, (a, e, d)), key=lambda t: t[0])
    print(f"CAMERA {photo.path}: azimuth, elevation, distance = {best[1]}, {100 * best[0]:.0f} % different")
    return replace(photo, azimuth=best[1][0], elevation=best[1][1], distance=best[1][2])


def pull_to_outline(objs, photos, move=None, reach=0.02, most=0.010, rounds=6, keep=None):
    """Move the surface until its outline is the outline in the photos. objs: every part, so that the
    outline is complete. move: the parts that can move (default: all). reach: how far each pull spreads.
    most: ignore a difference that is larger than this. Use the hide outlines of a Photo for loose
    things that are not in the model yet. keep: points -> 0..1, 0 = do not move."""
    move = list(move or objs)
    for turn in range(rounds):
        for photo in photos:
            s = _Shot(photo, objs)
            m = _model_mask(s, _cloud(objs, 0.0006))
            have, want = _edge(m), _edge(s.mask)
            h = s.mask.shape[0]
            for line in photo.hide:
                line = np.asarray(line, float)
                near = _distance(np.c_[want[:, 0], h - want[:, 1]], line) < 6
                want = want[~(near | _inside(np.c_[want[:, 0], h - want[:, 1]], line))]
            have = have[::3]
            d2 = ((have[:, None] - want[None]) ** 2).sum(-1)
            j = d2.argmin(1)
            ok = d2[np.arange(len(have)), j] * s.metres ** 2 < most ** 2
            shift = (want[j] - have) * s.metres
            for o in move:
                p = _world(o)
                x, y, _ = s.project(p)
                q = np.c_[x, y]
                near = np.array([((q - a) ** 2).sum(1).argmin() for a in have])
                use = ok & (((q[near] - have) ** 2).sum(1) < 9)
                if not use.any():
                    continue
                at, by = p[near[use]], shift[use][:, :1] * s.right + shift[use][:, 1:] * s.up
                def push(v):
                    k = np.exp(-((v[:, None] - at[None]) ** 2).sum(-1) / (2 * reach ** 2))
                    return (k @ by) / np.maximum(k.sum(1), 1)[:, None]
                step = np.concatenate([push(p[i:i + 20000]) for i in range(0, len(p), 20000)])
                if keep is not None:
                    step *= keep(p)[:, None]
                p = p + step * 0.8
                inverse = np.array(o.matrix_world.inverted())
                o.data.vertices.foreach_set("co", (p @ inverse[:3, :3].T + inverse[:3, 3]).ravel())
                o.data.update()


def outline_check(photos, objs, out=None, limit=3.0):
    """Compare the outline of the model with the outline of the product in each photo. A colour
    picture hides a wrong shape, so do this before you wrap the photos. Prints the area that is
    different and the largest difference in mm with its place in pixels from the top left. out:
    folder for pictures: grey = both, red = the model is too small, blue = the model is too large."""
    cloud, result = _cloud(objs, 0.0005), {}
    for photo in photos:
        s = _Shot(photo, objs)
        h, w = s.mask.shape
        m = _model_mask(s, cloud)
        have, want = _edge(m), _edge(s.mask)
        text, worst = [], 0
        for a, b, word in ((want, have, "too small"), (have, want, "too large")):
            d = np.array([((b - p) ** 2).sum(1).min() for p in a]) ** 0.5
            inside = m if word == "too small" else s.mask
            d[inside[a[:, 1].astype(int), a[:, 0].astype(int)]] = 0
            j = d.argmax()
            worst = max(worst, d[j] * s.metres * 1000)
            text.append(f"{word} by {d[j] * s.metres * 1000:.1f} mm at ({a[j, 0]:.0f}, {h - 1 - a[j, 1]:.0f})")
        result[s.name] = area = (s.mask ^ m).sum() / s.mask.sum()
        print(f"OUTLINE {s.name}: {100 * area:.1f} % different, {text[0]}, {text[1]}{' <- FIX' if worst > limit else ''}")
        if out:
            pic = np.full((h, w, 3), 255, "float32")
            pic[s.mask & m] = 190
            pic[s.mask & ~m] = (230, 50, 40)
            pic[m & ~s.mask] = (40, 90, 230)
            write_image("outline", pic, os.path.join(out, f"outline_{s.name}.png"))
    return result


def part_check(photos, parts, objs, known=None, out=None, limit=3.0, zoom=3):
    """Compare each part alone with the photos. A correct outline of the full product can hide a part
    that is in the wrong place, for example an edge that is too high below a label.

    parts: {name: an object, or points (n, 3) in metres}. A list of points in their order becomes a line.
    objs: every part of the product, for the camera. known: {name: {photo name: [(x, y), ...]}}, the
        places in the photo, in pixels from the top left, in the same order as the points of the part.
        These points become squares. Each value is for one point. Give None for a point that you cannot see.
    out: folder for the pictures parts_<photo>.png: each part has its own colour on top of the photo.
    Prints how far each known point is from its place, and returns {(part, photo): mm}."""
    colours = [(230, 0, 200), (0, 90, 255), (255, 140, 0), (0, 150, 0), (220, 30, 30), (0, 160, 170), (130, 60, 220), (120, 90, 40)]
    result = {}
    for photo in photos:
        s = _Shot(photo, objs)
        h, w = s.mask.shape
        a = s.rgb.astype("float32")
        a = np.clip((a - 150) * 2.4, 0, 255) if np.median(a[s.mask]) > 190 else a      # a white product: more contrast
        pic = a.repeat(zoom, 0).repeat(zoom, 1)
        for (name, part), colour in zip(parts.items(), colours * 9):
            line = not isinstance(part, bpy.types.Object)
            x, y, _ = s.project(np.asarray(part, float) if line else _world(part))
            q = np.stack([x, y], 1)
            if name in (known or {}):                      # separate places: a square for each
                e = np.linspace(-2, 2, 4 * zoom + 1)
                q = np.concatenate([q + (u, v) for u in e for v in e if max(abs(u), abs(v)) > 1.99])
            elif line and len(q) > 1:
                n = int(np.ceil(np.linalg.norm(np.diff(q, axis=0), axis=1).max() * zoom)) + 1
                t = np.linspace(0, 1, n)[:, None]
                q = np.concatenate([a0 + (b0 - a0) * t for a0, b0 in zip(q[:-1], q[1:])])
            i = np.round(q * zoom).astype(int)
            i = i[(i >= 1).all(1) & (i[:, 0] < w * zoom - 1) & (i[:, 1] < h * zoom - 1)]
            for dx, dy in ((0, 0), (1, 0), (0, 1)) if line else ((0, 0),):
                pic[i[:, 1] + dy, i[:, 0] + dx] = colour
            want = (known or {}).get(name, {}).get(s.name)
            if want:
                see = [k for k, v in enumerate(want) if v is not None]
                d = np.stack([x[see], h - 1 - y[see]], 1) - np.array([want[k] for k in see], float)
                mm = d * s.metres * 1000
                k = np.linalg.norm(mm, axis=1).argmax()
                result[name, s.name] = worst = float(np.linalg.norm(mm[k]))
                side = f"{abs(mm[k, 0]):.1f} mm to the {'right' if mm[k, 0] > 0 else 'left'}, {abs(mm[k, 1]):.1f} mm too {'low' if mm[k, 1] > 0 else 'high'}"
                print(f"PART {name} in {s.name}: worst point {see[k] + 1} is {side}{' <- FIX' if worst > limit else ''}")
        if out:
            write_image("parts", pic, os.path.join(out, f"parts_{s.name}.png"))
    return result


def decal(path, pixel, point, scale, right, up, outline, white=None, soft=1.5, reach=0.02, metres=None, ink=None):
    """A fill for wrap_photos: put a part of a picture flat on the surface, for a side that only a
    generated view shows, or for a print that you completed.

    pixel: (x, y) in the picture, y from the bottom. point: its place on the model in metres.
    scale: metres for each pixel. right, up: the directions of the picture on the model.
    outline: only the pixels in this outline. white: remove the shade and make the plain material
        this bright. reach: how far from the plane of the picture the surface can be, in metres.
    metres: the picture is a height map. The result is a function for carve: black = 0, white = metres.
    ink: a colour. Only the dark parts of the picture go on the surface, in this colour. Use it for words."""
    rgb = read_image(path)[..., :3].astype("float32")       # row 0 = the bottom, as in a Photo
    h, w = rgb.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    inner = _inside(np.stack([x.ravel(), y.ravel()], 1).astype(float), np.array(outline, float)).reshape(h, w)
    if white:
        lum = rgb.max(-1)
        near = blur(lum * inner, 14) / np.maximum(blur(inner, 14), 1e-3)
        plain = inner & (lum > 0.72 * near)
        light = blur(rgb * plain[..., None], 9) / np.maximum(blur(plain, 9), 1e-3)[..., None]
        rgb = np.clip(rgb / np.maximum(light, 20) * white, 0, 255)
    rgb, edge = _extend(rgb, inner), blur(inner, soft)
    point, right, up = (np.array(v, float) for v in (point, right, up))
    away = np.cross(right, up)

    def fill(p, n):
        d = p - point
        x, y = pixel[0] + d @ right / scale, pixel[1] + d @ up / scale
        ok = (x > 0) & (x < w - 1) & (y > 0) & (y < h - 1) & (np.abs(d @ away) < reach)
        k = sample(edge, x, y) * ok * smooth((n @ away - 0.15) / 0.25)
        if metres:
            return sample(rgb[..., 0], x, y) / 255 * metres * k
        if ink:
            return np.tile(np.array(ink, float), (len(p), 1)), np.clip(k * (1 - sample(rgb[..., 0], x, y) / 255), 0, 1).astype("float32")
        return sample(rgb, x, y, True), np.clip(k, 0, 1).astype("float32")
    return fill


def clear_panel(outline, colour, side, soft=0.005):
    """A fill for wrap_photos: one plain colour on a part of the surface. Use it before you put a sharp
    print on the place where the photo has a blurred one, and on plain panels where the photo gives
    only shadow. outline: (x, z) points in metres. side: the direction that the panel looks at, for
    example (0, -1, 0). soft: width of the fade at its edge, in metres."""
    line, side = np.array(outline, float), np.array(side, float)

    def fill(p, n):
        q = p[:, [0, 2]]
        k = np.zeros(len(p), "float32")
        near = np.flatnonzero((q > line.min(0) - soft).all(1) & (q < line.max(0) + soft).all(1) & (n @ side > 0.1))
        if len(near):
            d = _distance(q[near], line) * np.where(_inside(q[near], line), 1, -1)
            k[near] = smooth(d / soft) * smooth((n[near] @ side - 0.1) / 0.25)
        return np.tile(np.array(colour, float), (len(p), 1)), k
    return fill


def layers(*fills):
    """Several fills as one. A later fill lies on the earlier ones."""
    def fill(p, n):
        colour, weight = fills[0](p, n)
        for f in fills[1:]:
            c, k = f(p, n)
            total = k + weight * (1 - k)
            colour = (c * k[:, None] + colour * (weight * (1 - k))[:, None]) / np.maximum(total, 1e-6)[:, None]
            weight = total
        return colour, weight
    return fill
