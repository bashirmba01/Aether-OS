import { HologramEngine } from './hologram-engine.js';
import { AetherAudioEngine } from './audio-engine.js';
import { parseCadFile, proceduralCad, normalizeEdges } from './cad-loader.js';
import { FloatingWorkspaces } from './floating-workspaces.js';
import { MatrixHud } from './matrix-hud.js';

const api = window.aetherAPI;

const PERSONA_META = {
  mira: { idx: '01', name: 'MIRA', sub: 'MIRA · Executive Neural Partner', edgeVoice: 'Aoede' },
  apex: { idx: '02', name: 'APEX', sub: 'APEX · Systems & Cyber Architect', edgeVoice: 'Charon' },
  core: { idx: '03', name: 'CORE 0', sub: 'CORE 0 · Autonomous Telemetry Matrix', edgeVoice: 'Kore' },
};

const SETTINGS_KEY = 'aether_os_settings_v1';
const AVATARS_KEY = 'aether_os_avatars_v1';
const DEFAULT_SETTINGS = {
  holoStageMode: 'holo', // 'holo' | 'photo' | 'hybrid'
  zenHud: false,
  holoQuality: 'ultra',
  holoTheme: 'auto',
  holoGlow: 1.25,
  holoSpeed: 1.0,
  holoParallax: 1.0,
  holoAutoRotate: true,
  showOrbitalRing: true,
  voiceMode: 'auto', // 'auto' | 'expressive' | 'edge-tts' | 'live'
  voiceAccent: 'auto',
  voiceRate: 1.05,
  voiceEmotion: '',
  femaleVoice: 'Aoede',
  maleVoice: 'Charon',
  inputDeviceId: '',
  outputDeviceId: '',
};

function loadAvatars() {
  try {
    const raw = JSON.parse(localStorage.getItem(AVATARS_KEY) || '{}');
    return raw && typeof raw === 'object' ? raw : {};
  } catch (_) {
    return {};
  }
}

function loadSettings() {
  try {
    const raw = JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}');
    return { ...DEFAULT_SETTINGS, ...(raw && typeof raw === 'object' ? raw : {}) };
  } catch (_) {
    return { ...DEFAULT_SETTINGS };
  }
}

const state = {
  persona: 'mira',
  liveMicActive: false,
  speakReplies: true,
  attachedFiles: [],
  mirrorMode: 'browser', // 'browser' | 'desktop'
  telemetry: null,
  cards: [],
  seenCardIds: new Set(),
  pendingApproval: null,
  drawerTab: 'pc',
  settings: loadSettings(),
  avatars: loadAvatars(),
  waInCall: false,
  waCallConverseActive: false,
  waLastContact: '',
  eventStreamConnected: false,
  liveTasks: new Map(),
  pilotMode: 'background',
  targetApp: '',
};

// DOM References
const holoCanvas = document.getElementById('holo-canvas');
const waveCanvas = document.getElementById('wave-canvas');
const reticleIdx = document.getElementById('reticle-index');
const reticleName = document.getElementById('reticle-name');
const reticleState = document.getElementById('reticle-state');
const personaSub = document.getElementById('persona-subtitle');
const connBadge = document.getElementById('conn-badge');
const drawerBrainBadge = document.getElementById('drawer-brain-badge');

const feedDock = document.getElementById('feed-dock');
const streamEl = document.getElementById('conversation-stream');
const attachedStrip = document.getElementById('attached-strip');
const promptForm = document.getElementById('prompt-form');
const promptInput = document.getElementById('prompt-input');
const modeSelect = document.getElementById('mode-select');
const micBtn = document.getElementById('mic-btn');
const micLabel = document.getElementById('mic-label');
const ttsBtn = document.getElementById('tts-toggle-btn');

const drawer = document.getElementById('control-drawer');
const drawerToast = document.getElementById('drawer-toast');
const policyDialog = document.getElementById('policy-dialog');

let _lastOrbEnergySentAt = 0;
let _lastOrbEnergyVal = -1;
const audio = new AetherAudioEngine((energy, spectrum) => {
  holo.setAudioEnergy(energy);
  holo.setAudioSpectrum(spectrum);
  matrixHud.setAudio(energy, spectrum);
  document.documentElement.style.setProperty('--voice-energy', Number(energy || 0).toFixed(3));
  const now = performance.now();
  const normE = Number(energy || 0);
  if (now - _lastOrbEnergySentAt >= 45 && (normE > 0.015 || _lastOrbEnergyVal > 0.015)) {
    _lastOrbEnergySentAt = now;
    _lastOrbEnergyVal = normE;
    api.sendVoiceEnergy?.(normE, document.body.dataset.state || 'idle');
  }
});
const holo = new HologramEngine(holoCanvas, waveCanvas);
const matrixHud = new MatrixHud(document.getElementById('core-matrix-hud'), document.getElementById('matrix-fibers'));
const workspaces = new FloatingWorkspaces(document.getElementById('floating-workspaces'), {
  bridge: (method, route, body) => api.bridgeCall(method, route, body),
  onCard: (card) => renderCardIntoStream(card),
  onMessage: (message) => showToast(message),
});

const EMOTION_STATE_MAP = {
  idle: 'CALM',
  listening: 'LISTENING',
  thinking: 'THINKING',
  acting: 'ACTING',
  executing: 'ACTING',
  speaking: 'SPEAKING',
  waiting: 'ALERT',
  waiting_approval: 'ALERT',
  error: 'ERROR',
};

let _lastBackendStatus = '';
function setBackendStatus(status, error = '') {
  const st = String(status || '').toLowerCase();
  const prev = _lastBackendStatus;
  _lastBackendStatus = st;
  matrixHud.setConnected(st === 'connected');
  if (st === 'connected' && prev !== 'connected') {
    queueMicrotask(() => {
      if (typeof refreshSystemMatrix === 'function') refreshSystemMatrix().catch(() => {});
      if (typeof pollBackend === 'function') pollBackend().catch(() => {});
      if (typeof refreshPhoneBridge === 'function') refreshPhoneBridge().catch(() => {});
    });
  }
  if (!connBadge) return;
  connBadge.classList.remove('is-offline', 'is-reconnecting');
  if (st === 'reconnecting') {
    connBadge.classList.add('is-reconnecting');
    connBadge.lastElementChild.textContent = 'RECONNECTING';
    connBadge.title = 'Reconnecting Python agent backend...';
  } else if (st === 'down' || st === 'offline' || st === 'conflict') {
    connBadge.classList.add('is-offline');
    connBadge.lastElementChild.textContent = st === 'conflict' ? 'PORT CONFLICT · Retry' : 'OFFLINE · Restart';
    connBadge.title = error || 'Click to restart Python agent backend';
  } else {
    connBadge.lastElementChild.textContent = 'LINKED';
    connBadge.title = 'Backend supervisor connected (5s /health watchdog active)';
  }
}

function setSystemState(st, label) {
  const key = st || 'idle';
  document.body.setAttribute('data-state', key);
  holo.setState(key);
  matrixHud.setState(key);
  reticleState.textContent = label || 'CORE READY';
  const emoEl = document.getElementById('emotion-label');
  if (emoEl) emoEl.textContent = EMOTION_STATE_MAP[key] || 'CALM';
  drawerBrainBadge.innerHTML = '';
  const d = document.createElement('span');
  d.className = 'dot';
  const s = document.createElement('span');
  s.textContent = label || 'READY';
  drawerBrainBadge.append(d, s);
  api.syncPilotState?.({
    systemState: key,
    systemLabel: label || 'CORE READY',
    liveMicActive: Boolean(state.liveMicActive),
    persona: state.persona,
  });
}

function showToast(msg) {
  const stageToast = document.getElementById('stage-toast');
  stageToast.textContent = String(msg || '');
  stageToast.hidden = !msg;
  if (msg) setTimeout(() => { if (stageToast.textContent === msg) stageToast.hidden = true; }, 5000);
  drawerToast.textContent = String(msg || '');
  drawerToast.hidden = !msg;
  if (msg) {
    setTimeout(() => {
      if (drawerToast.textContent === msg) drawerToast.hidden = true;
    }, 5000);
  }
}

function sanitizeDisplayText(text) {
  return String(text || '')
    .replace(/^\s*(?:\[[^\]]{1,48}\]\s*)+/g, '')
    .replace(/\[(?:warm|soft|happy|gentle|excited|smiling|delighted|laugh|sigh|chuckle|curious|serious)[^\]]{0,40}\]/gi, '')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

function appendMessage(role, text) {
  const row = document.createElement('div');
  row.className = `msg-row ${role === 'user' ? 'user' : 'agent'}`;
  const rLbl = document.createElement('span');
  rLbl.className = 'msg-role';
  rLbl.textContent = role === 'user' ? 'YOU' : PERSONA_META[state.persona].name;
  const bubble = document.createElement('div');
  bubble.className = 'msg-bubble';
  const cleaned = role === 'user' ? String(text || '') : sanitizeDisplayText(text);
  bubble.textContent = cleaned;
  row.append(rLbl, bubble);
  streamEl.appendChild(row);
  streamEl.scrollTop = streamEl.scrollHeight;
  if (role !== 'user') {
    const code = String(text || '').match(/```(?:[\w+-]*)\s*\n([\s\S]*?)```/);
    if (code) workspaces.upsert({ id: `snippet-${Date.now()}`, kind: 'code_result', title: 'CODE WORKSPACE', status: 'done', code: code[1] });
  }
  return bubble;
}

