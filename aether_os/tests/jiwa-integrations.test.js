'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { PassThrough } = require('node:stream');

const { WakeSessionTracker, WakeWordService } = require('../electron/wake-listener');
const { GeminiLiveSession } = require('../electron/gemini-live');

test('WakeSessionTracker matches Hey MIRA/Aether wake, follow-up commands, sleep, and stop', () => {
  const tr = new WakeSessionTracker();
  const t0 = 10000;

  assert.equal(tr.hear('open notepad', t0), null);

  const w = tr.hear('Hey Mira', t0);
  assert.equal(w.kind, 'wake');

  const c1 = tr.hear('open notepad', t0 + 5000);
  assert.equal(c1.kind, 'command');
  assert.equal(c1.command, 'open notepad');

  const c2 = tr.hear('Hey Aether numbers dikhao', t0 + 6000);
  assert.equal(c2.kind, 'command');
  assert.equal(c2.command, 'show numbers');

  const slp = tr.hear('go to sleep', t0 + 7000);
  assert.equal(slp.kind, 'sleep');
  assert.equal(tr.hear('open notepad', t0 + 8000), null);

  const stp = tr.hear('ruko', t0 + 9000);
  assert.equal(stp.kind, 'stop');
});

test('WakeWordService cleanly starts, pauses for live voice, resumes, and disables', async () => {
  const events = [];
  const children = [];
  const spawnMock = () => {
    const child = new EventEmitter();
    child.stdout = new PassThrough();
    child.kill = () => { child.killed = true; };
    children.push(child);
    return child;
  };
  // Wake worker is Windows System.Speech only; inject platform so the
  // lifecycle is testable on any OS with the mock spawner.
  const unsupported = new WakeWordService({ onEvent: () => {}, spawnFn: spawnMock, platform: 'linux' });
  assert.equal(unsupported.enable().armed, false);
  assert.equal(children.length, 0);

  const svc = new WakeWordService({ onEvent: (e) => events.push(e), spawnFn: spawnMock, platform: 'win32' });
  const st = svc.enable();
  assert.equal(st.armed, true);
  assert.equal(children.length, 1);

  children[0].stdout.write('READY\n');
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(svc.state, 'armed');

  children[0].stdout.write('HEARD hey mira\n');
  await new Promise((r) => setTimeout(r, 20));
  assert.ok(events.some((e) => e.kind === 'wake'));

  svc.pauseForVoice();
  assert.equal(svc.state, 'paused');
  assert.equal(children[0].killed, true);

  svc.resumeAfterVoice();
  assert.equal(children.length, 2);

  svc.disable();
  assert.equal(svc.armed, false);
  assert.equal(svc.state, 'off');
});

test('GeminiLiveSession deduplicates identical screen frames and sends ordered inline turn on sendText', () => {
  const sent = [];
  const sess = new GeminiLiveSession({ bridgeRequestFn: async () => ({}) });
  sess.connected = true;
  sess.setupDone = true;
  sess.ws = { send: (msg) => sent.push(JSON.parse(msg)) };

  assert.equal(sess.sendScreenFrame('data:image/jpeg;base64,AAAA', { force: false }), true);
  assert.equal(sess.sendScreenFrame('data:image/jpeg;base64,AAAA', { force: false }), false);
  assert.equal(sess.sendScreenFrame('data:image/jpeg;base64,BBBB', { force: false, minIntervalMs: 60000 }), false);
  assert.equal(sess.sendScreenFrame('data:image/jpeg;base64,BBBB', { force: true }), true);
  assert.equal(sent.length, 2);
  assert.equal(sent[1].realtimeInput.video.data, 'BBBB');

  assert.equal(sess.sendText('Click Save button', 'data:image/jpeg;base64,CCCC'), true);
  assert.equal(sent.length, 3);
  assert.equal(sent[2].clientContent.turnComplete, true);
  assert.equal(sent[2].clientContent.turns[0].parts[0].inlineData.data, 'CCCC');
  assert.equal(sent[2].clientContent.turns[0].parts[1].text, 'Click Save button');
});

test('AetherAudioEngine exposes pre-roll ring fields and safe headless playChime', async () => {
  const prevRaf = globalThis.requestAnimationFrame;
  const prevCancel = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  try {
    const { AetherAudioEngine } = await import(`../renderer/audio-engine.js?t=${Date.now()}`);
    const eng = new AetherAudioEngine();
    assert.ok(Array.isArray(eng._micPreRoll));
    assert.equal(eng._micPreRollMax, 6);
    assert.equal(eng.playChime('on'), false);
    eng.destroy();
  } finally {
    globalThis.requestAnimationFrame = prevRaf;
    globalThis.cancelAnimationFrame = prevCancel;
  }
});
