# Helper functions for shoes, laces and bags

- `top_outline(path, length, background=247)`: The plan of a shoe from a photo from above with the toe at the TOP of the picture. Returns (x from the heel, y of the lateral edge, y of the medial edge), all in the unit of `length`. The lateral side (-Y) must be at the RIGHT of the picture; mirror the photo if not.
- `side_line(path, length, edge='bottom', mirror=False, background=247)`: The outline of a product in a side photo as (x, z) points, in the unit of `length`: z = 0 at the lowest pixel. edge: "bottom" or "top". mirror: the photo shows the +X end at the left.
- `shoe(plan, sole_line, bottom_line, rim, material, sole_lines=None, rim_from=None, around=360, up=44, lace_from=0.36, steep=(0.3, 0.3), bottom_lines=None, step=None, scoop=(), nose=0.0, rim_shift=None, waist=(), name='shoe')`: The outside of a low shoe as one closed band: sole, side walls and toe, up to the edge of the foot opening. Heel at x = 0, toe at +X, lateral side at -Y. Any unit; call fit_to_size() after.
- `shoe_inside(info, lining, insole, sole, floor_z=None, padding=14, wall=3.0)`: The parts that close a shoe(): bottom, padded collar with lining, and insole. The rim is read from the shoe, so call it after the shape is final. The lining follows the inside of the upper as far as the toe, so a person who looks into the shoe sees below the tongue. padding: radius of the padded roll at the heel. It becomes thin beside the laces. wall: thickness of the upper. Both are for a shoe of 562 units. Returns [bottom, lining, insole].
- `tongue(info, shell, material, lining, back, crown, wings=(44, 52), end=460, dip=(4, 9), under=7, thickness=4.5, pad=None, padding=14, full=2.3, across=81, along=170, name='tongue')`: The tongue of a shoe(), as its own layer. It starts below the toe part, goes below the two edges beside the laces, and comes up between the two padded rolls of the collar, with a gap on each side. Its place comes from the shoe, so you give only what the photos show: back: x of the middle of its free edge. crown: (x, z) points of its middle line, from the side photo. wings: how much farther back its two corners are than the middle (lateral, medial). dip: how far it is below the edge of the shoe, (beside the laces, at the collar). under: how far it goes below the edge beside the laces. end: x of its front end, below the toe part. pad: optional (gap to the free edge, gap to the sides, length of the legs, start of the notch, height) of a moulded pad with the shape of a U. Use the same padding as in shoe_inside(). full: how full the free end is from side to side. 2.3 = round, 5 = almost flat with round sides. All numbers but crown, back and full are for a shoe of 562 units. Returns [sheet, back side].
- `keep_inside(points, tree, gap)`: Move the points of an inner layer that go through the layer round it. tree: the BVHTree of that layer, with normals that look out. gap: the space that stays between the two.
- `into_hole(path, start, end, shell, depth)`: A lace path whose ends go into their holes: the last point goes along the surface normal into the upper. start, end: the place of the hole of that end, or None. Same space as the path. Returns (path, normals): give the normals to cord(), so that the lace lies flat on the steep sides.
- `ease(path, radius)`: Make the sharp bends of a path round. A lace cannot fold in one point. The two ends stay. radius: about the size of the smallest bend, in the units of the path.
- `lie_flat(path, shell, reach, normals, soft)`: The normals for cord(), so that the flat side of a lace lies on the wall and turns over the edge. reach: (start, end) length on the outer side of shell. normals: for the part between, one for each point. soft: the length of the turn, about half the width of the lace.
- `eyelets(name, places, shell, material, size=0.0048, shift=0.0011, lift=0.0002, around=28, rings=6)`: The dark holes that laces go into, as one object. Without them a lace ends on the surface and looks like a strip that someone cut. places: the holes, as given to into_hole(), in metres. size: diameter. shift: how far the hole goes on past the end of the lace, so that you see its dark edge. Give a dark, rough material. Call it after settle().
- `settle(ropes, colliders, steps=260, gravity=2e-05, seed=1)`: Let laces, cords and straps fall into place: a small physics simulation (position based dynamics, Mueller and others 2007). It runs one time, during the build. The result is an ordinary shape.
- `taut(path)`: A lace is tight: between its two ends it touches only the highest places. Path in world space.
- `bumper(info, material, half_low, half_high, top, lift, name='bumper')`: The rubber of the outsole that comes up over the toe: a panel on the surface of a shoe(). half_low, half_high: half width at the ground and at its top edge. top: its height above the ground side of the toe. lift: how far it is in front of the surface. Same unit as shoe().
## wrap_util.py (photos around a shoe or a bag, laces, print)