function buildActionCardEl(card) {
  const wrap = document.createElement('article');
  wrap.className = `hud-card ${card.status === 'waiting_approval' ? 'waiting' : ''}`;
  wrap.dataset.cardId = card.id || '';

  const head = document.createElement('div');
  head.className = 'hud-card-head';
  const title = document.createElement('span');
  title.className = 'hud-card-title';
  title.textContent = card.title || 'Action Card';
  const badge = document.createElement('span');
  const isWait = card.status === 'waiting_approval';
  const isDone = card.status === 'sent' || card.status === 'executed';
  badge.className = `hud-card-badge ${isWait ? 'wait' : isDone ? 'done' : ''}`;
  badge.textContent = (isWait ? '⏱ ' : isDone ? '✓ ' : '') + (card.badge || card.status || 'Ready');
  head.append(title, badge);
  wrap.appendChild(head);

  if (card.kind === 'image_result' && card.imagePath) {
    const img = document.createElement('img');
    img.className = 'card-preview-img';
    img.alt = card.prompt || 'Generated design result';
    wrap.appendChild(img);
    api.bridgeCall('GET', '/media/preview?path=' + encodeURIComponent(card.imagePath)).then((r) => {
      if (r && r.ok && r.dataUrl) img.src = r.dataUrl;
    });
    const acts = document.createElement('div');
    acts.className = 'card-actions';
    const cp = document.createElement('button');
    cp.type = 'button';
    cp.className = 'ghost-btn';
    cp.textContent = 'Copy Path';
    cp.onclick = () => api.copyText(card.imagePath);
    acts.appendChild(cp);
    wrap.appendChild(acts);
    return wrap;
  }

  if (card.kind === 'data_table' && Array.isArray(card.columns)) {
    const tw = document.createElement('div');
    tw.className = 'table-wrapper';
    tw.setAttribute('role', 'region');
    tw.setAttribute('tabindex', '0');
    tw.setAttribute('aria-label', card.title || 'Data table');
    const tbl = document.createElement('table');
    const thead = document.createElement('thead');
    const htr = document.createElement('tr');
    card.columns.forEach((c) => {
      const th = document.createElement('th');
      th.textContent = String(c);
      htr.appendChild(th);
    });
    thead.appendChild(htr);
    const tbody = document.createElement('tbody');
    (card.rows || []).forEach((r) => {
      const tr = document.createElement('tr');
      r.forEach((cell, idx) => {
        const td = document.createElement(idx === 0 ? 'th' : 'td');
        td.textContent = String(cell ?? '');
        if (idx > 0 && card.columns[idx]) td.setAttribute('data-label', String(card.columns[idx]));
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    tbl.append(thead, tbody);
    tw.appendChild(tbl);
    wrap.appendChild(tw);
    return wrap;
  }

  // Interactive editable fields (Email / WhatsApp / Calendar / Power Pre-flight card)
  const draftValues = workspaces.draftFor(card);
  (card.fields || []).forEach((f) => {
    if (!(f.key in draftValues)) draftValues[f.key] = f.value || '';
    const row = document.createElement('div');
    row.className = 'card-field';
    const lbl = document.createElement('label');
    lbl.textContent = f.label || f.key;
    row.appendChild(lbl);
    if (f.editable && isWait) {
      const ctrl = document.createElement(f.multiline ? 'textarea' : 'input');
      ctrl.value = draftValues[f.key];
      if (f.multiline) ctrl.rows = 2;
      ctrl.addEventListener('input', (e) => { workspaces.updateDraft(card.id, f.key, e.target.value); });
      row.appendChild(ctrl);
    } else {
      const valDiv = document.createElement('div');
      valDiv.textContent = draftValues[f.key] || '—';
      row.appendChild(valDiv);
    }
    wrap.appendChild(row);
  });

  if (card.result && !isWait) {
    const resEl = document.createElement('div');
    resEl.className = 'msg-bubble';
    resEl.textContent = card.result;
    wrap.appendChild(resEl);
  }

  const acts = document.createElement('div');
  acts.className = 'card-actions';
  if (card.mirrorTarget) {
    const mBtn = document.createElement('button');
    mBtn.type = 'button';
    mBtn.className = 'ghost-btn';
    mBtn.textContent = 'Live Mirror';
    mBtn.onclick = () => openDrawerTab('mirror', card.mirrorTarget === 'desktop' ? 'desktop' : 'browser', card.mirrorUrl);
    acts.appendChild(mBtn);
  }
  if (isWait) {
    const rBtn = document.createElement('button');
    rBtn.type = 'button';
    rBtn.className = 'ghost-btn';
    rBtn.textContent = 'Reject';
    rBtn.onclick = async () => {
      await api.bridgeCall('POST', '/cards/reject', { cardId: card.id });
      await pollBackend();
    };
    const aBtn = document.createElement('button');
    aBtn.type = 'button';
    aBtn.className = 'accent-btn';
    aBtn.textContent = 'Approve & Execute';
    aBtn.onclick = async () => {
      aBtn.disabled = true;
      aBtn.textContent = 'Running...';
      const r = await api.bridgeCall('POST', '/cards/approve', { cardId: card.id, fields: draftValues });
      showToast((r && (r.result || r.error)) || 'Action completed');
      await pollBackend();
    };
    acts.append(rBtn, aBtn);
  }
  if (acts.children.length) wrap.appendChild(acts);
  return wrap;
}

function renderCardIntoStream(card) {
  if (!card || !card.id) return;
  const existing = streamEl.querySelector(`[data-card-id="${CSS.escape(card.id)}"]`);
  const signature = JSON.stringify(card);
  if (existing?._cardSignature === signature) return;
  workspaces.upsert(card);
  const geometry = card.geometry || card.meta?.geometry;
  if (Array.isArray(geometry?.edges)) {
    try {
      holo.setCadGeometry(normalizeEdges(geometry.edges));
      saveSettings({ holoStageMode: 'cad' });
      document.getElementById('cad-detail').textContent = `${card.title || 'Tool geometry'} · spatial preview`;
    } catch (error) { showToast(`Geometry preview: ${error.message}`); }
  }
  const freshEl = buildActionCardEl(card);
  freshEl._cardSignature = signature;
  if (existing) {
    existing.replaceWith(freshEl);
  } else if (!state.seenCardIds.has(card.id)) {
    state.seenCardIds.add(card.id);
    streamEl.appendChild(freshEl);
    streamEl.scrollTop = streamEl.scrollHeight;
  }
}

function saveAvatars() {
  try {
    localStorage.setItem(AVATARS_KEY, JSON.stringify(state.avatars || {}));
  } catch (_) {}
  renderAvatarStage();
}

function renderAvatarStage() {
  const wrap = document.getElementById('avatar-stage-wrap');
  const stageImg = document.getElementById('avatar-stage-img');
  const thumb = document.getElementById('avatar-thumb');
  const lbl = document.getElementById('avatar-status-lbl');
  const avatarUrl = (state.avatars && state.avatars[state.persona]) || '';
  const wantMode = state.settings.holoStageMode || 'holo';
  const showPhoto = Boolean(avatarUrl) && (wantMode === 'photo' || wantMode === 'hybrid');

  document.body.setAttribute('data-stage-mode', showPhoto ? wantMode : ['reactor', 'cad'].includes(wantMode) ? wantMode : 'holo');
  if (wrap && stageImg) {
    if (showPhoto) {
      stageImg.src = avatarUrl;
      wrap.hidden = false;
    } else {
      wrap.hidden = true;
    }
  }
  if (thumb) {
    if (avatarUrl) {
      thumb.src = avatarUrl;
      thumb.hidden = false;
    } else {
      thumb.hidden = true;
    }
  }
  if (lbl) {
    const pName = PERSONA_META[state.persona]?.name || 'MIRA';
    lbl.textContent = avatarUrl
      ? `${showPhoto ? 'Uploaded Portrait Active' : 'Photo Saved (3D Holo Shown)'} for ${pName}`
      : `3D HD Hologram active for ${pName}`;
  }
}

async function compressAvatarFileToDataUrl(file) {
  const rawUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('Failed to read image file'));
    reader.readAsDataURL(file);
  });
  const img = await new Promise((resolve, reject) => {
    const i = new Image();
    i.onload = () => resolve(i);
    i.onerror = () => reject(new Error('Unsupported image format'));
    i.src = rawUrl;
  });
  const maxDim = 720;
  const scale = Math.min(1, maxDim / Math.max(img.width || 1, img.height || 1));
  const w = Math.max(64, Math.round((img.width || maxDim) * scale));
  const h = Math.max(64, Math.round((img.height || maxDim) * scale));
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  c.getContext('2d').drawImage(img, 0, 0, w, h);
  const webp = c.toDataURL('image/webp', 0.9);
  return webp.startsWith('data:image/') ? webp : c.toDataURL('image/jpeg', 0.9);
}

function saveSettings(patch = {}) {
  state.settings = { ...state.settings, ...patch };
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(state.settings));
  } catch (_) {}
  applyStudioSettings();
}

function applyStudioSettings() {
  const s = state.settings;
  const mode = ['reactor', 'cad'].includes(s.holoStageMode) ? s.holoStageMode : 'holo';
  holo.setStageMode(mode);
  document.body.classList.toggle('zen-hud', Boolean(s.zenHud));
  matrixHud.setVisible(!s.zenHud);
  const zenButton = document.getElementById('zen-toggle');
  zenButton.setAttribute('aria-pressed', String(Boolean(s.zenHud)));
  zenButton.textContent = s.zenHud ? 'Exit Zen' : 'Zen HUD';
  document.querySelectorAll('[data-stage]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.stage === mode)));
  document.getElementById('cad-tools').hidden = mode !== 'cad';
  document.getElementById('cad-interaction').hidden = mode !== 'cad';
  document.getElementById('stage-readout').textContent = mode === 'cad' ? '02 CAD / BLUEPRINT INSPECTION' : mode === 'reactor' ? 'REACTOR / LIVE SPECTRAL IRIS' : 'THERMAL CONTOUR / NEURAL LINK';
  if (typeof holo.updateSettings === 'function') {
    holo.updateSettings({
      quality: s.holoQuality,
      theme: s.holoTheme,
      glow: Number(s.holoGlow),
      speed: Number(s.holoSpeed),
      parallax: Number(s.holoParallax),
      autoRotate: Boolean(s.holoAutoRotate),
    });
  }
  const ringEl = document.getElementById('orbital-ring');
  if (ringEl) ringEl.classList.toggle('is-hidden', !s.showOrbitalRing);
  if (typeof audio.setDevices === 'function') {
    audio.setDevices({ inputDeviceId: s.inputDeviceId, outputDeviceId: s.outputDeviceId });
  }
  const syncVal = (id, val, prop = 'value') => {
    const el = document.getElementById(id);
    if (el && el[prop] !== val) el[prop] = val;
  };
  syncVal('holo-stage-mode', s.holoStageMode || 'holo');
  syncVal('holo-quality', s.holoQuality);
  syncVal('holo-theme', s.holoTheme);
  syncVal('holo-glow', String(s.holoGlow));
  syncVal('holo-speed', String(s.holoSpeed));
  syncVal('holo-parallax', String(s.holoParallax));
  syncVal('holo-autorotate', Boolean(s.holoAutoRotate), 'checked');
  syncVal('holo-ring-setting', Boolean(s.showOrbitalRing), 'checked');
  syncVal('voice-mode-select', s.voiceMode);
  syncVal('voice-accent-select', s.voiceAccent || 'auto');
  syncVal('voice-emotion-select', s.voiceEmotion || '');
  syncVal('voice-rate-slider', String(s.voiceRate ?? 1.05));
  syncVal('voice-female-select', s.femaleVoice);
  syncVal('voice-male-select', s.maleVoice);
  const vrLbl = document.getElementById('voice-rate-val');
  if (vrLbl) vrLbl.textContent = `${Number(s.voiceRate ?? 1.05).toFixed(2)}×`;
  if (typeof audio.setPlaybackRate === 'function') {
    audio.setPlaybackRate(Number(s.voiceRate ?? 1.05));
  }
  const gLbl = document.getElementById('holo-glow-val');
  if (gLbl) gLbl.textContent = `${Number(s.holoGlow).toFixed(2)}×`;
  const spLbl = document.getElementById('holo-speed-val');
  if (spLbl) spLbl.textContent = `${Number(s.holoSpeed).toFixed(2)}×`;
  const pLbl = document.getElementById('holo-parallax-val');
  if (pLbl) pLbl.textContent = `${Number(s.holoParallax).toFixed(2)}×`;
  renderAvatarStage();
  if (typeof updateMatrixFiberPaths === 'function') {
    requestAnimationFrame(updateMatrixFiberPaths);
  }
}

function resolvePersonaVoice() {
  if (state.persona === 'mira') return state.settings.femaleVoice || PERSONA_META.mira.edgeVoice;
  if (state.persona === 'apex') return state.settings.maleVoice || PERSONA_META.apex.edgeVoice;
  return PERSONA_META.core.edgeVoice;
}

async function runLiveMouthStream(streamId, raw, clean, voice, emotion, accent, rate) {
  if (typeof api.ttsLiveMouth !== 'function' || typeof api.onTtsChunk !== 'function') {
    return { ok: false };
  }
  let ok = false;
  let engine = 'gemini-3.8-live-mouth';
  const unsub = api.onTtsChunk((ev) => {
    if (!ev || ev.streamId !== streamId) return;
    if (ev.type === 'chunk' && ev.audio) {
      audio.enqueuePcm24k(ev.audio);
      engine = ev.model || engine;
      ok = true;
    }
  });
  try {
    const res = await api.ttsLiveMouth({
      streamId,
      text: raw || clean,
      persona: state.persona,
      voice,
      emotion,
      accent,
      rate,
    });
    if (typeof audio.flushPcm === 'function') audio.flushPcm();
    if (res && res.ok) ok = true;
    if (res && res.model) engine = res.model;
  } catch (_) {
  } finally {
    unsub();
  }
  return { ok, engine };
}

let _speechSerial = 0;

async function speakNeuralText(speechText, forceSpeak = false) {
  if (!forceSpeak && (!state.speakReplies || state.liveMicActive)) return { ok: false, skipped: true };
  if (!forceSpeak && state.settings.voiceMode === 'live') return { ok: false, skipped: true };
  const raw = String(speechText || '').trim().slice(0, 1800);
  const clean = sanitizeDisplayText(raw).slice(0, 1400);
  if (!raw && !clean) return { ok: false, skipped: true };

  const mySerial = ++_speechSerial;
  audio.stopPlayback();
  setSystemState('speaking', 'SPEAKING');
  const voice = resolvePersonaVoice();
  const mode = state.settings.voiceMode || 'auto';
  const wantsEdgeVoice = /-Neural$/i.test(String(voice || ''));
  const provider = (mode === 'edge-tts' || wantsEdgeVoice)
    ? 'edge-tts'
    : mode === 'expressive'
      ? 'expressive'
      : 'auto';
  const emotion = state.settings.voiceEmotion || '';
  const accent = state.settings.voiceAccent || 'auto';
  const rate = Number(state.settings.voiceRate ?? 1.05);
  if (typeof audio.setPlaybackRate === 'function') audio.setPlaybackRate(rate);
  let usedEngine = provider === 'edge-tts' ? 'edge-tts' : 'gemini-3.8-flash-lite-tts';
  let ok = false;

  // 1A. Only when Live Mouth is explicitly prioritized (mode === 'live'), run WebSocket Live Mouth first
  if (mode === 'live' && !wantsEdgeVoice && typeof api.ttsLiveMouth === 'function') {
    const streamId = `lm-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    audio.stopPlayback();
    const lm = await runLiveMouthStream(streamId, raw, clean, voice, emotion, accent, rate);
    if (lm.ok) {
      ok = true;
      usedEngine = lm.engine;
    }
  }

  // 1B. Primary Sub-second REST SSE streaming PCM24k path (Gemini 3.8 Expressive Stream / Edge Neural)
  if (!ok && mySerial === _speechSerial && typeof api.ttsStream === 'function' && typeof api.onTtsChunk === 'function') {
    const streamId = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    audio.stopPlayback();
    let fbPromise = null;
    let unsub = () => {};
    try {
      unsub = api.onTtsChunk((ev) => {
        if (!ev || ev.streamId !== streamId || mySerial !== _speechSerial) return;
        if (ev.type === 'chunk' && ev.audio) {
          audio.enqueuePcm24k(ev.audio);
          usedEngine = ev.model || usedEngine;
          ok = true;
        } else if (ev.type === 'fallback' && ev.audio) {
          usedEngine = ev.engine || ev.provider || 'fallback';
          const shouldAppend = Boolean(ev.append || ok || (audio.activeSources && audio.activeSources.size > 0));
          fbPromise = audio.playAudioBase64(ev.audio, ev.format || 'audio/mp3', { append: shouldAppend }).then((r) => {
            if (r) ok = true;
          });
        }
      });
      const deferToLiveMouth = !wantsEdgeVoice && mode !== 'edge-tts' && mode !== 'live' && typeof api.ttsLiveMouth === 'function';
      const st = await api.ttsStream({ streamId, text: raw || clean, persona: state.persona, provider, voice, emotion, rate, deferFallbackToClient: deferToLiveMouth });
      if (mySerial === _speechSerial && typeof audio.flushPcm === 'function') audio.flushPcm();
      if (mySerial === _speechSerial && fbPromise) await fbPromise;
      if (st && st.ok) ok = true;
      if (st && (st.model || st.provider)) usedEngine = st.model || st.provider;
    } catch (_) {
    } finally {
      unsub();
    }
  }

  // 1C. Automatic LiveMouth WebSocket failover if Expressive SSE stream hits daily quota or network glitch
  if (!ok && mySerial === _speechSerial && !wantsEdgeVoice && mode !== 'edge-tts' && mode !== 'live' && typeof api.ttsLiveMouth === 'function') {
    const streamId = `lm-fb-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    audio.stopPlayback();
    const lm = await runLiveMouthStream(streamId, raw, clean, voice, emotion, accent, rate);
    if (mySerial === _speechSerial && lm.ok) {
      ok = true;
      usedEngine = lm.engine;
    }
  }

  // 2. Non-streaming HTTP fallback (or standalone Chromium preview)
  if (!ok && mySerial === _speechSerial) {
    try {
      const res = await api.bridgeCall('POST', '/tts', {
        text: raw || clean,
        provider,
        voice,
        emotion,
        rate,
        persona: state.persona,
      });
      if (mySerial === _speechSerial && res && res.audio) {
        usedEngine = res.engine || res.provider || usedEngine;
        ok = await audio.playAudioBase64(res.audio, res.format || 'audio/wav');
      }
    } catch (_) {}
  }

  if (!ok && mySerial === _speechSerial && clean) {
    ok = audio.speakBrowserFallback(clean, state.persona);
    if (ok) usedEngine = 'web-speech';
  }

  const remainMs = audio.playCtx ? Math.max(150, (audio.nextPlayTime - audio.playCtx.currentTime) * 1000) : 150;
  setTimeout(() => {
    if (mySerial !== _speechSerial) return;
    setSystemState(state.liveMicActive ? 'listening' : 'idle', state.liveMicActive ? 'LIVE MIC ACTIVE' : 'CORE READY');
  }, Math.min(12000, remainMs));
  return { ok, engine: usedEngine, voice };
}

async function switchPersona(p) {
  if (!PERSONA_META[p]) return;
  state.persona = p;
  document.body.setAttribute('data-persona', p);
  holo.setPersona(p);
  matrixHud.replay();
  const meta = PERSONA_META[p];
  reticleIdx.textContent = meta.idx;
  reticleName.textContent = meta.name;
  personaSub.textContent = meta.sub;
  promptInput.placeholder = `Ask ${meta.name} anything — control PC, Chrome, Gmail, WhatsApp, workflows...`;
  document.querySelectorAll('.persona-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.persona === p);
  });
  const charId = p === 'mira' ? 'soulmate' : p === 'apex' ? 'jarvis' : 'core';
  renderAvatarStage();
  api.syncPilotState?.({ persona: p });
  await api.bridgeCall('POST', '/characters/select', { character_id: charId });
  if (typeof refreshSystemMatrix === 'function') refreshSystemMatrix();
  if (state.liveMicActive) {
    await api.voiceStart(p);
  }
}

