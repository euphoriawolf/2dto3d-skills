"""Sculpt a figure as a solid volume: carved, cast or moulded shapes that flow into each other (skill v0.6).

Part of the 2dto3D photo-to-model skill. MIT licence. Run it with the `photo.run` command of doctor.py. It needs numpy, scipy and
scikit-image. Blender then reads the mesh with load_sculpt() and gives it wood or stone with solid_bake().

Use it for figures, animals, busts, handles, soap, chocolate and toys: one closed piece without seams. Do not use it
for products with flat faces or exact parts.

A volume is an array of distances in metres: negative inside, positive outside. X is right, Y is back, Z is up, and the
front looks to -Y. Example:

    from sculpt_util import *
    s = Sculpt((-.08, -.07, -.005), (.08, .07, .205), cell=.0008)      # the box around the figure
    body = s.column(widths=[(0, .04), (.06, .055), (.12, .03)], fronts=[...], backs=[...])   # (height, half size)
    head = s.ball((0, 0, .15), (.05, .045, .045))
    wing = s.slab("x", [(y, z), ...], -.06, .06)                       # an outline from the photo, with a thickness
    f = join(body, head, .006)                                         # a soft joint, 6 mm wide
    f = cut(f, s.ball((.02, -.05, .16), (.008,) * 3), .001)            # remove a shape
    f = s.floor(f)
    f = s.knife(f, size=.012, bend=.02)                                # the flat cuts of a knife
    s.save(f, "figure.npz")
Start with cell = height / 150 to judge the shape, and use height / 400 for the last round.
"""
import numpy as np


def join(a, b, soft=0.002):
    """Both shapes, with a rounded joint."""
    h = np.clip(.5 + .5 * (b - a) / soft, 0, 1)
    return b + (a - b) * h - soft * h * (1 - h)


def common(a, b, soft=0.002):
    """Only the space that is in both shapes."""
    return -join(-a, -b, soft)


def cut(a, b, soft=0.002):
    """Shape a without shape b."""
    return -join(-a, b, soft)


