# Helper functions for people and characters

Made from the source by a script. These lines are complete: do not read the source.

## figure_util.py

```text
A person or a character: pose a body to a picture, then make clothes, boots and hair on it (skill v0.11).

Part of the 2dto3D photo-to-model skill. MIT licence. Run your figure.py with the `photo.run` command of doctor.py. It
needs numpy, scipy and scikit-image, so it does not run in Blender. build.py then reads the parts with load_figure().
First make rest.npz with figure_body.py.

All lengths are in metres, at the size of the model. X is right in the picture, Y is back, Z is up, the front looks to -Y.
"L" is the left side of the figure, and it is at the RIGHT of a picture from the front. Example, for a figure of 0.2 m:

    from figure_util import *
    view = View(px_per_metre=4200, origin=(512, 980), elevation=8)      # the picture: scale, the point (0, 0, 0), camera
    fig = Figure("rest.npz")
    fig.pose(view, height=.19, hip=(510, 560), pelvis=(0, 0, 0), chest=(0, -3, 0), head=(10, 0, 0),
             arms={"L": dict(elbow=(640, 420), wrist=(700, 520), hand=(715, 580)), "R": dict(...)},
             legs={"L": dict(knee=(560, 760), ankle=(570, 930)), "R": dict(...)})
    fig.look("pose.png", photo="photo.png")                              # correct the pose before you make clothes
    shirt = Cloth(fig, ends={"arm.L": .8, "arm.R": .8, "neck": 1.05}, hem=-.1, gap=.0022, cell=.0006)
    shirt.fold(view, front=[[(480, 420), (500, 470), (490, 520)]], width=.0018, depth=.0006)
    fig.add("Shirt", shirt.mesh())
    fig.add("Side panel left", shirt.patch("trunk", [(60, .1), (110, .1), (110, .8), (60, .8)], thickness=.0004))
    fig.add("Cuff left", shirt.band("arm.L", .76, width=.004, thickness=.0008))
    fig.hide(shirt)
    fig.save("parts.npz")

A place on the body is (limb, t). "arm.L": 0 = shoulder, 1 = elbow, 2 = wrist. "leg.L": 0 = hip, 1 = knee, 2 = ankle.
"trunk": 0 = base of the spine, 1 = base of the neck. "neck": 1 = base of the neck, 2 = base of the skull.
Start with cell = height / 180 to judge the shape. Use height / 330 for the last round. Make one part at a time.
```


### View

`View(px_per_metre, origin, elevation=0.0, azimuth=0.0)`: The camera of the picture, far away. origin: the pixel of the point (0, 0, 0). Azimuth and elevation as in round.py.

- `.point(px, py, near=0.0)`: A pixel -> a point. near: metres toward the camera.
- `.pixel(p)`: Points -> (px, py, metres toward the camera).

### Figure

`Figure(path)`: 

