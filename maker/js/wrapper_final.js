function __drawCalls404(root) {
  let count = 0;
  root.traverse(function (node) { if (node.isMesh || node.isLine || node.isPoints) count += 1; });
  return count;
}

function __mergeByMaterial404(THREE, root) {
  root.updateMatrixWorld(true);
  const byMaterial = new Map();
  const groups = [];
  root.traverse(function (node) {
    if (!node.isMesh || node.isInstancedMesh || !node.visible || node.children.length || Array.isArray(node.material)) return;
    const geometry = node.geometry;
    if (!geometry || !geometry.attributes.position) return;
    if (geometry.morphAttributes && Object.keys(geometry.morphAttributes).length) return;
    const names = Object.keys(geometry.attributes).sort();
    const key = names.map(function (n) { return n + ':' + geometry.attributes[n].itemSize; }).join(',');
    if (!byMaterial.has(node.material)) byMaterial.set(node.material, new Map());
    const byLayout = byMaterial.get(node.material);
    if (!byLayout.has(key)) { const group = { names: names, meshes: [] }; byLayout.set(key, group); groups.push(group); }
    byLayout.get(key).meshes.push(node);
  });
  const vector = new THREE.Vector3();
  const normalMatrix = new THREE.Matrix3();
  const merged = [];
  for (const group of groups) {
    const meshes = group.meshes;
    if (meshes.length < 2) continue;
    let vertexCount = 0;
    let indexCount = 0;
    for (const mesh of meshes) {
      const geometry = mesh.geometry;
      vertexCount += geometry.attributes.position.count;
      indexCount += geometry.index ? geometry.index.count : geometry.attributes.position.count;
    }
    const arrays = {};
    for (const name of group.names) arrays[name] = new Float32Array(vertexCount * meshes[0].geometry.attributes[name].itemSize);
    const index = vertexCount > 65535 ? new Uint32Array(indexCount) : new Uint16Array(indexCount);
    let vertexOffset = 0;
    let indexOffset = 0;
    for (const mesh of meshes) {
      const geometry = mesh.geometry;
      const matrix = mesh.matrixWorld;
      normalMatrix.getNormalMatrix(matrix);
      const count = geometry.attributes.position.count;
      for (const name of group.names) {
        const attribute = geometry.attributes[name];
        const size = attribute.itemSize;
        const out = arrays[name];
        for (let i = 0; i < count; i++) {
          const base = (vertexOffset + i) * size;
          if (name === 'position' || name === 'normal') {
            vector.fromBufferAttribute(attribute, i);
            if (name === 'position') vector.applyMatrix4(matrix); else vector.applyNormalMatrix(normalMatrix);
            out[base] = vector.x; out[base + 1] = vector.y; out[base + 2] = vector.z;
          } else {
            out[base] = attribute.getX(i);
            if (size > 1) out[base + 1] = attribute.getY(i);
            if (size > 2) out[base + 2] = attribute.getZ(i);
            if (size > 3) out[base + 3] = attribute.getW(i);
          }
        }
      }
      const flip = matrix.determinant() < 0;
      const triangles = geometry.index ? geometry.index.count : count;
      for (let i = 0; i < triangles; i++) {
        const source = flip ? i - (i % 3) + [0, 2, 1][i % 3] : i;
        index[indexOffset + i] = (geometry.index ? geometry.index.getX(source) : source) + vertexOffset;
      }
      vertexOffset += count;
      indexOffset += triangles;
    }
    const combined = new THREE.BufferGeometry();
    for (const name of group.names) {
      combined.setAttribute(name, new THREE.BufferAttribute(arrays[name], meshes[0].geometry.attributes[name].itemSize));
    }
    combined.setIndex(new THREE.BufferAttribute(index, 1));
    for (const mesh of meshes) mesh.parent.remove(mesh);
    merged.push(new THREE.Mesh(combined, meshes[0].material));
  }
  for (const mesh of merged) root.add(mesh);
}

function __vertices404(root) {
  let count = 0;
  root.traverse(function (node) {
    if ((node.isMesh || node.isLine || node.isPoints) && node.geometry && node.geometry.attributes && node.geometry.attributes.position) {
      count += node.geometry.attributes.position.count;
    }
  });
  return count;
}

function __like404(array, size) {
  return array instanceof Float32Array ? new Float32Array(size)
    : array instanceof Uint16Array ? new Uint16Array(size)
    : array instanceof Uint32Array ? new Uint32Array(size)
    : array instanceof Uint8Array ? new Uint8Array(size)
    : array instanceof Int8Array ? new Int8Array(size)
    : array instanceof Int16Array ? new Int16Array(size)
    : array instanceof Int32Array ? new Int32Array(size)
    : array instanceof Uint8ClampedArray ? new Uint8ClampedArray(size)
    : array instanceof Float64Array ? new Float64Array(size) : null;
}

