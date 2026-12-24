// Reliable WebAudio Engine for Aether OS:
// - Uses native OS sample rate AudioContext (avoids 24kHz hardware rejection on Windows headsets/Bluetooth)
// - Silent GainNode mic capture loop (prevents speaker echo/AEC mute)
// - Selectable input/output deviceIds (including Virtual Audio Cables for live calls)
// - Multi-format playback: 24kHz PCM16, MP3, WAV, + browser speechSynthesis last-resort fallback

export class AetherAudioEngine {
  constructor(onEnergy = () => {}) {
    this.onEnergy = onEnergy;
    this.playCtx = null;
    this.analyser = null;
    this.nextPlayTime = 0;
    this.activeSources = new Set();

    this.micStream = null;
    this.micCtx = null;
    this.micSource = null;
    this.micAnalyser = null;
    this.micProc = null;
    this.micZeroGain = null;
    this.recording = false;

    this.inputDeviceId = '';
    this.outputDeviceId = '';
    this.playbackRate = 1.04;
    this._pcmPending = [];
    this._pcmPendingBytes = 0;
    this._pcmCarryByte = null;
    this._pcmStarted = false;
    this._playbackHoldUntil = 0;
    this._bargeInFrames = 0;
    this._micPreRoll = [];
    this._micPreRollMax = 6;
    this._micInSpeech = false;
    this._resumingPromise = null;
    this.ttsAudio = null;

    this._energyRaf = 0;
    this._startEnergyLoop();
  }

  _ensurePlayCtx() {
    if (!this.playCtx) {
      this.playCtx = new AudioContext();
      this.analyser = this.playCtx.createAnalyser();
      this.analyser.fftSize = 256;
      this.analyser.connect(this.playCtx.destination);
      if (this.outputDeviceId && typeof this.playCtx.setSinkId === 'function') {
        this.playCtx.setSinkId(this.outputDeviceId).catch(() => {});
      }
    }
    if (this.playCtx.state === 'suspended' && !this._resumingPromise) {
      this._resumingPromise = Promise.resolve(this.playCtx.resume())
        .catch(() => {})
        .finally(() => {
          this._resumingPromise = null;
          if (this._pcmPendingBytes > 0 && this.playCtx?.state === 'running') {
            this.enqueuePcm24k('', false);
          }
        });
    }
    return this.playCtx;
  }

  async listDevices() {
    try {
      if (!navigator.mediaDevices?.enumerateDevices) return { inputs: [], outputs: [] };
      const all = await navigator.mediaDevices.enumerateDevices();
      return {
        inputs: all.filter((d) => d.kind === 'audioinput'),
        outputs: all.filter((d) => d.kind === 'audiooutput'),
      };
    } catch (_) {
      return { inputs: [], outputs: [] };
    }
  }

  async setDevices({ inputDeviceId, outputDeviceId } = {}) {
    if (inputDeviceId !== undefined) this.inputDeviceId = String(inputDeviceId || '');
    if (outputDeviceId !== undefined) {
      this.outputDeviceId = String(outputDeviceId || '');
      if (this.playCtx && typeof this.playCtx.setSinkId === 'function') {
        await this.playCtx.setSinkId(this.outputDeviceId || '').catch(() => {});
      }
    }
  }

  _startEnergyLoop() {
    const bins = new Uint8Array(128);
    const micBins = new Uint8Array(128);
    const spectrum = new Uint8Array(128);
    const tick = () => {
      let e = 0;
      if (this.analyser) {
        this.analyser.getByteFrequencyData(bins);
      } else bins.fill(0);
      if (this.recording && this.micAnalyser) this.micAnalyser.getByteFrequencyData(micBins);
      else micBins.fill(0);
      let sum = 0;
      for (let i = 0; i < spectrum.length; i++) {
        spectrum[i] = Math.max(bins[i], micBins[i]);
        if (i < 48) sum += spectrum[i];
      }
      e = Math.min(1, sum / (48 * 180));
      if (typeof window !== 'undefined' && window.speechSynthesis?.speaking && e < 0.25) e = 0.34;
      this.onEnergy(e, spectrum);
      this._energyRaf = requestAnimationFrame(tick);
    };
    this._energyRaf = requestAnimationFrame(tick);
  }

