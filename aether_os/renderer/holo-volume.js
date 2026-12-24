// Advanced volumetric hologram renderer (Aether OS).
// Replaces the legacy point-lattice bust with a mesh-based volumetric subject,
// orbiting hardware geometry, a GPU particle field and a post-process composite
// (chromatic aberration, scanlines, grain, bloom).
import { buildFigureMesh, buildCoreMesh, buildRingPath, buildShaftMesh } from './holo-figure.js';

export const HOLO_THEMES = {
  auto: null,
  royal_orchid: { a: [0.91, 0.45, 0.98], b: [1.0, 0.80, 0.36] },
  rose_nebula: { a: [0.98, 0.44, 0.68], b: [1.0, 0.84, 0.54] },
  cyber_cyan: { a: [0.08, 0.90, 1.0], b: [1.0, 0.65, 0.16] },
  solar_gold: { a: [1.0, 0.78, 0.28], b: [1.0, 0.96, 0.76] },
  emerald_matrix: { a: [0.20, 0.95, 0.68], b: [0.28, 0.88, 1.0] },
};

export const PERSONA_PALETTE = {
  mira: { a: [0.10, 0.80, 1.0], b: [1.0, 0.66, 0.26] },
  apex: { a: [0.14, 0.72, 1.0], b: [1.0, 0.78, 0.30] },
  core: { a: [0.62, 0.40, 1.0], b: [0.22, 0.92, 1.0] },
};

const QUALITY = {
  standard: { dpr: 1.25, particles: 900, slices: 26, rings: 2, core: false },
  hd: { dpr: 1.5, particles: 1600, slices: 34, rings: 3, core: true },
  ultra: { dpr: 1.75, particles: 2400, slices: 42, rings: 3, core: true },
};

const CAM_GLSL = `
mat3 rotX(float a){ float c=cos(a), s=sin(a); return mat3(1.0,0.0,0.0, 0.0,c,s, 0.0,-s,c); }
mat3 rotY(float a){ float c=cos(a), s=sin(a); return mat3(c,0.0,-s, 0.0,1.0,0.0, s,0.0,c); }
vec3 projectPoint(vec3 r, float aspect){
  float cam = 2.75;
  float f = 1.78;
  float w = max(0.28, r.z + cam);
  return vec3(r.x * f / (w * aspect), r.y * f / w * 0.94, 0.0);
}
`;

const SUBJECT_VERT = `#version 300 es
precision highp float;
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNorm;
layout(location = 2) in vec2 aUv;
uniform float uTime, uYaw, uPitch, uAspect, uScale, uEnergy, uAssembly, uOffsetY;
out vec3 vNormal;
out vec3 vWorld;
out float vFade;
out float vEdge;
${CAM_GLSL}
void main(){
  vec3 p = aPos * uScale;
  float swell = 1.0 + uEnergy * 0.05 + sin(uTime * 1.15) * 0.007;
  p *= swell;
  p.x += sin(uTime * 0.6 + aPos.y * 2.2) * 0.006;
  mat3 m = rotY(uYaw) * rotX(uPitch);
  vec3 r = m * p;
  vec3 n = normalize(m * aNorm);
  vec3 cp = projectPoint(r, uAspect);
  gl_Position = vec4(cp.x, cp.y + uOffsetY, 0.0, 1.0);
  vNormal = n;
  vWorld = aPos;
  float reveal = uAssembly * 1.45 - (aPos.y + 1.0) * 0.42;
  vFade = smoothstep(0.0, 0.30, reveal);
  vEdge = clamp(1.0 - abs(n.z), 0.0, 1.0);
}
`;

