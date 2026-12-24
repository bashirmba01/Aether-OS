'use strict';

const { app, BrowserWindow, ipcMain, dialog, clipboard, shell, session, Tray, Menu, globalShortcut, screen, nativeImage } = require('electron');
const { spawn, execFileSync, execFile } = require('child_process');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const zlib = require('zlib');

const { loadAllKeys, saveKey, readJsonSecretFile, resolveOrCreateBackendToken } = require('./key-bridge');
const { GeminiLiveSession, LiveMouthClient } = require('./gemini-live');
const { probeHealth, streamBackendEvents } = require('./backend-link');
const { WakeWordService } = require('./wake-listener');
const net = require('net');

const BACKEND_URL = 'http://127.0.0.1:8765';
const BACKEND_CANDIDATES = [
  process.env.MBA_JINN_DIR || '',
  path.resolve(__dirname, '..', '..', 'mba-jinn-v10', 'mba-jinn-v10'),
  path.resolve(__dirname, '..', '..', 'mba-jinn'),
].filter(Boolean);
const BACKEND_DIR = BACKEND_CANDIDATES.find((d) => fs.existsSync(path.join(d, 'agent_server.py'))) || BACKEND_CANDIDATES[0];

let mainWindow = null;
let floatingWindow = null;
let overlayWindow = null;
let tray = null;
let overlayHideTimer = null;
let floatExpanded = false;
let orbPinnedClosed = false;
let registeredTalkHotkey = 'Ctrl+Shift+Space';
let registeredToggleHotkey = 'Ctrl+Shift+A';
const ORB_SIZE = 88;
const POPOVER_W = 406;
const POPOVER_H = 610;
let pilotUiState = {
  mode: 'background',
  targetApp: '',
  persona: 'mira',
  systemState: 'idle',
  systemLabel: 'CORE READY',
  liveMicActive: false,
  backendStatus: 'down',
  expanded: false,
  hotkeyLabel: 'Ctrl+Shift+Space',
  toggleHotkeyLabel: 'Ctrl+Shift+A',
  wakeArmed: false,
  wakeState: 'off',
};
let backendChildPid = null;
let backendStatus = 'down';
let backendRestartAttempts = 0;
let backendWatchTimer = null;
let backendRestarting = false;
let voiceToken = '';
let cachedKeys = {};
let liveSession = null;
let wakeService = null;
let stopBackendEvents = null;
let backendIssue = '';
let backendStartPromise = null;
const liveMouth = new LiveMouthClient();

let appQuitting = false;
let phoneBridgeTimer = null;
let phoneBridgeState = {
  active: false,
  mode: 'standby', // 'tailscale' | 'named_tunnel' | 'quick_tunnel' | 'lan_only' | 'standby'
  permanent: false,
  publicUrl: '',
  error: '',
  pid: null,
  autoStart: true,
  hasCloudflared: false,
  hasTailscale: false,
};
let phoneTunnelProc = null;

function phoneConfigPath() {
  return path.join(app.getPath('userData'), 'phone_bridge.json');
}

function loadPhoneConfig() {
  try {
    const p = phoneConfigPath();
    if (fs.existsSync(p)) {
      const d = JSON.parse(fs.readFileSync(p, 'utf8'));
      if (d && typeof d === 'object') {
        return {
          autoStart: d.autoStart !== false,
          customPublicUrl: String(d.customPublicUrl || '').trim().replace(/\/+$/, ''),
          preferTailscale: d.preferTailscale !== false,
        };
      }
    }
  } catch (_) {}
  return { autoStart: true, customPublicUrl: '', preferTailscale: true };
}

function savePhoneConfig(nextCfg) {
  try {
    const cur = loadPhoneConfig();
    const merged = {
      autoStart: nextCfg.autoStart !== undefined ? Boolean(nextCfg.autoStart) : cur.autoStart,
      customPublicUrl: nextCfg.customPublicUrl !== undefined ? String(nextCfg.customPublicUrl || '').trim().replace(/\/+$/, '') : cur.customPublicUrl,
      preferTailscale: nextCfg.preferTailscale !== undefined ? Boolean(nextCfg.preferTailscale) : cur.preferTailscale,
    };
    fs.mkdirSync(path.dirname(phoneConfigPath()), { recursive: true });
    fs.writeFileSync(phoneConfigPath(), JSON.stringify(merged, null, 2), 'utf8');
    return merged;
  } catch (_) {
    return loadPhoneConfig();
  }
}

function remoteTunnelFilePath() {
  return path.join(os.homedir(), '.mba-jinn', 'remote_tunnel.txt');
}

function writeRemoteTunnelFile(baseUrl) {
  try {
    const tf = remoteTunnelFilePath();
    if (!baseUrl) {
      if (fs.existsSync(tf)) fs.unlinkSync(tf);
      return;
    }
    fs.mkdirSync(path.dirname(tf), { recursive: true });
    fs.writeFileSync(tf, String(baseUrl).trim().replace(/\/+$/, ''), 'utf8');
  } catch (_) {}
}

function findCloudflaredExe() {
  const cands = [
    'C:\\Program Files (x86)\\cloudflared\\cloudflared.EXE',
    'C:\\Program Files\\cloudflared\\cloudflared.EXE',
    path.join(process.env.LOCALAPPDATA || '', 'Microsoft', 'WinGet', 'Links', 'cloudflared.exe'),
  ].filter(Boolean);
  for (const c of cands) {
    if (fs.existsSync(c)) return c;
  }
  return '';
}

function execAsync(bin, args, timeout = 3000) {
  return new Promise((resolve) => {
    execFile(bin, args, { windowsHide: true, timeout }, (err, stdout, stderr) => {
      resolve({ ok: !err, stdout: String(stdout || ''), stderr: String(stderr || '') });
    });
  });
}

async function detectTailscaleServe() {
  const tsBin = fs.existsSync('C:\\Program Files\\Tailscale\\tailscale.exe')
    ? 'C:\\Program Files\\Tailscale\\tailscale.exe'
    : 'tailscale';
  const res = await execAsync(tsBin, ['status', '--json'], 2500);
  if (!res.ok || !res.stdout) return { installed: false, url: '' };
  try {
    const st = JSON.parse(res.stdout);
    const running = String(st?.BackendState || '') === 'Running';
    const dns = String(st?.Self?.DNSName || '').replace(/\.$/, '').trim();
    if (running && dns) {
      await execAsync(tsBin, ['serve', '--bg', 'http://127.0.0.1:8765'], 3000);
      return { installed: true, running: true, url: `https://${dns}` };
    }
    return { installed: true, running, url: '' };
  } catch (_) {
    return { installed: true, running: false, url: '' };
  }
}