  setPlaybackRate(rate) {
    const r = Number(rate);
    if (Number.isFinite(r)) this.playbackRate = Math.max(0.75, Math.min(1.5, r));
  }

  enqueuePcm24k(base64Data, flushNow = false) {
    try {
      const ctx = this._ensurePlayCtx();
      if (base64Data) {
        const raw = atob(base64Data);
        const bytes = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
        if (bytes.length > 0) {
          this._pcmPending.push(bytes);
          this._pcmPendingBytes += bytes.length;
        }
      }
      const carryLen = this._pcmCarryByte === null ? 0 : 1;
      const availBytes = carryLen + this._pcmPendingBytes;
      // Hold in pending queue while AudioContext finishes async resume() so currentTime=0 never drops opening words
      if (ctx.state === 'suspended' && !flushNow) return;
      // Pre-buffer 300ms (14.4KB) at start, then 500ms (24KB) chunks to cut WebAudio resampler node-seam glitches
      const minChunkBytes = this._pcmStarted ? 24000 : 14400;
      if (!flushNow && availBytes < minChunkBytes) return;
      if (availBytes < 2) {
        if (flushNow) {
          this._pcmPending = [];
          this._pcmPendingBytes = 0;
          this._pcmCarryByte = null;
          this._pcmStarted = false;
        }
        return;
      }

      const rawCombined = new Uint8Array(availBytes);
      let rawOff = 0;
      if (this._pcmCarryByte !== null) {
        rawCombined[0] = this._pcmCarryByte;
        rawOff = 1;
      }
      for (const part of this._pcmPending) {
        rawCombined.set(part, rawOff);
        rawOff += part.length;
      }
      this._pcmPending = [];
      this._pcmPendingBytes = 0;

      const totalEven = availBytes - (availBytes % 2);
      this._pcmCarryByte = !flushNow && availBytes % 2 === 1 ? rawCombined[availBytes - 1] : null;
      const combined = totalEven === availBytes ? rawCombined : rawCombined.slice(0, totalEven);

      const int16 = new Int16Array(combined.buffer, combined.byteOffset, totalEven / 2);
      const audioBuf = ctx.createBuffer(1, int16.length, 24000);
      const ch = audioBuf.getChannelData(0);
      for (let i = 0; i < int16.length; i++) {
        ch[i] = int16[i] / 32768.0;
      }
      const now = ctx.currentTime;
      const isUnderrunOrStart = this.nextPlayTime <= now + 0.006;
      if (isUnderrunOrStart && ch.length >= 96) {
        const ramp = 48; // 2ms de-click fade-in only at cold/underrun boundary
        for (let i = 0; i < ramp; i++) {
          ch[i] *= i / ramp;
        }
      }
      const rate = Math.max(0.75, Math.min(1.5, Number(this.playbackRate) || 1.0));
      const src = ctx.createBufferSource();
      src.buffer = audioBuf;
      src.playbackRate.value = rate;
      src.connect(this.analyser);
      const lead = this._pcmStarted ? 0.018 : 0.04;
      const startAt = isUnderrunOrStart ? now + lead : this.nextPlayTime;
      src.start(startAt);
      this.nextPlayTime = startAt + audioBuf.duration / rate;
      this._pcmStarted = !flushNow;
      if (flushNow) this._pcmCarryByte = null;
      this.activeSources.add(src);
      src.onended = () => {
        this.activeSources.delete(src);
        this._playbackHoldUntil = Date.now() + 260;
      };
    } catch (_) {}
  }

  flushPcm() {
    this.enqueuePcm24k('', true);
  }

  stopPlayback() {
    this._pcmPending = [];
    this._pcmPendingBytes = 0;
    this._pcmCarryByte = null;
    this._pcmStarted = false;
    for (const src of this.activeSources) {
      try { src.stop(); } catch (_) {}
    }
    this.activeSources.clear();
    if (this.playCtx) {
      this.nextPlayTime = this.playCtx.currentTime;
    }
    if (this.ttsAudio) {
      try { this.ttsAudio.pause(); this.ttsAudio.currentTime = 0; } catch (_) {}
    }
    try { window.speechSynthesis?.cancel(); } catch (_) {}
  }

