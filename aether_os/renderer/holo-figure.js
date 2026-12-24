// Parametric subject meshes for the Aether OS volumetric hologram.
// Procedural geometry only: no external assets, deterministic output.

const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
const smoothstep = (e0, e1, x) => {
  const t = clamp((x - e0) / (e1 - e0 || 1), 0, 1);
  return t * t * (3 - 2 * t);
};

// Bust surface: y is height (-0.88..0.72), theta is the revolution angle.
export function figurePoint(y, theta, isFemale) {
  const cosT = Math.cos(theta);
  const sinT = Math.sin(theta);
  let rx = 0.01;
  let rz = 0.01;
  let zShift = 0;

  if (y >= 0.25) {
    const t = clamp((y - 0.25) / 0.47, 0, 1);
    const arc = Math.sqrt(Math.max(0, 1 - t * t));
    rx = (isFemale ? 0.295 : 0.325) * arc;
    rz = (isFemale ? 0.345 : 0.375) * arc;
    zShift = -0.025 * (1 - t) - 0.015;
  } else if (y >= -0.14) {
    const t = (y + 0.14) / 0.39;
    const jawTaper = isFemale ? 0.37 + 0.63 * Math.pow(t, 0.56) : 0.50 + 0.50 * Math.pow(t, 0.44);
    const frontFace = cosT > 0 ? 1 : 0.9;
    rx = (isFemale ? 0.295 : 0.325) * jawTaper;
    rz = (isFemale ? 0.345 : 0.372) * (0.46 + 0.54 * Math.pow(t, 0.48)) * frontFace;
    zShift = 0.025 * (1 - t) - 0.015;
    if (cosT > 0.25 && t < 0.34) rz += 0.036 * Math.pow(cosT, 3) * Math.sin((t / 0.34) * Math.PI);
  } else if (y >= -0.37) {
    const t = (y + 0.37) / 0.23;
    const baseW = isFemale ? 0.146 : 0.188;
    const flare = 1 + 0.38 * Math.pow(1 - t, 2);
    rx = baseW * flare;
    rz = baseW * 0.96 * flare;
    zShift = -0.04 + 0.045 * t;
    if (cosT > 0.25 && t > 0.62) {
      const chin = smoothstep(0.62, 1, t);
      rz += 0.072 * chin * Math.pow(cosT, 2.5);
    }
  } else {
    const t = clamp((-0.37 - y) / 0.53, 0, 1);
    const shoulder = isFemale ? 0.82 : 0.96;
    rx = (isFemale ? 0.205 : 0.255) + (shoulder - 0.21) * Math.pow(t, 0.42);
    rz = (isFemale ? 0.178 : 0.215) + (isFemale ? 0.125 : 0.15) * Math.sin(Math.min(1, t * 1.1) * Math.PI * 0.65);
    zShift = -0.045;
    if (t < 0.32 && cosT > 0.15) rz += 0.025 * Math.sin((t / 0.32) * Math.PI) * Math.pow(cosT, 2);
  }

  const x = rx * sinT;
  let z = rz * cosT + zShift;

  if (y > -0.14 && y < 0.34 && cosT > 0.05) {
    const mask = smoothstep(0.05, 0.48, cosT);
    const cheekL = Math.exp(-Math.pow((x - 0.145) / 0.078, 2) - Math.pow((y - 0.06) / 0.055, 2));
    const cheekR = Math.exp(-Math.pow((x + 0.145) / 0.078, 2) - Math.pow((y - 0.06) / 0.055, 2));
    z += (cheekL + cheekR) * (isFemale ? 0.04 : 0.032) * mask;

    const eyeL = Math.exp(-Math.pow((x - 0.095) / 0.046, 2) - Math.pow((y - 0.14) / 0.026, 2));
    const eyeR = Math.exp(-Math.pow((x + 0.095) / 0.046, 2) - Math.pow((y - 0.14) / 0.026, 2));
    z -= (eyeL + eyeR) * 0.032 * mask;

    const brow = Math.exp(-Math.pow(x / 0.18, 2) - Math.pow((y - 0.205) / 0.028, 2));
    z += brow * (isFemale ? 0.02 : 0.036) * mask;

    const bridge = Math.exp(-Math.pow(x / 0.025, 2)) * smoothstep(0.22, 0.13, y) * smoothstep(0.01, 0.09, y);
    const tip = Math.exp(-Math.pow(x / 0.025, 2) - Math.pow((y - 0.03) / 0.023, 2));
    z += (bridge * 0.048 + tip * 0.064) * mask;

    const lipTop = Math.exp(-Math.pow(x / 0.056, 2) - Math.pow((y + 0.044) / 0.012, 2));
    const lipLow = Math.exp(-Math.pow(x / 0.05, 2) - Math.pow((y + 0.071) / 0.013, 2));
    z += (lipTop * 0.027 + lipLow * 0.024) * mask;
  }

  const ear = Math.exp(-Math.pow((y - 0.075) / 0.105, 2)) * Math.pow(Math.abs(sinT), 26);
  return [x + Math.sign(x) * ear * 0.045, y, z];
}

