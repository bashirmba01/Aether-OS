// HD Volumetric WebGL2 Hologram Renderer for Aether OS
// Supports Ultra-HD 32k point sculptures, anatomical beauty contours, silk hair plasma,
// real-time audio reactivity, quality presets, and dynamic color themes.
import { proceduralCad } from './cad-loader.js';
import { buildThermalGeometry, drawReactor, drawBlueprint, REACTOR_VERTEX, REACTOR_FRAGMENT } from './studio-geometry.js';
import { drawProjectionBase } from './holo-motion.js';

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function smoothstep(edge0, edge1, x) {
  const t = clamp((x - edge0) / (edge1 - edge0 || 1), 0, 1);
  return t * t * (3 - 2 * t);
}

const HOLO_THEMES = {
  auto: null,
  royal_orchid: { a: [0.91, 0.45, 0.98], b: [1.0, 0.80, 0.36], aura: 'rgba(192, 38, 211, 0.24)' },
  rose_nebula: { a: [0.98, 0.44, 0.68], b: [1.0, 0.84, 0.54], aura: 'rgba(244, 63, 94, 0.22)' },
  cyber_cyan: { a: [0.08, 0.90, 1.0], b: [1.0, 0.65, 0.16], aura: 'rgba(0, 229, 255, 0.20)' },
  solar_gold: { a: [1.0, 0.78, 0.28], b: [1.0, 0.96, 0.76], aura: 'rgba(251, 191, 36, 0.20)' },
  emerald_matrix: { a: [0.20, 0.95, 0.68], b: [0.28, 0.88, 1.0], aura: 'rgba(16, 185, 129, 0.20)' },
};

function evalBustPoint(y, theta, isFemale) {
  const cosT = Math.cos(theta);
  const sinT = Math.sin(theta);
  let rx = 0.01;
  let rz = 0.01;
  let zShift = 0.0;

  if (y >= 0.25) {
    const t = clamp((y - 0.25) / 0.47, 0, 1);
    const arc = Math.sqrt(Math.max(0.0, 1.0 - t * t));
    rx = (isFemale ? 0.295 : 0.325) * arc;
    rz = (isFemale ? 0.345 : 0.375) * arc;
    zShift = -0.025 * (1.0 - t) - 0.015;
  } else if (y >= -0.14) {
    const t = (y + 0.14) / 0.39;
    const jawTaper = isFemale ? (0.37 + 0.63 * Math.pow(t, 0.56)) : (0.50 + 0.50 * Math.pow(t, 0.44));
    const frontFace = cosT > 0 ? 1.0 : 0.90;
    rx = (isFemale ? 0.295 : 0.325) * jawTaper;
    rz = (isFemale ? 0.345 : 0.372) * (0.46 + 0.54 * Math.pow(t, 0.48)) * frontFace;
    zShift = 0.025 * (1.0 - t) - 0.015;
    if (cosT > 0.25 && t < 0.34) {
      rz += 0.036 * Math.pow(cosT, 3) * Math.sin((t / 0.34) * Math.PI);
    }
  } else if (y >= -0.37) {
    const t = (y + 0.37) / 0.23;
    const baseW = isFemale ? 0.146 : 0.188;
    const flare = 1.0 + 0.38 * Math.pow(1.0 - t, 2.0);
    rx = baseW * flare;
    rz = baseW * 0.96 * flare;
    zShift = -0.04 + 0.045 * t;
    if (cosT > 0.25 && t > 0.62) {
      const chinBlend = smoothstep(0.62, 1.0, t);
      rz += 0.072 * chinBlend * Math.pow(cosT, 2.5);
    }
  } else {
    const t = clamp((-0.37 - y) / 0.53, 0, 1);
    const shWidth = isFemale ? 0.82 : 0.96;
    rx = (isFemale ? 0.205 : 0.255) + (shWidth - 0.21) * Math.pow(t, 0.42);
    rz = (isFemale ? 0.178 : 0.215) + (isFemale ? 0.125 : 0.15) * Math.sin(Math.min(1, t * 1.1) * Math.PI * 0.65);
    zShift = -0.045;
    if (t < 0.32 && cosT > 0.15) {
      rz += 0.025 * Math.sin((t / 0.32) * Math.PI) * Math.pow(cosT, 2);
    }
  }

  const x = rx * sinT;
  let z = rz * cosT + zShift;

  if (y > -0.14 && y < 0.34 && cosT > 0.05) {
    const faceMask = smoothstep(0.05, 0.48, cosT);
    const cheekL = Math.exp(-Math.pow((x - 0.145) / 0.078, 2) - Math.pow((y - 0.06) / 0.055, 2));
    const cheekR = Math.exp(-Math.pow((x + 0.145) / 0.078, 2) - Math.pow((y - 0.06) / 0.055, 2));
    z += (cheekL + cheekR) * (isFemale ? 0.040 : 0.032) * faceMask;

    const eyeL = Math.exp(-Math.pow((x - 0.095) / 0.046, 2) - Math.pow((y - 0.14) / 0.026, 2));
    const eyeR = Math.exp(-Math.pow((x + 0.095) / 0.046, 2) - Math.pow((y - 0.14) / 0.026, 2));
    z -= (eyeL + eyeR) * 0.032 * faceMask;

    const brow = Math.exp(-Math.pow(x / 0.18, 2) - Math.pow((y - 0.205) / 0.028, 2));
    z += brow * (isFemale ? 0.020 : 0.036) * faceMask;

    const noseBridge = Math.exp(-Math.pow(x / 0.025, 2)) * smoothstep(0.22, 0.13, y) * smoothstep(0.01, 0.09, y);
    const noseTip = Math.exp(-Math.pow(x / 0.025, 2) - Math.pow((y - 0.03) / 0.023, 2));
    z += (noseBridge * 0.048 + noseTip * 0.064) * faceMask;

    const lipUpper = Math.exp(-Math.pow(x / 0.056, 2) - Math.pow((y + 0.044) / 0.012, 2));
    const lipLower = Math.exp(-Math.pow(x / 0.050, 2) - Math.pow((y + 0.071) / 0.013, 2));
    z += (lipUpper * 0.027 + lipLower * 0.024) * faceMask;
  }

  const ear = Math.exp(-Math.pow((y - 0.075) / 0.105, 2)) * Math.pow(Math.abs(sinT), 26);
  return [x + Math.sign(x) * ear * 0.045, y, z];
}

