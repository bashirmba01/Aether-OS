// Local-only bounded parsers. Materials, scripts and external references are never loaded.
const MAX_VERTICES = 100000;
const MAX_EDGES = 300000;

export function normalizeEdges(edges) {
  if (!edges.length || edges.length % 6 || edges.length > MAX_EDGES * 6) throw new Error('No usable edges, or geometry exceeds 300,000 edges.');
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < edges.length; i++) {
    if (!Number.isFinite(edges[i])) throw new Error('Model contains invalid coordinates.');
    min[i % 3] = Math.min(min[i % 3], edges[i]);
    max[i % 3] = Math.max(max[i % 3], edges[i]);
  }
  const size = Math.max(...max.map((v, i) => v - min[i]));
  if (!Number.isFinite(size) || size < 1e-10) throw new Error('Model has no spatial extent.');
  const center = max.map((v, i) => (v + min[i]) / 2);
  return Float32Array.from(edges, (v, i) => (v - center[i % 3]) / size * 1.35);
}

function appendLoop(edges, points, close = true) {
  for (let j = 0; j < points.length - (close ? 0 : 1); j++) {
    edges.push(...points[j], ...points[(j + 1) % points.length]);
    if (edges.length > MAX_EDGES * 6) throw new Error('Model exceeds 300,000 edges.');
  }
}

export function parseCadFile(name, buffer) {
  if (!(buffer instanceof ArrayBuffer) || buffer.byteLength > 20 * 1024 * 1024) throw new Error('Model exceeds 20 MB.');
  const ext = String(name).split('.').pop().toLowerCase();
  const edges = [];
  if (ext === 'obj') {
    const vertices = [], shapes = [];
    for (const raw of new TextDecoder().decode(buffer).split(/\r?\n/)) {
      const tokens = raw.split('#')[0].trim().split(/\s+/);
      const type = tokens.shift();
      if (type === 'v') {
        if (vertices.length >= MAX_VERTICES) throw new Error('OBJ exceeds 100,000 vertices.');
        if (tokens.length < 3) throw new Error('Incomplete OBJ vertex.');
        vertices.push(tokens.slice(0, 3).map(Number));
      } else if (type === 'f' || type === 'l') {
        if (tokens.length < (type === 'f' ? 3 : 2)) throw new Error('Incomplete OBJ face or line.');
        const indices = tokens.map((t) => {
          const index = Number(t.split('/')[0]);
          if (!Number.isInteger(index) || index === 0) throw new Error('Invalid OBJ index.');
          return index < 0 ? vertices.length + index : index - 1;
        });
        shapes.push({ indices, close: type === 'f' });
        if (shapes.length > MAX_VERTICES) throw new Error('Too many OBJ faces.');
      }
    }
    for (const shape of shapes) appendLoop(edges, shape.indices.map((i) => {
      if (!vertices[i]) throw new Error('OBJ references a missing vertex.');
      return vertices[i];
    }), shape.close);
  } else if (ext === 'stl') {
    const view = new DataView(buffer);
    const triangles = buffer.byteLength >= 84 ? view.getUint32(80, true) : 0;
    if (triangles && 84 + triangles * 50 === buffer.byteLength) {
      if (triangles > MAX_VERTICES) throw new Error('STL exceeds 100,000 triangles.');
      for (let i = 0; i < triangles; i++) {
        const points = [];
        for (let j = 0; j < 3; j++) {
          const offset = 84 + i * 50 + 12 + j * 12;
          points.push([0, 4, 8].map((k) => view.getFloat32(offset + k, true)));
        }
        appendLoop(edges, points);
      }
    } else {
      const text = new TextDecoder().decode(buffer);
      if (!/^\s*solid\b/i.test(text)) throw new Error('Invalid or truncated STL file.');
      const points = [];
      for (const match of text.matchAll(/\bvertex\s+(\S+)\s+(\S+)\s+(\S+)/gi)) {
        points.push(match.slice(1, 4).map(Number));
        if (points.length === 3) { appendLoop(edges, points); points.length = 0; }
      }
      if (points.length) throw new Error('Incomplete STL triangle.');
    }
  } else throw new Error('Choose a local .stl or .obj model.');
  return normalizeEdges(edges);
}

export function proceduralCad(type = 'reactor') {
  const edges = [];
  if (type === 'cube') {
    const points = Array.from({ length: 8 }, (_, i) => [i & 1 ? 1 : -1, i & 2 ? 1 : -1, i & 4 ? 1 : -1]);
    for (let i = 0; i < 8; i++) for (let bit of [1, 2, 4]) if (!(i & bit)) edges.push(...points[i], ...points[i | bit]);
  } else {
    for (let layer = 0; layer < 6; layer++) {
      const y = -0.8 + layer * 0.32, radius = layer === 0 || layer === 5 ? 0.65 : 0.48;
      for (let j = 0; j < 48; j++) {
        const a = j / 48 * Math.PI * 2, b = (j + 1) / 48 * Math.PI * 2;
        edges.push(Math.cos(a) * radius, y, Math.sin(a) * radius, Math.cos(b) * radius, y, Math.sin(b) * radius);
        if (layer < 5 && j % 6 === 0) edges.push(Math.cos(a) * radius, y, Math.sin(a) * radius, Math.cos(a) * 0.48, y + 0.32, Math.sin(a) * 0.48);
      }
    }
    for (let j = 0; j < 12; j++) {
      const a = j / 12 * Math.PI * 2;
      edges.push(Math.cos(a) * 0.18, -0.8, Math.sin(a) * 0.18, Math.cos(a) * 0.18, 0.8, Math.sin(a) * 0.18);
    }
  }
  return normalizeEdges(edges);
}
