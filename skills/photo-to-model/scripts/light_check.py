"""Check a finished GLB for studio light in the colour, and for metal that cannot shine (skill v0.6).

Part of the 2dto3D photo-to-model skill. MIT licence. Runs with system Python 3, Pillow and numpy.

Usage:  python3 light_check.py MODEL.glb [--json out.json]

It prints one line for each material, then PASS or LOOK with the reasons. Exit code 1 means LOOK.
For a colour picture on a material that is not metal, it measures:
  light   how much the brightness follows the direction of the surface. In a true material colour it does
          not: the top, the front and the sides have the same colour. 1.0 is no light. Above 1.35 is light
          from the photo. Use even_light.py on the photo, and make the material again.
  glare   the share of the surface that is almost white, in a material that is not white
For metal it checks the colour, the roughness, a photo in the colour, and corners in a round surface.

LOOK is not proof of a fault: a product that is white on top and black at the bottom also gives it.
Compare with the photo before you change the model.
"""
import argparse
import io
import json
import struct
import sys

import numpy as np
from PIL import Image

KIND = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
SIZE = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


class Glb:
    def __init__(self, path):
        d = open(path, "rb").read()
        n = struct.unpack_from("<I", d, 12)[0]
        self.doc, self.bin = json.loads(d[20:20 + n]), d[28 + n:]
        if "EXT_meshopt_compression" in self.doc.get("extensionsUsed", []) or "KHR_draco_mesh_compression" in self.doc.get("extensionsUsed", []):
            sys.exit("This file is compressed. Give the GLB from Blender.")

    def view(self, i):
        v = self.doc["bufferViews"][i]
        return self.bin[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]], v.get("byteStride")

    def get(self, i):
        a = self.doc["accessors"][i]
        raw, stride = self.view(a["bufferView"])
        t, k = np.dtype(KIND[a["componentType"]]), SIZE[a["type"]]
        step = stride or t.itemsize * k
        x = np.ndarray((a["count"], k), t, raw, a.get("byteOffset", 0), (step, t.itemsize))
        x = x.astype("float64") if a["componentType"] == 5126 or a["type"] != "SCALAR" else x.astype("int64")
        return x / np.iinfo(t).max if a.get("normalized") else x

    def image(self, tex, side=512):
        t = self.doc["textures"][tex]
        src = t.get("source", t.get("extensions", {}).get("EXT_texture_webp", {}).get("source"))
        im = Image.open(io.BytesIO(self.view(self.doc["images"][src]["bufferView"])[0])).convert("RGB")
        im.thumbnail((side, side), Image.BOX)
        return np.asarray(im).astype("float64") / 255


def matrices(doc):
    """The world matrix of each node that has a mesh."""
    out, scene = [], doc["scenes"][doc.get("scene", 0)]
    def walk(i, m):
        n = doc["nodes"][i]
        if "matrix" in n:
            k = np.array(n["matrix"]).reshape(4, 4).T
        else:
            x, y, z, w = n.get("rotation", [0, 0, 0, 1])
            r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
            k = np.eye(4)
            k[:3, :3], k[:3, 3] = r * np.array(n.get("scale", [1, 1, 1])), n.get("translation", [0, 0, 0])
        m = m @ k
        if "mesh" in n:
            out.append((n["mesh"], m))
        for c in n.get("children", []):
            walk(c, m)
    for i in scene["nodes"]:
        walk(i, np.eye(4))
    return out


def look_up(img, uv):
    h, w = img.shape[:2]
    return img[(np.floor(uv[:, 1] * h).astype(int)) % h, (np.floor(uv[:, 0] * w).astype(int)) % w]


def linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def check(path, dark=()):
    g = Glb(path)
    doc, found = g.doc, {}
    for mesh, m in matrices(doc):
        for p in doc["meshes"][mesh]["primitives"]:
            if "indices" not in p or "material" not in p:
                continue
            at = p["attributes"]
            pos = g.get(at["POSITION"]) @ m[:3, :3].T
            tri = g.get(p["indices"]).reshape(-1, 3)
            a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
            n = np.cross(b - a, c - a)
            area = np.linalg.norm(n, axis=1)
            ok = area > 0
            uv = g.get(at["TEXCOORD_0"])[tri].mean(1) if "TEXCOORD_0" in at else np.zeros((len(tri), 2))
            bend = np.zeros(len(tri))
            if "NORMAL" in at:
                vn = g.get(at["NORMAL"])[tri]
                bend = np.degrees(np.arccos(np.clip(np.min([(vn[:, i] * vn[:, j]).sum(-1) for i, j in ((0, 1), (1, 2), (0, 2))], 0), -1, 1)))
            found.setdefault(p["material"], []).append((n[ok] / area[ok, None], area[ok], uv[ok], bend[ok]))
    rows, why = [], []
    total = sum(p[1].sum() for v in found.values() for p in v)
    for i, parts in sorted(found.items()):
        mat = doc["materials"][i]
        name, pbr = mat["name"], mat.get("pbrMetallicRoughness", {})
        n, area, uv, bend = (np.concatenate([p[k] for p in parts]) for k in range(4))
        w = area / area.sum()
        factor = np.array(pbr.get("baseColorFactor", [1, 1, 1, 1]))[:3]
        rough, metal = np.full(len(w), pbr.get("roughnessFactor", 1.0)), np.full(len(w), pbr.get("metallicFactor", 1.0))
        if "metallicRoughnessTexture" in pbr:
            t = look_up(g.image(pbr["metallicRoughnessTexture"]["index"]), uv)
            rough, metal = rough * t[:, 1], metal * t[:, 2]
        tex = "baseColorTexture" in pbr
        rgb = linear(look_up(g.image(pbr["baseColorTexture"]["index"]), uv)) * factor if tex else np.tile(factor, (len(w), 1))
        y = rgb @ [.2126, .7152, .0722]
        row = {"material": name, "photo_colour": tex, "metal_share": round(float((w * (metal > 0.5)).sum()), 3), "roughness": round(float(np.average(rough, weights=w)), 3)}
        soft = metal <= 0.5
        gem = {"KHR_materials_ior", "KHR_materials_transmission"} & set(mat.get("extensions", {}))  # painted facets
        if tex and not gem and (w * soft).sum() > 0.05:
            # Fit the brightness to the direction of the surface, inside one colour: a second colour is not light.
            hue = rgb / np.maximum(rgb.sum(-1, keepdims=True), 1e-4)
            mid = np.median(hue[soft], 0)
            s = soft & (np.linalg.norm(hue - mid, axis=1) < 0.06)
            q = w[s] / w[s].sum()
            ly, k = np.log(np.maximum(y[s], 0.003)), n[s]
            f = np.column_stack([np.ones(s.sum()), k, k[:, 0] * k[:, 1], k[:, 1] * k[:, 2], k[:, 0] * k[:, 2], k[:, 1] ** 2, k[:, 2] ** 2])
            coef = np.linalg.solve(f.T @ (f * q[:, None]) + np.eye(9) * 1e-3, f.T @ (ly * q))
            fit = f @ coef
            order = np.argsort(fit)
            c = np.cumsum(q[order])
            lo, hi = fit[order][np.searchsorted(c, 0.05)], fit[order][min(np.searchsorted(c, 0.95), len(c) - 1)]
            row["light"] = round(float(np.exp(hi - lo)), 2)
            typical = np.exp(np.average(ly, weights=q))
            row["glare_share"] = round(float((w * soft * ((y > 0.72) & (rgb.min(-1) > 0.6))).sum()), 4) if typical < 0.4 else 0.0
            if row["light"] > 1.35:
                why.append(f"{name}: the brightness follows the surface direction ({row['light']} times). It can be light from the photo.")
            if row["glare_share"] > 0.004:
                why.append(f"{name}: {row['glare_share'] * 100:.1f}% of the surface is white glare.")
        hard = metal > 0.5
        meant = name in dark
        if (w * hard).sum() > 0.02:
            q = w * hard / (w * hard).sum()
            colour = (rgb * q[:, None]).sum(0)
            row["metal_colour_linear"] = [round(float(v), 2) for v in colour]
            r = float((rough * q).sum())
            if not meant and colour.max() < 0.4 and area.sum() > 0.01 * total:
                why.append(f"{name}: the metal is too dark ({row['metal_colour_linear']}). Bare metal is 0.5 or more in its strongest channel. Use metal_material(), or a non-metal for black paint. If the real metal is dark, give --dark-metal \"{name}\".")
            if not meant and tex and np.sqrt((q * (np.log(np.maximum(y, 0.003)) - (q * np.log(np.maximum(y, 0.003))).sum()) ** 2).sum()) > 0.3:
                why.append(f"{name}: the metal colour changes a lot. The reflections of the photo are in it. Use one colour.")
            share = float((q * (bend > 14)).sum())
            row["corner_share"] = round(share, 3)
            if r < 0.35 and share > 0.15:
                why.append(f"{name}: large steps between the faces ({share * 100:.0f}% of the metal). Look at the metal in close.png. If a reflection breaks, use more faces. If not, leave it.")
        rows.append(row)
    return {"file": path, "materials": rows, "look": why}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model")
    ap.add_argument("--json")
    ap.add_argument("--dark-metal", help="names of materials that are dark metal on the real product (dark chrome, patina, the floor of an engraving), with commas")
    a = ap.parse_args()
    r = check(a.model, set((a.dark_metal or "").split(",")))
    for row in r["materials"]:
        print("  ".join(f"{k}={v}" for k, v in row.items()))
    print("LOOK" if r["look"] else "PASS")
    for line in r["look"]:
        print(" -", line)
    if a.json:
        json.dump(r, open(a.json, "w"), indent=1)
    sys.exit(1 if r["look"] else 0)
