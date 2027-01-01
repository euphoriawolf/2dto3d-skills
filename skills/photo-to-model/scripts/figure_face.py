"""A cartoon face for a figure: large eyes, a small nose, a smile, eyelashes and eyebrows (skill v0.11).

Part of the 2dto3D photo-to-model skill. MIT licence. Run it with the `photo.run` command of doctor.py, like figure_util.py.
Use it for a cartoon, a game character or a toy with a stylized head. Do not use it for a realistic statue. Example:

    from figure_util import *
    from figure_face import *
    cartoon_head("rest.npz", "cartoon.npz", eyes=1.6, nose=.8)           # after figure_body.py, before Figure()
    fig = Figure("cartoon.npz")
    fig.pose(view, ..., sizes={"head": 1.5})                             # a cartoon head is also larger on its body
    eyes(fig, brow_tilt=-.2)                                             # parts: "Iris right", "Lashes right", "Eyebrow right", and left
    eye_picture("iris.png", outer=(58, 84, 40), inner=(150, 176, 92))
    fig.skin_picture("skin.png", (232, 170, 132), lips=(210, 118, 100), blush=(240, 128, 108))

In build.py, give load_figure() a look for each part: photo_material("Iris", "iris.png", roughness=.08) for the two irises, and a
flat_material() for the lashes and the eyebrows. Give it `white`, and leave `iris` out: the iris is a part here.
"""
import numpy as np

from figure_util import LIMBS, unit

FACE = ("eye", "oris", "levator", "special", "temporalis", "orbicularis", "risorius", "oculi", "tongue")


def _s(a, b, x):
    t = np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _smooth(a, sigma):
    from scipy.ndimage import gaussian_filter1d
    return gaussian_filter1d(np.asarray(a, float), sigma, axis=0, mode="nearest")


