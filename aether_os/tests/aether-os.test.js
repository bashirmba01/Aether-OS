'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const { loadAllKeys, saveKey, resolveOrCreateBackendToken } = require('../electron/key-bridge');
const {
  PERSONA_PROFILES,
  buildGeminiSetupMessage,
  splitBaDirections,
  buildMouthDelivery,
  LiveMouthClient,
} = require('../electron/gemini-live');

test('gemini-live builds distinct Gemini 3.8 Live setups for Mira (female) and Apex (male)', () => {
  const mira = buildGeminiSetupMessage({ persona: 'mira', memoryContext: 'User prefers Roman Urdu' });
  assert.equal(mira.setup.model, 'models/gemini-3.8-live');
  assert.equal(mira.setup.generationConfig.speechConfig.voiceConfig.prebuiltVoiceConfig.voiceName, 'Aoede');
  assert.ok(mira.setup.tools[0].functionDeclarations.every((d) => d.behavior === 'NON_BLOCKING'));
  assert.match(mira.setup.systemInstruction.parts[0].text, /Roman Urdu/);

  const apex = buildGeminiSetupMessage({ persona: 'apex' });
  assert.equal(apex.setup.generationConfig.speechConfig.voiceConfig.prebuiltVoiceConfig.voiceName, 'Charon');
  assert.equal(PERSONA_PROFILES.mira.edgeVoice, 'en-US-AvaMultilingualNeural');
  assert.equal(PERSONA_PROFILES.apex.edgeVoice, 'en-US-AndrewMultilingualNeural');
});