async function getFullPhoneStatus() {
  const cfg = loadPhoneConfig();
  const tunnelToken = readJsonSecretFile(path.join(app.getPath('userData'), 'Storage', 'tunnel_key.json'));
  let health = {};
  try {
    health = await localBridgeHttp('GET', '/remote/health');
  } catch (_) {}
  const basePub = phoneBridgeState.publicUrl || (health?.tunnel_url ? health.tunnel_url.replace(/\/remote\?.*$/, '') : '');
  const fullPubUrl = basePub ? `${basePub}/remote?token=${encodeURIComponent(voiceToken)}` : '';
  return {
    ...phoneBridgeState,
    autoStart: cfg.autoStart,
    customPublicUrl: cfg.customPublicUrl,
    hasTunnelToken: Boolean(tunnelToken),
    lanUrl: health?.lan_url || '',
    bestUrl: fullPubUrl || health?.url || health?.lan_url || '',
    phoneConnected: Boolean(health?.phoneConnected),
    lastPingAgeSec: health?.lastPingAgeSec ?? null,
    qrUrl: `${BACKEND_URL}/qr`,
  };
}

function emitPhoneStatus() {
  getFullPhoneStatus().then((st) => emitToRenderer('aether:phone-status', st)).catch(() => {});
}

function stopPhoneBridgeProcess() {
  if (phoneBridgeTimer) {
    clearTimeout(phoneBridgeTimer);
    phoneBridgeTimer = null;
  }
  const pid = phoneTunnelProc?.pid || phoneBridgeState.pid;
  phoneTunnelProc = null;
  if (pid) {
    try {
      if (process.platform === 'win32') {
        execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore', timeout: 2000 });
      } else {
        process.kill(pid, 'SIGKILL');
      }
    } catch (_) {}
  }
  phoneBridgeState.active = false;
  phoneBridgeState.pid = null;
  phoneBridgeState.publicUrl = '';
  writeRemoteTunnelFile('');
}

async function startPhoneBridge({ forceRestart = false } = {}) {
  const cfg = loadPhoneConfig();
  const cfExe = findCloudflaredExe();
  phoneBridgeState.hasCloudflared = Boolean(cfExe);
  phoneBridgeState.autoStart = cfg.autoStart;
  phoneBridgeState.error = '';

  if (forceRestart) stopPhoneBridgeProcess();
  if (!cfg.autoStart && !forceRestart) {
    phoneBridgeState.mode = 'lan_only';
    emitPhoneStatus();
    return getFullPhoneStatus();
  }
  if (phoneTunnelProc || phoneBridgeState.active) {
    return getFullPhoneStatus();
  }

  // 1) Permanent Tailscale HTTPS (*.ts.net — zero QR ever again)
  if (cfg.preferTailscale) {
    const ts = await detectTailscaleServe();
    phoneBridgeState.hasTailscale = Boolean(ts.installed);
    if (ts.url) {
      phoneBridgeState = {
        ...phoneBridgeState,
        active: true,
        mode: 'tailscale',
        permanent: true,
        publicUrl: ts.url,
        error: '',
        pid: null,
      };
      writeRemoteTunnelFile(ts.url);
      emitPhoneStatus();
      return getFullPhoneStatus();
    }
  }

  // 2) Permanent Named Cloudflare Tunnel (if user saved tunnel token + domain)
  const tunnelTok = readJsonSecretFile(path.join(app.getPath('userData'), 'Storage', 'tunnel_key.json'));
  if (tunnelTok && cfExe) {
    const child = spawn(cfExe, ['tunnel', '--no-autoupdate', 'run', '--token', tunnelTok], {
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    phoneTunnelProc = child;
    phoneBridgeState = {
      ...phoneBridgeState,
      active: true,
      mode: 'named_tunnel',
      permanent: Boolean(cfg.customPublicUrl),
      publicUrl: cfg.customPublicUrl || '',
      error: '',
      pid: child.pid || null,
    };
    if (cfg.customPublicUrl) writeRemoteTunnelFile(cfg.customPublicUrl);
    child.on('exit', () => {
      phoneTunnelProc = null;
      phoneBridgeState.active = false;
      phoneBridgeState.pid = null;
      if (!appQuitting && loadPhoneConfig().autoStart) {
        phoneBridgeTimer = setTimeout(() => { startPhoneBridge().catch(() => {}); }, 3500);
      }
      emitPhoneStatus();
    });
    emitPhoneStatus();
    return getFullPhoneStatus();
  }

  // 3) Instant Zero-Config Quick HTTPS Tunnel via cloudflared
  if (cfExe) {
    const child = spawn(cfExe, ['tunnel', '--url', 'http://127.0.0.1:8765', '--no-autoupdate'], {
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    phoneTunnelProc = child;
    phoneBridgeState = {
      ...phoneBridgeState,
      active: true,
      mode: 'quick_tunnel',
      permanent: false,
      publicUrl: '',
      error: '',
      pid: child.pid || null,
    };
    const onOut = (chunk) => {
      const txt = String(chunk || '');
      const m = txt.match(/https:\/\/[a-zA-Z0-9-]+\.trycloudflare\.com/);
      if (m && phoneBridgeState.publicUrl !== m[0]) {
        phoneBridgeState.publicUrl = m[0];
        phoneBridgeState.active = true;
        writeRemoteTunnelFile(m[0]);
        emitPhoneStatus();
      }
    };
    child.stdout?.on('data', onOut);
    child.stderr?.on('data', onOut);
    child.on('error', (err) => {
      phoneBridgeState.error = err.message || 'cloudflared error';
      emitPhoneStatus();
    });
    child.on('exit', () => {
      phoneTunnelProc = null;
      phoneBridgeState.active = false;
      phoneBridgeState.pid = null;
      phoneBridgeState.publicUrl = '';
      writeRemoteTunnelFile('');
      if (!appQuitting && loadPhoneConfig().autoStart) {
        phoneBridgeTimer = setTimeout(() => { startPhoneBridge().catch(() => {}); }, 4000);
      }
      emitPhoneStatus();
    });
    emitPhoneStatus();
    return getFullPhoneStatus();
  }

  phoneBridgeState.mode = 'lan_only';
  phoneBridgeState.error = 'cloudflared not found (LAN URL available)';
  emitPhoneStatus();
  return getFullPhoneStatus();
}

function localBridgeHttp(method, route, body) {
  return new Promise((resolve) => {
    const m = String(method || 'GET').toUpperCase();
    const isLongTask = m !== 'GET' && /^\/(?:work\/task|computer-task|code-task)/.test(String(route || ''));
    const timeoutMs = m === 'GET' ? 12000 : (isLongTask ? 150000 : 45000);
    const rawBody = m === 'GET' || body === undefined ? null : JSON.stringify(body);
    const req = http.request(`${BACKEND_URL}${route}`, {
      method: m,
      timeout: timeoutMs,
      headers: {
        'content-type': 'application/json',
        ...(rawBody ? { 'content-length': Buffer.byteLength(rawBody) } : {}),
        ...(voiceToken ? { 'x-mba-voice-token': voiceToken, 'x-stonic-voice-token': voiceToken } : {}),
      },
    }, (res) => {
      let data = '';
      res.on('data', (chunk) => { data += chunk; });
      res.on('end', () => {
        try {
          const parsed = JSON.parse(data || '{}');
          if (res.statusCode >= 400 && parsed && parsed.ok === undefined) {
            resolve({ ...parsed, ok: false, status: res.statusCode, error: parsed.error || `HTTP ${res.statusCode}` });
          } else {
            resolve(parsed);
          }
        } catch (_) {
          resolve({ ok: res.statusCode < 400, status: res.statusCode, raw: data });
        }
      });
    });
    req.on('error', (err) => resolve({ ok: false, error: err.message || 'Backend unreachable' }));
    req.on('timeout', () => {
      req.destroy();
      resolve({ ok: false, error: `Timeout reaching ${route}` });
    });
    if (rawBody) req.write(rawBody);
    req.end();
  });
}

async function probeBackendHealth() {
  const result = await probeHealth(BACKEND_URL);
  backendIssue = result.error || '';
  if (result.status === 'conflict') setBackendStatus('conflict');
  else if (result.status === 'down' && backendStatus === 'conflict') setBackendStatus('down');
  return result.status === 'connected';
}

function setBackendStatus(status) {
  if (backendStatus !== status) {
    backendStatus = status;
    pilotUiState.backendStatus = status;
    emitToAll('aether:backend-status', { status, error: backendIssue });
    emitToAll('aether:pilot-state', pilotUiState);
    refreshTrayMenu();
  }
}

async function startPythonBackend() {
  setBackendStatus('reconnecting');
  const alive = await probeBackendHealth();
  if (alive) {
    backendRestartAttempts = 0;
    setBackendStatus('connected');
    await syncKeysToBackend();
    startPhoneBridge().catch(() => {});
    return;
  }

  if (backendStatus === 'conflict') return;
  const portAvailable = await new Promise((resolve) => {
    const server = net.createServer();
    server.once('error', () => resolve(false));
    server.listen(8765, '127.0.0.1', () => server.close(() => resolve(true)));
  });
  if (!portAvailable) {
    backendIssue = 'Port 8765 is occupied. Stop the stale backend and retry; no process was terminated.';
    setBackendStatus('conflict');
    return;
  }

  if (fs.existsSync(path.join(BACKEND_DIR, 'agent_server.py'))) {
    const pyw = path.join(BACKEND_DIR, 'venv', 'Scripts', 'pythonw.exe');
    const py = path.join(BACKEND_DIR, 'venv', 'Scripts', 'python.exe');
    const pythonExe = fs.existsSync(pyw) ? pyw : (fs.existsSync(py) ? py : 'python');
    const child = spawn(pythonExe, [path.join(BACKEND_DIR, 'agent_server.py')], {
      cwd: BACKEND_DIR,
      detached: true,
      windowsHide: true,
      stdio: 'ignore',
      env: {
        ...process.env,
        MBA_VOICE_TOKEN: voiceToken,
        STONIC_VOICE_TOKEN: voiceToken,
        MBA_ALLOW_LAN: '1',
        MBA_ALLOW_TUNNEL: '1',
        ...(cachedKeys.openrouter ? { OPENROUTER_API_KEY: cachedKeys.openrouter } : {}),
        ...(cachedKeys.gemini ? { GEMINI_API_KEY: cachedKeys.gemini } : {}),
        ...(cachedKeys.composio ? { COMPOSIO_API_KEY: cachedKeys.composio } : {}),
      },
    });
    backendChildPid = child.pid || null;
    child.on('error', (err) => { backendIssue = err.message; setBackendStatus('down'); });
    child.unref();

    for (let i = 0; i < 40; i++) {
      await new Promise((r) => setTimeout(r, 350));
      if (await probeBackendHealth()) break;
    }
  }

  if (await probeBackendHealth()) {
    backendRestartAttempts = 0;
    setBackendStatus('connected');
    await syncKeysToBackend();
    startPhoneBridge().catch(() => {});
  } else {
    backendRestartAttempts += 1;
    if (backendStatus !== 'conflict') setBackendStatus('down');
  }
}

function ensurePythonBackendRunning() {
  if (!backendStartPromise) backendStartPromise = startPythonBackend().finally(() => { backendStartPromise = null; });
  return backendStartPromise;
}

function startBackendWatchdog() {
  if (backendWatchTimer) return;
  backendWatchTimer = setInterval(async () => {
    if (backendRestarting) return;
    const alive = await probeBackendHealth();
    if (alive) {
      backendRestartAttempts = 0;
      setBackendStatus('connected');
      return;
    }
    if (backendStatus === 'connected') setBackendStatus('reconnecting');
    if (backendStatus === 'conflict') return;
    if (backendRestartAttempts >= 3) {
      setBackendStatus('down');
      return;
    }
    backendRestarting = true;
    try {
      await ensurePythonBackendRunning();
    } catch (_) {
      setBackendStatus('down');
    } finally {
      backendRestarting = false;
    }
  }, 5000);
  backendWatchTimer.unref?.();
}

async function syncKeysToBackend() {
  if (cachedKeys.gemini) {
    await localBridgeHttp('POST', '/switch-brain', { provider: 'gemini', apiKey: cachedKeys.gemini });
  } else if (cachedKeys.openrouter) {
    await localBridgeHttp('POST', '/switch-brain', { provider: 'openrouter', apiKey: cachedKeys.openrouter });
  }
  if (cachedKeys.composio) {
    await localBridgeHttp('POST', '/composio/key', { apiKey: cachedKeys.composio });
  }
}

function _crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) {
    c ^= buf[i];
    for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xedb88320 & -(c & 1));
  }
  return (c ^ 0xffffffff) >>> 0;
}

function _pngChunk(type, data) {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length, 0);
  const tag = Buffer.from(type, 'ascii');
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(_crc32(Buffer.concat([tag, data])), 0);
  return Buffer.concat([len, tag, data, crc]);
}

