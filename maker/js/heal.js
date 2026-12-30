function __heal404(THREE, root) {
  const fine = function (list, at, size) {
    for (let k = 0; k < size; k++) if (!Number.isFinite(list[at + k])) return false;
    return true;
  };
  const done = new Set();
  root.traverse(function (node) {
    if (!fine([node.position.x, node.position.y, node.position.z], 0, 3)) node.position.set(0, 0, 0);
    if (!fine([node.scale.x, node.scale.y, node.scale.z], 0, 3)) node.scale.set(1, 1, 1);
    if (!fine([node.quaternion.x, node.quaternion.y, node.quaternion.z, node.quaternion.w], 0, 4)) node.quaternion.identity();
    if (node.isInstancedMesh) {
      const places = node.instanceMatrix.array;
      for (let i = 0; i + 16 <= places.length; i += 16) {
        if (!fine(places, i, 16)) for (let k = 0; k < 16; k++) places[i + k] = k === 15 ? 1 : 0;
      }
    }
    const geometry = node.geometry;
    if (!geometry || !geometry.attributes || !geometry.attributes.position || done.has(geometry)) return;
    done.add(geometry);
    const position = geometry.attributes.position;
    if (position.isInterleavedBufferAttribute || position.itemSize !== 3) return;
    const points = position.array;
    const broken = new Set();
    let good = -1;
    for (let i = 0; i < position.count; i++) {
      if (!fine(points, 3 * i, 3)) broken.add(i); else if (good < 0) good = i;
    }
    if (!broken.size) return;
    let near = Math.max(good, 0);
    for (let i = 0; i < position.count; i++) {
      if (!broken.has(i)) { near = i; continue; }
      for (let k = 0; k < 3; k++) points[3 * i + k] = good < 0 ? 0 : points[3 * near + k];
    }
    if (node.isMesh) {
      const count = geometry.index ? geometry.index.count : position.count;
      const corners = new Uint32Array(count);
      for (let i = 0; i < count; i++) corners[i] = geometry.index ? geometry.index.getX(i) : i;
      for (let i = 0; i + 3 <= count; i += 3) {
        if (broken.has(corners[i]) || broken.has(corners[i + 1]) || broken.has(corners[i + 2])) corners[i + 1] = corners[i + 2] = corners[i];
      }
      geometry.setIndex(new THREE.BufferAttribute(corners, 1));
      const normal = geometry.attributes.normal;
      if (normal && !normal.isInterleavedBufferAttribute) {
        const smooth = geometry.clone();
        smooth.computeVertexNormals();
        const fresh = smooth.attributes.normal.array;
        for (let i = 0; i < normal.count; i++) {
          if (fine(normal.array, 3 * i, 3)) continue;
          const usable = fine(fresh, 3 * i, 3);
          for (let k = 0; k < 3; k++) normal.array[3 * i + k] = usable ? fresh[3 * i + k] : k === 1 ? 1 : 0;
        }
        normal.needsUpdate = true;
      }
    }
    position.needsUpdate = true;
    geometry.boundingBox = null;
    geometry.boundingSphere = null;
  });
}