- `.pose(view, height, hip, arms, legs, pelvis=(0, 0, 0), chest=(0, 0, 0), head=(0, 0, 0), sizes=None, floor=0.0)`: Put the joints of the body on the joints in the picture. height: of the standing body, sole to crown, in metres. The pose changes the height of the figure, not this number. hip: the pixel of the base of the spine. pelvis, chest, head: (turn, nod, lean) in degrees. turn: + looks to the left of the picture. nod: + looks down. lean: + moves the top to the right of the picture. Each angle is from the picture, and not from the part below it. arms: elbow, wrist, hand (the pixel of the end of the middle finger). Optional: elbow_near, wrist_near (True: the joint is nearer to the camera than the joint before it), lift (degrees: raises the shoulder), palm (the direction that the palm looks to, a vector), fingers {1..5: (spread, curl)} in degrees, 1 = thumb. spread: + moves a finger to the right of the picture, on the two hands. Use the opposite sign for the other hand. legs: knee, ankle. Optional: knee_near (default True), ankle_near (default False). If a joint is far from its pixel, try the other value of near. toes (degrees: + turns the toes out), raised (True: this foot is in the air). sizes: length factors, for a stylized figure: torso, neck, head, arm, hand, leg, or one side only, such as "leg.R". floor: the height of the soles. It prints how far each joint is from its pixel.
- `.line(limb, n=121)`: The middle line of a limb: (t values, points).
- `.place(limb, t)`: (point, direction to the end of the limb) at the place t. t can be a little below or above the limb.
- `.around(limb, p)`: Points -> (degrees around the limb, t). points: (n, 3). 0 = the front of the chest as pose() turned it, + goes to the left side of the figure. For an arm or a leg, 0 is the side that looks to the front. A button band is near 0: if it is more than 15 degrees away in the picture, the turn of the chest is wrong.
- `.on_skin(px, py)`: The point and the normal of the skin at a pixel of the picture.
- `.add(name, mesh, uv=None)`: Keep a part. mesh: (points, triangles). uv: one pair for each corner of each triangle, from cloth.uv() or hair.mesh().
- `.mark(name, value)`: Keep a place for build.py: a button, a buckle, the middle of an eye. Read it there with marks(). value: numbers only. For face(): for name, place in fig.face().items(): fig.mark("face." + name, place).
- `.face()`: Places on the face for glasses, a mask or a hat: eye.L, eye.R, ear.L, ear.R, nose (between the eyes, on the skin), top (of the skull), and the directions left, front and up of the head.
- `.look(path, photo=None, parts=None, head=False)`: A quick picture, without Blender (about 5 seconds): the body and the parts so far over the photo, then from the front, the left, the back and the right. photo: the picture that the pixels of pose() come from. parts: names, or all of them. Use it after pose(), before you make clothes, and after each part. head=True: the head alone and large, from the front, the front left, the left and the back (about 10 seconds).
- `.hide(cloth, deep=0.012)`: Remove the skin below a cloth, so that no skin comes through. A border of `deep` metres stays at each opening. For a figure of 20 cm, give .003.
- `.boot(side, length=None, top=1.72, toe='round', heel=0.12, cell=None, width=1.0, sole_height=1.0)`: A boot or a shoe on the foot: {"upper": mesh, "sole": mesh}. side: "L" or "R". length: heel to toe in metres. The default is the foot + 12 %, and the longest is about 1.5 times the default. top: the end of the shaft on the leg (2 = ankle, so a low shoe has 1.97). toe: "round" or "square". heel: its height / length. width and sole_height: factors, for a wide work boot or a thick sole. If trousers hang over it, make the boot first, then use trousers.over(side).
- `.skin_picture(path, skin, lips=None, brows=None, cheeks=None, brow_tilt=0, brow_height=0, size=2048, blush=None)`: The colour of the skin with lips, eyebrows and warm cheeks, as a picture for photo_material(). Colours are 0 to 255. Look at the face alone and large after this, and correct the colours. A colour of None leaves that part out. brow_tilt: + lifts the outer ends (angry or bold), - lifts the inner ends (sad or worried), about -4 to 4. brow_height: + is higher. blush: the colour of a round spot below the outer corner of each eye, for a cartoon or a doll. Use it in place of cheeks.

### Cloth

`Cloth(fig, ends=(), hem=None, waist=None, gap=0.002, cell=0.0008, join=None, thickness=None, open=None)`: A garment on the posed body. It follows the skin at the distance `gap`, so the skin cannot come through. ends where it stops on each limb: {"arm.L": .8, "arm.R": .8, "neck": 1.05} for a shirt, {"leg.L": 1.9, "leg.R": 1.9} for trousers. A limb without an entry is not covered. A shirt covers the top of the legs as far as the hem. hem the lower edge of a shirt, a jacket or a dress: t on the trunk (-.15 is over the hips), or a line of pixels. waist the upper edge of trousers or a skirt: t on the trunk. gap the distance from the skin in metres, or {limb: gap}, or {limb: [(t, gap), ...]}. Tight: 0.5 % of the height of the body. A shirt: 1.2 %. Loose trousers: 2 to 3 %. Give an outer garment a larger gap than the garment below it, by 1 % or more. join how much it closes the hollows of the body, in metres (default 1.2 % of the height). A skirt needs more. Too much pulls the cloth in to the body: then the garment below it comes through. thickness, open the thickness at an opening, and how far you can look into the opening.

