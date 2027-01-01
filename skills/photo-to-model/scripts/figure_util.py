"""A person or a character: pose a body to a picture, then make clothes, boots and hair on it (skill v0.11).

Part of the 2dto3D photo-to-model skill. MIT licence. Run your figure.py with the `photo.run` command of doctor.py. It
needs numpy, scipy and scikit-image, so it does not run in Blender. build.py then reads the parts with load_figure().
First make rest.npz with figure_body.py.

All lengths are in metres, at the size of the model. X is right in the picture, Y is back, Z is up, the front looks to -Y.
"L" is the left side of the figure, and it is at the RIGHT of a picture from the front. Example, for a figure of 0.2 m:

    from figure_util import *
    view = View(px_per_metre=4200, origin=(512, 980), elevation=8)      # the picture: scale, the point (0, 0, 0), camera
    fig = Figure("rest.npz")
    fig.pose(view, height=.19, hip=(510, 560), pelvis=(0, 0, 0), chest=(0, -3, 0), head=(10, 0, 0),
             arms={"L": dict(elbow=(640, 420), wrist=(700, 520), hand=(715, 580)), "R": dict(...)},
             legs={"L": dict(knee=(560, 760), ankle=(570, 930)), "R": dict(...)})
    fig.look("pose.png", photo="photo.png")                              # correct the pose before you make clothes
    shirt = Cloth(fig, ends={"arm.L": .8, "arm.R": .8, "neck": 1.05}, hem=-.1, gap=.0022, cell=.0006)
    shirt.fold(view, front=[[(480, 420), (500, 470), (490, 520)]], width=.0018, depth=.0006)
    fig.add("Shirt", shirt.mesh())
    fig.add("Side panel left", shirt.patch("trunk", [(60, .1), (110, .1), (110, .8), (60, .8)], thickness=.0004))
    fig.add("Cuff left", shirt.band("arm.L", .76, width=.004, thickness=.0008))
    fig.hide(shirt)
    fig.save("parts.npz")

A place on the body is (limb, t). "arm.L": 0 = shoulder, 1 = elbow, 2 = wrist. "leg.L": 0 = hip, 1 = knee, 2 = ankle.
"trunk": 0 = base of the spine, 1 = base of the neck. "neck": 1 = base of the neck, 2 = base of the skull.
Start with cell = height / 180 to judge the shape. Use height / 330 for the last round. Make one part at a time.
"""
import math

import numpy as np

CHAIN = {"arm.L": ("upperarm01.L", "lowerarm01.L", "wrist.L"), "arm.R": ("upperarm01.R", "lowerarm01.R", "wrist.R"),
         "leg.L": ("upperleg01.L", "lowerleg01.L", "foot.L"), "leg.R": ("upperleg01.R", "lowerleg01.R", "foot.R"),
         "trunk": ("spine05", "spine03", "neck01"), "neck": ("neck01", "head")}
OWN = {"arm": ("upperarm", "lowerarm", "wrist", "finger", "metacarpal"), "leg": ("upperleg", "lowerleg"), "foot": ("foot", "toe"),
       "trunk": ("root", "pelvis", "spine", "breast", "clavicle", "shoulder"), "neck": ("neck",)}
LIMBS = ("arm.L", "arm.R", "leg.L", "leg.R", "foot.L", "foot.R", "trunk", "neck", "head")


def unit(v):
    v = np.asarray(v, float)
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def turn(axis, degrees):
    """The rotation matrix around an axis."""
    a, t = unit(axis), math.radians(degrees)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(t) * k + (1 - math.cos(t)) * k @ k


def _align(a, b):
    c = np.cross(unit(a), unit(b))
    s = np.linalg.norm(c)
    return np.eye(3) if s < 1e-9 else turn(c, math.degrees(math.atan2(s, unit(a) @ unit(b))))


def _frame(d, n):
    d = unit(d)
    n = unit(n - d * (np.asarray(n, float) @ d))
    return np.stack([d, n, np.cross(d, n)], 1)


def _step(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def both(a, b, soft):
    """Both shapes, with a rounded joint."""
    h = np.clip(.5 + .5 * (b - a) / soft, 0, 1)
    return b + (a - b) * h - soft * h * (1 - h)


def only(a, b, soft):
    """Only the space that is in both shapes."""
    return -both(-a, -b, soft)


def smooth_line(points, n=60):
    """A smooth line through points of 2, 3 or more numbers. It does not overshoot."""
    from scipy.interpolate import PchipInterpolator
    p = np.asarray(points, float)
    if len(p) < 3:
        return p[0] + (p[-1] - p[0]) * np.linspace(0, 1, n)[:, None]
    k = min(3, p.shape[1])
    t = np.r_[0, np.cumsum(np.maximum(np.linalg.norm(np.diff(p[:, :k], axis=0), axis=1), 1e-9))]
    return PchipInterpolator(t / t[-1], p)(np.linspace(0, 1, n))


def polygon(outline, x, y):
    """Distance to a closed outline: negative inside."""
    q = np.asarray(outline, float)
    far, inside = np.full(x.shape, 1e9), np.zeros(x.shape, bool)
    for (x0, y0), (x1, y1) in zip(q, np.roll(q, -1, 0)):
        ex, ey = x1 - x0, y1 - y0
        t = np.clip(((x - x0) * ex + (y - y0) * ey) / (ex * ex + ey * ey + 1e-18), 0, 1)
        far = np.minimum(far, np.hypot(x - x0 - t * ex, y - y0 - t * ey))
        if y1 != y0:
            inside ^= ((y0 > y) != (y1 > y)) & (x < ex * (y - y0) / ey + x0)
    return np.where(inside, -far, far)


class View:
    """The camera of the picture, far away. origin: the pixel of the point (0, 0, 0). Azimuth and elevation as in round.py."""

    def __init__(self, px_per_metre, origin, elevation=0.0, azimuth=0.0):
        a, e = math.radians(azimuth), math.radians(elevation)
        self.k, self.o = px_per_metre, origin
        self.to_camera = np.array([math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)])
        self.right = np.array([math.cos(a), math.sin(a), 0])
        self.up = np.cross(self.to_camera, self.right)

    def point(self, px, py, near=0.0):
        """A pixel -> a point. near: metres toward the camera."""
        return self.right * (px - self.o[0]) / self.k + self.up * (self.o[1] - py) / self.k + self.to_camera * near

    def pixel(self, p):
        """Points -> (px, py, metres toward the camera)."""
        p = np.asarray(p, float)
        return p @ self.right * self.k + self.o[0], self.o[1] - p @ self.up * self.k, p @ self.to_camera


