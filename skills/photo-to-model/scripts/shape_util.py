"""Shapes that take a photo well: round products and shoes. Part of the 2dto3D photo-to-model
skill. MIT licence. Runs inside Blender (numpy only). Tested on Blender 5.3.

Every shape here has one continuous UV layout with no overlap, so use it with
wrap_photos(..., keep_uv=True, wrap_u=True) and raise_print() from wrap_util.py.
"""
import math

import bpy
import numpy as np

from wrap_util import read_image


def curve(points):
    """A smooth curve through (x, y) points that never overshoots (monotone cubic)."""
    p = np.array(points, float)
    p = p[np.argsort(p[:, 0], kind="stable")]
    p = p[np.r_[True, np.diff(p[:, 0]) > 1e-12]]      # two points at one x: keep the first
    x, y = p[:, 0], p[:, 1]
    h, d = np.diff(x), np.diff(y) / np.diff(x)
    m = np.zeros(len(x))
    if len(x) == 2:
        m[:] = d[0]
    else:
        a, b = d[:-1], d[1:]
        w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
        same = a * b > 0
        m[1:-1][same] = ((w1 + w2)[same]) / (w1[same] / a[same] + w2[same] / b[same])
        for end, i, j in ((0, 0, 1), (-1, -1, -2)):
            v = ((2 * h[i] + h[j]) * d[i] - h[i] * d[j]) / (h[i] + h[j])
            v = 0 if v * d[i] <= 0 else v
            m[end] = 3 * d[i] if d[i] * d[j] <= 0 and abs(v) > 3 * abs(d[i]) else v

    def f(q):
        q = np.clip(q, x[0], x[-1])
        i = np.clip(np.searchsorted(x, q, "right") - 1, 0, len(h) - 1)
        t = (q - x[i]) / h[i]
        return ((1 + 2 * t) * (1 - t) ** 2 * y[i] + t * (1 - t) ** 2 * h[i] * m[i]
                + t * t * (3 - 2 * t) * y[i + 1] + t * t * (t - 1) * h[i] * m[i + 1])
    return f


def soften(a, sigma, loop=False):
    """Gaussian smoothing along the first axis."""
    r = int(math.ceil(sigma * 3.5))
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * sigma ** 2))
    k /= k.sum()
    b = np.pad(a, [(r, r)] + [(0, 0)] * (a.ndim - 1), "wrap" if loop else "edge")
    return sum(b[i:i + len(a)] * w for i, w in enumerate(k))


def grid_mesh(name, rows, material, loop=False, flip=False, v=None):
    """A mesh from an array (rows, columns, 3). loop: the last column joins the first. The UV map
    covers 0..1 one time. v: optional v value of each row."""
    a = np.asarray(rows, float)
    h, w = a.shape[:2]
    v = np.linspace(0, 1, h) if v is None else v
    n = w if loop else w - 1
    faces, uvs = [], []
    for i in range(h - 1):
        for k in range(n):
            q = [(i, k), (i, k + 1), (i + 1, k + 1), (i + 1, k)]
            q = q[::-1] if flip else q
            faces.append([r * w + c % w for r, c in q])
            uvs += [(c / n, v[r]) for r, c in q]
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(p) for p in a.reshape(-1, 3)], [], faces)
    me.materials.append(material)
    me.uv_layers.new(name="UVMap").data.foreach_set("uv", np.array(uvs, float).ravel())
    me.validate()
    me.shade_smooth()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def _outward(o):
    """Turn all faces if the mesh is inside out."""
    me = o.data
    c = np.mean([v.co[:] for v in me.vertices], axis=0)
    score = sum(p.area * float(np.dot(p.normal, np.array(p.center) - c)) for p in me.polygons)
    if score < 0:
        me.flip_normals()
    return o


def lathe(name, profile, material, steps=128):
    """A round product. profile: (radius, height) points from the bottom to the top, in any unit.
    The seam of the UV map is at the back (+Y); the front is in the middle of the texture."""
    p = np.array(profile, float)
    # Extra rows, so that the texture follows a long straight wall.
    rows = [p[0]]
    size = max(np.ptp(p[:, 1]), p[:, 0].max())  # a thin disc is wide and not high
    for a, b in zip(p[:-1], p[1:]):
        n = max(int(np.linalg.norm(b - a) / (size / 40)), 1)
        rows += [a + (b - a) * t for t in np.arange(1, n + 1) / n]
    rows = np.array(rows)
    t = np.linspace(0, 2 * np.pi, steps, endpoint=False) + np.pi / 2
    a = np.stack([rows[:, :1] * np.cos(t), rows[:, :1] * np.sin(t), np.repeat(rows[:, 1:], steps, 1)], -1)
    d = np.r_[0, np.cumsum(np.maximum(np.linalg.norm(np.diff(rows, axis=0), axis=1), 1e-9))]
    return _outward(grid_mesh(name, a, material, True, v=d / d[-1]))


def round_camera(top, bottom, height, width):
    """Elevation and distance of the camera for a photo of a standing round product. The front edge of
    a ring looks like a curve that hangs down: (how far the middle hangs below the two ends, half the
    width of the ring), in pixels. top: the rim or the highest printed line. bottom: the foot.
    Use a negative value if the middle is above the ends. height, width: the product, any unit.
    Returns (elevation, distance) for Photo()."""
    a, b = (math.degrees(math.asin(max(-1, min(1, drop / half)))) for drop, half in (top, bottom))
    spread = max((b - a) / 2, 1.0)
    radius = math.sqrt(height ** 2 + 2 * width ** 2) / 2
    return (a + b) / 2, max(height / 2 / math.sin(math.radians(spread)) / radius, 2.5)


def top_outline(path, length, background=247):
    """The plan of a shoe from a photo from above with the toe at the TOP of the picture.
    Returns (x from the heel, y of the lateral edge, y of the medial edge), all in the unit of
    `length`. The lateral side (-Y) must be at the RIGHT of the picture; mirror the photo if not."""
    a = read_image(path).min(-1) < background
    ys, xs = np.nonzero(a)
    k = length / (ys.max() - ys.min())
    mid = None
    out = []
    for y in range(ys.min(), ys.max() + 1):
        r = np.flatnonzero(a[y])
        if len(r) > 3:
            mid = (xs.min() + xs.max()) / 2 if mid is None else mid
            out.append(((y - ys.min()) * k, -(r[-1] - mid) * k, -(r[0] - mid) * k))
    out = np.array(out)
    out[:, 1:] = soften(out[:, 1:], 5)
    return out


