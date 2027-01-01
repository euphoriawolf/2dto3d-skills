# Helper functions

Made from the source by a script. Each line is `name(arguments)`: what it does. For more, read the function itself with `grep -n -A40 'def NAME' SCRIPT`.


## bl_util.py (every product)

It runs in Blender.

- `reset_scene()`: 
- `bake_modifiers(obj, name=None)`: Return a new plain mesh object with every modifier applied. Use it before UV projection, so the UVs sit on the final smoothed surface, not on the cage. It removes obj: use what it returns.
- `clear_uvs(obj)`: Remove every UV layer. Curve-to-mesh and some primitives add one; the glTF exporter writes the FIRST layer, so a projection added second is silently ignored.
- `photo_uv(objs, material, azimuth, elevation, prep_json, mirror=False, distance=6.0, min_dot=0.15)`: Project a photo that was taken at an angle (a three-quarter photo) onto the model.
- `photo_blend(objs, material, azimuth, elevation, prep_json, mirror=False, distance=6.0, size=4096)`: photo_uv() without hard edges: the photo fades into its mirrored copy, and then into the plain colour, and the result is baked into one new texture. Use it on soft products (leather, fabric, shoes). Use photo_uv() when the photo must stay pixel for pixel (small print, labels).
- `planar_uv(obj, axis_u, axis_v, u_range, v_range, faces=None, flip_u=False, material=None)`: Project UVs along a world axis, like a photo taken straight at the product.
- `facing(direction, min_dot=0.2)`: Predicate for planar_uv: faces whose normal points along direction (a world vector).
- `flat_material(name, rgb, roughness=0.5, metallic=0.0, transmission=0.0, ior=1.45)`: A plain material. rgb is LINEAR (convert from a photo's sRGB with srgb_to_linear).
- `METALS`: gold, rose_gold, white_gold, silver, chrome, steel, aluminium, copper, brass, bronze, nickel, titanium, platinum, dark_chrome, aged_bronze
- `metal_material(name, metal, finish='polished', tint=(1, 1, 1), normal_png=None, orm_png=None)`: Bare metal. metal: a name in METALS. finish: a name in FINISH, or a roughness. Never use a photo for the colour of metal: the photo shows the studio, and the reflection then stays in one place when a person turns the product. tint: a small change, for old or lacquered metal. normal_png and orm_png: the relief and the roughness, for example from tile_util.py brushed.
- `gloss_material(name, rgb, roughness=0.45, coat=1.0, coat_roughness=0.04)`: Lacquer, piano black, car paint, patent leather or shiny plastic: a colour below a clear, sharp coat. rgb is LINEAR. The GLB keeps the coat (KHR_materials_clearcoat).
- `photo_material(name, color_png, orm_png=None, normal_png=None, roughness=0.5, repeat=False)`: A material that the glTF exporter keeps: image base colour, optional packed ORM (G = roughness, B = metallic) and optional normal map. repeat=True: the images are a small tile of cloth or leather that repeats across the UVs.
- `srgb_to_linear(rgb255)`: 
- `bounds(objs=None)`: 
- `fit_to_size(axis, metres, measure=None)`: Scale every mesh uniformly so the model measures `metres` along `axis` ("x", "y", "z"), then put its lowest point at z = 0 and centre it on x and y. Call it last, before export.
- `export_glb(path)`: Export the scene as GLB, metres, Y-up, modifiers applied. It also puts the rotation of each part into its points, because the viewer can take a product apart or open it only if no part has a rotation of its own.
- `crown(obj, degrees=5.0)`: Make the flat faces of a metal, lacquer or glass part reflect as if they had a very small curve. Only the shading normals change: the shape and the outline stay the same. A truly flat plate reflects one point of the room, so it looks like grey or black card. Use it after bake_modifiers(), on parts with beveled edges. Each separate piece of the mesh, such as each letter, gets its own curve.
- `glass_material(name, roughness=0.02, ior=1.5)`: For renders only: a web viewer shows it as plain white on a white page, so use see_through() for a product. Clear glass or clear plastic (ior 1.49 acrylic, 1.58 polycarbonate). Model it as one closed, solid outer shape without an inner wall. After export_glb(), call add_glass(). Frosted glass: roughness 0.35.
- `see_through(name, rgb=(0.55, 0.58, 0.57), alpha=0.035, roughness=0.05)`: Clear or frosted glass and plastic that a person can see in a web viewer on a white page. rgb is LINEAR. Clear: alpha 0.035, and add edge_fins() for the dark outline. Frosted: alpha 0.55, roughness 0.5, the colour of the glass. Use it in place of glass_material(): a viewer shows a transmission material as plain white there.
- `edge_fins(name, outer, wall, count=240, rgb=(0.07, 0.08, 0.08), alpha=0.03)`: The dark outline of round clear glass: thin sheets that stand inside the glass wall and point to the axis. A person looks along them in the middle, so they do not show, and across them at the outline, where they add up. outer: rows of (radius, z) in metres on the outside, from the bottom to the top, about 1 mm apart on curves. wall: how wide the dark line is, in metres, about 6 % of the radius. A larger alpha gives a darker line.
- `add_glass(path, names, thickness, tint=(1, 1, 1), depth=0.05)`: Give glass its thickness and its colour in a finished GLB. Blender leaves both out. thickness: how far light goes through the glass, in metres (a tumbler wall 0.003, a solid bottle base 0.02). tint: LINEAR colour that white light has after it goes through `depth` metres of the glass.
- `add_ior(path, ior, names)`: Write the IOR of a stone into a finished GLB. Blender leaves it out when the transmission is 0, and a viewer then uses 1.5, which gives weak glints. names: a list of material names.

## shape_util.py (shapes, seams, stones, quilting)

It runs in Blender.

- `curve(points)`: A smooth curve through (x, y) points that never overshoots (monotone cubic).
- `soften(a, sigma, loop=False)`: Gaussian smoothing along the first axis.
- `grid_mesh(name, rows, material, loop=False, flip=False, v=None)`: A mesh from an array (rows, columns, 3). loop: the last column joins the first. The UV map covers 0..1 one time. v: optional v value of each row.
- `lathe(name, profile, material, steps=128)`: A round product. profile: (radius, height) points from the bottom to the top, in any unit. The seam of the UV map is at the back (+Y); the front is in the middle of the texture.
- `round_camera(top, bottom, height, width)`: Elevation and distance of the camera for a photo of a standing round product. The front edge of a ring looks like a curve that hangs down: (how far the middle hangs below the two ends, half the width of the ring), in pixels. top: the rim or the highest printed line. bottom: the foot. Use a negative value if the middle is above the ends. height, width: the product, any unit. Returns (elevation, distance) for Photo().
- `smoothstep(t)`: 
- `cord(name, path, material, width=8.0, height=3.8, around=16, steps=40, taper=True, normal=(0, 0, 1), square=0.8, tip=0.02, pinch=None, twist=None)`: A flat lace or strap along a 3D path: a rounded section with closed ends. normal: the direction that its flat side looks at, or one direction for each point of the path. square: 1 = an oval section, 0.4 = a flat band with round edges. tip: size of the ends, 0 to 1. Use 0.6 for an end that goes into a hole. pinch: optional (start, end, length): the width at the two ends, 0 to 1, and how far this goes. A lace becomes narrow and thick where it goes into a hole. twist: optional angle in radians for each step. The second UV map, "Fabric", follows the cord in the units of the path: see fabric().

## hair_util.py (hair, plumes, brushes)

It runs in Blender.

- `hair_material(name, dark, middle, light, folder, roughness=0.55)`: The colour across the picture is the tone of the strand. The colour up the picture goes from the root, which is in shadow, to the tip. The colours are 0 to 255, from the photo.
- `strands(name, roots, tips, out, material, width=0.0009, clumps=0.065, wave=0.008, seed=4)`: One mesh with a strip of 5 triangles for each strand. All lengths are in metres.

## sculpt_util.py (figures from one solid piece)

It runs with `photo.run`, because Blender has no scipy. Only load_sculpt() and solid_bake() run in Blender.

- `join(a, b, soft=0.002)`: Both shapes, with a rounded joint.
- `common(a, b, soft=0.002)`: Only the space that is in both shapes.
- `cut(a, b, soft=0.002)`: Shape a without shape b.
- `load_sculpt(path, name, triangles=200000)`: The figure as (detailed mesh, light mesh with UVs). Give both to solid_bake().
- `solid_bake(high, low, colours, out, kind='wood', heart=(0.0, 0.17), ring=0.002, size=4096, roughness=0.6)`: Colour the figure as if it comes from one solid block, then bake it. There is no seam and no stretched photo. kind "wood": rings around an upright tree. heart is the (x, y) place of the middle of the tree: behind the figure, the front gets ovals and the sides get straight lines. ring: the width of one year in metres. kind "stone": soft clouds and thin veins. ring is the size of the clouds. colours: three sRGB colours from the photo, 0 to 255: light, dark, and the pores or veins.


For a shoe, laces, or photos around a bag, also read `functions-shoes.md`. For a person or a character with clothes, also read `functions-figures.md`.