class Figure:
    def __init__(self, path):
        d = np.load(path)
        self.rest, self.quads, self.uv, self.eye, self.wt = d["v"], d["q"], d["uv"], d["eye"], d["wt"]
        self.bones = [str(b) for b in d["bones"]]
        self.at = {b: i for i, b in enumerate(self.bones)}
        self.rest_head, self.rest_tail, self.parent = d["head"], d["tail"], d["parent"]
        self.smile = d["smile"] if "smile" in d.files else None  # from cartoon_head()
        self.parts, self.marked, self.hidden = {}, {}, np.zeros(len(self.rest), bool)

    # ------------------------------------------------------------ pose
    def pose(self, view, height, hip, arms, legs, pelvis=(0, 0, 0), chest=(0, 0, 0), head=(0, 0, 0), sizes=None, floor=0.0):
        """Put the joints of the body on the joints in the picture.
        height: of the standing body, sole to crown, in metres. The pose changes the height of the figure, not this number.
        hip: the pixel of the base of the spine. pelvis, chest, head: (turn, nod, lean) in degrees. turn: + looks to the left of
        the picture. nod: + looks down. lean: + moves the top to the right of the picture.
        Each angle is from the picture, and not from the part below it.
        arms: elbow, wrist, hand (the pixel of the end of the middle finger). Optional: elbow_near, wrist_near (True: the joint is
        nearer to the camera than the joint before it), lift (degrees: raises the shoulder), palm (the direction that the
        palm looks to, a vector), fingers {1..5: (spread, curl)} in degrees, 1 = thumb.
        spread: + moves a finger to the right of the picture, on the two hands. Use the opposite sign for the other hand.
        legs: knee, ankle. Optional: knee_near (default True), ankle_near (default False). If a joint is far
        from its pixel, try the other value of near. toes (degrees: + turns the toes out),
        raised (True: this foot is in the air).
        sizes: length factors, for a stylized figure: torso, neck, head, arm, hand, leg, or one side only, such as "leg.R".
        floor: the height of the soles. It prints how far each joint is from its pixel."""
        z, c = dict(sizes or {}), self.rest
        scale = height / (c[:, 2].max() - c[:, 2].min())
        size = lambda name, side="": z.get(f"{name}.{side}", z.get(name, 1.0)) * scale
        H, T = self.rest_head, self.rest_tail
        R, S, pos = {}, {}, {}
        bone_length = lambda a, b: np.linalg.norm(H[self.at[b]] - H[self.at[a]])
        sag = lambda a: turn((0, 0, 1), -a[0]) @ turn((1, 0, 0), a[1]) @ turn((0, 1, 0), a[2])
        mix = lambda a, b, t: [x * (1 - t) + y * t for x, y in zip(a, b)]

        def place(n):
            if n not in pos:
                p = self.bones[self.parent[self.at[n]]]
                pos[n] = pos[p] + R[p] @ ((H[self.at[n]] - H[self.at[p]]) * S[p])

        def put(n, r, s=None):
            place(n)
            R[n], S[n] = r, s or S[self.bones[self.parent[self.at[n]]]]

        def reach(start, pixel, length, near, what):
            v = view.point(*pixel) - start
            v = v - view.to_camera * (v @ view.to_camera)
            n = np.linalg.norm(v)
            if n >= length:
                if what and n > 1.03 * length:
                    print(f"{what}: too short for the picture. It needs {n / length:.2f} times its length: use sizes=.")
                return start + v / n * length
            if what and n < .93 * length:
                print(f"{what}: it goes {math.degrees(math.acos(n / length)):.0f} degrees to or from the camera. If it is flat in the picture, use {n / length:.2f} in sizes=.")
            return start + v + view.to_camera * (1 if near else -1) * math.sqrt(length * length - n * n)

        def aim(n, to, child, s, twist=0):
            place(n)
            up = R[self.bones[self.parent[self.at[n]]]]
            r = _align(up @ (H[self.at[child]] - H[self.at[n]]), to - pos[n]) @ up
            R[n], S[n] = (turn(to - pos[n], twist) @ r if twist else r), s

        ankles, R["root"], S["root"] = {}, sag(pelvis), scale
        pos["root"] = view.point(*hip) - R["root"] @ ((H[self.at["spine05"]] - H[self.at["root"]]) * scale)
        for i, n in enumerate(("spine05", "spine04", "spine03", "spine02", "spine01")):
            put(n, sag(mix(pelvis, chest, (i + 1) / 5)), size("torso"))
        for i, n in enumerate(("neck01", "neck02", "neck03")):
            put(n, sag(mix(chest, head, (i + 1) / 4)), size("neck"))
        put("head", sag(head), size("head"))
        for s in "LR":
            a, side = arms[s], 1 if s == "L" else -1
            u, l, w = CHAIN["arm." + s]
            lift, k = -side * a.get("lift", 0), size("arm", s)
            put("clavicle." + s, turn((0, 1, 0), lift) @ R["spine01"], size("torso"))
            put("shoulder01." + s, turn((0, 1, 0), lift * 1.6) @ R["spine01"], size("torso"))
            place(u)
            aim(u, reach(pos[u], a["elbow"], bone_length(u, l) * k, a.get("elbow_near", True), f"upper arm {s}"), l, k, a.get("twist", 0))
            put("upperarm02." + s, R[u])
            place(l)
            wrist = reach(pos[l], a["wrist"], bone_length(l, w) * k, a.get("wrist_near", True), f"lower arm {s}")
            aim(l, wrist, w, k)
            hand = view.point(*a["hand"]) - view.point(*a["wrist"])
            middle = (H[self.at["finger3-1." + s]] + H[self.at["finger4-1." + s]]) / 2 - H[self.at[w]]
            across = np.cross(H[self.at["finger5-1." + s]] - H[self.at["finger2-1." + s]], middle) * side
            back = np.asarray(a["palm"], float) if "palm" in a else R[l] @ across
            turned = _frame(hand, back) @ _frame(middle, across).T
            # The lower arm takes the turn of the hand in two steps, so that the wrist does not look like a twisted cloth.
            d = unit(wrist - pos[l])
            best = max(range(-180, 180, 3), key=lambda q: np.trace((turn(d, q) @ R[l]).T @ turned))
            base = R[l]
            R[l] = turn(d, best * .25) @ base
            put("lowerarm02." + s, turn(d, best * .75) @ base)
            put(w, turned, size("hand", s))
            out = _frame(hand, back)[:, 1]
            for n in self.bones:
                if n.endswith("." + s) and n.startswith("metacarpal"):
                    put(n, turned)
                if n.endswith("." + s) and n.startswith("finger"):
                    spread, curl = a.get("fingers", {}).get(int(n[6]), (0, 12))
                    j, p = int(n[8]), self.bones[self.parent[self.at[n]]]
                    before = turn(out, spread) @ turned if j == 1 else R[p]
                    b = n if j == 1 else p
                    axis = np.cross(out, before @ (T[self.at[b]] - H[self.at[b]]))
                    put(n, turn(axis, -curl * (.6, 1, .7)[j - 1]) @ before)
            g = legs[s]
            t, k_, f = CHAIN["leg." + s]
            put("pelvis." + s, R["root"])
            place(t)
            k = size("leg", s)
            knee = reach(pos[t], g["knee"], bone_length(t, k_) * k, g.get("knee_near", True), f"upper leg {s}")
            aim(t, knee, k_, k)
            put("upperleg02." + s, R[t])
            place(k_)
            ankles[s] = (k_, f, k, bone_length(k_, f) * k)
        # A flat picture does not say which foot is nearer. Both soles stand on one floor, unless a foot is "raised".
        at = {s: list(legs[s]["ankle"]) for s in "LR"}
        find = lambda s: reach(pos[ankles[s][0]], at[s], ankles[s][3], legs[s].get("ankle_near", False), "")
        low = min("LR", key=lambda s: find(s)[2] + (9 if legs[s].get("raised") else 0))
        for s in "LR":
            k_, f, k, long = ankles[s]
            if s != low and not legs[s].get("raised"):
                for _ in range(40):
                    at[s][1] += (find(s)[2] - find(low)[2]) * view.k * .6
            aim(k_, reach(pos[k_], at[s], long, legs[s].get("ankle_near", False), f"lower leg {s}"), f, k)
            put("lowerleg02." + s, R[k_])
            put(f, turn((0, 0, 1), (1 if s == "L" else -1) * legs[s].get("toes", 10)))
        for n in self.bones:  # the face and the toes
            if n not in R:
                put(n, R[self.bones[self.parent[self.at[n]]]])
        v = np.zeros_like(c)
        for n, i in self.at.items():
            w = self.wt[:, i]
            m = w > 0
            v[m] += w[m, None] * ((c[m] - H[i]) * S[n] @ R[n].T + pos[n])
        self.view, self.turned = view, R
        self.unit = height / 836.0  # all standard sizes in this file are for a body of 836 units
        self.head = np.array([pos[n] for n in self.bones])
        self.tail = np.array([pos[n] + R[n] @ ((T[i] - H[i]) * S[n]) for n, i in self.at.items()])
        shift = floor - v[self._own("foot.L") | self._own("foot.R")][:, 2].min()
        for a in (v, self.head, self.tail):
            a[:, 2] += shift
        self.v, self.shift = v, shift
        view.o = (view.o[0], view.o[1] + shift * view.up[2] * view.k)
        self._ready()
        for limb, asked in (("arm", arms), ("leg", legs)):
            for s in "LR":
                for joint, bone in zip(("elbow", "wrist") if limb == "arm" else ("knee", "ankle"), CHAIN[f"{limb}.{s}"][1:]):
                    x, y, _ = view.pixel(self.head[self.at[bone]])
                    print(f"{joint} {s}: {math.hypot(x - asked[s][joint][0], y - asked[s][joint][1]):.0f} pixels from the picture")
        low = [v[self._own("foot." + s)][:, 2].min() - floor for s in "LR"]
        print(f"soles above the floor: left {low[0] * 1000:.1f} mm, right {low[1] * 1000:.1f} mm")
        if abs(shift * view.k) > 12:
            print(f"The floor of the figure is {abs(shift * view.k):.0f} pixels {'above' if shift < 0 else 'below'} the origin of the view. Compare the feet with the picture. If they are wrong, change the leg or torso in sizes=.")

    def _own(self, limb):
        side = limb[-2:] if limb[-2:] in (".L", ".R") else ""
        return self.wt[:, [i for i, b in enumerate(self.bones) if b.startswith(OWN[limb.split(".")[0]]) and b.endswith(side)]].sum(1) > .5

    def _ready(self):
        """The skin as many points with normals, and the limb of each point."""
        from scipy.spatial import cKDTree
        q, v = self.quads[~self.eye[self.quads[:, 0]]], self.v
        n, p = np.zeros_like(v), v[q]
        f = np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 1])
        for k in range(4):
            np.add.at(n, q[:, k], f)
        n = unit(n)
        limb = np.full(len(v), LIMBS.index("head"))
        for i, name in enumerate(LIMBS[:-1]):
            limb[self._own(name)] = i
        s = np.array([(a, b) for a in (1 / 6, .5, 5 / 6) for b in (1 / 6, .5, 5 / 6)])
        w = np.stack([(1 - s[:, 0]) * (1 - s[:, 1]), s[:, 0] * (1 - s[:, 1]), s[:, 0] * s[:, 1], (1 - s[:, 0]) * s[:, 1]], 1)
        self.normal, self.limb = n, limb
        self.skin = np.einsum("sk,fkd->fsd", w, v[q]).reshape(-1, 3)
        self.skin_normal = unit(np.einsum("sk,fkd->fsd", w, n[q]).reshape(-1, 3))
        self.skin_limb = np.repeat(limb[q[:, 0]], len(s))
        hand = self.wt[:, [i for i, b in enumerate(self.bones) if b.startswith(("wrist", "metacarpal", "finger"))]].sum(1) > .5
        self.skin_hand = np.repeat(hand[q].mean(1) > .5, len(s))
        self.tree = cKDTree(self.skin)

    # ------------------------------------------------------------ places
    def line(self, limb, n=121):
        """The middle line of a limb: (t values, points)."""
        c = CHAIN[limb]
        p = np.array([self.head[self.at[b]] for b in c])
        t = np.linspace(0, len(p) - 1, n)
        q = np.stack([np.interp(t, np.arange(len(p)), p[:, k]) for k in range(3)], 1)
        if limb == "trunk":  # a corner at a joint would show in the edge of a panel
            from scipy.ndimage import gaussian_filter1d
            wide = n // 6
            q = np.concatenate([2 * q[0] - q[wide:0:-1], q, 2 * q[-1] - q[-2:-wide - 2:-1]])
            q = gaussian_filter1d(q, wide / 2.5, axis=0)[wide:-wide]
        return (t / 2 if limb == "trunk" else t + 1 if limb == "neck" else t), q

    def place(self, limb, t):
        """(point, direction to the end of the limb) at the place t. t can be a little below or above the limb."""
        ts, p = self.line(limb)
        d = unit(np.gradient(p, axis=0))
        i = int(np.clip(np.searchsorted(ts, t), 0, len(ts) - 1))
        step = np.linalg.norm(p[-1] - p[0]) / (ts[-1] - ts[0])
        i2 = int(np.clip(i, 3, len(ts) - 4))
        return p[i] + d[i2] * (t - ts[i]) * step, d[i2]

    def around(self, limb, p):
        """Points -> (degrees around the limb, t). points: (n, 3). 0 = the front of the chest as pose() turned it, + goes to the
        left side of the figure. For an arm or a leg, 0 is the side that looks to the front. A button band is near 0: if it is more than
        15 degrees away in the picture, the turn of the chest is wrong."""
        from scipy.spatial import cKDTree
        ts, c = self.line(limb)
        d = unit(c[-1] - c[0])
        step = np.linalg.norm(np.diff(c, axis=0), axis=1).mean()
        i = cKDTree(c).query(p)[1]
        way = unit(np.gradient(c, axis=0))[i]
        end = (i == 0) | (i == len(c) - 1)
        along = np.clip(((p - c[i]) * way).sum(1) / step, np.where(end, -40, -.5), np.where(end, 40, .5))
        t = ts[i] + along * (ts[1] - ts[0])
        turned = self.turned["spine02" if limb in ("trunk", "neck") else CHAIN[limb][0]]
        front = -turned[:, 1]
        front = unit(front - d * (front @ d))
        left = np.cross(front, d)
        left = left if left @ turned[:, 0] > 0 else -left
        o = p - c[i] - way * ((p - c[i]) * way).sum(1)[:, None]
        return np.degrees(np.arctan2(o @ left, o @ front)), t

    def on_skin(self, px, py):
        """The point and the normal of the skin at a pixel of the picture."""
        x, y, near = self.view.pixel(self.skin)
        m = np.hypot(x - px, y - py) < 6 + self.unit * 4 * self.view.k
        if not m.any():
            raise ValueError(f"The figure is not at the pixel {px}, {py}.")
        i = np.flatnonzero(m)[near[m].argmax()]
        return self.skin[i], self.skin_normal[i]

    # ------------------------------------------------------------ parts
    def add(self, name, mesh, uv=None):
        """Keep a part. mesh: (points, triangles). uv: one pair for each corner of each triangle, from cloth.uv() or hair.mesh()."""
        v, t = mesh
        self.parts[name] = (np.asarray(v, np.float32), np.asarray(t, np.int32), uv)
        print(f"{name}: {len(t)} triangles")

    def mark(self, name, value):
        """Keep a place for build.py: a button, a buckle, the middle of an eye. Read it there with marks(). value: numbers
        only. For face(): for name, place in fig.face().items(): fig.mark("face." + name, place)."""
        self.marked[name] = np.asarray(value, float)

    def face(self):
        """Places on the face for glasses, a mask or a hat: eye.L, eye.R, ear.L, ear.R, nose (between the eyes, on the skin), top (of the
        skull), and the directions left, front and up of the head."""
        R, o = self.turned["head"], self.head[self.at["head"]]
        h = (self.v - o) @ R
        m = (self.limb == LIMBS.index("head")) & ~self.eye
        out = {"left": R[:, 0], "front": -R[:, 1], "up": R[:, 2]}
        eyes = {s: (self.head[self.at["eye." + s]] - o) @ R for s in "LR"}
        z = (eyes["L"][2] + eyes["R"][2]) / 2
        level = m & (np.abs(h[:, 2] - z) < 4 * self.unit)
        between = level & (np.abs(h[:, 0]) < 4 * self.unit)
        at = {"eye.L": eyes["L"], "eye.R": eyes["R"], "nose": (0, h[between, 1].min(), z), "top": (0, h[m][h[m][:, 2].argmax(), 1], h[m, 2].max())}
        for s, k in (("L", 1), ("R", -1)):
            wide = (h[level, 0] * k).max()
            at["ear." + s] = (k * wide, h[level][(h[level, 0] * k).argmax(), 1], z)
        return out | {n: o + R @ np.asarray(p, float) for n, p in at.items()}

    def look(self, path, photo=None, parts=None, head=False):
        """A quick picture, without Blender (about 5 seconds): the body and the parts so far over the photo, then from the front, the
        left, the back and the right. photo: the picture that the pixels of pose() come from. parts: names, or all of them. Use it
        after pose(), before you make clothes, and after each part. head=True: the head alone and large, from the front, the front left,
        the left and the back (about 10 seconds)."""
        from PIL import Image
        q = self.quads[~self.hidden[self.quads].any(1)]
        items = [(self.v, np.r_[q[:, :3], q[:, [0, 2, 3]]], (222, 180, 152))]
        tones = [(196, 84, 72), (84, 120, 176), (96, 150, 104), (190, 150, 70), (120, 110, 130)]
        for i, (name, (v, t, _)) in enumerate((n, p) for n, p in self.parts.items() if parts is None or n in parts):
            items.append((v.astype(float), t, tones[i % 5]))
        for name, rows in self.marked.items():  # a collar is a mark until build.py makes it
            if rows.ndim == 3 and rows.shape[2] == 3 and min(rows.shape[:2]) >= 8 and (parts is None or name in parts):
                i, j = np.meshgrid(np.arange(rows.shape[0] - 1), np.arange(rows.shape[1] - 1), indexing="ij")
                a, w = (i * rows.shape[1] + j).ravel(), rows.shape[1]
                items.append((rows.reshape(-1, 3), np.r_[np.c_[a, a + 1, a + w + 1], np.c_[a, a + w + 1, a + w]], tones[2]))
        size = 700

        def draw(view, place, wide, high):
            points, colours = [], []
            light = unit(view.to_camera - .7 * view.right + .7 * view.up)
            for v, t, tone in items:
                if head:                                                       # only what is in the picture
                    x, y, _ = view.pixel(v[t].mean(1))
                    t = t[(np.abs((x - place[1]) * place[0] - wide / 2) < .6 * wide) & (np.abs((y - place[2]) * place[0] - high / 2) < .6 * high)]
                a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
                n = np.cross(b - a, c - a)
                double = np.linalg.norm(n, axis=1)
                shade = .35 + .7 * np.clip(n @ light / np.maximum(double, 1e-15) * (np.sign(n @ view.to_camera) if tone == tones[2] else 1), 0, 1)
                many = np.clip(np.ceil(np.sqrt(double) * place[0] * view.k * (1.1 if head else 1.3)), 1, 40 if head else 16).astype(int)
                for k in np.unique(many):
                    m = many == k
                    for i in range(k + 1):
                        for j in range(k + 1 - i):
                            points.append((a[m] * i + b[m] * j + c[m] * (k - i - j)) / k)
                            colours.append(shade[m, None] * tone)
            x, y, near = view.pixel(np.concatenate(points))
            x, y = ((x - place[1]) * place[0]).astype(int), ((y - place[2]) * place[0]).astype(int)
            ok = np.flatnonzero((x >= 0) & (y >= 0) & (x < wide) & (y < high))
            ok = ok[np.argsort(near[ok])]
            out = np.full((high, wide, 3), -1.0)
            out[y[ok], x[ok]] = np.concatenate(colours)[ok]
            return out

        sheets = []
        if photo and not head:
            image = Image.open(photo).convert("RGBA")
            image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image).convert("RGB")
            k = size / image.height
            back = np.asarray(image.resize((round(image.width * k), size)), float)
            top = draw(self.view, (k, 0, 0), back.shape[1], size)
            sheets.append(np.where(top < 0, back, .45 * back + .55 * top))
        every = self.skin[self.skin_limb == LIMBS.index("head")] if head else np.concatenate([v[np.unique(t)] for v, t, _ in items])
        if head:
            every = every + .15 * (every - (every.min(0) + every.max(0)) / 2)      # space for the hair
        for azimuth in (0, 45, 90, 180) if head else (0, 90, 180, 270):
            view = View(self.view.k, (0, 0), 3 if head else 8, azimuth)
            x, y, _ = view.pixel(every)
            k = (size - 30) / max(np.ptp(x), np.ptp(y))
            wide = int(np.ptp(x) * k) + 40
            top = draw(view, (k, x.min() - 20 / k, y.min() - 15 / k), wide, size)
            sheets.append(np.where(top < 0, 255, top))
        Image.fromarray(np.concatenate(sheets, 1).clip(0, 255).astype(np.uint8)).save(path)
        print(f"look at {path}")

    def hide(self, cloth, deep=.012):
        """Remove the skin below a cloth, so that no skin comes through. A border of `deep` metres stays at each opening.
        For a figure of 20 cm, give .003."""
        self.hidden |= cloth.covered(self.v, max(deep, 14 * self.unit))

    def save(self, path):
        o = {f"v:{n}": p[0] for n, p in self.parts.items()} | {f"t:{n}": p[1] for n, p in self.parts.items()}
        o |= {f"uv:{n}": np.asarray(p[2], np.float32) for n, p in self.parts.items() if p[2] is not None}
        o |= {f"mark:{n}": p for n, p in self.marked.items()}
        np.savez(path, body_v=self.v, body_q=self.quads, body_uv=self.uv, body_eye=self.eye, body_hidden=self.hidden,
                 head_turn=self.turned["head"], bones=np.array(self.bones), bone_head=self.head, bone_tail=self.tail, **o)

    # ------------------------------------------------------------ boots
    def boot(self, side, length=None, top=1.72, toe="round", heel=.12, cell=None, width=1.0, sole_height=1.0):
        """A boot or a shoe on the foot: {"upper": mesh, "sole": mesh}. side: "L" or "R". length: heel to toe in metres. The default is the
        foot + 12 %, and the longest is about 1.5 times the default. top: the end
        of the shaft on the leg (2 = ankle, so a low shoe has 1.97). toe: "round" or "square". heel: its height / length. width and
        sole_height: factors, for a wide work boot or a thick sole. If trousers
        hang over it, make the boot first, then use trousers.over(side)."""
        u = self.unit
        ankle, shin = self.head[self.at["foot." + side]], self.head[self.at["lowerleg01." + side]]
        foot = self.v[self.wt[:, [i for i, b in enumerate(self.bones) if b.startswith(("foot", "toe")) and b.endswith("." + side)]].sum(1) > .6]
        low = foot[:, 2].min() - (.022 * sole_height + heel * .55) * (length or 150 * u)  # the sole and the heel lift the foot
        ahead = unit(-self.turned["foot." + side][:, 1] * (1, 1, 0))
        wide = np.array([-ahead[1], ahead[0], 0])
        wide = wide if (wide @ self.turned["foot." + side][:, 0]) > 0 else -wide
        along = (foot - ankle) @ ahead
        L = length or np.ptp(along) * 1.12
        print(f"boot {side}: {L:.4f} m long, the foot is {np.ptp(along):.4f} m")
        k, back = L / 170.0, along.min() - .05 * L
        o = ankle + ahead * (back + 44 * k)
        o[2] = low
        leg = np.linalg.norm(shin - ankle)
        up = (2 - top) * leg
        cell = cell or L / 110
        reach = ahead * np.array([[-52], [140]]) * k
        box = np.concatenate([o + r + wide * s * 48 * k * max(width, 1) for r in reach for s in (-1, 1)]).reshape(-1, 3)
        end = ankle + unit(shin - ankle) * up
        box = np.r_[box, [end - 34 * u * max(width, 1), end + 34 * u * max(width, 1)]]
        g = Grid(np.r_[box.min(0)[:2] - 4 * cell, low - 3 * cell], np.r_[box.max(0)[:2] + 4 * cell, max(end[2], ankle[2]) + 14 * k], cell)
        q = g.p - o
        a, b, z = q @ ahead / k, q @ wide / k, q[:, 2] / k
        x = np.arange(-60, 146)
        table = lambda xs, ys: np.interp(a, x, _soft(np.interp(x, xs, ys), 4))
        h = heel * 170
        ground = table([-60, 2, 34, 60, 100, 130], [h + 6, h + 6, h * .45 + 4, 5, 5, 9]) + 5 * (sole_height - 1)
        blunt = toe == "square"
        half = table([-60, -44, -34, -10, 15, 45, 75, 100, 118, 128], [8, 16, 24, 26, 25, 29, 33, 29, 22 if blunt else 18, 17 if blunt else 5]) * width
        high = table([-60, -42, -20, 10, 30, 50, 75, 100, 118, 128], [h + 42, h + 54, h + 60, h + 62, h + 50, h + 38, 44, 35, 28, 20 if blunt else 14])
        bend = (1 if side == "L" else -1) * np.interp(a, [-40, 30, 75, 130], [0, -1, 2, -2])
        mid = ground + 6
        rise = np.maximum(high - mid, 6)
        f = ((np.abs((b - bend) / half) ** 2.3 + np.where(z > mid, (z - mid) / rise, 0) ** 2) ** (1 / 2.1) - 1) * np.minimum(half, rise) * .9
        f = only(only(f, ground + 5 - z, 1.5), np.maximum(a - 128, -44 - a), 5) * k
        d = unit(shin - ankle)
        wt = self.skin_limb == LIMBS.index("leg." + side)
        calf = lambda s: np.percentile(np.linalg.norm(np.cross(self.skin[wt & (np.abs((self.skin - ankle) @ d - s) < 6 * u)] - ankle, d), axis=1), 85)
        rows = [(*(ankle + d * s), *((max(calf(max(s, 8 * u)), 15 * u) + 3.5 * u) * width,) * 2) for s in (-24 * k, 6 * k, max(up, 12 * k) * .6, max(up, 12 * k) + 8 * u)]
        shaft = Tube(rows, wide)(g.p)
        f = both(f, only(shaft, (ground + 6 - z) * k, 2 * k), 11 * k)
        f = g.true(f)
        for at, deep in ((33, 1.3), (43, 1.6), (54, 1.1)):  # soft creases over the instep
            f = f + deep * k * np.exp(-((a - at) / 3.4) ** 2) * _step(h + 6, h + 26, z) * (z < h + 70)
        f = g.blur(f, 1.1 * k)
        cut = (g.p - ankle) @ d - up
        wide_leg = np.linalg.norm(np.cross(g.p - ankle, d), axis=1)
        cut = np.where(z > h + 75, cut, np.minimum(cut, max(q[3] for q in rows) + 6 * u - wide_leg))  # not the toe below a leg that leans
        upper = only(f, cut, 1.2 * k)
        upper = only(upper, -only(f + 3 * k, -(cut + 12 * k), 1 * k), 1 * k)
        edge = only(np.abs(b - bend) - half - 3, np.maximum(a - 131, -46 - a), 5)
        sole = only(edge, np.abs(z - ground - 2.6 + 2.5 * (sole_height - 1)) - 3.2 - 2.5 * (sole_height - 1), 1.2)
        if h > 4:
            block = only(np.maximum(np.abs(b - bend) - half - 1.5, np.maximum(a - 3 - .15 * z, -45 - a)), np.maximum(z - h - 6, -z), 1.5)
            sole = both(sole, block, 1.0)
        self.boots = getattr(self, "boots", {}) | {side: (g, f, cut)}
        self.hidden |= (self.wt[:, [i for i, b_ in enumerate(self.bones) if b_.startswith(("foot", "toe")) and b_.endswith("." + side)]].sum(1) > .3)
        self.hidden |= self._own("leg." + side) & ((self.v - ankle) @ d < up - 8 * u)
        self.floor = min(low, getattr(self, "floor", low))
        return {"upper": g.mesh(upper), "sole": g.mesh(np.maximum(sole, -z) * k)}

    # ------------------------------------------------------------ face
    def skin_picture(self, path, skin, lips=None, brows=None, cheeks=None, brow_tilt=0, brow_height=0, size=2048, blush=None):
        """The colour of the skin with lips, eyebrows and warm cheeks, as a picture for photo_material(). Colours are 0 to 255.
        Look at the face alone and large after this, and correct the colours. A colour of None leaves that part out.
        brow_tilt: + lifts the outer ends (angry or bold), - lifts the inner ends (sad or worried), about -4 to 4. brow_height: + is higher.
        blush: the colour of a round spot below the outer corner of each eye, for a cartoon or a doll. Use it in place of cheeks."""
        from PIL import Image
        from scipy.ndimage import distance_transform_edt
        R, o = self.turned["head"], self.head[self.at["head"]]
        u = self.unit * np.ptp((self.v[self.wt[:, self.at["head"]] > .2] - o) @ R[:, 2]) / (150 * self.unit)
        own = lambda n, end=False: ((self.tail if end else self.head)[self.at[n]] - o) @ R / u
        h = (self.v - o) @ R / u
        eye = own("eye.L") - own("eye.R")
        if self.smile is not None:
            a, b = self.at["eye.L"], self.at["eye.R"]
            h = h - self.smile * np.linalg.norm(eye) / np.linalg.norm(self.rest_head[a] - self.rest_head[b])
        mid = h[self.quads].mean(1)
        q = self.quads[(mid[:, 2] > -60) & (mid[:, 1] < 40) & ~self.eye[self.quads[:, 0]]]
        t = self.uv[(mid[:, 2] > -60) & (mid[:, 1] < 40) & ~self.eye[self.quads[:, 0]]]
        s = np.linspace(0, 1, 40)
        a, b = [x.ravel()[None, :, None] for x in np.meshgrid(s, s)]
        fill = lambda A: (A[:, 0:1] * (1 - a) * (1 - b) + A[:, 1:2] * a * (1 - b) + A[:, 2:3] * a * b + A[:, 3:4] * (1 - a) * b).reshape(-1, A.shape[2])
        p, uv = fill(h[q]), fill(t)
        c = np.tile(np.array(skin, float), (len(p), 1))

        def lay(colour, w):
            c[:] = c * (1 - w[:, None]) + np.array(colour, float) * w[:, None]
        x, y, z = p.T
        m = (own("oris05", True) + own("oris01", True)) / 2
        front = y < m[1] + 22
        if cheeks is not None:
            for k in (1, -1):
                lay(cheeks, np.exp(-(((x - k * 27) / 13) ** 2 + ((z - m[2] - 17) / 10) ** 2)) * (y < 0) * .35)
        if blush is not None:
            d = np.linalg.norm(eye)
            for s_ in "LR":
                e = own("eye." + s_)
                lay(blush, np.exp(-(((x - e[0] - np.sign(e[0]) * .2 * d) / (.24 * d)) ** 2 + ((z - e[2] + .72 * d) / (.18 * d)) ** 2) ** 1.5) * (y < 0) * .5)
        if lips is not None:
            wide = abs(own("oris03.L", True)[0]) * 1.5
            top, low = abs(own("oris06")[2] - own("oris05", True)[2]) * .72, abs(own("oris01")[2] - own("oris01", True)[2]) * .78
            e = np.clip(np.abs(x) / wide, 0, 1)
            up, down = m[2] + top * (1 - e ** 2) ** .8 * (1 - .16 * np.exp(-(x / 2.2) ** 2)), m[2] - low * (1 - e ** 2) ** .7
            on = (np.abs(x) < wide) * front
            lay(lips, np.clip((up - z) / 1.6 + .5, 0, 1) * np.clip((z - down) / 1.6 + .5, 0, 1) * on * .85)
            lay(np.array(lips) * .5, np.exp(-((z - m[2]) / .8) ** 2) * on * .7)
        if brows is not None:
            for s_ in "LR":
                e = own("eye." + s_)
                k = (x * (1 if s_ == "L" else -1) - abs(e[0])) / 15
                lay(brows, np.clip(1.4 - np.abs(z - e[2] - 18 - brow_height - (.5 + brow_tilt) * k + 2.6 * k * k) / (2.6 - 1.1 * np.clip(k, 0, 1)), 0, 1) * (np.abs(k) < 1.05) * front * .8)
        total, count = np.zeros((size, size, 3)), np.zeros((size, size))
        at = np.clip(((1 - uv[:, 1]) * size).astype(int), 0, size - 1), np.clip((uv[:, 0] * size).astype(int), 0, size - 1)
        np.add.at(count, at, 1)
        np.add.at(total, at, c)
        ok = count > 0
        im = np.tile(np.array(skin, float), (size, size, 1))
        im[ok] = total[ok] / count[ok][:, None]
        far, i = distance_transform_edt(~ok, return_indices=True)
        im[far < 8] = im[i[0], i[1]][far < 8]
        Image.fromarray(im.clip(0, 255).astype(np.uint8)).save(path)


