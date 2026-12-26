"""Score how sure you are of each part, from the evidence, then say how to build it (skill v0.6). MIT.

Usage:
  python3 sure.py parts.json [--sure 70] [--ask 40]

You do not give the score. You give the evidence, and this script counts it. A model that scores its
own guess is often wrong: it gives the same number to a good guess and to a bad one.

parts.json is a list. Give each part the evidence for three things:
  [{"part": "tongue", "seen": "outside",
    "there": [{"from": "photo", "where": "top.jpg"}],
    "shape": [{"from": "exact", "where": "https://..."}],
    "size":  [{"from": "exact", "where": "https://..."}]}]

seen     outside  you see it on the complete product (default)
         apart    you see it only when the parts come apart
         never    nobody sees it: the script tells you to leave it out
from     photo    a photo of the user shows it clearly                                  95
         exact    the maker, a test or a teardown of this same product shows it         90
         partly   a photo of the user shows some of it                                  70
         family   an older version, or a product of the same line, shows it             65
         type     three or more other products of this type have it                     50
         logic    it must be so for the product to work, but no source shows it         25
clash    true, if two sources disagree and you did not find out why (20 less)

A second source at a different address adds 5. The score of a part is its weakest thing, because a
part with a known size and an unknown shape is still a guess.

--sure   at this score or more, build the part in full. Default 70. The user can change it.
--ask    below this score, ask the user first. Default 40.

Prints JSON. `how` for each part:
  build    build it in full
  guess    build the usual version for this type of product, and put it on the list for approval
  ask      ask the user for a photo or a fact. No answer: build the usual version, keep it plain, and
           do not show it alone
  leave    do not build it
Exit code: 0 nothing to ask, 1 there is something to ask, 3 the file is wrong.
"""
import argparse
import json
import sys

POINTS = {"photo": 95, "exact": 90, "partly": 70, "family": 65, "type": 50, "logic": 25}
THINGS = ("there", "shape", "size")
SAY = {"there": "we guess that it is there", "shape": "the shape is a guess", "size": "the size is a guess"}


def score(evidence, clash):
    if not evidence:
        return 0
    best = max(POINTS[e["from"]] for e in evidence)
    places = {e["where"] for e in evidence}
    return max(0, min(99, best + (5 if len(places) > 1 else 0)) - (20 if clash else 0))


def check(part):
    name = part.get("part")
    if not name:
        sys.exit(stop("a part has no name"))
    if part.get("seen", "outside") not in ("outside", "apart", "never"):
        sys.exit(stop(f"{name}: seen must be outside, apart or never"))
    for thing in THINGS:
        for e in part.get(thing, []):
            if e.get("from") not in POINTS:
                sys.exit(stop(f"{name}: {thing}: from must be one of {', '.join(POINTS)}"))
            if not e.get("where"):
                sys.exit(stop(f"{name}: {thing}: say where the evidence is"))


def stop(message):
    print(json.dumps({"error": message}))
    return 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("parts")
    ap.add_argument("--sure", type=int, default=70)
    ap.add_argument("--ask", type=int, default=40)
    a = ap.parse_args()
    if not 0 <= a.ask <= a.sure <= 100:
        return stop("--ask must not be more than --sure, and both must be 0 to 100")
    try:
        parts = json.load(open(a.parts))
    except (OSError, ValueError) as e:
        return stop(str(e))
    rows = []
    for part in parts:
        check(part)
        each = {t: score(part.get(t, []), part.get("clash")) for t in THINGS}
        weak = min(each, key=each.get)
        s = each[weak]
        how = "leave" if part.get("seen") == "never" else "build" if s >= a.sure else "guess" if s >= a.ask else "ask"
        rows.append({"part": part["part"], "score": s, "how": how, "weakest": weak, "scores": each, "seen": part.get("seen", "outside")})
    rows.sort(key=lambda r: r["score"])
    print(json.dumps({
        "sure": a.sure,
        "parts": rows,
        "ask": [f"{r['part']}: {r['weakest']}" for r in rows if r["how"] == "ask"],
        "for_approval": [f"{r['part']}: {SAY[r['weakest']]} ({r['score']})" for r in rows if r["how"] in ("ask", "guess")],
    }, indent=1))
    return 1 if any(r["how"] == "ask" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