function createOrbTrayPng(size = 32) {
  const raw = Buffer.alloc(size * (1 + size * 4));
  const cx = (size - 1) / 2;
  const cy = (size - 1) / 2;
  for (let y = 0; y < size; y++) {
    const row = y * (1 + size * 4);
    raw[row] = 0;
    for (let x = 0; x < size; x++) {
      const dx = x - cx;
      const dy = y - cy;
      const r = Math.hypot(dx, dy) / (size * 0.45);
      const off = row + 1 + x * 4;
      if (r <= 1.0) {
        const t = Math.max(0, 1 - r);
        const ring = Math.exp(-Math.pow((r - 0.72) / 0.14, 2));
        const R = Math.min(255, Math.round(56 + 176 * ring + 60 * t * t));
        const G = Math.min(255, Math.round(130 + 90 * t - 20 * ring));
        const B = Math.min(255, Math.round(235 + 20 * ring));
        const A = r > 0.88 ? Math.max(0, Math.round(255 * (1 - r) / 0.12)) : 255;
        raw[off] = R;
        raw[off + 1] = G;
        raw[off + 2] = B;
        raw[off + 3] = A;
      }
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  ihdr[8] = 8;
  ihdr[9] = 6;
  const idat = zlib.deflateSync(raw);
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    _pngChunk('IHDR', ihdr),
    _pngChunk('IDAT', idat),
    _pngChunk('IEND', Buffer.alloc(0)),
  ]);
}

function floatPosPath() {
  return path.join(app.getPath('userData'), 'floating_pos.json');
}

function loadSavedOrbPos() {
  try {
    const p = floatPosPath();
    if (fs.existsSync(p)) {
      const d = JSON.parse(fs.readFileSync(p, 'utf8'));
      if (Number.isFinite(d?.x) && Number.isFinite(d?.y)) return { x: Math.round(d.x), y: Math.round(d.y) };
    }
  } catch (_) {}
  const wa = screen.getPrimaryDisplay().workArea;
  return { x: wa.x + wa.width - ORB_SIZE - 26, y: wa.y + wa.height - ORB_SIZE - 26 };
}

