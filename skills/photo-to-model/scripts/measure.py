"""Measure a product photo: its mask, its outline row by row and column by column, in metres.

Part of the 2dto3D photo-to-model skill. MIT licence. Runs with system Python 3 and Pillow
(not inside Blender, which has no Pillow).

Usage:
  python3 measure.py PHOTO.png --known width=0.29 [--bg white|corners|saturation] [--out out.json]

--known gives one real dimension of what the photo shows, in metres: width (horizontal extent of
the product in this photo) or height (vertical extent). The script turns pixels into metres with it.

Writes JSON:
  bbox_px            [x0, y0, x1, y1] of the product
  metres_per_px      scale from --known
  width_m, height_m  real extent of the product in this photo
  rows               [[z_m, left_m, right_m], ...]  z from the bottom of the product, x from its
                     horizontal centre; use for lathe profiles and lofted cages
  cols               [[x_m, bottom_m, top_m], ...]  x from the left edge; use for side profiles
  mask               path of the mask PNG it saved (white = product). Look at it.

--grid writes PHOTO_grid.png and stops: the photo, larger, with a numbered pixel grid. Use it to read
the pixel position of a logo corner, a seam or a lace. --area x0,y0,x1,y1 shows one part larger.

--bg chooses how the background is found:
  corners (default)  the colour of the photo corners
  white              pure white; use for white-background packshots
  saturation         HSV saturation above 60; use when the floor shadow joins the product
                     (a coloured product on a grey background)
"""
import argparse
import json
import os

from PIL import Image, ImageChops, ImageDraw, ImageFilter


def fill_holes(mask):
    inv = mask.point(lambda v: 0 if v else 255)
    framed = Image.new("L", (inv.width + 2, inv.height + 2), 255)
    framed.paste(inv, (1, 1))
    ImageDraw.floodfill(framed, (0, 0), 128)
    return framed.crop((1, 1, inv.width + 1, inv.height + 1)).point(lambda v: 0 if v == 128 else 255)


def product_mask(im, bg="corners", threshold=18, holes=False):
    """White = product. holes=False fills enclosed gaps (a handle loop) as product, which is right
    for outlines; holes=True keeps them as background, which is right for texture prep."""
    if bg == "saturation":
        s = im.convert("HSV").getchannel("S")
        m = s.point(lambda v: 255 if v > 60 else 0)
    else:
        if bg == "white":
            colour = (255, 255, 255)
        else:
            w, h = im.size
            corners = [im.getpixel(p) for p in [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)]]
            colour = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
        diff = ImageChops.difference(im, Image.new("RGB", im.size, colour)).convert("L")
        m = diff.point(lambda v: 255 if v > threshold else 0)
    m = m.filter(ImageFilter.MedianFilter(5))
    return m if holes else fill_holes(m)


def draw_grid(path, area=None):
    im = Image.open(path).convert("RGB")
    x0, y0, x1, y1 = area or (0, 0, im.width, im.height)
    k = max(1, min(8, round(1500 / max(x1 - x0, y1 - y0))))
    big = im.crop((x0, y0, x1, y1)).resize(((x1 - x0) * k, (y1 - y0) * k), Image.LANCZOS)
    d = ImageDraw.Draw(big, "RGBA")
    step = next(s for s in (5, 10, 20, 50, 100, 200, 500) if s * k >= 55)
    for x in range((x0 // step + 1) * step, x1, step):
        d.line([((x - x0) * k, 0), ((x - x0) * k, big.height)], fill=(255, 0, 80, 110))
        d.text(((x - x0) * k + 2, 2), str(x), fill=(220, 0, 60))
    for y in range((y0 // step + 1) * step, y1, step):
        d.line([(0, (y - y0) * k), (big.width, (y - y0) * k)], fill=(0, 90, 255, 110))
        d.text((2, (y - y0) * k + 1), str(y), fill=(0, 60, 220))
    out = os.path.splitext(path)[0] + "_grid.png"
    big.save(out)
    print("wrote", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photo")
    ap.add_argument("--known", help="width=METRES or height=METRES")
    ap.add_argument("--bg", default="corners", choices=["corners", "white", "saturation"])
    ap.add_argument("--threshold", type=int, default=18)
    ap.add_argument("--step", type=int, default=4, help="sample every N pixels")
    ap.add_argument("--holes", action="store_true", help="keep enclosed gaps (handle openings) as background")
    ap.add_argument("--out")
    ap.add_argument("--grid", action="store_true", help="only draw a numbered pixel grid on the photo")
    ap.add_argument("--area", help="with --grid: x0,y0,x1,y1 in pixels")
    a = ap.parse_args()
    if a.grid:
        return draw_grid(a.photo, tuple(int(v) for v in a.area.split(",")) if a.area else None)
    if not a.known:
        ap.error("--known is required (width=METRES or height=METRES)")

    im = Image.open(a.photo).convert("RGB")
    mask = product_mask(im, a.bg, a.threshold, holes=a.holes)
    box = mask.getbbox()
    if not box:
        raise SystemExit("no product found in the photo: try --bg white or --bg saturation")
    x0, y0, x1, y1 = box
    axis, value = a.known.split("=")
    px = (x1 - x0) if axis == "width" else (y1 - y0)
    mpp = float(value) / px
    cx = (x0 + x1) / 2
    p = mask.load()

    rows = []
    for y in range(y1 - 1, y0 - 1, -a.step):
        xs = [x for x in range(x0, x1) if p[x, y]]
        if xs:
            rows.append([round((y1 - 1 - y) * mpp, 5), round((min(xs) - cx) * mpp, 5), round((max(xs) - cx) * mpp, 5)])
    cols = []
    for x in range(x0, x1, a.step):
        ys = [y for y in range(y0, y1) if p[x, y]]
        if ys:
            cols.append([round((x - x0) * mpp, 5), round((y1 - 1 - max(ys)) * mpp, 5), round((y1 - 1 - min(ys)) * mpp, 5)])

    base = os.path.splitext(a.out or a.photo)[0]
    if not a.out and not os.access(os.path.dirname(os.path.abspath(a.photo)), os.W_OK):
        base = os.path.basename(base)  # the folder of the photo is read-only: write here
    mask_path = base + "_mask.png"
    mask.save(mask_path)
    out = {
        "photo": a.photo,
        "bbox_px": [x0, y0, x1, y1],
        "image_px": list(im.size),
        "metres_per_px": mpp,
        "width_m": round((x1 - x0) * mpp, 5),
        "height_m": round((y1 - y0) * mpp, 5),
        "rows": rows,
        "cols": cols,
        "mask": mask_path,
    }
    with open(a.out or base + "_measure.json", "w") as f:
        json.dump(out, f)
    print(json.dumps({k: v for k, v in out.items() if k not in ("rows", "cols")}, indent=1))


if __name__ == "__main__":
    main()
