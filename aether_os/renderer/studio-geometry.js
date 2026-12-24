export function buildThermalGeometry(isFemale, evaluate) {
  const particles = [], strips = [];
  const push = (p, n, col, size, phase, group) => particles.push(...p, ...n, ...col, size, phase, group);
  for (let r = 0; r < 108; r++) {
    const y = -0.88 + r / 107 * 1.60, strip = [];
    for (let j = 0; j <= 160; j++) {
      const theta = j / 160 * Math.PI * 2;
      const { p, n } = evaluate(y, theta, isFemale);
      const rim = 1 - Math.abs(n[2]);
      const warm = Math.exp(-Math.pow(p[0] / 0.13, 2)) * (Math.exp(-Math.pow((y - 0.10) / 0.21, 2)) + Math.exp(-Math.pow((y + 0.53) / 0.17, 2))) * Math.max(0, Math.cos(theta));
      strip.push(...p, 0.04 + warm * 0.88, 0.58 + rim * 0.3, 0.95 - warm * 0.73, r * 0.13 + j * 0.017);
      if (j % 6 === 0) push(p, n, [0.08, 0.84, 1], 1.4 + rim * 1.4, r + j * 0.1, 0);
    }
    strips.push(new Float32Array(strip));
  }
  // Surface-following eyelids, brows, nasal bridge, lips and collarbones.
  const surfaceCurve = (sample, color) => {
    const strip = [];
    for (let j = 0; j < 65; j++) {
      const [x, y] = sample(j / 64);
      const theta = Math.asin(Math.max(-0.95, Math.min(0.95, x / (isFemale ? 0.295 : 0.325))));
      const { p } = evaluate(y, theta, isFemale);
      strip.push(p[0], y, p[2] + 0.018, ...color, j * 0.04);
    }
    strips.push(new Float32Array(strip));
  };
  for (const side of [-1, 1]) {
    surfaceCurve((t) => [side * (0.055 + t * 0.105), 0.20 + Math.sin(t * Math.PI) * 0.025], [0.35, 0.95, 1]);
    surfaceCurve((t) => [side * (0.055 + t * 0.105), 0.20 - Math.sin(t * Math.PI) * 0.012], [0.14, 0.65, 0.85]);
    surfaceCurve((t) => [side * (0.048 + t * 0.135), 0.26 + Math.sin(t * Math.PI) * 0.025], [0.22, 0.85, 1]);
    surfaceCurve((t) => [side * t * 0.35, -0.45 + Math.sin(t * Math.PI) * 0.032], [1, 0.7, 0.22]);
    const ear = [];
    for (let j = 0; j <= 48; j++) {
      const a = j / 48 * Math.PI * 2;
      ear.push(side * ((isFemale ? 0.29 : 0.32) + Math.cos(a) * 0.028), 0.10 + Math.sin(a) * 0.075, 0.015, 0.18, 0.85, 1, a);
    }
    strips.push(new Float32Array(ear));
  }
  surfaceCurve((t) => [Math.sin(t * Math.PI) * 0.008, 0.22 - t * 0.19], [1, 0.72, 0.36]);
  surfaceCurve((t) => [-0.06 + t * 0.12, -0.04 + Math.cos(t * Math.PI * 2) * 0.008], [0.4, 0.9, 1]);
  surfaceCurve((t) => [-0.055 + t * 0.11, -0.066 - Math.sin(t * Math.PI) * 0.009], [0.3, 0.7, 0.85]);
  for (let i = 0; i < 2000; i++) {
    const a = i * 2.399963, radius = Math.sqrt(((i * 73) % 997) / 997), face = i % 2 === 0;
    const p = [Math.cos(a) * radius * (face ? 0.125 : 0.18), (face ? 0.10 : -0.53) + Math.sin(a) * radius * (face ? 0.20 : 0.14), 0.10 + ((i * 19) % 97) / 97 * 0.10];
    push(p, [0, 0, 1], [1, 0.42 + radius * 0.25, 0.065], 5.5 - radius * 3, a, 3);
  }
  for (let s = 0; s < 12; s++) {
    const strip = [], side = s % 2 ? 1 : -1;
    for (let j = 0; j < 65; j++) {
      const t = j / 64, y = -0.66 + t * 0.67;
      const x = side * (0.02 + Math.pow(1 - t, 1.7) * (0.05 + (s % 6) * 0.045) + Math.sin(t * 11 + s) * 0.009 + Math.pow(t, 1.6) * (s % 3) * 0.03);
      strip.push(x, y, 0.20 + Math.sin(t * Math.PI) * 0.025, 1, 0.62, 0.12, t * 8 + s);
    }
    strips.push(new Float32Array(strip));
  }
  for (let i = 0; i < 1600; i++) {
    const a = i * 2.39996, radius = 0.4 + ((i * 31) % 109) / 109 * 0.55;
    push([Math.cos(a) * radius, -0.85 + ((i * 53) % 173) / 173 * 1.7, Math.sin(a) * radius * 0.4 - 0.15], [Math.cos(a), 0, Math.sin(a)], [0.12, 0.78, 1], 1.25, a, 2);
  }
  return { particles: new Float32Array(particles), strips };
}