function saveOrbPos(x, y) {
  try {
    fs.mkdirSync(path.dirname(floatPosPath()), { recursive: true });
    fs.writeFileSync(floatPosPath(), JSON.stringify({ x: Math.round(x), y: Math.round(y) }), 'utf8');
  } catch (_) {}
}

function clampWorkBounds(x, y, width, height) {
  const disp = screen.getDisplayNearestPoint({ x: Math.round(x + width / 2), y: Math.round(y + height / 2) });
  const wa = disp.workArea;
  const cx = Math.max(wa.x + 8, Math.min(Math.round(x), wa.x + wa.width - width - 8));
  const cy = Math.max(wa.y + 8, Math.min(Math.round(y), wa.y + wa.height - height - 8));
  return { x: cx, y: cy, width, height };
}

function emitToRenderer(channel, payload) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send(channel, payload);
  }
}

function emitToAll(channel, payload) {
  emitToRenderer(channel, payload);
  if (floatingWindow && !floatingWindow.isDestroyed()) {
    floatingWindow.webContents.send(channel, payload);
  }
}

function emitOverlayEvent(payload) {
  if (overlayWindow && !overlayWindow.isDestroyed()) {
    overlayWindow.webContents.send('aether:overlay-preview', payload);
  }
}

function handleTargetPreviewEvent(ev) {
  if (!overlayWindow || overlayWindow.isDestroyed()) return;
  if (overlayHideTimer) {
    clearTimeout(overlayHideTimer);
    overlayHideTimer = null;
  }
  if (!ev || ev.cleared || ev.withdrawn || ev.type === 'pilot_halted') {
    emitOverlayEvent({ cleared: true });
    if (overlayWindow.isVisible()) overlayWindow.hide();
    return;
  }
  let dipPt = null;
  if (Number.isFinite(ev.x) && Number.isFinite(ev.y)) {
    dipPt = screen.screenToDipPoint({ x: Math.round(ev.x), y: Math.round(ev.y) });
  }
  let dipRect = null;
  if (Array.isArray(ev.rect) && ev.rect.length === 4) {
    const [l, t, r, b] = ev.rect.map((n) => Math.round(Number(n) || 0));
    if (r > l && b > t) {
      const dr = screen.screenToDipRect(overlayWindow, { x: l, y: t, width: r - l, height: b - t });
      dipRect = dr;
    }
  }
  let rawNumbers = Array.isArray(ev.numbers) ? ev.numbers : null;
  let firstNumDip = null;
  if (rawNumbers && rawNumbers.length && Number.isFinite(rawNumbers[0]?.x) && Number.isFinite(rawNumbers[0]?.y)) {
    firstNumDip = screen.screenToDipPoint({ x: Math.round(rawNumbers[0].x), y: Math.round(rawNumbers[0].y) });
  }
  const probe = dipPt || (dipRect ? { x: dipRect.x, y: dipRect.y } : (firstNumDip || { x: 100, y: 100 }));
  const disp = screen.getDisplayNearestPoint(probe);
  overlayWindow.setBounds(disp.bounds);
  if (!overlayWindow.isVisible()) overlayWindow.showInactive();
  const mappedNumbers = rawNumbers
    ? rawNumbers
        .filter((it) => Number.isFinite(it?.x) && Number.isFinite(it?.y))
        .map((it) => {
          const dp = screen.screenToDipPoint({ x: Math.round(it.x), y: Math.round(it.y) });
          return { ...it, x: dp.x - disp.bounds.x, y: dp.y - disp.bounds.y };
        })
    : null;
  emitOverlayEvent({
    ...ev,
    displayBounds: disp.bounds,
    x: dipPt ? dipPt.x - disp.bounds.x : null,
    y: dipPt ? dipPt.y - disp.bounds.y : null,
    numbers: mappedNumbers,
    rect: dipRect
      ? {
          x: dipRect.x - disp.bounds.x,
          y: dipRect.y - disp.bounds.y,
          width: dipRect.width,
          height: dipRect.height,
        }
      : null,
  });
  const ttl = Math.max(800, Number(ev.ttlMs || (mappedNumbers ? 20000 : 4200)));
  overlayHideTimer = setTimeout(() => {
    emitOverlayEvent({ cleared: true });
    if (overlayWindow && !overlayWindow.isDestroyed() && overlayWindow.isVisible()) overlayWindow.hide();
  }, ttl);
}

function setFloatingExpanded(expanded, { focus = true } = {}) {
  if (!floatingWindow || floatingWindow.isDestroyed()) return;
  const next = Boolean(expanded);
  const orbAnchor = loadSavedOrbPos();
  if (next === floatExpanded && floatingWindow.isVisible()) {
    if (next && focus) floatingWindow.focus();
    return;
  }
  floatExpanded = next;
  pilotUiState.expanded = next;
  if (next) {
    orbPinnedClosed = false;
    const rawX = orbAnchor.x + ORB_SIZE - POPOVER_W;
    const rawY = orbAnchor.y + ORB_SIZE - POPOVER_H;
    const b = clampWorkBounds(rawX, rawY, POPOVER_W, POPOVER_H);
    floatingWindow.setBounds(b);
    if (focus) floatingWindow.show();
    else floatingWindow.showInactive();
  } else {
    const b = clampWorkBounds(orbAnchor.x, orbAnchor.y, ORB_SIZE, ORB_SIZE);
    floatingWindow.setBounds(b);
    if (!orbPinnedClosed) floatingWindow.showInactive();
  }
  emitToAll('aether:pilot-state', pilotUiState);
}

function showFloatingOrb({ expanded = false, hideStudio = false } = {}) {
  orbPinnedClosed = false;
  if (hideStudio && mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.hide();
  }
  if (!floatingWindow || floatingWindow.isDestroyed()) createFloatingWindow();
  setFloatingExpanded(expanded, { focus: expanded });
}

function showMainStudio({ hideOrb = true } = {}) {
  floatExpanded = false;
  pilotUiState.expanded = false;
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  } else {
    createMainWindow();
  }
  if (hideOrb && floatingWindow && !floatingWindow.isDestroyed()) {
    floatingWindow.hide();
  }
  emitToAll('aether:pilot-state', pilotUiState);
}

function refreshFloatingVisibilityForStudio() {
  if (!floatingWindow || floatingWindow.isDestroyed() || orbPinnedClosed || floatExpanded) return;
  const studioActive = Boolean(mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible() && mainWindow.isFocused() && !mainWindow.isMinimized());
  if (studioActive) {
    if (floatingWindow.isVisible()) floatingWindow.hide();
  } else if (!floatingWindow.isVisible()) {
    const pos = loadSavedOrbPos();
    floatingWindow.setBounds(clampWorkBounds(pos.x, pos.y, ORB_SIZE, ORB_SIZE));
    floatingWindow.showInactive();
  }
}

