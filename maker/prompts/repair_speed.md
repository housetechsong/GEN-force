This module is too slow for the validator, which allows 5 seconds for module evaluation plus generate() on a
busy server. Nearly all of its time goes into the per-pixel loops that fill its DataTextures:
{loops}
Edit it so those loops do far less work and the renders look the same:
- make each texture whose pixels do more than a few operations at most 256x256, keeping its UV mapping, repeat and
  filtering so it covers the same area with the same pattern;
- compute what depends only on the row once per row, and what depends only on the column once per texture;
- replace Math.exp, Math.pow and other curves evaluated per pixel with small lookup tables computed once, and read
  noise from a small precomputed table;
- skip a patch's, spot's or line's blending for pixels outside its bounding box;
- keep every texture, color, pattern, part, shape and material; change only how the texture data is computed.

Reply format for this step only: first what you lighten and how (at most 8 short bullets, no code), then edits to
the module, not a new module, as one or more blocks:
<<<<<<< SEARCH
(lines copied exactly from the module)
=======
(the lines that replace them)
>>>>>>> REPLACE
Copy the SEARCH lines character for character, with their indentation, and take enough of them that they occur only
once in the module. Blocks are applied one after another. An empty replacement deletes the lines.

Module:
{source}
