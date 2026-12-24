"""Judge one round of a model: hard checks on the GLB, then stop or continue (skill v0.4). MIT.

Usage:
  python3 judge.py MODEL.glb --known height=0.80 --look different [--for ar|print] [--history judge.json]

--known    one real dimension in metres: width, height, depth or longest. Repeat it if you know more.
--look     what YOU saw when you compared the renders with the photo:
             match      no important difference
             different  there is a difference that you can fix
             same       this round changed nothing that you can see
           Without a photo (a part made from dimensions), use match when the renders show the part
           that the user asked for.
--for      ar (default) or print. A 3D print must be a closed mesh; for AR an open mesh is a note.
--budget   the most triangles. Default 300000.
--history  one JSON file for all rounds of this model. Default judge.json next to the model.
           Delete it before you start a new model.

Needs only Python 3.8 or later. It reads the GLB directly, so it tests the file that you ship.
Prints JSON with `decision`:
  done       the hard checks pass and the model matches: deliver it
  continue   fix `next`, then make a new round
  stop       more rounds do not help. Deliver `best_round` and tell the user what is wrong
Exit code: 0 done, 1 continue, 2 stop, 3 the file cannot be read.
"""
import argparse
import json
import math
import os
import struct
import sys
from collections import Counter

MAX_ROUNDS = 6
MAX_MB = 50
SIZE_TOLERANCE = 0.02
FLOOR_TOLERANCE = 0.002
# host_model and the AR apps on phones need a plain GLB.
COMPRESSION = {"EXT_meshopt_compression", "KHR_meshopt_compression", "KHR_draco_mesh_compression", "KHR_mesh_quantization"}
COMPONENT = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def read_glb(path):
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 20 or data[:4] != b"glTF":
        raise ValueError("this is not a GLB file")
    pos, doc, blob = 12, None, b""
    while pos + 8 <= len(data):
        size, kind = struct.unpack_from("<II", data, pos)
        chunk = data[pos + 8:pos + 8 + size]
        if kind == 0x4E4F534A:
            doc = json.loads(chunk)
        elif kind == 0x004E4942 and not blob:
            blob = chunk
        pos += 8 + size
    if doc is None:
        raise ValueError("the GLB has no JSON chunk")
    return doc, blob


def accessor(doc, blob, index, width):
    a = doc["accessors"][index]
    if "sparse" in a or "bufferView" not in a:
        raise ValueError("sparse accessors are not supported")
    view = doc["bufferViews"][a["bufferView"]]
    fmt = "<" + COMPONENT[a["componentType"]] * width
    step = view.get("byteStride") or struct.calcsize(fmt)
    start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
    return [struct.unpack_from(fmt, blob, start + i * step) for i in range(a["count"])]


def multiply(a, b):
    # Column-major 4 x 4 matrices, as glTF stores them.
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4)]


def local_matrix(node):
    if "matrix" in node:
        return node["matrix"]
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    sx, sy, sz = node.get("scale", (1, 1, 1))
    t = node.get("translation", (0, 0, 0))
    return [
        (1 - 2 * (y * y + z * z)) * sx, 2 * (x * y + z * w) * sx, 2 * (x * z - y * w) * sx, 0,
        2 * (x * y - z * w) * sy, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z + x * w) * sy, 0,
        2 * (x * z + y * w) * sz, 2 * (y * z - x * w) * sz, (1 - 2 * (x * x + y * y)) * sz, 0,
        t[0], t[1], t[2], 1,
    ]


def triangles(doc, blob):
    """Every triangle in the default scene, as three world positions. Also the parts with no material."""
    out, bare = [], []
    nodes = doc.get("nodes", [])
    scenes = doc.get("scenes") or [{"nodes": list(range(len(nodes)))}]
    stack = [(n, IDENTITY) for n in scenes[doc.get("scene", 0)].get("nodes", [])]
    while stack:
        index, parent = stack.pop()
        node = nodes[index]
        m = multiply(parent, local_matrix(node))
        stack += [(c, m) for c in node.get("children", [])]
        if "mesh" not in node:
            continue
        for prim in doc["meshes"][node["mesh"]]["primitives"]:
            if prim.get("mode", 4) != 4:
                continue
            if "material" not in prim:
                bare.append(node.get("name", f"node {index}"))
            points = [
                tuple(m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r] for r in range(3))
                for p in accessor(doc, blob, prim["attributes"]["POSITION"], 3)
            ]
            ids = [i[0] for i in accessor(doc, blob, prim["indices"], 1)] if "indices" in prim else range(len(points))
            ids = list(ids)
            out += [(points[ids[i]], points[ids[i + 1]], points[ids[i + 2]]) for i in range(0, len(ids) - 2, 3)]
    return out, bare