function refreshTrayMenu() {
  if (!tray) return;
  const curMode = pilotUiState.mode || 'background';
  const menu = Menu.buildFromTemplate([
    { label: `Aether Agent · ${String(pilotUiState.persona || 'mira').toUpperCase()} (${curMode})`, enabled: false },
    { type: 'separator' },
    {
      label: floatExpanded ? 'Collapse Floating Popover' : `Expand Floating Popover (${registeredToggleHotkey})`,
      click: () => showFloatingOrb({ expanded: !floatExpanded }),
    },
    {
      label: pilotUiState.liveMicActive ? `Stop Voice Mic (${registeredTalkHotkey})` : `Start Voice Mic (${registeredTalkHotkey})`,
      click: () => {
        showFloatingOrb({ expanded: floatExpanded });
        emitToRenderer('aether:float-command', { command: 'voice-toggle' });
      },
    },
    {
      label: pilotUiState.wakeArmed ? 'Disable Wake Word ("Hey MIRA")' : 'Enable Wake Word ("Hey MIRA")',
      type: 'checkbox',
      checked: Boolean(pilotUiState.wakeArmed),
      click: () => {
        const svc = ensureWakeService();
        if (pilotUiState.wakeArmed) svc.disable();
        else svc.enable();
      },
    },
    { label: 'Float Studio to Orb', click: () => showFloatingOrb({ expanded: false, hideStudio: true }) },
    { label: 'Open Full 3D Studio', click: () => showMainStudio({ hideOrb: true }) },
    { type: 'separator' },
    {
      label: 'Pilot Execution Mode',
      submenu: [
        { label: 'Dry-run (Preview only)', type: 'radio', checked: curMode === 'dry_run', click: () => setPilotModeFromMain('dry_run') },
        { label: 'Background (Pointer stays put)', type: 'radio', checked: curMode === 'background', click: () => setPilotModeFromMain('background') },
        { label: 'Drive (Live Mouse/Keyboard)', type: 'radio', checked: curMode === 'drive', click: () => setPilotModeFromMain('drive') },
      ],
    },
    {
      label: 'Stop Active Task (Esc×2)',
      click: () => { localBridgeHttp('POST', '/pilot/stop', {}).catch(() => {}); },
    },
    { type: 'separator' },
    {
      label: 'Quit Aether OS',
      click: () => {
        appQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(menu);
}

async function setPilotModeFromMain(mode, targetApp) {
  const cleanMode = ['dry_run', 'background', 'drive'].includes(String(mode)) ? String(mode) : pilotUiState.mode;
  pilotUiState.mode = cleanMode;
  if (targetApp !== undefined) pilotUiState.targetApp = String(targetApp || '').trim();
  if (liveSession && typeof liveSession.setPilotOptions === 'function') {
    liveSession.setPilotOptions({ pilotMode: pilotUiState.mode, targetApp: pilotUiState.targetApp });
  }
  emitToAll('aether:pilot-state', pilotUiState);
  refreshTrayMenu();
  return localBridgeHttp('POST', '/pilot/mode', { mode: pilotUiState.mode, targetApp: pilotUiState.targetApp });
}

function createAppTray() {
  if (tray) return tray;
  try {
    const icon = nativeImage.createFromBuffer(createOrbTrayPng(32));
    tray = new Tray(icon);
    tray.setToolTip('Aether OS · Floating Companion Agent');
    tray.on('click', () => showFloatingOrb({ expanded: !floatExpanded }));
    tray.on('double-click', () => showMainStudio({ hideOrb: true }));
    refreshTrayMenu();
  } catch (_) {}
  return tray;
}

function createFloatingWindow() {
  if (floatingWindow && !floatingWindow.isDestroyed()) return floatingWindow;
  const saved = loadSavedOrbPos();
  const initial = clampWorkBounds(saved.x, saved.y, ORB_SIZE, ORB_SIZE);
  floatingWindow = new BrowserWindow({
    x: initial.x,
    y: initial.y,
    width: initial.width,
    height: initial.height,
    frame: false,
    transparent: true,
    resizable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    hasShadow: false,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: true,
      sandbox: true,
      backgroundThrottling: false,
    },
  });
  floatingWindow.setAlwaysOnTop(true, 'screen-saver');
  floatingWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  floatingWindow.loadFile(path.join(__dirname, '..', 'renderer', 'floating.html'));
  floatingWindow.webContents.on('did-finish-load', () => {
    floatingWindow?.webContents.send('aether:pilot-state', pilotUiState);
    floatingWindow?.webContents.send('aether:backend-status', { status: backendStatus, error: backendIssue });
    floatingWindow?.webContents.send('aether:hotkey-info', {
      talk: registeredTalkHotkey,
      toggle: registeredToggleHotkey,
    });
  });
  floatingWindow.on('closed', () => { floatingWindow = null; });
  return floatingWindow;
}

function createOverlayWindow() {
  if (overlayWindow && !overlayWindow.isDestroyed()) return overlayWindow;
  const disp = screen.getPrimaryDisplay();
  overlayWindow = new BrowserWindow({
    x: disp.bounds.x,
    y: disp.bounds.y,
    width: disp.bounds.width,
    height: disp.bounds.height,
    frame: false,
    transparent: true,
    resizable: false,
    focusable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    hasShadow: false,
    enableLargerThanScreen: true,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: true,
      sandbox: true,
      backgroundThrottling: false,
    },
  });
  overlayWindow.setIgnoreMouseEvents(true, { forward: true });
  overlayWindow.setAlwaysOnTop(true, 'screen-saver');
  overlayWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  overlayWindow.loadFile(path.join(__dirname, '..', 'renderer', 'overlay.html'));
  overlayWindow.on('closed', () => { overlayWindow = null; });
  return overlayWindow;
}

function registerGlobalHotkeys() {
  try {
    const talkCands = [
      ['CommandOrControl+Shift+Space', 'Ctrl+Shift+Space'],
      ['CommandOrControl+Alt+Space', 'Ctrl+Alt+Space'],
    ];
    for (const [accel, lbl] of talkCands) {
      if (globalShortcut.register(accel, () => {
        showFloatingOrb({ expanded: floatExpanded });
        emitToRenderer('aether:float-command', { command: 'voice-toggle' });
      })) {
        registeredTalkHotkey = lbl;
        break;
      }
    }
    const togCands = [
      ['CommandOrControl+Shift+A', 'Ctrl+Shift+A'],
      ['Alt+Shift+A', 'Alt+Shift+A'],
    ];
    for (const [accel, lbl] of togCands) {
      if (globalShortcut.register(accel, () => {
        showFloatingOrb({ expanded: !floatExpanded });
      })) {
        registeredToggleHotkey = lbl;
        break;
      }
    }
  } catch (_) {}
  pilotUiState.hotkeyLabel = registeredTalkHotkey;
  pilotUiState.toggleHotkeyLabel = registeredToggleHotkey;
  emitToAll('aether:hotkey-info', { talk: registeredTalkHotkey, toggle: registeredToggleHotkey });
  emitToAll('aether:pilot-state', pilotUiState);
}

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1420,
    height: 880,
    minWidth: 1020,
    minHeight: 680,
    frame: false,
    titleBarStyle: 'hidden',
    backgroundColor: '#040812',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: true,
      sandbox: true,
      backgroundThrottling: false,
    },
  });

  mainWindow.once('ready-to-show', () => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.show();
  });

  mainWindow.on('minimize', () => { showFloatingOrb({ expanded: false }); });
  mainWindow.on('hide', () => { if (!appQuitting) showFloatingOrb({ expanded: false }); });
  mainWindow.on('show', () => { refreshFloatingVisibilityForStudio(); });
  mainWindow.on('focus', () => { refreshFloatingVisibilityForStudio(); });
  mainWindow.on('blur', () => { setTimeout(() => refreshFloatingVisibilityForStudio(), 120); });

  mainWindow.on('closed', () => {
    mainWindow = null;
    if (appQuitting || process.platform !== 'darwin') {
      appQuitting = true;
      try { if (floatingWindow && !floatingWindow.isDestroyed()) floatingWindow.destroy(); } catch (_) {}
      try { if (overlayWindow && !overlayWindow.isDestroyed()) overlayWindow.destroy(); } catch (_) {}
    }
  });

  mainWindow.loadFile(path.join(__dirname, '..', 'renderer', 'index.html'));
  mainWindow.webContents.on('did-finish-load', () => {
    if (stopBackendEvents) stopBackendEvents();
    stopBackendEvents = streamBackendEvents({
      baseUrl: BACKEND_URL,
      headers: { 'x-mba-voice-token': voiceToken },
      onEvent: (event) => {
        emitToAll('aether:backend-event', event);
        if (event?.type === 'target_preview' || event?.type === 'pilot_halted') {
          handleTargetPreviewEvent(event);
        } else if (event?.type === 'pilot_mode') {
          if (event.mode) pilotUiState.mode = event.mode;
          if (event.targetApp !== undefined) pilotUiState.targetApp = String(event.targetApp || '');
          emitToAll('aether:pilot-state', pilotUiState);
          refreshTrayMenu();
        } else if (event?.type === 'snapshot' && event.pilot) {
          if (event.pilot.mode) pilotUiState.mode = event.pilot.mode;
          if (event.pilot.targetApp !== undefined) pilotUiState.targetApp = String(event.pilot.targetApp || '');
          emitToAll('aether:pilot-state', pilotUiState);
          refreshTrayMenu();
        }
      },
      onStatus: (event) => emitToAll('aether:backend-event', event),
    });
    mainWindow?.webContents.send('aether:hotkey-info', { talk: registeredTalkHotkey, toggle: registeredToggleHotkey });
    mainWindow?.webContents.send('aether:pilot-state', pilotUiState);
  });
}