- `.covered(p, deep)`: Which of these skin points the garment hides.
- `.over(*sides)`: Let trousers or a long skirt hang over the boots of these sides, "L" and "R". Make the boots first. Use it before fold().
- `.fold(view=None, front=(), back=(), width=0.0018, depth=0.0006)`: Folds from lines of pixels that you read in the picture, 3 or more points for each line. back: the folds on the side that the picture does not show, in the same pixels, as if you look through the figure. A line can also be (points, width, depth). Folds go from a point that pulls (an elbow, a knee, a button) to a point that hangs.
- `.mesh(even=0)`: The garment: closed inside, with a real opening at each edge. even: 30 to 40 takes the small notches out of each edge.
- `.uv(mesh, tile=0.02)`: Cloth directions for fig.add(): across goes around the body or the limb, up goes along it. tile: the real size of one tile of the cloth picture at the size of the model. Use it with photo_material(..., repeat=True).
- `.patch(limb, outline, thickness=0.0005, cell=None)`: A panel, a pocket, a button band or a print with an edge, laid around a limb. outline: (degrees, t) points, see around(). Use this for each panel that goes to the side or the back: an outline from the picture tears there.
- `.drawn(outline, thickness=0.0005, cell=None, view=None)`: A patch from an outline of pixels, on the side that the picture shows. Use it only where the garment looks at the camera. On an arm or a leg, use patch(): for its outline, around(limb, at(px, py)[0][None]) gives the degrees and t of a pixel.
- `.band(limb, t, width, thickness, cell=None, lean=0.0)`: A ring that follows the surface: a cuff, a waistband, a belt, a sock edge, a strap. lean: degrees, + lowers the front.
- `.at(px, py, view=None)`: The point and the normal of the garment at a pixel: the place of a button, a buckle, a badge.

### Hair

`Hair(fig, line=None, cell=None, full=1.0, seed=5)`: Hair as solid locks with a direction. A direction on the head is (around, down) in degrees: around: 0 = the forehead, 90 = its left ear, 180 = the back; down: 0 = the crown, 90 = the height of the ears. line: the hairline, (around, down) points, around from -180 to 180 or from 0 to 360. The standard is short hair. For long hair, make the locks longer than the line. Locks are for a stylized figure, a statue or a toy. For real strands, use hair_util.py.

- `.lock(start, end, width=12, height=6, lift=7, tip=0, curl=0, tone=None)`: One lock from start to end. width and height are half sizes and lift is the distance from the skull, for a head that is 120 units wide. tip: the end stands out (+) or lies down (-). curl: degrees, the bend to one side.
- `.sweep(start, end, around, n, past=0, width=12, height=6, lift=7, tip=0, curl=0, loose=4)`: n locks from a parting to the hairline: the first goes from `start` to the hairline at around[0], the last from `end` to the hairline at around[1]. past: how far they go below the hairline, in degrees.
- `.back(rows=3, n=18, around=(88, 272), length=0)`: The sides and the back: rows of locks from the crown, the lowest row first. length: + makes them longer. -7 to -10 removes the loose ends at the nape, for short hair.
- `.comb(left, right=None, part=None, lines=9, depth=1.0)`: Smooth hair with grooves, for hair that a tie, a bun or a band pulls to one place. Without it, mesh() gives free locks. left, right: the place that the strands go to on each side of the parting, (around, down) in degrees: the tie, or the nape (180, 125). Give only `left` if all hair goes to one place. part: the parting at the forehead, in degrees around, -50 to 50, - is to the right of the figure. None: no parting. lines: grooves on one side. depth: 1 = about 1.5 % of the width of the head.
- `.mesh()`: (mesh, uv) for fig.add(name, *hair.mesh()). Use hair_material() of hair_util.py: across is the tone, up is root to tip.

### Functions

`load_figure()`, `marks()`, `studs()` and `sheet()` run in Blender, in `build.py`. The others run in `figure.py`.

- `relax(mesh, n=8, where=None)`: Make a mesh even and keep its size, for example the sole of a boot with a rough edge. n: about 4 to 40. where: a function of the points that gives 0 (leave it) to 1 (even).
- `skin_band(fig, limb, t, width, thickness, gap=None, lean=0.0, boot=False, n=72)`: A ring on the bare skin: a bracelet, a watch strap, a sweatband, a choker. boot=True: a strap around the shaft of a boot, with limb "leg.L" or "leg.R". It takes only the ring, and not the thumb. lean: degrees.
- `collar(fig, height=None, leaf=None, gap=None, split=26, stand_only=False, point=16, n=121)`: A shirt collar: rows of points (n, 24, 3). In figure.py: fig.mark("collar", collar(fig)). In build.py: sheet("Collar", marks("parts.npz")["collar"], cloth, .0006). height: of the stand. leaf: how far the folded part hangs down. split: degrees from the middle to each front end. A larger split is a more open collar. stand_only: a mandarin collar. point: degrees that the lower corner of each front end goes to the middle, 0 = a straight end. gap: from the neck to the collar.
- `tail(points, width, depth=None, n=34, seed=3, even=False)`: A ponytail, a braid end, a horse tail or a tassel: tapered locks around a curved line. It gives (mesh, uv) for fig.add(name, *tail(...)). points: 4 to 8 points in space, root first. From the picture: fig.view.point(px, py, near). width: half sizes across the picture, one for each point, in metres. depth: the same to the camera, or None for 0.8 of the width. Put a tie or a band over the root. even: True for one colour, to fit hair with comb().
- `load_figure(path, looks, skin, white=None, iris=None, skin_triangles=60000)`: Make the objects in build.py. looks: {part name: (material, number of triangles)}. A part without a look is an error. skin, white, iris: materials. Returns {name: object}, with "Body skin" and "Eyes". Units are metres.
- `marks(path)`: The places that figure.py kept with fig.mark().
- `studs(name, places, profile, material, around=20)`: Buttons, rivets, buckle pins, badges: one object with a turned shape on each place. places: (point, normal) pairs, as cloth.at() gives. profile: (radius, height above the surface) rows from the edge to the middle. Start below the surface: (.0009, -.0004).
- `sheet(name, rows, material, thickness, bevel=None)`: A folded sheet with a thickness, such as a collar(): one object from rows of points.