test('key-bridge saves, reads, and provisions 64-hex backend token cleanly in isolated folder', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'aether-test-'));
  try {
    saveKey({ aetherUserDataDir: tmp, appDataDir: tmp }, 'gemini', 'test-gem-key-1234567890');
    const loaded = loadAllKeys({ aetherUserDataDir: tmp, appDataDir: tmp });
    assert.equal(loaded.gemini, 'test-gem-key-1234567890');

    const tok = resolveOrCreateBackendToken({ appDataDir: tmp, aetherUserDataDir: tmp });
    assert.ok(tok.length >= 64);
    assert.equal(resolveOrCreateBackendToken({ appDataDir: tmp, aetherUserDataDir: tmp }), tok);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test('renderer adheres to modern-web-guidance HTML/CSS and exact backend contract keys', () => {
  const html = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
  const css = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'styles.css'), 'utf8');
  const appJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'app.js'), 'utf8');

  assert.match(html, /<meta\s+name="color-scheme"\s+content="dark">/);
  assert.match(html, /<dialog\s+id="control-drawer"/);
  assert.doesNotMatch(html, /role="dialog"|aria-modal/);
  assert.match(css, /dialog:modal\s*\{\s*overscroll-behavior:\s*contain/);
  assert.match(css, /dialog::backdrop\s*\{[^}]*overflow:\s*hidden/);
  assert.match(css, /@container\s*\(width\s*<\s*420px\)/);

  assert.match(appJs, /'POST',\s*'\/import-files',\s*\{\s*files:/);
  assert.match(appJs, /'POST',\s*'\/jarvis\/browser\/click',\s*\{\s*xNorm/);
  assert.match(appJs, /'POST',\s*'\/jarvis\/browser\/type',\s*\{[^}]*pressEnter:\s*true/);
  assert.match(appJs, /playAudioBase64/);
  assert.match(appJs, /ttsStream/);
  assert.match(appJs, /Aoede/);
  assert.match(appJs, /compressAvatarFileToDataUrl/);

  assert.doesNotMatch(html, /id="open-settings-btn"/);
  assert.match(html, /data-panel="whatsapp"/);
  assert.match(html, /data-panel="settings"/);
  assert.match(html, /id="avatar-stage-wrap"/);
  assert.match(html, /id="avatar-upload-btn"/);
  assert.match(html, /id="holo-stage-mode"/);
  assert.match(html, /id="voice-emotion-select"/);
  assert.match(html, /id="holo-quality"/);
  assert.match(html, /id="holo-theme"/);
  assert.match(html, /id="voice-test-btn"/);
  assert.match(html, /id="wa-call-bar"/);
  assert.match(html, /id="wa-converse-toggle-btn"/);

  const mainJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'main.js'), 'utf8');
  const preloadJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'preload.js'), 'utf8');
  const holoJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'hologram-engine.js'), 'utf8');
  const audioJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'audio-engine.js'), 'utf8');
  assert.match(mainJs, /setPermissionCheckHandler/);
  assert.match(mainJs, /aether:tts-stream/);
  assert.match(mainJs, /aether:tts-live-mouth/);
  assert.match(preloadJs, /ttsLiveMouth/);
  assert.match(holoJs, /updateSettings\(/);
  assert.match(audioJs, /speakBrowserFallback\(/);
  assert.match(audioJs, /flushPcm\(/);
  assert.match(audioJs, /setPlaybackRate\(/);

  // Connected Core Matrix HUD, green orbital ring LEDs, Agency presets, & Lahja voice controls
  assert.match(html, /id="core-matrix-hud"/);
  assert.match(html, /id="matrix-fibers"/);
  assert.match(html, /id="brain-cards"/);
  assert.match(html, /id="presets-list"/);
  assert.match(html, /id="workflows-list"/);
  assert.match(html, /id="obscura-status-badge"/);
  assert.match(html, /id="voice-accent-select"/);
  assert.match(html, /id="voice-rate-slider"/);
  assert.match(html, /id="voice-test-lang"/);
  assert.match(css, /\.orbit-node\.is-live\s+\.orbit-dot/);
  assert.match(css, /\.core-matrix-hud/);
  assert.match(css, /\.brain-grid/);
  assert.match(appJs, /refreshSystemMatrix/);
  assert.match(appJs, /ttsLiveMouth/);
  assert.match(appJs, /\/agents\/spawn_preset/);
  assert.match(appJs, /\/switch-brain/);
});

test('LiveMouthClient BA directions and regional lahja delivery formatting', () => {
  const split = splitBaDirections('[warm, delighted] Assalam o Alaikum! [laugh] Kaise ho? [short pause] Sab set hai.');
  assert.equal(split.style, 'warm, delighted');
  assert.match(split.spoken, /<laugh>/);
  assert.match(split.spoken, /<short pause>/);
  assert.doesNotMatch(split.spoken, /\[warm/);

  const urDelivery = buildMouthDelivery({ emotion: 'warm', accent: 'pakistani_urdu', rate: 1.08, persona: 'mira' });
  assert.match(urDelivery, /Pakistani Urdu|Urdu/i);
  assert.match(urDelivery, /caring|warm/i);

  const psDelivery = buildMouthDelivery({ accent: 'pashto', rate: 0.95, persona: 'apex' });
  assert.match(psDelivery, /Pashto/i);
  assert.equal(typeof LiveMouthClient, 'function');
});

test('merged watchdog, emotion indicator, Twilio calling, and Gmail OAuth wiring', () => {
  const html = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
  const css = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'styles.css'), 'utf8');
  const appJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'app.js'), 'utf8');
  const mainJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'main.js'), 'utf8');
  const preloadJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'preload.js'), 'utf8');

  assert.match(html, /id="emotion-label"/);
  assert.match(html, /id="twilio-status-badge"/);
  assert.match(html, /id="twilio-phone-input"/);
  assert.match(html, /id="twilio-msg-input"/);
  assert.match(html, /id="twilio-call-btn"/);
  assert.match(html, /id="twilio-refresh-btn"/);
  assert.match(html, /id="twilio-calls-list"/);
  assert.match(html, /id="gmail-status-badge"/);
  assert.match(html, /id="gmail-connect-btn"/);
  assert.match(html, /id="gmail-inbox-btn"/);
  assert.match(html, /id="gmail-status-detail"/);

  assert.match(css, /\.status-pill\.is-reconnecting/);
  assert.match(appJs, /EMOTION_STATE_MAP/);
  assert.match(appJs, /setBackendStatus/);
  assert.match(appJs, /refreshTwilioAndGmail/);
  assert.match(appJs, /\/twilio\/call/);
  assert.match(appJs, /\/twilio\/status/);
  assert.match(appJs, /\/gmail\/oauth\/connect/);
  assert.match(appJs, /\/gmail\/status/);

  assert.match(mainJs, /startBackendWatchdog/);
  assert.match(mainJs, /probeBackendHealth/);
  assert.match(mainJs, /aether:backend-status/);
  assert.match(mainJs, /aether:restart-backend/);
  assert.match(preloadJs, /getBackendStatus/);
  assert.match(preloadJs, /restartBackend/);
  assert.match(preloadJs, /onBackendStatus/);

  const floatJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'floating-workspaces.js'), 'utf8');
  assert.match(html, /id="gmail-disconnect-btn"/);
  assert.match(appJs, /\/gmail\/disconnect/);
  assert.match(appJs, /wantsEdgeVoice/);
  assert.match(floatJs, /Refine this artifact draft only/);
  assert.match(floatJs, /\/cards\/create/);
});