function evalBustWithNormal(y, theta, isFemale) {
  const p = evalBustPoint(y, theta, isFemale);
  const py = evalBustPoint(y + 0.012, theta, isFemale);
  const pt = evalBustPoint(y, theta + 0.025, isFemale);
  const dy = [py[0] - p[0], py[1] - p[1], py[2] - p[2]];
  const dt = [pt[0] - p[0], pt[1] - p[1], pt[2] - p[2]];
  let nx = dt[1] * dy[2] - dt[2] * dy[1];
  let ny = dt[2] * dy[0] - dt[0] * dy[2];
  let nz = dt[0] * dy[1] - dt[1] * dy[0];
  const len = Math.hypot(nx, ny, nz) || 1;
  return { p, n: [nx / len, ny / len, nz / len] };
}

function buildMiraGeometry() {
  const data = [];
  const ribbonStrips = [];
  const pushV = (p, n, col, size, phase, grp) => {
    data.push(p[0], p[1], p[2], n[0], n[1], n[2], col[0], col[1], col[2], size, phase, grp);
  };

  // 1. Ultra-HD Sculpted Female Bust (~20,000 stardust points for seamless silhouette)
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  const bustCount = 20000;
  for (let i = 0; i < bustCount; i++) {
    const u = i / bustCount;
    const y = u < 0.72
      ? -0.88 + (u / 0.72) * 1.60
      : -0.14 + ((u - 0.72) / 0.28) * 0.44;
    const theta = ((i * goldenAngle) % (Math.PI * 2)) - Math.PI;
    const { p, n } = evalBustWithNormal(y, theta, true);
    const frontFace = n[2] > 0.22 ? 1.0 : 0.0;
    const rimBias = 1.0 - Math.abs(n[2]);

    let r = 0.84 + 0.16 * rimBias;
    let g = 0.22 + 0.50 * frontFace + 0.24 * rimBias;
    let b = 0.98;
    if (y < -0.34 && y > -0.62 && Math.abs(Math.sin(theta * 3)) > 0.62) {
      r = 1.0; g = 0.82; b = 0.48;
    }
    const sz = (y > -0.14 && y < 0.28 && frontFace > 0.4) ? 1.85 : (2.15 + 1.35 * rimBias);
    pushV(p, n, [r, g, b], sz, i * 0.017, 0.0);
  }

  // 2. HD Flowing Nebula Silk Hair (64 layered ribbons draping seamlessly around crown -> cheeks -> shoulders)
  const strandCount = 64;
  const ptsPerStrand = 115;
  for (let s = 0; s < strandCount; s++) {
    const side = s % 2 === 0 ? 1 : -1;
    const lane = Math.floor(s / 2) / (strandCount / 2);
    const strip = [];
    for (let k = 0; k < ptsPerStrand; k++) {
      const t = k / (ptsPerStrand - 1);
      const y = 0.73 - Math.pow(t, 1.28) * 1.58 + 0.025 * Math.sin(clamp(t * 2.2, 0, 1) * Math.PI);
      const crownArch = t < 0.42 ? Math.sin((t / 0.42) * Math.PI * 0.5) : 1.0;
      const fallT = clamp((t - 0.42) / 0.58, 0, 1);
      const cheekInward = -0.048 * Math.sin(clamp(fallT * 1.9, 0, 1) * Math.PI) * (1.0 - lane * 0.4);
      const shoulderCascade = Math.pow(fallT, 1.25) * (0.30 + 0.38 * lane);
      const silkCurl = 0.024 * Math.sin(t * 7.5 + lane * 3.0) * smoothstep(0.25, 0.7, t);
      const xBase = side * (0.015 + (0.315 + 0.085 * lane) * crownArch + cheekInward + shoulderCascade + silkCurl);
      const zCurve = (0.06 * Math.cos(t * 2.6) - 0.20 * smoothstep(0.16, 0.85, t) - 0.06 * lane + 0.028 * Math.sin(t * 7.5 + lane * 4.5));
      const p = [xBase, y, zCurve];
      const n = [side * 0.72, 0.18, 0.67];

      const goldMix = Math.exp(-Math.pow((t - 0.22) / 0.20, 2)) * (1.0 - lane * 0.55);
      const r = clamp(0.90 + goldMix * 0.10 - t * 0.10, 0, 1);
      const g = clamp(0.32 + goldMix * 0.54 + smoothstep(0.65, 0.0, t) * 0.24, 0, 1);
      const b = clamp(0.97 - goldMix * 0.34, 0, 1);
      pushV(p, n, [r, g, b], 2.25 + (1.0 - lane) * 1.15, s * 0.27 + t * 4.0, 1.0);
      strip.push(...p, r, g, b, s * 0.27 + t * 4.0);
    }
    ribbonStrips.push(new Float32Array(strip));
  }

  // 3. HD Facial Beauty & Collar Contour Curves (Almond Eyes, Brows, Nasal Spine, Cupid's-Bow Lips, Clavicle)
  const beautyCurves = [
    // Almond Upper Eyelid Arches + Irises
    ...[-1, 1].map((sd) => Array.from({ length: 24 }, (_, j) => {
      const f = j / 23;
      const th = sd * (0.19 + f * 0.22);
      const y = 0.145 + 0.016 * Math.sin(f * Math.PI);
      const { p } = evalBustWithNormal(y, th, true);
      return [p[0], p[1], p[2] + 0.016, 1.0, 0.90, 0.98, j * 0.11];
    })),
    ...[-1, 1].map((sd) => Array.from({ length: 20 }, (_, j) => {
      const f = j / 19;
      const th = sd * (0.20 + f * 0.20);
      const y = 0.132 - 0.008 * Math.sin(f * Math.PI);
      const { p } = evalBustWithNormal(y, th, true);
      return [p[0], p[1], p[2] + 0.014, 0.92, 0.65, 0.98, j * 0.11];
    })),
    // Graceful Eyebrow Arches
    ...[-1, 1].map((sd) => Array.from({ length: 26 }, (_, j) => {
      const f = j / 25;
      const th = sd * (0.14 + f * 0.38);
      const y = 0.208 + 0.022 * Math.sin(f * Math.PI);
      const { p } = evalBustWithNormal(y, th, true);
      return [p[0], p[1], p[2] + 0.014, 1.0, 0.88, 0.62, j * 0.12];
    })),
    // Nasal Bridge Light Spine
    Array.from({ length: 18 }, (_, j) => {
      const f = j / 17;
      const y = 0.18 - f * 0.15;
      const { p } = evalBustWithNormal(y, 0.0, true);
      return [p[0], p[1], p[2] + 0.010, 1.0, 0.86, 0.95, j * 0.1];
    }),
    // Sculpted Upper & Lower Lip Curves
    Array.from({ length: 28 }, (_, j) => {
      const f = j / 27;
      const th = -0.22 + f * 0.44;
      const bow = 0.008 * Math.cos(f * Math.PI * 2);
      const y = -0.044 + bow;
      const { p } = evalBustWithNormal(y, th, true);
      return [p[0], p[1], p[2] + 0.016, 1.0, 0.56, 0.84, j * 0.14];
    }),
    Array.from({ length: 26 }, (_, j) => {
      const f = j / 25;
      const th = -0.19 + f * 0.38;
      const y = -0.072 - 0.008 * Math.sin(f * Math.PI);
      const { p } = evalBustWithNormal(y, th, true);
      return [p[0], p[1], p[2] + 0.016, 0.98, 0.52, 0.82, j * 0.14];
    }),
    // Collarbone & Trapezius Gold Shimmer Sweeps
    Array.from({ length: 48 }, (_, j) => {
      const f = j / 47;
      const th = -0.98 + f * 1.96;
      const y = -0.43 - 0.042 * Math.cos(th * 1.6);
      const { p } = evalBustWithNormal(y, th, true);
      return [p[0], p[1], p[2] + 0.014, 1.0, 0.84, 0.52, j * 0.09];
    }),
    Array.from({ length: 56 }, (_, j) => {
      const f = j / 55;
      const th = -1.35 + f * 2.70;
      const y = -0.58 - 0.05 * Math.cos(th * 1.2);
      const { p } = evalBustWithNormal(y, th, true);
      return [p[0], p[1], p[2] + 0.010, 0.94, 0.62, 0.98, j * 0.09];
    }),
  ];
  for (const curve of beautyCurves) {
    const strip = [];
    for (const pt of curve) {
      strip.push(...pt);
      pushV([pt[0], pt[1], pt[2]], [0, 0, 1], [pt[3], pt[4], pt[5]], 2.4, pt[6], 1.0);
    }
    ribbonStrips.push(new Float32Array(strip));
  }

  // 4. HD Bokeh Stardust Halo (~3,600 motes)
  for (let m = 0; m < 3600; m++) {
    const a = (m * 2.39996) % (Math.PI * 2);
    const rad = 0.28 + 0.78 * Math.pow((m % 113) / 113, 0.68);
    const y = -0.88 + ((m * 0.6180339) % 1.72);
    const p = [Math.cos(a) * rad, y, Math.sin(a) * rad * 0.52 - 0.10];
    const isGold = m % 4 === 0;
    const col = isGold ? [1.0, 0.86, 0.45] : [0.88, 0.50, 1.0];
    pushV(p, [0, 0, 1], col, isGold ? 2.5 : 1.85, m * 0.11, 2.0);
  }

  return { particles: new Float32Array(data), strips: ribbonStrips };
}