def open_edges(tris, longest):
    # A GLB splits vertices at UV seams and hard edges, so join them by position first.
    grid = max(longest * 1e-6, 1e-9)
    edges = Counter()
    for tri in tris:
        a, b, c = (tuple(round(v / grid) for v in p) for p in tri)
        if a == b or b == c or a == c:
            continue
        for e in ((a, b), (b, c), (c, a)):
            edges[e if e[0] < e[1] else (e[1], e[0])] += 1
    return sum(1 for n in edges.values() if n % 2)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("model")
    p.add_argument("--known", action="append", default=[])
    p.add_argument("--look", choices=("match", "different", "same"), required=True)
    p.add_argument("--for", dest="use", choices=("ar", "print"), default="ar")
    p.add_argument("--budget", type=int, default=300_000)
    p.add_argument("--history")
    args = p.parse_args()

    try:
        known = {k: float(v) for k, v in (item.split("=", 1) for item in args.known)}
    except ValueError:
        p.error("--known needs a name and metres, such as height=0.80")
    if set(known) - {"width", "height", "depth", "longest"} or any(v <= 0 for v in known.values()):
        p.error("--known takes width, height, depth or longest, in metres")

    fails, notes = [], []
    mb = os.path.getsize(args.model) / 1024 / 1024 if os.path.exists(args.model) else 0
    try:
        doc, blob = read_glb(args.model)
        packed = COMPRESSION & set(doc.get("extensionsUsed", []))
        if packed:
            raise ValueError(f"the GLB uses {', '.join(sorted(packed))}: export it again without compression")
        tris, bare = triangles(doc, blob)
        if not tris:
            raise ValueError("the GLB has no triangles")
    except (OSError, ValueError, KeyError, IndexError, struct.error) as err:
        print(json.dumps({"decision": "error", "message": str(err) or type(err).__name__}, indent=2))
        return 3

    axes = [[pt[i] for t in tris for pt in t] for i in range(3)]
    low, high = [min(a) for a in axes], [max(a) for a in axes]
    # glTF is Y up: X is width, Y is height, Z is depth.
    size = {"width": high[0] - low[0], "height": high[1] - low[1], "depth": high[2] - low[2]}
    size["longest"] = max(size.values())
    holes = open_edges(tris, size["longest"])

    for side, want in known.items():
        if abs(size[side] - want) > want * SIZE_TOLERANCE:
            fails.append(f"size: {side} is {size[side]:.4f} m and must be {want:.4f} m")
    if not known:
        notes.append("size: no real dimension was given, so nothing checked the size")
    if abs(low[1]) > FLOOR_TOLERANCE:
        fails.append(f"floor: the lowest point is at {low[1] * 100:.2f} cm and must be at 0")
    if len(tris) > args.budget:
        fails.append(f"triangles: {len(tris)} is more than {args.budget}")
    if mb > MAX_MB:
        fails.append(f"file: {mb:.1f} MB is more than {MAX_MB} MB")
    if bare:
        fails.append(f"material: no material on {', '.join(sorted(set(bare))[:5])}")
    if holes:
        text = f"closed mesh: {holes} edges are open"
        (fails if args.use == "print" else notes).append(text)

    history_path = args.history or os.path.join(os.path.dirname(os.path.abspath(args.model)), "judge.json")
    rounds = []
    if os.path.exists(history_path):
        with open(history_path) as f:
            rounds = json.load(f)["rounds"]
    rounds.append({"round": len(rounds) + 1, "model": os.path.abspath(args.model), "look": args.look, "fails": fails})

    # Fewer hard failures wins, then a match, then the newest round.
    best = min(rounds, key=lambda r: (len(r["fails"]), r["look"] != "match", -r["round"]))
    if not fails and args.look == "match":
        decision, why = "done", "The hard checks pass and the model matches."
    elif len(rounds) >= MAX_ROUNDS:
        decision, why = "stop", f"This was round {MAX_ROUNDS}, the limit."
    elif len(rounds) >= 2 and all(r["look"] == "same" for r in rounds[-2:]):
        decision, why = "stop", "Two rounds changed nothing that you can see."
    else:
        decision, why = "continue", fails[0] if fails else "Fix the largest difference that you saw."

    verdict = {
        "decision": decision,
        "next" if decision == "continue" else "reason": why,
        "round": len(rounds),
        "best_round": best["round"],
        "best_model": best["model"],
        "fails": fails,
        "notes": notes,
        "size_cm": {k: round(v * 100, 2) for k, v in size.items() if k != "longest"},
        "triangles": len(tris),
        "open_edges": holes,
        "file_mb": round(mb, 2),
    }
    with open(history_path, "w") as f:
        json.dump({"rounds": rounds, "last": verdict}, f, indent=2)
    print(json.dumps(verdict, indent=2))
    return {"done": 0, "continue": 1, "stop": 2}[decision]


if __name__ == "__main__":
    sys.exit(main())