def side_line(path, length, edge="bottom", mirror=False, background=247):
    """The outline of a product in a side photo as (x, z) points, in the unit of `length`: z = 0 at the
    lowest pixel. edge: "bottom" or "top". mirror: the photo shows the +X end at the left."""
    a = read_image(path).min(-1) < background
    if mirror:
        a = a[:, ::-1]
    ys, xs = np.nonzero(a)
    k, x0, y0 = length / (xs.max() - xs.min()), xs.min(), ys.min()
    c = np.arange(x0 + 1, xs.max())
    c = c[a[:, c].any(0)]
    y = a[:, c].argmax(0) if edge == "bottom" else a.shape[0] - 1 - a[::-1][:, c].argmax(0)
    z = soften((y - y0) * k, 2)
    return [(float(u), float(v)) for u, v in zip((c - x0) * k, z)][::3]


def shoe(plan, sole_line, bottom_line, rim, material, sole_lines=None, rim_from=None, around=360, up=44,
         lace_from=0.36, steep=(0.3, 0.3), bottom_lines=None, step=None, scoop=(), nose=0.0, rim_shift=None, waist=(), name="shoe"):
    """The outside of a low shoe as one closed band: sole, side walls and toe, up to the edge of the
    foot opening. Heel at x = 0, toe at +X, lateral side at -Y. Any unit; call fit_to_size() after.

    plan: from top_outline(), or rows of (x, y lateral, y medial).
    sole_line: (x, z) points of the line between the sole and the upper, lateral side.
    sole_lines: optional second list for the medial side.
    bottom_line: (x, z) points of the ground side of the sole: heel and toe curve up.
    rim: (x, half width, z) points along the edge of the opening, from the heel to the end of the laces.
    rim_from: optional (x of the plan, x of the rim) pairs. The default joins equal x values.
    lace_from: where the laces start, as a part of the length.
    steep: (lateral, medial), 0 = a round, wide wall beside the laces, 1 = a steep wall. If
        pull_to_pins() says that the surface is more than 3 mm "outside", use a larger value.
    bottom_lines: optional second list of the ground line for the medial side.
    step: optional (drop, setback, end): the top part of the sole is set back, as a ledge. drop: distance
        below the sole line. end: the x where the ledge fades out, measured from the heel.
    scoop: hollows in the side of the sole: (x, half length, depth, "lateral" or "medial"). The hollow is
        deepest near the ground.
    nose: 0 = a low, pointed toe, 1 = a full, round toe.
    rim_shift: optional (x, y) points: how far the middle of the opening is from y = 0. The laces of
        most shoes are nearer to the medial side.
    waist: where the whole sole is narrower than the upper above it, for example below the arch:
        (x, half length, how much, "lateral" or "medial"). A photo from above does not show this.
    Returns (object, dict). The dict has the vertex array P (rows, columns, 3), the rim R, and
    level: the row of the sole line.
    """
    plan = np.asarray(plan, float)
    length = plan[:, 0].max()
    k = length / 562.0                       # the default measures below are for this length
    lateral, medial = plan[:, [0, 1]], plan[:, [0, 2]]
    ends = [[0, lateral[0, 1] / 2 + medial[0, 1] / 2]], [[length, lateral[-1, 1] / 2 + medial[-1, 1] / 2]]
    cut = max(len(plan) // 95, 1)
    loop = np.vstack([ends[0], lateral[cut:-cut], ends[1], medial[cut:-cut][::-1], ends[0]])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(loop, axis=0), axis=1))]
    q = np.linspace(0, s[-1], around, endpoint=False)
    o = np.stack([np.interp(q, s, loop[:, c]) for c in (0, 1)], 1)
    fine, soft = soften(o, around / 130, True), soften(o, around / 42, True)
    e = np.clip(np.maximum((45 * k - o[:, 0]) / (40 * k), (o[:, 0] - 515 * k) / (40 * k)), 0, 1)[:, None]
    o = fine * (1 - e) + soft * e
    o[:, 0] = (o[:, 0] - o[:, 0].min()) / np.ptp(o[:, 0]) * length
    x = o[:, 0]
    is_lateral = np.arange(around) < np.argmax(x)
    sign = np.where(is_lateral, -1, 1)
    t = np.roll(o, -1, 0) - np.roll(o, 1, 0)
    out = np.stack([t[:, 1], -t[:, 0]], 1)
    if (out * (o - o.mean(0))).sum() < 0:
        out = -out
    out = soften(out / np.linalg.norm(out, axis=1)[:, None], around / 90, True)
    out /= np.linalg.norm(out, axis=1)[:, None]

    top_a = curve(sole_line)
    top_b = curve(sole_lines) if sole_lines else top_a
    ground_a = curve(bottom_line)
    ground_b = curve(bottom_lines) if bottom_lines else ground_a
    ends = np.clip(np.minimum(x, length - x) / (60 * k), 0, 1)
    middle = (top_a(x) + top_b(x)) / 2
    z_top = middle + (np.where(is_lateral, top_a(x), top_b(x)) - middle) * ends * ends * (3 - 2 * ends)

    tuck = np.zeros(around)
    for cx, half, much, side in waist:
        tuck += much / k * np.exp(-((x - cx) / half) ** 2) * (is_lateral if side == "lateral" else ~is_lateral)
    tuck = soften(tuck, 3, True)

    def ring(inset, z):
        return np.c_[o - out * (np.broadcast_to(np.asarray(inset, float), (around,)) + tuck)[:, None] * k, z]

    def floor(inset):
        at = (o - out * inset * k)[:, 0]
        a, b = ground_a(at), ground_b(at)         # the two sides meet at the heel and at the toe
        own = np.clip(np.minimum(at - 6 * k, length - 30 * k - at) / (36 * k), 0, 1)
        own = 0.5 + 0.5 * own * own * (3 - 2 * own)
        return soften(np.where(is_lateral, a * own + b * (1 - own), b * own + a * (1 - own)), 3, True)
    toe, heel = np.clip((x / k - 440) / 110, 0, 1), np.clip((70 - x / k) / 70, 0, 1)
    tall = z_top - floor(3)
    inset = 11 - 4 * toe + 16 * heel ** 1.5
    hollow = np.zeros(around)
    for cx, half, depth, side in scoop:
        hollow += depth / k * np.exp(-((x - cx) / half) ** 2) * (is_lateral if side == "lateral" else ~is_lateral)
    hollow = soften(hollow, 2, True)
    low = [ring(20 + hollow, floor(20)), ring(7 + hollow, floor(7) + k), ring(2 + hollow, floor(2) + tall * 0.12),
           ring(0.9 * hollow, floor(0) + tall * 0.30)]
    if step:
        drop, back, end = step
        fade = np.clip((end - x) / (end * 0.45), 0, 1)
        fade = fade * fade * (3 - 2 * fade)
        drop = np.minimum(drop * (0.55 + 0.45 * fade), tall * 0.4)       # a thin toe has room for a small ledge only
        ledge = back / k * fade * (0.55 + 0.45 * heel) + 0.5
        z = z_top - drop
        fine = np.minimum(1, tall / (28 * k)) * k           # smaller steps where the sole is thin
        sole = low + [ring(0.35 * hollow, floor(0) + (z - floor(0)) * 0.70), ring(0.3, z - 3.5 * fine), ring(0.6 + 0.6 * fade, z - 1.2 * fine), ring(0.9 + 1.7 * fade, z),
                      ring(ledge * 0.75 + 0.8 + 0.6 * fade, z + 0.5 * fine), ring(ledge + 1.0 + 0.6 * fade, z + 1.6 * fine), ring(ledge + 1.6 + 0.8 * fade, z + drop * 0.5)]
        inset = np.maximum(inset, ledge + 7)
        sole += [ring(ledge + 3.4, z_top - 3 * fine), ring(inset * 0.82 + 0.18 * ledge, z_top - 1.4 * fine), ring(inset * 0.97, z_top - 1.6 * fine)]
    else:
        sole = low + [ring(1 + 0.4 * hollow, floor(0) + tall * 0.62), ring(3 + 4 * heel, z_top - tall * 0.14 - 6 * k * heel),
                      ring(inset * 0.62, z_top - 2.2 * k), ring(inset * 0.92, z_top - 1.6 * k)]
    sole += [ring(inset * 1.12, z_top - 2.2 * k), ring(inset, z_top + 1.6 * k)]   # a real groove between the sole and the upper
    start = sole[-1]
    r = np.asarray(rim, float)
    step = np.r_[0, np.cumsum(np.linalg.norm(np.diff(r[:, :2], axis=0), axis=1))]
    along = [curve(np.c_[step, r[:, c]]) for c in range(3)]
    if rim_from is None:
        a, b = r[0, 0], r[-1, 0]
        rim_from = [(0, a), (45 * k, a + 15 * k), (a + 55 * k, a + 55 * k), (b - 100 * k, b - 100 * k), (b + 57 * k, b - 11 * k), (length, b)]
    find = curve([(p, np.interp(v, r[:, 0], step)) for p, v in rim_from])
    at = find(x)
    rr = np.c_[along[0](at), soften(sign * along[1](at), 2, True), along[2](at)]
    if rim_shift:
        rr[:, 1] += curve(rim_shift)(rr[:, 0])
    wavy, rr = rr, soften(rr, around / 60, True)          # a wavy edge must not make folds in the wall below it
    lace = np.clip((x / length - lace_from + 0.02) / 0.16, 0, 1)[:, None]
    inward = rr[:, :2] - start[:, :2]
    rise = (rr[:, 2] - start[:, 2])[:, None]
    run = np.linalg.norm(inward, axis=1)[:, None]
    side = soften(np.where(is_lateral, *steep), 7, True)       # the two sides meet over the toe
    hard = side[:, None] * lace
    full = nose * np.clip((x / length - 0.86) / 0.10, 0, 1)[:, None]
    p1 = start + np.c_[out * ((4 - 2 * toe[:, None]) * (1 - hard) + 3.7 * tuck[:, None]) * k, 0 * x] + np.c_[0 * out, rise * (0.40 + 0.12 * lace - 0.35 * hard + 0.34 * full)]
    at_x = [0.5, 0.64, 0.72, 0.79, 0.89, 1]
    slope = np.interp(x / length, at_x, [0.55, 0.55, 0.44, 0.34, 0.16, 0.10])
    slope += side * (np.interp(x / length, at_x, [2.3, 2.1, 1.7, 1.1, 0.2, 0.10]) - slope)
    slope = soften(slope, 2, True)[:, None]
    reach = 0.55 + 0.12 * toe[:, None] + 0.22 * full
    slope = slope * (1 - 0.3 * full)
    steep = np.c_[-inward * 0.10, -rise * 0.42]
    flat = np.c_[-inward * reach, -run * reach * slope]
    p2 = rr + steep * (1 - lace) + flat * lace
    back = np.clip((75 - x / k) / 50, 0, 1)[:, None]
    p2 = p2 * (1 - back) + (rr + np.c_[-inward * 0.55, -rise * 0.30]) * back
    v = np.linspace(0, 1, up)[1:, None, None]
    wall = (1 - v) ** 3 * start + 3 * (1 - v) ** 2 * v * p1 + 3 * (1 - v) * v * v * p2 + v ** 3 * rr + v ** 14 * (wavy - rr)
    rr = wavy
    p = np.concatenate([np.array(sole), wall])
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=2).mean(1))]
    obj = _outward(grid_mesh(name, p, material, True, v=d / d[-1]))
    return obj, {"P": p, "R": rr, "level": len(sole) - 1, "x": x, "lateral": is_lateral, "v": d / d[-1], "k": k}


