"""Turn a product photo into a texture that projects cleanly onto the model.

Part of the 2dto3D photo-to-model skill. MIT licence. Runs with system Python 3, Pillow and
numpy (not inside Blender).

Usage:
  python3 prep_texture.py PHOTO.png OUT_PREFIX [--bg corners|white|saturation] [--metal gold|silver] [--normal]

Writes:
  OUT_PREFIX_color.png  the photo, cropped to the product, with the background replaced by nearby
                        product colour, so faces at the silhouette edge do not get white smears
  OUT_PREFIX_orm.png    (with --metal) glTF metallic-roughness image: G = roughness, B = metallic.
                        Pixels that look like the metal become metallic. Use it for logos and
                        hardware printed in the photo.
  OUT_PREFIX_normal.png (with --normal) a tangent-space normal map from fine photo detail
                        (quilting, grain, knit). Subtle; check it in the renders.
  OUT_PREFIX.json       the crop box in photo pixels, for UV projection (bl_util.planar_uv, bl_util.photo_uv)
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image, ImageFilter

sys.dont_write_bytecode = True  # keep __pycache__ out of the skill folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from measure import product_mask  # noqa: E402


def fill_background(im, mask):
    """Push product colour outwards into the background, in growing blur passes."""
    cur = np.asarray(im).astype(float)
    known = np.asarray(mask.filter(ImageFilter.MinFilter(5))) > 0
    for r in (4, 8, 16, 32, 64, 128):
        w = Image.fromarray((known * 255).astype("uint8")).filter(ImageFilter.BoxBlur(r))
        w = np.asarray(w).astype(float) / 255
        prem = cur * known[..., None]
        blurred = np.stack([np.asarray(Image.fromarray(prem[..., c].astype("uint8")).filter(ImageFilter.BoxBlur(r))) for c in range(3)], -1).astype(float)
        est = blurred / np.maximum(w[..., None], 1e-3)
        new = (w > 0.02) & ~known
        cur[new] = est[new]
        known = known | new
    return Image.fromarray(np.clip(cur, 0, 255).astype("uint8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photo")
    ap.add_argument("out_prefix")
    ap.add_argument("--bg", default="corners", choices=["corners", "white", "saturation"])
    ap.add_argument("--metal", choices=["gold", "silver"])
    ap.add_argument("--normal", action="store_true")
    ap.add_argument("--pad", type=float, default=0.02, help="crop margin, fraction of the box")
    a = ap.parse_args()

    im = Image.open(a.photo).convert("RGB")
    mask = product_mask(im, a.bg, holes=True)
    x0, y0, x1, y1 = product_mask(im, a.bg).getbbox()
    pw, ph = int((x1 - x0) * a.pad), int((y1 - y0) * a.pad)
    box = (max(0, x0 - pw), max(0, y0 - ph), min(im.width, x1 + pw), min(im.height, y1 + ph))
    color = fill_background(im, mask).crop(box)
    color.save(a.out_prefix + "_color.png")

    arr = np.asarray(color).astype(int)
    if a.metal:
        r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
        if a.metal == "gold":
            metal = (r > 110) & (r - b > 55) & (g - b > 25) & (g > 0.55 * r)
        else:
            metal = (np.abs(r - g) < 14) & (np.abs(g - b) < 14) & (r > 150)
        m = Image.fromarray((metal * 255).astype("uint8")).filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.GaussianBlur(1))
        m = np.asarray(m).astype(float) / 255
        orm = np.zeros(arr.shape, "uint8")
        orm[..., 0] = 255
        orm[..., 1] = ((0.5 * (1 - m) + 0.25 * m) * 255).astype("uint8")
        orm[..., 2] = (m * 255).astype("uint8")
        Image.fromarray(orm).save(a.out_prefix + "_orm.png")
        # The photo shows the studio in the metal. Give the metal one true colour (sRGB), and keep a
        # little of the fine detail, so that small print stays easy to read.
        true = np.array([255, 226, 158] if a.metal == "gold" else [252, 250, 245], float)
        lum = color.convert("L")
        fine = np.asarray(lum).astype(float) - np.asarray(lum.filter(ImageFilter.GaussianBlur(3))).astype(float)
        one = np.clip(true * (1 + np.clip(fine, -60, 0)[..., None] / 255), 0, 255)
        out = arr * (1 - m[..., None]) + one * m[..., None]
        Image.fromarray(out.astype("uint8")).save(a.out_prefix + "_color.png")
    if a.normal:
        lum = color.convert("L")
        hp = np.asarray(lum).astype(float) - np.asarray(lum.filter(ImageFilter.GaussianBlur(14))).astype(float)
        h = np.asarray(Image.fromarray(np.clip(hp + 128, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1.5))).astype(float) / 255
        k = 18.0
        n = np.dstack([-np.gradient(h, axis=1) * k, np.gradient(h, axis=0) * k, np.ones_like(h)])
        n /= np.linalg.norm(n, axis=2, keepdims=True)
        Image.fromarray(((n * 0.5 + 0.5) * 255).astype("uint8")).save(a.out_prefix + "_normal.png")
    with open(a.out_prefix + ".json", "w") as f:
        json.dump({"photo": a.photo, "crop_box_px": box, "product_box_px": [x0, y0, x1, y1]}, f)
    print("wrote", a.out_prefix + "_color.png", box)


if __name__ == "__main__":
    main()