// Live Command Execution
async function executePrompt(rawText) {
  let text = String(rawText || '').trim();
  if (!text) return;

  if (state.attachedFiles.length > 0) {
    const up = await api.bridgeCall('POST', '/import-files', { files: state.attachedFiles });
    state.attachedFiles = [];
    renderAttachedFiles();
    if (up && up.ok === false) showToast(up.error || 'File attach failed');
  }

  appendMessage('user', text);

  if (state.liveMicActive && modeSelect.value !== 'fast') {
    setSystemState('thinking', 'LIVE VOICE REASONING');
    const sentLive = await api.voiceSendText(text);
    if (sentLive && sentLive.ok) return;
  }

  const mode = modeSelect.value;
  setSystemState('thinking', 'PROCESSING');

  if (mode === 'chat') {
    const res = await api.bridgeCall('POST', '/ask', { text });
    const reply = res?.reply || res?.error || 'No response received.';
    appendMessage('agent', reply);
    setSystemState('idle', 'CORE READY');
    await speakNeuralText(res?.speechText || reply);
    return;
  }

  const taskPrompt = mode === 'deep' ? `Run deep multi-step autonomous execution: ${text}` : text;
  const res = await api.bridgeCall('POST', '/work/task', {
    text: taskPrompt,
    async: mode === 'deep',
    mode: state.pilotMode,
    targetApp: state.targetApp,
  });
  if (res && Array.isArray(res.cards)) {
    res.cards.forEach(renderCardIntoStream);
  }

  if (mode === 'deep' && res?.status === 'running') {
    appendMessage('agent', `Background autonomous job queued (${res.taskId}). Monitoring live in Control Deck.`);
    setSystemState('executing', 'AUTONOMOUS EXECUTION');
    return;
  }

  const reply = res?.report || res?.result || res?.error || 'Task finished with empty output.';
  appendMessage('agent', reply);
  setSystemState(res?.ok === false ? 'error' : 'idle', res?.ok === false ? 'CHECK RESULT' : 'CORE READY');
  pollBackend().catch(() => {});
  await speakNeuralText(res?.speechText || reply);
}

function renderAttachedFiles() {
  attachedStrip.innerHTML = '';
  attachedStrip.hidden = state.attachedFiles.length === 0;
  state.attachedFiles.forEach((fp, idx) => {
    const chip = document.createElement('span');
    chip.className = 'attach-chip';
    chip.textContent = fp.split(/[\\/]/).pop() + ' ×';
    chip.style.cursor = 'pointer';
    chip.onclick = () => {
      state.attachedFiles.splice(idx, 1);
      renderAttachedFiles();
    };
    attachedStrip.appendChild(chip);
  });
}

// Gemini 3.8 Live Voice Integration
let _liveAssistantBubble = null;
let _liveRawTranscript = '';
api.onVoiceEvent((ev) => {
  if (!ev || !ev.type) return;
  if (ev.type === 'ready') {
    setSystemState('listening', 'LIVE VOICE ARMED');
    _liveAssistantBubble = null;
    _liveRawTranscript = '';
  } else if (ev.type === 'audio_chunk') {
    setSystemState('speaking', 'SPEAKING LIVE');
    audio.enqueuePcm24k(ev.data);
  } else if (ev.type === 'interrupted') {
    audio.stopPlayback();
    setSystemState('listening', 'INTERRUPTED · LISTENING');
  } else if (ev.type === 'input_transcript') {
    appendMessage('user', ev.text);
  } else if (ev.type === 'output_transcript') {
    _liveRawTranscript += String(ev.text || '');
    const clean = sanitizeDisplayText(_liveRawTranscript);
    if (clean) {
      if (!_liveAssistantBubble) _liveAssistantBubble = appendMessage('agent', clean);
      else _liveAssistantBubble.textContent = clean;
      streamEl.scrollTop = streamEl.scrollHeight;
    }
  } else if (ev.type === 'tool_started') {
    setSystemState('executing', `TOOL · ${ev.name}`);
  } else if (ev.type === 'tool_finished') {
    const cards = ev.result?.cards;
    if (Array.isArray(cards)) cards.forEach(renderCardIntoStream);
    pollBackend();
    setSystemState('speaking', 'REPORTING');
  } else if (ev.type === 'turn_complete') {
    if (typeof audio.flushPcm === 'function') audio.flushPcm();
    _liveAssistantBubble = null;
    _liveRawTranscript = '';
    if (state.liveMicActive) setSystemState('listening', 'LISTENING');
  } else if (ev.type === 'status') {
    setSystemState('thinking', ev.detail || String(ev.status || 'SYNCING LIVE').toUpperCase());
  } else if (ev.type === 'error' || ev.type === 'closed') {
    appendMessage('agent', ev.error || 'Gemini Live session ended.');
    stopLiveMic();
  }
});

async function startLiveMic() {
  try {
    if (state.settings.voiceMode === 'neural') {
      saveSettings({ voiceMode: 'auto' });
      showToast('Voice mode switched to Hybrid Live 3.8 + Neural for live mic.');
    }
    setSystemState('thinking', 'CONNECTING LIVE');
    const started = await api.voiceStart({
      persona: state.persona,
      pilotMode: state.pilotMode,
      targetApp: state.targetApp,
    });
    if (!started || !started.ok) {
      setSystemState('error', 'GEMINI KEY NEEDED');
      appendMessage('agent', 'Could not open Gemini 3.8 Live socket — check Gemini Key under Control Deck -> Settings & Holo HD, or use typed chat + Neural TTS voice.');
      return;
    }
    await audio.startMicCapture((b64) => api.voiceSendPcm(b64));
    state.liveMicActive = true;
    micBtn.classList.add('live');
    micLabel.textContent = 'Stop Mic';
    setSystemState('listening', 'LIVE MIC ACTIVE');
    api.syncPilotState?.({ liveMicActive: true });
  } catch (err) {
    stopLiveMic();
    appendMessage('agent', `Mic error: ${err.message}`);
  }
}

async function stopLiveMic() {
  state.liveMicActive = false;
  micBtn.classList.remove('live');
  micLabel.textContent = 'Live Mic';
  audio.stopMicCapture();
  api.voiceAudioEnd();
  await api.voiceStop();
  api.syncPilotState?.({ liveMicActive: false });
  setSystemState('idle', 'CORE READY');
}

// Drawer Management & Subsystems
async function openDrawerTab(tabId, mirrorMode, mirrorUrl) {
  if (!drawer.open) drawer.showModal();
  activateDrawerTab(tabId || 'pc');
  if (tabId === 'mirror') {
    state.mirrorMode = mirrorMode === 'desktop' ? 'desktop' : 'browser';
    if (mirrorUrl) {
      document.getElementById('mirror-url-input').value = mirrorUrl;
      await api.bridgeCall('POST', '/jarvis/browser/open', { url: mirrorUrl });
    }
    await refreshMirror();
  }
}

function activateDrawerTab(tabId) {
  state.drawerTab = tabId;
  document.querySelectorAll('.dtab').forEach((b) => {
    const active = b.dataset.tab === tabId;
    b.classList.toggle('active', active);
    b.setAttribute('aria-selected', String(active));
  });
  document.querySelectorAll('.dpanel').forEach((p) => {
    p.classList.toggle('active', p.dataset.panel === tabId);
  });
  if (tabId === 'pc') refreshPcDeck();
  if (tabId === 'mirror') refreshMirror();
  if (tabId === 'whatsapp') refreshWhatsAppPanel();
  if (tabId === 'memory') refreshMemory();
  if (tabId === 'skills') refreshSkills();
  if (tabId === 'agents') refreshAgentsAndKeys();
  if (tabId === 'settings') refreshSettingsPanel();
}

async function refreshPcDeck() {
  const telPromise = api.bridgeCall('GET', '/system/telemetry').then((tel) => {
    if (tel && tel.ok) {
      state.telemetry = tel;
      document.getElementById('pc-cpu').textContent = (tel.cpu_percent ?? '—') + '%';
      document.getElementById('pc-ram').textContent = (tel.ram_percent ?? '—') + '%';
      document.getElementById('pc-ram-sub').textContent = tel.ram_total_gb ? `${tel.ram_used_gb}/${tel.ram_total_gb} GB` : '';
      document.getElementById('pc-disk').textContent = tel.disks?.[0] ? `${tel.disks[0].drive} ${tel.disks[0].free_gb}G free` : '—';
      document.getElementById('pc-disk-sub').textContent = tel.disks?.[1] ? `${tel.disks[1].drive} ${tel.disks[1].free_gb}G free` : '';
      document.getElementById('pc-power').textContent = tel.battery ? `${tel.battery.percent}%${tel.battery.charging ? ' ⚡' : ''}` : 'AC Desktop';
      document.getElementById('pc-fg').textContent = tel.active_window?.process || '';
      if (typeof tel.volume === 'number') {
        document.getElementById('vol-slider').value = tel.volume;
        document.getElementById('vol-readout').textContent = `${tel.volume}%`;
      }
      if (typeof tel.brightness === 'number') {
        document.getElementById('bright-slider').value = tel.brightness;
        document.getElementById('bright-readout').textContent = `${tel.brightness}%`;
      }
      document.getElementById('mute-btn').textContent = tel.muted ? 'Unmute' : 'Mute';

      const wins = Array.isArray(tel.windows) ? tel.windows : [];
      document.getElementById('win-count').textContent = String(wins.length);
      const wl = document.getElementById('windows-list');
      wl.innerHTML = '';
      wins.slice(0, 10).forEach((w) => {
        const row = document.createElement('div');
        row.className = 'list-row';
        const txt = document.createElement('span');
        txt.className = 'list-row-text';
        txt.textContent = `${w.foreground ? '● ' : ''}${w.title || w.process} (${w.process})`;
        const btns = document.createElement('div');
        btns.className = 'btn-row';
        [
          ['Focus', { action: 'focus_app', app: w.process }, 'ghost-btn'],
          ['Min', { action: 'window_state', app: w.process, state: 'minimize' }, 'ghost-btn'],
          ['Screen', { action: 'switch_monitor', app: w.process, display: 'next' }, 'ghost-btn'],
          ['✕', { action: 'close_window', app: w.process }, 'danger-btn'],
        ].forEach(([lbl, pay, cls]) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = cls;
          b.textContent = lbl;
          b.onclick = () => sysControl(pay);
          btns.appendChild(b);
        });
        row.append(txt, btns);
        wl.appendChild(row);
      });
    }
    return tel;
  });

  const appsPromise = api.bridgeCall('GET', '/system/apps?q=' + encodeURIComponent(document.getElementById('app-filter-input').value || ''));
  const [, appsRes] = await Promise.all([telPromise, appsPromise]);
  if (appsRes && appsRes.ok && Array.isArray(appsRes.apps)) {
    const grid = document.getElementById('apps-chip-grid');
    grid.innerHTML = '';
    appsRes.apps.slice(0, 18).forEach((ap) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'ghost-btn';
      b.textContent = '▶ ' + ap.name;
      b.onclick = () => sysControl({ action: 'launch_app', app: ap.name });
      grid.appendChild(b);
    });
  }
}