## figure_face.py

```text
A cartoon face for a figure: large eyes, a small nose, a smile, eyelashes and eyebrows (skill v0.11).

Part of the 2dto3D photo-to-model skill. MIT licence. Run it with the `photo.run` command of doctor.py, like figure_util.py.
Use it for a cartoon, a game character or a toy with a stylized head. Do not use it for a realistic statue. Example:

    from figure_util import *
    from figure_face import *
    cartoon_head("rest.npz", "cartoon.npz", eyes=1.6, nose=.8)           # after figure_body.py, before Figure()
    fig = Figure("cartoon.npz")
    fig.pose(view, ..., sizes={"head": 1.5})                             # a cartoon head is also larger on its body
    eyes(fig, brow_tilt=-.2)                                             # parts: "Iris right", "Lashes right", "Eyebrow right", and left
    eye_picture("iris.png", outer=(58, 84, 40), inner=(150, 176, 92))
    fig.skin_picture("skin.png", (232, 170, 132), lips=(210, 118, 100), blush=(240, 128, 108))

In build.py, give load_figure() a look for each part: photo_material("Iris", "iris.png", roughness=.08) for the two irises, and a
flat_material() for the lashes and the eyebrows. Give it `white`, and leave `iris` out: the iris is a part here.
```

- `cartoon_head(source, target, eyes=1.5, apart=1.08, nose=0.8, mouth=0.85, lips=0.72, jaw=0.05, skull=1.06, cheeks=0.03, smile=0.07, open=0.3)`: Change the realistic head in rest.npz into a cartoon head, and save it as a new file. The body below it becomes plain, like a shop mannequin, so the figure must wear clothes. Factors, 1 = no change: eyes (1.3 to 1.7), apart (the distance of the eyes), nose (.7 to 1.2: 1.1 or more on a wide or flat face), mouth (width), lips (height), skull. Amounts, 0 = none: jaw (narrower, to .15), cheeks (fuller, to .06), smile (to .07. More opens a dark gap at the corners of the mouth. Below 0 is sad. For a large smile, also put "mouth/mouth-angles-up": 1 in body.json), open (the eyelids, 0 to .5).
- `eyes(fig, iris=0.6, look=(0, 0), lash=1.0, brow_tilt=-0.15, brow_bend=0.3, brow_height=0.0, brow_width=1.0, turn_out=0.06, wing=1.0)`: The irises, the upper eyelashes and the eyebrows as parts: "Iris right", "Iris left", "Lashes right", "Eyebrow right" and so on. Use it after fig.pose(). iris: its size, .5 to .75. look: (to the left of the figure, up), -.3 to .3. lash: the thickness: .5 for a man or a boy, 0 for none. brow_tilt: + lifts the outer ends (bold or angry), - lowers them (friendly or sad). brow_bend: the arch. brow_height: + is higher, in eye sizes. brow_width: the thickness. turn_out: turns the two irises to the ears, to .2: give more if the figure looks at its nose. wing: the outer end of the lashes, 0 for a man. The brow_tilt of skin_picture() has a different scale.
- `eye_picture(path, outer=(58, 84, 40), inner=(150, 176, 92), pupil=0.43, size=512)`: The picture of an iris with a pupil, a dark rim and two lights, for the "Iris" parts. outer, inner: its colours, 0 to 255. pupil: its size.

## figure_body.py

```text
Make a plain human body for a figure, and save it for figure_util.py (skill v0.11). MIT licence.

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
```
