"""Silhouette overlap between product photos and the rendered model (Phase 0 spike).

Usage:
  python3 compare.py RENDER_DIR PHOTO.png [PHOTO.png ...]

For each photo: make a mask of the product (the background is the colour of the photo's
corners), then find the render silhouette (sil_*.png from render_check.py) that matches it best.
Both masks are cropped to their bounding box and scaled to the same square, so the score
measures shape, not position or size. Size is checked separately against the real dimension.

Prints, and writes RENDER_DIR/compare.json: best IoU per photo, and the view that gave it.
IoU 1.0 is a perfect match. Treat about 0.85 or more as a good shape match.

Limits: the score is only useful for a photo that shows the whole product on a plain background.
A close-up, a white product on white, or a floor shadow gives a wrong mask. Check the
mask_<photo>.png files it writes before you trust a score.
"""
import glob
import json
import os
import sys

from PIL import Image, ImageChops, ImageFilter

SIDE = 128


def crop_square(mask):
    box = mask.getbbox()
    if not box:
        return None
    m = mask.crop(box)
    w, h = m.size
    s = max(w, h)
    sq = Image.new("L", (s, s), 0)
    sq.paste(m, ((s - w) // 2, (s - h) // 2))
    return sq.resize((SIDE, SIDE), Image.NEAREST)


def fill_holes(mask):
    # Anything not reachable from the border through background counts as product. Applied to
    # photo and render alike, so enclosed gaps (a handle loop) are treated the same on both sides.
    from PIL import ImageDraw
    inv = mask.point(lambda v: 0 if v else 255)
    framed = Image.new("L", (inv.width + 2, inv.height + 2), 255)
    framed.paste(inv, (1, 1))
    ImageDraw.floodfill(framed, (0, 0), 128)
    return framed.crop((1, 1, inv.width + 1, inv.height + 1)).point(lambda v: 0 if v == 128 else 255)


def photo_mask(path):
    im = Image.open(path).convert("RGB")
    im.thumbnail((512, 512))
    w, h = im.size
    corners = [im.getpixel(p) for p in [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)]]
    bg = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
    diff = ImageChops.difference(im, Image.new("RGB", im.size, bg)).convert("L")
    mask = diff.point(lambda v: 255 if v > 18 else 0).filter(ImageFilter.MedianFilter(5))
    return fill_holes(mask)


def render_mask(path):
    a = Image.open(path).convert("RGBA").getchannel("A")
    return fill_holes(a.point(lambda v: 255 if v > 127 else 0))


def iou(a, b):
    pa, pb = a.load(), b.load()
    inter = union = 0
    for y in range(SIDE):
        for x in range(SIDE):
            va, vb = pa[x, y] > 0, pb[x, y] > 0
            inter += va and vb
            union += va or vb
    return inter / union if union else 0.0


def main():
    render_dir, photos = sys.argv[1], sys.argv[2:]
    sils = {}
    for p in sorted(glob.glob(os.path.join(render_dir, "sil_*.png"))):
        m = crop_square(render_mask(p))
        if m:
            sils[os.path.basename(p)] = m
            sils[os.path.basename(p) + " (mirrored)"] = m.transpose(Image.FLIP_LEFT_RIGHT)
    results = {}
    for photo in photos:
        pm = crop_square(photo_mask(photo))
        if pm is None or not sils:
            results[os.path.basename(photo)] = {"iou": 0.0, "view": None}
            continue
        best = max(((iou(pm, m), name) for name, m in sils.items()), key=lambda t: t[0])
        results[os.path.basename(photo)] = {"iou": round(best[0], 3), "view": best[1]}
        pm.save(os.path.join(render_dir, "mask_" + os.path.basename(photo)))
    with open(os.path.join(render_dir, "compare.json"), "w") as f:
        json.dump(results, f, indent=2)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
