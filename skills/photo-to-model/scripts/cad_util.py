"""Export a build123d part as STEP, STL and GLB (skill v0.4). MIT licence.

Use it at the end of a build123d script:
  import sys; sys.dont_write_bytecode = True; sys.path.insert(0, "SKILL_DIR/scripts")
  from cad_util import export_part
  export_part(part, "bracket", color=(0.55, 0.57, 0.6), metallic=0.0, roughness=0.5)

Draw in millimetres, Z up, front toward -Y. It writes:
  <name>.step   the exact CAD solid, in millimetres, for a CAD program or a machine shop
  <name>.stl    the mesh for a 3D printer, in millimetres, Z up
  <name>.glb    metres, Y up, the lowest point at 0 and centred: for the viewer, AR and judge.py
The STEP and STL files keep the origin of your drawing.
"""
import json
import struct

from build123d import export_step, export_stl

TOLERANCE_MM = 0.05
ANGLE = 0.2


def _face_mesh(face, tolerance):
    """The points, normals and triangles of one face. Normals are smooth inside a face, so edges stay sharp."""
    verts, tris = face.tessellate(tolerance, ANGLE)
    pts = [(v.X, v.Y, v.Z) for v in verts]
    normals = [[0.0, 0.0, 0.0] for _ in pts]
    for a, b, c in tris:
        u = [pts[b][i] - pts[a][i] for i in range(3)]
        w = [pts[c][i] - pts[a][i] for i in range(3)]
        n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
        for k in (a, b, c):
            for i in range(3):
                normals[k][i] += n[i]
    unit = []
    for n in normals:
        length = sum(x * x for x in n) ** 0.5
        unit.append(tuple(x / length for x in n) if length else (0.0, 0.0, 1.0))
    return pts, unit, tris


def _write_glb(path, name, points, normals, indices, color, metallic, roughness):
    pos = b"".join(struct.pack("<3f", *p) for p in points)
    nor = b"".join(struct.pack("<3f", *n) for n in normals)
    idx = struct.pack(f"<{len(indices)}I", *indices)
    blob = pos + nor + idx
    # The bounds must equal the stored 32-bit values.
    stored = list(struct.iter_unpack("<3f", pos))
    doc = {
        "asset": {"version": "2.0", "generator": "2dto3D photo-to-model"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": name, "mesh": 0}],
        "meshes": [{"name": name, "primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "material": 0}]}],
        "materials": [{"name": name, "pbrMetallicRoughness": {
            "baseColorFactor": [*color, 1.0], "metallicFactor": metallic, "roughnessFactor": roughness}}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(points), "type": "VEC3",
             "min": [min(p[i] for p in stored) for i in range(3)], "max": [max(p[i] for p in stored) for i in range(3)]},
            {"bufferView": 1, "componentType": 5126, "count": len(points), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": len(indices), "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos), "byteLength": len(nor), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos) + len(nor), "byteLength": len(idx), "target": 34963},
        ],
        "buffers": [{"byteLength": len(blob)}],
    }
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(text) + 8 + len(blob)))
        f.write(struct.pack("<I4s", len(text), b"JSON") + text)
        f.write(struct.pack("<I4s", len(blob), b"BIN\0") + blob)


def export_part(part, name, color=(0.6, 0.6, 0.62), metallic=0.0, roughness=0.5, tolerance=TOLERANCE_MM):
    """color is linear RGB, 0 to 1. Raises ValueError if the part is not a valid solid."""
    # Algebra mode gives a Part, and builder mode gives a builder that holds one.
    part = getattr(part, "part", part)
    if not part.solids() or part.volume <= 0:
        raise ValueError("the part has no solid. Join the shapes into one solid before you export")
    # is_valid is a property in newer build123d releases and a method in older ones.
    valid = part.is_valid
    if not (valid() if callable(valid) else valid):
        raise ValueError("the solid is not valid. Look for a cut or a fillet that is too large")

    # Mesh the whole part one time, so that two faces share the same points on their edge.
    part.mesh(tolerance, ANGLE)
    points, normals, indices = [], [], []
    for face in part.faces():
        pts, nrm, tris = _face_mesh(face, tolerance)
        base = len(points)
        points += pts
        normals += nrm
        indices += [base + i for t in tris for i in t]

    low = [min(p[i] for p in points) for i in range(3)]
    high = [max(p[i] for p in points) for i in range(3)]
    cx, cy = (low[0] + high[0]) / 2, (low[1] + high[1]) / 2
    moved = [((x - cx) / 1000, (z - low[2]) / 1000, -(y - cy) / 1000) for x, y, z in points]
    turned = [(x, z, -y) for x, y, z in normals]

    export_step(part, f"{name}.step")
    export_stl(part, f"{name}.stl", tolerance=tolerance, angular_tolerance=ANGLE)
    _write_glb(f"{name}.glb", name, moved, turned, indices, color, metallic, roughness)
    size = [round(high[i] - low[i], 3) for i in range(3)]
    print(json.dumps({"files": [f"{name}.step", f"{name}.stl", f"{name}.glb"],
                      "size_mm": {"width_x": size[0], "depth_y": size[1], "height_z": size[2]},
                      "solids": len(part.solids()), "volume_cm3": round(part.volume / 1000, 3),
                      "triangles": len(indices) // 3}, indent=2))
