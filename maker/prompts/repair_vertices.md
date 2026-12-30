The validator rejected this module only because it has too many vertices: {count:,}, counted after
identical vertices were merged, and the limit is {limit:,}. Edit it so it has at most about {goal:,} vertices (about
{cut}% fewer) and looks the same in the renders:
- lower the segment counts of the densest parts first (radial, height, tubular, curve, path and extrusion segments of
  cylinders, spheres, tori, tubes, lathes and extrusions), only as far as their outlines stay smooth up close;
- merge or simplify parts that are hidden inside other parts or too small to see;
- keep every visible part with its shape, size, position, colors and materials, and keep all text and markings;
- do not scale the object or any part to do this.

Reply format for this step only: first the parts you lighten and how (at most 8 short bullets, no code), then edits to
the rejected module, not a new module, as one or more blocks:
<<<<<<< SEARCH
(lines copied exactly from the rejected module)
=======
(the lines that replace them)
>>>>>>> REPLACE
Copy the SEARCH lines character for character, with their indentation, and take enough of them that they occur only
once in the module. Blocks are applied one after another. An empty replacement deletes the lines.

Rejected module:
{source}
