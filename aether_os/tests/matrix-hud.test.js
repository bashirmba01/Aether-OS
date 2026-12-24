'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');

test('matrix telemetry keeps missing data unknown and uses real bounded readouts', async () => {
  const { matrixTelemetry } = await import('../renderer/matrix-hud.js');
  assert.equal(matrixTelemetry(null, null).facts, null);
  const m = matrixTelemetry({ ok: true, memory_facts: 392, cpu_percent: 123, ram_percent: 47, connected_count: 0, running_tasks: 0 }, { total: 244, disabled_count: 3 });
  assert.equal(m.enabled, 241); assert.equal(m.facts, 392);
  assert.equal(m.cpu, 100); assert.equal(m.ram, 47);
  assert.equal(m.jobs, 0); assert.equal(m.cloud, 0);
  assert.equal(matrixTelemetry({ cpu_percent: 'bad' }, {}).cpu, null);
});

test('fiber paths are deterministic and reject invalid coordinates', async () => {
  const { fiberCurve } = await import('../renderer/matrix-hud.js');
  assert.match(fiberCurve(300, 200, 620, 360), /^M 300\.0 200\.0 C /);
  assert.throws(() => fiberCurve(NaN, 2, 3, 4));
});

test('assembly motion clamps input and settles without a lingering boot flare', async () => {
  const { assemblyEnvelope } = await import('../renderer/holo-motion.js');
  assert.equal(assemblyEnvelope(-2).progress, 0);
  assert.equal(assemblyEnvelope(2).progress, 1);
  assert.ok(assemblyEnvelope(.5).flare > .99);
  assert.ok(assemblyEnvelope(1).flare < 1e-9);
});