function __weld404(THREE, root) {
  const bits = new Float32Array(1);
  const word = new Uint32Array(bits.buffer);
  const done = new Set();
  root.traverse(function (node) {
    if (!(node.isMesh || node.isLine || node.isPoints)) return;
    const geometry = node.geometry;
    if (!geometry || !geometry.attributes || !geometry.attributes.position || done.has(geometry)) return;
    done.add(geometry);
    if (geometry.morphAttributes && Object.keys(geometry.morphAttributes).length) return;
    const count = geometry.attributes.position.count;
    const parts = [];
    for (const name of Object.keys(geometry.attributes)) {
      const attribute = geometry.attributes[name];
      const shared = attribute.isInterleavedBufferAttribute ? attribute.data : null;
      const array = shared ? shared.array : attribute.array;
      const size = attribute.itemSize;
      if (attribute.count !== count || !__like404(array, 0) || !(size >= 1)) return;
      parts.push({ name: name, attribute: attribute, array: array, size: size,
        stride: shared ? shared.stride : size, offset: shared ? attribute.offset : 0 });
    }
    const old = geometry.index ? geometry.index.array : null;
    const length = old ? geometry.index.count : count;
    if (old) for (let j = 0; j < length; j++) if (!(old[j] < count)) return;
    let capacity = 16;
    while (capacity < count * 2) capacity *= 2;
    const mask = capacity - 1;
    const table = new Int32Array(capacity).fill(-1);
    const keep = new Uint32Array(count);
    const remap = new Uint32Array(count);
    let unique = 0;
    for (let i = 0; i < count; i++) {
      let h = 0x2545f491;
      for (const part of parts) {
        const base = i * part.stride + part.offset;
        for (let k = 0; k < part.size; k++) {
          bits[0] = part.array[base + k] + 0;
          h = Math.imul(h ^ word[0], 0x9e3779b1);
          h ^= h >>> 15;
        }
      }
      h = Math.imul(h ^ (h >>> 16), 0x85ebca6b);
      h ^= h >>> 13;
      let slot = h & mask;
      for (;;) {
        const found = table[slot];
        if (found < 0) {
          table[slot] = unique;
          keep[unique] = i;
          remap[i] = unique;
          unique += 1;
          break;
        }
        const first = keep[found];
        let same = true;
        for (const part of parts) {
          const a = first * part.stride + part.offset;
          const b = i * part.stride + part.offset;
          for (let k = 0; k < part.size && same; k++) same = part.array[a + k] === part.array[b + k];
          if (!same) break;
        }
        if (same) { remap[i] = found; break; }
        slot = (slot + 1) & mask;
      }
    }
    if (unique === count) return;
    for (const part of parts) {
      const out = __like404(part.array, unique * part.size);
      for (let j = 0; j < unique; j++) {
        const from = keep[j] * part.stride + part.offset;
        for (let k = 0; k < part.size; k++) out[j * part.size + k] = part.array[from + k];
      }
      geometry.setAttribute(part.name, new THREE.BufferAttribute(out, part.size, part.attribute.normalized));
    }
    const index = unique > 65535 ? new Uint32Array(length) : new Uint16Array(length);
    for (let j = 0; j < length; j++) index[j] = remap[old ? old[j] : j];
    geometry.setIndex(new THREE.BufferAttribute(index, 1));
  });
}

function __textures404(root) {
  const found = new Map();
  root.traverse(function (node) {
    const materials = node.material ? [].concat(node.material) : [];
    for (const material of materials) {
      for (const key of Object.keys(material)) {
        const value = material[key];
        if (value && value.isDataTexture && value.image && value.image.data) {
          if (!found.has(value)) found.set(value, []);
          found.get(value).push([material, key]);
        }
      }
    }
  });
  return found;
}

function __shrinkTextures404(THREE, root, limit) {
  for (let pass = 0; pass < 8; pass++) {
    const found = __textures404(root);
    let total = 0;
    let largest = null;
    for (const texture of found.keys()) {
      total += texture.image.data.byteLength;
      if (!largest || texture.image.data.byteLength > largest.image.data.byteLength) largest = texture;
    }
    if (total <= limit || !largest || largest.image.width < 16 || largest.image.height < 16) return;
    const width = largest.image.width;
    const height = largest.image.height;
    const data = largest.image.data;
    const channels = Math.round(data.length / (width * height));
    const halfWidth = Math.floor(width / 2);
    const halfHeight = Math.floor(height / 2);
    const size = halfWidth * halfHeight * channels;
    const out = data instanceof Float32Array ? new Float32Array(size)
      : data instanceof Uint16Array ? new Uint16Array(size) : new Uint8Array(size);
    for (let y = 0; y < halfHeight; y++) {
      for (let x = 0; x < halfWidth; x++) {
        for (let c = 0; c < channels; c++) {
          const a = ((2 * y) * width + 2 * x) * channels + c;
          const b = a + channels;
          const d = a + width * channels;
          out[(y * halfWidth + x) * channels + c] = (data[a] + data[b] + data[d] + data[d + channels]) / 4;
        }
      }
    }
    const smaller = new THREE.DataTexture(out, halfWidth, halfHeight, largest.format, largest.type);
    smaller.wrapS = largest.wrapS;
    smaller.wrapT = largest.wrapT;
    smaller.magFilter = largest.magFilter;
    smaller.minFilter = largest.minFilter;
    smaller.generateMipmaps = largest.generateMipmaps;
    smaller.colorSpace = largest.colorSpace;
    smaller.flipY = largest.flipY;
    smaller.repeat.copy(largest.repeat);
    smaller.offset.copy(largest.offset);
    smaller.needsUpdate = true;
    for (const [material, key] of found.get(largest)) material[key] = smaller;
  }
}