function ensureWakeService() {
  if (wakeService) return wakeService;
  wakeService = new WakeWordService({
    onEvent: (ev) => {
      pilotUiState.wakeArmed = Boolean(ev?.armed);
      pilotUiState.wakeState = String(ev?.state || 'off');
      emitToAll('aether:pilot-state', pilotUiState);
      emitToAll('aether:wake-event', ev);
      refreshTrayMenu();
      if (!ev) return;
      if (ev.kind === 'wake') {
        if (!pilotUiState.liveMicActive) {
          wakeService.pauseForVoice();
          emitToRenderer('aether:float-command', { command: 'voice-toggle', fromWake: true });
        }
      } else if (ev.kind === 'command' && ev.command) {
        localBridgeHttp('POST', '/pilot/run', {
          text: ev.command,
          mode: pilotUiState.mode || 'background',
          targetApp: pilotUiState.targetApp || '',
          async: true,
        }).catch(() => {});
      } else if (ev.kind === 'stop') {
        localBridgeHttp('POST', '/pilot/stop', {}).catch(() => {});
        if (pilotUiState.liveMicActive) {
          emitToRenderer('aether:float-command', { command: 'voice-stop' });
        }
      }
    },
  });
  return wakeService;
}

function registerIpcHandlers() {
  ipcMain.handle('aether:bridge-call', async (_e, payload = {}) => {
    const route = String(payload.route || '').trim();
    if (!route.startsWith('/')) return { ok: false, error: 'Invalid route' };
    return localBridgeHttp(payload.method || 'GET', route, payload.body);
  });

  ipcMain.handle('aether:get-settings', async () => ({
    hasGeminiKey: Boolean(cachedKeys.gemini),
    hasOpenRouterKey: Boolean(cachedKeys.openrouter),
    hasComposioKey: Boolean(cachedKeys.composio),
  }));

  ipcMain.handle('aether:backend-status', async () => ({ status: backendStatus, error: backendIssue }));

  ipcMain.handle('aether:phone-status', async () => getFullPhoneStatus());
  ipcMain.handle('aether:phone-start', async () => startPhoneBridge({ forceRestart: true }));
  ipcMain.handle('aether:phone-stop', async () => {
    savePhoneConfig({ autoStart: false });
    stopPhoneBridgeProcess();
    return getFullPhoneStatus();
  });
  ipcMain.handle('aether:phone-config', async (_e, payload = {}) => {
    const ud = app.getPath('userData');
    if (typeof payload.tunnelToken === 'string' && payload.tunnelToken.trim()) {
      saveKey({ aetherUserDataDir: ud }, 'tunnel', payload.tunnelToken.trim());
    }
    savePhoneConfig({
      autoStart: payload.autoStart !== undefined ? Boolean(payload.autoStart) : true,
      customPublicUrl: payload.customPublicUrl,
      preferTailscale: payload.preferTailscale,
    });
    return startPhoneBridge({ forceRestart: true });
  });
  ipcMain.handle('aether:phone-tailscale', async () => {
    const ts = await detectTailscaleServe();
    if (ts.url) {
      savePhoneConfig({ autoStart: true, preferTailscale: true });
      await startPhoneBridge({ forceRestart: true });
      return { ok: true, ...ts, status: await getFullPhoneStatus() };
    }
    return {
      ok: false,
      installed: Boolean(ts.installed),
      message: ts.installed
        ? 'Tailscale installed hai — system tray mein Tailscale par Sign In karein, phir dobara click karein (hamesha ke liye ek fixed HTTPS URL milega).'
        : 'Permanent Zero-QR HTTPS ke liye Tailscale install karein: winget install Tailscale.Tailscale (PC aur Phone par same account login karein).',
      status: await getFullPhoneStatus(),
    };
  });

  ipcMain.handle('aether:restart-backend', async () => {
    backendRestartAttempts = 0;
    await ensurePythonBackendRunning();
    return { status: backendStatus };
  });

  ipcMain.handle('aether:save-keys', async (_e, payload = {}) => {
    const ud = app.getPath('userData');
    for (const k of ['gemini', 'openrouter', 'composio']) {
      if (typeof payload[k] === 'string' && payload[k].trim()) {
        saveKey({ aetherUserDataDir: ud }, k, payload[k].trim());
        cachedKeys[k] = payload[k].trim();
      }
    }
    await syncKeysToBackend();
    if (cachedKeys.gemini && typeof liveMouth?.prewarm === 'function') {
      liveMouth.prewarm(cachedKeys.gemini, 'Aoede').catch(() => {});
    }
    return {
      ok: true,
      hasGeminiKey: Boolean(cachedKeys.gemini),
      hasOpenRouterKey: Boolean(cachedKeys.openrouter),
      hasComposioKey: Boolean(cachedKeys.composio),
    };
  });

  ipcMain.handle('aether:pick-files', async () => {
    if (!mainWindow) return [];
    const res = await dialog.showOpenDialog(mainWindow, {
      properties: ['openFile', 'multiSelections'],
    });
    return res.canceled ? [] : res.filePaths;
  });

  ipcMain.handle('aether:open-external', async (_e, rawUrl) => {
    const u = String(rawUrl || '').trim();
    if (/^https?:\/\//i.test(u)) {
      await shell.openExternal(u);
      return true;
    }
    return false;
  });

  ipcMain.handle('aether:copy-text', async (_e, txt) => {
    clipboard.writeText(String(txt || ''));
    return true;
  });

  ipcMain.handle('aether:window-control', (_e, action) => {
    if (action === 'float') {
      showFloatingOrb({ expanded: false, hideStudio: true });
      return true;
    }
    if (action === 'studio') {
      showMainStudio({ hideOrb: true });
      return true;
    }
    if (!mainWindow || mainWindow.isDestroyed()) return false;
    if (action === 'minimize') mainWindow.minimize();
    else if (action === 'maximize') {
      if (mainWindow.isMaximized()) mainWindow.unmaximize();
      else mainWindow.maximize();
    } else if (action === 'close') {
      appQuitting = true;
      mainWindow.close();
    }
    return true;
  });

  ipcMain.handle('aether:float-state', async () => ({
    ...pilotUiState,
    backendStatus,
    backendIssue,
  }));

  ipcMain.handle('aether:float-action', async (_e, payload = {}) => {
    const action = String(payload.action || '');
    if (action === 'expand') {
      showFloatingOrb({ expanded: true });
      return { ok: true, expanded: true };
    }
    if (action === 'collapse') {
      setFloatingExpanded(false, { focus: false });
      return { ok: true, expanded: false };
    }
    if (action === 'hide-orb') {
      orbPinnedClosed = true;
      floatExpanded = false;
      pilotUiState.expanded = false;
      if (floatingWindow && !floatingWindow.isDestroyed()) floatingWindow.hide();
      return { ok: true };
    }
    if (action === 'open-studio') {
      showMainStudio({ hideOrb: true });
      return { ok: true };
    }
    if (action === 'open-settings') {
      showMainStudio({ hideOrb: true });
      emitToRenderer('aether:float-command', { command: 'open-drawer', tab: 'settings' });
      return { ok: true };
    }
    if (action === 'open-drawer') {
      showMainStudio({ hideOrb: true });
      emitToRenderer('aether:float-command', { command: 'open-drawer', tab: payload.tab || 'pc' });
      return { ok: true };
    }
    if (action === 'voice-toggle') {
      emitToRenderer('aether:float-command', { command: 'voice-toggle' });
      return { ok: true };
    }
    if (action === 'prompt') {
      emitToRenderer('aether:float-command', {
        command: 'run-prompt',
        text: String(payload.text || ''),
        mode: payload.mode || pilotUiState.mode,
        targetApp: payload.targetApp !== undefined ? payload.targetApp : pilotUiState.targetApp,
      });
      return { ok: true };
    }
    if (action === 'mode-set') {
      return setPilotModeFromMain(payload.mode, payload.targetApp);
    }
    if (action === 'drag-move' && floatingWindow && !floatingWindow.isDestroyed() && !floatExpanded) {
      const b = clampWorkBounds(Number(payload.x || 0), Number(payload.y || 0), ORB_SIZE, ORB_SIZE);
      floatingWindow.setBounds(b);
      return { ok: true, ...b };
    }
    if (action === 'drag-end' && floatingWindow && !floatingWindow.isDestroyed() && !floatExpanded) {
      const b = clampWorkBounds(Number(payload.x || 0), Number(payload.y || 0), ORB_SIZE, ORB_SIZE);
      floatingWindow.setBounds(b);
      saveOrbPos(b.x, b.y);
      return { ok: true, ...b };
    }
    return { ok: false, error: 'Unknown float action' };
  });

  ipcMain.on('aether:voice-energy', (_e, payload = {}) => {
    if (floatingWindow && !floatingWindow.isDestroyed()) {
      floatingWindow.webContents.send('aether:voice-energy', payload);
    }
  });

  ipcMain.on('aether:pilot-sync', (_e, payload = {}) => {
    if (payload.mode && ['dry_run', 'background', 'drive'].includes(payload.mode)) {
      pilotUiState.mode = payload.mode;
    }
    if (payload.targetApp !== undefined) pilotUiState.targetApp = String(payload.targetApp || '');
    if (payload.persona) pilotUiState.persona = String(payload.persona);
    if (payload.systemState) pilotUiState.systemState = String(payload.systemState);
    if (payload.systemLabel !== undefined) pilotUiState.systemLabel = String(payload.systemLabel);
    if (payload.liveMicActive !== undefined) pilotUiState.liveMicActive = Boolean(payload.liveMicActive);
    if (liveSession && typeof liveSession.setPilotOptions === 'function') {
      liveSession.setPilotOptions({ pilotMode: pilotUiState.mode, targetApp: pilotUiState.targetApp });
    }
    emitToAll('aether:pilot-state', pilotUiState);
    refreshTrayMenu();
  });

  ipcMain.handle('aether:wake-status', async () => ensureWakeService().getStatus());
  ipcMain.handle('aether:wake-toggle', async (_e, payload = {}) => {
    const svc = ensureWakeService();
    const want = payload.enabled === undefined ? !svc.armed : Boolean(payload.enabled);
    return want ? svc.enable() : svc.disable();
  });

  ipcMain.handle('aether:voice-start', async (_e, payload = {}) => {
    if (wakeService) wakeService.pauseForVoice();
    if (!liveSession) {
      liveSession = new GeminiLiveSession({
        bridgeRequestFn: localBridgeHttp,
        onEvent: (ev) => {
          emitToAll('aether:voice-event', ev);
          if (ev?.type === 'ready') {
            pilotUiState.liveMicActive = true;
            emitToAll('aether:pilot-state', pilotUiState);
            refreshTrayMenu();
          } else if (ev?.type === 'closed' || ev?.type === 'error') {
            pilotUiState.liveMicActive = false;
            emitToAll('aether:pilot-state', pilotUiState);
            refreshTrayMenu();
            if (wakeService) setTimeout(() => wakeService?.resumeAfterVoice(), 800);
          }
        },
      });
    }
    const ok = await liveSession.connect({
      apiKey: cachedKeys.gemini,
      persona: payload.persona || pilotUiState.persona || 'mira',
      pilotMode: payload.pilotMode || pilotUiState.mode || 'background',
      targetApp: payload.targetApp !== undefined ? payload.targetApp : pilotUiState.targetApp,
    });
    if (ok) {
      pilotUiState.liveMicActive = true;
      emitToAll('aether:pilot-state', pilotUiState);
      refreshTrayMenu();
    } else if (wakeService) {
      wakeService.resumeAfterVoice();
    }
    return { ok };
  });

  ipcMain.handle('aether:voice-stop', async () => {
    if (liveSession) liveSession.disconnect();
    pilotUiState.liveMicActive = false;
    emitToAll('aether:pilot-state', pilotUiState);
    refreshTrayMenu();
    if (wakeService) setTimeout(() => wakeService?.resumeAfterVoice(), 600);
    return { ok: true };
  });

  ipcMain.on('aether:voice-pcm', (_e, base64) => {
    if (liveSession) liveSession.sendAudioPcm(base64);
  });

  ipcMain.on('aether:voice-audio-end', () => {
    if (liveSession) liveSession.sendAudioStreamEnd();
  });

  ipcMain.handle('aether:voice-text', async (_e, payload = {}) => {
    const ok = liveSession ? liveSession.sendText(payload.text) : false;
    return { ok };
  });

  ipcMain.handle('aether:tts-live-mouth', async (_e, payload = {}) => {
    const streamId = String(payload.streamId || Date.now());
    const key = cachedKeys.gemini || process.env.GEMINI_API_KEY || '';
    if (!key) return { ok: false, error: 'Missing Gemini key' };
    const voiceName = String(payload.voice || (payload.persona === 'apex' ? 'Charon' : payload.persona === 'core' ? 'Kore' : 'Aoede'));
    const validVoices = ['Aoede', 'Charon', 'Kore', 'Leda', 'Zephyr', 'Fenrir', 'Orus', 'Puck'];
    const pickedVoice = validVoices.includes(voiceName)
      ? voiceName
      : (payload.persona === 'apex' ? 'Charon' : payload.persona === 'core' ? 'Kore' : 'Aoede');
    const res = await liveMouth.speak({
      apiKey: key,
      text: payload.text || '',
      persona: payload.persona || 'mira',
      voiceName: pickedVoice,
      emotion: payload.emotion || '',
      accent: payload.accent || 'auto',
      rate: Number(payload.rate || 1.04),
      onChunk: (b64) => emitToRenderer('aether:tts-chunk', { streamId, type: 'chunk', audio: b64, model: 'gemini-3.8-live-mouth', voice: pickedVoice }),
    });
    emitToRenderer('aether:tts-chunk', { streamId, type: 'done' });
    return { ...res, provider: 'gemini-3.8-live', model: 'gemini-3.8-live-mouth', voice: pickedVoice };
  });

  ipcMain.handle('aether:tts-stream', async (_e, payload = {}) => {
    return new Promise((resolve) => {
      const streamId = String(payload.streamId || Date.now());
      const rawBody = JSON.stringify({
        text: payload.text || '',
        persona: payload.persona || 'mira',
        provider: payload.provider || 'auto',
        voice: payload.voice || '',
        emotion: payload.emotion || '',
        rate: Number(payload.rate || 1.05),
        deferFallbackToClient: Boolean(payload.deferFallbackToClient),
      });
      const req = http.request(`${BACKEND_URL}/tts/stream`, {
        method: 'POST',
        timeout: 30000,
        headers: {
          'content-type': 'application/json',
          'content-length': Buffer.byteLength(rawBody),
          ...(voiceToken ? { 'x-mba-voice-token': voiceToken, 'x-stonic-voice-token': voiceToken } : {}),
        },
      }, (res) => {
        let buf = '';
        let chunks = 0;
        let usedFallback = false;
        let meta = {};
        res.on('data', (d) => {
          buf += d.toString('utf8');
          let nl;
          while ((nl = buf.indexOf('\n')) !== -1) {
            const line = buf.slice(0, nl).trim();
            buf = buf.slice(nl + 1);
            if (!line) continue;
            try {
              const obj = JSON.parse(line);
              if (obj.type === 'chunk') chunks += 1;
              if (obj.type === 'fallback') usedFallback = true;
              if (obj.provider || obj.model || obj.voice) {
                meta = { provider: obj.provider || 'gemini-tts', model: obj.model || '', voice: obj.voice || '' };
              }
              emitToRenderer('aether:tts-chunk', { streamId, ...obj });
            } catch (_) {}
          }
        });
        res.on('end', () => {
          resolve({ ok: chunks > 0 || usedFallback, chunks, usedFallback, ...meta });
        });
      });
      req.on('error', (err) => resolve({ ok: false, error: err.message || 'Stream error' }));
      req.on('timeout', () => {
        req.destroy();
        resolve({ ok: false, error: 'TTS stream timeout' });
      });
      req.write(rawBody);
      req.end();
    });
  });
}

