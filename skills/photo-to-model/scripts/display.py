"""Check the display file of a model: how a viewer shows this product (skill v0.6).

Part of the 2dto3D photo-to-model skill. MIT licence. Runs with system Python 3, no packages.

Usage:  python3 display.py MODEL.glb display.json     check the file. Exit code 1 means that it has a fault.
        python3 display.py MODEL.glb --parts          print the parts: name, middle and size in metres

display.json has these fields. All positions use the axes of the GLB: X right, Y up, +Z front, in metres.
  show    one or two of "spin", "close", "apart", "open". The viewer plays the first one by itself.
  why     one sentence: what this display lets a buyer see
  start   [azimuth, elevation] of the first view. Azimuth 0 is the front, 90 is the right side.
          Elevation is -5 to 88, here and in each stop of "close".
  close   a list of 3 to 5 stops: {"at": [azimuth, elevation], "part": ["Gem"]}
          or {"at": [...], "point": [x, y, z], "size": 0.03} for a place on a large part
  apart   a list: {"part": ["Lid", "Hinge"], "to": [right, up, front]} in model radii (0.3 to 1.2)
          or {"part": ["Panel"], "out": 0.4, "up": 0.1} to move parts away from the middle
  open    a list: {"part": ["Lid"], "turn": [1, 0, 0], "about": [x, y, z], "degrees": -95}
          or {"part": ["Cap"], "slide": [0, 0.05, 0]}
A name in "part" matches each mesh that has this text in its name.
"""
import json
import re
import struct
import sys

SHOWS = ("spin", "close", "apart", "open")


def clean(name):
    return re.sub(r"[\[\].:/]", "", re.sub(r"\s", "_", name)).lower()


def parts(path, turned):
    """[(names, low corner, high corner)] of each mesh, for a GLB without rotation or scale in its nodes. The names of parts with a
    rotation go to `turned`."""
    data = open(path, "rb").read()
    doc = json.loads(data[20:20 + struct.unpack_from("<I", data, 12)[0]])
    out = []

    def walk(i, at, above):
        n = doc["nodes"][i]
        at = [a + b for a, b in zip(at, n.get("translation", (0, 0, 0)))]
        name = above + " " + clean(n.get("name", ""))
        if "rotation" in n or "matrix" in n:
            turned.append(n.get("name", "?"))
        if "mesh" in n:
            m = doc["meshes"][n["mesh"]]
            box = [doc["accessors"][p["attributes"]["POSITION"]] for p in m["primitives"]]
            low = [min(b["min"][k] for b in box) + at[k] for k in range(3)]
            high = [max(b["max"][k] for b in box) + at[k] for k in range(3)]
            out.append((name + " " + clean(m.get("name", "")), low, high))
        for c in n.get("children", ()):
            walk(c, at, name)
    for i in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        walk(i, (0, 0, 0), "")
    return out


def check(path, d):
    turned = []
    P, bad = parts(path, turned), []
    if turned and ("apart" in d or "open" in d):
        bad.append(f"These parts have a rotation of their own, so nothing can move: {', '.join(turned[:8])}. Export with export_glb() of bl_util.py.")
    for k in ("close", "apart", "open"):
        if k in d and not (isinstance(d[k], list) and all(isinstance(s, dict) for s in d[k])):
            return [f'"{k}" must be a list: [{{...}}, {{...}}].']
    low = [min(p[1][k] for p in P) for k in range(3)]
    high = [max(p[2][k] for p in P) for k in range(3)]

    def names(entry, where):
        want = entry.get("part") or []
        if isinstance(want, str) or not want:
            bad.append(f'{where}: "part" must be a list with a name.')
            return set()
        hit = set()
        for w in want:
            h = {i for i, p in enumerate(P) if clean(w) in p[0]}
            if not h:
                bad.append(f'{where}: no part has "{w}" in its name.')
            hit |= h
        return hit

    def numbers(v, n, where):
        if not (isinstance(v, list) and len(v) == n and all(isinstance(x, (int, float)) for x in v)):
            bad.append(f"{where} must be a list of {n} numbers.")
            return False
        return True

    def view(v, where):
        if numbers(v, 2, where) and not -5 <= v[1] <= 88:
            bad.append(f"{where}: the elevation must be from -5 to 88.")

    show = d.get("show")
    if not isinstance(show, list) or not 1 <= len(show) <= 2 or any(s not in SHOWS for s in show):
        return [f'"show" must have one or two of {", ".join(SHOWS)}.']
    if not d.get("why"):
        bad.append('"why" is empty.')
    view(d.get("start"), "start")
    if "close" in show:
        stops = d.get("close") or []
        if not 3 <= len(stops) <= 5:
            bad.append("close: give 3 to 5 stops.")
        for i, s in enumerate(stops):
            view(s.get("at"), f"close {i + 1}")
            if "point" in s:
                if numbers(s["point"], 3, f"close {i + 1} point"):
                    room = 0.05 * max(b - a for a, b in zip(low, high))
                    if any(not a - room <= x <= b + room for x, a, b in zip(s["point"], low, high)):
                        bad.append(f"close {i + 1}: the point is outside the model.")
                if not isinstance(s.get("size"), (int, float)):
                    bad.append(f'close {i + 1}: give "size", the width of the view in metres.')
            else:
                names(s, f"close {i + 1}")
    if "apart" in show:
        moved = set()
        for i, s in enumerate(d.get("apart") or []):
            moved |= names(s, f"apart {i + 1}")
            if "out" not in s:
                numbers(s.get("to"), 3, f"apart {i + 1} to")
        if len(moved) < 2:
            bad.append("apart: move two parts or more. For one part, use open.")
        if len(moved) == len(P):
            bad.append("apart: keep one part in its place.")
    if "open" in show:
        steps = d.get("open") or []
        if not steps:
            bad.append("open: give one part or more.")
        for i, s in enumerate(steps):
            names(s, f"open {i + 1}")
            if "slide" in s:
                numbers(s["slide"], 3, f"open {i + 1} slide")
            elif numbers(s.get("turn"), 3, f"open {i + 1} turn") and numbers(s.get("about"), 3, f"open {i + 1} about"):
                if not isinstance(s.get("degrees"), (int, float)):
                    bad.append(f'open {i + 1}: give "degrees".')
    return bad


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    if sys.argv[2] == "--parts":
        for n, a, b in parts(sys.argv[1], []):
            print(" ".join(dict.fromkeys(n.split())), [round((x + y) / 2, 4) for x, y in zip(a, b)], [round(y - x, 4) for x, y in zip(a, b)])
    else:
        faults = check(sys.argv[1], json.load(open(sys.argv[2])))
        print("\n".join(faults) or "OK")
        sys.exit(bool(faults))