const SUBJECT_FRAG = `#version 300 es
precision highp float;
in vec3 vNormal;
in vec3 vWorld;
in float vFade;
in float vEdge;
uniform float uTime, uEnergy, uAssembly, uSlices, uGlow, uAlert, uInner;
uniform vec3 uColorA, uColorB;
out vec4 outColor;

float hash13(vec3 p){
  return fract(sin(dot(p, vec3(12.9898, 78.233, 37.719))) * 43758.5453);
}

void main(){
  if (vFade < 0.004) discard;
  float fres = pow(1.0 - abs(dot(normalize(vNormal), vec3(0.0, 0.0, 1.0))), 2.3);

  float band = abs(fract(vWorld.y * uSlices - uTime * 0.05) - 0.5);
  float contour = smoothstep(0.16, 0.0, band);

  float sweepPos = fract(uTime * 0.11);
  float sweepY = mix(-1.05, 0.85, sweepPos);
  float sweep = exp(-abs(vWorld.y - sweepY) * 22.0);

  float grain = hash13(floor(vWorld * 46.0) + floor(uTime * 22.0));
  float reveal = smoothstep(0.0, 0.32, uAssembly * 1.45 - (vWorld.y + 1.0) * 0.42 + (grain - 0.5) * 0.28);
  if (reveal < 0.01) discard;

  float shell = 0.055 + fres * 0.52 + contour * 0.26 + sweep * 0.40 + vEdge * 0.10;
  vec3 col = mix(uColorA, uColorB, clamp(fres * 0.85 + contour * 0.30 + uEnergy * 0.25, 0.0, 1.0));
  col = mix(col, vec3(1.0, 0.72, 0.24), uAlert * 0.6);

  float alpha;
  if (uInner > 0.5) {
    // Warm plasma core pulsing inside the shell.
    float pulse = 0.55 + 0.45 * sin(uTime * 2.1 + vWorld.y * 3.0);
    alpha = (0.10 + fres * 0.35 + pulse * 0.12) * reveal * 0.9;
    col = mix(uColorB, vec3(1.0, 0.88, 0.55), 0.45) * (0.8 + pulse * 0.5);
  } else {
    alpha = shell * reveal;
  }
  alpha *= 0.94 + 0.06 * sin(uTime * 9.0 + vWorld.y * 12.0);
  outColor = vec4(col * alpha * uGlow, alpha);
}
`;

const RING_VERT = `#version 300 es
precision highp float;
layout(location = 0) in vec3 aPos;
uniform float uTime, uYaw, uPitch, uAspect, uRadius, uTiltX, uTiltZ, uSpin, uOffsetY;
out float vAngle;
out float vDepth;
${CAM_GLSL}
void main(){
  vec3 p = aPos * uRadius;
  float c = cos(uSpin), s = sin(uSpin);
  p = vec3(p.x * c - p.y * s, p.x * s + p.y * c, p.z);
  mat3 m = rotY(uYaw) * rotX(uPitch) * rotX(uTiltX) * rotZ(uTiltZ);
  vec3 r = m * p;
  vec3 cp = projectPoint(r, uAspect);
  gl_Position = vec4(cp.x, cp.y + uOffsetY, 0.0, 1.0);
  vAngle = atan(aPos.y, aPos.x);
  vDepth = r.z;
}
`;

const RING_FRAG = `#version 300 es
precision highp float;
in float vAngle;
in float vDepth;
uniform float uTime, uEnergy, uAlpha;
uniform vec3 uColor;
out vec4 outColor;
void main(){
  float dash = fract(vAngle * 2.4 + uTime * 0.22);
  float seg = smoothstep(0.52, 0.46, abs(dash - 0.5) * 2.0);
  float pulse = 0.55 + 0.45 * sin(uTime * 1.7 + vAngle * 2.0);
  float a = uAlpha * (0.28 + seg * 0.85) * (0.7 + pulse * 0.45);
  outColor = vec4(uColor * a * (1.0 + uEnergy * 0.5), a);
}
`;

const PARTICLE_VERT = `#version 300 es
precision highp float;
layout(location = 0) in vec4 aSeed;
uniform float uTime, uYaw, uPitch, uAspect, uPixelRatio, uOffsetY, uSpread;
out float vAlpha;
out float vMix;
${CAM_GLSL}
void main(){
  float ang = aSeed.x + uTime * aSeed.w;
  float rad = aSeed.y * uSpread + sin(uTime * 0.32 + aSeed.x * 1.7) * 0.05;
  float y = aSeed.z + sin(uTime * 0.48 + aSeed.x * 2.3) * 0.07;
  vec3 p = vec3(cos(ang) * rad, y, sin(ang) * rad * 0.72);
  mat3 m = rotY(uYaw) * rotX(uPitch);
  vec3 r = m * p;
  vec3 cp = projectPoint(r, uAspect);
  gl_Position = vec4(cp.x, cp.y + uOffsetY, 0.0, 1.0);
  float w = max(0.28, r.z + 2.75);
  gl_PointSize = clamp(aSeed.z * 0.0 + 5.0 * uPixelRatio / w, 1.0, 7.0);
  vAlpha = 0.35 + 0.65 * (0.5 + 0.5 * sin(uTime * 1.3 + aSeed.x * 4.0));
  vMix = fract(aSeed.x * 0.37 + aSeed.z * 0.11);
}
`;

