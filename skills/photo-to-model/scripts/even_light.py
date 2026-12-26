"""Take the light of the studio out of a product photo, before its colour goes on a model (skill v0.6).

Part of the 2dto3D photo-to-model skill. MIT licence. Runs with system Python 3, Pillow and numpy.

Usage:
  python3 even_light.py PHOTO.png OUT_PREFIX [--bg white|corners|saturation] [--strength 0.85]
                        [--keep-cast] [--print]

It writes OUT_PREFIX_even.png (use it in place of the photo for the colour), OUT_PREFIX_even_pair.png
(the photo, the result and the light that it removed: look at it) and OUT_PREFIX_even.json.

What it does:
  1. A white or grey background with a colour cast: it corrects the photo so that the background is neutral.
  2. It finds the materials of the product by colour, and removes the slow change of brightness inside
     each one. Small detail stays: weave, grain, stitches.
  3. It replaces glare with the colour around it.

Do not use the result for polished metal, chrome, mirrors or glass. A photo of these shows the studio and
not a colour. Use metal_material() from bl_util.py.

--print      the product has a large light and dark pattern in one colour. It lowers the strength to 0.4.
--strength   0 to 1. Use a lower value if the pair shows that a real pattern becomes weaker.

It cannot know if a slow change of brightness is light or a real fade (dyed cloth, burnt wood). Look at
the pair. Use the photo itself for the outline and the relief: this file is for the colour only.
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from measure import product_mask  # noqa: E402


def linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def lab(rgb):
    x = rgb @ np.array([[.4124, .2126, .0193], [.3576, .7152, .1192], [.1805, .0722, .9505]]) / [.9505, 1, 1.089]
    f = np.where(x > .008856, np.cbrt(np.maximum(x, 1e-9)), 7.787 * x + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def blur(a, sigma):
    """Three box filters: close to a Gaussian filter, and fast for a large sigma."""
    r = max(1, int(round(sigma)))
    for _ in range(3):
        for axis in (0, 1):
            pad = [(0, 0)] * a.ndim
            pad[axis] = (r + 1, r)
            c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
            n = c.shape[axis]
            a = (np.take(c, range(2 * r + 1, n), axis) - np.take(c, range(0, n - 2 * r - 1), axis)) / (2 * r + 1)
    return a


def small(a, side=420):
    im = [Image.fromarray(a[..., i].astype("float32")) for i in range(a.shape[-1])]
    k = min(1, side / max(im[0].size))
    size = [max(8, round(v * k)) for v in im[0].size]
    return np.stack([np.asarray(i.resize(size, Image.BOX)) for i in im], -1)


def materials(rgb, mask, most=5):
    """Group the pixels by colour, with little weight on the brightness: a shadow is not a material."""
    p = lab(rgb) * [0.3, 1, 1]
    x = p[mask]
    rng = np.random.default_rng(0)
    x = x[rng.permutation(len(x))[:20000]]
    centres = [np.median(x, 0)]
    for _ in range(most - 1):  # start far apart
        d = np.min([((x - c) ** 2).sum(-1) for c in centres], 0)
        far = x[np.argsort(d)[int(len(x) * 0.97)]]
        if np.sqrt(np.min([((far - c) ** 2).sum() for c in centres])) < 13:
            break
        centres.append(far)
    c = np.array(centres)
    for _ in range(12):
        near = ((x[:, None] - c) ** 2).sum(-1).argmin(1)
        c = np.array([x[near == i].mean(0) if (near == i).any() else c[i] for i in range(len(c))])
    keep = [0]
    for i in range(1, len(c)):  # join two groups of one colour
        if min(np.linalg.norm(c[i] - c[k]) for k in keep) > 9:
            keep.append(i)
    return c[keep]


def even(photo, mask, strength=0.85, keep_cast=False):
    rgb = linear(np.asarray(photo.convert("RGB")).astype("float64") / 255)
    m = np.asarray(mask.resize(photo.size)) > 127
    report = {"cast_removed": None, "materials": []}
    back = rgb[~m]
    if len(back) > 500 and not keep_cast:
        b = np.median(back, 0)
        off = b / b.mean()
        if b.mean() > 0.25 and 0.012 < np.abs(off - 1).max() < 0.2:
            rgb = rgb / off
            report["cast_removed"] = [round(float(v), 3) for v in off]
    k = small(np.dstack([rgb, m]))
    lo, lm = k[..., :3], k[..., 3] > 0.95
    lm = lm if lm.sum() > 400 else k[..., 3] > 0.5
    size = np.sqrt(lm.sum())
    cs = materials(lo, lm)
    p = lab(lo) * [0.3, 1, 1]
    d2 = ((p[..., None, :] - cs) ** 2).sum(-1)
    soft = np.exp(-(d2 - d2.min(-1, keepdims=True)) / 60)
    soft /= soft.sum(-1, keepdims=True)
    y = lo @ [.2126, .7152, .0722]
    ly = np.log(np.maximum(y, 0.002))
    sat = 1 - lo.min(-1) / np.maximum(lo.max(-1), 1e-4)
    light, glare = np.zeros_like(ly), np.zeros_like(ly)
    fill = np.zeros_like(lo)
    for i in range(len(cs)):
        w = soft[..., i] * lm
        own = lm & (d2.argmin(-1) == i)
        if own.sum() < 60:
            continue
        mid, s0 = np.median(ly[own]), np.median(sat[own])
        # Glare: brighter than its surroundings, and paler than the material.
        near = blur(ly * w, size * 0.05) / np.maximum(blur(w, size * 0.05), 1e-3)
        g = np.clip((ly - np.maximum(near, mid) - 0.25) / 0.35, 0, 1) * (np.clip((s0 - sat - 0.06) / 0.12, 0, 1) if s0 > 0.2 else (y > 0.88))
        g *= own
        w2 = w * (1 - g) + 1e-6
        slow = blur(ly * w2, size * 0.07) / np.maximum(blur(w2, size * 0.07), 1e-5)
        spread = float(np.percentile(slow[own], 95) - np.percentile(slow[own], 5))
        colour = np.median(lo[own], 0)
        share = float(own.sum() / lm.sum())
        light += soft[..., i] * (slow - mid)
        fill += soft[..., i, None] * np.stack([blur(lo[..., c] * w2, size * 0.05) / np.maximum(blur(w2, size * 0.05), 1e-5) for c in range(3)], -1)
        glare = np.maximum(glare, g)
        report["materials"].append({"share": round(share, 3), "srgb": [int(v) for v in srgb(colour) * 255],
                                    "light_ratio": round(float(np.exp(spread)), 2), "glare_share": round(float((g > 0.5).sum() / own.sum()), 3)})
    up = lambda a: np.asarray(Image.fromarray(a.astype("float32")).resize(photo.size, Image.BICUBIC))
    L, G = np.clip(up(light), -1.6, 1.6), np.clip(up(glare), 0, 1)[..., None]
    F = np.stack([up(fill[..., c]) for c in range(3)], -1)
    out = rgb * (1 - G) + F * G
    out = out * np.exp(-strength * L)[..., None]
    out = np.where(m[..., None], out, rgb)
    return out, L, m, report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photo")
    ap.add_argument("prefix")
    ap.add_argument("--bg", default="corners", choices=["corners", "white", "saturation"])
    ap.add_argument("--strength", type=float)
    ap.add_argument("--keep-cast", action="store_true")
    ap.add_argument("--print", dest="pattern", action="store_true")
    a = ap.parse_args()
    im = Image.open(a.photo).convert("RGB")
    mask = product_mask(im, a.bg, holes=True)
    # Pale glare can look like background. Keep only the large gaps, such as a handle loop.
    gap = (np.asarray(product_mask(im, a.bg)) > 127) & (np.asarray(mask) < 128)
    wide = max(3, 0.035 * np.sqrt((np.asarray(mask) > 127).sum()))
    large = blur((blur(gap.astype(float), wide) > 0.9).astype(float), wide * 1.6) > 0.02
    mask = Image.fromarray(((np.asarray(mask) > 127) | (gap & ~large)).astype("uint8") * 255)
    strength = a.strength if a.strength is not None else 0.4 if a.pattern else 0.85
    out, light, m, report = even(im, mask, strength, a.keep_cast)
    done = Image.fromarray((srgb(out) * 255 + 0.5).astype("uint8"))
    done.save(a.prefix + "_even.png")
    shade = Image.fromarray((np.where(m, np.clip(128 + 80 * light, 0, 255), 255)).astype("uint8")).convert("RGB")
    pair = [im.copy(), done.copy(), shade]
    for p in pair:
        p.thumbnail((700, 700))
    sheet = Image.new("RGB", (sum(p.width for p in pair) + 20, pair[0].height), "white")
    x = 0
    for p in pair:
        sheet.paste(p, (x, 0))
        x += p.width + 10
    sheet.save(a.prefix + "_even_pair.png")
    json.dump(report, open(a.prefix + "_even.json", "w"), indent=1)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