def _soft(a, sigma):
    from scipy.ndimage import gaussian_filter1d
    return gaussian_filter1d(np.asarray(a, float), sigma, mode="nearest")


def relax(mesh, n=8, where=None):
    """Make a mesh even and keep its size, for example the sole of a boot with a rough edge. n: about 4 to 40. where: a function of the
    points that gives 0 (leave it) to 1 (even)."""
    v, t = np.array(mesh[0], float), np.asarray(mesh[1])
    e = np.r_[t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]
    count = np.maximum(np.bincount(e[:, 0], minlength=len(v)), 1)[:, None]
    w = 1 if where is None else np.asarray(where(v), float)[:, None]
    for i in range(2 * n):
        near = np.stack([np.bincount(e[:, 0], v[e[:, 1], k], len(v)) for k in range(3)], 1) / count
        v += (near - v) * (.6 if i % 2 == 0 else -.52) * w
    return v, t


class Grid:
    """A box of points. A shape is one distance for each point: negative inside, positive outside."""

    def __init__(self, low, high, cell):
        self.low, self.cell = np.asarray(low, float), cell
        self.n = tuple(int((b - a) / cell) + 1 for a, b in zip(low, high))
        if np.prod(self.n) > 2.4e7:
            raise ValueError(f"The grid {self.n} is too large. Use a larger cell.")
        g = np.meshgrid(*[np.arange(k) * cell + a for k, a in zip(self.n, low)], indexing="ij")
        self.p = np.stack([a.ravel() for a in g], 1)

    def true(self, f):
        """Correct the distances near the surface after joints."""
        g = np.gradient(f.reshape(self.n), self.cell)
        return f / np.clip(np.sqrt(sum(q * q for q in g)), .35, 3).ravel()

    def blur(self, f, sigma):
        from scipy.ndimage import gaussian_filter
        return gaussian_filter(f.reshape(self.n), sigma / self.cell, mode="nearest").ravel()

    def read(self, f, p, order=1):
        from scipy.ndimage import map_coordinates
        return map_coordinates(f.reshape(self.n), ((np.asarray(p) - self.low) / self.cell).T, order=order, mode="nearest")

    def mesh(self, f, small=.01):
        """The surface, without the steps of the grid. Pieces with fewer points than `small` of the largest one are left out."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        from skimage import measure
        F = np.pad(f.reshape(self.n).astype(np.float32), 1, constant_values=5 * self.cell)
        if not (F < 0).any():
            raise ValueError("The part is empty. Check its place and its thickness against the cell.")
        v, t, _, _ = measure.marching_cubes(F, 0)
        v = (v - 1) * self.cell + self.low
        e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        A = coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(len(v),) * 2).tocsr()
        A.data[:] = 1
        degree = np.asarray(A.sum(1))
        for w in (.5, -.52, .5, -.52):
            v = v + w * (A @ v / degree - v)
        piece = connected_components(A)[1]
        count = np.bincount(piece)
        t = t[(count[piece] >= max(40, count.max() * small))[t[:, 0]]]
        i = np.unique(t)
        new = np.full(len(v), -1)
        new[i] = np.arange(len(i))
        v, t = v[i], new[t]
        if np.einsum("ij,ij->i", v[t[:, 0]], np.cross(v[t[:, 1]], v[t[:, 2]])).sum() < 0:
            t = t[:, ::-1]
        return v, t


class Tube:
    """A round or flat bar along a line. rows: (x, y, z, half width, half height). side: the direction of the width."""

    def __init__(self, rows, side, power=2.0, n=80):
        r = smooth_line(rows, n)
        self.c, self.a, self.b, self.n, self.power = r[:, :3], r[:, 3], r[:, 4], n, power
        self.t = unit(np.gradient(self.c, axis=0))
        s = smooth_line(np.asarray(side, float), n) if np.ndim(side) == 2 else np.broadcast_to(np.asarray(side, float), self.c.shape)
        self.s = unit(s - self.t * (s * self.t).sum(1, keepdims=True))
        self.u = np.cross(self.t, self.s)
        self.step = np.linalg.norm(np.diff(self.c, axis=0), axis=1).mean()

    def where(self, p):
        """(part of the length 0 to 1, across, up, past the end, half width, half height)"""
        from scipy.spatial import cKDTree
        i = cKDTree(self.c).query(p)[1]
        q = np.clip(i + np.clip(((p - self.c[i]) * self.t[i]).sum(1) / self.step, -1, 1), 0, self.n - 1)
        j = np.minimum(q.astype(int), self.n - 2)
        w = (q - j)[:, None]
        at = lambda A: A[j] * (1 - w) + A[j + 1] * w
        o = p - at(self.c)
        return (q / (self.n - 1), (o * at(self.s)).sum(1), (o * at(self.u)).sum(1), (o * at(self.t)).sum(1),
                at(self.a[:, None])[:, 0], at(self.b[:, None])[:, 0])

    def __call__(self, p):
        _, x, y, z, a, b = self.where(p)
        r = (np.abs(x / a) ** self.power + np.abs(y / b) ** self.power) ** (1 / self.power)
        r = np.sqrt(r * r + (z / np.minimum(a, b)) ** 2)
        return (r - 1) * np.sqrt(x * x + y * y + z * z) / np.maximum(r, 1e-6)


class Cloth:
    """A garment on the posed body. It follows the skin at the distance `gap`, so the skin cannot come through.

    ends     where it stops on each limb: {"arm.L": .8, "arm.R": .8, "neck": 1.05} for a shirt, {"leg.L": 1.9, "leg.R": 1.9} for
             trousers. A limb without an entry is not covered. A shirt covers the top of the legs as far as the hem.
    hem      the lower edge of a shirt, a jacket or a dress: t on the trunk (-.15 is over the hips), or a line of pixels.
    waist    the upper edge of trousers or a skirt: t on the trunk.
    gap      the distance from the skin in metres, or {limb: gap}, or {limb: [(t, gap), ...]}. Tight: 0.5 % of the height of the body. A shirt: 1.2 %.
             Loose trousers: 2 to 3 %. Give an outer garment a larger gap than the garment below it, by 1 % or more.
    join     how much it closes the hollows of the body, in metres (default 1.2 % of the height). A skirt needs more.
             Too much pulls the cloth in to the body: then the garment below it comes through.
    thickness, open   the thickness at an opening, and how far you can look into the opening."""

    def __init__(self, fig, ends=(), hem=None, waist=None, gap=.002, cell=.0008, join=None, thickness=None, open=None):
        from scipy.spatial import cKDTree
        self.fig, self.ends, self.hem, self.waist = fig, dict(ends), hem, waist
        u = self.u = fig.unit
        self.thick = thickness or max(3.4 * u, 1.6 * cell)
        self.open = open or 26 * u
        used = [i for i, n in enumerate(LIMBS) if n in self.ends or (n == "trunk" and (hem is not None or waist is not None or "neck" in self.ends))
                or (n.startswith("leg") and hem is not None) or (n.startswith("foot") and n.replace("foot", "leg") in self.ends)]
        self.used = np.isin(np.arange(len(LIMBS)), used)
        gaps = {k: r if np.ndim(r) else [(0, r)] for k, r in gap.items()} if isinstance(gap, dict) else {}
        base = max((max(g for _, g in r) for r in gaps.values()), default=0) if gaps else gap
        g_ = np.full(len(fig.skin), base if not gaps else min(g for r in gaps.values() for _, g in r), float)
        for limb, rows in gaps.items():
            m = fig.skin_limb == LIMBS.index(limb)
            g_[m] = np.interp(fig.around(limb, fig.skin[m])[1], *zip(*sorted(rows)))
        self.wide = max(base, g_.max())
        own = self.used[fig.skin_limb] & (self._cover(fig.skin, fig.skin_limb) > -30 * u)
        if not own.any():
            raise ValueError("The garment covers nothing. Check `ends`, `hem` and `waist`.")
        pad = self.wide + 5 * cell + 12 * u
        self.grid = g = Grid(fig.skin[own].min(0) - pad, fig.skin[own].max(0) + pad, cell)
        # A hand on the hip or an arm beside the head must not cut the cloth, so that skin does not count.
        count = fig.skin_limb != LIMBS.index("head")
        for name in ("arm.L", "arm.R"):
            m = np.flatnonzero(fig.skin_limb == LIMBS.index(name))
            last = self.ends[name] + .3 if name in self.ends else .35 if "neck" in self.ends else -9
            count[m[fig.around(name, fig.skin[m])[1] > last]] = False
            if self.ends.get(name, 0) < 2.05:
                count[m[fig.skin_hand[m]]] = False
        count = np.flatnonzero(count)
        d, i = cKDTree(fig.skin[count]).query(g.p, k=4, distance_upper_bound=pad * 3)
        far = ~np.isfinite(d[:, 0])
        i = count[np.where(np.isfinite(d), i, 0)]
        w = np.where(np.isfinite(d), 1 / np.maximum(d, .15 * cell) ** 2, 0)
        w[far] = 1
        w /= w.sum(1, keepdims=True)
        side = (((g.p[:, None] - fig.skin[i]) * fig.skin_normal[i]).sum(2) * w).sum(1)
        side = np.sign(side) * np.where(np.abs(side) > .5 * d[:, 0], np.minimum(np.abs(side), d[:, 0]), .7 * d[:, 0])
        self.limb = fig.skin_limb[i[:, 0]]
        f = np.where(far, pad * 3, side - (g_[i] * w).sum(1))
        f = g.blur(f, max(1.2 * cell, 1.6 * u))
        k = join if join is not None else 10 * u
        if k > cell:  # go out, become smooth, come back: hollows close and the outline stays
            f = g.true(g.blur(np.maximum(f, -4 * k), k * .7))
        skin = g.blur(np.where(far, pad * 3, side), cell)
        self.f = np.minimum(f, skin - .35 * np.minimum(self.wide, 6 * u))  # always outside the skin
        self.skin = skin
        self.cover = self._cover(g.p, self.limb)

    def _cover(self, p, limb):
        """Metres from the nearest edge of the garment: positive in the garment."""
        fig = self.fig
        c = np.full(len(p), 200 * self.u)
        c[~self.used[limb]] = -200 * self.u
        for name, t in self.ends.items():
            at, d = fig.place(name, t)
            edge = (at - p) @ d
            wide = np.linalg.norm((p - at) - np.outer((p - at) @ d, d), axis=1)
            if name == "neck":  # a raised shoulder beside the neck stays covered
                m = limb >= LIMBS.index("trunk")
                c[m] = np.where(limb[m] == LIMBS.index("trunk"), np.maximum(edge[m], wide[m] - 62 * self.u), edge[m])
            elif name.startswith("leg"):
                m, foot = limb == LIMBS.index(name), limb == LIMBS.index(name.replace("leg", "foot"))
                c[m] = np.minimum(c[m], edge[m])
                c[foot] = np.minimum(edge[foot], getattr(self, "instep", 30 * self.u) + self.wide - wide[foot])  # not over the instep
            else:
                m = limb == LIMBS.index(name)
                c[m] = np.minimum(c[m], edge[m])
        low = np.isin(limb, [LIMBS.index(n) for n in ("trunk", "leg.L", "leg.R")])
        if self.hem is not None:
            if np.ndim(self.hem) == 0:
                at, d = fig.place("trunk", self.hem)
                edge = (p - at) @ d
            else:
                x, y, _ = fig.view.pixel(p)
                h = np.array(sorted(self.hem), float)
                edge = (np.interp(x, h[:, 0], h[:, 1]) - y) / fig.view.k
            c[low] = np.minimum(np.where(self.used[limb[low]], 200 * self.u, c[low]) if "neck" not in self.ends else np.minimum(c[low], 200 * self.u), edge[low])
        if self.waist is not None:
            at, d = fig.place("trunk", self.waist)
            c[low] = np.minimum(c[low], (at - p[low]) @ d)
        return c

    def covered(self, p, deep):
        """Which of these skin points the garment hides."""
        inside = np.all((p > self.grid.low) & (p < self.grid.low + (np.array(self.grid.n) - 1) * self.grid.cell), 1)
        return inside & (self.grid.read(self.f, p) < -.15 * self.u) & (self.grid.read(np.clip(self.cover, -deep * 4, deep * 4), p) > deep)

    def over(self, *sides):
        """Let trousers or a long skirt hang over the boots of these sides, "L" and "R". Make the boots first. Use it before fold()."""
        self.instep = 36 * self.u
        self.cover = self.grid.blur(self._cover(self.grid.p, self.limb), 1.6 * self.grid.cell)
        for side in sides:
            g, f, cut = self.fig.boots[side]
            p = self.grid.p
            inside = np.all((p > g.low) & (p < g.low + (np.array(g.n) - 1) * g.cell), 1) & (self.cover > -6 * self.u)
            boot = np.full(len(p), 60 * self.u)
            boot[inside] = np.maximum(g.read(f, p[inside]), g.read(cut, p[inside]))
            self.f = both(self.f, boot - self.thick - 1.5 * self.u, 5 * self.u)
            self.skin = np.minimum(self.skin, boot)
        return self

    def fold(self, view=None, front=(), back=(), width=.0018, depth=.0006):
        """Folds from lines of pixels that you read in the picture, 3 or more points for each line. back: the folds on the side that
        the picture does not show, in the same pixels, as if you look through the figure. A line can also be
        (points, width, depth). Folds go from a point that pulls (an elbow, a knee, a button) to a point that hangs."""
        from scipy.spatial import cKDTree
        view, g = view or self.fig.view, self.grid
        near = np.flatnonzero(np.abs(self.f) < 5 * g.cell + 3 * depth)
        x, y, _ = view.pixel(g.p[near])
        n = np.stack([a.ravel()[near] for a in np.gradient(g.blur(self.f, 6 * self.u).reshape(g.n))], 1)
        ahead = _step(-.25, .25, unit(n) @ view.to_camera)
        out = np.zeros(len(near))
        for lines, w in ((front, ahead), (back, 1 - ahead)):
            for line in lines:
                pts, wide, deep = line if len(line) == 3 and np.ndim(line[1]) == 0 else (line, width, depth)
                c = smooth_line(pts, 48)
                d, i = cKDTree(c).query(np.stack([x, y], 1), distance_upper_bound=wide * view.k * 4)
                ok = np.isfinite(d)
                r = d[ok] / (wide * view.k)
                fade = np.sin(np.pi * np.clip(i[ok] / 47 * .9 + .05, 0, 1)) ** .7
                out[ok] += deep * fade * (np.exp(-r ** 2) - .35 * np.exp(-(r - 1.9) ** 2)) * w[ok]
        self.f = self.f.copy()
        self.f[near] -= out
        self.f = np.minimum(g.blur(self.f, .5 * g.cell), self.skin - 1.2 * self.u)
        return self

    def mesh(self, even=0):
        """The garment: closed inside, with a real opening at each edge. even: 30 to 40 takes the small notches out of each edge."""
        k = 1.2 * self.grid.cell
        s = only(self.f, -self.cover, k)
        hollow = only(self.f + self.thick, self.cover - self.open, k)
        v, t = self.grid.mesh(only(s, -hollow, k))
        if even:
            at_edge = lambda p: 1 - np.clip(self.grid.read(self.cover, p) / self.grid.cell / 5 - .4, 0, 1)
            v, t = relax((v, t), even, at_edge)
        return v, t

    def uv(self, mesh, tile=.02):
        """Cloth directions for fig.add(): across goes around the body or the limb, up goes along it. tile: the real size of one tile of
        the cloth picture at the size of the model. Use it with photo_material(..., repeat=True)."""
        fig, (v, t) = self.fig, mesh
        limb = fig.skin_limb[fig.tree.query(v[t].mean(1))[1]]
        out = np.zeros((len(t), 3, 2))
        for i in np.unique(limb):
            name = LIMBS[i].replace("foot", "leg")
            if name == "head":
                name = "neck"
            m = limb == i
            a, along = fig.around(name, v[t[m]].reshape(-1, 3))
            ts, c = fig.line(name)
            r = np.median(fig.tree.query(c)[0]) + self.wide
            a = np.radians(a).reshape(-1, 3)
            a = a[:, :1] + (a - a[:, :1] + np.pi) % (2 * np.pi) - np.pi
            out[m] = np.stack([a * r, along.reshape(-1, 3) * np.linalg.norm(np.diff(c, axis=0), axis=1).sum() / (ts[-1] - ts[0])], -1) / tile
        return out

    def _layer(self, region, thickness, cell, below=None):
        """A thin layer on the garment, on a finer grid. region(points) is negative where the layer is."""
        g = self.grid
        on = (np.abs(self.f) < 2 * g.cell) & (self.cover > -g.cell)
        p = g.p[on]
        p = p[region(p) < 2 * g.cell]
        if not len(p):
            raise ValueError("The layer is not on the garment. Check its outline.")
        cell = cell or max(g.cell * .6, thickness * .55)
        pad = thickness + 4 * cell
        h = Grid(p.min(0) - pad, p.max(0) + pad, cell)
        f = g.read(self.f, h.p, 1)
        below = below or max(3 * self.u, 1.6 * g.cell)
        s = only(f - thickness, -(f + below), .5 * cell)
        s = only(s, -g.read(np.clip(self.cover, -1, 40 * self.u), h.p) - .15 * thickness, .8 * cell)
        return h.mesh(only(s, region(h.p), max(.6 * thickness, .8 * cell)), small=.05)

    def patch(self, limb, outline, thickness=.0005, cell=None):
        """A panel, a pocket, a button band or a print with an edge, laid around a limb. outline: (degrees, t) points, see around().
        Use this for each panel that goes to the side or the back: an outline from the picture tears there."""
        fig = self.fig
        q = np.asarray(outline, float)
        m = fig.skin_limb == LIMBS.index(limb)
        ts, c = fig.line(limb)
        long = np.linalg.norm(np.diff(c, axis=0), axis=1).sum() / (ts[-1] - ts[0])
        from scipy.spatial import cKDTree
        r = np.median(cKDTree(c).query(fig.skin[m])[0]) + self.wide
        middle = (q[:, 0].min() + q[:, 0].max()) / 2
        scale = np.array([math.radians(1) * r, long])

        def region(p):
            a, t = fig.around(limb, p)
            return polygon((q - (middle, 0)) * scale, ((a - middle + 180) % 360 - 180) * scale[0], t * scale[1])
        return self._layer(region, thickness, cell)

    def drawn(self, outline, thickness=.0005, cell=None, view=None):
        """A patch from an outline of pixels, on the side that the picture shows. Use it only where the garment looks at the camera. On an
        arm or a leg, use patch(): for its outline, around(limb, at(px, py)[0][None]) gives the degrees and t of a pixel."""
        view = view or self.fig.view
        q = np.asarray(outline, float) / view.k
        looks = self.fig.skin_normal @ view.to_camera

        def region(p):
            x, y, _ = view.pixel(p)
            near = self.fig.tree.query(p, k=6)[1]
            return np.maximum(polygon(q, x / view.k, y / view.k), (.05 - looks[near].mean(1)) * 12 * self.u)
        return self._layer(region, thickness, cell)

    def band(self, limb, t, width, thickness, cell=None, lean=0.0):
        """A ring that follows the surface: a cuff, a waistband, a belt, a sock edge, a strap. lean: degrees, + lowers the front."""
        at, d = self.fig.place(limb, t)
        if lean:
            d = turn(np.cross(d, self.fig.view.to_camera), lean) @ d
        o = self.fig.skin[self.fig.skin_limb == LIMBS.index(limb)] - at
        o = o[(np.abs(o @ d) < width / 2 + 3 * self.u) & (np.linalg.norm(o, axis=1) < (90 if limb != "trunk" else 220) * self.u)]
        r = np.percentile(np.linalg.norm(o, axis=1), 65) * 1.45 + self.wide + thickness  # near the wrist it must not take the thumb
        other = np.isin(self.fig.skin_limb, [LIMBS.index("arm.L"), LIMBS.index("arm.R")])
        other = other if limb == "trunk" else self.fig.skin_limb != LIMBS.index(limb)

        def region(p):  # a belt must not take a wrist beside it, and a cuff must not take the hip
            out = np.maximum(np.abs((p - at) @ d) - width / 2, np.linalg.norm(p - at, axis=1) - r)
            return np.where(other[self.fig.tree.query(p)[1]], np.maximum(out, 3 * self.u), out)
        return self._layer(region, thickness, cell)

    def at(self, px, py, view=None):
        """The point and the normal of the garment at a pixel: the place of a button, a buckle, a badge."""
        view, g = view or self.fig.view, self.grid
        s = np.where(self.cover > 0, self.f, 9)
        q = view.point(px, py)[None] + view.to_camera * np.arange(260, -260, -.5)[:, None] * self.u
        inside = np.all((q > g.low) & (q < g.low + (np.array(g.n) - 1) * g.cell), 1)
        v = np.where(inside, g.read(s, q), 9)
        if not (v < 0).any():
            raise ValueError(f"The garment is not at the pixel {px}, {py}.")
        p = q[np.argmax(v < 0)]
        h = 2.5 * g.cell
        return p, unit([g.read(self.f, [p + o * h])[0] - g.read(self.f, [p - o * h])[0] for o in np.eye(3)])


def skin_band(fig, limb, t, width, thickness, gap=None, lean=0.0, boot=False, n=72):
    """A ring on the bare skin: a bracelet, a watch strap, a sweatband, a choker. boot=True: a strap around the shaft of a boot, with
    limb "leg.L" or "leg.R". It takes only the ring, and not the thumb. lean: degrees."""
    u = fig.unit
    at, d = fig.place(limb, t)
    if lean:
        d = turn(np.cross(d, fig.view.to_camera), lean) @ d
    x = unit(np.cross(d, (0, 0, 1) if abs(d[2]) < .9 else (0, 1, 0)))
    y = np.cross(d, x)
    angles = np.linspace(0, 2 * np.pi, n, endpoint=False)
    levels = np.linspace(-width / 2, width / 2, 5)
    size = np.full((5, n), np.nan)
    m = np.linalg.norm(fig.skin - at, axis=1) < 90 * u + width
    if limb.startswith("arm"):  # a bent hand comes back beside the wrist
        m &= (fig.skin_limb == LIMBS.index(limb)) & (~fig.skin_hand if t < 2 else True)
    o = fig.skin[m] - at
    if not boot:  # the middle of the limb, so that a joint near the skin does not matter
        m = np.abs(o @ d) < width / 2 + 2 * u
        far = np.linalg.norm(o - np.outer(o @ d, d), axis=1)
        core = m & (far < 1.5 * np.percentile(far[m], 40))
        off = np.array([(np.percentile(o[core] @ e, 2) + np.percentile(o[core] @ e, 98)) / 2 for e in (x, y)])
        at, o = at + off[0] * x + off[1] * y, o - off[0] * x - off[1] * y
    rays = np.cos(angles)[:, None] * x + np.sin(angles)[:, None] * y
    for i, h in enumerate(levels):
        if boot:
            g, f, _ = fig.boots[limb[-1]]
            steps = np.arange(4, 90, .5) * u
            inside = g.read(f, (at + d * h + rays[:, None] * steps[None, :, None]).reshape(-1, 3)).reshape(n, -1) < 0
            size[i] = steps[np.where(inside.all(1), len(steps) - 1, np.argmin(inside, 1))]
            continue
        m = np.abs(o @ d - h) < max(width / 4, 2.5 * u)
        angle, far = np.arctan2(o[m] @ y, o[m] @ x), np.hypot(o[m] @ x, o[m] @ y)
        for j, a in enumerate(angles):
            q = np.sort(far[np.abs((angle - a + np.pi) % (2 * np.pi) - np.pi) < .16])
            if len(q):
                size[i, j] = np.median(q[:max(np.argmax(np.diff(q, append=9) > 3 * u) + 1, 1)])
    middle = np.nanmedian(size)
    size = np.clip(np.where(np.isnan(size), middle, size), .6 * middle, 1.4 * middle)
    k = np.fft.rfft(np.median(size, 0))
    k[4:] = 0
    round_ = np.fft.irfft(k, n)
    slope = np.polyfit(levels, np.median(size, 1), 1)[0]
    gap = .4 * u if gap is None else gap
    gap += max(np.percentile(size - round_ - slope * levels[:, None], 90), 0)
    e = min(.35 * thickness, .2 * width)
    w = width / 2
    profile = [(-w, 0), (-w, thickness - e), (-w + .3 * e, thickness - .3 * e), (-w + e, thickness), (0, thickness * 1.02), (w - e, thickness),
               (w - .3 * e, thickness - .3 * e), (w, thickness - e), (w, 0)]
    v = np.array([at + d * h + rays * (round_ + slope * h + gap + out)[:, None] for h, out in profile]).reshape(-1, 3)
    c = len(profile)
    i, j = np.meshgrid(np.arange(c), np.arange(n), indexing="ij")
    p, q = i * n + j, i * n + (j + 1) % n
    p2, q2 = (i + 1) % c * n + j, (i + 1) % c * n + (j + 1) % n
    t = np.concatenate([np.stack([p, q, q2], -1), np.stack([p, q2, p2], -1)]).reshape(-1, 3)
    a, b_, c_ = v[t[:, 0]] - at, v[t[:, 1]] - at, v[t[:, 2]] - at
    return v, (t if np.einsum("ij,ij->i", a, np.cross(b_, c_)).sum() > 0 else t[:, ::-1])


def collar(fig, height=None, leaf=None, gap=None, split=26, stand_only=False, point=16, n=121):
    """A shirt collar: rows of points (n, 24, 3). In figure.py: fig.mark("collar", collar(fig)). In build.py:
    sheet("Collar", marks("parts.npz")["collar"], cloth, .0006). height: of the stand. leaf: how far the folded part hangs
    down. split: degrees from the middle to each front end. A larger split is a more open collar. stand_only: a mandarin collar. point: degrees that the lower
    corner of each front end goes to the middle, 0 = a straight end. gap: from the neck to the collar."""
    u = fig.unit
    height, leaf, gap = height or 14 * u, leaf or 22 * u, gap or 4 * u
    at, up = fig.place("neck", 1.0)
    turned = fig.turned["spine01"]
    front = -turned[:, 1]
    front = unit(front - up * (front @ up))
    left = np.cross(up, front)
    left = left if left @ turned[:, 0] > 0 else -left
    m = np.isin(fig.skin_limb, [LIMBS.index("neck"), LIMBS.index("trunk")])
    o = fig.skin[m] - at
    o = o[(np.abs(o @ up) < 9 * u) & (np.linalg.norm(o, axis=1) < 75 * u)]
    angle, r = np.arctan2(o @ left, o @ front), np.linalg.norm(o - np.outer(o @ up, up), axis=1)
    around = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    ring = np.array([np.percentile(r[np.abs((angle - a + np.pi) % (2 * np.pi) - np.pi) < .3], 70) if (np.abs((angle - a + np.pi) % (2 * np.pi) - np.pi) < .3).any() else np.nan for a in around])
    ring = np.where(np.isnan(ring), np.nanmedian(ring), ring)
    k = np.fft.rfft(np.minimum(ring, np.median(ring) * 1.25))
    k[4:] = 0
    ring = np.fft.irfft(k, 72) + gap
    rows = []
    for a in np.radians(np.linspace(split, 360 - split, n)):
        side = min(a, 2 * np.pi - a)
        open_ = 1 - _step(.45, 1.5, side)
        out = left * math.sin(a) + front * math.cos(a)
        base = at + out * np.interp(a, np.r_[around, 2 * np.pi], np.r_[ring, ring[0]])
        h = height * (1 - .4 * open_)
        long = leaf * (.75 + .55 * (1 - _step(.6, 1.2, side)))
        spread = gap * (1.6 + 2 * open_)
        a2 = a - (1 if a < np.pi else -1) * math.radians(point) * (1 - _step(0, .8, side - math.radians(split)))
        out2 = left * math.sin(a2) + front * math.cos(a2)
        base2 = at + out2 * np.interp(a2, np.r_[around, 2 * np.pi], np.r_[ring, ring[0]])
        points = [base - up * 14 * u, base, base + up * h * .55 + out * .5 * u, base + up * h * .92 + out * 1.5 * u]
        if not stand_only:
            points += [base + up * (h + 1.5 * u) + out * 4 * u, base + up * (h - 1.5 * u) + out * 7.5 * u,
                       (base + base2) / 2 + up * (h - long * .45) + (out + out2) / 2 * (7.5 * u + spread * .55),
                       base2 + up * (h - long) + out2 * (7.5 * u + spread)]
        rows.append(smooth_line(points, 24))
    return np.array(rows)


class Hair:
    """Hair as solid locks with a direction. A direction on the head is (around, down) in degrees: around: 0 = the forehead, 90 = its left ear,
    180 = the back; down: 0 = the crown, 90 = the height of the ears.

    line: the hairline, (around, down) points, around from -180 to 180 or from 0 to 360. The standard is short hair. For long hair, make the locks longer than the line.
    Locks are for a stylized figure, a statue or a toy. For real strands, use hair_util.py."""
    LINE = [(-180, 138), (-140, 134), (-110, 124), (-92, 104), (-75, 96), (-55, 84), (-30, 76), (0, 72), (30, 76), (55, 84), (75, 96), (92, 104), (110, 124), (140, 134), (180, 138)]

    def __init__(self, fig, line=None, cell=None, full=1.0, seed=5):
        line = sorted({(a - 360 if a > 180 else a): d for a, d in (line or self.LINE)}.items())
        line = np.array([(line[-1][0] - 360, line[-1][1])] + line + [(line[0][0] + 360, line[0][1])], float)  # it goes around the head
        self.fig, self.line, self.rng = fig, line, np.random.default_rng(seed)
        self.R, self.o = fig.turned["head"], fig.head[fig.at["head"]]
        h = ((fig.v - self.o) @ self.R)[(fig.limb == LIMBS.index("head")) & ~fig.eye]
        top = h[:, 2].max()
        up = h[h[:, 2] > top - .42 * (top - np.percentile(h[:, 2], 2))]
        r = np.array([np.percentile(np.abs(up[:, 0]), 98), np.ptp(up[:, 1]) / 2, 0])
        r[2] = min(r[1], r[0] * 1.1)
        self.r, self.c = r, np.array([0, (up[:, 1].min() + up[:, 1].max()) / 2, top - r[2]])
        self.u = r[0] / 60 # all standard sizes are for a head that is 120 units wide
        self.cell = cell or 1.5 * self.u
        # The skull is wider than an egg behind the ears. The ears do not count.
        m = fig.skin_limb == LIMBS.index("head")
        q, n = ((fig.skin[m] - self.o) @ self.R - self.c) / self.u, fig.skin_normal[m] @ self.R
        ear = np.min([np.linalg.norm((q - (k * (r[0] / self.u + 3), 4, -r[2] / self.u * .68)) / (15, 14, 24), axis=1) for k in (1, -1)], 0) < 1
        self.skull = q[~ear], n[~ear]
        self.full, self.locks, self.combed = full, [], None

    def edge(self, around):
        return np.interp((np.asarray(around) + 180) % 360 - 180, self.line[:, 0], self.line[:, 1])

    def lock(self, start, end, width=12, height=6, lift=7, tip=0, curl=0, tone=None):
        """One lock from start to end. width and height are half sizes and lift is the distance from the skull, for a head that is
        120 units wide. tip: the end stands out (+) or lies down (-). curl: degrees, the bend to one side."""
        self.locks.append((start, end, width, height, lift, tip, curl, self.rng.uniform() if tone is None else tone))

    def sweep(self, start, end, around, n, past=0, width=12, height=6, lift=7, tip=0, curl=0, loose=4):
        """n locks from a parting to the hairline: the first goes from `start` to the hairline at around[0], the last from `end` to the
        hairline at around[1]. past: how far they go below the hairline, in degrees."""
        for k in np.linspace(0, 1, n):
            a = np.array(start, float) * (1 - k) + np.array(end, float) * k
            e = around[0] * (1 - k) + around[1] * k + self.rng.uniform(-loose, loose)
            self.lock(tuple(a), (e, self.edge(e) + past + self.rng.uniform(-loose, loose)), width, height, lift, tip, curl)

    def back(self, rows=3, n=18, around=(88, 272), length=0):
        """The sides and the back: rows of locks from the crown, the lowest row first. length: + makes them longer. -7 to -10 removes
        the loose ends at the nape, for short hair."""
        for row in range(rows):
            for e in np.linspace(*around, n - 2 * row) + self.rng.uniform(-4, 4, n - 2 * row):
                self.lock((e * .6 + 72 + self.rng.uniform(-8, 8), 7 + self.rng.uniform(0, 5)), (e, self.edge(e) + length - 22 * row + self.rng.uniform(-6, 6)),
                          13 - row, 6.5, 5.5 + 2.3 * row, -1.5 if row == 0 else 1, self.rng.uniform(-7, 7))
        for i in range(9):
            self.lock((i * 40, 3), (i * 40 + 25, 38 + self.rng.uniform(-5, 8)), 13, 5, 5.5 + 2.3 * (rows - 1), 0, 10)

    def comb(self, left, right=None, part=None, lines=9, depth=1.0):
        """Smooth hair with grooves, for hair that a tie, a bun or a band pulls to one place. Without it, mesh() gives free locks.
        left, right: the place that the strands go to on each side of the parting, (around, down) in degrees: the tie, or the nape (180, 125).
        Give only `left` if all hair goes to one place. part: the parting at the forehead, in degrees around, -50 to 50, - is to the right of
        the figure. None: no parting.
        lines: grooves on one side. depth: 1 = about 1.5 % of the width of the head."""
        self.combed = left, right or left, part, lines, depth

    def _grooves(self, v, t):
        """The combed hair in units of the head: (points, triangles, depth of the groove 0 to 1)."""
        from scipy.spatial import cKDTree
        left, right, part, lines, depth = self.combed
        far = np.linalg.norm(v, axis=1)                                       # a point that stands out of its neighbours is a spike
        near = np.median(far[cKDTree(v).query(v, k=60)[1]], 1)
        v = v * np.where(far > near + 1.2, near / far, 1)[:, None]
        v, t = relax((v, t), 9)
        n, m = len(v), len(t)                                                 # four triangles for each one: a groove needs a clean edge
        u, i = np.unique(np.sort(np.r_[t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]], 1), axis=0, return_inverse=True)
        i = i.ravel() + n
        a, b, c = i[:m], i[m:2 * m], i[2 * m:]
        v = np.r_[v, v[u].mean(1)]
        t = np.r_[np.c_[t[:, 0], a, c], np.c_[a, t[:, 1], b], np.c_[c, b, t[:, 2]], np.c_[a, b, c]]
        v, t = relax((v, t), 2)
        normal = np.zeros_like(v)
        for k in range(3):
            np.add.at(normal, t[:, k], np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]))
        d = unit(v - (v.max(0) + v.min(0)) / 2)

        def strands(place, phase):
            a, b = np.radians(place)
            p = np.array([math.sin(b) * math.sin(a), -math.sin(b) * math.cos(a), math.cos(b)])
            s = unit(np.cross(p, [0, 1, 0]) if abs(p[1]) < .95 else np.cross(p, [1, 0, 0]))
            turn_, away = np.arctan2(d @ s, d @ np.cross(p, s)), np.sqrt(np.clip(1 - (d @ p) ** 2, 0, 1))
            k = turn_ / np.pi * lines + .22 * np.sin(3 * turn_ + phase)        # not all the same width
            gap = np.abs(k - np.round(k)) / lines * np.pi * away
            return np.exp(-(gap / .03) ** 2) * np.clip((away - .3) / .3, 0, 1)
        g = .75 * strands(left, 0)
        if part is not None:
            side = d[:, 0] - math.sin(math.radians(part))
            g = np.where(side > 0, g, .75 * strands(right, 1.3)) * np.clip(np.abs(side) / .12, 0, 1)
            g = np.maximum(g, np.exp(-(side / .045) ** 2) * (d[:, 2] > .1) * np.clip((.6 - d[:, 1]) / .25, 0, 1))
        return v - unit(normal) * (1.9 * depth * g)[:, None], t, g

    def mesh(self):
        """(mesh, uv) for fig.add(name, *hair.mesh()). Use hair_material() of hair_util.py: across is the tone, up is root to tip."""
        from scipy.spatial import cKDTree
        u, r = self.u, self.r / self.u
        long = max(self.edge(e[0]) * 0 + e[1] for _, e, *_ in self.locks) if self.locks else 120
        deep = 96 if long < 140 else 96 + (long - 140) * 2.2
        g = Grid((-96, -r[1] - 34, -deep), (96, r[1] + 34, r[2] + 30), self.cell / u)
        p = g.p
        far = np.linalg.norm(p, axis=1)
        d = p / np.maximum(far, 1e-6)[:, None]
        around, down = np.degrees(np.arctan2(d[:, 0], -d[:, 1])), np.degrees(np.arccos(np.clip(d[:, 2], -1, 1)))

        def egg(s):
            q = np.linalg.norm(p / s, axis=1)
            return (q - 1) * far / np.maximum(q, 1e-6)
        skull, normal = self.skull
        tree, ways = cKDTree(skull), cKDTree(unit(skull))
        reach = np.linalg.norm(skull, axis=1)
        gap, i = tree.query(p, k=4, distance_upper_bound=24)
        i = np.where(np.isfinite(gap), i, 0)
        skin = np.where(np.isfinite(gap[:, 0]), ((p[:, None] - skull[i]) * normal[i]).sum(2).mean(1), np.where(egg(r) < 0, -24, 24))
        body = both(egg(r), skin, 3)
        f = only(only(body - 5 * self.full, -(body + 5), 1), (down - self.edge(around) + 5) * 1.1, 3)
        tone, along, best = np.full(len(p), .4), down / 125, f.copy()
        way = lambda a: np.array([math.sin(math.radians(a[1])) * math.sin(math.radians(a[0])), -math.sin(math.radians(a[1])) * math.cos(math.radians(a[0])), math.cos(math.radians(a[1]))])
        for a, b, w, h, lift, tip, curl, tn in self.locks:
            A, B, tt = way(a), way(b), np.linspace(0, 1, 9)
            om = max(math.acos(np.clip(A @ B, -.999, .999)), 1e-3)
            q = (np.sin((1 - tt) * om)[:, None] * A + np.sin(tt * om)[:, None] * B) / math.sin(om)
            q = unit(q - unit(np.cross(A, B)) * (np.sin(tt * np.pi) * math.sin(math.radians(curl)))[:, None])
            body = np.sin(np.clip(tt * .86 + .14, 0, 1) * np.pi) ** .55
            off = self.full * lift * np.interp(tt, [0, .35, .8, 1], [.55, 1, .85, .35]) + tip * tt ** 3
            real = np.median(reach[ways.query(q, k=12)[1]], 1)
            under = 1 / np.linalg.norm(q / r, axis=1)
            c = q * (_soft(np.clip(real, under, under * 1.3), 1) + off)[:, None]
            tube = Tube(np.c_[c, w * np.clip(body, .12, 1), h * np.clip(body, .2, 1)], np.cross(np.gradient(c, axis=0), q), n=60)
            box = np.flatnonzero(((p > c.min(0) - w - 6) & (p < c.max(0) + w + 6)).all(1))
            box = box[np.isfinite(cKDTree(tube.c).query(p[box], distance_upper_bound=w + 8)[0])]
            t, x, y, z, ta, tb = tube.where(p[box])
            rr = np.sqrt((x / ta) ** 2 + (y / tb) ** 2 + (z / np.minimum(ta, tb)) ** 2)
            s = (rr - 1) * np.sqrt(x * x + y * y + z * z) / np.maximum(rr, 1e-6)
            if w > 8:
                s = s + .75 * np.cos(x / ta * np.pi * 2.5 + tn * 6) * np.clip(1 - np.abs(x / ta), 0, 1)  # fine grooves
            m = s < best[box]
            i = box[m]
            best[i], tone[i], along[i] = s[m], .3 + .4 * tn, t[m] * min(1, b[1] / self.edge(b[0]))
            f[box] = both(f[box], s, .6)
        for s in (1, -1):  # the ears stay free
            ear = (np.linalg.norm((p - (s * (r[0] + 3), 4, -r[2] * .68)) / (20, 17, 23), axis=1) - 1) * 18
            f = only(f, -ear, 3)
        if self.combed:
            k = 3 * g.cell                                                     # go out, become smooth, come back: no holes between the locks
            f = g.true(g.blur(g.true(np.clip(f, -4 * k, 4 * k)) - k, .8 * g.cell)) + k
            v, t, groove = self._grooves(*g.mesh(g.blur(f, 1.2 * g.cell), small=.25))
            uv = np.stack([np.full(t.shape, .52), .62 - .46 * groove[t]], -1)  # the grooves are dark
            return ((v * u + self.c) @ self.R.T + self.o, t), uv
        v, t = g.mesh(f)
        near = lambda q: g.read(q, v, 0)
        uv = np.stack([near(tone), np.clip(near(along), .02, .98)], 1)[t]
        uv[..., 0] = uv[:, :1, 0]  # one tone for each triangle, so no triangle goes across two locks
        return ((v * u + self.c) @ self.R.T + self.o, t), uv


def tail(points, width, depth=None, n=34, seed=3, even=False):
    """A ponytail, a braid end, a horse tail or a tassel: tapered locks around a curved line. It gives (mesh, uv) for fig.add(name, *tail(...)).
    points: 4 to 8 points in space, root first. From the picture: fig.view.point(px, py, near). width: half sizes across the picture, one
    for each point, in metres. depth: the same to the camera, or None for 0.8 of the width. Put a tie or a band over the root.
    even: True for one colour, to fit hair with comb()."""
    from scipy.interpolate import CubicSpline
    rng = np.random.default_rng(seed)
    P = np.asarray(points, float).reshape(-1, 3)
    u = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    u, width = u / u[-1], np.asarray(width, float)
    depth = width * .8 if depth is None else np.asarray(depth, float)
    line, steps, sides = CubicSpline(u, P), 44, 8
    ring = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    points, faces, uvs = [], [], []
    i, j = np.meshgrid(np.arange(steps - 1), np.arange(sides), indexing="ij")
    p, q = (i * sides + j).ravel(), (i * sides + (j + 1) % sides).ravel()
    face = np.r_[np.c_[p, q, q + sides], np.c_[p, q + sides, p + sides]]
    for k in range(n):
        far = 0 if k == 0 else (.55 if k % 3 == 0 else 1) * rng.uniform(.8, 1.02)
        end = 1 if k == 0 else 1 - .22 * rng.random() ** 1.6
        t = np.linspace(0, end, steps)
        f, d = t / end, unit(line(t, 1))
        a = k * 2.39996 + rng.uniform(-.5, .5) * f + .12 * np.sin(9 * f + k)
        x = unit(np.cross(d, (0, 1, 0)))
        y = np.cross(x, d)
        wide, deep, size = np.interp(t, u, width), np.interp(t, u, depth), .8 if k == 0 else .24
        middle = line(t) + (x * (wide * np.cos(a))[:, None] + y * (deep * np.sin(a))[:, None]) * (1 - size) * far
        round_ = size * np.where(f > .72, np.sqrt(np.clip(1 - ((f - .72) / .28) ** 2, .0004, 1)), 1)
        v = middle[:, None] + x[:, None] * (np.cos(ring) * (wide * round_)[:, None])[..., None] + y[:, None] * (np.sin(ring) * (deep * round_)[:, None])[..., None]
        tip = [steps * sides, steps * sides + 1]
        caps = np.array([(tip[0], (h + 1) % sides, h) for h in range(sides)] + [(tip[1], (steps - 1) * sides + h, (steps - 1) * sides + (h + 1) % sides) for h in range(sides)])
        mine = np.r_[face, caps]
        v = np.r_[v.reshape(-1, 3), middle[:1], middle[-1:]]
        c = v[mine]
        if np.einsum("ij,ij->i", c[:, 0] - v.mean(0), np.cross(c[:, 1] - v.mean(0), c[:, 2] - v.mean(0))).sum() < 0:
            mine = mine[:, ::-1]
        along = np.r_[np.repeat(t, sides), 0, end]
        faces.append(mine + k * len(v))
        points.append(v)
        tone = rng.uniform(.15, .9)
        uvs.append(np.stack([np.full(mine.shape, .45 + .15 * tone if even else tone), .02 + .96 * along[mine]], -1))
    return (np.concatenate(points), np.concatenate(faces)), np.concatenate(uvs)


# ---------------------------------------------------------------- Blender

def load_figure(path, looks, skin, white=None, iris=None, skin_triangles=60000):
    """Make the objects in build.py. looks: {part name: (material, number of triangles)}. A part without a look is an error.
    skin, white, iris: materials. Returns {name: object}, with "Body skin" and "Eyes". Units are metres."""
    import bmesh
    import bpy
    from bl_util import bake_modifiers
    d, out = np.load(path), {}

    def make(name, v, faces, material, uv=None, triangles=None, sub=0, fill=False):
        me = bpy.data.meshes.new(name)
        me.from_pydata(np.asarray(v, float).tolist(), [], [list(map(int, f)) for f in faces])
        if uv is not None:
            me.uv_layers.new(name="UVMap").data.foreach_set("uv", np.asarray(uv, np.float32).ravel())
        o = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(o)
        me.materials.append(material)
        if fill:
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=600)
            bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
            bm.to_mesh(me)
            bm.free()
        if sub:
            o.modifiers.new("s", "SUBSURF").levels = sub
        if triangles:
            n = sum(len(f) - 2 for f in faces) * 4 ** sub
            if n > triangles:
                o.modifiers.new("d", "DECIMATE").ratio = triangles / n
        if sub or triangles:
            o = bake_modifiers(o, name)
        o.data.shade_smooth()
        out[name] = o
        return o
    names = [k[2:] for k in d.files if k.startswith("v:")]
    missing = set(names) - set(looks)
    if missing:
        raise ValueError(f"No look for: {', '.join(sorted(missing))}")
    for n in names:
        t, uv = d["t:" + n], d["uv:" + n] if "uv:" + n in d.files else None
        make(n, d["v:" + n], t, looks[n][0], uv, looks[n][1])
    q, eye, v = d["body_q"], d["body_eye"], d["body_v"]
    for name, faces, sub in (("Body skin", ~eye[q[:, 0]] & ~d["body_hidden"][q].any(1), 1), ("Eyes", eye[q[:, 0]], 1)):
        if name == "Eyes" and white is None:
            continue
        quad, uv = q[faces], d["body_uv"][faces]
        keep = np.unique(quad)
        new = np.full(len(v), -1)
        new[keep] = np.arange(len(keep))
        rows = [[(new[a], tuple(c)) for j, (a, c) in enumerate(zip(f, t)) if a not in f[:j]] for f, t in zip(quad, uv)]
        make(name, v[keep], [[a for a, _ in r] for r in rows], skin if name == "Body skin" else white,
             [c for r in rows for _, c in r], skin_triangles if name == "Body skin" else None, sub, fill=name == "Body skin")
    if white is not None and iris is not None:
        bones, front = [str(b) for b in d["bones"]], -d["head_turn"][:, 1]
        eyes = out["Eyes"]
        eyes.data.materials.append(iris)
        middle = [d["bone_head"][bones.index("eye." + s)] for s in "LR"]
        for f in eyes.data.polygons:
            c = np.array(f.center)
            o = c - min(middle, key=lambda m: np.linalg.norm(c - m))
            if unit(o) @ front > .9:
                f.material_index = 1
    return out


def marks(path):
    """The places that figure.py kept with fig.mark()."""
    d = np.load(path)
    return {k[5:]: d[k] for k in d.files if k.startswith("mark:")}


def studs(name, places, profile, material, around=20):
    """Buttons, rivets, buckle pins, badges: one object with a turned shape on each place. places: (point, normal) pairs, as cloth.at() gives.
    profile: (radius, height above the surface) rows from the edge to the middle. Start below the surface: (.0009, -.0004)."""
    import bpy
    v, faces = [], []
    a = np.linspace(0, 2 * np.pi, around, endpoint=False)
    for p, n in places:
        n = unit(n)
        x = unit(np.cross(n, (0, 0, 1) if abs(n[2]) < .9 else (1, 0, 0)))
        y, first = np.cross(n, x), len(v)
        for r, h in profile:
            v += [np.asarray(p) + (x * math.cos(q) + y * math.sin(q)) * r + n * h for q in a]
        for i in range(len(profile) - 1):
            faces += [(first + i * around + j, first + i * around + (j + 1) % around, first + (i + 1) * around + (j + 1) % around, first + (i + 1) * around + j) for j in range(around)]
        faces += [tuple(first + j for j in range(around))[::-1], tuple(first + (len(profile) - 1) * around + j for j in range(around))]
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, q)) for q in v], [], faces)
    me.materials.append(material)
    me.shade_smooth()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def sheet(name, rows, material, thickness, bevel=None):
    """A folded sheet with a thickness, such as a collar(): one object from rows of points."""
    from bl_util import bake_modifiers
    from shape_util import grid_mesh
    o = grid_mesh(name, rows, material)
    m = o.modifiers.new("t", "SOLIDIFY")
    m.thickness, m.offset = thickness, 0
    m = o.modifiers.new("b", "BEVEL")
    m.width, m.segments, m.limit_method, m.angle_limit = bevel or thickness * .33, 2, "ANGLE", 1.0
    o = bake_modifiers(o, name)
    o.data.shade_smooth()
    return o
