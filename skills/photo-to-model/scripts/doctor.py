"""Find the tools on this computer, and say which build routes work (skill v0.6). MIT licence.

Usage: python3 doctor.py

Needs only Python 3.8 or later. It installs nothing. Prints JSON:
  blender   path, version and ok (5.1 or later)
  photo     ok, and `run`: the start of the command for every other script of this skill
  cad       ok, and `run`: the start of the command for a build123d script
  routes    the routes that work now: "blender", "cad"
  install   what to ask the user to install, one line for each missing tool
"""
import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

MIN_BLENDER = (5, 1)


def uv_run(uv):
    """The start of a command that has the packages, without a change to the Python of the system."""
    return [uv, "run", "--no-project", "--with", "pillow", "--with", "numpy", "--with", "scipy", "--with", "scikit-image", "python3"]


def find_blender():
    paths = [shutil.which("blender"), shutil.which("blender-launcher")]
    paths += glob.glob("/Applications/Blender*.app/Contents/MacOS/[Bb]lender")
    paths += glob.glob(os.path.expanduser("~/Applications/Blender*.app/Contents/MacOS/[Bb]lender"))
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if root:
            paths += glob.glob(os.path.join(root, "Blender Foundation", "Blender*", "blender.exe"))
    paths += glob.glob("/snap/bin/blender")
    best = None
    for path in dict.fromkeys(p for p in paths if p):
        try:
            out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        m = re.search(r"Blender (\d+)\.(\d+)", out)
        if m and (best is None or (int(m[1]), int(m[2])) > best[1]):
            best = (path, (int(m[1]), int(m[2])))
    return best


def has(*modules):
    return all(importlib.util.find_spec(m) for m in modules)


def main():
    uv = shutil.which("uv")
    python = sys.executable or "python3"
    install = []

    blender = find_blender()
    blender_ok = bool(blender and blender[1] >= MIN_BLENDER)
    if not blender_ok:
        install.append(
            "Blender 5.1 or later, free, from https://www.blender.org/download/"
            + (f" (this computer has {blender[1][0]}.{blender[1][1]})" if blender else "")
        )

    photo_run = python if has("PIL", "numpy", "scipy", "skimage") else (" ".join(uv_run(uv)) if uv else None)
    cad_run = python if has("build123d") else (f"{uv} run --no-project --python 3.12 --with build123d python3" if uv else None)
    if not (photo_run and cad_run):
        install.append("uv, free, from https://docs.astral.sh/uv/ (it gets the Python packages without a change to the system Python)")

    routes = []
    if blender_ok and photo_run:
        routes.append("blender")
    if cad_run:
        routes.append("cad")

    print(json.dumps({
        "blender": {"ok": blender_ok, "path": blender[0] if blender else None,
                    "version": ".".join(map(str, blender[1])) if blender else None},
        "photo": {"ok": bool(photo_run), "run": photo_run},
        "cad": {"ok": bool(cad_run), "run": cad_run},
        "routes": routes,
        "install": install,
    }, indent=2))


if __name__ == "__main__":
    main()