def shoe_inside(info, lining, insole, sole, floor_z=None, padding=14, wall=3.0):
    """The parts that close a shoe(): bottom, padded collar with lining, and insole. The rim is read
    from the shoe, so call it after the shape is final. The lining follows the inside of the upper as
    far as the toe, so a person who looks into the shoe sees below the tongue.
    padding: radius of the padded roll at the heel. It becomes thin beside the laces. wall: thickness
    of the upper. Both are for a shoe of 562 units. Returns [bottom, lining, insole]."""
    p, k, level = info["P"], info["k"], info["level"]
    r, base = p[-1], p[0]
    mid, line = base.copy(), base.copy()
    mid[:, 1] *= 0.45
    line[:, 1] = 0
    a, b = (base[m][np.argsort(base[m][:, 0])] for m in (info["lateral"], ~info["lateral"]))
    line[:, 2] = (np.interp(base[:, 0], a[:, 0], a[:, 2]) + np.interp(base[:, 0], b[:, 0], b[:, 2])) / 2
    mid[:, 2] = (base[:, 2] + line[:, 2]) / 2
    bottom = grid_mesh("bottom", [base, mid, line], sole, True)
    if sum(q.normal.z * q.area for q in bottom.data.polygons) > 0:
        bottom.data.flip_normals()
    inward, thick = _roll(info, padding)
    fall = 0.15 + 0.75 * smoothstep(1 - (r[:, 0] - r[:, 0].min()) / (40 * k))     # at the heel the roll slopes into the shoe

    def off(a, z):
        q = r.copy()
        q[:, :2] += inward * (thick * a)[:, None]
        q[:, 2] += thick * (z - fall * a)
        return q
    # The inside of the wall: the outside, moved along its normal. Thick at the collar, thin below it.
    shell = p[level:]
    n = np.cross(np.gradient(shell, axis=0), np.roll(shell, -1, 1) - np.roll(shell, 1, 1))
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-12
    if (n[: len(n) // 2, :, :2] * (shell[: len(n) // 2, :, :2] - shell[0, :, :2].mean(0))).sum() < 0:
        n = -n
    n = soften(n, 1.5)
    deep = np.r_[0, np.cumsum(np.linalg.norm(np.diff(shell[::-1], axis=0), axis=2).mean(1))][::-1]     # way down from the rim
    fade = np.exp(-(deep / (55 * k)) ** 2)[:, None]
    solid = wall * k + (2 * thick[None] - wall * k).clip(0) * fade
    inner = shell - n * solid[..., None]
    under = p[level]
    low = under.copy()
    low[:, :2] = under[:, :2] * [0.95, 0.86] + [under[:, 0].mean() * 0.05, 0]
    level_z = floor_z(low[:, 0]) if callable(floor_z) else floor_z if floor_z is not None else float(np.median(under[:, 2])) + 30 * k
    low[:, 2] = level_z
    corner = inner[1].copy()                 # goes round the inner edge of a sole that is narrower than the upper
    corner[:, :2] = under[:, :2] * 0.35 + low[:, :2] * 0.65
    corner[:, 2] = np.maximum(inner[1][:, 2], under[:, 2] + 2 * k)
    rows = [r] + [off(1 - math.cos(a), math.sin(a) * 0.42) for a in np.linspace(0.3, math.pi * 0.94, 10)]
    rows += [inner[j] for j in range(len(inner) - 5, 3, -4)] + [inner[3], corner, low]
    inside = grid_mesh("lining", rows, lining, True)
    x0 = r[:, 0].min()
    first = inside.data.polygons[int(np.argmin(np.abs(r[:, 0] - x0)))]
    if first.normal.x < 0 and first.normal.z < 0:
        inside.data.flip_normals()
    low = low + [0, 0, 2.5 * k]              # the insole lies on the lining
    c1, c2 = low.copy(), low.copy()
    c1[:, 1] *= 0.5
    c2[:, 1] = 0
    ground = grid_mesh("insole", [low, c1, c2], insole, True)
    if sum(q.normal.z * q.area for q in ground.data.polygons) < 0:
        ground.data.flip_normals()
    return [bottom, inside, ground]


def _roll(info, padding):
    """Per column of the rim: the direction to the inside of the opening, and the radius of the roll."""
    r, k = info["P"][-1], info["k"]
    t = np.roll(r, -1, 0) - np.roll(r, 1, 0)
    inward = np.c_[-t[:, 1], t[:, 0]]
    inward /= np.linalg.norm(inward, axis=1)[:, None] + 1e-9
    if (inward * (r[:, :2] - r[:, :2].mean(0))).sum() > 0:
        inward = -inward
    x0, x1 = r[:, 0].min(), r[:, 0].max()
    at = (r[:, 0] - x0) / (x1 - x0)
    return inward, np.interp(at, [0, 0.2, 0.42, 0.52, 0.62], [padding, padding * 0.8, padding * 0.42, padding * 0.25, padding * 0.14]) * k


def tongue(info, shell, material, lining, back, crown, wings=(44, 52), end=460, dip=(4, 9), under=7, thickness=4.5,
           pad=None, padding=14, full=2.3, across=81, along=170, name="tongue"):
    """The tongue of a shoe(), as its own layer. It starts below the toe part, goes below the two edges
    beside the laces, and comes up between the two padded rolls of the collar, with a gap on each side.
    Its place comes from the shoe, so you give only what the photos show:
    back: x of the middle of its free edge. crown: (x, z) points of its middle line, from the side photo.
    wings: how much farther back its two corners are than the middle (lateral, medial).
    dip: how far it is below the edge of the shoe, (beside the laces, at the collar).
    under: how far it goes below the edge beside the laces. end: x of its front end, below the toe part.
    pad: optional (gap to the free edge, gap to the sides, length of the legs, start of the notch,
    height) of a moulded pad with the shape of a U. Use the same padding as in shoe_inside().
    full: how full the free end is from side to side. 2.3 = round, 5 = almost flat with round sides.
    All numbers but crown, back and full are for a shoe of 562 units. Returns [sheet, back side]."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    k, r = info["k"], info["P"][-1]
    _, thick = _roll(info, padding)
    side = []
    for m in (info["lateral"], ~info["lateral"]):
        q = np.c_[r, 2 * thick][m]
        q = q[np.argsort(q[:, 0])]
        q = q[np.r_[True, np.diff(q[:, 0]) > 1e-6 * k]]
        side.append(q)
    a, b = np.meshgrid(np.linspace(-1, 1, across), np.linspace(0, 1, along))
    size = np.abs(a)
    deep = np.where(a < 0, wings[0], wings[1]) * k
    edge = back - deep * size ** 2.7 + 20 * k * np.clip((size - 0.86) / 0.14, 0, 1) ** 2
    x = end * k + (edge - end * k) * b
    get = lambda i, c: np.interp(x, side[i][:, 0], side[i][:, c])
    lo, hi = get(0, 1) + get(0, 3), get(1, 1) - get(1, 3)
    front = r[:, 0].max()                       # before the opening starts, keep the width of its front end
    least = 13 * k
    middle, half = (lo + hi) / 2, np.maximum((hi - lo) / 2, least)
    rim = np.where(a < 0, get(0, 2), get(1, 2))
    lace = smoothstep((x - back + 4 * k) / (45 * k))           # 0 at the collar, 1 beside the laces
    reach = half + (under * lace - 0.5 * (1 - lace)) * k
    y = a * reach
    foot = rim - (dip[0] * lace + dip[1] * (1 - lace)) * k
    line = curve(crown)
    rise = np.maximum(line(x) - foot, 1.5 * k)
    z = np.maximum(foot + rise * (1 - np.abs(y / half) ** (2.3 * lace + full * (1 - lace))), foot - 12 * k)      # it does not hang down
    # Below the upper it follows the upper.
    tree = BVHTree.FromPolygons([v.co[:] for v in shell.data.vertices], [q.vertices[:] for q in shell.data.polygons])
    top = np.stack([x, y + middle, z], -1)
    roof = np.full(x.shape, np.inf)
    for i in np.ndindex(x.shape):
        hit = tree.ray_cast(Vector((top[i][0], top[i][1], 2 * line(back))), Vector((0, 0, -1)))
        if hit[0] is not None and (abs(y[i]) > 0.97 * half[i] or x[i] > front - 3 * k):
            roof[i] = hit[0].z if x[i] > front - 3 * k else max(hit[0].z, foot[i] - (5.5 + 18 * lace[i]) * k)
    top[..., 2] = np.minimum(top[..., 2], roof - 6.5 * k)
    top[..., 2] = soften(np.swapaxes(soften(top[..., 2], 1.2), 0, 1), 1.0).T
    low = (np.abs(a) > 0.6) & (top[..., 2] < rim + 1 * k) & (x < front)
    top[low] = keep_inside(top[low], tree, 2.5 * k)
    way = (x - edge) / np.maximum(np.cos(np.arctan(np.abs(np.gradient(top[..., 2], axis=0) / np.gradient(x, axis=0)))), 0.5)
    if pad:
        gap, beside, legs, notch, high = (q * k for q in pad)
        yy = np.abs(y)
        inside = np.minimum(np.minimum(way - gap, reach - yy - beside), legs - way)
        hole = np.minimum((way - notch) * 0.75, reach - 0 * yy - beside - 17 * k) - yy      # a V that is open to the toe
        s_ = np.clip(np.minimum(inside, -hole * 0.8) / (5 * k), 0, 1)
        top[..., 2] += high * s_ * s_ * (3 - 2 * s_)
    thin = thickness * k * np.sqrt(np.clip(1 - np.abs(np.linspace(-1, 1, across)) ** 14, 0, 1))
    zero = 0 * thin
    out = top[-1] - top[-3]
    out /= np.linalg.norm(out, axis=1)[:, None] + 1e-12
    below = [top[-1] + out * (thin * 0.5 * math.sin(t))[:, None] - np.c_[zero, zero, thin * 0.5 * (1 - math.cos(t))] for t in np.linspace(0, math.pi, 7)]
    below += [top[i] - np.c_[zero, zero, thin] for i in range(along - 2, -1, -4)]
    sheet = grid_mesh(name, top, material)
    if sum(q.normal.z * q.area for q in sheet.data.polygons) < 0:
        sheet.data.flip_normals()
    rear = grid_mesh(name + "_back", below, lining)
    if sum(q.normal.z * q.area for q in rear.data.polygons) > 0:
        rear.data.flip_normals()
    return [sheet, rear]


def keep_inside(points, tree, gap):
    """Move the points of an inner layer that go through the layer round it. tree: the BVHTree of that
    layer, with normals that look out. gap: the space that stays between the two."""
    from mathutils import Vector
    points = np.array(points, float)
    for i, q in enumerate(points):
        c, n = tree.find_nearest(Vector(q))[:2]
        if (Vector(q) - c).dot(n) > -gap:
            points[i] = (c - n * gap)[:]
    return points


def smoothstep(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def into_hole(path, start, end, shell, depth):
    """A lace path whose ends go into their holes: the last point goes along the surface normal into
    the upper. start, end: the place of the hole of that end, or None. Same space as the path. Returns
    (path, normals): give the normals to cord(), so that the lace lies flat on the steep sides."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromPolygons([(shell.matrix_world @ v.co)[:] for v in shell.data.vertices], [q.vertices[:] for q in shell.data.polygons])

    def at(q):
        hit = tree.find_nearest(Vector(q))
        n = np.array(hit[1])
        return np.array(hit[0]), n               # shoe() makes the normals look out
    path = np.asarray(path, float)
    many = {}
    for q in shell.data.polygons:
        for e in q.edge_keys:
            many[e] = many.get(e, 0) + 1
    edge = np.array([(shell.matrix_world @ shell.data.vertices[i].co)[:] for i in {i for e, c in many.items() if c == 1 for i in e}])
    lift = 0.27 * depth
    for hole, turn in ((start, 1), (end, -1)):
        if hole is None:
            continue
        # From the hole the lace follows the outside of the upper, goes over the rim, and then goes on.
        q = path[::turn]
        hole = np.asarray(hole, float)
        rim = edge[edge[:, 2] > hole[2]]
        gap = np.linalg.norm(q[: len(q) // 2, None, :2] - rim[None, :, :2], axis=2)
        # The shortest way: near the lace, and also near the hole. The lace must not run along the edge.
        a, b = np.unravel_index(np.argmin(gap + 0.8 * np.linalg.norm(rim - hole, axis=1)), gap.shape)
        over = rim[b] + [0, 0, lift * 1.3]
        up = [hole]
        for t in np.linspace(0, 1, 7)[1:-1]:
            c, n = at(hole * (1 - t) + over * t)
            up.append(c + n * lift)
        # After the edge, use only the points on the far side of it.
        inward = q[len(q) // 2, :2] - over[:2]
        inward = inward / np.linalg.norm(inward)
        past = (q[:, :2] - over[:2]) @ inward > 0.9 * depth
        on = q[int(np.argmax(past)):]
        half = len(on) // 2                  # tight from the edge: it does not fall into the gap beside the tongue
        on = np.vstack([taut(np.vstack([over, on[:half]])), on[half:]])
        path = np.vstack([hole, up, on])[::turn]
    normals = np.array([at(q)[1] for q in path])
    n0, n1 = normals[0], normals[-1]
    mean = normals[len(path) // 3: -(len(path) // 3)].mean(0) * [0.3, 0.3, 1]
    t = np.linspace(-1, 1, len(path))[:, None]
    normals = np.where(t < 0, n0, n1) * np.abs(t) ** 2 + mean * (1 - np.abs(t) ** 2)
    if start is not None:
        c, n = at(path[0])
        path, normals = np.vstack([c - n * depth, c + n * depth * 0.12, path[2:]]), np.vstack([normals[:1], normals[:1], normals[2:]])
    if end is not None:
        c, n = at(path[-1])
        path, normals = np.vstack([path[:-2], c + n * depth * 0.12, c - n * depth]), np.vstack([normals[:-2], normals[-1:], normals[-1:]])
    return path, normals


def ease(path, radius):
    """Make the sharp bends of a path round. A lace cannot fold in one point. The two ends stay.
    radius: about the size of the smallest bend, in the units of the path."""
    path = np.asarray(path, float)
    for _ in range(3):
        # Remove points where the path goes back over itself.
        d = np.diff(path, axis=0)
        long = np.linalg.norm(d, axis=1)
        d = d / (long[:, None] + 1e-12)
        back = np.r_[False, (d[1:] * d[:-1]).sum(1) < -0.6, False]
        if not back[2:-2].any():
            break
        back[:2] = back[-2:] = False
        path = path[~back]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    n = max(int(s[-1] / radius * 5), 24)
    t = np.linspace(0, s[-1], n + 1)
    q = np.stack([np.interp(t, s, path[:, c]) for c in range(3)], 1)
    base = q[0] + (q[-1] - q[0]) * (t / t[-1])[:, None]
    wave = q - base
    pad = np.vstack([-wave[1:][::-1], wave, -wave[:-1][::-1]])
    k = np.arange(-12, 13)
    w = np.exp(-(k / 4.0) ** 2 / 2)
    at = np.arange(n, 2 * n + 1)
    return base + sum(v * pad[np.clip(at + i, 0, len(pad) - 1)] for i, v in zip(k, w / w.sum()))


def lie_flat(path, shell, reach, normals, soft):
    """The normals for cord(), so that the flat side of a lace lies on the wall and turns over the edge.
    reach: (start, end) length on the outer side of shell. normals: for the part between, one for each point.
    soft: the length of the turn, about half the width of the lace."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromPolygons([(shell.matrix_world @ v.co)[:] for v in shell.data.vertices], [q.vertices[:] for q in shell.data.polygons])
    path, n = np.asarray(path, float), np.asarray(normals, float).copy()
    n /= np.linalg.norm(n, axis=1)[:, None]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    wall = (s < reach[0]) | (s[-1] - s < reach[1])
    for i in np.flatnonzero(wall):
        n[i] = tree.find_nearest(Vector(path[i]))[1]
    middle = np.flatnonzero(~wall)
    if len(middle) > 6:                          # near the edge the old normal is not reliable
        quarter = len(middle) // 4
        inner = middle[quarter: -quarter]
        for c in range(3):
            n[middle, c] = np.interp(middle, inner, n[inner, c])
    way = np.gradient(path, axis=0)
    way /= np.linalg.norm(way, axis=1)[:, None]
    step = s[-1] / (len(s) - 1)
    k = np.arange(-int(4 * soft / step) - 1, int(4 * soft / step) + 2)
    w = np.exp(-(k * step / soft) ** 2 / 2)
    at = np.arange(len(n))
    n = sum(v * n[np.clip(at + i, 0, len(n) - 1)] for i, v in zip(k, w / w.sum()))
    n -= way * (n * way).sum(1)[:, None]
    return n / (np.linalg.norm(n, axis=1)[:, None] + 1e-12)


def cord(name, path, material, width=8.0, height=3.8, around=16, steps=40, taper=True, normal=(0, 0, 1), square=0.8, tip=0.02, pinch=None, twist=None):
    """A flat lace or strap along a 3D path: a rounded section with closed ends.
    normal: the direction that its flat side looks at, or one direction for each point of the path.
    square: 1 = an oval section, 0.4 = a flat band with round edges.
    tip: size of the ends, 0 to 1. Use 0.6 for an end that goes into a hole.
    pinch: optional (start, end, length): the width at the two ends, 0 to 1, and how far this goes. A lace
        becomes narrow and thick where it goes into a hole. twist: optional angle in radians for each step.
    The second UV map, "Fabric", follows the cord in the units of the path: see fabric()."""
    path = np.asarray(path, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    at = np.linspace(0, s[-1], steps)
    p = np.stack([curve(np.c_[s, path[:, c]])(at) for c in range(3)], 1)
    t = np.gradient(p, axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    normal = np.asarray(normal, float)
    if normal.ndim == 2:                     # one normal for each point of the path
        normal = np.stack([np.interp(at, s, normal[:, c]) for c in range(3)], 1)
        normal /= np.linalg.norm(normal, axis=1)[:, None]
    side = np.cross(normal, t)
    flat = np.linalg.norm(side, axis=1)
    good = flat > 0.45                       # where the path goes straight down, keep the side of its neighbour
    if good.any():
        side = np.stack([np.interp(np.arange(steps), np.flatnonzero(good), (side[good] / flat[good, None])[:, c]) for c in range(3)], 1)
    side = soften(side / np.linalg.norm(side, axis=1)[:, None], 1.5)
    side -= (side * t).sum(1)[:, None] * t
    side /= np.linalg.norm(side, axis=1)[:, None]
    up = np.cross(t, side)
    a = np.linspace(0, 2 * np.pi, around, endpoint=False)
    wide = np.ones(steps)
    if pinch:
        near, far = 1 - smoothstep(at / pinch[2]), 1 - smoothstep((at[-1] - at) / pinch[2])
        wide = 1 - (1 - pinch[0]) * near - (1 - pinch[1]) * far
    if twist is not None:
        turn = np.interp(np.linspace(0, 1, steps), np.linspace(0, 1, len(twist)), twist)[:, None]
        side, up = side * np.cos(turn) + up * np.sin(turn), up * np.cos(turn) - side * np.sin(turn)
    c, d = np.cos(a), np.sin(a)
    c, d = np.sign(c) * np.abs(c) ** square, np.sign(d) * np.abs(d) ** square
    e = np.minimum(np.arange(steps), steps - 1 - np.arange(steps))
    fat = (tip + (1 - tip) * np.clip(e / 2.5, 0, 1) ** 0.5) if taper else np.ones(steps)
    rows = p[:, None] + fat[:, None, None] * (side[:, None] * (width / 2 * c)[None, :, None] * wide[:, None, None] + up[:, None] * (height / 2 * d)[None, :, None] * (wide ** -0.55)[:, None, None])
    o = grid_mesh(name, rows, material, True)
    ring = np.r_[0, np.cumsum(np.hypot(np.diff(np.r_[width / 2 * c, width / 2 * c[0]]), np.diff(np.r_[height / 2 * d, height / 2 * d[0]])))]
    layer = o.data.uv_layers.new(name="Fabric", do_init=False)
    uvs = []
    for i in range(steps - 1):               # the same order as the faces of grid_mesh()
        for j in range(around):
            uvs += [(ring[j], at[i]), (ring[j + 1], at[i]), (ring[j + 1], at[i + 1]), (ring[j], at[i + 1])]
    layer.data.foreach_set("uv", np.array(uvs).ravel())
    o.data.uv_layers.active_index = 0
    return _outward(o)


def eyelets(name, places, shell, material, size=0.0048, shift=0.0011, lift=0.0002, around=28, rings=6):
    """The dark holes that laces go into, as one object. Without them a lace ends on the surface and looks
    like a strip that someone cut. places: the holes, as given to into_hole(), in metres.
    size: diameter. shift: how far the hole goes on past the end of the lace, so that you see its dark edge.
    Give a dark, rough material. Call it after settle()."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromPolygons([(shell.matrix_world @ v.co)[:] for v in shell.data.vertices], [q.vertices[:] for q in shell.data.polygons])
    verts, faces = [], []
    for place in places:
        c, n = tree.find_nearest(Vector(place))[:2]
        down = Vector((0, 0, -1)) - n * -n.z                # along the surface, away from the lace
        down = down.normalized() if down.length > 1e-6 else n.orthogonal().normalized()
        side = n.cross(down)
        c = c + down * shift
        first = len(verts)
        for r in range(rings + 1):
            for a in np.linspace(0, 2 * math.pi, around, endpoint=False):
                q, m = tree.find_nearest(c + (side * math.cos(a) + down * math.sin(a) * 1.12) * (size / 2 * r / rings))[:2]
                verts.append((q + m * lift)[:])
        for r in range(rings):
            for j in range(around):
                a, b = first + r * around + j, first + r * around + (j + 1) % around
                faces.append((a, a + around, b + around, b))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(material)
    o = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(o)
    for q in mesh.polygons:
        q.use_smooth = True
    if sum((q.normal.dot(tree.find_nearest(q.center)[1])) * q.area for q in mesh.polygons) < 0:
        mesh.flip_normals()
    return o


def settle(ropes, colliders, steps=260, gravity=0.00002, seed=1):
    """Let laces, cords and straps fall into place: a small physics simulation (position based dynamics,
    Mueller and others 2007). It runs one time, during the build. The result is an ordinary shape.

    ropes: a list of dicts. path: points (n, 3). width, height: of the flat band. slack: how much longer
        than its path it is, 0.02 = 2 %. hold: indexes of the points that do not move. above, below: indexes of
        points that are on the outer or the inner side of the first collider. The default is found from the start. layer: a rope with a higher layer stays on top.
        grip: 0 to 1, how much the rope stays in its place seen from above. A lace that is tight does not slide.
    colliders: objects that the ropes lie on. Their normals must look out. At each crossing, the rope that is higher at the start stays on top.
    Returns the new paths."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    trees = [BVHTree.FromPolygons([(o.matrix_world @ v.co)[:] for v in o.data.vertices], [q.vertices[:] for q in o.data.polygons]) for o in colliders]
    p = np.vstack([q["path"] for q in ropes]).astype(float)
    size = [len(q["path"]) for q in ropes]
    first = np.r_[0, np.cumsum(size)]
    who = np.repeat(np.arange(len(ropes)), size)
    wide, high = (np.repeat([q[k] for q in ropes], size) for k in ("width", "height"))
    free = np.ones(len(p))
    for q, i in zip(ropes, first):
        free[[i + (h if h >= 0 else len(q["path"]) + h) for h in q["hold"]]] = 0
    a = np.array([i for i in range(len(p) - 1) if who[i] == who[i + 1]])
    slack = np.repeat([q.get("slack", 0.02) for q in ropes], size)
    rest = np.linalg.norm(p[a + 1] - p[a], axis=1) * (1 + slack[a])
    b = np.array([i for i in range(len(p) - 2) if who[i] == who[i + 2]])
    scale = float(np.mean(high))
    step_of = np.repeat([np.linalg.norm(np.diff(q["path"], axis=0), axis=1).mean() for q in ropes], size)

    def side_of(i, tree):
        c, n = tree.find_nearest(Vector(p[i]))[:2]
        return c, n, (Vector(p[i]) - c).dot(n)
    on = [[side_of(i, t)[2] > -0.35 * scale for i in range(len(p))] for t in trees]
    for key, value in (("below", False), ("above", True)):
        for q, i in zip(ropes, first):
            for h in q.get(key, ()):
                on[0][i + (h if h >= 0 else len(q["path"]) + h)] = value
    layer = [q.get("layer", 0) for q in ropes]
    grip = np.repeat([q.get("grip", 0.12) for q in ropes], size) * free
    start = p.copy()
    side_wall = np.zeros(len(p), bool)       # there a push up or down would fold the lace
    for q, a0 in zip(ropes, first):
        for h in q.get("above", ()):
            side_wall[a0 + (h if h >= 0 else len(q["path"]) + h)] = True
    i, j = np.nonzero((who[:, None] < who[None]) & ~side_wall[:, None] & ~side_wall[None])
    old = p.copy()
    top = {}                                 # crossing of two ropes -> which one is higher
    for step in range(steps):
        speed = (p - old) * 0.92
        old = p.copy()
        p = p + (speed + [0, 0, -gravity * scale * 400]) * free[:, None]
        for turn in range(14):
            for even in (0, 1):
                k = a[even::2]
                d = p[k + 1] - p[k]
                far = np.linalg.norm(d, axis=1) + 1e-12
                w0, w1 = free[k], free[k + 1]
                move = d * ((far - rest[even::2]) / far / np.maximum(w0 + w1, 1e-9))[:, None]
                p[k] += move * w0[:, None]
                p[k + 1] -= move * w1[:, None]
            # A band resists a sharp bend.
            middle = (p[b] + p[b + 2]) / 2 - p[b + 1]
            np.add.at(p, b + 1, middle * 0.10 * free[b + 1][:, None])
            if turn % 5 == 4:
                d = p[j] - p[i]
                flat = np.hypot(d[:, 0], d[:, 1]) + 1e-12
                near = np.flatnonzero((flat < 0.42 * (wide[i] + wide[j])) & (np.abs(d[:, 2]) < 4 * scale))
                # A band is wide across its way and short along it: the end of a wide label is not a circle.
                way = np.zeros((len(p), 2))
                way[1:-1] = p[2:, :2] - p[:-2, :2]
                way[first[:-1]], way[first[1:] - 1] = p[first[:-1] + 1, :2] - p[first[:-1], :2], p[first[1:] - 1, :2] - p[first[1:] - 2, :2]
                way /= np.linalg.norm(way, axis=1)[:, None] + 1e-12
                to = d[near, :2] / flat[near, None]
                size_to = lambda q: 0.42 * wide[q] * np.abs(to[:, 0] * way[q, 1] - to[:, 1] * way[q, 0]) + 0.6 * step_of[q] * np.abs((to * way[q]).sum(1))
                hit = near[flat[near] < size_to(i[near]) + size_to(j[near])]
                for h in hit:
                    m, n = i[h], j[h]
                    pair = (who[m], who[n], (m - first[who[m]]) // 10, (n - first[who[n]]) // 10)
                    sign = np.sign(layer[pair[1]] - layer[pair[0]]) or top.setdefault(pair, 1 if d[h, 2] >= 0 else -1)
                    need = 0.5 * (high[m] + high[n]) - sign * (p[n, 2] - p[m, 2])
                    total = free[m] + free[n]
                    if need > 0 and total:
                        p[m, 2] -= sign * need * free[m] / total * 0.6
                        p[n, 2] += sign * need * free[n] / total * 0.6
        p[:, :2] += (start[:, :2] - p[:, :2]) * grip[:, None]
        for tree, above in zip(trees, on):
            for m in np.flatnonzero(free):
                if above[m]:
                    c, n, gap = side_of(m, tree)
                    beside = (Vector(p[m]) - c - n * gap).length       # the free edge of an open surface is not a wall
                    if gap < 0.55 * high[m] and gap > -6 * scale and beside < 0.7 * high[m]:
                        p[m] += np.array(n) * (0.55 * high[m] - gap)
                        old[m] = old[m] * 0.4 + p[m] * 0.6         # friction
    return [p[first[m]:first[m + 1]] for m in range(len(ropes))]


def taut(path):
    """A lace is tight: between its two ends it touches only the highest places. Path in world space."""
    path = np.asarray(path, float).copy()
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path[:, :2], axis=0), axis=1))]
    keep = []
    for i in range(len(path)):
        while len(keep) > 1 and (path[keep[-1], 2] - path[keep[-2], 2]) * (s[i] - s[keep[-1]]) <= (path[i, 2] - path[keep[-1], 2]) * (s[keep[-1]] - s[keep[-2]]):
            keep.pop()
        keep.append(i)
    path[:, 2] = soften(np.interp(s, s[keep], path[keep, 2]), len(path) / 16)
    return path


def bumper(info, material, half_low, half_high, top, lift, name="bumper"):
    """The rubber of the outsole that comes up over the toe: a panel on the surface of a shoe().
    half_low, half_high: half width at the ground and at its top edge. top: its height above the
    ground side of the toe. lift: how far it is in front of the surface. Same unit as shoe()."""
    p = info["P"]
    tip = int(np.argmax(info["x"]))
    n = p.shape[1]
    span = 45
    cols = (np.arange(-span, span + 1) + tip) % n
    q = p[:, cols]
    y0 = q[0, span, 1]
    across, up = np.linspace(-1, 1, 25), np.linspace(0, 1, 18)
    base = q[0, span, 2] + top * 0.15
    rows = np.zeros((len(up), len(across), 3))
    for i, t in enumerate(up):
        z = base + top * 0.85 * t
        ring = np.array([[np.interp(z, np.maximum.accumulate(q[:, c, 2]), q[:, c, a]) for a in (0, 1)] for c in range(q.shape[1])])
        half = (half_low + (half_high - half_low) * t ** 0.8) * (1 - 0.4 * max(0, (t - 0.72) / 0.28) ** 2.5)     # round top corners
        y = ring[:, 1] - y0
        order = np.argsort(y)
        rows[i, :, 1] = y0 + across * half
        rows[i, :, 0] = np.interp(across * half, y[order], ring[order, 0])
        rows[i, :, 2] = z
    rows = soften(rows, 1.0)
    du, dv = np.gradient(rows, axis=1), np.gradient(rows, axis=0)
    nor = np.cross(du, dv)
    nor /= np.linalg.norm(nor, axis=-1, keepdims=True) + 1e-12
    if nor[..., 0].mean() < 0:
        nor = -nor
    a, b = np.meshgrid(across, up)
    e = np.minimum(np.minimum(1 - np.abs(a), 1 - b) * half_low, 3 * lift) / (1.2 * lift)     # rounded edge
    e = np.sqrt(np.clip(1 - (1 - np.clip(e, 0, 1)) ** 2, 0, 1))
    return _outward(grid_mesh(name, rows + nor * (lift * (2 * e - 1))[..., None], material))