test('AetherAudioEngine pre-buffers initial PCM24k jitter and carries odd bytes cleanly', async () => {
  const scheduled = [];
  const origRaf = global.requestAnimationFrame;
  const origAudioCtx = global.AudioContext;
  const origWindow = global.window;
  global.requestAnimationFrame = () => 0;
  global.window = {};
  global.AudioContext = class {
    constructor() {
      this.currentTime = 1.0;
      this.state = 'running';
      this.destination = {};
    }
    createAnalyser() { return { fftSize: 256, connect() {}, getByteFrequencyData(b) { b.fill(0); } }; }
    createBuffer(_ch, len, sr) {
      const buf = new Float32Array(len);
      return { duration: len / sr, getChannelData: () => buf };
    }
    createBufferSource() {
      const node = {
        buffer: null,
        playbackRate: { value: 1.0 },
        connect() {},
        stop() {},
        start: (when) => scheduled.push({ when, samples: node.buffer.getChannelData(0).length }),
      };
      return node;
    }
    resume() { return Promise.resolve(); }
  };

  try {
    const { AetherAudioEngine } = await import('../renderer/audio-engine.js');
    const eng = new AetherAudioEngine();
    // 5001 odd-length bytes (< 14400 pre-buffer): must wait rather than scheduling tiny jitter fragment
    const odd5001 = Buffer.alloc(5001, 1).toString('base64');
    eng.enqueuePcm24k(odd5001);
    assert.equal(scheduled.length, 0);

    // 10000 more bytes => 15001 total => 7500 samples (15000 even bytes), 1 byte carried
    const even10k = Buffer.alloc(10000, 2).toString('base64');
    eng.enqueuePcm24k(even10k);
    assert.equal(scheduled.length, 1);
    assert.equal(scheduled[0].samples, 7500);

    // Push 3 more bytes + flush => 1 carried + 3 = 4 bytes = 2 samples, zero byte loss
    const three = Buffer.from([10, 0, 20]).toString('base64');
    eng.enqueuePcm24k(three);
    eng.flushPcm();
    assert.equal(scheduled.length, 2);
    assert.equal(scheduled[1].samples, 2);
    assert.ok(scheduled[1].when >= scheduled[0].when);
    eng.destroy();
  } finally {
    global.requestAnimationFrame = origRaf;
    global.AudioContext = origAudioCtx;
    global.window = origWindow;
  }
});

test('Stonic fast voice-first streaming, Live Mic flush & boxcar downsampling, and LiveMouth lifecycle', async () => {
  const html = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
  const appJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'app.js'), 'utf8');
  const audioJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'audio-engine.js'), 'utf8');
  const mainJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'main.js'), 'utf8');

  assert.match(html, /Expressive Stream/);
  assert.match(appJs, /mode === 'live' && !wantsEdgeVoice/);
  assert.match(appJs, /ev\.type === 'turn_complete'[\s\S]{0,120}flushPcm\(\)/);
  assert.match(appJs, /syncPersonaToBackend/);
  assert.match(audioJs, /createScriptProcessor\(2048,\s*1,\s*1\)/);
  assert.match(audioJs, /ratio > 1\.05/);
  assert.match(mainJs, /150000/);

  const lm = new LiveMouthClient();
  const pre = lm.prewarm('', 'Aoede');
  assert.equal(typeof pre?.then, 'function');
  assert.equal(await pre, null);
  assert.doesNotThrow(() => lm.disconnect());

  assert.match(appJs, /tel\.llm_usage/);
  assert.match(appJs, /tel\.mcp_health/);
  assert.match(appJs, /tel\.instincts_count/);
});