def cartoon_head(source, target, eyes=1.5, apart=1.08, nose=.8, mouth=.85, lips=.72, jaw=.05, skull=1.06, cheeks=.03, smile=.07, open=.3):
    """Change the realistic head in rest.npz into a cartoon head, and save it as a new file. The body below it becomes plain, like a shop
    mannequin, so the figure must wear clothes.
    Factors, 1 = no change: eyes (1.3 to 1.7), apart (the distance of the eyes), nose (.7 to 1.2: 1.1 or more on a wide or flat face),
    mouth (width), lips (height), skull.
    Amounts, 0 = none: jaw (narrower, to .15), cheeks (fuller, to .06), smile (to .07. More opens a dark gap at the corners of the mouth. Below 0 is sad. For a large smile, also put "mouth/mouth-angles-up": 1 in body.json), open (the eyelids, 0 to .5)."""
    from scipy.interpolate import LinearNDInterpolator
    d = dict(np.load(source))
    bones = [str(b) for b in d["bones"]]
    at = {b: i for i, b in enumerate(bones)}
    weight = lambda *start: d["wt"][:, [i for i, b in enumerate(bones) if b.startswith(start)]].sum(1)
    v, ball, H, T, Q = d["v"].astype(float), d["eye"], d["head"].astype(float), d["tail"].astype(float), d["q"]
    eye = {1: H[at["eye.L"]].copy(), -1: H[at["eye.R"]].copy()}
    D = np.linalg.norm(eye[1] - eye[-1])                                       # the unit: the distance of the eyes
    cx, ez = (eye[1][0] + eye[-1][0]) / 2, (eye[1][2] + eye[-1][2]) / 2
    head = weight("head", "jaw", *FACE)
    lip = (T[at["oris05"]] + T[at["oris01"]]) / 2
    h = v[(head > .6) & ~ball]
    top, near = h[:, 2].max(), np.abs(h[:, 0] - cx)
    chin = h[(near < .2 * D) & (h[:, 1] < lip[1] + .25 * D), 2].min()
    tip = h[(near < .25 * D) & (h[:, 2] < ez) & (h[:, 2] > lip[2])]
    tip = tip[tip[:, 1].argmin()]
    r0 = np.linalg.norm(v[ball & (v[:, 0] > cx)] - eye[1], axis=1).max()
    R = r0 * eyes                                                              # the eyeball before and after
    move = {k: np.array([(e[0] - cx) * (apart - 1), 0, 0]) for k, e in eye.items()}

    def warp(p, skin=None, smile=smile):
        """Move points. skin: False for the points of the eyeballs, or None for the bones."""
        p = np.array(p, float)
        q = p.copy()
        side = np.abs(p[:, 0] - cx)
        blob = lambda c, size, r: np.exp(-(np.linalg.norm((p - c) / size, axis=1) / (r * D)) ** 4)
        c = np.array([cx, tip[1] + .25 * D, tip[2] + .08 * D])
        q += (c - p) * ((1 - nose) * blob(c, [1, 1, 1.1], .42))[:, None]
        g = blob(lip, [1.25, 1, .75], .52)
        q[:, 0] += (cx - p[:, 0]) * (1 - mouth) * g
        q[:, 2] += (lip[2] - p[:, 2]) * (1 - lips) * blob(lip, [1.25, 1, .6], .5) + smile * D * g * _s(.15 * D, .42 * D, side)
        for k, e in eye.items():
            r = np.linalg.norm(p - e, axis=1) / r0
            g = 1 - _s(1.25, 2.9, r)
            if skin is not None:
                g = np.where(skin, g, (p[:, 0] - cx) * k > 0)
            q += ((p - e) * (eyes - 1) + move[k]) * g[:, None]
            if skin is None:
                continue
            m = e + move[k]                                                    # the lids slide over the eyeball, up and down
            a = q - m
            r = np.linalg.norm(a, axis=1) / R
            b = a.copy()
            b[:, 2] += np.sign(a[:, 2]) * np.where(a[:, 2] > 0, 1, .6) * open * R * (1 - _s(1.1, 2, r)) * _s(0, .3, np.abs(a[:, 2]) / R) \
                * (1 - _s(.75, 1.05, np.abs(a[:, 0]) / R)) * skin
            q = m + b * (np.linalg.norm(a, axis=1) / np.maximum(np.linalg.norm(b, axis=1), 1e-9))[:, None]
        if skin is not None:                                                   # no hollow between the eye and the cheek
            for k, e in eye.items():
                x, z = (q[:, 0] - e[0] - move[k][0]) * k, q[:, 2] - e[2]
                g = np.exp(-((x - .15 * R) / (1.15 * R)) ** 4) * np.exp(-((z + 3 * R) / (1.25 * R)) ** 2) * _s(1.08, 1.45, np.hypot(x, z) / R)
                q[:, 1] -= .4 * (eyes - 1) * D * g * _s(-.9 * D, -.3 * D, e[1] - p[:, 1]) * skin
        low = 1 - _s(chin, ez - .1 * D, p[:, 2])
        front = _s(-1.2 * D, .6 * D, tip[1] + 1.4 * D - p[:, 1])
        q[:, 0] += (cx - p[:, 0]) * jaw * low
        q[:, 2] += .06 * D * low * front
        g = np.exp(-(((side - .62 * D) / (.45 * D)) ** 2 + ((p[:, 2] - lip[2] - .32 * D) / (.5 * D)) ** 2)) * front * cheeks * D
        q[:, 0] += np.sign(p[:, 0] - cx) * 2 * g
        q[:, 1] -= g
        o = np.array([cx, tip[1] + 1.7 * D, ez - .2 * D])
        q += (p - o) * ((skull - 1) * _s(ez - .2 * D, top, p[:, 2]))[:, None]
        return p + (q - p) * _s(chin - .9 * D, chin - .1 * D, p[:, 2])[:, None]  # nothing below the neck

    new, plain = warp(v, ~ball), warp(v, ~ball, smile=0)
    e = np.unique(np.sort(np.r_[Q[:, [0, 1]], Q[:, [1, 2]], Q[:, [2, 3]], Q[:, [3, 0]]], 1), axis=0)
    e = e[e[:, 0] != e[:, 1]]
    count = np.maximum(np.bincount(e.ravel(), minlength=len(v)), 1)[:, None]

    def ease(x, where, n, back=None):
        """Smooth the skin n times. back: how much of the size comes back after each time."""
        x, where = x.copy(), where[:, None]
        for i in range(n):
            near = np.zeros_like(x)
            np.add.at(near, e[:, 0], x[e[:, 1]])
            np.add.at(near, e[:, 1], x[e[:, 0]])
            x += (near / count - x) * where * (.6 if back is None or i % 2 == 0 else -back)
        return x
    # No rings or bags around the eyes. The edge of the lids stays.
    r = np.min([np.linalg.norm(v - c, axis=1) for c in eye.values()], 0) / r0
    temple = _s(.95, 1.25, np.abs(v[:, 0] - cx) / D) * _s(2, 2.6, r) * (1 - _s(5, 6.5, r))
    above = _s(.35, .6, (v[:, 2] - ez) / r0)                                   # the fold of the upper lid also goes away
    ring = np.maximum(_s(1.12 - .08 * above, 1.5 - .3 * above, r) * (1 - _s(3, 4.2, r)), temple) * ~ball * (head > .6) * (1 - _s(eye[1][1] + .1 * D, eye[1][1] + .9 * D, v[:, 1]))
    def bridge(x):
        """A straight slope from the lower lid to the cheek. A hollow there is a dark ring."""
        x, on = x.copy(), np.flatnonzero((head > .6) & ~ball)
        for k, c in eye.items():
            c = c + move[k]
            a = x[on] - c
            far, way = np.hypot(a[:, 0], a[:, 2]) / R, np.arctan2(-a[:, 2], a[:, 0] * k)    # way: 90 degrees is down
            cell = np.clip((a[:, [0, 2]] / (.2 * R) + 25).astype(int), 0, 49) @ [50, 1]
            first = np.zeros(2500)
            np.minimum.at(first, cell, a[:, 1])
            skin = (a[:, 1] < first[cell] + .2 * R) & (far < 3.4)                 # the outer layer: not the mouth and not the folds of the lids
            f = LinearNDInterpolator(a[skin][:, [0, 2]], a[skin][:, 1])
            at = lambda s: f(R * s * np.cos(way) * k, -R * s * np.sin(way))
            m = skin & (far > .78) & (far < 2.5)
            i, far, way = on[m], far[m], way[m]
            low, high, t = at(.8), at(2.4), np.clip((far - .8) / 1.6, 0, 1)
            gap = np.nan_to_num(a[m, 1] - low - (high - low) * t + .1 * R * np.sin(np.pi * t))
            x[i, 1] -= np.clip(gap, 0, .4 * R) * _s(-.35, .15, np.sin(way)) * _s(.78, .9, far)
        return x
    def bags(x):
        """Where the skin below the lower lid is puffy. Not the nose."""
        w = np.zeros(len(x))
        for k, c in eye.items():
            a = x - c - move[k]
            far = np.hypot(a[:, 0], a[:, 2]) / R
            w = np.maximum(w, _s(.8, 1, far) * (1 - _s(1.25, 1.65, far)) * np.where(a[:, 2] < 0, 1, .2) * (1 - _s(.3, 1.1, a[:, 1] / R))
                           * _s(.24 * D, .34 * D, (x[:, 0] - cx) * k))
        return w * ~ball * (head > .6)
    new, plain = [ease(bridge(ease(x, ring, 20)), ring, 2) for x in (new, plain)]
    new, plain = [ease(x, bags(x), 60) for x in (new, plain)]
    d["smile"] = (new - plain).astype(np.float32)                              # skin_picture() paints the lips where they were
    # A plain body: no anatomy under the clothes.
    hip, tall = H[at["upperleg01.L"]][2], np.ptp(v[:, 2])
    trunk = np.maximum(_s(.3, .7, weight("spine", "breast", "pelvis", "root", "clavicle")),
                       _s(.25, .6, weight("upperleg01")) * _s(hip - .09 * tall, hip - .045 * tall, v[:, 2])) * (head < .05) * ~ball
    d["v"] = ease(new, trunk, 180, np.where(weight("breast") > .2, .25, .55)[:, None]).astype(d["v"].dtype)
    own = np.array([b.startswith(FACE) for b in bones])
    for name, a in (("head", H), ("tail", T)):
        b = warp(a)
        for k, n in ((1, "eye.L"), (-1, "eye.R")):
            b[at[n]] = a[at[n]] + move[k]
        a[own] = b[own]
        d[name] = a
    np.savez(target, **d)