  async playAudioBase64(base64Audio, mimeType = 'audio/mp3', options = {}) {
    if (!base64Audio) return false;
    const append = Boolean(options && options.append);
    if (!append) this.stopPlayback();
    try {
      const ctx = this._ensurePlayCtx();
      if (ctx.state === 'suspended') await ctx.resume().catch(() => {});
      const raw = atob(base64Audio);
      const bytes = new Uint8Array(raw.length);
      for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
      const decoded = await ctx.decodeAudioData(bytes.buffer.slice(0));
      const rate = Math.max(0.75, Math.min(1.5, this.playbackRate || 1.0));
      const src = ctx.createBufferSource();
      src.buffer = decoded;
      src.playbackRate.value = rate;
      src.connect(this.analyser);
      const now = ctx.currentTime;
      const startAt = append && this.nextPlayTime > now + 0.01 ? this.nextPlayTime : now + 0.01;
      this.nextPlayTime = startAt + decoded.duration / rate;
      return await new Promise((resolve) => {
        this.activeSources.add(src);
        src.onended = () => {
          this.activeSources.delete(src);
          this._playbackHoldUntil = Date.now() + 260;
          resolve(true);
        };
        src.start(append ? startAt : 0);
      });
    } catch (_) {
      try {
        if (append && this.playCtx && this.nextPlayTime > this.playCtx.currentTime + 0.02) {
          const waitMs = Math.min(15000, (this.nextPlayTime - this.playCtx.currentTime) * 1000);
          await new Promise((r) => setTimeout(r, waitMs));
        }
        const a = new Audio(`data:${mimeType};base64,${base64Audio}`);
        a.playbackRate = Math.max(0.75, Math.min(1.5, this.playbackRate || 1.0));
        this.ttsAudio = a;
        if (this.outputDeviceId && typeof a.setSinkId === 'function') {
          await a.setSinkId(this.outputDeviceId).catch(() => {});
        }
        await a.play();
        return true;
      } catch (_) {
        return false;
      }
    }
  }

  speakBrowserFallback(text, persona = 'mira') {
    try {
      if (!window.speechSynthesis || !text) return false;
      window.speechSynthesis.cancel();
      const utt = new SpeechSynthesisUtterance(String(text).slice(0, 420));
      const voices = window.speechSynthesis.getVoices() || [];
      const wantFemale = persona === 'mira';
      const picked = voices.find((v) =>
        wantFemale
          ? /zira|ava|jenny|hazel|samantha|female/i.test(v.name)
          : /david|mark|george|ryan|andrew|male/i.test(v.name)
      );
      if (picked) utt.voice = picked;
      utt.rate = Math.max(0.75, Math.min(1.5, this.playbackRate || 1.02));
      utt.pitch = wantFemale ? 1.08 : 0.94;
      window.speechSynthesis.speak(utt);
      return true;
    } catch (_) {
      return false;
    }
  }

