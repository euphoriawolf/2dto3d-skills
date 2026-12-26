"""Put each area of the photo beside the same area of the model (2dto3D photo-to-model skill). MIT licence.

  python3 tiles.py CHECK_DIR PHOTO ... [--bg saturation]

Run render_check.py --match first. This cuts the product in the photo and in the model into 3 by 3 areas and
writes CHECK_DIR/tiles_<photo>.png. In each pair the photo is on the left and the model is on the right. The
name of the area is above it: A1 is top left, C3 is bottom right. The areas are the same in each round, so a
small fault cannot stay out of the picture.
"""
import os
import sys

from PIL import Image, ImageDraw

import compare

SIZE, GAP, TOP = 330, 12, 16


def model_picture(path):
    m = Image.open(path).convert("RGBA")
    m = m.crop(m.getchannel("A").getbbox())
    white = Image.new("RGBA", m.size, "white")
    white.alpha_composite(m)
    return white.convert("RGB")


def tiles(check, photo_path):
    name = os.path.splitext(os.path.basename(photo_path))[0]
    photo, mask = Image.open(photo_path), compare.photo_mask(photo_path)
    if photo.mode in ("RGBA", "LA", "P"):
        photo = photo.convert("RGBA")
        white = Image.new("RGBA", photo.size, "white")
        white.alpha_composite(photo)
        photo = white
    k = photo.width / mask.width
    pair = [photo.convert("RGB").crop([round(v * k) for v in mask.getbbox()]), model_picture(f"{check}/match_{name}.png")]
    # Each area is a little larger than a third, so a part on a border is whole in one of them.
    over = 0.02
    cells = [[None] * 3 for _ in range(3)]
    for r in range(3):
        for c in range(3):
            box = (max(0, c / 3 - over), max(0, r / 3 - over), min(1, (c + 1) / 3 + over), min(1, (r + 1) / 3 + over))
            cut = []
            for im in pair:
                w, h = im.size
                part = im.crop((round(box[0] * w), round(box[1] * h), round(box[2] * w), round(box[3] * h)))
                s = SIZE / max(part.size)
                cut.append(part.resize((max(1, round(part.width * s)), max(1, round(part.height * s))), Image.LANCZOS))
            cells[r][c] = cut
    wide = max(p.width for row in cells for cut in row for p in cut)
    high = max(p.height for row in cells for cut in row for p in cut)
    sheet = Image.new("RGB", (3 * (2 * wide + 4) + 2 * GAP, 3 * (high + TOP) + 2 * GAP), (120, 120, 120))
    draw = ImageDraw.Draw(sheet)
    for r in range(3):
        for c in range(3):
            x, y = c * (2 * wide + 4 + GAP), r * (high + TOP + GAP)
            draw.text((x + 4, y + 2), f"{'ABC'[r]}{c + 1}   photo | model", fill="white")
            for i, p in enumerate(cells[r][c]):
                sheet.paste(p, (x + i * (wide + 4), y + TOP))
    out = f"{check}/tiles_{name}.png"
    sheet.save(out)
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--bg" in args:
        i = args.index("--bg")
        compare.BG = args[i + 1]
        del args[i:i + 2]
    if len(args) < 2:
        sys.exit(__doc__)
    for photo in args[1:]:
        print(tiles(args[0], photo))
