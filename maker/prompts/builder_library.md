

## Factory library (already in the module: do not define or copy it)

A tested helper library is prepended to your module automatically. Start generate() with `const F = factory404(THREE);`
and build with it, so your code goes into the object's parts, proportions and details instead of plumbing. Use your own
THREE code wherever a part needs a shape the library does not give. Every call is deterministic. Sizes are in your own
units; positions are [x, y, z] arrays; colors are hex numbers.

Materials and surfaces (judges see fine surface detail: give every visible material its real surface):
- `F.mat(color, {kind, color2, rough, metal, bump, repeat, scale, seed, contrast, clearcoat, sheen, opacity, side, emissive, map})`
  -> cached MeshStandard/Physical material. `kind` adds a procedural color texture plus a matching bump map:
  plain noise wood fabric knit leather brushed plastic rubber stone concrete paper ceramic stripes checker grid dots
  tiles quilt perforated scales bark fur. Without `color2` the texture varies a little around `color`; with `color2`
  (the darker/recessed shade) the pattern runs between the two; `repeat` (number or [u, v]) tiles it; `scale` changes the
  pattern frequency (0.5 = coarser); `bump` = bump strength (default 0.6, 0 = none); `contrast` scales the color
  variation; `opacity` < 1 = transparent; `side: 'double'` for open thin sheets; `clearcoat` (0-1) for glossy
  lacquer/ceramic; `map` = your own DataTexture instead of a kind.
- `F.paint(size, bgColor, (set, rect, disc, n) => {...})` -> DataTexture for labels, prints, dials, logos: `set(x, y, hex)`,
  `rect(x0, y0, x1, y1, hex)`, `disc(cx, cy, r, hex)`; pixel y runs downward. Use with `F.mat(0xffffff, {map})`.
- `F.tex(kind, {color, color2, size, repeat, scale})` -> {map, bump} if you need the raw textures. Texture memory is
  limited (4 MB): each kind at the default size 256 costs 0.5 MB, so use at most about six textured kinds, `size: 128` for small parts.

Geometry (all return BufferGeometry with UVs and normals):
- `F.rbox(w, h, d, r, seg)` box with rounded edges of radius r. `F.cushion(w, h, d, puff, r)` soft bulging pad/seat/pillow.
- `F.extrude(outline, depth, bevel, holes)` flat part from a 2D outline (array of [x, y] or a THREE.Shape), centered on z,
  rounded bevel; `holes` = arrays of [x, y] for real through-openings. Outlines: `F.rrectPts(w, h, r)`, `F.circlePts(r, n, cx, cy)`,
  or your own points. `F.shape(pts, holes)` -> THREE.Shape.
- `F.lathe([[radius, y], ...], {wall, seg, smooth, closed})` turned/round part from a bottom-to-top profile, spline-smoothed;
  `wall: t` makes a hollow vessel (cup, bowl, vase, pot, lampshade) with real wall thickness t, a rounded rim and a floor.
- `F.tube([[x, y, z], ...], r, {closed, seg, rseg, tension})` smooth tube through points (handles, cables, frames, rails,
  rims, straps); r may be a function t -> radius (0..1 along the tube) for tapering.
- `F.loft([{y, w, d, r, x, z}, ...], n)` smooth body through stacked rounded-rectangle cross-sections (bodies, bottles,
  shoes, seats, hulls, handles); r = corner radius of each section.
- `F.blob(sx, sy, sz, amp, seed)` organic ellipsoid with noise bumps (rocks, food, animal parts, foliage clumps).
- `F.deform(geometry, (v, i) => {...})` displace vertices of any well-segmented geometry (bend, taper, twist, dent, wave).
- `F.noise(x, y, seed)`, `F.fbm(x, y, seed, octaves)`, `F.hash(x, y, seed)` deterministic 0..1 noise for your own code.

Placement:
- `F.add(parent, geometryOrMesh, material, [x, y, z], [rx, ry, rz], scale)` -> Mesh added to parent.
- `F.rod(a, b, r, material, r2)` -> cylinder Mesh from point a to point b (legs, spokes, struts, pins); add it yourself.
- `F.group(parent, [x, y, z], [rx, ry, rz])` -> Group. `F.repeat(parent, geometry, material, n, (i, dummy) => {...})` one
  InstancedMesh: set dummy.position/rotation/scale per copy (bolts, buttons, slats, keys, studs, stones).
  `F.ring(parent, geometry, material, n, radius, y, a0)` n copies around the Y axis facing out.
- `F.seam(parent, [[x, y, z], ...], width, color)` thin dark groove/stitch/panel-gap line along points.

Example opening:
```
export default function generate(THREE) {
  const F = factory404(THREE);
  const root = new THREE.Group();
  const leather = F.mat(0x6b3b22, { kind: 'leather', rough: 0.55 });
  F.add(root, F.cushion(0.9, 0.16, 0.8, 0.25), leather, [0, 0.45, 0]);
  ...
  return root;
}
```
