"""Make a plain human body for a figure, and save it for figure_util.py (skill v0.10). MIT licence.

It calls the free MPFB add-on for Blender (MakeHuman). The body, its shapes and its skeleton are CC0, so you can use the
result for all purposes. The code of the add-on is GPL, and this skill has no copy of it. SKILL.md shows how to install it.

  blender -t 4 -b --python-exit-code 1 --python figure_body.py -- body.json rest.npz

Do NOT add --factory-startup: Blender then starts without the add-on. Run it one time, before figure.py.

body.json:
  {"macro":  {"gender": 0.8, "age": 0.5, "muscle": 0.5, "weight": 0.5, "height": 0.5, "proportions": 0.5},
   "shapes": {"nose/nose-scale-horiz-decr": 0.3, "mouth/mouth-scale-horiz-decr": 0.2, "eyes/l-eye-scale-incr": 0.4}}

macro: each value is 0 to 1. gender: 0 = female, 1 = male. age: 0.19 = a child of about 10, 0.5 = 25 years, 1 = old.
proportions: 1 = the ideal figure. african, asian, caucasian: 0 to 1, together 1.
shapes: names from the "targets" folder of the add-on, without .target.gz. Each one is a small change of one feature.
  blender -b --python figure_body.py -- list nose     prints the names that contain "nose". Give body.json only names from this list.
"""
import importlib
import json
import os
import sys

import bpy
import numpy as np


def add_on(module, name):
    for m in list(sys.modules):
        if m.endswith(module):
            return getattr(importlib.import_module(m), name)
    sys.exit("The MPFB add-on is not loaded. Install it as SKILL.md says, and start Blender without --factory-startup.")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    human = add_on("mpfb.services.humanservice", "HumanService")
    place = add_on("mpfb.services.locationservice", "LocationService")
    target = add_on("mpfb.services.targetservice", "TargetService")
    values = add_on("mpfb.entities.objectproperties", "HumanObjectProperties")
    root = place.get_mpfb_data("targets")
    if argv[0] == "list":
        for folder, _, files in os.walk(root):
            for f in sorted(files):
                n = os.path.relpath(os.path.join(folder, f), root).replace(os.sep, "/")
                if n.endswith(".target.gz") and argv[1] in n:
                    print(n[:-10])
        return
    plan = json.load(open(argv[0]))
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    h = human.create_human()
    for k, v in plan.get("macro", {}).items():
        values.set_value(k, v, entity_reference=h)
    target.reapply_macro_details(h)
    for k, v in plan.get("shapes", {}).items():
        path = os.path.join(root, k + ".target.gz")
        if not os.path.exists(path):
            sys.exit(f"There is no shape {k}. Use `-- list WORD` to find the name.")
        target.load_target(h, path, weight=v)
    rig = human.add_builtin_rig(h, "default")
    target.bake_targets(h)

    me, bones = h.data, rig.data.bones
    co = np.empty(3 * len(me.vertices))
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    names = [b.name for b in bones]
    at, group = {n: i for i, n in enumerate(names)}, {g.index: g.name for g in h.vertex_groups}
    wt, keep, eye = np.zeros((len(co), len(names)), np.float32), np.zeros(len(co), bool), np.zeros(len(co), bool)
    for v in me.vertices:
        for g in v.groups:
            n = group[g.group]
            if n in at:
                wt[v.index, at[n]] = g.weight
            elif n in ("body", "helper-l-eye", "helper-r-eye") and g.weight > .5:
                keep[v.index] = True
                eye[v.index] |= n != "body"
    wt /= np.maximum(wt.sum(1, keepdims=True), 1e-9)
    uv = me.uv_layers[0].data
    faces = [p for p in me.polygons if all(keep[i] for i in p.vertices)]
    fill = lambda a: list(a) + [a[-1]] * (4 - len(a))
    new = np.cumsum(keep) - 1
    np.savez(argv[1], v=co[keep], q=new[np.array([fill(list(p.vertices)) for p in faces])],
             uv=np.array([fill([tuple(uv[i].uv) for i in p.loop_indices]) for p in faces]), eye=eye[keep], wt=wt[keep],
             bones=np.array(names), head=np.array([b.head_local for b in bones]), tail=np.array([b.tail_local for b in bones]),
             parent=np.array([at[b.parent.name] if b.parent else -1 for b in bones]))
    z = co[keep][:, 2]
    print(f"body: {len(faces)} faces, {len(names)} bones, height {z.max() - z.min():.3f}. Saved {argv[1]}")


main()