export function drawReactor(engine, t) {
  const { waveCtx: ctx, waveCanvas: canvas, spectrum } = engine;
  if (!ctx) return;
  const w = canvas.width, h = canvas.height, r = Math.min(w, h) * 0.235;
  ctx.save(); ctx.translate(w * 0.5, h * 0.45);
  ctx.shadowColor = '#20dfff'; ctx.shadowBlur = 10;
  for (let i = 0; i < 7; i++) {
    ctx.beginPath();
    ctx.strokeStyle = i % 3 === 0 ? 'rgba(255,183,66,.7)' : `rgba(42,220,255,${0.17 + i * 0.06})`;
    ctx.lineWidth = i === 3 ? 2 : 1;
    const offset = i % 2 ? t * 0.16 : -t * 0.10;
    ctx.arc(0, 0, r * (0.65 + i * 0.11), offset, offset + Math.PI * (i % 2 ? 1.8 : 2)); ctx.stroke();
  }
  for (let i = 0; i < 120; i++) {
    const a = i / 120 * Math.PI * 2;
    ctx.beginPath(); ctx.strokeStyle = i % 5 ? 'rgba(48,220,255,.35)' : '#77edff';
    ctx.moveTo(Math.cos(a) * r * 1.43, Math.sin(a) * r * 1.43);
    ctx.lineTo(Math.cos(a) * r * (i % 5 ? 1.45 : 1.49), Math.sin(a) * r * (i % 5 ? 1.45 : 1.49)); ctx.stroke();
  }
  for (const side of [-1, 1]) for (let i = 0; i < 48; i++) {
    const a = -Math.PI / 2 + side * i / 47 * Math.PI;
    const length = r * (0.035 + spectrum[i + 1] * 0.42);
    ctx.beginPath(); ctx.lineWidth = Math.max(1.5, w / 700);
    ctx.strokeStyle = i < 13 ? '#ffbe58' : '#33e7ff';
    ctx.moveTo(Math.cos(a) * r * 0.55, Math.sin(a) * r * 0.55);
    ctx.lineTo(Math.cos(a) * (r * 0.55 + length), Math.sin(a) * (r * 0.55 + length)); ctx.stroke();
  }
  ctx.shadowBlur = 0; ctx.fillStyle = '#aaf5ff'; ctx.textAlign = 'center';
  ctx.font = `${Math.round(h * 0.017)}px Consolas, monospace`;
  const label = engine.state === 'speaking' ? 'SPEAKING' : engine.state === 'listening' ? 'LISTENING' : ['thinking', 'executing'].includes(engine.state) ? 'THINKING' : 'STANDBY';
  ctx.fillText(label, 0, 5);
  ctx.fillStyle = '#488391'; ctx.font = `${Math.round(h * 0.01)}px Consolas, monospace`;
  ctx.fillText('LIVE SPECTRAL LINK / 128 FFT', 0, h * 0.03); ctx.restore();
}

export function drawBlueprint(engine) {
  const { waveCtx: ctx, waveCanvas: canvas } = engine;
  if (!ctx) return;
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h); ctx.save();
  ctx.strokeStyle = 'rgba(33,167,204,.14)'; ctx.lineWidth = 1;
  const step = 32 * Math.min(window.devicePixelRatio || 1, 2);
  for (let x = w * 0.18; x < w * 0.82; x += step) { ctx.beginPath(); ctx.moveTo(x, h * 0.20); ctx.lineTo(x, h * 0.73); ctx.stroke(); }
  for (let y = h * 0.20; y < h * 0.73; y += step) { ctx.beginPath(); ctx.moveTo(w * 0.18, y); ctx.lineTo(w * 0.82, y); ctx.stroke(); }
  ctx.restore();
}

export const REACTOR_VERTEX = `#version 300 es
precision highp float;
void main() {
  vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
  gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}`;

export const REACTOR_FRAGMENT = `#version 300 es
precision highp float;
uniform vec2 uResolution;
uniform float uTime;
uniform float uEnergy;
uniform vec2 uBands;
out vec4 outColor;
void main() {
  vec2 p = (gl_FragCoord.xy - uResolution * vec2(0.5, 0.55)) / uResolution.y;
  float r = length(p);
  float angle = atan(p.y, p.x);
  float iris = exp(-pow((r - 0.108 - uBands.x * 0.01) * 170.0, 2.0));
  float field = exp(-r * r * 180.0);
  float plasma = sin(angle * 13.0 + r * 180.0 - uTime * 1.2)
               * sin(angle * 7.0 - r * 120.0 + uTime);
  float pulse = (0.13 + uEnergy * 0.25 + uBands.y * 0.12);
  vec3 cold = vec3(0.04, 0.55, 0.85);
  vec3 warm = vec3(1.0, 0.52, 0.10);
  vec3 color = mix(cold, warm, clamp(plasma * 0.5 + uBands.x, 0.0, 1.0));
  outColor = vec4(color, min(0.36, iris * 0.25 + field * (0.5 + plasma * 0.5) * pulse));
}`;