def _lids(fig, side, n=61):
    """The eyeball and the edge of its lids: (middle, radius, direction to the ear, up, front, angles, opening at each angle)."""
    e, R = fig.head[fig.at["eye." + side]], fig.turned["head"]
    front, out, up = -R[:, 1], R[:, 0] * (1 if side == "L" else -1), R[:, 2]
    far = np.linalg.norm(fig.v[fig.eye] - e, axis=1)
    r = np.percentile(far[far < np.median(far)], 90)
    s = fig.skin - e
    far = np.linalg.norm(s, axis=1)
    near = (far < 1.22 * r) & (s @ front > 0)
    s, far = s[near], far[near]
    a, b = np.arctan2(s @ up, s @ out), np.arccos(np.clip(s @ front / far, -1, 1))
    t = np.linspace(-np.pi, np.pi, n)
    edge = np.full(n, np.nan)
    for i, x in enumerate(t):
        m = np.abs((a - x + np.pi) % (2 * np.pi) - np.pi) < .12
        if m.any():
            edge[i] = b[m].min()
    return e, r, out, up, front, t, np.where(np.isnan(edge), np.nanmedian(edge), edge)


def _strip(line, normal, wide, thick, k=10):
    """A closed strip along a line on a surface. wide, thick: half sizes for each point."""
    P, N, n = np.asarray(line, float), unit(np.asarray(normal, float)), len(line)
    d = unit(np.gradient(P, axis=0))
    s = unit(np.cross(d, N))
    N, a = np.cross(s, d), np.linspace(0, 2 * np.pi, k, endpoint=False)
    v = P[:, None] + s[:, None] * np.outer(wide, np.cos(a))[..., None] + N[:, None] * np.outer(thick, np.sin(a))[..., None]
    i, j = [x.ravel() for x in np.meshgrid(np.arange(n - 1), np.arange(k), indexing="ij")]
    A, B, h, m = i * k + j, i * k + (j + 1) % k, np.arange(k), n * k
    t = np.r_[np.c_[A, B, B + k], np.c_[A, B + k, A + k], np.c_[np.full(k, m), (h + 1) % k, h], np.c_[np.full(k, m + 1), m - k + h, m - k + (h + 1) % k]]
    v = np.r_[v.reshape(-1, 3), P[:1], P[-1:]]
    c = v[t] - P.mean(0)
    return v, t if np.einsum("ij,ij->", c[:, 0], np.cross(c[:, 1], c[:, 2])) > 0 else t[:, ::-1]