function buildApexGeometry() {
  const data = [];
  const strips = [];
  const pushV = (p, n, col, size, phase, grp) => {
    data.push(p[0], p[1], p[2], n[0], n[1], n[2], col[0], col[1], col[2], size, phase, grp);
  };

  const hRings = 58;
  const hSteps = 104;
  for (let r = 0; r < hRings; r++) {
    const y = -0.86 + (r / (hRings - 1)) * 1.56;
    const strip = [];
    for (let j = 0; j <= hSteps; j++) {
      const th = -Math.PI + (j / hSteps) * Math.PI * 2;
      const { p, n } = evalBustWithNormal(y, th, false);
      const rim = clamp(1.0 - Math.abs(n[2]), 0.16, 1.0);
      strip.push(p[0], p[1], p[2], 0.06 * rim, 0.70 + 0.28 * rim, 1.0, r * 0.18 + j * 0.03);
      if (j % 2 === 0) {
        pushV(p, n, [0.12, 0.86, 1.0], 2.0 + 1.15 * rim, r * 0.12, 0.0);
      }
    }
    strips.push(new Float32Array(strip));
  }

  const vMeridians = 28;
  const vSteps = 76;
  for (let m = 0; m < vMeridians; m++) {
    const th = -Math.PI + (m / vMeridians) * Math.PI * 2;
    const strip = [];
    for (let j = 0; j < vSteps; j++) {
      const y = -0.86 + (j / (vSteps - 1)) * 1.56;
      const { p, n } = evalBustWithNormal(y, th, false);
      const rim = clamp(1.0 - Math.abs(n[2]), 0.12, 0.92);
      strip.push(p[0], p[1], p[2], 0.05, 0.65 * rim + 0.16, 0.96, m * 0.2 + j * 0.04);
    }
    strips.push(new Float32Array(strip));
  }

  const brainCount = 4200;
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < brainCount; i++) {
    const u = (i + 0.5) / brainCount;
    const phi = Math.acos(1 - 2 * u);
    const theta = i * golden;
    const side = (i % 2 === 0 ? 1 : -1);
    const fold = 0.015 * Math.sin(theta * 6.0) * Math.cos(phi * 5.0);
    const rad = (0.155 + fold) * Math.pow(((i * 73) % 100) / 100, 0.28);
    const bx = side * 0.046 + rad * Math.sin(phi) * Math.cos(theta) * 0.88;
    const by = 0.42 + rad * Math.cos(phi) * 0.78;
    const bz = -0.02 + rad * Math.sin(phi) * Math.sin(theta) * 1.15;
    const heat = 0.55 + 0.45 * Math.sin(i * 0.17);
    pushV([bx, by, bz], [0, 0, 1], [1.0, 0.48 + 0.38 * heat, 0.08], 2.9, i * 0.09, 1.0);
  }

  for (let s = 0; s < 16; s++) {
    const strip = [];
    const ang = ((s / 16) - 0.5) * 1.85;
    for (let k = 0; k < 46; k++) {
      const t = k / 45;
      const y = 0.30 - t * 1.16;
      const spread = smoothstep(0.45, 1.0, t) * 0.34;
      const sx = Math.sin(ang) * (0.025 + spread) + 0.018 * Math.sin(t * 14 + s);
      const sz = -0.01 + 0.05 * Math.cos(t * 3 + s * 0.4);
      strip.push(sx, y, sz, 1.0, 0.72, 0.18, s * 0.4 + t * 3.0);
      pushV([sx, y, sz], [0, 0, 1], [1.0, 0.75, 0.22], 2.5, s * 0.4 + t * 3.0, 1.0);
    }
    strips.push(new Float32Array(strip));
  }

  return { particles: new Float32Array(data), strips };
}