const gotSingleInstanceLock = typeof app.requestSingleInstanceLock === 'function' ? app.requestSingleInstanceLock() : true;
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });
}

app.whenReady().then(async () => {
  if (!gotSingleInstanceLock) return;
  app.setName('AetherOS');
  session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) => {
    callback(permission === 'media' || permission === 'audioCapture' || permission === 'speaker-selection' || permission === 'clipboard-read');
  });
  session.defaultSession.setPermissionCheckHandler((_wc, permission) => {
    return permission === 'media' || permission === 'audioCapture' || permission === 'speaker-selection' || permission === 'clipboard-read';
  });

  const ud = app.getPath('userData');
  voiceToken = resolveOrCreateBackendToken({ aetherUserDataDir: ud });
  cachedKeys = loadAllKeys({ aetherUserDataDir: ud });
  process.env.MBA_VOICE_TOKEN = voiceToken;
  process.env.STONIC_VOICE_TOKEN = voiceToken;

  registerIpcHandlers();
  createAppTray();
  createMainWindow();
  createFloatingWindow();
  createOverlayWindow();
  registerGlobalHotkeys();
  ensurePythonBackendRunning().catch(() => {});
  startBackendWatchdog();
  if (cachedKeys.gemini && typeof liveMouth?.prewarm === 'function') {
    Promise.resolve(liveMouth.prewarm(cachedKeys.gemini, 'Aoede')).catch(() => {});
  }

  app.on('activate', () => {
    if (!mainWindow || mainWindow.isDestroyed()) createMainWindow();
    else showMainStudio({ hideOrb: true });
  });
});

