"""Silhouette overlap between product photos and the rendered model (skill v0.6).

Usage:
  python3 compare.py RENDER_DIR PHOTO.png [PHOTO.png ...]
  python3 compare.py RENDER_DIR --pairs PHOTO.png [PHOTO.png ...]
  ... --bg saturation    use this when a floor shadow joins a coloured product

--pairs needs the match_<photo>.png files from render_check.py --match. It writes
RENDER_DIR/pairs.png: each photo (left) next to the model from the same angle (right), and prints
the outline overlap from that angle and the mean colour of both. --out NAME.png changes the file name. Give this sheet to the critic.
It also writes outline_<photo>.png, a map of the outline faults: red = the model is there and the product is not, blue = the
product is there and the model is not. It prints the largest faults, with the area as in tiles_<photo>.png.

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

from PIL import Image, ImageChops, ImageFilter, ImageStat

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from measure import product_mask  # noqa: E402

SIDE = 128
BG = "corners"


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


def photo_mask(path, filled=True):
    im = Image.open(path).convert("RGB")
    im.thumbnail((512, 512))
    if BG == "saturation":
        return product_mask(im, BG, holes=not filled)
    w, h = im.size
    corners = [im.getpixel(p) for p in [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)]]
    bg = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
    diff = ImageChops.difference(im, Image.new("RGB", im.size, bg)).convert("L")
    mask = diff.point(lambda v: 255 if v > 18 else 0).filter(ImageFilter.MedianFilter(5))
    return fill_holes(mask) if filled else mask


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


def mean_colour(im, mask):
    """Average sRGB colour of the product, as hex."""
    return "#" + "".join(f"{round(v):02x}" for v in ImageStat.Stat(im.convert("RGB"), mask).mean)


def on_white(im, size=768):
    """Crop to the product, scale it to fit, and centre it on a white square."""
    im = im.convert("RGBA")
    sheet = Image.new("RGBA", (size, size), "white")
    im.thumbnail((size - 24, size - 24))
    if max(im.size) < size - 24:
        k = (size - 24) / max(im.size)
        im = im.resize((round(im.width * k), round(im.height * k)))
    sheet.alpha_composite(im, ((size - im.width) // 2, (size - im.height) // 2))
    return sheet.convert("RGB")


def outline_map(photo, match, out, side=256):
    """Lay the outline of the model on the photo in the best way, then mark where the two are different."""
    import numpy as np
    from scipy.ndimage import distance_transform_edt, label
    a, b = photo_mask(photo), render_mask(match)
    a, b = a.crop(a.getbbox()), b.crop(b.getbbox())

    def put(m, height):
        m = m.resize((max(1, round(m.width * height / m.height)), round(height)), Image.BILINEAR)
        sheet = Image.new("L", (3 * side, 2 * side), 0)
        sheet.paste(m, ((3 * side - m.width) // 2, (2 * side - m.height) // 2))
        return np.asarray(sheet) > 127
    size = side * min(1, 2 * a.height / a.width)
    pa, best = put(a, size), (-1, 1, 0, 0)
    fa = np.fft.rfft2(pa)
    for k in np.linspace(.9, 1.1, 21):  # size and place that give the largest overlap
        pb = put(b, size * k)
        both = np.fft.irfft2(fa * np.conj(np.fft.rfft2(pb)), pa.shape)
        y, x = np.unravel_index(both.argmax(), both.shape)
        same = both[y, x] / (pa.sum() + pb.sum() - both[y, x])
        best = max(best, (same, k, y, x))
    pb = np.roll(put(b, size * best[1]), best[2:], (0, 1))
    ys, xs = np.nonzero(pa)
    top, left, high, wide = ys.min(), xs.min(), np.ptp(ys) + 1, np.ptp(xs) + 1
    whole, faults = max(high, wide), []
    picture = np.full((*pa.shape, 3), 255, np.uint8)
    picture[pa & pb] = 205
    for wrong, colour, text in ((pb & ~pa, (225, 60, 50), "model too large"), (pa & ~pb, (50, 100, 230), "model missing")):
        picture[wrong] = colour
        deep, (parts, n) = distance_transform_edt(wrong), label(wrong)
        for i in range(1, n + 1):
            y, x = np.unravel_index(np.where(parts == i, deep, 0).argmax(), deep.shape)
            row, column = (min(2, max(0, int(3 * (v - o) / s))) for v, o, s in ((y, top, high), (x, left, wide)))
            faults.append((2 * deep[y, x] / whole * 100, f"{text} at {'ABC'[row]}{column + 1}"))
    ys, xs = np.nonzero(pa | pb)
    im = Image.fromarray(picture[max(0, ys.min() - 6):ys.max() + 7, max(0, xs.min() - 6):xs.max() + 7])
    im.resize((im.width * 2, im.height * 2), Image.NEAREST).save(out)
    faults = [f"{text}, {wide_:.0f} % of the product" for wide_, text in sorted(faults, reverse=True)[:5] if wide_ >= 1.5]
    return best[0], faults


def pairs(render_dir, photos, name="pairs.png"):
    rows = []
    for photo in photos:
        stem = os.path.splitext(os.path.basename(photo))[0]
        match = os.path.join(render_dir, f"match_{stem}.png")
        if not os.path.exists(match):
            raise SystemExit(f"{match} does not exist: run render_check.py --match first")
        im, mask = Image.open(photo).convert("RGB"), photo_mask(photo)
        box = mask.getbbox() or (0, 0, *mask.size)
        k = im.width / mask.width
        model = Image.open(match).convert("RGBA")
        same = iou(crop_square(photo_mask(photo)), crop_square(render_mask(match)))
        print(f"{stem}: outline overlap from the angle of the photo {same:.3f}, mean colour photo {mean_colour(im, photo_mask(photo, filled=False).resize(im.size))}, "
              f"model {mean_colour(model, model.getchannel('A'))}")
        try:
            same, faults = outline_map(photo, match, os.path.join(render_dir, f"outline_{stem}.png"))
            print(f"outline of {stem}: overlap {same:.3f} in the best position. {'; '.join(faults) or 'No fault is wider than 1.5 %'}")
        except ImportError:
            print("The outline map needs scipy: use the photo.run command of doctor.py")
        im = im.crop(tuple(round(v * k) for v in box))
        rows.append((on_white(im), on_white(model.crop(model.getchannel("A").getbbox()))))
    sheet = Image.new("RGB", (1536, 768 * len(rows)), "white")
    for i, (left, right) in enumerate(rows):
        sheet.paste(left, (0, 768 * i))
        sheet.paste(right, (768, 768 * i))
    out = os.path.join(render_dir, name)
    sheet.save(out)
    print(out)


def main():
    global BG
    if "--bg" in sys.argv:
        i = sys.argv.index("--bg")
        BG = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        if BG not in ("corners", "saturation"):
            raise SystemExit("--bg takes corners or saturation")
        del sys.argv[i:i + 2]
    name = "pairs.png"
    if "--out" in sys.argv:
        i = sys.argv.index("--out")
        name = sys.argv[i + 1]
        del sys.argv[i:i + 2]
    if sys.argv[2:3] == ["--pairs"]:
        return pairs(sys.argv[1], sys.argv[3:], name)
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