async function sysControl(payload) {
  const res = await api.bridgeCall('POST', '/system/control', payload);
  showToast((res && (res.result || res.error)) || 'Control updated');
  await refreshPcDeck();
  await pollBackend();
}

async function refreshMirror() {
  const isDesk = state.mirrorMode === 'desktop';
  document.getElementById('mirror-browser-btn').className = isDesk ? 'ghost-btn' : 'accent-btn';
  document.getElementById('mirror-desktop-btn').className = isDesk ? 'accent-btn' : 'ghost-btn';
  document.getElementById('mirror-nav-row').hidden = isDesk;
  document.getElementById('mirror-type-row').hidden = isDesk;

  const img = document.getElementById('mirror-img');
  const meta = document.getElementById('mirror-meta');
  if (isDesk) {
    const res = await api.bridgeCall('GET', '/desktop/screenshot');
    if (res && res.imageDataUrl) {
      img.src = res.imageDataUrl;
      img.hidden = false;
      meta.textContent = 'PC Window: ' + (res.activeWindow?.title || 'Desktop Capture');
    } else {
      img.hidden = true;
      meta.textContent = res?.error || 'Could not capture PC screen.';
    }
  } else {
    const res = await api.bridgeCall('GET', '/jarvis/browser/state?refresh=1');
    if (res && res.imageDataUrl) {
      img.src = res.imageDataUrl;
      img.hidden = false;
      meta.textContent = `${res.title || 'Jarvis Browser'} — ${res.url || 'about:blank'}`;
      if (res.url && res.url !== 'about:blank') document.getElementById('mirror-url-input').value = res.url;
    } else {
      img.hidden = true;
      meta.textContent = 'Jarvis Browser idle — click Open Gmail or Navigate above.';
    }
  }
}

async function refreshMemory() {
  const res = await api.bridgeCall('GET', '/memory/context');
  const box = document.getElementById('memory-context-view');
  if (res && res.ok) {
    box.textContent = res.context || JSON.stringify(res.facts || {}, null, 2) || 'No memory facts stored yet.';
  } else {
    box.textContent = res?.error || 'Memory unavailable';
  }
}

async function refreshSkills() {
  const res = await api.bridgeCall('GET', '/abilities');
  hydrateAbilityLabels(res);
  const q = (document.getElementById('skill-filter-input').value || '').toLowerCase();
  const listEl = document.getElementById('skills-list');
  listEl.innerHTML = '';
  const abilities = Array.isArray(res?.abilities) ? res.abilities : [];
  const filtered = abilities.filter((a) => !q || String(a.name || '').toLowerCase().includes(q) || String(a.description || '').toLowerCase().includes(q));
  document.getElementById('skill-count-badge').textContent = `${filtered.length} / ${res?.total || abilities.length}`;
  filtered.slice(0, 80).forEach((ab) => {
    const row = document.createElement('div');
    row.className = 'list-row';
    const txt = document.createElement('span');
    txt.className = 'list-row-text';
    txt.title = ab.description || '';
    txt.textContent = `[${ab.category || 'Skill'}] ${ab.name} — ${(ab.description || '').slice(0, 68)}`;
    const btns = document.createElement('div');
    btns.className = 'btn-row';
    const tog = document.createElement('button');
    tog.type = 'button';
    tog.className = ab.enabled === false ? 'warn-btn' : 'ghost-btn';
    tog.textContent = ab.enabled === false ? 'Off' : 'On';
    tog.onclick = async () => {
      await api.bridgeCall('POST', '/abilities/toggle', { id: ab.id, enabled: ab.enabled === false });
      refreshSkills();
    };
    const run = document.createElement('button');
    run.type = 'button';
    run.className = 'accent-btn';
    run.textContent = 'Run';
    run.onclick = () => {
      drawer.close();
      executePrompt(`Use ${ab.name}`);
    };
    btns.append(tog, run);
    row.append(txt, btns);
    listEl.appendChild(row);
  });
}

async function refreshKeyStatuses() {
  const settings = await api.getSettings();
  document.getElementById('gem-status').textContent = settings?.hasGeminiKey ? '✓ Loaded' : 'Missing';
  document.getElementById('or-status').textContent = settings?.hasOpenRouterKey ? '✓ Loaded' : 'Missing';
  document.getElementById('comp-status').textContent = settings?.hasComposioKey ? '✓ Loaded' : 'Optional';
}

async function refreshAgentsAndKeys() {
  const [tasksRes, agRes, brainRes, obsRes, presetsRes, wfRes] = await Promise.all([
    api.bridgeCall('GET', '/work/tasks'),
    api.bridgeCall('GET', '/agents'),
    api.bridgeCall('GET', '/brain-settings'),
    api.bridgeCall('GET', '/obscura/status'),
    api.bridgeCall('GET', '/agents/presets'),
    api.bridgeCall('GET', '/agents/workflows/templates'),
    refreshKeyStatuses(),
  ]);

  // 1. Active AI Brain & Provider Switcher
  const brainBadge = document.getElementById('brain-status-badge');
  const brainGrid = document.getElementById('brain-cards');
  const activeProv = String(brainRes?.active_provider || '').toLowerCase();
  const providers = brainRes?.providers && typeof brainRes.providers === 'object' ? brainRes.providers : {};
  if (brainBadge) {
    const activeInfo = providers[activeProv];
    brainBadge.textContent = activeProv ? `${activeProv.toUpperCase()} · ${activeInfo?.model || 'READY'}` : 'OFFLINE';
    brainBadge.classList.toggle('is-live', Boolean(activeProv));
  }
  if (brainGrid) {
    brainGrid.innerHTML = '';
    const keys = Object.keys(providers);
    if (!keys.length) {
      brainGrid.innerHTML = '<div class="list-row"><span class="list-row-text">Brain settings unavailable.</span></div>';
    }
    keys.forEach((pKey) => {
      const pInfo = providers[pKey] || {};
      const isAct = pKey === activeProv;
      const card = document.createElement('div');
      card.className = `brain-card${isAct ? ' is-active' : ''}`;
      const title = document.createElement('div');
      title.className = 'hud-card-title';
      title.textContent = pInfo.name || pKey.toUpperCase();
      const meta = document.createElement('div');
      meta.className = 'hint-text';
      const hasKey = !pInfo.requires_key || Boolean(pInfo.configured || pInfo.api_key);
      meta.textContent = `${pInfo.model || 'default'} · ${hasKey ? 'Key Ready' : 'Key Missing'}`;
      const row = document.createElement('div');
      row.className = 'btn-row';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = isAct ? 'accent-btn' : 'mini-ghost';
      btn.textContent = isAct ? 'Active Brain' : 'Switch Brain';
      btn.disabled = isAct;
      btn.onclick = async () => {
        btn.disabled = true;
        const r = await api.bridgeCall('POST', '/switch-brain', { provider: pKey });
        showToast(r?.message || r?.error || `Switched to ${pKey.toUpperCase()}`);
        await Promise.all([refreshAgentsAndKeys(), refreshSystemMatrix()]);
      };
      row.appendChild(btn);
      card.append(title, meta, row);
      brainGrid.appendChild(card);
    });
  }

  // 2. Obscura Parallel Browser Telemetry
  const obsBadge = document.getElementById('obscura-status-badge');
  const obsSummary = document.getElementById('obscura-summary');
  if (obsBadge) {
    obsBadge.textContent = obsRes?.running ? `RUNNING (${obsRes.workers || 0} workers)` : (obsRes?.installed ? 'INSTALLED · STANDBY' : 'NOT INSTALLED');
    obsBadge.classList.toggle('is-live', Boolean(obsRes?.installed || obsRes?.running));
  }
  if (obsSummary) {
    obsSummary.textContent = obsRes?.installed
      ? `Version ${obsRes.version || 'ready'} · Binary: ${obsRes.binary || 'detected'}${obsRes.running ? ` · CDP port ${obsRes.port}` : ''}`
      : 'Obscura binary not detected yet; falling back to isolated Chromium agent profiles.';
  }

  // 3. GitHub Agency Role Presets (msitarzewski/agency-agents)
  const pl = document.getElementById('presets-list');
  const presets = Array.isArray(presetsRes?.presets) ? presetsRes.presets : [];
  if (pl) {
    pl.innerHTML = '';
    if (!presets.length) {
      pl.innerHTML = '<div class="list-row"><span class="list-row-text">No agency role presets loaded.</span></div>';
    }
    presets.slice(0, 8).forEach((pr) => {
      const row = document.createElement('div');
      row.className = 'list-row';
      const txt = document.createElement('span');
      txt.className = 'list-row-text';
      txt.textContent = `${pr.name} · ${pr.division || 'agency'} (${(pr.connectors || []).join(', ') || 'general'})`;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'mini-ghost';
      btn.textContent = 'Spawn Agent';
      btn.onclick = async () => {
        btn.disabled = true;
        const r = await api.bridgeCall('POST', '/agents/spawn_preset', { preset_id: pr.id });
        showToast(r?.ok ? `Spawned ${pr.name}` : (r?.error || 'Could not spawn preset'));
        await refreshAgentsAndKeys();
      };
      row.append(txt, btn);
      pl.appendChild(row);
    });
  }

  // 4. Autonomous Workflow Templates
  const wl = document.getElementById('workflows-list');
  const ags = Array.isArray(agRes?.agents) ? agRes.agents : [];
  const wfs = Array.isArray(wfRes?.templates) ? wfRes.templates : [];
  if (wl) {
    wl.innerHTML = '';
    if (!wfs.length) {
      wl.innerHTML = '<div class="list-row"><span class="list-row-text">No workflow templates available.</span></div>';
    }
    wfs.slice(0, 8).forEach((wf) => {
      const row = document.createElement('div');
      row.className = 'list-row';
      const txt = document.createElement('span');
      txt.className = 'list-row-text';
      txt.textContent = `${wf.name} — ${wf.description || ''}`;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'mini-ghost';
      btn.textContent = 'Run Pipeline';
      btn.onclick = async () => {
        btn.disabled = true;
        let aid = ags[0]?.id;
        if (!aid && presets[0]?.id) {
          const spawned = await api.bridgeCall('POST', '/agents/spawn_preset', { preset_id: presets[0].id });
          aid = spawned?.agent?.id || spawned?.id || '';
        }
        if (!aid) {
          showToast('Create or spawn an agent first to run this workflow.');
          btn.disabled = false;
          return;
        }
        const r = await api.bridgeCall('POST', '/agents/workflow', { id: aid, workflow: wf, async: true });
        showToast(r?.ok ? `Started ${wf.name}` : (r?.error || 'Workflow launch failed'));
        await refreshAgentsAndKeys();
      };
      row.append(txt, btn);
      wl.appendChild(row);
    });
  }

  const tl = document.getElementById('tasks-list');
  tl.innerHTML = '';
  const tasks = Array.isArray(tasksRes?.tasks) ? tasksRes.tasks : [];
  if (!tasks.length) {
    tl.innerHTML = '<div class="list-row"><span class="list-row-text">No active background tasks.</span></div>';
  }
  tasks.slice(0, 10).forEach((t) => {
    const row = document.createElement('div');
    row.className = 'list-row';
    const txt = document.createElement('span');
    txt.className = 'list-row-text';
    txt.textContent = `[${t.status}] ${t.objective}`;
    row.appendChild(txt);
    if (t.status === 'running') {
      const stop = document.createElement('button');
      stop.type = 'button';
      stop.className = 'danger-btn';
      stop.textContent = 'Stop';
      stop.onclick = () => api.bridgeCall('POST', '/work/stop', { taskId: t.id }).then(refreshAgentsAndKeys);
      row.appendChild(stop);
    }
    tl.appendChild(row);
  });

  const al = document.getElementById('agents-list');
  al.innerHTML = '';
  if (!ags.length) {
    al.innerHTML = '<div class="list-row"><span class="list-row-text">No isolated browser agent profiles yet.</span></div>';
  }
  ags.slice(0, 8).forEach((a) => {
    const row = document.createElement('div');
    row.className = 'list-row';
    const txt = document.createElement('span');
    txt.className = 'list-row-text';
    txt.textContent = `${a.name} (${a.role || 'Agent'}) · ${(a.runtime && a.runtime.status) || 'idle'}`;
    row.appendChild(txt);
    al.appendChild(row);
  });
}