const PARTICLE_FRAG = `#version 300 es
precision highp float;
in float vAlpha;
in float vMix;
uniform vec3 uColorA, uColorB;
uniform float uGlow;
out vec4 outColor;
void main(){
  vec2 c = gl_PointCoord - vec2(0.5);
  float d = length(c) * 2.0;
  if (d > 1.0) discard;
  float g = exp(-d * d * 3.4);
  float a = g * vAlpha * 0.5;
  vec3 col = mix(uColorA, uColorB, vMix);
  outColor = vec4(col * a * uGlow, a);
}
`;

const SHAFT_VERT = `#version 300 es
precision highp float;
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aUv;
uniform float uTime, uYaw, uPitch, uAspect, uOffsetY;
out vec2 vUv;
out float vDepth;
${CAM_GLSL}
void main(){
  mat3 m = rotY(uYaw) * rotX(uPitch);
  vec3 r = m * aPos;
  vec3 cp = projectPoint(r, uAspect);
  gl_Position = vec4(cp.x, cp.y + uOffsetY, 0.0, 1.0);
  vUv = aUv;
  vDepth = r.z;
}
`;

const SHAFT_FRAG = `#version 300 es
precision highp float;
in vec2 vUv;
in float vDepth;
uniform float uTime, uIntensity;
uniform vec3 uColor;
out vec4 outColor;
void main(){
  float fade = pow(1.0 - vUv.y, 1.7);
  float band = 0.5 + 0.5 * sin(vUv.y * 26.0 - uTime * 1.6);
  float a = fade * (0.05 + band * 0.035) * uIntensity;
  outColor = vec4(uColor * a, a);
}
`;

const POST_VERT = `#version 300 es
precision highp float;
out vec2 vUv;
void main(){
  vec2 p = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);
  vUv = (p + 1.0) * 0.5;
  gl_Position = vec4(p, 0.0, 1.0);
}
`;

const POST_FRAG = `#version 300 es
precision highp float;
in vec2 vUv;
uniform sampler2D uScene;
uniform vec2 uRes;
uniform float uTime, uEnergy, uAberration;
out vec4 outColor;
void main(){
  vec2 uv = vUv;
  vec2 c = uv - 0.5;
  float r2 = dot(c, c);
  float ca = (0.0016 + uEnergy * 0.0022) * uAberration * (0.35 + r2 * 2.4);
  vec3 col;
  col.r = texture(uScene, uv + c * ca * 1.7).r;
  col.g = texture(uScene, uv).g;
  col.b = texture(uScene, uv - c * ca * 1.7).b;
  float a = texture(uScene, uv).a;
  float scan = 0.90 + 0.10 * sin(uv.y * uRes.y * 1.12);
  col *= scan;
  float grain = fract(sin(dot(uv * uRes + uTime * 71.3, vec2(12.9898, 78.233))) * 43758.5453);
  col += (grain - 0.5) * 0.016;
  float vig = smoothstep(1.15, 0.28, length(c) * 1.45);
  col *= 0.55 + 0.45 * vig;
  outColor = vec4(max(col, vec3(0.0)), clamp(a, 0.0, 1.0));
}
`;

function compile(gl, type, src) {
  const sh = gl.createShader(type);
  gl.shaderSource(sh, src);
  gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
    const log = gl.getShaderInfoLog(sh);
    gl.deleteShader(sh);
    throw new Error('Holo shader compile failed: ' + log);
  }
  return sh;
}

function link(gl, vsSrc, fsSrc) {
  const vs = compile(gl, gl.VERTEX_SHADER, vsSrc);
  const fs = compile(gl, gl.FRAGMENT_SHADER, fsSrc);
  const prog = gl.createProgram();
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    const log = gl.getProgramInfoLog(prog);
    gl.deleteProgram(prog);
    throw new Error('Holo shader link failed: ' + log);
  }
  return prog;
}

function uniforms(gl, prog, names) {
  const out = {};
  for (const n of names) out[n] = gl.getUniformLocation(prog, n);
  return out;
}