def eyes(fig, iris=.6, look=(0, 0), lash=1.0, brow_tilt=-.15, brow_bend=.3, brow_height=0.0, brow_width=1.0,
         turn_out=.06, wing=1.0):
    """The irises, the upper eyelashes and the eyebrows as parts: "Iris right", "Iris left", "Lashes right", "Eyebrow right" and so on. Use it after
    fig.pose(). iris: its size, .5 to .75. look: (to the left of the figure, up), -.3 to .3. lash: the thickness: .5 for a man or a boy, 0 for none.
    brow_tilt: + lifts the outer ends (bold or angry), - lowers them (friendly or sad). brow_bend: the arch. brow_height: + is higher, in eye
    sizes. brow_width: the thickness. turn_out: turns the two irises to the ears, to .2: give more if the figure looks at its nose.
    wing: the outer end of the lashes, 0 for a man. The brow_tilt of skin_picture() has a different scale."""
    from scipy.spatial import cKDTree
    face = fig.skin_limb == LIMBS.index("head")
    skin, normal = fig.skin[face], fig.skin_normal[face]
    for side, k, name in (("L", 1, " left"), ("R", -1, " right")):
        e, r, out, up, front, angle, edge = _lids(fig, side)
        g = unit(front + out * (look[0] * k + turn_out) + up * look[1])
        x = unit(out - g * (out @ g))
        y = np.cross(g, x) * k
        q, w = np.repeat(np.linspace(0, 1, 14), 64), np.tile(np.linspace(0, 2 * np.pi, 64, endpoint=False), 14)
        flat = np.outer(np.cos(w), x) + np.outer(np.sin(w), y)
        v = e + r * (1.062 - .05 * q ** 2)[:, None] * (g * np.cos(iris * q)[:, None] + flat * np.sin(iris * q)[:, None])
        uv = np.c_[.5 + .49 * q * np.cos(w) * k, .5 + .49 * q * np.sin(w)]
        i, j = [a.ravel() for a in np.meshgrid(np.arange(13), np.arange(64), indexing="ij")]
        a, b = i * 64 + j, i * 64 + (j + 1) % 64
        t = np.r_[np.c_[a, b, b + 64], np.c_[a, b + 64, a + 64]]
        c = v[t[400]]
        if np.cross(c[1] - c[0], c[2] - c[0]) @ g < 0:
            t = t[:, ::-1]
        fig.add("Iris" + name, (v, t), uv[t])
        if lash:                                                               # from the inner corner to past the outer corner
            s = np.linspace(np.radians(172), np.radians(-8), 40)
            a = _smooth(np.interp(s, angle, edge) + .05, 2.2)[:, None]
            line = e + 1.13 * r * (front * np.cos(a) + (np.outer(np.cos(s), out) + np.outer(np.sin(s), up)) * np.sin(a))
            line = np.r_[line, [line[-1] + (out * .9 + up * .55 - front * .35) * r * (.03 + .19 * wing)]]
            w = r * lash * np.interp(np.r_[np.linspace(0, 1, 40), 1.06], [0, .25, .7, .95, 1.06], [.02, .075, .12, .11, .015])
            fig.add("Lashes" + name, _strip(line, line - e, w, .7 * w))
        j = np.linspace(-1, 1, 36)
        line = e + np.outer(r * 1.02 * (j + .12), out) + np.outer(r * (1.6 + brow_height + brow_tilt * j - brow_bend * j ** 2), up)
        near = np.flatnonzero((skin - e) @ front > -.5 * r)
        i = near[cKDTree((skin[near] - e) @ np.c_[out, up]).query((line - e) @ np.c_[out, up], k=6)[1]]
        n = unit(_smooth(normal[i].mean(1), 3))
        line = line + np.outer(_smooth(((skin[i] - e) @ front).mean(1), 2), front) + n * r * .035
        w = r * .15 * brow_width * np.interp(j, [-1, -.85, -.2, .5, 1], [.55, .95, 1, .7, .12])
        fig.add("Eyebrow" + name, _strip(line, n, w, np.minimum(w, .1 * r)))