It runs in Blender.

- `read_image(path)`: Pixels as float32, 0..255, sRGB as stored, first row at the BOTTOM of the picture.
- `write_image(name, a, path, data=False)`: Save an array of 0..255 (first row at the bottom) and return the Blender image.
- `blur(a, sigma, wrap=(False, False), axes=(0, 1))`: Gaussian blur of the first two axes, or of one of them (three box passes).
- `sample(a, x, y, sharp=False)`: Read picture a at pixel positions.
- `smooth(t)`: 
- `grow(mask, r)`: 
- `pull_to_pins(obj, photos, pins, reach=0.1, all_objs=None, keep=None)`: Move the surface onto points that two photos show.
- `trace_on(photo, pixels, objs, lift=0.0, steps=0)`: Points that you read off a photo -> points on the model: a ray from the camera through each pixel, to the first surface of objs.
- `normal_map(height, pos, wrap=False, used=None)`: Height in metres -> tangent-space normal map (0..255, +Y up, as glTF needs).
- `weave_height(kind, pitch, points, normals)`: A fabric pattern, 0 (deep) to 1 (high), at a constant real size on any surface.
- `photo_height(lum, valid, metres, scales=(1.5, 4.5, 13))`: Height in metres from brightness: dark is deep (Glencross et al.
- `wrap_photos(objs, photos, pins=(), weave=(), out='wrap', size=(3072, 1536), relief=0.6, white=236, flatten=0.5, plain=None, copies=(), print_ratio=0.5, roughness=0.82, print_roughness=0.5, metal=None, keep_uv=False, wrap_u=False, fill=None, carve=None)`: Put all the photos on objs as one texture, with relief and roughness.
- `raise_print(wrap, height=0.0007, bevel=0.0008, min_area=4e-05, where=None, grid=1536, spacing=0.003, ink=None)`: Give printed stripes and logos real thickness: a thin part with a rounded edge on top of the surface.
- `fabric(material, out, kind='braid', pitch=0.0008, depth=0.00012, repeat=4, shade=0.16, unit=1.0, size=512)`: Put a small fabric picture that repeats on a material.
- `bounce(ao, albedo)`: Light goes from one side of a crease to the other, so a crease in a white material is grey and a crease in a black material is black.
- `add_depth(wraps=(), parts=(), reach=None, samples=48, weave=None, size=2048, out=None)`: Bake the soft shadows of the creases into the occlusion map, and write all textures.
- `find_camera(photo, objs, azimuths, elevations, distances=(3, 4, 6, 9))`: The camera of a photo, for example of a view that an image generator made.
- `pull_to_outline(objs, photos, move=None, reach=0.02, most=0.01, rounds=6, keep=None)`: Move the surface until its outline is the outline in the photos.
- `outline_check(photos, objs, out=None, limit=3.0)`: Compare the outline of the model with the outline of the product in each photo.
- `part_check(photos, parts, objs, known=None, out=None, limit=3.0, zoom=3)`: Compare each part alone with the photos.
- `decal(path, pixel, point, scale, right, up, outline, white=None, soft=1.5, reach=0.02, metres=None, ink=None)`: A fill for wrap_photos: put a part of a picture flat on the surface, for a side that only a generated view shows, or for a print that you completed.
- `clear_panel(outline, colour, side, soft=0.005)`: A fill for wrap_photos: one plain colour on a part of the surface.
- `layers(*fills)`: Several fills as one.