export class HoloVolumeRenderer {
  constructor(gl, canvas) {
    this.gl = gl;
    this.canvas = canvas;
    this.kind = 'mira';
    this.quality = 'ultra';
    this.palettes = {};
    this.meshCache = {};
    this.fbo = null;
    this.sceneTex = null;
    this.sceneW = 0;
    this.sceneH = 0;
    this.fps = 0;
    this._frameTimes = [];
    this._programs = {};
    this._vaos = [];
    this._buffers = [];
    this._buildPrograms();
    this._buildRings();
    this._buildParticles();
    this._buildShaft();
    this.setSubject('mira');
  }

  _track(obj) {
    if (obj) this._vaos.push(obj);
    return obj;
  }

  _buildPrograms() {
    const gl = this.gl;
    this._programs.subject = link(gl, SUBJECT_VERT, SUBJECT_FRAG);
    this._programs.ring = link(gl, RING_VERT, RING_FRAG);
    this._programs.particle = link(gl, PARTICLE_VERT, PARTICLE_FRAG);
    this._programs.shaft = link(gl, SHAFT_VERT, SHAFT_FRAG);
    this._programs.post = link(gl, POST_VERT, POST_FRAG);
    this._loc = {
      subject: uniforms(gl, this._programs.subject, ['uTime', 'uYaw', 'uPitch', 'uAspect', 'uScale', 'uEnergy', 'uAssembly', 'uOffsetY', 'uSlices', 'uGlow', 'uAlert', 'uInner', 'uColorA', 'uColorB']),
      ring: uniforms(gl, this._programs.ring, ['uTime', 'uYaw', 'uPitch', 'uAspect', 'uRadius', 'uTiltX', 'uTiltZ', 'uSpin', 'uOffsetY', 'uAlpha', 'uColor', 'uEnergy']),
      particle: uniforms(gl, this._programs.particle, ['uTime', 'uYaw', 'uPitch', 'uAspect', 'uPixelRatio', 'uOffsetY', 'uSpread', 'uColorA', 'uColorB', 'uGlow']),
      shaft: uniforms(gl, this._programs.shaft, ['uTime', 'uYaw', 'uPitch', 'uAspect', 'uOffsetY', 'uIntensity', 'uColor']),
      post: uniforms(gl, this._programs.post, ['uScene', 'uRes', 'uTime', 'uEnergy', 'uAberration']),
    };
  }

  _buildRings() {
    const gl = this.gl;
    const path = buildRingPath(1.0, 192, 0.018);
    const vao = gl.createVertexArray();
    const vbo = gl.createBuffer();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, path, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    this._buffers.push(vbo);
    this._ringVao = this._track(vao);
    this._ringCount = path.length / 3;
  }