async function populateAudioDevices() {
  const { inputs, outputs } = await audio.listDevices();
  const inSel = document.getElementById('audio-input-select');
  const outSel = document.getElementById('audio-output-select');
  if (inSel) {
    const curIn = state.settings.inputDeviceId || '';
    inSel.innerHTML = '<option value="">Default System Microphone</option>';
    inputs.forEach((d, i) => {
      const opt = document.createElement('option');
      opt.value = d.deviceId;
      opt.textContent = d.label || `Microphone ${i + 1}`;
      inSel.appendChild(opt);
    });
    inSel.value = curIn;
  }
  if (outSel) {
    const curOut = state.settings.outputDeviceId || '';
    outSel.innerHTML = '<option value="">Default System Speaker</option>';
    outputs.forEach((d, i) => {
      const opt = document.createElement('option');
      opt.value = d.deviceId;
      opt.textContent = d.label || `Speaker / Audio Output ${i + 1}`;
      outSel.appendChild(opt);
    });
    outSel.value = curOut;
  }
}

async function refreshPhoneBridge(stOverride = null) {
  const st = stOverride || (typeof api.phoneStatus === 'function' ? await api.phoneStatus().catch(() => null) : null);
  if (!st) return;
  const topBtn = document.getElementById('open-phone-btn');
  const badge = document.getElementById('phone-status-badge');
  const detail = document.getElementById('phone-status-detail');
  const urlInp = document.getElementById('phone-best-url');
  const qrImg = document.getElementById('phone-qr-img');
  const autoChk = document.getElementById('phone-autostart-chk');
  const customUrlInp = document.getElementById('phone-tunnel-url');

  if (topBtn) {
    topBtn.textContent = st.phoneConnected ? '📱 Phone Linked' : (st.publicUrl ? '📱 Phone Live' : '📱 Phone');
    topBtn.classList.toggle('is-live', Boolean(st.phoneConnected || st.publicUrl));
  }
  if (badge) {
    badge.textContent = st.phoneConnected
      ? 'PHONE CONNECTED'
      : (st.permanent ? 'PERMANENT HTTPS LIVE' : (st.publicUrl ? 'HTTPS BRIDGE LIVE' : (st.lanUrl ? 'LAN READY' : 'STARTING...')));
    badge.classList.toggle('is-live', Boolean(st.phoneConnected || st.publicUrl || st.lanUrl));
  }
  if (detail) {
    if (st.phoneConnected) {
      detail.textContent = `Phone active (${st.lastPingAgeSec ?? 0}s ago) via ${st.mode || 'bridge'}. Camera, Live Voice Call & PC Control ready.`;
    } else if (st.permanent && st.publicUrl) {
      detail.textContent = `Permanent Zero-QR HTTPS (${st.mode}) active at ${st.publicUrl}. Open saved Phone app directly anytime.`;
    } else if (st.publicUrl) {
      detail.textContent = `Auto-started ${st.mode} HTTPS bridge. Scan once & install PWA (for zero repeat QR on restart, enable Tailscale or Cloudflare Token below).`;
    } else if (st.error) {
      detail.textContent = `${st.error}${st.lanUrl ? ` · LAN URL ready: ${st.lanUrl}` : ''}`;
    }
  }
  if (urlInp && st.bestUrl) urlInp.value = st.bestUrl;
  if (autoChk) autoChk.checked = st.autoStart !== false;
  if (customUrlInp && st.customPublicUrl && !customUrlInp.value) customUrlInp.value = st.customPublicUrl;
  if (qrImg && st.bestUrl) {
    qrImg.src = `http://127.0.0.1:8765/qr?base=${encodeURIComponent(st.publicUrl || '')}&t=${Date.now()}`;
    qrImg.hidden = false;
  }
}

async function refreshSettingsPanel() {
  applyStudioSettings();
  await Promise.all([populateAudioDevices(), refreshKeyStatuses(), refreshTwilioAndGmail(), refreshPhoneBridge()]);
}

function renderCallUi(statusInfo = null) {
  const bar = document.getElementById('wa-call-bar');
  const barText = document.getElementById('wa-call-status-text');
  const panelStatus = document.getElementById('wa-panel-call-status');
  const barConverseBtn = document.getElementById('wa-call-converse-btn');
  const panelConverseBtn = document.getElementById('wa-converse-toggle-btn');

  const inCall = Boolean(state.waInCall);
  const label = statusInfo?.titles?.find(Boolean)
    || (state.waLastContact ? `WhatsApp Call · ${state.waLastContact}` : (inCall ? 'WhatsApp Call Active' : 'No Active Call'));

  if (bar) bar.hidden = !(inCall || state.waCallConverseActive);
  if (barText) {
    barText.textContent = inCall
      ? `${label}${state.waCallConverseActive ? ' · AI Converse ON' : ''}`
      : 'Call Converse AI Armed';
  }
  if (panelStatus) {
    panelStatus.textContent = inCall ? `LIVE · ${label}` : 'No Active Call';
    panelStatus.style.color = inCall ? 'var(--ok)' : 'var(--text-muted)';
  }
  const convLabel = `Call Converse AI: ${state.waCallConverseActive ? 'ON' : 'OFF'}`;
  if (barConverseBtn) {
    barConverseBtn.textContent = convLabel;
    barConverseBtn.className = state.waCallConverseActive ? 'accent-btn' : 'mini-ghost';
  }
  if (panelConverseBtn) {
    panelConverseBtn.textContent = state.waCallConverseActive ? 'Disarm Call Converse AI' : 'Arm Call Converse AI';
  }
}

async function pollCallStatus() {
  const st = await api.bridgeCall('GET', '/whatsapp/call/status');
  if (st && st.ok) {
    state.waInCall = Boolean(st.in_call);
    renderCallUi(st);
  }
  return st;
}

async function refreshTwilioAndGmail() {
  const [twRes, gmRes] = await Promise.allSettled([
    api.bridgeCall('GET', '/twilio/status'),
    api.bridgeCall('GET', '/gmail/status'),
  ]);
  const tw = twRes.status === 'fulfilled' ? twRes.value : null;
  const gm = gmRes.status === 'fulfilled' ? gmRes.value : null;

  const twBadge = document.getElementById('twilio-status-badge');
  if (twBadge) {
    twBadge.textContent = tw?.configured
      ? `READY (${tw.from_number_masked || 'Twilio'})`
      : (tw?.package_installed ? 'STANDBY (Set Env Vars)' : 'PKG MISSING');
    twBadge.classList.toggle('is-live', Boolean(tw?.configured));
  }
  const twList = document.getElementById('twilio-calls-list');
  if (twList) {
    twList.innerHTML = '';
    const calls = Array.isArray(tw?.recent_calls) ? tw.recent_calls : [];
    if (!calls.length) {
      twList.innerHTML = '<div class="list-row"><span class="list-row-text">No Twilio phone calls recorded yet.</span></div>';
    }
    calls.slice(0, 6).forEach((c) => {
      const row = document.createElement('div');
      row.className = 'list-row';
      const txt = document.createElement('span');
      txt.className = 'list-row-text';
      txt.textContent = `[${c.direction || 'out'}] ${c.to || c.from || ''} · ${c.status || 'queued'}`;
      row.appendChild(txt);
      twList.appendChild(row);
    });
  }

  const gmBadge = document.getElementById('gmail-status-badge');
  const gmDetail = document.getElementById('gmail-status-detail');
  if (gmBadge) {
    gmBadge.textContent = gm?.oauth_configured
      ? 'OAUTH READY'
      : (gm?.composio_connected ? 'COMPOSIO LINKED' : 'STANDBY (Setup Needed)');
    gmBadge.classList.toggle('is-live', Boolean(gm?.connected));
  }
  if (gmDetail) {
    if (gm?.oauth_configured) {
      gmDetail.textContent = `Gmail OAuth 2.0 ready (${gm.token_exists ? 'token active' : 'client secrets loaded — click Verify to complete browser sign-in'}).`;
    } else if (gm?.composio_connected) {
      const acct = gm.composio_email || gm.composio_name || 'Composio Gmail';
      gmDetail.textContent = `Connected via Composio (${acct}${gm.composio_via ? ` · ${gm.composio_via}` : ''}). Click Switch / Disconnect Gmail to link a different Gmail account, or set Google Cloud OAuth credentials for direct OAuth.`;
    } else {
      gmDetail.textContent = gm?.setup_hint || 'Set GMAIL_OAUTH_CLIENT_SECRETS or use Composio/Live Mirror.';
    }
  }
  return { tw, gm };
}

async function refreshWhatsAppPanel() {
  const [, apRes] = await Promise.all([
    pollCallStatus(),
    api.bridgeCall('GET', '/whatsapp/autopilot'),
    refreshTwilioAndGmail(),
  ]);
  if (apRes && apRes.ok !== false) {
    document.getElementById('wa-autopilot-enabled').checked = Boolean(apRes.enabled);
    document.getElementById('wa-autopilot-persona').value = apRes.persona_prompt || apRes.persona_rules || '';
    const contacts = Array.isArray(apRes.allowed_contacts) ? apRes.allowed_contacts.join(', ') : '';
    document.getElementById('wa-autopilot-contacts').value = contacts;
    const badge = document.getElementById('wa-autopilot-status');
    const repCnt = Number(apRes.runtime?.replied_count || 0);
    badge.textContent = apRes.enabled ? `Active (${repCnt} replied)` : 'Inactive';
    badge.style.color = apRes.enabled ? 'var(--ok)' : 'var(--text-muted)';
  }
}

async function startWhatsAppCall(video = false) {
  const contact = document.getElementById('wa-contact').value.trim();
  const topic = document.getElementById('wa-message').value.trim();
  if (!contact) {
    showToast('Enter a contact name or phone number first.');
    return;
  }
  state.waLastContact = contact;
  showToast(`Dialing WhatsApp ${video ? 'video' : 'voice'} call to ${contact}...`);
  const res = await api.bridgeCall('POST', '/whatsapp/call', { contact, video });
  showToast(res?.result || res?.error || 'Call request dispatched');
  if (res && res.ok) {
    state.waInCall = true;
    renderCallUi();
    appendMessage('agent', `${video ? 'Video' : 'Voice'} call placed to ${contact}.${topic ? ` Topic: ${topic}` : ''}`);
    if (state.waCallConverseActive && state.liveMicActive && topic) {
      api.voiceSendText(`WhatsApp call just started with ${contact}. Keep conversation natural about: ${topic}`);
    }
    setTimeout(pollCallStatus, 2200);
  }
}

async function endWhatsAppCall() {
  const res = await api.bridgeCall('POST', '/whatsapp/call/end', {});
  state.waInCall = false;
  renderCallUi();
  showToast(res?.result || res?.error || 'Call end attempted.');
}

async function toggleCallConverse() {
  state.waCallConverseActive = !state.waCallConverseActive;
  if (state.waCallConverseActive) {
    state.speakReplies = true;
    ttsBtn.classList.add('active');
    if (state.settings.voiceMode !== 'neural' && !state.liveMicActive) {
      await startLiveMic();
    }
    const contact = document.getElementById('wa-contact')?.value.trim();
    const topic = document.getElementById('wa-message')?.value.trim();
    if (state.liveMicActive && (contact || topic)) {
      api.voiceSendText(`Call Converse mode is active${contact ? ` for ${contact}` : ''}${topic ? ` regarding: ${topic}` : ''}. Speak briefly and naturally like on a live phone call.`);
    }
    showToast('Call Converse AI armed — responses speak via selected output device.');
  } else {
    if (state.liveMicActive) await stopLiveMic();
    showToast('Call Converse AI disarmed.');
  }
  renderCallUi();
}

let _callPollTick = 0;
function applyTaskUpdates(tasks) {
  for (const task of tasks) state.liveTasks.set(task.id, task);
  const pending = tasks.find((t) => t.status === 'running' && t.approval);
  if (pending && (!state.pendingApproval || state.pendingApproval.approval.id !== pending.approval.id)) {
    state.pendingApproval = pending;
    document.getElementById('policy-reason').textContent = `${pending.approval.tool} — ${pending.approval.reason}`;
    document.getElementById('policy-detail').textContent = pending.approval.detail || '';
    if (!document.hidden && !policyDialog.open) policyDialog.showModal();
  }
}

function syncPilotUiFromState(p = {}) {
  if (p.mode) state.pilotMode = p.mode;
  if (p.targetApp !== undefined) state.targetApp = String(p.targetApp || '');
  const sel = document.getElementById('pilot-mode-select');
  if (sel && p.mode && Array.from(sel.options).some((o) => o.value === p.mode)) {
    sel.value = p.mode;
  }
}

