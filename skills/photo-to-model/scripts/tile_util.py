"""Small repeating pictures for leather and brushed metal. MIT licence. It needs numpy and Pillow, and no Blender.

  python3 tile_util.py leather OUT --mm 22 --grain 0.65 --rgb 88,91,93   writes OUT_color.png and OUT_normal.png
  python3 tile_util.py pebbled OUT --mm 36 --grain 1.2 --wide 2 --rgb 223,213,205  the same files, for soft, uneven grain
  python3 tile_util.py brushed OUT --mm 16 --line 0.03 --roughness 0.40  writes OUT_normal.png and OUT_orm.png

--mm     the width of the real surface that one tile covers. Divide the UVs by this length.
--grain  the width of one leather cell in mm. Measure it in the photo. Fine leather is 0.5 to 0.8, and heavy
         leather is 1.5 to 3.
--wide   pebbled only: how many times wider than high a cell is. 1 is round.
--rgb    the mean colour of the leather, 0 to 255, from a flat area of the product.
--line   the width of one brushed line in mm. The lines go along U.
--relief the strength of the relief, 1 is typical.
"""
import argparse

import numpy as np
from PIL import Image

N = 1024


def cells(count, rng):
    """The distance to the edge of evenly spaced cells, 0 on the edge and 1 inside. It repeats at the borders.
    The points stay near a grid. Free random points look like cracked mud."""
    move = 0.5 + rng.uniform(-0.38, 0.38, (count, count, 2))
    y, x = np.mgrid[0:N, 0:N] / N * count
    cy, cx = y.astype(int), x.astype(int)
    first, second = np.full((N, N), 9.0), np.full((N, N), 9.0)
    for i in range(-2, 3):
        for j in range(-2, 3):
            p = move[(cy + i) % count, (cx + j) % count]
            d = np.hypot(cy + i + p[..., 0] - y, cx + j + p[..., 1] - x)
            second = np.where(d < first, first, np.minimum(second, d))
            first = np.minimum(first, d)
    return np.clip((second - first) / 0.55, 0, 1) ** 0.9


def soft(h, along, across):
    """Blur that repeats at the borders. The lengths are in pixels."""
    fx, fy = np.fft.fftfreq(N)[None], np.fft.fftfreq(N)[:, None]
    return np.fft.ifft2(np.fft.fft2(h) * np.exp(-2 * np.pi ** 2 * ((fx * along) ** 2 + (fy * across) ** 2))).real


def unit(h):
    return (h - h.mean()) / h.std()


def normal(h, slope, path):
    """slope: the typical slope of the surface (0.1 is weak, 0.3 is strong)."""
    gx, gy = (np.roll(h, -1, 1) - np.roll(h, 1, 1)), (np.roll(h, 1, 0) - np.roll(h, -1, 0))
    k = slope / np.sqrt((gx ** 2 + gy ** 2).mean())
    n = np.stack([-gx * k, -gy * k, np.ones_like(h)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    Image.fromarray(np.uint8(np.round((n * 0.5 + 0.5) * 255))).save(path)


def leather(out, mm, grain, rgb, relief=1.0, seed=4):
    rng = np.random.default_rng(seed)
    h = soft(cells(max(4, round(mm / grain)), rng), 1.6, 1.6)
    normal(h, 0.16 * relief, out + "_normal.png")
    shade = 1 + 0.05 * (h - h.mean()) + 0.012 * unit(soft(rng.standard_normal((N, N)), 60, 60))
    Image.fromarray(np.uint8(np.clip(np.round(np.array(rgb, float) * shade[..., None]), 0, 255))).save(out + "_color.png")


def pebbled(out, mm, grain, rgb, wide=2.0, relief=1.0, seed=3):
    """Natural pebbled leather: soft cells of two sizes with bent edges, and a relief that is weaker in some places."""
    rng = np.random.default_rng(seed)
    noise = lambda s: unit(soft(rng.standard_normal((N, N)), s, s))
    y, x = np.mgrid[0:N, 0:N] / N
    x, y = (v + 0.32 * grain / mm * noise(40) + 0.07 * grain / mm * noise(14) for v in (x, y))

    def layer(high):
        nx, ny = max(4, round(mm / (high * wide))), max(4, round(mm / high))
        move, u, v = rng.random((ny, nx, 2)), x * nx, y * ny
        cx, cy = np.floor(u).astype(int), np.floor(v).astype(int)
        first, second = np.full((N, N), 9.0), np.full((N, N), 9.0)
        for i in range(-2, 3):
            for j in range(-2, 3):
                p = move[(cy + i) % ny, (cx + j) % nx]
                d = np.hypot(cx + j + p[..., 0] - u, cy + i + p[..., 1] - v)
                second = np.where(d < first, first, np.minimum(second, d))
                first = np.minimum(first, d)
        t = np.clip((second - first) / 0.42, 0, 1)
        return t * t * (3 - 2 * t)

    px = grain * N / mm
    h = 0.75 * soft(layer(grain) ** 0.7, 0.14 * px, 0.14 * px) + 0.25 * soft(layer(grain * 0.6), 0.10 * px, 0.10 * px)
    h = (h - h.mean()) * np.clip(1 + 0.26 * noise(85), 0.35, 1.5)
    normal(h, 0.09 * relief, out + "_normal.png")
    shade = (1 + 0.04 * np.clip(h, -1.6, 1)) * (1 + 0.004 * noise(90))
    Image.fromarray(np.uint8(np.clip(np.round(np.array(rgb, float) * shade[..., None]), 0, 255))).save(out + "_color.png")


def brushed(out, mm, line=0.03, roughness=0.40, relief=1.0, seed=4):
    rng, px = np.random.default_rng(seed), N / mm
    streak = lambda length, width: unit(soft(rng.standard_normal((N, N)), length * px, max(0.6, width * px)))
    h = streak(1.0, line * 0.33) + 0.6 * streak(2.0, line * 0.5) - 1.1 * np.clip(streak(1.0, line * 0.33) - 2.3, 0, 2)
    normal(h, 0.06 * relief, out + "_normal.png")
    r = np.clip(roughness + 0.035 * streak(1.5, line * 0.5), 0.04, 1)
    full = np.full((N, N), 255.0)
    Image.fromarray(np.uint8(np.round(np.stack([full, r * 255, full], -1)))).save(out + "_orm.png")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["leather", "pebbled", "brushed"])
    ap.add_argument("out")
    ap.add_argument("--mm", type=float, default=20)
    ap.add_argument("--grain", type=float, default=0.65)
    ap.add_argument("--wide", type=float, default=2.0)
    ap.add_argument("--rgb", default="120,120,120")
    ap.add_argument("--line", type=float, default=0.03)
    ap.add_argument("--roughness", type=float, default=0.40)
    ap.add_argument("--relief", type=float, default=1.0)
    a = ap.parse_args()
    if a.kind == "pebbled":
        pebbled(a.out, a.mm, a.grain, [float(v) for v in a.rgb.split(",")], a.wide, a.relief)
    elif a.kind == "leather":
        leather(a.out, a.mm, a.grain, [float(v) for v in a.rgb.split(",")], a.relief)
    else:
        brushed(a.out, a.mm, a.line, a.roughness, a.relief)