  async startMicCapture(onBase64Pcm16) {
    if (this.recording) return true;
    this._ensurePlayCtx();
    const audioConstraint = {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
      ...(this.inputDeviceId ? { deviceId: { ideal: this.inputDeviceId } } : {}),
    };
    const stream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraint });
    this.micStream = stream;
    const micCtx = new AudioContext();
    this.micCtx = micCtx;
    const srcRate = micCtx.sampleRate || 48000;
    const dstRate = 16000;
    const source = micCtx.createMediaStreamSource(stream);
    this.micSource = source;
    this.micAnalyser = micCtx.createAnalyser();
    this.micAnalyser.fftSize = 256;
    this.micAnalyser.smoothingTimeConstant = 0.72;

    const proc = micCtx.createScriptProcessor(2048, 1, 1);
    const zeroGain = micCtx.createGain();
    zeroGain.gain.value = 0.0;
    this.micProc = proc;
    this.micZeroGain = zeroGain;

    proc.onaudioprocess = (ev) => {
      if (!this.recording) return;
      const input = ev.inputBuffer.getChannelData(0);
      const ratio = srcRate / dstRate;
      const outLen = Math.max(1, Math.floor(input.length / ratio));
      const pcm = new Int16Array(outLen);
      let sqSum = 0;
      for (let i = 0; i < outLen; i++) {
        let s;
        if (ratio > 1.05) {
          const start = Math.floor(i * ratio);
          const end = Math.min(input.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
          let acc = 0;
          for (let j = start; j < end; j++) acc += input[j];
          s = acc / (end - start);
        } else {
          const idx = Math.min(input.length - 1, Math.floor(i * ratio));
          s = input[idx];
        }
        s = Math.max(-1, Math.min(1, s));
        sqSum += s * s;
        pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      // Speaker-echo barge-in guard: prevent loudspeaker bleed from tripping Gemini Live interrupted mid-sentence
      const speakerBusy = this.activeSources.size > 0 || Date.now() < this._playbackHoldUntil;
      if (speakerBusy) {
        const rms = Math.sqrt(sqSum / outLen);
        if (rms >= 0.11) {
          this._bargeInFrames += 1;
        } else {
          this._bargeInFrames = 0;
        }
        if (this._bargeInFrames < 2) {
          pcm.fill(0);
        }
      } else {
        this._bargeInFrames = 0;
      }
      const bytes = new Uint8Array(pcm.buffer);
      let bin = '';
      for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      const b64 = btoa(bin);
      const rms = Math.sqrt(sqSum / outLen);
      if (rms >= 0.015) {
        if (!this._micInSpeech && this._micPreRoll.length) {
          for (const prevB64 of this._micPreRoll) onBase64Pcm16(prevB64);
          this._micPreRoll = [];
        }
        this._micInSpeech = true;
        onBase64Pcm16(b64);
      } else {
        this._micPreRoll.push(b64);
        if (this._micPreRoll.length > this._micPreRollMax) this._micPreRoll.shift();
        this._micInSpeech = false;
        onBase64Pcm16(b64);
      }
    };
    source.connect(this.micAnalyser);
    this.micAnalyser.connect(proc);
    proc.connect(zeroGain);
    zeroGain.connect(micCtx.destination);
    this.recording = true;
    return true;
  }

  stopMicCapture() {
    this.recording = false;
    try { if (this.micZeroGain) this.micZeroGain.disconnect(); } catch (_) {}
    try { if (this.micProc) this.micProc.disconnect(); } catch (_) {}
    try { if (this.micSource) this.micSource.disconnect(); } catch (_) {}
    try { if (this.micAnalyser) this.micAnalyser.disconnect(); } catch (_) {}
    try { if (this.micStream) this.micStream.getTracks().forEach((t) => t.stop()); } catch (_) {}
    try { if (this.micCtx) this.micCtx.close(); } catch (_) {}
    this.micAnalyser = null;
    this.micZeroGain = null;
    this.micProc = null;
    this.micSource = null;
    this.micStream = null;
    this.micCtx = null;
  }

  playChime(kind = 'on') {
    try {
      const ctx = this._ensurePlayCtx();
      if (!ctx || ctx.state === 'suspended') return false;
      const now = ctx.currentTime + 0.01;
      const tones = kind === 'off' ? [660, 440] : [587.33, 880];
      tones.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now + idx * 0.075);
        gain.gain.setValueAtTime(0.001, now + idx * 0.075);
        gain.gain.exponentialRampToValueAtTime(0.07, now + idx * 0.075 + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.075 + 0.14);
        osc.connect(gain);
        gain.connect(this.analyser || ctx.destination);
        osc.start(now + idx * 0.075);
        osc.stop(now + idx * 0.075 + 0.16);
      });
      return true;
    } catch (_) {
      return false;
    }
  }

  destroy() {
    if (this._energyRaf) cancelAnimationFrame(this._energyRaf);
    this.stopMicCapture();
    this.stopPlayback();
    try { if (this.playCtx) this.playCtx.close(); } catch (_) {}
  }
}