function handleBackendEvent(event) {
  if (!event?.type) return;
  if (event.resync) pollBackend();
  if (event.type === 'stream_status') {
    // A legacy /events stream sends only heartbeats. Poll until a real snapshot arrives.
    if (!event.connected) state.eventStreamConnected = false;
    return;
  }
  if (event.type === 'snapshot') {
    state.eventStreamConnected = true;
    (event.feed?.cards || []).slice().reverse().forEach(renderCardIntoStream);
    applyTaskUpdates(event.tasks || []);
    if (event.pilot) syncPilotUiFromState(event.pilot);
    if (event.feed?.brain) handleBackendEvent({ type: 'brain_state', brain: event.feed.brain });
  } else if (event.type === 'pilot_mode') {
    syncPilotUiFromState(event);
  } else if (event.type === 'pilot_halted') {
    if (policyDialog.open) policyDialog.close();
    state.pendingApproval = null;
    setSystemState('idle', 'HALTED (ESC×2)');
  } else if (event.type === 'card_created' || event.type === 'card_updated') {
    renderCardIntoStream(event.card);
  } else if (event.type === 'emotion') {
    document.getElementById('emotion-label').textContent = String(event.emotion || 'calm').toUpperCase();
    if (/^#[0-9a-f]{6}$/i.test(event.colour || '')) document.documentElement.style.setProperty('--emotion-color', event.colour);
  } else if (event.type === 'brain_state') {
    if (!state.liveMicActive && document.body.dataset.state !== 'speaking') setSystemState(event.brain?.state, event.brain?.label);
  } else if (event.type === 'task_progress') {
    applyTaskUpdates([event.task]);
    if (!state.liveMicActive) setSystemState(event.task.status === 'running' ? 'executing' : event.task.status === 'failed' ? 'error' : 'idle', event.task.activity);
  } else if (event.type === 'twilio_call_status' || event.type === 'channel_changed') {
    refreshTwilioAndGmail();
    if (event.channel === 'whatsapp') pollCallStatus();
  }
}
const unsubscribeBackendEvents = api.onBackendEvent?.(handleBackendEvent);
const unsubscribePilotState = api.onPilotState?.(syncPilotUiFromState);
const unsubscribeWakeEvents = api.onWakeEvent?.((ev) => {
  if (!ev?.kind) return;
  if (ev.kind === 'wake') audio.playChime('on');
  else if (ev.kind === 'stop' || ev.kind === 'sleep') audio.playChime('off');
  if (ev.message && (ev.kind === 'error' || ev.kind === 'wake' || (ev.kind === 'status' && ev.state === 'armed'))) {
    showToast(ev.message);
  }
});
const unsubscribeFloatCmd = api.onFloatCommand?.(async (cmd) => {
  if (!cmd?.command) return;
  if (cmd.command === 'voice-toggle') {
    if (state.liveMicActive) {
      await stopLiveMic();
    } else {
      if (cmd.fromWake) audio.playChime('on');
      await startLiveMic();
    }
  } else if (cmd.command === 'voice-stop') {
    if (state.liveMicActive) {
      audio.playChime('off');
      await stopLiveMic();
    }
  } else if (cmd.command === 'open-drawer') {
    await openDrawerTab(cmd.tab || 'pc');
  } else if (cmd.command === 'run-prompt' && cmd.text) {
    if (cmd.mode) state.pilotMode = cmd.mode;
    if (cmd.targetApp !== undefined) state.targetApp = cmd.targetApp;
    await executePrompt(cmd.text);
  }
});
window.addEventListener('beforeunload', () => {
  unsubscribeBackendEvents?.();
  unsubscribePilotState?.();
  unsubscribeWakeEvents?.();
  unsubscribeFloatCmd?.();
  audio.destroy();
  holo.destroy();
  workspaces.destroy();
  matrixHud.destroy();
});
// Background Poll: Feed Cards, Policy Gates, Telemetry Pill
async function pollBackend() {
  const [feedRes, taskRes] = await Promise.all([
    api.bridgeCall('GET', '/ui/feed?limit=15'),
    api.bridgeCall('GET', '/work/tasks'),
  ]);
  const online = Boolean(feedRes && feedRes.ok);

  if (online && Array.isArray(feedRes.cards)) {
    feedRes.cards.slice().reverse().forEach(renderCardIntoStream);
  }

  _callPollTick += 1;
  if (online && _callPollTick % 2 === 0 && (state.waInCall || state.drawerTab === 'whatsapp' || state.waCallConverseActive)) {
    pollCallStatus();
  }

  const tasks = Array.isArray(taskRes?.tasks) ? taskRes.tasks : [];
  applyTaskUpdates(tasks);
}

function hydrateAbilityLabels(abilities, fallbackTotal = 0) {
  const total = Number(abilities?.total ?? fallbackTotal);
  document.querySelectorAll('[data-ability-count]').forEach((el) => {
    el.textContent = Number.isFinite(total) && total > 0 ? `${total} ABILITIES` : 'ABILITIES · OFFLINE';
  });
}

function setOrbitNodeState(nodeKey, status, tooltip = '') {
  const node = document.querySelector(`.orbit-node[data-node="${nodeKey}"]`);
  if (!node) return;
  node.classList.remove('is-live', 'is-standby', 'is-offline');
  if (status === 'live') node.classList.add('is-live');
  else if (status === 'standby') node.classList.add('is-standby');
  else if (status === 'offline') node.classList.add('is-offline');
  if (tooltip) node.title = tooltip;
}

function setMatrixBadge(elId, stateName, text) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.textContent = text;
  el.classList.remove('is-live', 'is-standby', 'is-offline');
  el.classList.add(`is-${stateName}`);
}

function updateMatrixFiberPaths() {
  matrixHud.updateLinks();
}

async function refreshSystemMatrix() {
  const [telRes, brainRes, abRes, waRes, waCallRes, brRes, gmRes, twRes] = await Promise.allSettled([
    api.bridgeCall('GET', '/system/telemetry'),
    api.bridgeCall('GET', '/brain-settings'),
    api.bridgeCall('GET', '/abilities'),
    api.bridgeCall('GET', '/whatsapp/status'),
    api.bridgeCall('GET', '/whatsapp/call/status'),
    api.bridgeCall('GET', '/jarvis/browser/state'),
    api.bridgeCall('GET', '/gmail/status'),
    api.bridgeCall('GET', '/twilio/status'),
  ]);
  const tel = telRes.status === 'fulfilled' ? telRes.value : null;
  const brain = brainRes.status === 'fulfilled' ? brainRes.value : null;
  const ab = abRes.status === 'fulfilled' ? abRes.value : null;
  const waStatus = waRes.status === 'fulfilled' ? waRes.value : null;
  const waCall = waCallRes.status === 'fulfilled' ? waCallRes.value : null;
  const brState = brRes.status === 'fulfilled' ? brRes.value : null;
  const gmStatus = gmRes.status === 'fulfilled' ? gmRes.value : null;
  const twStatus = twRes.status === 'fulfilled' ? twRes.value : null;
  hydrateAbilityLabels(ab, tel?.abilities_total);
  matrixHud.updateTelemetry(tel, ab);

  if (!tel || !tel.ok) {
    setMatrixBadge('matrix-sys-badge', 'offline', 'OFFLINE');
    ['browser', 'skills', 'pc', 'gmail', 'whatsapp', 'memory'].forEach((k) => {
      setOrbitNodeState(k, 'offline', 'Backend offline — awaiting connection');
    });
    updateMatrixFiberPaths();
    return;
  }

  state.telemetry = tel;
  document.getElementById('tele-cpu').textContent = `CPU ${tel.cpu_percent ?? '—'}%`;
  document.getElementById('tele-ram').textContent = `RAM ${tel.ram_percent ?? '—'}%`;
  document.getElementById('tele-vol').textContent = `VOL ${tel.volume ?? '—'}%`;
  const usage = tel.llm_usage || {};
  const totTok = Number(usage.input_tokens || 0) + Number(usage.output_tokens || 0);
  const usd = Number(usage.estimated_usd || 0);
  const mcpBadMap = (tel.mcp_health && tel.mcp_health.backed_off) ? tel.mcp_health.backed_off : {};
  const mcpBad = Object.keys(mcpBadMap).length;
  const telePill = document.getElementById('telemetry-pill');
  if (telePill) {
    telePill.title = `PC Control · ${totTok} session tokens ($${usd.toFixed(4)}) · ${Number(tel.instincts_count || 0)} instincts · ${mcpBad > 0 ? `${mcpBad} MCP backoff` : 'MCP OK'}`;
  }

  // 1. PC Hardware Node + SYSTEM CORE Card
  setOrbitNodeState('pc', 'live', `CPU ${tel.cpu_percent ?? 0}% · RAM ${tel.ram_percent ?? 0}% · Volume ${tel.volume ?? 0}%`);
  setMatrixBadge('matrix-sys-badge', 'live', 'ONLINE');
  const sysDetail = document.getElementById('matrix-sys-detail');
  if (sysDetail) {
    const winN = Array.isArray(tel.windows) ? tel.windows.length : 0;
    sysDetail.textContent = `CPU ${tel.cpu_percent ?? 0}% · RAM ${tel.ram_percent ?? 0}% · ${winN} Windows · ${tel.running_tasks || 0} Jobs`;
  }

  // 2. Hybrid Memory Node + NEURAL MEMORY Card
  const facts = Number(tel.memory_facts ?? 0);
  const notesN = Number(tel.notesCount ?? 0);
  const instN = Number(tel.instincts_count ?? 0);
  setOrbitNodeState('memory', 'live', `Hybrid Memory FTS5 + Vault online (${facts} facts · ${instN} instincts)`);
  setMatrixBadge('matrix-mem-badge', 'live', `${facts || 'HYBRID'} FACTS`);
  const memDetail = document.getElementById('matrix-mem-detail');
  if (memDetail) memDetail.textContent = `FTS5 · ${facts} facts · ${instN} instincts · ${notesN} notes`;
  const memBar = document.getElementById('matrix-mem-bar');
  if (memBar) memBar.style.width = `${Math.max(48, Math.min(100, 50 + facts))}%`;

  // 3. Skills & Abilities Node + SKILL MATRIX Card
  const totalSkills = Number(ab?.total || tel.abilities_total || 0);
  const enabledSkills = Number((ab?.total ? ab.total - (ab.disabled_count || 0) : 0) || tel.abilities_enabled || totalSkills);
  const skillsNodeLabel = document.querySelector('.orbit-node[data-node="skills"] span:last-child');
  if (skillsNodeLabel && totalSkills > 0) skillsNodeLabel.textContent = `${totalSkills} ABILITIES`;
  setOrbitNodeState('skills', totalSkills > 0 ? 'live' : 'standby', `${enabledSkills}/${totalSkills} abilities enabled across PC, Browser, SEO, Security & GitHub`);
  setMatrixBadge('matrix-skill-badge', mcpBad > 0 ? 'standby' : (totalSkills > 0 ? 'live' : 'standby'), totalSkills > 0 ? `${totalSkills} READY` : 'STANDBY');
  const skillDetail = document.getElementById('matrix-skill-detail');
  if (skillDetail) {
    const connN = Number(tel.connected_count || 0);
    skillDetail.textContent = mcpBad > 0
      ? `Built-ins ${enabledSkills} · ${connN} Cloud · ${mcpBad} MCP backoff`
      : `Built-ins ${enabledSkills} · ${connN} Cloud · MCP Ready`;
  }

  // 4. PERSONA & BRAIN Card
  const activeProv = String(brain?.active_provider || tel.provider || 'gemini').toUpperCase();
  const activeModel = brain?.providers?.[String(brain?.active_provider || '').toLowerCase()]?.model || 'gemini-3.5-flash-lite';
  const brainReady = Boolean(brain?.active_provider || tel.ok);
  setMatrixBadge('matrix-brain-badge', brainReady ? 'live' : 'standby', `${activeProv} · LIVE`);
  const brainDetail = document.getElementById('matrix-brain-detail');
  if (brainDetail) {
    const pName = PERSONA_META[state.persona]?.name || 'MIRA';
    const tokLabel = totTok > 0
      ? ` · ${totTok >= 1000 ? `${(totTok / 1000).toFixed(1)}k` : totTok} tok ($${usd.toFixed(4)})`
      : ' · 3.8 Live Lahja';
    brainDetail.textContent = `${pName} · ${activeModel}${tokLabel}`;
  }

  // 5. BROWSER & MIRROR Node
  const obsOk = Boolean(tel.obscura?.installed || tel.obscura?.running);
  const brReady = Boolean(obsOk || brState?.ok || Number(tel.browsers_count || 0) > 0);
  setOrbitNodeState('browser', brReady ? 'live' : 'standby', obsOk
    ? `Obscura ${tel.obscura?.version || 'ready'} + Live Chrome Mirror active`
    : 'Live Chrome Mirror ready');

  // 6. GMAIL & COMMS Node (live when OAuth, Composio, or Gmail web tab connected)
  const connApps = Array.isArray(tel.connected_apps) ? tel.connected_apps : [];
  const winBlob = `${brState?.url || ''} ${tel.active_window?.title || ''} ${(tel.windows || []).join(' ')}`;
  const gmailLive = Boolean(gmStatus?.connected) || connApps.some((s) => /gmail|google/i.test(String(s))) || /gmail|mail\.google\.com/i.test(winBlob);
  setOrbitNodeState('gmail', gmailLive ? 'live' : 'standby', gmailLive
    ? 'Gmail & Comms connected (OAuth / Browser ready)'
    : 'Gmail standby — click to open Gmail in Browser or configure OAuth in Settings');

  // 7. WHATSAPP & CALLS Node (live when WA Bridge/Desktop/Cloud OR Twilio Voice configured)
  const waDesktopTitles = Array.isArray(waCall?.titles) ? waCall.titles : [];
  const twLive = Boolean(twStatus?.configured);
  const waLive = Boolean(waStatus?.connected || waCall?.in_call || waDesktopTitles.length > 0 || /whatsapp/i.test(winBlob) || twLive);
  setOrbitNodeState('whatsapp', waLive ? 'live' : 'standby', waLive
    ? (waCall?.in_call ? 'WhatsApp Call Active + Auto-Converse ready' : (twLive ? 'WhatsApp & Twilio Voice Calling ready' : 'WhatsApp connected & ready for messages/calls'))
    : 'WhatsApp & Twilio standby — open WhatsApp Desktop or set Twilio env vars');

  requestAnimationFrame(updateMatrixFiberPaths);
}