function buildCoreGeometry() {
  const data = [];
  const strips = [];
  const count = 16000;
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < count; i++) {
    const u = (i + 0.5) / count;
    const phi = Math.acos(1 - 2 * u);
    const theta = i * golden;
    const r = 0.64 + 0.06 * Math.sin(theta * 5 + phi * 4);
    const p = [
      r * Math.sin(phi) * Math.cos(theta),
      r * Math.cos(phi),
      r * Math.sin(phi) * Math.sin(theta),
    ];
    const isGold = i % 11 === 0;
    const col = isGold ? [0.98, 0.78, 0.28] : [0.24, 0.82, 1.0];
    data.push(p[0], p[1], p[2], p[0], p[1], p[2], col[0], col[1], col[2], isGold ? 2.8 : 2.3, i * 0.04, 0.0);
  }
  for (let g = 0; g < 3; g++) {
    const strip = [];
    const tilt = g === 0 ? 0.38 : g === 1 ? -0.52 : 0.82;
    const rad = g === 0 ? 0.88 : g === 1 ? 0.96 : 1.04;
    for (let j = 0; j <= 128; j++) {
      const a = (j / 128) * Math.PI * 2;
      const x = Math.cos(a) * rad;
      const y = Math.sin(a) * rad * Math.sin(tilt);
      const z = Math.sin(a) * rad * Math.cos(tilt);
      strip.push(x, y, z, g === 0 ? 0.25 : 0.96, g === 0 ? 0.86 : 0.72, g === 0 ? 1.0 : 0.24, j * 0.05);
    }
    strips.push(new Float32Array(strip));
  }
  return { particles: new Float32Array(data), strips };
}

export class HologramEngine {
  constructor(canvas, waveCanvas) {
    this.canvas = canvas;
    this.waveCanvas = waveCanvas;
    this.gl = canvas.getContext('webgl2', { alpha: true, antialias: true, powerPreference: 'high-performance' });
    this.waveCtx = waveCanvas ? waveCanvas.getContext('2d') : null;
    this.persona = 'mira';
    this.state = 'idle';
    this.audioEnergy = 0;
    this.targetAudioEnergy = 0;
    this.pointerX = 0;
    this.pointerY = 0;
    this.smoothYaw = 0;
    this.smoothPitch = 0;
    this.startTime = performance.now();
    this.rafId = 0;
    this.models = {};
    this.stageMode = 'holo';
    this.spectrum = new Float32Array(128);
    this.assemblyStart = performance.now();
    this.cadYaw = -0.45;
    this.cadPitch = 0.25;
    this.cadZoom = 1;
    this.motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');

    // Configurable HD Hologram Visual Settings
    this.settings = {
      quality: 'ultra',   // standard | hd | ultra
      theme: 'auto',      // auto | royal_orchid | rose_nebula | cyber_cyan | solar_gold | emerald_matrix
      glow: 1.25,         // 0.5 .. 2.2
      speed: 1.0,         // 0.2 .. 2.2
      parallax: 1.0,      // 0.0 .. 2.0
      autoRotate: true,
    };

    if (this.gl) this._initWebGL();
    this._bindEvents();
    this.resize();
    this.start();
  }

  updateSettings(patch = {}) {
    Object.assign(this.settings, patch);
  }