def eye_picture(path, outer=(58, 84, 40), inner=(150, 176, 92), pupil=.43, size=512):
    """The picture of an iris with a pupil, a dark rim and two lights, for the "Iris" parts. outer, inner: its colours, 0 to 255. pupil: its size."""
    from PIL import Image
    y, x = np.mgrid[0:size, 0:size]
    x, y = (x + .5) / size * 2 - 1, 1 - (y + .5) / size * 2
    r, a = np.hypot(x, y), np.arctan2(y, x)
    t = np.clip((r - pupil) / .5, 0, 1)
    step = lambda low, high: np.clip((r - low) / (high - low), 0, 1)[..., None]
    c = np.array(inner) * (1 - t)[..., None] + np.array(outer) * t[..., None]
    c = c * (.86 + .1 * (1 + np.sin(a * 46 + 2 * np.sin(a * 7))) * (1 - t) + .28 * np.clip(-y, 0, 1))[..., None]
    c = c * (1 - .8 * step(.84, .97))
    c = c * step(pupil, pupil + .06) + np.array((14, 12, 12)) * (1 - step(pupil, pupil + .06))
    for u, v, q in ((-.3, .36, .19), (.3, -.34, .09)):
        w = np.clip((q - np.hypot(x - u, y - v)) / .03, 0, 1)[..., None]
        c = c * (1 - w) + 250 * w
    Image.fromarray(np.clip(c, 0, 255).astype("uint8")).save(path)
