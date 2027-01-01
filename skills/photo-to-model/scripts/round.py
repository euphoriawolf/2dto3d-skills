"""One command for one round of the photo-to-model skill (v0.11). MIT licence.

Put build.py in your work folder. It must export the GLB to the path in sys.argv[-1]. Then:
  python3 round.py 1 --photo front.png=0,0 --known height=0.19
  python3 round.py 2 --photo front.png=0,0 --known height=0.19 --look different --display display.json
  python3 round.py --finish --look match --known height=0.19 --save OUT_DIR
  python3 round.py --review --photo front.png=0,0

Use the `photo.run` command of doctor.py in place of python3, because the checks need its packages.

Round N does this, in this order:
  1. It judges round N-1 with --look (match, different or same) and with faults.json, your list of what is wrong.
     If the judge says done or stop, it stops here. Write faults.json before each new round and before --finish.
     The top of judge.py shows the file. While a fault that you can fix is open, `match` is not accepted, and one
     more round than --rounds is permitted.
  2. It runs build.py in Blender and writes model_rN.glb.
  3. It runs all the checks and prints one short report. Pictures are in checkN/. They are the same in each round:
       tiles_PHOTO.png                 each area of the photo beside the same area of the model
       close.png, close_back.png       the front half and the back half, near
       around.png                      the four sides, then front and back from high and from low
       outline_PHOTO.png               where the outline is wrong: red = too large, blue = missing
       before.png                      from round 2: the round before above this round. What changed has a frame
       contact.png, clay.png, pairs.png, and with the options zoom.png, references.png and display.png
     Look at all of them. `looked` in faults.json needs one line for each tiles picture, close, close_back and around.

Options:
  --zoom 0.1,0.5,0.4,0.9     (more than one is possible) the same area of the photo and of the model, large and
                             side by side, in zoom.png. The numbers are left, top, right, bottom, as a part of
                             the product in the photo: 0,0 is its top left and 1,1 its bottom right. Write
                             side.png:0.1,0.5,0.4,0.9 for another photo than the first.
  --reference PIC=0,55       a picture of the same or a similar product from another angle. The model from that angle
                             is beside it in references.png. Use it for the sides that the photo does not show
  --display display.json     also check the display and render its pictures
  --dark-metal A,B           materials that are dark metal on the real product
  --bg saturation            for a photo where a floor shadow joins a coloured product
  --rounds 3                 the limit of the judge
  --anyway                   with --finish: deliver with open faults, because the time is at its end.
                             result.json then names them
  --checks-only              do not build again. Use it to add --zoom to a finished round
  --save DIR                 also copy the results of each round to DIR/rounds, and new pictures to DIR/live
  --of NAME,NAME             --known is the size of these parts only, for example a bag without its hooks
  --added NAME,NAME          parts that you added and that the photo does not show, such as a base. The pictures that
                             are compared with the photo leave them out
  --wait                     wait again, if the command said that it still runs
  --dir FOLDER               the work folder (default: the current folder)

--review copies the photos and the pictures of the best round to the folder reviewN, for an agent that did not build
the model. It also takes each logo*.png from the work folder. See "Get a second look" in SKILL.md.

--finish judges the last round and copies the best model, its pictures and its source files to --save. If
notes.json is in the work folder, with the list for_approval, result.json has that list, the faults
that stay, and all the numbers. With --save, each round also leaves a result there, so a stop does not lose the work. Do not count or copy anything by hand.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import doctor
import turn

try:
    import resource
except ImportError:  # Windows does not have it, so the peak memory stays 0 there
    resource = None

HERE = os.path.dirname(os.path.abspath(__file__))

def tool(name, *args):
    r = subprocess.run([sys.executable, os.path.join(HERE, name), *map(str, args)], capture_output=True, text=True)
    return (r.stdout + (r.stderr if r.returncode and not r.stdout else "")).strip()


def load(path, other):
    return json.load(open(path)) if os.path.exists(path) else other


def copy(paths, folder, prefix=""):
    os.makedirs(folder, exist_ok=True)
    for p in paths:
        if os.path.exists(p):
            shutil.copy(p, os.path.join(folder, prefix + os.path.basename(p)))


@lru_cache
def blender_path():
    found = os.environ.get("BLENDER") or (doctor.find_blender() or [None])[0]
    return found or sys.exit("Blender was not found. Run doctor.py, or set BLENDER to its path.")


def peak_memory():
    return resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss if resource else 0


def jobs_at_once():
    """Two checks at the same time, or one on a computer with less than 12 GB of memory."""
    try:
        return 2 if os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") > 12e9 else 1
    except (AttributeError, ValueError, OSError):
        return 1


def child_python():
    """The child runs longer than this command. uv removes its Python when this command ends, so the child needs its own."""
    uv = os.environ.get("UV") or shutil.which("uv")
    return doctor.uv_run(uv) if uv and "uv" in sys.prefix else [sys.executable]


def alive():
    """False only when the child has stopped without a result."""
    try:
        os.kill(int(open("logs/round.pid").read()), 0)
    except (ProcessLookupError, FileNotFoundError):
        return False
    except (OSError, ValueError):
        pass
    return True


def blender(name, script, *args, threads):
    log, t = f"logs/{name}.log", time.time()
    with open(log, "w") as f:
        code = subprocess.run([blender_path(), "-t", str(threads), "-b", "--factory-startup", "--python-exit-code", "1",
                               "--python", script, "--", *map(str, args)], stdout=f, stderr=subprocess.STDOUT).returncode
    skip = re.compile(r"^(Fra:|Saved:| Time:|Info:|REPORT|[0-9:. |]*INFO)|^$|Blender quit|^Blender \d")
    lines = [x[:300] for x in open(log, errors="replace").read().splitlines() if not skip.search(x)]
    return code, lines, round(time.time() - t, 1)


def judge(model, look, a):
    known = [x for k in a.known for x in ("--known", k)] + (["--of", a.of] if a.of else [])
    check = model.replace("model_r", "check").replace(".glb", "")
    sheets = sorted(os.path.basename(p)[:-4] for p in glob.glob(f"{check}/tiles_*.png"))
    sheets += [s for s in ("close", "close_back", "around") if os.path.exists(f"{check}/{s}.png")]
    out = tool("judge.py", model, "--look", look, "--rounds", a.rounds, "--faults", "faults.json",
               "--sheets", ",".join(sheets), *(["--anyway"] if a.anyway else []), *known)
    v = json.loads(out)
    if v["decision"] == "error":
        sys.exit("\n  - ".join([v["message"], *v.get("list", [])]))
    print(f"judge, round {v.get('round')}: {v['decision'].upper()}. {v.get('next') or v.get('reason') or v.get('message')}")
    for line in v.get("fails", [])[1 if v["decision"] == "continue" else 0:]:
        print("  fail:", line)
    return v


def zoom(check, photo_args, areas, bg):
    from PIL import Image
    import compare
    compare.BG = bg
    photos = {os.path.basename(p.rsplit("=", 1)[0]): p.rsplit("=", 1)[0] for p in photo_args}
    rows = []
    for area in areas:
        name, _, box = area.rpartition(":")
        path = photos[name] if name else next(iter(photos.values()))
        x0, y0, x1, y1 = map(float, box.split(","))
        photo, mask = Image.open(path).convert("RGB"), compare.photo_mask(path)
        k = photo.width / mask.width
        left = photo.crop([round(v * k) for v in mask.getbbox()])
        model = Image.open(f"{check}/match_{os.path.splitext(os.path.basename(path))[0]}.png").convert("RGBA")
        model = model.crop(model.getchannel("A").getbbox())
        right = Image.new("RGBA", model.size, "white")
        right.alpha_composite(model)
        pair = []
        for im in (left, right.convert("RGB")):
            w, h = im.size
            im = im.crop((round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h)))
            s = min(600 / im.width, 600 / im.height)
            pair.append(im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS))
        rows.append(pair)
    sheet = Image.new("RGB", (1210, sum(max(p.height for p in r) + 10 for r in rows)), "white")
    y = 0
    for l, r in rows:
        sheet.paste(l, (0, y))
        sheet.paste(r, (610, y))
        y += max(l.height, r.height) + 10
    sheet.save(f"{check}/zoom.png")


def before(n):
    """The round before above this round, from all sides, so that a correction in one view cannot hide a new fault in another."""
    from PIL import Image, ImageChops, ImageDraw
    old, new = f"check{n - 1}/around.png", f"check{n}/around.png"
    if not (os.path.exists(old) and os.path.exists(new)):
        return
    old, new = (Image.open(p).convert("RGB") for p in (old, new))
    if old.size != new.size:
        return
    cell, half = new.width // 4, (new.width // 2, new.height // 2)
    sheet = Image.new("RGB", (half[0], 2 * half[1] + 8), (120, 120, 120))
    changed = ImageChops.difference(old, new).convert("L").point(lambda v: 255 if v > 24 else 0)
    old, new = old.resize(half), new.resize(half)
    draw, parts = ImageDraw.Draw(new), []
    for i in range(8):
        x, y = i % 4 * cell, i // 4 * cell
        part = changed.crop((x, y, x + cell, y + cell))
        share = part.histogram()[255] / cell ** 2
        parts.append(f"{share:.1%}")
        if share > .004:
            box = part.getbbox()
            draw.rectangle([(x + box[0]) // 2, (y + box[1]) // 2, (x + box[2]) // 2 - 1, (y + box[3]) // 2 - 1], outline=(225, 60, 50))
    sheet.paste(old, (0, 0))
    sheet.paste(new, (0, half[1] + 8))
    sheet.save(f"check{n}/before.png")
    print("changed since the round before, in the 8 pictures of around.png:", " ".join(parts))


def sheets(check):
    names = r"/(tiles_.*|outline_.*|before|pairs|contact|close|close_back|around|clay|zoom|references|display)\.png$"
    return sorted(p for p in glob.glob(f"{check}/*.png") if re.search(names, p))


def work(a):
    n, model, check = a.round, f"model_r{a.round}.glb", f"check{a.round}"
    os.makedirs("logs", exist_ok=True)
    os.makedirs(check, exist_ok=True)
    cores, times = os.cpu_count() or 2, load("logs/times.json", [])
    if n > 1 and not a.checks_only:
        if not a.look:
            sys.exit("Give --look for the round before this one: match, different or same.")
        judged = len(load("judge.json", {"rounds": []})["rounds"])
        if judged < n - 1:
            v = judge(f"model_r{n - 1}.glb", a.look, a)
            if v["decision"] != "continue":
                print("No new build. Use --finish, or give a higher --rounds first if a hard check fails.")
                return 0
    if not a.checks_only:
        if os.path.exists(model):
            os.remove(model)
        code, lines, t = blender(f"build{n}", a.build, os.path.abspath(model), threads=cores)
        times.append(t)
        print(f"build: {t} s")
        print("\n".join(lines[-12:]))
        if code or not os.path.exists(model):
            print(f"THE BUILD FAILED (exit code {code}). The full log is logs/build{n}.log")
            return 1
    if not a.checks_only:
        copy([p for e in ("py", "json") for p in glob.glob(f"*.{e}") if p != "judge.json"], f"source{n}")
    rc = os.path.join(HERE, "render_check.py")
    jobs = {"views": ["--fast"] if n > 1 else [], "match": [*(["--hide", a.added] if a.added else []), "--match", *a.photo, *a.reference], "close": ["--close"],
            "around": ["--around"], "clay": ["--clay"]}
    if a.checks_only:
        jobs = {"match": jobs["match"]} if a.zoom else {}
    if a.display:
        jobs["display"] = ["--display", a.display]
    same = jobs_at_once()
    with ThreadPoolExecutor(same) as pool:
        done = dict(zip(jobs, pool.map(lambda k: blender(f"{k}{n}", rc, model, check, *jobs[k], threads=max(1, cores // same)), jobs)))
    for k, (code, lines, t) in done.items():
        times.append(t)
        print(f"check {k}: {t} s", end="; ")
        if code:
            print(f"CHECK {k} FAILED:", *lines[-6:], sep="\n  ")
    print()
    json.dump(times, open("logs/times.json", "w"))
    paths, bg = [p.rsplit("=", 1)[0] for p in a.photo], ["--bg", a.bg] if a.bg != "corners" else []
    r = load(f"{check}/report.json", {})
    print(f"size {r.get('size_cm')} cm, {r.get('triangles')} triangles, {os.path.getsize(model) / 1048576:.1f} MB, "
          f"{r.get('objects')} objects, problems: {r.get('problems') or 'none'}")
    if (r.get("triangles") or 0) > 300000:
        print("TOO MANY TRIANGLES: the limit is 300000. Lower the numbers in load_figure() or the bevels before the next round.")
    if n == 1:
        tool("compare.py", check, *paths, *bg)
        for name, s in load(f"{check}/compare.json", {}).items():
            print(f"nearest of the fixed views to {name}: {s['view']} ({s['iou']})")
    print("\n".join(x for x in tool("compare.py", check, "--pairs", *paths, *bg).splitlines() if "mean" in x or x.startswith("outline of")))
    if n > 1 and not a.checks_only:
        before(n)
    print("each area:", tool("tiles.py", check, *paths, *bg).replace("\n", " "))
    if a.reference:
        tool("compare.py", check, "--pairs", *[p.rsplit("=", 1)[0] for p in a.reference], "--out", "references.png")
    light = tool("light_check.py", model, *(["--dark-metal", a.dark_metal] if a.dark_metal else [])).splitlines()
    print("light check:", "\n".join(light[next((i for i, x in enumerate(light) if x in ("LOOK", "PASS")), 0):]))
    if a.zoom:
        zoom(check, a.photo, a.zoom, a.bg)
    if a.display:
        print("display:", tool("display.py", model, a.display))
    if a.save:
        copy([model], f"{a.save}/rounds")
        copy(sheets(check) + [f"{check}/report.json", "judge.json", "faults.json"], f"{a.save}/rounds", f"r{n}_")
        copy([f"{check}/view_three_quarter.png", *glob.glob(f"{check}/match_*.png")], f"{a.save}/live", f"{int(time.time())}_")
        if not a.checks_only:
            deliver(a, n)
    print("look at:", " ".join(sheets(check)))
    return 0


def finish(a):
    n = max(int(re.search(r"\d+", os.path.basename(p))[0]) for p in glob.glob("model_r*.glb"))
    if load("notes.json", {}).get("still_wrong") and not a.anyway:
        print("NOT FINISHED. The faults in `still_wrong` of notes.json belong in faults.json: make each one open, or say why "
              "you cannot fix it. Then remove that list from notes.json.")
        return 1
    if len(load("judge.json", {"rounds": []})["rounds"]) < n:
        if not a.look:
            sys.exit("Give --look for the last round: match, different or same.")
        judge(f"model_r{n}.glb", a.look, a)
    j = json.load(open("judge.json"))
    v = j["last"]
    left = [f for f in load("faults.json", {}).get("faults", []) if f.get("state") == "open"]
    if not a.anyway and (v["decision"] == "continue" or (v["decision"] == "done" and left)):
        print("NOT FINISHED.", v.get("next") or "faults.json has open faults: "
              + "; ".join(f"{f.get('part')}: {f.get('wrong')}" for f in left))
        print(f"Correct build.py and run round {n + 1}. If the user wants to stop now, use --finish --anyway.")
        return 1
    best = a.best or int(re.search(r"model_r(\d+)", v["best_model"])[1])
    if not os.path.exists(f"model_r{best}.glb"):
        sys.exit(f"There is no model_r{best}.glb.")
    deliver(a, best, v, None if a.best else j["rounds"][v["best_round"] - 1].get("faults"))
    out = json.load(open(f"{a.save}/result.json"))
    print({k: out[k] for k in ("size_cm", "triangles", "glb_mb", "best_round", "decision", "fails", "problems", "minutes_total")})
    print("faults that stay:", len(out["still_wrong"]))
    print("saved:", " ".join(sorted(os.listdir(a.save))))
    missing = [f for f in ("facts.md", "parts.json", "display.json", "notes.json", "faults.json") if not os.path.exists(f)]
    if missing:
        print("NOT IN THE WORK FOLDER:", " ".join(missing))


def review(a):
    """Put what a second agent can see in a folder of its own, and nothing else."""
    rounds = [int(re.search(r"\d+", os.path.basename(p))[0]) for p in glob.glob("model_r*.glb")]
    best = re.search(r"model_r(\d+)", load("judge.json", {}).get("last", {}).get("best_model") or "")
    n = int(best[1]) if best else max(rounds)
    folder = f"review{len(glob.glob('review[0-9]*')) + 1}"
    views = [p for p in sheets(f"check{n}") if re.search(r"/(tiles_.*|close|close_back|around)\.png$", p)]
    copy([p.rsplit("=", 1)[0] for p in a.photo], folder, "photo_")
    copy(views + glob.glob("logo*.png"), folder)
    copy([os.path.join(HERE, "..", "reviewer.md")], folder)
    print(f"round {n}, folder {os.path.abspath(folder)}:", " ".join(sorted(os.listdir(folder))))
    return 0


def deliver(a, best, v=None, faults=None):
    """Copy one round to --save. Without a verdict it is a safe copy for the case that the work stops here."""
    n = max(int(re.search(r"\d+", os.path.basename(p))[0]) for p in glob.glob("model_r*.glb"))
    v = v or {"decision": "not finished", "fails": []}
    faults = faults or load("faults.json", {}).get("faults", [])
    os.makedirs(a.save, exist_ok=True)
    shutil.copy(f"model_r{best}.glb", f"{a.save}/model.glb")
    copy(sheets(f"check{best}"), a.save)
    copy([f"check{best}/report.json"], a.save)
    copy([p for e in ("py", "png", "json", "md") for p in glob.glob(f"*.{e}") if p != "result.json"], a.save)
    if best != n:                                                              # the source files of the model that we deliver
        copy([p for p in glob.glob(f"source{best}/*") if os.path.basename(p) not in ("faults.json", "notes.json")], a.save)
    r, notes, times = load(f"check{best}/report.json", {}), load("notes.json", {}), load("logs/times.json", [0])
    peak = max(peak_memory(), load("logs/peak.json", 0)) / (1048576 if sys.platform == "darwin" else 1024)
    started = load("logs/start.json", time.time())
    out = {"size_cm": r.get("size_cm"), "triangles": r.get("triangles"),
           "glb_mb": round(os.path.getsize(f"{a.save}/model.glb") / 1048576, 2), "parts": r.get("objects"), "rounds": n,
           "best_round": best, "decision": v["decision"], "fails": v["fails"], "problems": r.get("problems"),
           "still_wrong": [{k: f.get(k) for k in ("part", "place", "wrong", "state", "why") if f.get(k)}
                           for f in faults if f.get("state") != "fixed"] + notes.get("still_wrong", []),
           "for_approval": notes.get("for_approval", []),
           "skill_gaps": notes.get("skill_gaps", []), "minutes_total": round((time.time() - started) / 60, 1),
           "minutes_in_blender": round(sum(times) / 60, 1), "slowest_command_seconds": max(times), "peak_memory_mb": round(peak)}
    json.dump(out, open(f"{a.save}/result.json", "w"), indent=1)
    if os.path.exists("display.json") and v["decision"] != "not finished":
        print("display:", tool("display.py", f"{a.save}/model.glb", "display.json"))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("round", type=int, nargs="?")
    p.add_argument("--photo", action="append", default=[], metavar="PHOTO=AZIMUTH,ELEVATION")
    p.add_argument("--reference", action="append", default=[], metavar="PICTURE=AZIMUTH,ELEVATION")
    p.add_argument("--known", action="append", default=[])
    p.add_argument("--of", default="")
    p.add_argument("--added", default="")
    p.add_argument("--look", choices=("match", "different", "same"))
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--zoom", action="append", default=[])
    p.add_argument("--display")
    p.add_argument("--dark-metal")
    p.add_argument("--bg", default="corners", choices=("corners", "saturation"))
    p.add_argument("--build", default="build.py")
    p.add_argument("--save")
    p.add_argument("--best", type=int, help="with --finish: deliver this round in place of the round that the judge chose")
    p.add_argument("--dir", default=".")
    for flag in ("--checks-only", "--finish", "--review", "--wait", "--anyway", "--child"):
        p.add_argument(flag, action="store_true")
    a = p.parse_args()
    a.photo = ["=".join((os.path.abspath(x.rsplit("=", 1)[0]), x.rsplit("=", 1)[1])) for x in a.photo]
    a.reference = ["=".join((os.path.abspath(x.rsplit("=", 1)[0]), x.rsplit("=", 1)[1])) for x in a.reference]
    a.save = a.save and os.path.abspath(a.save)
    os.chdir(a.dir)
    if a.finish:
        return finish(a) if a.save else p.error("--finish needs --save")
    if a.review:
        return review(a) if a.photo else p.error("--review needs each --photo")
    if a.child:
        code = 1
        try:
            code = work(a)
        except SystemExit as e:
            print(e)
        finally:
            json.dump(max(peak_memory(), load("logs/peak.json", 0)), open("logs/peak.json", "w"))
            sys.stdout.flush()
            open("logs/round.done", "w").write(str(code))
        return
    os.makedirs("logs", exist_ok=True)
    if not a.wait:
        if not a.round or not a.photo:
            p.error("give the round number and at least one --photo")
        if not os.path.exists("logs/start.json"):
            json.dump(time.time(), open("logs/start.json", "w"))
        if os.path.exists("logs/round.done"):
            os.remove("logs/round.done")
        # Run apart from this shell, so a time limit on one command cannot stop the round.
        argv = [x for x in sys.argv[1:]]
        for i, x in enumerate(argv):  # paths stay correct after the change of folder
            if x == "--dir":
                argv[i + 1] = os.getcwd()
            elif x == "--save":
                argv[i + 1] = a.save
            elif x == "--reference":
                argv[i + 1] = a.reference[sum(v == "--reference" for v in argv[:i])]
            elif x == "--photo":
                argv[i + 1] = a.photo[sum(v == "--photo" for v in argv[:i])]
        with open("logs/round.log", "w") as f:
            child = subprocess.Popen([*child_python(), "-u", os.path.abspath(__file__), *argv, "--child"], stdout=f,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        open("logs/round.pid", "w").write(str(child.pid))
        time.sleep(2)
        if child.poll() is not None and not os.path.exists("logs/round.done"):
            sys.exit(f"THE ROUND DID NOT START. {open('logs/round.log').read().strip()[-1500:]}")
    if os.name != "nt" and not alive() and not os.path.exists("logs/round.done"):
        sys.exit(f"THE ROUND STOPPED WITHOUT A RESULT. Run it again. {open('logs/round.log').read().strip()[-1500:]}")
    turn.wait("logs/round.done")
    if os.path.exists("logs/round.done"):
        print(open("logs/round.log").read().strip())
        sys.exit(int(open("logs/round.done").read()))
    print(f"It still runs. End this turn now. Send ONLY this command in the next turn, with the same Python command as this one: {os.path.abspath(__file__)} --wait --dir {os.getcwd()}")


if __name__ == "__main__":
    sys.exit(main())
