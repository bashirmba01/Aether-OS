'use strict';

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const ENC_MARK = 'aether-dpapi-v1';

function getElectronSafeStorage() {
  // DPAPI safeStorage only exists inside the Electron main process on
  // Windows. Check before require('electron'): in plain Node that require
  // resolves to the Electron binary path and can trigger a binary download.
  if (process.platform !== 'win32' || !process.versions.electron) return null;
  try {
    const { safeStorage } = require('electron');
    if (safeStorage && safeStorage.isEncryptionAvailable()) {
      return safeStorage;
    }
  } catch (_) {}
  return null;
}

function readJsonSecretFile(filePath, preferredFields = ['token', 'apiKey', 'key', 'value']) {
  try {
    if (!filePath || !fs.existsSync(filePath)) return '';

    // Check if it's a legacy plaintext path
    const isLegacy = filePath.toLowerCase().includes('d:\\school\\ai agent');

    const raw = fs.readFileSync(filePath, 'utf8');
    let obj = JSON.parse(raw);

    if (obj && typeof obj === 'object' && typeof obj.data === 'string' && String(obj.enc || '').includes('dpapi')) {
      const ss = getElectronSafeStorage();
      if (!ss) return '';
      obj = JSON.parse(ss.decryptString(Buffer.from(obj.data, 'base64')));
    } else if (isLegacy) {
      console.warn(`[SECURITY] Loading key from legacy plaintext path: ${filePath}. Consider migrating to secure storage.`);
    }

    if (!obj || typeof obj !== 'object') return '';
    for (const f of preferredFields) {
      if (typeof obj[f] === 'string' && obj[f].trim()) return obj[f].trim();
    }
    for (const v of Object.values(obj)) {
      if (typeof v === 'string' && v.trim().length > 10 && v.trim() !== ENC_MARK) return v.trim();
    }
  } catch (_) {}
  return '';
}

function writeJsonSecretFile(filePath, payload) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const text = JSON.stringify(payload, null, 2);
  const ss = getElectronSafeStorage();
  if (ss) {
    const encrypted = ss.encryptString(text).toString('base64');
    fs.writeFileSync(filePath, JSON.stringify({ enc: ENC_MARK, data: encrypted }, null, 2), { encoding: 'utf8', mode: 0o600 });
  } else {
    fs.writeFileSync(filePath, text, { encoding: 'utf8', mode: 0o600 });
  }
}

function resolveCandidatePaths(appDataDir, aetherUserDataDir, fileName) {
  return [
    aetherUserDataDir ? path.join(aetherUserDataDir, 'Storage', fileName) : '',
    appDataDir ? path.join(appDataDir, 'AetherOS', 'Storage', fileName) : '',
    appDataDir ? path.join(appDataDir, 'MBACopilotPro', 'Storage', fileName) : '',
    appDataDir ? path.join(appDataDir, 'Stonic AI', 'Storage', fileName) : '',
    path.join('D:\\school\\ai agent', fileName),
  ].filter(Boolean);
}

function migrateLegacyKeyIfSafe({ appDataDir = '', aetherUserDataDir = '' }, fileName, keyVal) {
  const ss = getElectronSafeStorage();
  if (!ss || !keyVal) return false;
  const baseDir = aetherUserDataDir || (appDataDir ? path.join(appDataDir, 'AetherOS') : '');
  if (!baseDir) return false;
  const dest = path.join(baseDir, 'Storage', fileName);
  try {
    if (!fs.existsSync(dest)) {
      writeJsonSecretFile(dest, { token: keyVal, migratedFromLegacy: true, updatedAt: Date.now() });
      return true;
    }
  } catch (_) {}
  return false;
}

function loadAllKeys({ appDataDir = process.env.APPDATA || '', aetherUserDataDir = '' } = {}) {
  const specs = [
    { id: 'gemini', file: 'gemini_key.json', env: 'GEMINI_API_KEY' },
    { id: 'openrouter', file: 'openrouter_key.json', env: 'OPENROUTER_API_KEY' },
    { id: 'composio', file: 'composio_key.json', env: 'COMPOSIO_API_KEY' },
  ];
  const keys = {};
  for (const s of specs) {
    let val = '';
    let fromPath = '';
    for (const p of resolveCandidatePaths(appDataDir, aetherUserDataDir, s.file)) {
      val = readJsonSecretFile(p);
      if (val) {
        fromPath = p;
        break;
      }
    }
    if (val && fromPath.toLowerCase().includes('d:\\school\\ai agent')) {
      migrateLegacyKeyIfSafe({ appDataDir, aetherUserDataDir }, s.file, val);
    }
    if (!val && process.env[s.env]) val = String(process.env[s.env]).trim();
    keys[s.id] = val;
  }
  return keys;
}

function saveKey({ aetherUserDataDir, appDataDir = process.env.APPDATA || '' }, id, token) {
  const fileMap = {
    gemini: 'gemini_key.json',
    openrouter: 'openrouter_key.json',
    composio: 'composio_key.json',
    tunnel: 'tunnel_key.json',
  };
  const fn = fileMap[id];
  if (!fn) throw new Error(`Unknown key slot: ${id}`);
  const clean = String(token || '').trim();
  if (!aetherUserDataDir && !appDataDir) {
    throw new Error('saveKey: no user-data directory available');
  }
  const baseDir = aetherUserDataDir || path.join(appDataDir, 'AetherOS');
  const dest = path.join(baseDir, 'Storage', fn);
  writeJsonSecretFile(dest, { token: clean, updatedAt: Date.now() });
  return true;
}

function resolveOrCreateBackendToken({ appDataDir = process.env.APPDATA || '', aetherUserDataDir = '' } = {}) {
  const envTok = String(process.env.MBA_VOICE_TOKEN || process.env.STONIC_VOICE_TOKEN || '').trim();
  if (envTok.length >= 32) return envTok;

  // Only include the legacy AppData path when APPDATA is actually known;
  // path.join('', ...) would silently become a cwd-relative token file.
  const candidates = [
    appDataDir ? path.join(appDataDir, 'MBACopilotPro', 'session_token.txt') : '',
    aetherUserDataDir ? path.join(aetherUserDataDir, 'session_token.txt') : '',
  ].filter(Boolean);

  for (const tf of candidates) {
    try {
      if (fs.existsSync(tf)) {
        const tok = fs.readFileSync(tf, 'utf8').trim();
        if (tok.length >= 32) return tok;
      }
    } catch (_) {}
  }

  const fresh = crypto.randomBytes(32).toString('hex');
  const writeTo = candidates[0];
  if (writeTo) {
    try {
      fs.mkdirSync(path.dirname(writeTo), { recursive: true });
      fs.writeFileSync(writeTo, fresh, { encoding: 'utf8', mode: 0o600 });
    } catch (_) {}
  }
  return fresh;
}

module.exports = {
  ENC_MARK,
  readJsonSecretFile,
  writeJsonSecretFile,
  loadAllKeys,
  saveKey,
  resolveOrCreateBackendToken,
};
