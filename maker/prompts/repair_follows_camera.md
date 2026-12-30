This module makes its pattern, or some of its parts, follow the camera: its code reads the position or direction of
the camera and uses it to turn, shift or place them, so they stay turned to the viewer from every side. That is not
allowed. As on a real object, the pattern and the parts must stay fixed to the object while the camera moves around it.
Edit only what this needs:
- compute texture coordinates, noise and painted patterns only from the object's own position, normal and uv. Do not use
  for them cameraPosition, rows or columns of viewMatrix or modelViewMatrix, angles of the view direction (atan, asin,
  acos, sin or cos of it), or the view-space x and y of the surface point;
- delete every onBeforeRender or onAfterRender callback that changes an offset, rotation, position, matrix or uniform;
- keep ordinary shading: lights, highlights, Fresnel edges, and for glass or crystal the view ray of each pixel refracted
  into the object to read a pattern that is fixed inside it;
- fix the pattern where it is now seen from the front, with the camera on +Z, so the front view looks the same, and
  continue it naturally over the sides and the back;
- keep every other part, color, material and texture as it is.

Reply format for this step only: first what followed the camera and how it is fixed to the object now (at most 6 short
bullets, no code), then edits to the module, not a new module, as one or more blocks:
<<<<<<< SEARCH
(lines copied exactly from the module)
=======
(the lines that replace them)
>>>>>>> REPLACE
Copy the SEARCH lines character for character, with their indentation, and take enough of them that they occur only
once in the module. Blocks are applied one after another. An empty replacement deletes the lines.

Module:
{source}