export function figureNormal(y, theta, isFemale) {
  const p = figurePoint(y, theta, isFemale);
  const py = figurePoint(y + 0.012, theta, isFemale);
  const pt = figurePoint(y, theta + 0.025, isFemale);
  const dy = [py[0] - p[0], py[1] - p[1], py[2] - p[2]];
  const dt = [pt[0] - p[0], pt[1] - p[1], pt[2] - p[2]];
  let nx = dt[1] * dy[2] - dt[2] * dy[1];
  let ny = dt[2] * dy[0] - dt[0] * dy[2];
  let nz = dt[0] * dy[1] - dt[1] * dy[0];
  const len = Math.hypot(nx, ny, nz) || 1;
  return [nx / len, ny / len, nz / len];
}

// Closed triangle mesh of the bust: contiguous surface, not a point lattice.
export function buildFigureMesh(isFemale, rings = 76, segs = 88) {
  const positions = [];
  const normals = [];
  const uvs = [];
  const indices = [];

  for (let r = 0; r <= rings; r++) {
    const v = r / rings;
    const y = -0.88 + v * 1.6;
    for (let s = 0; s <= segs; s++) {
      const u = s / segs;
      const theta = u * Math.PI * 2;
      const p = figurePoint(y, theta, isFemale);
      const n = figureNormal(y, theta, isFemale);
      positions.push(p[0], p[1], p[2]);
      normals.push(n[0], n[1], n[2]);
      uvs.push(u, v);
    }
  }

  const row = segs + 1;
  for (let r = 0; r < rings; r++) {
    for (let s = 0; s < segs; s++) {
      const a = r * row + s;
      const b = a + 1;
      const c = a + row;
      const d = c + 1;
      indices.push(a, c, b, b, c, d);
    }
  }

  return {
    positions: new Float32Array(positions),
    normals: new Float32Array(normals),
    uvs: new Float32Array(uvs),
    indices: new Uint32Array(indices),
  };
}

// CORE 0 subject: displaced icosphere lattice.
export function buildCoreMesh(subdiv = 3) {
  const t = (1 + Math.sqrt(5)) / 2;
  let verts = [
    [-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0],
    [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t],
    [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1],
  ].map((v) => {
    const l = Math.hypot(v[0], v[1], v[2]);
    return [v[0] / l, v[1] / l, v[2] / l];
  });
  let faces = [
    [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11],
    [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
    [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9],
    [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1],
  ];

  for (let s = 0; s < subdiv; s++) {
    const mid = new Map();
    const next = [];
    const midpoint = (a, b) => {
      const key = a < b ? `${a}_${b}` : `${b}_${a}`;
      if (mid.has(key)) return mid.get(key);
      const va = verts[a];
      const vb = verts[b];
      const m = [va[0] + vb[0], va[1] + vb[1], va[2] + vb[2]];
      const l = Math.hypot(m[0], m[1], m[2]);
      verts.push([m[0] / l, m[1] / l, m[2] / l]);
      mid.set(key, verts.length - 1);
      return verts.length - 1;
    };
    for (const [a, b, c] of faces) {
      const ab = midpoint(a, b);
      const bc = midpoint(b, c);
      const ca = midpoint(c, a);
      next.push([a, ab, ca], [b, bc, ab], [c, ca, bc], [ab, bc, ca]);
    }
    faces = next;
  }

  const radius = 0.62;
  const positions = [];
  const normals = [];
  const uvs = [];
  const indices = [];
  for (const v of verts) {
    const d = 1 + 0.09 * Math.sin(v[0] * 5.1) * Math.cos(v[1] * 4.3) + 0.05 * Math.sin(v[2] * 7.7);
    const p = [v[0] * radius * d, v[1] * radius * d, v[2] * radius * d];
    positions.push(p[0], p[1], p[2]);
    normals.push(v[0], v[1], v[2]);
    uvs.push(Math.atan2(v[2], v[0]) / (Math.PI * 2) + 0.5, v[1] * 0.5 + 0.5);
  }
  for (const [a, b, c] of faces) indices.push(a, b, c);

  return {
    positions: new Float32Array(positions),
    normals: new Float32Array(normals),
    uvs: new Float32Array(uvs),
    indices: new Uint32Array(indices),
  };
}

// Orbital gimbal path (line strip).
export function buildRingPath(radius, segments = 160, wobble = 0.02) {
  const out = [];
  for (let i = 0; i <= segments; i++) {
    const a = (i / segments) * Math.PI * 2;
    const r = radius * (1 + wobble * Math.sin(a * 3));
    out.push(Math.cos(a) * r, Math.sin(a) * r, 0);
  }
  return new Float32Array(out);
}

// Projector shaft: open truncated cone under the subject.
export function buildShaftMesh(segments = 48, levels = 10) {
  const positions = [];
  const uvs = [];
  const indices = [];
  for (let l = 0; l <= levels; l++) {
    const v = l / levels;
    const y = -0.92 + v * 1.15;
    const r = 0.34 + v * 0.86;
    for (let s = 0; s <= segments; s++) {
      const u = s / segments;
      const a = u * Math.PI * 2;
      positions.push(Math.cos(a) * r, y, Math.sin(a) * r);
      uvs.push(u, v);
    }
  }
  const row = segments + 1;
  for (let l = 0; l < levels; l++) {
    for (let s = 0; s < segments; s++) {
      const a = l * row + s;
      const b = a + 1;
      const c = a + row;
      const d = c + 1;
      indices.push(a, c, b, b, c, d);
    }
  }
  return {
    positions: new Float32Array(positions),
    uvs: new Float32Array(uvs),
    indices: new Uint32Array(indices),
  };
}