  _bindEvents() {
    this._onMove = (e) => {
      const w = window.innerWidth || 1;
      const h = window.innerHeight || 1;
      this.pointerX = ((e.clientX / w) - 0.5) * 2.0;
      this.pointerY = ((e.clientY / h) - 0.5) * 2.0;
    };
    this._onResize = () => this.resize();
    this._onCtxLost = (e) => {
      e.preventDefault();
      if (this.rafId) {
        cancelAnimationFrame(this.rafId);
        this.rafId = 0;
      }
      this._glLost = true;
    };
    this._onCtxRestored = () => {
      this._glLost = false;
      this.gl = this.canvas.getContext('webgl2', { alpha: true, antialias: true, premultipliedAlpha: true });
      if (this.gl) this._initWebGL();
      this.resize();
      this.start();
    };
    this._onVisibility = () => {
      if (typeof document !== 'undefined' && document.hidden) {
        if (this.rafId) {
          cancelAnimationFrame(this.rafId);
          this.rafId = 0;
        }
      } else {
        this.start();
      }
    };
    window.addEventListener('pointermove', this._onMove, { passive: true });
    window.addEventListener('resize', this._onResize, { passive: true });
    this.canvas.addEventListener?.('webglcontextlost', this._onCtxLost, false);
    this.canvas.addEventListener?.('webglcontextrestored', this._onCtxRestored, false);
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', this._onVisibility);
  }

  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = this.canvas.clientWidth || window.innerWidth;
    const h = this.canvas.clientHeight || window.innerHeight;
    this.canvas.width = Math.max(1, Math.floor(w * dpr));
    this.canvas.height = Math.max(1, Math.floor(h * dpr));
    if (this.gl) this.gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    if (this.waveCanvas) {
      this.waveCanvas.width = Math.max(1, Math.floor(w * dpr));
      this.waveCanvas.height = Math.max(1, Math.floor(h * dpr));
    }
  }

  _compileShader(type, src) {
    const gl = this.gl;
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      console.error('Shader compile error:', gl.getShaderInfoLog(sh));
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  _createProgram(vSrc, fSrc) {
    const gl = this.gl;
    const vs = this._compileShader(gl.VERTEX_SHADER, vSrc);
    const fs = this._compileShader(gl.FRAGMENT_SHADER, fSrc);
    if (!vs || !fs) return null;
    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs); gl.deleteShader(fs);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      const error = gl.getProgramInfoLog(prog);
      gl.deleteProgram(prog);
      throw new Error(`Hologram shader link failed: ${error}`);
    }
    return prog;
  }

  _initWebGL() {
    const gl = this.gl;

    const ptVert = `#version 300 es
      precision highp float;
      layout(location = 0) in vec3 aPos;
      layout(location = 1) in vec3 aNorm;
      layout(location = 2) in vec3 aCol;
      layout(location = 3) in vec3 aMeta;
      uniform float uTime;
      uniform float uAspect;
      uniform float uYaw;
      uniform float uPitch;
      uniform float uEnergy;
      uniform float uMode;
      uniform float uAlert;
      uniform float uGlow;
      uniform float uThemeMix;
      uniform vec3 uThemeCol;
      uniform float uPixelRatio;
      uniform float uAssembly;
      out vec3 vCol;
      out float vAlpha;

      void main() {
        vec3 p = aPos;
        vec3 n = aNorm;
        float emerge = 1.0 - smoothstep(0.0, 1.0, uAssembly);
        float assemblySpin = emerge * (2.4 + sin(aMeta.y) * 0.22);
        p.xz = mat2(cos(assemblySpin), -sin(assemblySpin), sin(assemblySpin), cos(assemblySpin)) * p.xz;
        p.xz *= 1.0 + emerge * (aMeta.z > 1.5 ? 0.75 : 0.18);
        p.y = mix(-0.84, p.y, smoothstep(0.0, 0.80, uAssembly));

        float breathe = sin(uTime * 1.45) * 0.012;
        if (p.y < -0.35) p.y += breathe * (-p.y - 0.35);

        if (uMode < 0.5) {
          if (aMeta.z > 0.5 && aMeta.z < 1.5) {
            float wave = sin(uTime * 1.9 + aMeta.y) * 0.024 * clamp(-p.y + 0.55, 0.0, 1.5);
            p.x += wave + sign(p.x) * uEnergy * 0.032;
            p.z += cos(uTime * 1.4 + aMeta.y) * 0.020;
          } else if (aMeta.z > 1.5) {
            p.y += mod(uTime * 0.08 + aMeta.y, 0.35) - 0.17;
          }
          float lipZone = exp(-pow((p.y + 0.055) / 0.15, 2.0));
          p.z += lipZone * uEnergy * 0.042 * sin(uTime * 18.0 + aMeta.y);
        } else if (uMode < 1.5) {
          if (aMeta.z > 1.5 && aMeta.z < 2.5) {
            float drift = fract(uTime * 0.035 + aMeta.y * 0.13);
            p.x += sign(p.x) * drift * 0.12;
            p.y += drift * 0.18;
          }
          if (aMeta.z > 0.5) {
            float pulse = 1.0 + uEnergy * 0.09 + 0.03 * sin(uTime * 4.5 + aMeta.y);
            p.x *= mix(1.0, pulse, 0.45);
          }
        } else {
          float w = sin(p.y * 4.5 + uTime * 2.2) * cos(p.x * 4.5 - uTime * 1.7);
          p += n * (0.04 * w + uEnergy * 0.11 * sin(uTime * 10.0 + aMeta.y));
        }

        float cy = cos(uYaw), sy = sin(uYaw);
        float cp = cos(uPitch), sp = sin(uPitch);
        vec3 r1 = vec3(p.x * cy - p.z * sy, p.y, p.x * sy + p.z * cy);
        vec3 r2 = vec3(r1.x, r1.y * cp - r1.z * sp, r1.y * sp + r1.z * cp);
        vec3 nr1 = vec3(n.x * cy - n.z * sy, n.y, n.x * sy + n.z * cy);
        vec3 nr2 = vec3(nr1.x, nr1.y * cp - nr1.z * sp, nr1.y * sp + nr1.z * cp);

        float depth = 2.65 - r2.z;
        float scale = 1.95 / max(0.8, depth);
        gl_Position = vec4((r2.x * scale) / uAspect, r2.y * scale + 0.05, r2.z * 0.25, 1.0);

        float fresnel = pow(clamp(1.0 - abs(nr2.z), 0.0, 1.0), 1.42);
        float bottomFade = uMode < 1.5 ? smoothstep(-0.90, -0.54, aPos.y) : 1.0;
        float glint = 0.72 + 0.28 * sin(uTime * 2.8 + aMeta.y);
        vec3 baseCol = mix(aCol, uThemeCol, uThemeMix);
        vec3 alertCol = vec3(1.0, 0.75, 0.24);
        float assemblyEdge = exp(-abs(aPos.y - (uAssembly * 1.85 - 0.91)) * 38.0) * emerge;
        vCol = mix(baseCol, alertCol, uAlert * 0.55) * (0.85 + 0.48 * fresnel + uEnergy * 0.48) * glint * uGlow + vec3(0.25, 0.9, 1.0) * assemblyEdge * 2.0;
        float reveal = 1.0 - smoothstep(uAssembly * 1.85 - 0.96, uAssembly * 1.85 - 0.86, aPos.y + sin(aMeta.y * 17.0) * 0.025);
        vAlpha = clamp((0.18 + 0.66 * fresnel + (aMeta.z > 2.5 ? 0.55 : aMeta.z > 0.5 ? 0.25 : 0.0) + uEnergy * 0.25) * bottomFade, 0.0, 0.82) * reveal;

        gl_PointSize = clamp(aMeta.x * uPixelRatio * (1.28 / max(1.0, depth * 0.55)) * (1.0 + uEnergy * 0.28), 1.2, 11.0);
      }
    `;

    const ptFrag = `#version 300 es
      precision highp float;
      in vec3 vCol;
      in float vAlpha;
      out vec4 outColor;
      void main() {
        vec2 c = gl_PointCoord - vec2(0.5);
        float d = length(c) * 2.0;
        if (d > 1.0) discard;
        float glow = exp(-d * d * 3.1);
        outColor = vec4(vCol, vAlpha * glow);
      }
    `;

    const lineVert = `#version 300 es
      precision highp float;
      layout(location = 0) in vec3 aPos;
      layout(location = 1) in vec3 aCol;
      layout(location = 2) in float aPhase;
      uniform float uTime;
      uniform float uAspect;
      uniform float uYaw;
      uniform float uPitch;
      uniform float uEnergy;
      uniform float uMode;
      uniform float uGlow;
      uniform float uThemeMix;
      uniform vec3 uThemeCol;
      uniform float uAssembly;
      uniform float uZoom;
      out vec3 vCol;
      out float vAlpha;
      void main() {
        vec3 p = aPos;
        float emerge = uMode > 2.5 ? 0.0 : 1.0 - smoothstep(0.0, 1.0, uAssembly);
        float assemblySpin = emerge * 2.4;
        p.xz = mat2(cos(assemblySpin), -sin(assemblySpin), sin(assemblySpin), cos(assemblySpin)) * p.xz;
        p.y = mix(-0.84, p.y, 1.0 - emerge);
        if (uMode < 0.5) {
          float wave = sin(uTime * 1.9 + aPhase) * 0.024 * clamp(-p.y + 0.55, 0.0, 1.5);
          p.x += wave + sign(p.x) * uEnergy * 0.032;
          p.z += cos(uTime * 1.4 + aPhase) * 0.020;
        }
        float cy = cos(uYaw), sy = sin(uYaw);
        float cp = cos(uPitch), sp = sin(uPitch);
        vec3 r1 = vec3(p.x * cy - p.z * sy, p.y, p.x * sy + p.z * cy);
        vec3 r2 = vec3(r1.x, r1.y * cp - r1.z * sp, r1.y * sp + r1.z * cp);
        float scale = 1.95 * uZoom / max(0.8, 2.65 - r2.z);
        gl_Position = vec4((r2.x * scale) / uAspect, r2.y * scale + 0.05, r2.z * 0.25, 1.0);
        float scan = 0.62 + 0.38 * sin(uTime * 2.4 + aPhase);
        float bottomFade = uMode < 1.5 ? smoothstep(-0.90, -0.52, aPos.y) : 1.0;
        vCol = mix(aCol, uThemeCol, uThemeMix) * (0.9 + uEnergy * 0.45) * uGlow;
        float reveal = uMode > 2.5 ? 1.0 : 1.0 - smoothstep(uAssembly * 1.85 - 0.96, uAssembly * 1.85 - 0.86, aPos.y);
        vAlpha = (0.58 * scan + uEnergy * 0.22) * bottomFade * reveal;
      }
    `;

    const lineFrag = `#version 300 es
      precision highp float;
      in vec3 vCol;
      in float vAlpha;
      out vec4 outColor;
      void main() {
        outColor = vec4(vCol, clamp(vAlpha, 0.0, 0.90));
      }
    `;

    this.ptProg = this._createProgram(ptVert, ptFrag);
    this.lineProg = this._createProgram(lineVert, lineFrag);
    this.reactorProg = this._createProgram(REACTOR_VERTEX, REACTOR_FRAGMENT);
    this.reactorVao = gl.createVertexArray();
    this.reactorLocs = Object.fromEntries(['uResolution', 'uTime', 'uEnergy', 'uBands'].map((name) => [name, gl.getUniformLocation(this.reactorProg, name)]));

    this.ptLocs = {
      time: gl.getUniformLocation(this.ptProg, 'uTime'),
      aspect: gl.getUniformLocation(this.ptProg, 'uAspect'),
      yaw: gl.getUniformLocation(this.ptProg, 'uYaw'),
      pitch: gl.getUniformLocation(this.ptProg, 'uPitch'),
      energy: gl.getUniformLocation(this.ptProg, 'uEnergy'),
      mode: gl.getUniformLocation(this.ptProg, 'uMode'),
      alert: gl.getUniformLocation(this.ptProg, 'uAlert'),
      glow: gl.getUniformLocation(this.ptProg, 'uGlow'),
      themeMix: gl.getUniformLocation(this.ptProg, 'uThemeMix'),
      themeCol: gl.getUniformLocation(this.ptProg, 'uThemeCol'),
      dpr: gl.getUniformLocation(this.ptProg, 'uPixelRatio'),
      assembly: gl.getUniformLocation(this.ptProg, 'uAssembly'),
    };
    this.lineLocs = {
      time: gl.getUniformLocation(this.lineProg, 'uTime'),
      aspect: gl.getUniformLocation(this.lineProg, 'uAspect'),
      yaw: gl.getUniformLocation(this.lineProg, 'uYaw'),
      pitch: gl.getUniformLocation(this.lineProg, 'uPitch'),
      energy: gl.getUniformLocation(this.lineProg, 'uEnergy'),
      mode: gl.getUniformLocation(this.lineProg, 'uMode'),
      glow: gl.getUniformLocation(this.lineProg, 'uGlow'),
      themeMix: gl.getUniformLocation(this.lineProg, 'uThemeMix'),
      themeCol: gl.getUniformLocation(this.lineProg, 'uThemeCol'),
      assembly: gl.getUniformLocation(this.lineProg, 'uAssembly'),
      zoom: gl.getUniformLocation(this.lineProg, 'uZoom'),
    };

    this.models.mira = this._uploadModel(buildThermalGeometry(true, evalBustWithNormal));
    this.models.apex = this._uploadModel(buildThermalGeometry(false, evalBustWithNormal));
    this.models.core = this._uploadModel(buildCoreGeometry());
    this.setCadGeometry(proceduralCad('reactor'));
  }

  _uploadModel({ particles, strips }) {
    const gl = this.gl;
    const ptVao = gl.createVertexArray();
    gl.bindVertexArray(ptVao);
    const ptVbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, ptVbo);
    gl.bufferData(gl.ARRAY_BUFFER, particles, gl.STATIC_DRAW);
    const stride = 12 * 4;
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, stride, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, stride, 12);
    gl.enableVertexAttribArray(2);
    gl.vertexAttribPointer(2, 3, gl.FLOAT, false, stride, 24);
    gl.enableVertexAttribArray(3);
    gl.vertexAttribPointer(3, 3, gl.FLOAT, false, stride, 36);

    const lineBuffers = strips.map((arr) => {
      const vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      const vbo = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, arr, gl.STATIC_DRAW);
      const lStride = 7 * 4;
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, lStride, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 3, gl.FLOAT, false, lStride, 12);
      gl.enableVertexAttribArray(2);
      gl.vertexAttribPointer(2, 1, gl.FLOAT, false, lStride, 24);
      return { vao, vbo, count: arr.length / 7 };
    });

    gl.bindVertexArray(null);
    return { ptVao, ptVbo, ptCount: particles.length / 12, lineBuffers };
  }

  setPersona(p) {
    if (p === 'mira' || p === 'apex' || p === 'core') {
      this.persona = p;
      this.assemblyStart = performance.now();
    }
  }

  setState(s) {
    this.state = s || 'idle';
  }

  reassemble() { this.assemblyStart = performance.now(); }

  setAudioEnergy(val) {
    this.targetAudioEnergy = clamp(Number(val) || 0, 0, 1);
  }

  setAudioSpectrum(bins) {
    if (!bins) return;
    for (let i = 0; i < this.spectrum.length; i++) this.spectrum[i] += ((bins[i] || 0) / 255 - this.spectrum[i]) * 0.35;
  }

  setStageMode(mode) {
    if (mode !== this.stageMode) this.assemblyStart = performance.now();
    this.stageMode = ['cad', 'reactor'].includes(mode) ? mode : 'holo';
  }

  resetCadView() { this.cadYaw = -0.45; this.cadPitch = 0.25; this.cadZoom = 1; }
  orbitCad(x, y) { this.cadYaw += x; this.cadPitch = clamp(this.cadPitch + y, -1.5, 1.5); }
  zoomCad(scale) { this.cadZoom = clamp(this.cadZoom * scale, 0.3, 2.7); }

  setCadGeometry(edges) {
    if (!(edges instanceof Float32Array) || edges.length % 6 || edges.length > 1800000 || !edges.every(Number.isFinite)) throw new Error('Invalid or oversized wireframe geometry');
    if (!this.gl) return;
    const gl = this.gl;
    if (this.models.cad) {
      const old = this.models.cad;
      gl.deleteVertexArray(old.ptVao); gl.deleteBuffer(old.ptVbo);
      old.lineBuffers.forEach((b) => { gl.deleteVertexArray(b.vao); gl.deleteBuffer(b.vbo); });
    }
    const data = new Float32Array(edges.length / 3 * 7);
    for (let i = 0; i < edges.length / 3; i++) data.set([edges[i * 3], edges[i * 3 + 1], edges[i * 3 + 2], 0.14, 0.85, 1, i * 0.01], i * 7);
    this.models.cad = this._uploadModel({ particles: new Float32Array(), strips: [data] });
    this.resetCadView();
  }

  _drawSilkWaves(t) {
    if (!this.waveCtx || !this.waveCanvas) return;
    const ctx = this.waveCtx;
    const w = this.waveCanvas.width;
    const h = this.waveCanvas.height;
    ctx.clearRect(0, 0, w, h);

    const th = HOLO_THEMES[this.settings.theme] || null;
    const gx = w * 0.5;
    const gy = h * 0.44;
    const gr = ctx.createRadialGradient(gx, gy, w * 0.02, gx, gy, w * 0.48);
    if (th) {
      gr.addColorStop(0, th.aura);
      gr.addColorStop(1, 'rgba(4, 8, 18, 0)');
    } else if (this.persona === 'mira') {
      gr.addColorStop(0, 'rgba(0, 165, 204, 0.12)');
      gr.addColorStop(0.45, 'rgba(244, 167, 60, 0.035)');
      gr.addColorStop(1, 'rgba(4, 8, 18, 0)');
    } else if (this.persona === 'apex') {
      gr.addColorStop(0, 'rgba(0, 229, 255, 0.18)');
      gr.addColorStop(0.45, 'rgba(245, 158, 11, 0.06)');
      gr.addColorStop(1, 'rgba(4, 8, 18, 0)');
    } else {
      gr.addColorStop(0, 'rgba(56, 189, 248, 0.18)');
      gr.addColorStop(1, 'rgba(4, 8, 18, 0)');
    }
    ctx.fillStyle = gr;
    ctx.fillRect(0, 0, w, h);

    const lines = 16;
    for (let i = 0; i < lines; i++) {
      ctx.beginPath();
      const baseY = h * (0.42 + (i - lines / 2) * 0.026);
      const amp = h * (0.04 + 0.024 * Math.sin(i * 0.9 + t * 0.35) + this.audioEnergy * 0.035);
      const isWarm = i % 3 === 0;
      ctx.strokeStyle = isWarm ? 'rgba(250, 190, 70, 0.10)' : 'rgba(56, 210, 248, 0.14)';
      ctx.lineWidth = Math.max(1, (w / 1400) * 1.15);
      ctx.moveTo(0, baseY + Math.sin(t * 0.4 + i) * amp);
      ctx.bezierCurveTo(w * 0.32, baseY - amp * 3, w * 0.62, baseY + amp * 3, w, baseY + Math.cos(t * 0.4 + i) * amp);
      ctx.stroke();
    }
  }

  _frame = (now) => {
    if (typeof document !== 'undefined' && document.hidden) {
      this.rafId = 0;
      return;
    }
    const reducedMotion = this.motionQuery.matches;
    const t = reducedMotion ? 0 : ((now - this.startTime) * 0.001) * (this.settings.speed || 1.0);
    this.audioEnergy += (this.targetAudioEnergy - this.audioEnergy) * 0.18;

    const autoSweep = this.settings.autoRotate ? Math.sin(t * 0.42) * 0.14 : 0;
    const pFactor = reducedMotion ? 0 : this.settings.parallax ?? 1.0;
    const tgtYaw = this.pointerX * 0.24 * pFactor + autoSweep;
    const tgtPitch = this.pointerY * 0.10 * pFactor;
    this.smoothYaw += (tgtYaw - this.smoothYaw) * 0.07;
    this.smoothPitch += (tgtPitch - this.smoothPitch) * 0.07;

    const assembly = reducedMotion ? 1 : clamp((now - this.assemblyStart) / 2600, 0, 1);
    this._drawSilkWaves(t);
    if (this.stageMode === 'holo') drawProjectionBase(this, t, assembly);
    if (this.stageMode === 'reactor') drawReactor(this, t);
    if (this.stageMode === 'cad') drawBlueprint(this);
    const label = document.getElementById('assembly-label');
    if (label) label.textContent = this.stageMode === 'holo' ? assembly < 1 ? `ASSEMBLING... ${Math.floor(assembly * 100)}%` : 'ASSEMBLY COMPLETE / LINK STABLE' : this.stageMode === 'cad' ? 'SPATIAL INSPECTOR / LOCAL' : 'REACTOR ONLINE / FFT LINK';

    if (this.gl && this.ptProg) {
      const gl = this.gl;
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
      gl.disable(gl.DEPTH_TEST);

      if (this.stageMode === 'reactor') {
        gl.useProgram(this.reactorProg);
        gl.uniform2f(this.reactorLocs.uResolution, this.canvas.width, this.canvas.height);
        gl.uniform1f(this.reactorLocs.uTime, t);
        gl.uniform1f(this.reactorLocs.uEnergy, this.audioEnergy);
        let bass = 0, mid = 0;
        for (let i = 1; i < 12; i++) bass += this.spectrum[i] / 11;
        for (let i = 12; i < 48; i++) mid += this.spectrum[i] / 36;
        gl.uniform2f(this.reactorLocs.uBands, bass, mid);
        gl.bindVertexArray(this.reactorVao); gl.drawArrays(gl.TRIANGLES, 0, 3);
        gl.bindVertexArray(null);
        this.rafId = requestAnimationFrame(this._frame); return;
      }
      const isCad = this.stageMode === 'cad';
      const mod = isCad ? this.models.cad : this.models[this.persona] || this.models.mira;
      const modeNum = isCad ? 3 : this.persona === 'core' ? 2.0 : 1.0;
      const alertVal = this.state === 'waiting_approval' ? 1.0 : this.state === 'thinking' || this.state === 'executing' ? 0.35 : 0.0;
      const aspect = this.canvas.width / Math.max(1, this.canvas.height);
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const thObj = HOLO_THEMES[this.settings.theme] || null;
      const themeMix = thObj ? 0.58 : 0.0;
      const themeCol = thObj ? thObj.a : [1.0, 1.0, 1.0];
      const glow = this.settings.glow || 1.25;

      gl.useProgram(this.lineProg);
      gl.uniform1f(this.lineLocs.time, t);
      gl.uniform1f(this.lineLocs.aspect, aspect);
      gl.uniform1f(this.lineLocs.yaw, isCad ? this.cadYaw : this.smoothYaw);
      gl.uniform1f(this.lineLocs.pitch, isCad ? this.cadPitch : this.smoothPitch);
      gl.uniform1f(this.lineLocs.zoom, isCad ? this.cadZoom : 1);
      gl.uniform1f(this.lineLocs.assembly, assembly);
      gl.uniform1f(this.lineLocs.energy, this.audioEnergy);
      gl.uniform1f(this.lineLocs.mode, modeNum);
      gl.uniform1f(this.lineLocs.glow, glow);
      gl.uniform1f(this.lineLocs.themeMix, themeMix);
      gl.uniform3fv(this.lineLocs.themeCol, themeCol);
      const stripLimit = mod.lineBuffers.length;
      for (let i = 0; i < stripLimit; i++) {
        const lb = mod.lineBuffers[i];
        gl.bindVertexArray(lb.vao);
        if (isCad || i % (this.settings.quality === 'standard' ? 2 : 1) === 0) gl.drawArrays(isCad ? gl.LINES : gl.LINE_STRIP, 0, lb.count);
      }

      if (isCad) { gl.bindVertexArray(null); this.rafId = requestAnimationFrame(this._frame); return; }
      gl.useProgram(this.ptProg);
      gl.uniform1f(this.ptLocs.time, t);
      gl.uniform1f(this.ptLocs.aspect, aspect);
      gl.uniform1f(this.ptLocs.yaw, this.smoothYaw);
      gl.uniform1f(this.ptLocs.pitch, this.smoothPitch);
      gl.uniform1f(this.ptLocs.energy, this.audioEnergy);
      gl.uniform1f(this.ptLocs.mode, modeNum);
      gl.uniform1f(this.ptLocs.alert, alertVal);
      gl.uniform1f(this.ptLocs.glow, glow);
      gl.uniform1f(this.ptLocs.themeMix, themeMix);
      gl.uniform3fv(this.ptLocs.themeCol, themeCol);
      gl.uniform1f(this.ptLocs.dpr, dpr);
      gl.uniform1f(this.ptLocs.assembly, assembly);
      gl.bindVertexArray(mod.ptVao);
      gl.drawArrays(gl.POINTS, 0, mod.ptCount);
      gl.bindVertexArray(null);
    }

    this.rafId = requestAnimationFrame(this._frame);
  };

  start() {
    if (!this.rafId) this.rafId = requestAnimationFrame(this._frame);
  }

  destroy() {
    if (this.rafId) cancelAnimationFrame(this.rafId);
    window.removeEventListener('pointermove', this._onMove);
    window.removeEventListener('resize', this._onResize);
    this.canvas.removeEventListener?.('webglcontextlost', this._onCtxLost, false);
    this.canvas.removeEventListener?.('webglcontextrestored', this._onCtxRestored, false);
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', this._onVisibility);
    if (this.gl) {
      for (const model of Object.values(this.models)) {
        this.gl.deleteVertexArray(model.ptVao); this.gl.deleteBuffer(model.ptVbo);
        model.lineBuffers.forEach((b) => { this.gl.deleteVertexArray(b.vao); this.gl.deleteBuffer(b.vbo); });
      }
      this.gl.deleteProgram(this.ptProg); this.gl.deleteProgram(this.lineProg);
      this.gl.deleteProgram(this.reactorProg); this.gl.deleteVertexArray(this.reactorVao);
    }
  }
}