async function pollTelemetryPill() {
  await refreshSystemMatrix();
}

// Event Bindings
document.querySelectorAll('.persona-btn').forEach((btn) => {
  btn.addEventListener('click', () => switchPersona(btn.dataset.persona));
});
document.querySelectorAll('.win-controls button').forEach((btn) => {
  btn.addEventListener('click', () => api.windowControl(btn.dataset.win));
});
document.getElementById('telemetry-pill').addEventListener('click', () => openDrawerTab('pc'));
document.getElementById('open-phone-btn')?.addEventListener('click', async () => {
  await openDrawerTab('settings');
  document.getElementById('phone-link-card')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
});
document.getElementById('open-wa-btn').addEventListener('click', () => openDrawerTab('whatsapp'));
document.getElementById('open-float-btn')?.addEventListener('click', () => api.windowControl('float'));
document.getElementById('pilot-mode-select')?.addEventListener('change', (e) => {
  state.pilotMode = e.target.value;
  api.floatAction?.('mode-set', { mode: state.pilotMode, targetApp: state.targetApp });
});
document.getElementById('open-deck-btn').addEventListener('click', () => openDrawerTab('pc'));
document.getElementById('toggle-ring-btn').addEventListener('click', () => {
  saveSettings({ showOrbitalRing: !state.settings.showOrbitalRing });
});
document.querySelectorAll('.orbit-node').forEach((node) => {
  node.addEventListener('click', () => {
    if (node.dataset.drawer) openDrawerTab(node.dataset.drawer);
    else if (node.dataset.prompt) executePrompt(node.dataset.prompt);
  });
});

document.getElementById('toggle-feed-btn').addEventListener('click', (e) => {
  feedDock.classList.toggle('is-compact');
  e.target.textContent = feedDock.classList.contains('is-compact') ? 'Expand' : 'Compact';
});
document.getElementById('clear-feed-btn').addEventListener('click', () => {
  streamEl.innerHTML = '';
  state.seenCardIds.clear();
});

document.getElementById('attach-btn').addEventListener('click', async () => {
  const picks = await api.pickFiles();
  if (Array.isArray(picks) && picks.length) {
    state.attachedFiles.push(...picks);
    renderAttachedFiles();
  }
});

ttsBtn.addEventListener('click', () => {
  state.speakReplies = !state.speakReplies;
  ttsBtn.classList.toggle('active', state.speakReplies);
  if (!state.speakReplies) audio.stopPlayback();
});

micBtn.addEventListener('click', () => {
  if (state.liveMicActive) stopLiveMic();
  else startLiveMic();
});

promptForm.addEventListener('submit', (e) => {
  e.preventDefault();
  const val = promptInput.value.trim();
  if (!val) return;
  promptInput.value = '';
  executePrompt(val);
});

document.getElementById('drawer-close-btn').addEventListener('click', () => drawer.close());
drawer.addEventListener('click', (e) => {
  if (e.target === drawer) drawer.close();
});
drawer.addEventListener('close', () => { drawer.returnValue = ''; });

document.querySelectorAll('.dtab').forEach((btn) => {
  btn.addEventListener('click', () => activateDrawerTab(btn.dataset.tab));
});

policyDialog.addEventListener('close', async () => {
  const choice = policyDialog.returnValue;
  policyDialog.returnValue = '';
  const pending = state.pendingApproval;
  state.pendingApproval = null;
  if (pending) {
    await api.bridgeCall('POST', '/work/approval', {
      taskId: pending.id,
      approvalId: pending.approval.id,
      approved: choice === 'approve',
    });
    pollBackend();
  }
});

// PC Control bindings
document.getElementById('vol-slider').addEventListener('input', (e) => {
  document.getElementById('vol-readout').textContent = `${e.target.value}%`;
});
document.getElementById('vol-slider').addEventListener('change', (e) => {
  sysControl({ action: 'set_volume', level: Number(e.target.value) });
});
document.getElementById('mute-btn').addEventListener('click', () => {
  sysControl({ action: state.telemetry?.muted ? 'unmute' : 'mute' });
});
document.getElementById('bright-slider').addEventListener('input', (e) => {
  document.getElementById('bright-readout').textContent = `${e.target.value}%`;
});
document.getElementById('bright-slider').addEventListener('change', (e) => {
  sysControl({ action: 'set_brightness', level: Number(e.target.value) });
});
document.querySelectorAll('[data-media]').forEach((b) => {
  b.addEventListener('click', () => sysControl({ action: 'media_control', subaction: b.dataset.media }));
});
document.getElementById('clip-set-btn').addEventListener('click', () => {
  sysControl({ action: 'set_clipboard', text: document.getElementById('clip-input').value });
});
document.getElementById('clip-get-btn').addEventListener('click', async () => {
  const r = await api.bridgeCall('POST', '/system/control', { action: 'get_clipboard' });
  if (r && r.text !== undefined) document.getElementById('clip-input').value = r.text;
});
document.getElementById('tile-btn').addEventListener('click', () => {
  sysControl({
    action: 'arrange_windows',
    app: document.getElementById('tile-left').value,
    second_app: document.getElementById('tile-right').value,
  });
});
document.querySelectorAll('[data-power]').forEach((b) => {
  b.addEventListener('click', () => sysControl({ action: 'pc_power', power_action: b.dataset.power }));
});
document.getElementById('app-filter-input').addEventListener('input', () => refreshPcDeck());

// Mirror bindings
document.getElementById('mirror-browser-btn').addEventListener('click', () => { state.mirrorMode = 'browser'; refreshMirror(); });
document.getElementById('mirror-desktop-btn').addEventListener('click', () => { state.mirrorMode = 'desktop'; refreshMirror(); });
document.getElementById('mirror-refresh-btn').addEventListener('click', () => refreshMirror());
document.getElementById('mirror-gmail-btn').addEventListener('click', () => openDrawerTab('mirror', 'browser', 'https://mail.google.com/'));
document.getElementById('mirror-wa-btn').addEventListener('click', () => openDrawerTab('mirror', 'browser', 'https://web.whatsapp.com/'));
document.getElementById('mirror-go-btn').addEventListener('click', async () => {
  const url = document.getElementById('mirror-url-input').value.trim();
  if (!url) return;
  await api.bridgeCall('POST', '/jarvis/browser/open', { url });
  refreshMirror();
});
document.getElementById('mirror-img').addEventListener('click', async (e) => {
  if (state.mirrorMode !== 'browser') return;
  const r = e.target.getBoundingClientRect();
  const xNorm = (e.clientX - r.left) / Math.max(1, r.width);
  const yNorm = (e.clientY - r.top) / Math.max(1, r.height);
  await api.bridgeCall('POST', '/jarvis/browser/click', { xNorm, yNorm });
  setTimeout(refreshMirror, 350);
});
document.getElementById('mirror-type-btn').addEventListener('click', async () => {
  const txt = document.getElementById('mirror-type-input').value;
  if (!txt) return;
  document.getElementById('mirror-type-input').value = '';
  await api.bridgeCall('POST', '/jarvis/browser/type', { text: txt, pressEnter: true });
  setTimeout(refreshMirror, 400);
});

// Memory, Skills & Keys bindings
document.getElementById('memory-add-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const key = document.getElementById('mem-key').value.trim();
  const value = document.getElementById('mem-val').value.trim();
  if (!key || !value) return;
  await api.bridgeCall('POST', '/memory', { key, value });
  document.getElementById('mem-key').value = '';
  document.getElementById('mem-val').value = '';
  showToast(`Saved '${key}' to Hybrid Memory.`);
  refreshMemory();
});
document.getElementById('skill-filter-input').addEventListener('input', () => refreshSkills());
document.getElementById('keys-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  await api.saveKeys({
    gemini: document.getElementById('key-gemini').value,
    openrouter: document.getElementById('key-openrouter').value,
    composio: document.getElementById('key-composio').value,
  });
  document.getElementById('key-gemini').value = '';
  document.getElementById('key-openrouter').value = '';
  document.getElementById('key-composio').value = '';
  showToast('API keys encrypted via Windows DPAPI and synced.');
  refreshKeyStatuses();
});

