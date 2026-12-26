'use strict';

const fs = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');
const { spawn } = require('node:child_process');

const DEFAULT_SPEC = JSON.parse(
  fs.readFileSync(path.join(__dirname, 'wake-phrases.json'), 'utf8')
);

class WakeSessionTracker {
  constructor(spec = DEFAULT_SPEC, windowMs = 30000) {
    this.spec = spec || DEFAULT_SPEC;
    this.windowMs = Number(windowMs) || 30000;
    this.awakeUntil = 0;
  }

  hear(raw, now = Date.now()) {
    let s = String(raw || '')
      .trim()
      .toLowerCase()
      .replace(/[,.!?]+/g, '')
      .replace(/\s+/g, ' ');
    if (!s) return null;

    const wakeList = Array.isArray(this.spec.wake) ? this.spec.wake : [];
    const prefix = wakeList.find((p) => s === p || s.startsWith(`${p} `));
    if (prefix) s = s.slice(prefix.length).trim();

    const commands = this.spec.commands || {};
    const command = Object.keys(commands).find((k) =>
      Array.isArray(commands[k]) && commands[k].includes(s)
    );

    if (command === 'stop') {
      this.awakeUntil = 0;
      return { kind: 'stop', command: 'stop', prefix: prefix || '' };
    }
    if (!prefix && now >= this.awakeUntil) return null;
    if (command === 'sleep') {
      this.awakeUntil = 0;
      return { kind: 'sleep', command: 'sleep', prefix: prefix || '' };
    }
    if (!command && (!prefix || s)) return null;

    this.awakeUntil = now + this.windowMs;
    if (command) {
      return { kind: 'command', command, prefix: prefix || '' };
    }
    return { kind: 'wake', command: '', prefix: prefix || '' };
  }
}

class WakeWordService {
  constructor({ onEvent, spawnFn = spawn, platform = process.platform } = {}) {
    this.onEvent = onEvent || (() => {});
    this.spawnFn = spawnFn;
    // Injectable so the lifecycle can be unit-tested with a mock spawner on
    // non-Windows machines; production always uses the real platform.
    this.platform = platform;
    this.armed = false;
    this.pausedForVoice = false;
    this.state = 'off'; // off | starting | armed | awake | paused
    this.child = null;
    this.rl = null;
    this.tracker = new WakeSessionTracker();
    this._awakeTimer = null;
  }

  getStatus() {
    return {
      supported: this.platform === 'win32',
      armed: this.armed,
      pausedForVoice: this.pausedForVoice,
      state: this.state,
    };
  }

  _emit(kind, detail = {}) {
    this.onEvent({
      kind,
      ...this.getStatus(),
      ...detail,
    });
  }

  enable() {
    if (this.platform !== 'win32') {
      this.state = 'off';
      this.armed = false;
      this._emit('error', { message: 'Local wake listener currently requires Windows System.Speech.' });
      return this.getStatus();
    }
    this.armed = true;
    this.pausedForVoice = false;
    this._startWorker();
    return this.getStatus();
  }

  disable() {
    this.armed = false;
    this.pausedForVoice = false;
    this._stopWorker();
    this.state = 'off';
    this._emit('status', { message: 'Wake word disabled' });
    return this.getStatus();
  }

  pauseForVoice() {
    if (!this.armed) return;
    this.pausedForVoice = true;
    this._stopWorker();
    this.state = 'paused';
    this._emit('status', { message: 'Wake listener paused while live voice active' });
  }

  resumeAfterVoice() {
    if (!this.armed) return;
    this.pausedForVoice = false;
    this._startWorker();
  }

  _stopWorker() {
    if (this._awakeTimer) {
      clearTimeout(this._awakeTimer);
      this._awakeTimer = null;
    }
    try { if (this.rl) this.rl.close(); } catch (_) {}
    this.rl = null;
    const proc = this.child;
    this.child = null;
    if (proc) {
      try { proc.kill(); } catch (_) {}
    }
  }

  _startWorker() {
    if (this.child || !this.armed || this.platform !== 'win32') return;
    const sysRoot = process.env.SystemRoot || 'C:\\Windows';
    const psExe = path.join(sysRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
    const scriptPath = path.join(__dirname, 'wake-worker.ps1').replace(`app.asar${path.sep}`, `app.asar.unpacked${path.sep}`);
    if (!fs.existsSync(scriptPath)) {
      this.armed = false;
      this.state = 'off';
      this._emit('error', { message: 'wake-worker.ps1 not found' });
      return;
    }
    this.state = 'starting';
    this._emit('status', { message: 'Starting "Hey MIRA" wake listener...' });
    const child = (this.child = this.spawnFn(
      psExe,
      ['-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', scriptPath],
      {
        windowsHide: true,
        stdio: ['ignore', 'pipe', 'ignore'],
      }
    ));
    const onFail = () => {
      if (this.child !== child) return;
      this._stopWorker();
      if (this.armed && !this.pausedForVoice) {
        this.armed = false;
        this.state = 'off';
        this._emit('error', { message: 'Check microphone & Windows en-US Speech Recognition.' });
      }
    };
    child.on('error', onFail);
    child.on('exit', onFail);
    this.rl = readline.createInterface({ input: child.stdout });
    this.rl.on('line', (rawLine) => {
      if (this.child !== child) return;
      const line = String(rawLine || '').trim();
      if (line === 'READY') {
        this.state = 'armed';
        this._emit('status', { message: 'Say "Hey MIRA" or "Hey Aether" to wake' });
        return;
      }
      if (!line.startsWith('HEARD ')) return;
      const ev = this.tracker.hear(line.slice(6));
      if (!ev) return;
      if (ev.kind === 'sleep') {
        if (this._awakeTimer) clearTimeout(this._awakeTimer);
        this.state = 'armed';
        this._emit('sleep', { message: 'Wake returned to standby' });
        return;
      }
      if (ev.kind === 'stop') {
        this._emit('stop', { command: 'stop', prefix: ev.prefix, message: 'Voice stop requested' });
        return;
      }
      this.state = 'awake';
      if (this._awakeTimer) clearTimeout(this._awakeTimer);
      this._awakeTimer = setTimeout(() => {
        if (this.armed && !this.pausedForVoice && this.state === 'awake') {
          this.state = 'armed';
          this._emit('status', { message: 'Say "Hey MIRA" or "Hey Aether" to wake' });
        }
      }, 30000);
      this._emit(ev.kind, ev);
    });
  }
}

module.exports = { WakeSessionTracker, WakeWordService };