function __bake404(THREE, root) {
  root.updateMatrixWorld(true);
  let vertices = 0;
  root.traverse(function (node) {
    if (node.geometry && node.geometry.attributes.position && !node.isInstancedMesh) vertices += node.geometry.attributes.position.count;
  });
  if (vertices > 250000) return;
  const instance = new THREE.Matrix4();
  const offset = new THREE.Matrix4();
  const places = new Map();
  const thinned = new Map();
  const thin = function (material, ratio) {
    if (!material || !(material.thickness > 0) || Math.abs(ratio - 1) < 1e-6) return material;
    const key = material.uuid + ":" + ratio;
    if (!thinned.has(key)) {
      const copy = material.clone();
      copy.thickness = material.thickness * ratio;
      thinned.set(key, copy);
    }
    return thinned.get(key);
  };
  const reversed = function (geometry) {
    const count = geometry.index ? geometry.index.count : geometry.attributes.position.count;
    const order = new Uint32Array(count - (count % 3));
    for (let i = 0; i < order.length; i++) {
      const corner = i - (i % 3) + [0, 2, 1][i % 3];
      order[i] = geometry.index ? geometry.index.getX(corner) : corner;
    }
    geometry.setIndex(new THREE.BufferAttribute(order, 1));
    return geometry;
  };
  root.traverse(function (node) {
    const isShape = node.isMesh || node.isLine || node.isPoints;
    if (!isShape || !node.geometry || !node.geometry.attributes.position) return;
    const place = new THREE.Vector3().setFromMatrixPosition(node.matrixWorld);
    places.set(node, place);
    const ratio = Math.cbrt(Math.abs(node.matrixWorld.determinant()));
    node.material = Array.isArray(node.material) ? node.material.map((m) => thin(m, ratio)) : thin(node.material, ratio);
    offset.makeTranslation(-place.x, -place.y, -place.z);
    if (node.isInstancedMesh) {
      for (let i = 0; i < node.count; i++) {
        node.getMatrixAt(i, instance);
        node.setMatrixAt(i, instance.premultiply(node.matrixWorld).premultiply(offset));
      }
      node.instanceMatrix.needsUpdate = true;
      node.boundingBox = null;
      node.boundingSphere = null;
      if (node.matrixWorld.determinant() < 0) node.geometry = reversed(node.geometry.clone());
      return;
    }
    let geometry = node.geometry.clone();
    geometry.applyMatrix4(node.matrixWorld);
    geometry.applyMatrix4(offset);
    if (node.isMesh && node.matrixWorld.determinant() < 0) geometry = reversed(geometry);
    node.geometry = geometry;
  });
  root.traverse(function (node) {
    const place = places.get(node);
    let up = new THREE.Vector3();
    for (let p = node.parent; p && p !== root.parent; p = p.parent) {
      const q = places.get(p);
      if (q) { up = q; break; }
    }
    if (place) node.position.copy(place).sub(up); else node.position.set(0, 0, 0);
    node.quaternion.identity();
    node.scale.set(1, 1, 1);
    node.updateMatrix();
  });
  root.updateMatrixWorld(true);
}

export default function generate(THREE) {
  const root = new THREE.Group();
  root.add(__asset404(THREE));
  if (__drawCalls404(root) > 200) __mergeByMaterial404(THREE, root);
  if (__vertices404(root) > 250000) __weld404(THREE, root);
  __shrinkTextures404(THREE, root, 4100000);
/*TILT*/
  __bake404(THREE, root);
  const box = new THREE.Box3().setFromObject(root);
  const size = box.getSize(new THREE.Vector3());
  const extent = Math.max(size.x, size.y, size.z);
  if (extent > 0 && Number.isFinite(extent)) {
    const center = box.getCenter(new THREE.Vector3());
    const scale = 0.999 / extent;
    root.scale.setScalar(scale);
    root.position.set(-center.x * scale, -center.y * scale, -center.z * scale);
  }
  return root;
}
