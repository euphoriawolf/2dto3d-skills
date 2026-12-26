"""Real strands for a plume, a brush, a fringe, a tassel or a mane. MIT licence. Import it in build.py, inside Blender.

  red = hair_material("horsehair", (52, 8, 14), (146, 14, 30), (188, 34, 46), folder)
  strands("plume_hair", roots, tips, out, red, width=0.0009)

It gives good hair at the distance where a person sees the full product. In a very close view a strand is a flat strip.
It is not a method for the full coat of a plush toy or an animal: the number of strands becomes too large.
"""
import os

import bpy
import numpy as np

from bl_util import photo_material


def hair_material(name, dark, middle, light, folder, roughness=0.55):
    """The colour across the picture is the tone of the strand. The colour up the picture goes from the root,
    which is in shadow, to the tip. The colours are 0 to 255, from the photo."""
    x, y = np.linspace(0, 1, 64)[None, :, None], np.linspace(0, 1, 64)[:, None, None]
    a, b, c = (np.array(v, float) / 255 for v in (dark, middle, light))
    rgb = np.where(x < 0.5, a + (b - a) * x * 2, b + (c - b) * (x * 2 - 1)) * (0.5 + 0.5 * np.clip(y / 0.55, 0, 1) ** 0.8)
    im = bpy.data.images.new(name, 64, 64)
    im.pixels.foreach_set(np.concatenate([rgb, np.ones((64, 64, 1))], -1).astype(np.float32).ravel())
    im.filepath_raw, im.file_format = os.path.join(folder, name + "_tone.png"), "PNG"
    im.save()
    return photo_material(name, im.filepath_raw, roughness=roughness)


def strands(name, roots, tips, out, material, width=0.0009, clumps=0.065, wave=0.008, seed=4):
    """One mesh with a strip of 5 triangles for each strand. All lengths are in metres.

    roots, tips  (N, 3) arrays, one row for each strand. The caller gives the shape: put the tips on the outline of
                 the hair in the photo, with a random length of 0.9 to 1.
    out          (N, 3) the direction from the middle of the hair to the outside, at each strand. It sets the light,
                 so the hair looks like one soft body. Without it, each strip has its own light and the hair glitters.
    clumps       the number of clumps divided by the number of strands. Strands in one clump share a tone.
    wave         the bend of a strand, as a part of its length.
    Use 15,000 to 25,000 strands for a plume of 40 cm, and put a dark solid core inside, so that no gap shows."""
    rng = np.random.default_rng(seed)
    roots, tips, out = (np.asarray(v, float) for v in (roots, tips, out))
    n, unit = len(roots), lambda v: v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)
    long = np.linalg.norm(tips - roots, axis=1)
    d, out = unit(tips - roots), unit(out)
    # A clump is the strands with the nearest clump centre, so neighbours share a tone.
    k = max(1, int(n * clumps))
    centre = roots[rng.choice(n, k, replace=False)] if k < n else roots
    near = np.concatenate([((roots[i:i + 2000, None] - centre[None]) ** 2).sum(-1).argmin(1) for i in range(0, n, 2000)])
    tone = np.clip(rng.normal(0.5, 0.15, k)[near] + rng.normal(0, 0.13, n), 0.02, 0.98)
    tone[rng.random(n) < 0.1] *= 0.35
    at = np.array([0, 0.3, 0.66, 1])
    p = roots[:, None] + (tips - roots)[:, None] * at[None, :, None]
    p += (rng.normal(0, wave, (n, 1, 3)) * long[:, None, None]) * np.sin(np.pi * at)[None, :, None]
    face = out + rng.normal(0, 0.45, (n, 3))
    face = unit(face - d * (face * d).sum(1, keepdims=True))
    side = np.cross(d, face) * (rng.uniform(0.75, 1.15, n) * width / 2)[:, None]
    # Keep the light across the strand. A normal that points along it turns down on a strand seen from behind: a black tip.
    light = unit(out[:, None] - d[:, None] * (out * d).sum(1)[:, None, None] + d[:, None] * np.array([0, 0.05, 0.1, 0.15])[None, :, None] + rng.normal(0, 0.3, (n, 1, 3)))
    v, vn = np.empty((n, 7, 3)), np.empty((n, 7, 3))
    for i in range(3):
        s = side * (0.8 if i == 2 else 1)
        v[:, 2 * i], v[:, 2 * i + 1] = p[:, i] - s, p[:, i] + s
        vn[:, 2 * i] = vn[:, 2 * i + 1] = light[:, i]
    v[:, 6], vn[:, 6] = p[:, 3], light[:, 3]
    tri = np.array([[0, 1, 3], [0, 3, 2], [2, 3, 5], [2, 5, 4], [4, 5, 6]])
    f = (np.arange(n)[:, None, None] * 7 + tri[None]).reshape(-1, 3)
    uv = np.stack([np.repeat(tone[:, None], 7, 1), np.tile([0.02, 0.02, 0.3, 0.3, 0.66, 0.66, 0.98], (n, 1))], -1).reshape(-1, 2)
    me = bpy.data.meshes.new(name)
    me.from_pydata(v.reshape(-1, 3), [], f.tolist())
    me.uv_layers.new(name="UVMap").data.foreach_set("uv", uv[f].astype(np.float32).ravel())
    me.materials.append(material)
    me.polygons.foreach_set("use_smooth", [True] * len(f))
    me.normals_split_custom_set_from_vertices(vn.reshape(-1, 3))
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o