  _buildParticles() {
    const gl = this.gl;
    const max = 2400;
    const seeds = new Float32Array(max * 4);
    for (let i = 0; i < max; i++) {
      seeds[i * 4] = Math.random() * Math.PI * 2;
      seeds[i * 4 + 1] = 0.30 + Math.random() * 0.85;
      seeds[i * 4 + 2] = -0.85 + Math.random() * 1.65;
      seeds[i * 4 + 3] = (0.04 + Math.random() * 0.14) * (Math.random() < 0.22 ? -1 : 1);
    }
    const vao = gl.createVertexArray();
    const vbo = gl.createBuffer();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, seeds, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 16, 0);
    gl.bindVertexArray(null);
    this._buffers.push(vbo);
    this._particleVao = this._track(vao);
    this._particleMax = max;
  }

  _buildShaft() {
    const gl = this.gl;
    const mesh = buildShaftMesh(56, 12);
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const pos = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, pos);
    gl.bufferData(gl.ARRAY_BUFFER, mesh.positions, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    const uv = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, uv);
    gl.bufferData(gl.ARRAY_BUFFER, mesh.uvs, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 0, 0);
    const idx = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, idx);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, mesh.indices, gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    this._buffers.push(pos, uv, idx);
    this._shaftVao = this._track(vao);
    this._shaftCount = mesh.indices.length;
  }

  _buildSubjectMesh(kind) {
    if (this.meshCache[kind]) return this.meshCache[kind];
    const gl = this.gl;
    const mesh = kind === 'core' ? buildCoreMesh(3) : buildFigureMesh(kind === 'apex', kind === 'apex' ? 78 : 74, kind === 'apex' ? 88 : 92);
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const pos = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, pos);
    gl.bufferData(gl.ARRAY_BUFFER, mesh.positions, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    const nor = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, nor);
    gl.bufferData(gl.ARRAY_BUFFER, mesh.normals, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 0, 0);
    const uv = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, uv);
    gl.bufferData(gl.ARRAY_BUFFER, mesh.uvs, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(2);
    gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 0, 0);
    const idx = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, idx);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, mesh.indices, gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    this._buffers.push(pos, nor, uv, idx);
    const entry = { vao: this._track(vao), count: mesh.indices.length, tris: mesh.indices.length / 3 };
    this.meshCache[kind] = entry;
    return entry;
  }

  setSubject(kind) {
    if (!['mira', 'apex', 'core'].includes(kind)) return;
    this.kind = kind;
    this._buildSubjectMesh(kind);
  }

  setQuality(q) {
    if (QUALITY[q]) this.quality = q;
  }

  _ensureTarget() {
    const gl = this.gl;
    const w = Math.max(1, this.canvas.width);
    const h = Math.max(1, this.canvas.height);
    if (this.fbo && this.sceneW === w && this.sceneH === h) return;
    if (this.fbo) {
      gl.deleteFramebuffer(this.fbo);
      gl.deleteTexture(this.sceneTex);
    }
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    this.fbo = fbo;
    this.sceneTex = tex;
    this.sceneW = w;
    this.sceneH = h;
  }

  _palette(theme) {
    const themed = HOLO_THEMES[theme];
    if (themed) return themed;
    return PERSONA_PALETTE[this.kind] || PERSONA_PALETTE.mira;
  }

  render(t, opts) {
    const gl = this.gl;
    if (!gl || !this._programs.subject) return;
    const q = QUALITY[this.quality] || QUALITY.ultra;
    const w = Math.max(1, this.canvas.width);
    const h = Math.max(1, this.canvas.height);
    this._ensureTarget();

    const yaw = opts.yaw || 0;
    const pitch = opts.pitch || 0;
    const energy = opts.energy || 0;
    const assembly = Math.max(0, Math.min(1, opts.assembly ?? 1));
    const glow = opts.glow ?? 1.25;
    const alert = opts.alert || 0;
    const palette = this._palette(opts.theme);
    const aspect = w / h;
    const offsetY = opts.offsetY ?? 0.02;

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.fbo);
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.disable(gl.DEPTH_TEST);
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.ONE, gl.ONE, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    // Projector shaft.
    gl.useProgram(this._programs.shaft);
    const sl = this._loc.shaft;
    gl.uniform1f(sl.uTime, t);
    gl.uniform1f(sl.uYaw, yaw);
    gl.uniform1f(sl.uPitch, pitch);
    gl.uniform1f(sl.uAspect, aspect);
    gl.uniform1f(sl.uOffsetY, offsetY);
    gl.uniform1f(sl.uIntensity, 1.0 + energy * 0.6);
    gl.uniform3fv(sl.uColor, [palette.a[0] * 0.55, palette.a[1] * 0.75, palette.a[2] * 1.0]);
    gl.bindVertexArray(this._shaftVao);
    gl.drawElements(gl.TRIANGLES, this._shaftCount, gl.UNSIGNED_INT, 0);

    // Subject: inner plasma core then the volumetric shell.
    gl.useProgram(this._programs.subject);
    const su = this._loc.subject;
    gl.uniform1f(su.uTime, t);
    gl.uniform1f(su.uYaw, yaw);
    gl.uniform1f(su.uPitch, pitch);
    gl.uniform1f(su.uAspect, aspect);
    gl.uniform1f(su.uEnergy, energy);
    gl.uniform1f(su.uAssembly, assembly);
    gl.uniform1f(su.uOffsetY, offsetY);
    gl.uniform1f(su.uSlices, q.slices);
    gl.uniform1f(su.uGlow, glow);
    gl.uniform1f(su.uAlert, alert);
    gl.uniform3fv(su.uColorA, palette.a);
    gl.uniform3fv(su.uColorB, palette.b);
    const subject = this.meshCache[this.kind];
    if (subject) {
      gl.bindVertexArray(subject.vao);
      if (q.core) {
        gl.uniform1f(su.uScale, 0.58);
        gl.uniform1f(su.uInner, 1);
        gl.drawElements(gl.TRIANGLES, subject.count, gl.UNSIGNED_INT, 0);
      }
      gl.uniform1f(su.uScale, 1.0);
      gl.uniform1f(su.uInner, 0);
      gl.drawElements(gl.TRIANGLES, subject.count, gl.UNSIGNED_INT, 0);
    }

    // Orbital gimbal rings.
    gl.useProgram(this._programs.ring);
    const ru = this._loc.ring;
    gl.uniform1f(ru.uTime, t);
    gl.uniform1f(ru.uYaw, yaw);
    gl.uniform1f(ru.uPitch, pitch);
    gl.uniform1f(ru.uAspect, aspect);
    gl.uniform1f(ru.uOffsetY, offsetY);
    gl.uniform1f(ru.uEnergy, energy);
    gl.uniform3fv(ru.uColor, palette.b);
    gl.bindVertexArray(this._ringVao);
    const ringDefs = [
      { r: 0.86, tiltX: 0.42, tiltZ: 0.0, spin: 0.28, alpha: 0.5 },
      { r: 1.06, tiltX: -0.62, tiltZ: 0.35, spin: -0.19, alpha: 0.34 },
      { r: 1.24, tiltX: 1.24, tiltZ: -0.28, spin: 0.13, alpha: 0.24 },
    ];
    for (let i = 0; i < q.rings; i++) {
      const d = ringDefs[i];
      gl.uniform1f(ru.uRadius, d.r);
      gl.uniform1f(ru.uTiltX, d.tiltX);
      gl.uniform1f(ru.uTiltZ, d.tiltZ);
      gl.uniform1f(ru.uSpin, t * d.spin);
      gl.uniform1f(ru.uAlpha, d.alpha);
      gl.drawArrays(gl.LINE_STRIP, 0, this._ringCount);
    }

    // Particle field.
    gl.useProgram(this._programs.particle);
    const pu = this._loc.particle;
    gl.uniform1f(pu.uTime, t);
    gl.uniform1f(pu.uYaw, yaw);
    gl.uniform1f(pu.uPitch, pitch);
    gl.uniform1f(pu.uAspect, aspect);
    gl.uniform1f(pu.uPixelRatio, opts.pixelRatio || 1);
    gl.uniform1f(pu.uOffsetY, offsetY);
    gl.uniform1f(pu.uSpread, this.kind === 'core' ? 1.35 : 1.0);
    gl.uniform1f(pu.uGlow, glow);
    gl.uniform3fv(pu.uColorA, palette.a);
    gl.uniform3fv(pu.uColorB, palette.b);
    gl.bindVertexArray(this._particleVao);
    gl.drawArrays(gl.POINTS, 0, Math.min(this._particleMax, q.particles));

    gl.bindVertexArray(null);

    // Composite: chromatic aberration, scanlines, grain, vignette.
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.ONE, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(this._programs.post);
    const po = this._loc.post;
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, this.sceneTex);
    gl.uniform1i(po.uScene, 0);
    gl.uniform2f(po.uRes, w, h);
    gl.uniform1f(po.uTime, t);
    gl.uniform1f(po.uEnergy, energy);
    gl.uniform1f(po.uAberration, opts.aberration ?? 1);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.bindVertexArray(null);
  }

  trackFrame(dt) {
    if (dt > 0) {
      this._frameTimes.push(dt);
      if (this._frameTimes.length > 30) this._frameTimes.shift();
      const avg = this._frameTimes.reduce((a, b) => a + b, 0) / this._frameTimes.length;
      this.fps = avg > 0 ? Math.round(1 / avg) : 0;
    }
  }

  destroy() {
    const gl = this.gl;
    for (const p of Object.values(this._programs)) gl.deleteProgram(p);
    this._programs = {};
    for (const v of this._vaos) gl.deleteVertexArray(v);
    this._vaos = [];
    for (const b of this._buffers) gl.deleteBuffer(b);
    this._buffers = [];
    if (this.fbo) gl.deleteFramebuffer(this.fbo);
    if (this.sceneTex) gl.deleteTexture(this.sceneTex);
    this.fbo = null;
    this.sceneTex = null;
    this.meshCache = {};
  }
}
