'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const path = require('node:path');
const load = (name) => import(pathToFileURL(path.join(__dirname, '..', 'renderer', name)));
const bytes = (text) => new TextEncoder().encode(text).buffer;

test('OBJ handles polygons, negative/slashed indices, centering and line segments', async () => {
  const { parseCadFile } = await load('cad-loader.js');
  const model = parseCadFile('test.obj', bytes('v 10 10 0\nv 20 10 0\nv 20 20 0\nv 10 20 0\nf -4/1 -3/2 -2/3 -1/4\nl 1 3\n'));
  assert.equal(model.length, 5 * 6);
  assert.ok(model.every(Number.isFinite));
  assert.ok(Math.abs(Math.max(...model) - 0.675) < 0.0001);
  assert.ok(Math.abs(Math.min(...model) + 0.675) < 0.0001);
});

test('ASCII and binary STL load the same wireframe, including solid binary headers', async () => {
  const { parseCadFile } = await load('cad-loader.js');
  const ascii = parseCadFile('test.stl', bytes('solid triangle\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid triangle'));
  const buffer = new ArrayBuffer(134), view = new DataView(buffer);
  new Uint8Array(buffer).set(new TextEncoder().encode('solid binary'));
  view.setUint32(80, 1, true);
  view.setFloat32(108, 1, true); view.setFloat32(124, 1, true);
  assert.deepEqual(parseCadFile('binary.stl', buffer), ascii);
});

test('CAD rejects invalid references, unsupported, nonfinite, empty and oversized models', async () => {
  const { parseCadFile } = await load('cad-loader.js');
  for (const [name, data] of [['x.obj', 'f 1 2 3'], ['x.obj', 'v NaN 0 0\nv 1 0 0\nl 1 2'], ['x.obj', 'v 0 0 0\nl 0 1'], ['x.stl', 'solid empty'], ['x.js', 'alert(1)']]) {
    assert.throws(() => parseCadFile(name, bytes(data)));
  }
  assert.throws(() => parseCadFile('big.obj', new ArrayBuffer(20 * 1024 * 1024 + 1)));
});

test('procedural CAD is bounded and finite', async () => {
  const { proceduralCad } = await load('cad-loader.js');
  assert.equal(proceduralCad('cube').length, 72);
  assert.ok(proceduralCad().every(Number.isFinite));
});

test('audio spectrum combines real microphone and playback frequency bins without a fake mic floor', async () => {
  const { AetherAudioEngine } = await load('audio-engine.js');
  const oldRaf = global.requestAnimationFrame, oldCancel = global.cancelAnimationFrame;
  let tick, sample;
  global.requestAnimationFrame = (cb) => { tick = cb; return 1; };
  global.cancelAnimationFrame = () => {};
  try {
    const audio = new AetherAudioEngine((energy, spectrum) => { sample = { energy, bins: [...spectrum] }; });
    audio.analyser = { getByteFrequencyData: (bins) => { bins.fill(0); bins[2] = 90; } };
    audio.micAnalyser = { getByteFrequencyData: (bins) => { bins.fill(0); bins[3] = 200; } };
    audio.recording = true;
    tick();
    assert.equal(sample.bins[2], 90); assert.equal(sample.bins[3], 200);
    assert.ok(sample.energy > 0);
    audio.analyser = null; audio.micAnalyser = null; tick();
    assert.equal(sample.energy, 0);
  } finally { global.requestAnimationFrame = oldRaf; global.cancelAnimationFrame = oldCancel; }
});
