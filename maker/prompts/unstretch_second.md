This step has one job. The module stretches the whole object, or the group that holds all of it, with a scale that differs between the axes (a scale.set with unequal values, or a scale.x, scale.y or scale.z set on that object). Remove that scale and give the object the same final proportions through the parts themselves:
1. Work out the factor the stretch applies along X, along Y and along Z.
2. Change every part's own size parameters by those factors: widths, heights and depths, radii and lengths, profile and path points, extrusion depths.
3. Move every part by the same factors: multiply each position along X, Y and Z, nested groups and instances included.
4. For a rotated part, apply the factors along the object's axes, not along the part's own axes.
5. Use no scale call with different values along different axes for this, on any object or geometry.
Then check the renders against the target: the overall width, height and depth must match it as before. Keep every color, material, texture, count and detail, and the structure of the code, exactly as they are; change only the numbers this needs.
