# Make it look real

Rules that apply to every product. Each rule comes from a fault that we found and corrected.

## Shape

- Build each real layer as its own part. A layer has an edge, a thickness, and a gap to the next layer.
  Shoe: tongue below the lace edges. Bag: flap above the body. Chair: cushion above the frame.
- Let the person see into an opening. Continue the inside surface to the end. Do not close it with a flat wall.
- Follow the path of a real cord, strap or chain: out of its hole, over the edge, along the surface.
  Then measure the distance from each end to its hole. More than 1 mm is a fault.
- Look at the model in plain grey before you add colour. Colour hides shape faults.
- Look into each opening with a different colour for each part. Parts that cut through each other become visible.
- Compare the outline of the full model, not the outline of the first shape. Loose parts change it.
- Check each part alone against the same part in the photo. A correct outline of the full product can hide
  a wrong part. Give each part its own name, so that you can hide the other parts and compare it.
- Do not say that two photos disagree before you test the camera. A camera a few degrees above the product
  moves the outline of the bottom edge. Run `outline_check()` at elevations 0, 2, 4 and 6. Use the best one.
  If a fault stays, use the measured size from the fact sheet, and write the decision there.
- Look at the part that is farthest from the camera in the photo. A check from the photo angle hides faults there.
  Shoe or boot: look at the toe from the side, from the front and from above. The top line falls evenly to the tip.
- A toe can match the outline of the photo and still look like a beak. Measure the height of the nose above the sole
  edge in the photo, and check if the tip of the sole lifts. Copy both.
- A heel lies over the end of the sole with a thin front lip. The sole is thin below the arch and goes on for at least
  10 mm inside the heel. If the sole stops at the heel, a dark gap shows.
- Copy the folds that the photo shows, for example at the ankle. Trace the fold in the photo. Make a soft dent, about
  2 mm deep and 5 mm wide, in the shape and not only in the picture. A thin line looks like a scratch.
- Find the seams of a leather product before you draw its pattern. A pressed pattern stops at each seam, and each
  panel has its own direction. On a boot with a front seam, the rows make V shapes when you look from above.
  Draw the rows and the cells in real millimetres on each panel.
- A pattern that is pressed into leather becomes flatter where the leather is stretched, as on a toe. Copy the
  size and the depth of the pattern from that area of the photo. Do not continue the pattern of the flat area.
- When a part moves away in the `apart` display, it must not go through a different part. A lining stays in its shell.
- Let loose parts fall into place: `settle()`. Laces, cords and straps that you place by hand look stiff.
  Hold the parts that are tight. Move only the free part.

## Surface

- A photo contains shadow, blur and compression noise. Do not put these on the model as relief.
  Find the plain panels and fill them with one colour: `clear_panel()`.
- Remove a blurred print first. Then draw the sharp print in the same place. Two prints on top of
  each other look dirty.
- A print of one colour gets its own material: `raise_print(ink=...)`. A photo leaves its shine, its blur
  and its rough pixels on the print. That shine does not move when the person turns the model.
- Trace a print in the photo, where its sides are straight. On the unwrapped surface the same side is a
  curve, and it becomes a wave when you make it smooth. `raise_print(ink=...)` does this.
- A fabric follows the direction of its part. Threads go along a lace, a strap or a sleeve: `fabric()`.
  A pattern that goes across a part at an angle looks like a picture on it.
- Use the fabric only where the product has it. Fade it out at the edge of the panel.
- Keep white paint at sRGB 231 or less. A brighter white loses its detail in the viewer.
- Do not paint shadows into the colour. Put soft shadows in the occlusion map: `add_depth()`.
- A crease in a white material is grey, because light goes from side to side. `bounce()` does this.

## Light

- The colour in the GLB is the colour of the material. It contains no light from the photo. The photo decides the
  hue, the pattern and the proportions. The viewer decides the brightness and the contrast.
- Remove a colour cast before you take a colour from the photo: a white or grey background must have equal red,
  green and blue. If the seller gives a colour code or a fabric sample, it wins over the photo.
- The lights of Blender do not go into the GLB. The viewer makes the light, so judge the model in the viewer.
- Use neutral grey light, one large light above the front, and a soft shadow on the floor.
- On matte white, more lamps and black cards change almost nothing. The ratio of main light to
  fill light sets the look.
- Measure the light against the photo. Compare the brightness of the white parts at 10 %, 50 % and 90 %.
  Correct the light when a value differs by more than 5.
- For metal, glass and glaze, the room needs large white areas and a few narrow dark cards. A shiny product
  shows only its room. An even grey room makes chrome look like grey plastic.