app.on('before-quit', () => {
  appQuitting = true;
  try { globalShortcut.unregisterAll(); } catch (_) {}
  if (overlayHideTimer) clearTimeout(overlayHideTimer);
  if (stopBackendEvents) stopBackendEvents();
  if (backendWatchTimer) clearInterval(backendWatchTimer);
  stopPhoneBridgeProcess();
  try { if (wakeService) wakeService.disable(); } catch (_) {}
  try { if (liveSession) liveSession.disconnect(); } catch (_) {}
  try { if (liveMouth) liveMouth.disconnect(); } catch (_) {}
  try { if (floatingWindow && !floatingWindow.isDestroyed()) floatingWindow.destroy(); } catch (_) {}
  try { if (overlayWindow && !overlayWindow.isDestroyed()) overlayWindow.destroy(); } catch (_) {}
  try { if (tray) tray.destroy(); } catch (_) {}
  try {
    if (backendChildPid) {
      if (process.platform === 'win32') {
        execFileSync('taskkill', ['/PID', String(backendChildPid), '/T', '/F'], {
          windowsHide: true,
          stdio: 'ignore',
          timeout: 2500,
        });
      } else {
        process.kill(backendChildPid, 'SIGKILL');
      }
    }
  } catch (_) {
    // Ignore cleanup errors
  } finally {
    backendChildPid = null;
    cachedKeys = {};
  }
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