test('AetherAudioEngine append mode preserves queued PCM, suspended ctx flushes on resume, and barge-in gates speaker bleed', async () => {
  const scheduled = [];
  let stopCalled = 0;
  let resumeFn = null;
  const origRaf = global.requestAnimationFrame;
  const origAudioCtx = global.AudioContext;
  const origWindow = global.window;
  global.requestAnimationFrame = () => 0;
  global.window = {};
  global.AudioContext = class {
    constructor() {
      this.currentTime = 2.0;
      this.state = 'suspended';
      this.destination = {};
    }
    createAnalyser() { return { fftSize: 256, connect() {}, getByteFrequencyData(b) { b.fill(0); } }; }
    createBuffer(_ch, len, sr) {
      const buf = new Float32Array(len);
      return { duration: len / sr, getChannelData: () => buf };
    }
    decodeAudioData() {
      return Promise.resolve({ duration: 1.5, getChannelData: () => new Float32Array(36000) });
    }
    createBufferSource() {
      const node = {
        buffer: null,
        playbackRate: { value: 1.0 },
        connect() {},
        stop() { stopCalled += 1; },
        onended: null,
        start: (when) => {
          scheduled.push({ when, samples: node.buffer?.duration });
        },
      };
      return node;
    }
    resume() {
      return new Promise((res) => {
        resumeFn = () => {
          this.state = 'running';
          res();
        };
      });
    }
  };

  try {
    const { AetherAudioEngine } = await import(`../renderer/audio-engine.js?v=${Date.now()}`);
    const eng = new AetherAudioEngine();
    const big = Buffer.alloc(16000, 1).toString('base64');
    eng.enqueuePcm24k(big);
    assert.equal(scheduled.length, 0); // Must wait until suspended AudioContext resumes
    assert.equal(typeof resumeFn, 'function');
    resumeFn();
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(scheduled.length, 1);

    const priorCount = scheduled.length;
    const pAppend = eng.playAudioBase64(Buffer.from('fake-mp3').toString('base64'), 'audio/mp3', { append: true });
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(stopCalled, 0); // append:true must NOT stop already-queued segment 0!
    assert.equal(scheduled.length, priorCount + 1);
    assert.ok(scheduled[priorCount].when > scheduled[0].when);
    const activeSrcs = Array.from(eng.activeSources);
    activeSrcs.forEach((s) => s.onended && s.onended());
    await pAppend;

    const liveJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'gemini-live.js'), 'utf8');
    const appJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'app.js'), 'utf8');
    const holoJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'hologram-engine.js'), 'utf8');
    const mainJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'main.js'), 'utf8');
    const kbJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'key-bridge.js'), 'utf8');
    assert.match(liveJs, /setTimeout\(finish,\s*7500\)/);
    assert.match(liveJs, /this\._shouldRotate = true/);
    assert.match(liveJs, /Resuming Gemini Live session/);
    assert.match(appJs, /pollBackend\(\)\.catch/);
    assert.match(appJs, /_speechSerial/);
    assert.match(holoJs, /webglcontextlost/);
    assert.match(holoJs, /webglcontextrestored/);
    assert.match(holoJs, /document\.hidden/);
    assert.match(mainJs, /finally\s*\{[\s\S]*backendChildPid = null/);
    assert.match(kbJs, /migrateLegacyKeyIfSafe/);
    eng.destroy();
  } finally {
    global.requestAnimationFrame = origRaf;
    global.AudioContext = origAudioCtx;
    global.window = origWindow;
  }
});

test('Phone Bridge integration in Electron main, preload, and Settings Phone Link card', () => {
  const html = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
  const appJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'app.js'), 'utf8');
  const mainJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'main.js'), 'utf8');
  const preloadJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'preload.js'), 'utf8');
  const kbJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'key-bridge.js'), 'utf8');

  assert.match(html, /id="open-phone-btn"/);
  assert.match(html, /id="phone-link-card"/);
  assert.match(html, /id="phone-qr-img"/);
  assert.match(html, /id="phone-tailscale-btn"/);
  assert.match(html, /id="phone-autostart-chk"/);
  assert.match(appJs, /refreshPhoneBridge/);
  assert.match(appJs, /phoneActivateTailscale/);
  assert.match(mainJs, /MBA_ALLOW_LAN:\s*'1'/);
  assert.match(mainJs, /MBA_ALLOW_TUNNEL:\s*'1'/);
  assert.match(mainJs, /startPhoneBridge/);
  assert.match(mainJs, /stopPhoneBridgeProcess/);
  assert.match(preloadJs, /phoneStatus:/);
  assert.match(preloadJs, /phoneActivateTailscale:/);
  assert.match(kbJs, /tunnel_key\.json/);
});