// Direct Phone Bridge bindings
api.onPhoneStatus?.((st) => refreshPhoneBridge(st));
document.getElementById('phone-copy-btn')?.addEventListener('click', async () => {
  const val = document.getElementById('phone-best-url')?.value || '';
  if (!val || val.startsWith('Connecting')) { showToast('Phone link still initializing...'); return; }
  await api.copyText(val);
  showToast('Phone PWA HTTPS link copied!');
});
document.getElementById('phone-open-btn')?.addEventListener('click', () => {
  const val = document.getElementById('phone-best-url')?.value || '';
  if (/^https?:\/\//i.test(val)) api.openExternal(val);
});
document.getElementById('phone-reconnect-btn')?.addEventListener('click', async () => {
  showToast('Restarting Phone Bridge...');
  const st = await api.phoneStart?.();
  refreshPhoneBridge(st);
});
document.getElementById('phone-autostart-chk')?.addEventListener('change', async (e) => {
  const st = await api.phoneSaveConfig?.({ autoStart: Boolean(e.target.checked) });
  refreshPhoneBridge(st);
  showToast(e.target.checked ? 'Phone Bridge will auto-start with Aether OS.' : 'Phone Bridge auto-start paused.');
});
document.getElementById('phone-tailscale-btn')?.addEventListener('click', async () => {
  showToast('Checking Tailscale Permanent HTTPS...');
  const r = await api.phoneActivateTailscale?.();
  if (r?.status) refreshPhoneBridge(r.status);
  showToast(r?.ok ? `Permanent Tailscale active: ${r.url}` : (r?.message || 'Tailscale setup check finished.'));
});
document.getElementById('phone-save-btn')?.addEventListener('click', async () => {
  const customPublicUrl = document.getElementById('phone-tunnel-url')?.value.trim() || '';
  const tunnelToken = document.getElementById('phone-tunnel-token')?.value.trim() || '';
  const st = await api.phoneSaveConfig?.({ autoStart: true, customPublicUrl, tunnelToken });
  if (document.getElementById('phone-tunnel-token')) document.getElementById('phone-tunnel-token').value = '';
  refreshPhoneBridge(st);
  showToast('Permanent Tunnel settings saved & reconnected.');
});

// WhatsApp & Call Control bindings
document.getElementById('wa-voice-call-btn').addEventListener('click', () => startWhatsAppCall(false));
document.getElementById('wa-video-call-btn').addEventListener('click', () => startWhatsAppCall(true));
document.getElementById('wa-end-call-btn').addEventListener('click', () => endWhatsAppCall());
document.getElementById('wa-bar-end-btn').addEventListener('click', () => endWhatsAppCall());
document.getElementById('wa-bar-open-btn').addEventListener('click', () => openDrawerTab('whatsapp'));
document.getElementById('wa-call-converse-btn').addEventListener('click', () => toggleCallConverse());
document.getElementById('wa-converse-toggle-btn').addEventListener('click', () => toggleCallConverse());
document.getElementById('wa-check-call-btn').addEventListener('click', async () => {
  const st = await pollCallStatus();
  showToast(st?.in_call ? 'Active WhatsApp call detected.' : (st?.result || 'No active WhatsApp call detected.'));
});
document.getElementById('wa-send-btn').addEventListener('click', async () => {
  const contact = document.getElementById('wa-contact').value.trim();
  const message = document.getElementById('wa-message').value.trim();
  if (!contact || !message) {
    showToast('Enter both contact and message first.');
    return;
  }
  const r = await api.bridgeCall('POST', '/whatsapp/desktop/send', { contact, message });
  const feedback = r?.result || r?.error || 'Message dispatched.';
  showToast(feedback);
  appendMessage('agent', feedback);
  if (r?.ok) document.getElementById('wa-message').value = '';
});
document.getElementById('wa-verify-btn').addEventListener('click', async () => {
  const contact = document.getElementById('wa-contact').value.trim();
  const message = document.getElementById('wa-message').value.trim();
  const r = await api.bridgeCall('POST', '/whatsapp/verify', { contact, message });
  showToast(r?.result || r?.error || (r?.verified ? 'Verified in WhatsApp.' : 'Verification checked.'));
});
document.getElementById('wa-read-btn').addEventListener('click', async () => {
  const contact = document.getElementById('wa-contact').value.trim();
  const qs = contact ? `?contact=${encodeURIComponent(contact)}` : '';
  const r = await api.bridgeCall('GET', `/whatsapp/desktop/read${qs}`);
  const summary = r?.summary || r?.result || JSON.stringify(r?.chats || r || {});
  appendMessage('agent', summary);
  showToast(r?.ok ? 'WhatsApp messages loaded into stream.' : (r?.error || 'Check WhatsApp Desktop window.'));
});
document.getElementById('wa-call-speak-btn').addEventListener('click', async () => {
  const txt = document.getElementById('wa-call-reply-input').value.trim();
  if (!txt) return;
  document.getElementById('wa-call-reply-input').value = '';
  appendMessage('agent', txt);
  await speakNeuralText(txt, true);
});
document.getElementById('wa-call-ai-reply-btn').addEventListener('click', async () => {
  const hint = document.getElementById('wa-call-reply-input').value.trim()
    || document.getElementById('wa-message').value.trim()
    || 'Greet politely and ask how I can help today';
  const contact = document.getElementById('wa-contact').value.trim();
  const prompt = `In-call voice reply for ${contact || 'caller'}: respond naturally in 1-2 short spoken sentences matching caller language covering: ${hint}`;
  const res = await api.bridgeCall('POST', '/ask', { text: prompt });
  const reply = sanitizeDisplayText(res?.reply || hint);
  document.getElementById('wa-call-reply-input').value = '';
  appendMessage('agent', reply);
  await speakNeuralText(res?.speechText || reply, true);
});
document.getElementById('wa-autopilot-save-btn').addEventListener('click', async () => {
  const enabled = document.getElementById('wa-autopilot-enabled').checked;
  const persona_prompt = document.getElementById('wa-autopilot-persona').value.trim();
  const allowed_contacts = document.getElementById('wa-autopilot-contacts').value
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  await api.bridgeCall('POST', '/whatsapp/autopilot', { enabled, persona_prompt, persona_rules: persona_prompt, allowed_contacts });
  if (enabled) {
    api.bridgeCall('POST', '/whatsapp/autopilot/tick', {}).catch(() => {});
  }
  showToast(`WhatsApp Autopilot ${enabled ? 'enabled' : 'disabled'}.`);
  refreshWhatsAppPanel();
});
document.getElementById('wa-autopilot-refresh-btn').addEventListener('click', () => refreshWhatsAppPanel());
document.getElementById('twilio-refresh-btn')?.addEventListener('click', () => refreshTwilioAndGmail());
document.getElementById('twilio-call-btn')?.addEventListener('click', async () => {
  const to = document.getElementById('twilio-phone-input')?.value.trim();
  const message = document.getElementById('twilio-msg-input')?.value.trim() || '';
  if (!to) {
    showToast('Enter a phone number with country code first (e.g. +923001234567).');
    return;
  }
  const r = await api.bridgeCall('POST', '/twilio/call', { to, message });
  if (r && r.ok) {
    showToast(`Phone call card created for ${to} — approve in chat stream to dial.`);
    drawer.close();
    pollBackend();
  } else {
    showToast(r?.error || 'Could not queue Twilio call.');
  }
});
document.getElementById('gmail-connect-btn')?.addEventListener('click', async () => {
  const r = await api.bridgeCall('POST', '/gmail/oauth/connect', {});
  showToast(r?.message || r?.error || 'Checked Gmail OAuth status.');
  await Promise.all([refreshTwilioAndGmail(), refreshSystemMatrix()]);
});
document.getElementById('gmail-inbox-btn')?.addEventListener('click', () => {
  drawer.close();
  executePrompt('Check my latest Gmail inbox emails');
});
document.getElementById('gmail-disconnect-btn')?.addEventListener('click', async () => {
  const r = await api.bridgeCall('POST', '/gmail/disconnect', {});
  showToast(r?.message || r?.error || 'Checked Gmail connection.');
  if (r?.redirectUrl) {
    window.open(r.redirectUrl, '_blank', 'noopener');
  }
  await Promise.all([refreshTwilioAndGmail(), refreshSystemMatrix()]);
});
connBadge?.addEventListener('click', () => {
  if (connBadge.classList.contains('is-offline') && typeof api.restartBackend === 'function') {
    setBackendStatus('reconnecting');
    api.restartBackend().then((res) => setBackendStatus(res?.status || 'reconnecting'));
  }
});
async function syncPersonaToBackend(persona = state.persona) {
  const p = PERSONA_META[persona] ? persona : 'mira';
  const charId = p === 'mira' ? 'soulmate' : p === 'apex' ? 'jarvis' : 'core';
  try {
    await api.bridgeCall('POST', '/characters/select', { character_id: charId });
  } catch (_) {}
}

if (typeof api.onBackendStatus === 'function') {
  api.onBackendStatus((ev) => {
    setBackendStatus(ev?.status, ev?.error);
    if (ev?.status === 'connected') syncPersonaToBackend(state.persona);
  });
}

// Settings, Avatar Image Upload & BA Emotional Voice Studio bindings
const avatarInput = document.getElementById('avatar-file-input');
document.getElementById('avatar-upload-btn').addEventListener('click', () => avatarInput?.click());
avatarInput?.addEventListener('change', async (e) => {
  const f = e.target.files?.[0];
  e.target.value = '';
  if (!f) return;
  try {
    const dataUrl = await compressAvatarFileToDataUrl(f);
    state.avatars[state.persona] = dataUrl;
    saveAvatars();
    saveSettings({ holoStageMode: state.settings.holoStageMode === 'hybrid' ? 'hybrid' : 'photo' });
    showToast(`Portrait avatar uploaded for ${PERSONA_META[state.persona].name}!`);
  } catch (err) {
    showToast(err?.message || 'Could not load image avatar.');
  }
});
document.getElementById('avatar-clear-btn').addEventListener('click', () => {
  if (state.avatars) delete state.avatars[state.persona];
  saveAvatars();
  saveSettings({ holoStageMode: 'holo' });
  showToast(`Switched back to 3D HD Hologram for ${PERSONA_META[state.persona].name}.`);
});
document.getElementById('holo-stage-mode').addEventListener('change', (e) => saveSettings({ holoStageMode: e.target.value }));
document.getElementById('holo-quality').addEventListener('change', (e) => saveSettings({ holoQuality: e.target.value }));
document.getElementById('holo-theme').addEventListener('change', (e) => saveSettings({ holoTheme: e.target.value }));
document.getElementById('holo-glow').addEventListener('input', (e) => saveSettings({ holoGlow: Number(e.target.value) }));
document.getElementById('holo-speed').addEventListener('input', (e) => saveSettings({ holoSpeed: Number(e.target.value) }));
document.getElementById('holo-parallax').addEventListener('input', (e) => saveSettings({ holoParallax: Number(e.target.value) }));
document.getElementById('holo-autorotate').addEventListener('change', (e) => saveSettings({ holoAutoRotate: e.target.checked }));
document.getElementById('holo-ring-setting').addEventListener('change', (e) => saveSettings({ showOrbitalRing: e.target.checked }));
document.getElementById('holo-reset-btn').addEventListener('click', () => {
  saveSettings(DEFAULT_SETTINGS);
  showToast('Studio & BA Voice settings reset to defaults.');
});
document.getElementById('voice-mode-select').addEventListener('change', (e) => saveSettings({ voiceMode: e.target.value }));
document.getElementById('voice-accent-select').addEventListener('change', (e) => saveSettings({ voiceAccent: e.target.value }));
document.getElementById('voice-emotion-select').addEventListener('change', (e) => saveSettings({ voiceEmotion: e.target.value }));
document.getElementById('voice-rate-slider').addEventListener('input', (e) => saveSettings({ voiceRate: Number(e.target.value) }));
document.getElementById('voice-female-select').addEventListener('change', (e) => {
  saveSettings({ femaleVoice: e.target.value });
  if (/-Neural$/i.test(e.target.value) && state.settings.voiceMode !== 'edge-tts') {
    showToast('Edge Neural profile active — switch to Aoede or Kore for Gemini 3.8 Expressive voice.');
  }
});
document.getElementById('voice-male-select').addEventListener('change', (e) => {
  saveSettings({ maleVoice: e.target.value });
  if (/-Neural$/i.test(e.target.value) && state.settings.voiceMode !== 'edge-tts') {
    showToast('Edge Neural profile active — switch to Charon or Puck for Gemini 3.8 Expressive voice.');
  }
});
document.getElementById('audio-input-select').addEventListener('change', (e) => saveSettings({ inputDeviceId: e.target.value }));
document.getElementById('audio-output-select').addEventListener('change', (e) => saveSettings({ outputDeviceId: e.target.value }));
document.getElementById('audio-refresh-btn').addEventListener('click', () => populateAudioDevices());
document.getElementById('obscura-refresh-btn').addEventListener('click', () => refreshAgentsAndKeys());
document.querySelectorAll('#core-matrix-hud [data-drawer]').forEach((card) => {
  card.addEventListener('click', () => openDrawerTab(card.dataset.drawer));
});
window.addEventListener('resize', () => updateMatrixFiberPaths());
document.getElementById('voice-test-btn').addEventListener('click', async () => {
  const testLang = document.getElementById('voice-test-lang')?.value || 'auto';
  const samples = state.persona === 'apex' ? {
    auto: '[calm, composed] Systems online Sir. APEX executive voice active — [short pause] Urdu, Pashto aur English bilkul tayyar hai.',
    urdu: '[warm, confident] Assalam o Alaikum Sir! Main APEX bol raha hoon — har command aur workflow foran execute karne ke liye tayyar.',
    pashto: '[calm, warm] سلام وروره! زه اپیکس یم — ستاسو ټول سسټم، برېښنالیک او واټس اپ په بشپړ ډول تیار دی.',
    english: '[calm, authoritative] All core matrices calibrated and standing by, Sir. Ready for autonomous task execution.',
  } : {
    auto: '[warm, delighted] Assalam o Alaikum! Main MIRA hoon — [laugh] ab meri awaaz, lahja aur Urdu, Pashto, English bilkul natural hai!',
    urdu: '[warm, delighted] Assalam o Alaikum Sir! Kaise hain aap? [laugh] Main MIRA hoon, ab main Pakistani Urdu lahjay mein foran aur pyaar se baat karti hoon.',
    pashto: '[warm, affectionate] سلام وروره! زه میرا یم — ستاسو پښتو غږ او لهجه اوس بلکل سمه او خوږه کار کوي.',
    english: '[warm, expressive] Hello! I am MIRA — neural voice streaming is online with full expression and zero latency.',
  };
  const sample = samples[testLang] || samples.auto;
  const r = await speakNeuralText(sample, true);
  showToast(r?.ok ? `BA Voice active (${r.engine} · ${r.voice})` : 'Audio test failed — check Windows volume or device selection.');
});

// Boot Sequence
document.getElementById('matrix-replay').addEventListener('click', () => { matrixHud.replay(); holo.reassemble(); });
api.getBackendStatus?.().then((event) => setBackendStatus(event?.status, event?.error));
document.querySelectorAll('[data-stage]').forEach((b) => b.addEventListener('click', () => saveSettings({ holoStageMode: b.dataset.stage })));
document.getElementById('zen-toggle').addEventListener('click', () => saveSettings({ zenHud: !state.settings.zenHud }));
document.getElementById('cad-load').addEventListener('click', () => document.getElementById('cad-file').click());
document.getElementById('cad-file').addEventListener('change', async (event) => {
  const file = event.target.files?.[0];
  event.target.value = '';
  if (!file) return;
  const detail = document.getElementById('cad-detail');
  try {
    if (file.size > 20 * 1024 * 1024) throw new Error('Use a model smaller than 20 MB.');
    const geometry = parseCadFile(file.name, await file.arrayBuffer());
    holo.setCadGeometry(geometry);
    detail.textContent = `${file.name} · ${geometry.length / 6} edges · Drag / wheel to inspect`;
  } catch (error) { detail.textContent = `Cannot load model: ${error.message}`; }
});
document.getElementById('cad-primitive').addEventListener('change', (event) => {
  holo.setCadGeometry(proceduralCad(event.target.value));
  document.getElementById('cad-detail').textContent = 'Procedural assembly · Drag / wheel to inspect';
});
document.getElementById('cad-reset').addEventListener('click', () => holo.resetCadView());
const cadInteraction = document.getElementById('cad-interaction');
let cadDrag = null;
cadInteraction.addEventListener('pointerdown', (e) => { cadDrag = [e.clientX, e.clientY]; cadInteraction.setPointerCapture(e.pointerId); });
cadInteraction.addEventListener('pointermove', (e) => {
  if (!cadDrag) return;
  holo.orbitCad((e.clientX - cadDrag[0]) * 0.008, (e.clientY - cadDrag[1]) * 0.008);
  cadDrag = [e.clientX, e.clientY];
});
cadInteraction.addEventListener('pointerup', () => { cadDrag = null; });
cadInteraction.addEventListener('pointercancel', () => { cadDrag = null; });
cadInteraction.addEventListener('wheel', (e) => { e.preventDefault(); holo.zoomCad(Math.exp(-e.deltaY * 0.001)); }, { passive: false });
cadInteraction.addEventListener('keydown', (e) => {
  if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', '+', '-', '='].includes(e.key)) {
    e.preventDefault();
    holo.orbitCad(e.key === 'ArrowLeft' ? -0.1 : e.key === 'ArrowRight' ? 0.1 : 0, e.key === 'ArrowUp' ? -0.1 : e.key === 'ArrowDown' ? 0.1 : 0);
    if (['+', '-', '='].includes(e.key)) holo.zoomCad(e.key === '-' ? 0.9 : 1.1);
  }
});
applyStudioSettings();
populateAudioDevices();
renderCallUi();
appendMessage('agent', 'Aether OS online. MIRA, APEX and CORE 0 are ready. Switch Thermal / Reactor / CAD stages, load local geometry, or use Zen HUD for a clear centerpiece. Your connected abilities are syncing.');
syncPersonaToBackend(state.persona);
pollBackend();
pollTelemetryPill();
refreshPhoneBridge();
requestAnimationFrame(updateMatrixFiberPaths);
setInterval(() => { if (!state.eventStreamConnected) pollBackend(); }, 15000);
setInterval(pollTelemetryPill, 30000);
setInterval(() => { refreshPhoneBridge(); }, 20000);