class Sculpt:
    def __init__(self, low, high, cell):
        self.cell, self.low = cell, np.array(low, float)
        self.axes = [np.arange(a, b, cell, dtype=np.float32) for a, b in zip(low, high)]
        self.x, self.y, self.z = self.axes[0][:, None, None], self.axes[1][None, :, None], self.axes[2][None, None, :]
        self.shape = tuple(len(a) for a in self.axes)
        if np.prod(self.shape) > 1.2e8:
            raise ValueError(f"The grid {self.shape} is too large. Use a larger cell.")

    def ball(self, middle, radii, power=2.0):
        """An ellipsoid. A power of 3 or more makes it more like a box with round corners."""
        p = [np.abs((a - m) / r) ** power for a, m, r in zip((self.x, self.y, self.z), middle, radii)]
        return ((p[0] + p[1] + p[2]) ** (1 / power) - 1).astype(np.float32) * min(radii)

    def column(self, widths, fronts, backs, power=2.2, middle=(0.0, 0.0)):
        """An upright body from its outlines. Each table has (height, half size) rows, read from the photo."""
        from scipy.ndimage import gaussian_filter1d as soft

        def table(t):
            t = np.array(sorted(t), float)
            v = np.interp(self.axes[2], t[:, 0], t[:, 1])
            return soft(v, max(1.0, 0.012 * len(v)))[None, None].astype(np.float32)
        w, f, b = table(widths), table(fronts), table(backs)
        u, v = self.x - middle[0], self.y - middle[1]
        side = (((np.abs(u) / w) ** power + (np.abs(v) / np.where(v < 0, f, b)) ** power) ** (1 / power) - 1) * w * .9
        low, high = min(t[0] for t in widths), max(t[0] for t in widths)
        return common(side, np.maximum(low - self.z, self.z - high) + 0 * side, 4 * self.cell).astype(np.float32)

    def slab(self, axis, outline, start, end, soft=0.002):
        """A closed outline that goes from start to end along "x", "y" or "z". The outline has the two other axes in order."""
        from scipy.ndimage import distance_transform_edt as far, gaussian_filter
        from skimage.draw import polygon2mask
        k = "xyz".index(axis)
        a, b = [i for i in range(3) if i != k]
        p = (np.array(outline, float) - self.low[[a, b]]) / self.cell * 3
        m = polygon2mask((self.shape[a] * 3, self.shape[b] * 3), p)
        d = gaussian_filter((far(~m) - far(m)) * self.cell / 3, 2)[1::3, 1::3].astype(np.float32)
        line = (self.x, self.y, self.z)[k]
        return common(np.expand_dims(d, k), np.maximum(start - line, line - end), soft)

    def mirror(self, f):
        """Join the shape with its copy on the other side of X = 0. The box must be the same on both sides."""
        return np.minimum(f, f[::-1])

    def floor(self, f, height=0.0):
        """A flat base."""
        return common(f, height - self.z + 0 * f, 2 * self.cell)

    def true(self, f):
        """Correct the distances near the surface after many joints."""
        g = np.gradient(f, self.cell)
        return (f / np.maximum(np.sqrt(sum(q * q for q in g)), .3)).astype(np.float32)

    def _surface(self, f):
        from skimage import measure
        v, t, n, _ = measure.marching_cubes(np.asarray(f, np.float32), 0, spacing=(self.cell,) * 3)
        return v + self.low, t, n

    def knife(self, f, size=0.01, bend=0.02, where=None, seed=7):
        """Flat cuts of a knife. Each cut is a shallow scoop, and sharp lines stay between the scoops.
        size: the distance between two cuts. bend: the radius of a scoop; a large radius is flatter.
        where(x, y, z): True at the points that get cuts. Call it again with another size for another area."""
        from scipy.spatial import cKDTree
        f = self.true(f)
        v, _, n = self._surface(f)
        n = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-9)
        # The normal must point outward, where f grows.
        step = np.clip(np.round((v[:500] + n[:500] * 2 * self.cell - self.low) / self.cell).astype(int), 0, np.array(self.shape) - 1)
        if np.median(f[tuple(step.T)]) < 0:
            n = -n
        rng = np.random.default_rng(seed)
        order, seeds, tree_size = rng.permutation(len(v))[:40000], [], size * .82
        cells = {}
        for i in order:  # points with a distance of about `size`, without an order that a person can see
            c = tuple((v[i] // tree_size).astype(int))
            close = (cells.get((c[0] + a, c[1] + b, c[2] + d), ()) for a in (-1, 0, 1) for b in (-1, 0, 1) for d in (-1, 0, 1))
            if all(((v[i] - v[j]) ** 2).sum() > tree_size ** 2 for group in close for j in group):
                cells.setdefault(c, []).append(i)
                seeds.append(i)
        at, up = v[seeds], n[seeds]
        lean, deep = rng.normal(0, .035, at.shape), rng.normal(0, .03 * size, len(at)) - .6 * (size / 2) ** 2 / (2 * bend)
        near = np.argwhere(np.abs(f) < 5 * self.cell)
        p = near * self.cell + self.low
        tree, out = cKDTree(at), np.zeros(len(p), np.float32)
        for k in range(0, len(p), 300000):
            q = p[k:k + 300000]
            _, i = tree.query(q, k=min(12, len(at)))
            d = q[:, None] - at[i]
            along = (d * up[i]).sum(2)
            h = ((d * d).sum(2) - along ** 2) / (2 * bend) + (d * lean[i]).sum(2) + deep[i]
            out[k:k + 300000] = h.min(1)
        if where is not None:
            out *= np.asarray(where(*p.T), np.float32)
        most = 4 * self.cell
        f = f.copy()
        f[tuple(near.T)] -= np.clip(out, -most, most)
        return f

    def save(self, f, path):
        """Write the largest closed piece for load_sculpt()."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        edge = np.zeros(self.shape, bool)
        for k in range(3):
            for i in (0, -1):
                edge[(slice(None),) * k + (i,)] = True
        if (f[edge] < 0).any():
            raise ValueError("The shape touches the side of the grid. Make the box larger.")
        v, t, _ = self._surface(f)
        e = np.r_[t[:, :2], t[:, 1:]]
        piece = connected_components(coo_matrix((np.ones(len(e)), e.T), (len(v),) * 2))[1]
        keep = piece == np.bincount(piece).argmax()
        t = (np.cumsum(keep) - 1)[t[keep[t[:, 0]]]]
        v = v[keep]
        if np.einsum("ij,ij->i", v[t[:, 0]], np.cross(v[t[:, 1]], v[t[:, 2]])).sum() < 0:
            t = t[:, ::-1]
        np.savez(path, v=v.astype(np.float32), t=t.astype(np.int32))
        print("triangles", len(t), "size", np.round(np.ptp(v, axis=0), 4), "pieces left out", int(piece.max()))


# ---------------------------------------------------------------- Blender

def load_sculpt(path, name, triangles=200000):
    """The figure as (detailed mesh, light mesh with UVs). Give both to solid_bake()."""
    import bpy
    from math import radians
    from bl_util import bake_modifiers
    d = np.load(path)

    def make(n):
        me = bpy.data.meshes.new(n)
        me.from_pydata(d["v"], [], d["t"])
        me.shade_smooth()
        o = bpy.data.objects.new(n, me)
        bpy.context.scene.collection.objects.link(o)
        return o
    high, low = make(name + "_high"), make(name + "_low")
    m = low.modifiers.new("d", "DECIMATE")
    m.ratio = min(1.0, triangles / len(d["t"]))
    low = bake_modifiers(low, name)
    low.data.shade_smooth()
    bpy.ops.object.select_all(action="DESELECT")
    low.select_set(True)
    bpy.context.view_layer.objects.active = low
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=radians(70), island_margin=.0015)
    bpy.ops.object.mode_set(mode="OBJECT")
    return high, low


def solid_bake(high, low, colours, out, kind="wood", heart=(0.0, 0.17), ring=0.002, size=4096, roughness=0.6):
    """Colour the figure as if it comes from one solid block, then bake it. There is no seam and no stretched photo.
    kind "wood": rings around an upright tree. heart is the (x, y) place of the middle of the tree: behind the figure,
    the front gets ovals and the sides get straight lines. ring: the width of one year in metres.
    kind "stone": soft clouds and thin veins. ring is the size of the clouds.
    colours: three sRGB colours from the photo, 0 to 255: light, dark, and the pores or veins."""
    import bpy
    from bl_util import photo_material, srgb_to_linear
    m = bpy.data.materials.new("solid")
    m.use_nodes = True
    nt = m.node_tree
    link = nt.links.new
    shader = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")

    def math(op, *a):
        n = nt.nodes.new("ShaderNodeMath")
        n.operation = op
        for i, q in enumerate(a):
            if isinstance(q, (int, float)):
                n.inputs[i].default_value = q
            else:
                link(q, n.inputs[i])
        return n.outputs[0]
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    link(nt.nodes.new("ShaderNodeTexCoord").outputs["Object"], sep.inputs[0])
    x, y, z = sep.outputs

    def noise(sx, sy, sz, detail=2.0, shift=0.0):
        v = nt.nodes.new("ShaderNodeCombineXYZ")
        for i, (q, s) in enumerate(((x, sx), (y, sy), (z, sz))):
            link(math("MULTIPLY_ADD", q, float(s), shift + i * 7.3), v.inputs[i])
        n = nt.nodes.new("ShaderNodeTexNoise")
        n.inputs["Scale"].default_value = 1
        n.inputs["Detail"].default_value = detail
        link(v.outputs[0], n.inputs["Vector"])
        return n.outputs[0]

    def step(v, a, b):
        n = nt.nodes.new("ShaderNodeMapRange")
        n.interpolation_type = "SMOOTHSTEP"
        link(v, n.inputs[0])
        n.inputs[1].default_value, n.inputs[2].default_value = a, b
        return n.outputs[0]

    def mix(f, a, b):
        n = nt.nodes.new("ShaderNodeMix")
        n.data_type = "RGBA"
        link(f, n.inputs[0])
        for i, q in ((6, a), (7, b)):
            if isinstance(q, (tuple, list)):
                n.inputs[i].default_value = (*srgb_to_linear(q), 1)
            else:
                link(q, n.inputs[i])
        return n.outputs[2]
    light, dark, pore_colour = [tuple(c) for c in colours]
    k = 1 / ring
    if kind == "wood":
        px, py = math("SUBTRACT", x, heart[0]), math("SUBTRACT", y, heart[1])
        r = math("SQRT", math("ADD", math("MULTIPLY", px, px), math("MULTIPLY", py, py)))
        r = math("ADD", r, math("MULTIPLY", math("SUBTRACT", noise(k / 15, k / 15, k / 36, 1.0), .5), 2.8 * ring))
        r = math("ADD", r, math("MULTIPLY", math("SUBTRACT", noise(k / 3, k / 3, k / 12, 2.0, 31.0), .5), .25 * ring))
        year = math("ADD", math("DIVIDE", r, ring), math("MULTIPLY", noise(k / 5, k / 5, k / 60, 1.0, 5.0), 1.6))
        part = math("FRACT", year)
        line = math("MULTIPLY", step(part, .15, .84), math("SUBTRACT", 1.0, step(part, .86, 1.0)))
        pores = step(noise(2700, 2700, 130, 1.0, 11.0), .60, .68)
        fibre = noise(4000, 4000, 100, 2.0, 77.0)
        colour = mix(math("MULTIPLY", line, .64), light, dark)
        colour = mix(math("MULTIPLY", pores, .5), colour, pore_colour)
        height = math("ADD", math("MULTIPLY", pores, -.9), math("MULTIPLY", fibre, .55))
        shade = math("MULTIPLY_ADD", math("SUBTRACT", fibre, .5), .36, 1.0)
    else:
        cloud, vein = noise(k, k, k, 5.0), noise(k * .6, k * .6, k * .6, 6.0, 40.0)
        line = math("SUBTRACT", 1.0, step(math("ABSOLUTE", math("SUBTRACT", vein, .5)), 0.0, .025))
        colour = mix(math("MULTIPLY", line, .7), mix(step(cloud, .35, .7), light, dark), pore_colour)
        height, shade = noise(2500, 2500, 2500, 3.0, 9.0), math("ADD", 1.0, 0.0)
    s = nt.nodes.new("ShaderNodeVectorMath")
    s.operation = "SCALE"
    link(colour, s.inputs[0])
    link(shade, s.inputs["Scale"])
    shader.inputs["Base Color"].default_value = (0, 0, 0, 1)
    link(s.outputs[0], shader.inputs["Emission Color"])
    shader.inputs["Emission Strength"].default_value = 1
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = .5
    bump.inputs["Distance"].default_value = .0002
    link(height, bump.inputs["Height"])
    link(bump.outputs[0], shader.inputs["Normal"])
    high.data.materials.clear()
    high.data.materials.append(m)
    target = bpy.data.materials.new("target")
    target.use_nodes = True
    low.data.materials.clear()
    low.data.materials.append(target)
    node = target.node_tree.nodes.new("ShaderNodeTexImage")
    target.node_tree.nodes.active = node
    scene = bpy.context.scene
    scene.render.engine, scene.cycles.device, scene.cycles.use_denoising = "CYCLES", "CPU", False
    reach = max(low.dimensions) * .012

    def bake(name, how, samples, data):
        im = bpy.data.images.new(name, size, size)
        im.colorspace_settings.name = "Non-Color" if data else "sRGB"
        node.image, scene.cycles.samples = im, samples
        bpy.ops.object.select_all(action="DESELECT")
        high.select_set(True)
        low.select_set(True)
        bpy.context.view_layer.objects.active = low
        bpy.ops.object.bake(type=how, use_selected_to_active=True, cage_extrusion=reach / 2, max_ray_distance=reach, margin=10)
        path = f"{out}_{name}.jpg"
        im.file_format = "JPEG"
        im.save(filepath=path, quality=92)
        return path
    colour, normal = bake("colour", "EMIT", 4, False), bake("normal", "NORMAL", 4, True)
    bpy.data.objects.remove(high)
    low.data.materials.clear()
    low.data.materials.append(photo_material(low.name + "_" + kind, colour, None, normal, roughness=roughness))
    return low