test('GeminiLiveSession forwards pilotMode and targetApp to /work/task', async () => {
  const { GeminiLiveSession } = require('../electron/gemini-live');
  const calls = [];
  const session = new GeminiLiveSession({
    bridgeRequestFn: async (method, route, body) => {
      calls.push({ method, route, body });
      return { ok: true, report: 'Done via Desktop Pilot' };
    },
  });
  session.setPilotOptions({ pilotMode: 'dry_run', targetApp: 'WhatsApp.exe' });
  await session._executeToolCall({
    id: 'call-1',
    name: 'execute_pc_or_app_task',
    args: { task: 'Reply hi to Ali' },
  });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, 'POST');
  assert.equal(calls[0].route, '/work/task');
  assert.equal(calls[0].body.text, 'Reply hi to Ali');
  assert.equal(calls[0].body.pilot, true);
  assert.equal(calls[0].body.mode, 'dry_run');
  assert.equal(calls[0].body.targetApp, 'WhatsApp.exe');
});

test('Floating Companion Orb, Popover, Tray, Global Hotkey & Target Overlay wiring', () => {
  const floatHtml = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'floating.html'), 'utf8');
  const floatCss = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'floating.css'), 'utf8');
  const floatJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'floating.js'), 'utf8');
  const overlayHtml = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'overlay.html'), 'utf8');
  const overlayJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'overlay.js'), 'utf8');
  const mainJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'main.js'), 'utf8');
  const preloadJs = fs.readFileSync(path.join(__dirname, '..', 'electron', 'preload.js'), 'utf8');
  const indexHtml = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
  const appJs = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'app.js'), 'utf8');

  assert.match(floatHtml, /id="orb-view"/);
  assert.match(floatHtml, /id="orb-btn"/);
  assert.match(floatHtml, /id="popover-view"/);
  assert.match(floatHtml, /data-pilot-mode="dry_run"/);
  assert.match(floatHtml, /data-pilot-mode="background"/);
  assert.match(floatHtml, /data-pilot-mode="drive"/);
  assert.match(floatHtml, /id="confirm-pill"/);
  assert.match(floatHtml, /id="now-card"/);
  assert.match(floatHtml, /id="steps-list"/);
  assert.match(floatCss, /--orb-energy/);
  assert.match(floatJs, /\/pilot\/run/);
  assert.match(floatJs, /\/pilot\/confirm/);
  assert.match(floatJs, /\/pilot\/stop/);
  assert.match(floatJs, /\/pilot\/elements/);
  assert.match(floatJs, /drag-end/);

  assert.match(overlayHtml, /id="layer"/);
  assert.match(overlayJs, /onOverlayPreview/);
  assert.match(overlayJs, /target-box/);

  assert.match(mainJs, /createAppTray/);
  assert.match(mainJs, /createFloatingWindow/);
  assert.match(mainJs, /createOverlayWindow/);
  assert.match(mainJs, /registerGlobalHotkeys/);
  assert.match(mainJs, /screenToDipPoint/);
  assert.match(mainJs, /aether:float-action/);
  assert.match(mainJs, /aether:overlay-preview/);
  assert.match(preloadJs, /floatAction:/);
  assert.match(preloadJs, /onOverlayPreview:/);
  assert.match(preloadJs, /onFloatCommand:/);

  assert.match(indexHtml, /id="open-float-btn"/);
  assert.match(indexHtml, /id="pilot-mode-select"/);
  assert.match(appJs, /windowControl\('float'\)/);
  assert.match(appJs, /onFloatCommand/);
  assert.match(appJs, /sendVoiceEnergy/);
  assert.match(mainJs, /if \(overlayWindow\.isVisible\(\)\) overlayWindow\.hide\(\)/);
  assert.match(appJs, /if \(st === 'connected' && prev !== 'connected'\)/);
  assert.match(floatJs, /task\.objective \|\| task\.goal/);
  assert.match(floatJs, /task\.startedAt \|\| task\.createdAt/);
  assert.match(floatJs, /task\.report \|\| task\.summary/);
});
