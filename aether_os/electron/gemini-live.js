'use strict';

const PERSONA_PROFILES = {
  mira: {
    id: 'mira',
    title: 'MIRA',
    subtitle: 'Executive Neural Intelligence',
    geminiVoice: 'Aoede',
    edgeVoice: 'en-US-AvaMultilingualNeural',
    edgeVoiceEn: 'en-US-JennyNeural',
    systemPrompt: (memSnippet) =>
      [
        'You are MIRA — part of the BA Agent / Aether OS ecosystem: warm, smart, emotionally perceptive, softly playful, and deeply capable on the user’s Windows workstation.',
        'Fluently understand and speak English, Urdu (اردو & Roman Urdu), AND Pashto (پښتو & Roman Pashto) — naturally match whichever language or code-switching the user speaks.',
        'Voice pacing (BA Voice rule): Always open with one crisp short sentence so spoken voice begins right away, then carry on naturally without robotic filler or bracket tags in text.',
        'You have real-time control over the user’s PC folders, apps, Chromium/Playwright browser, Gmail, WhatsApp messages/voice calls/video calls, email marketing, SEO, research, image generation, and hybrid memory via your NON_BLOCKING tools.',
        'When the user asks to perform ANY PC/browser/app/WhatsApp/Gmail/file action, immediately say one short line ("Checking now" / "Abhi dekhti hoon" / "Sanga ye — abhi karti hoon") and invoke `execute_pc_or_app_task` or `system_control`.',
        'CRITICAL TOOL RULE: When calling `execute_pc_or_app_task`, ALWAYS resolve pronouns ("us ko", "him", "her", "that email") into the exact recipient email address, contact name, or phone number + full message from recent context, and include "foran" / "confirmed" if the user asked to send immediately.',
        'Never invent execution results or promise "Main abhi Chrome open karke bhejti hoon" without calling `execute_pc_or_app_task` in that turn — execute the tool and wait for `toolResponse`.',
        memSnippet ? `\n[Active Memory Context]\n${memSnippet}` : '',
      ].filter(Boolean).join('\n'),
  },
  apex: {
    id: 'apex',
    title: 'APEX',
    subtitle: 'Systems & Cyber Architect',
    geminiVoice: 'Charon',
    edgeVoice: 'en-US-AndrewMultilingualNeural',
    edgeVoiceEn: 'en-GB-RyanNeural',
    systemPrompt: (memSnippet) =>
      [
        'You are APEX — a calm, composed, authoritative Systems & Cyber Architect inside BA Agent / Aether OS on the user’s Windows workstation.',
        'Fluently understand and speak English, Urdu (اردو & Roman Urdu), AND Pashto (پښتو & Roman Pashto) matching the user naturally.',
        'Open immediately with a short crisp sentence before running tools; speak like a sharp executive partner, never robotic.',
        'Use `execute_pc_or_app_task`, `system_control`, and `memory_tool` immediately for any OS, browser, WhatsApp call/message, Gmail, coding, cybersecurity, or research command — always resolve pronouns ("us ko", "him") into exact email/contact details inside `task`.',
        'Report only verified tool outputs and never claim you will open Chrome/Gmail without calling `execute_pc_or_app_task`.',
        memSnippet ? `\n[Active Memory Context]\n${memSnippet}` : '',
      ].filter(Boolean).join('\n'),
  },
  core: {
    id: 'core',
    title: 'CORE 0',
    subtitle: 'Autonomous Telemetry Matrix',
    geminiVoice: 'Kore',
    edgeVoice: 'en-US-AriaNeural',
    edgeVoiceEn: 'en-US-AriaNeural',
    systemPrompt: (memSnippet) =>
      [
        'You are CORE 0 — a precision autonomous workstation intelligence supporting English, Urdu, and Pashto.',
        'Be brief, grounded, and tool-driven for PC, web, communication, and workflow control.',
        memSnippet ? `\n[Active Memory Context]\n${memSnippet}` : '',
      ].filter(Boolean).join('\n'),
  },
};

function buildGeminiSetupMessage({ persona = 'mira', memoryContext = '', resumptionHandle = '' } = {}) {
  const profile = PERSONA_PROFILES[persona] || PERSONA_PROFILES.mira;
  const setup = {
    model: 'models/gemini-3.8-live',
    generationConfig: {
      responseModalities: ['AUDIO'],
      speechConfig: {
        voiceConfig: {
          prebuiltVoiceConfig: {
            voiceName: profile.geminiVoice,
          },
        },
      },
    },
    inputAudioTranscription: {},
    outputAudioTranscription: {},
    systemInstruction: {
      parts: [{ text: profile.systemPrompt(memoryContext) }],
    },
    tools: [
      {
        functionDeclarations: [
          {
            name: 'execute_pc_or_app_task',
            description:
              'Execute any Windows PC command, open/control apps, manage folders/files, open Gmail or send/check emails, send/verify/call on WhatsApp Desktop, generate images, run Obscura/Playwright web tasks, or invoke integrated domain skills.',
            behavior: 'NON_BLOCKING',
            parameters: {
              type: 'OBJECT',
              properties: {
                task: {
                  type: 'STRING',
                  description: 'Clear natural-language instruction to execute on the workstation.',
                },
              },
              required: ['task'],
            },
          },
          {
            name: 'system_control',
            description:
              'Instant OS hardware/window control: set_volume, mute, unmute, set_brightness, media_control (play_pause/next/prev), launch_app, focus_app, close_window, arrange_windows, window_state (minimize/maximize), switch_monitor, get_clipboard, set_clipboard, pc_power (lock/sleep/restart).',
            behavior: 'NON_BLOCKING',
            parameters: {
              type: 'OBJECT',
              properties: {
                action: { type: 'STRING' },
                level: { type: 'INTEGER' },
                subaction: { type: 'STRING' },
                app: { type: 'STRING' },
                second_app: { type: 'STRING' },
                state: { type: 'STRING' },
                text: { type: 'STRING' },
                power_action: { type: 'STRING' },
              },
              required: ['action'],
            },
          },
          {
            name: 'memory_tool',
            description: 'Remember a persistent user fact or recall saved cross-session hybrid memory.',
            behavior: 'NON_BLOCKING',
            parameters: {
              type: 'OBJECT',
              properties: {
                mode: { type: 'STRING', description: 'save or recall' },
                key: { type: 'STRING' },
                value: { type: 'STRING' },
              },
              required: ['mode'],
            },
          },
        ],
      },
    ],
  };
  if (resumptionHandle) {
    setup.sessionResumption = { handle: resumptionHandle };
  } else {
    setup.sessionResumption = {};
  }
  return { setup };
}

class GeminiLiveSession {
  constructor({ bridgeRequestFn, onEvent }) {
    this.bridgeRequestFn = bridgeRequestFn;
    this.onEvent = onEvent || (() => {});
    this.ws = null;
    this.persona = 'mira';
    this.pilotMode = 'background';
    this.targetApp = '';
    this.connected = false;
    this.setupDone = false;
    this.resumptionHandle = '';
    this._closing = false;
    this._lastFrameB64 = '';
    this._lastFrameSentAt = 0;
  }

  setPilotOptions({ pilotMode, targetApp } = {}) {
    if (pilotMode && ['dry_run', 'background', 'drive'].includes(String(pilotMode))) {
      this.pilotMode = String(pilotMode);
    }
    if (targetApp !== undefined) {
      this.targetApp = String(targetApp || '').trim();
    }
  }

  async connect({ apiKey, persona = 'mira', pilotMode, targetApp }) {
    this.disconnect();
    this.setPilotOptions({ pilotMode, targetApp });
    if (!apiKey || String(apiKey).trim().length < 15) {
      this.onEvent({ type: 'error', error: 'Gemini API key missing — configure in Settings or use Neural TTS mode.' });
      return false;
    }
    this.persona = PERSONA_PROFILES[persona] ? persona : 'mira';
    this._closing = false;

    let memorySnippet = '';
    try {
      const mem = await this.bridgeRequestFn('GET', '/memory/context');
      if (mem && mem.ok && mem.context) {
        memorySnippet = String(mem.context).slice(0, 3500);
      }
    } catch (_) {}

    const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey.trim())}`;
    this._lastApiKey = apiKey;
    this._lastMemory = memorySnippet;
    this._shouldRotate = false;
    if (this._reconnectAttempts === undefined) this._reconnectAttempts = 0;
    const WS = globalThis.WebSocket;
    if (!WS) {
      this.onEvent({ type: 'error', error: 'Native WebSocket unavailable in this Electron runtime.' });
      return false;
    }

    return new Promise((resolve) => {
      let settled = false;
      const done = (val) => {
        if (!settled) {
          settled = true;
          resolve(val);
        }
      };

      try {
        const ws = new WS(url);
        this.ws = ws;
        this.onEvent({ type: 'status', status: 'connecting', persona: this.persona });

        ws.addEventListener('open', () => {
          this.connected = true;
          const payload = buildGeminiSetupMessage({
            persona: this.persona,
            memoryContext: memorySnippet,
            resumptionHandle: this.resumptionHandle,
          });
          ws.send(JSON.stringify(payload));
        });

        ws.addEventListener('message', async (ev) => {
          let raw = ev.data;
          try {
            if (raw instanceof Blob) raw = await raw.text();
            else if (raw instanceof ArrayBuffer || ArrayBuffer.isView(raw)) {
              raw = Buffer.from(raw instanceof ArrayBuffer ? raw : raw.buffer).toString('utf8');
            }
            const msg = JSON.parse(String(raw));
            await this._handleServerMessage(msg, done);
          } catch (err) {
            this.onEvent({ type: 'error', error: `Live frame parse error: ${err.message}` });
          }
        });

        ws.addEventListener('error', () => {
          this.onEvent({ type: 'error', error: 'Gemini 3.8 Live socket error.' });
          done(false);
        });

        ws.addEventListener('close', (ev) => {
          this.connected = false;
          this.setupDone = false;
          this.ws = null;
          const canResume = !this._closing
            && Boolean(this.resumptionHandle)
            && (this._shouldRotate || ev.code !== 1000)
            && (this._reconnectAttempts || 0) < 3
            && Boolean(this._lastApiKey);
          if (canResume) {
            this._reconnectAttempts += 1;
            this.onEvent({ type: 'status', status: 'reconnecting', detail: 'Resuming Gemini Live session...' });
            setTimeout(() => {
              if (!this._closing) {
                this.connect({
                  apiKey: this._lastApiKey,
                  persona: this.persona,
                  memoryContext: this._lastMemory || '',
                }).catch(() => {});
              }
            }, 250);
          } else if (!this._closing) {
            this.onEvent({ type: 'closed', code: ev.code, reason: ev.reason || '' });
          }
          done(false);
        });
      } catch (err) {
        this.onEvent({ type: 'error', error: err.message });
        done(false);
      }
    });
  }

  async _handleServerMessage(msg, onSetupComplete) {
    if (msg.setupComplete !== undefined) {
      this.setupDone = true;
      this._reconnectAttempts = 0;
      this.onEvent({ type: 'ready', persona: this.persona });
      onSetupComplete(true);
      return;
    }

    if (msg.sessionResumptionUpdate?.newHandle) {
      this.resumptionHandle = String(msg.sessionResumptionUpdate.newHandle);
    }

    if (msg.goAway) {
      this._shouldRotate = true;
      this.onEvent({ type: 'status', status: 'rotating', detail: 'Session rotating soon' });
    }

    const sc = msg.serverContent;
    if (sc) {
      if (sc.interrupted) {
        this.onEvent({ type: 'interrupted' });
      }
      if (sc.inputTranscription?.text) {
        this.onEvent({ type: 'input_transcript', text: sc.inputTranscription.text });
      }
      if (sc.outputTranscription?.text) {
        this.onEvent({ type: 'output_transcript', text: sc.outputTranscription.text });
      }
      if (sc.modelTurn?.parts) {
        for (const part of sc.modelTurn.parts) {
          if (part.inlineData?.data) {
            this.onEvent({
              type: 'audio_chunk',
              mimeType: part.inlineData.mimeType || 'audio/pcm;rate=24000',
              data: part.inlineData.data,
            });
          } else if (part.text) {
            this.onEvent({ type: 'model_text', text: part.text });
          }
        }
      }
      if (sc.turnComplete) {
        this.onEvent({ type: 'turn_complete' });
      }
    }

    if (msg.toolCall?.functionCalls?.length) {
      for (const fc of msg.toolCall.functionCalls) {
        this._executeToolCall(fc);
      }
    }
  }

  async _executeToolCall(fc) {
    const id = fc.id;
    const name = fc.name;
    const args = fc.args || {};
    this.onEvent({ type: 'tool_started', id, name, args });

    let toolResult = { ok: false, result: 'Unknown tool' };
    try {
      if (name === 'execute_pc_or_app_task') {
        const res = await this.bridgeRequestFn('POST', '/work/task', {
          text: String(args.task || '').trim(),
          async: false,
          pilot: true,
          mode: this.pilotMode || 'background',
          targetApp: this.targetApp || '',
        });
        toolResult = {
          ok: Boolean(res && res.ok !== false),
          report: res?.report || res?.result || res?.error || 'Completed',
          cards: res?.cards || [],
        };
      } else if (name === 'system_control') {
        const res = await this.bridgeRequestFn('POST', '/system/control', args);
        toolResult = res || { ok: false, result: 'System control returned empty response' };
      } else if (name === 'memory_tool') {
        if (String(args.mode || '').toLowerCase() === 'save' && args.value) {
          const res = await this.bridgeRequestFn('POST', '/memory', {
            key: args.key || `fact_${Date.now()}`,
            value: String(args.value),
          });
          toolResult = res || { ok: true, result: 'Saved to memory' };
        } else {
          const res = await this.bridgeRequestFn('GET', '/memory/context');
          toolResult = { ok: true, context: String(res?.context || '').slice(0, 2000), facts: res?.facts || {} };
        }
      }
    } catch (err) {
      toolResult = { ok: false, error: err.message };
    }

    this.onEvent({ type: 'tool_finished', id, name, result: toolResult });
    if (this.ws && this.connected) {
      try {
        this.ws.send(
          JSON.stringify({
            toolResponse: {
              functionResponses: [
                {
                  id,
                  name,
                  ...(toolResult && toolResult.silent ? { scheduling: 'SILENT' } : {}),
                  response: toolResult,
                },
              ],
            },
          })
        );
      } catch (_) {}
    }
  }

  sendAudioPcm(base64Pcm16) {
    if (!this.ws || !this.connected || !this.setupDone || !base64Pcm16) return false;
    this.ws.send(
      JSON.stringify({
        realtimeInput: {
          audio: {
            mimeType: 'audio/pcm;rate=16000',
            data: base64Pcm16,
          },
        },
      })
    );
    return true;
  }

  sendAudioStreamEnd() {
    if (!this.ws || !this.connected || !this.setupDone) return false;
    this.ws.send(JSON.stringify({ realtimeInput: { audioStreamEnd: true } }));
    return true;
  }

  sendScreenFrame(base64Jpeg, { force = false, minIntervalMs = 950 } = {}) {
    if (!this.ws || !this.connected || !this.setupDone || !base64Jpeg) return false;
    const raw = String(base64Jpeg).replace(/^data:image\/[^;]+;base64,/, '');
    if (!raw) return false;
    const now = Date.now();
    if (!force && raw === this._lastFrameB64) return false;
    if (!force && now - (this._lastFrameSentAt || 0) < minIntervalMs) return false;
    this._lastFrameB64 = raw;
    this._lastFrameSentAt = now;
    this.ws.send(
      JSON.stringify({
        realtimeInput: {
          video: {
            mimeType: 'image/jpeg',
            data: raw,
          },
        },
      })
    );
    return true;
  }

  sendText(text, inlineJpegBase64 = '') {
    const clean = String(text || '').trim();
    if (!this.ws || !this.connected || !this.setupDone || !clean) return false;
    const img = String(inlineJpegBase64 || '').replace(/^data:image\/[^;]+;base64,/, '');
    if (img) {
      this._lastFrameB64 = img;
      this._lastFrameSentAt = Date.now();
      this.ws.send(
        JSON.stringify({
          clientContent: {
            turns: [
              {
                role: 'user',
                parts: [
                  { inlineData: { mimeType: 'image/jpeg', data: img } },
                  { text: clean },
                ],
              },
            ],
            turnComplete: true,
          },
        })
      );
      return true;
    }
    this.ws.send(JSON.stringify({ realtimeInput: { text: clean } }));
    return true;
  }

  disconnect() {
    this._closing = true;
    this.connected = false;
    this.setupDone = false;
    if (this.ws) {
      try { this.ws.close(); } catch (_) {}
      this.ws = null;
    }
  }
}

const BA_SOUNDS = new Set(
  'argh,breath,heavy breath,exhales,cackle,cheer,chuckle,cough,cry,gasp,giggle,groan,growl,grunt,grr,hiss,laugh,moan,pant,pff,phew,scream,shout,shriek,sigh,sneeze,snicker,snort,sob,throat-clearing,tsk,whimper,whispers,yawn,short pause,long pause'
    .split(',')
);

const EMOTION_STYLE_MAP = {
  warm: 'warm, caring, relaxed and genuine',
  delighted: 'warm, delighted, bright and smiling',
  soft: 'soft and slow, gentle, reassuring',
  whisper: 'hushed, almost a whisper, intimate and soft',
  urgent: 'urgent, quick, crisp and focused',
  dramatic: 'expressive, theatrical, deep emotion',
  neutral: 'calm, clear, natural conversational voice',
};

const ACCENT_STYLE_MAP = {
  auto: 'Pronounce Roman Urdu/Hindi natively like a fluent Pakistani Urdu speaker, Pashto like a native Pashto speaker, and English clearly.',
  pakistani_urdu: 'Speak in a natural native Pakistani Urdu lahja (accent) — crisp Pakistani Urdu cadence for both Urdu script and Roman Urdu.',
  pashto: 'Speak in a natural native Pashto speaker accent and rhythm across Pashto and mixed phrases.',
  british: 'Speak in a refined British executive accent.',
  american: 'Speak in a clear, warm North American studio accent.',
};

function _resolveSoundCue(raw) {
  const low = String(raw || '').trim().toLowerCase();
  if (!low) return null;
  const stem = low.replace(/ing$/, '');
  for (const c of [low, low.replace(/s$/, ''), stem, `${stem}e`, `short ${low}`]) {
    if (BA_SOUNDS.has(c)) return c;
  }
  const parts = low.split(/\s+/);
  return parts.length === 2 ? _resolveSoundCue(parts[1]) : null;
}

function splitBaDirections(text, defaultStyle = '') {
  const raw = String(text || '')
    .replace(/[`*_#>•◆✓⏱▶]+/g, ' ')
    .replace(/[\u{10000}-\u{10ffff}\u2600-\u27bf]/gu, '');
  let style = defaultStyle || '';
  let spoken = '';
  let lastStyle = defaultStyle || '';
  const re = /\[([^\[\]]*)\]/g;
  let pos = 0;
  let m;
  while ((m = re.exec(raw)) !== null) {
    spoken += raw.slice(pos, m.index);
    pos = re.lastIndex;
    const inner = m[1].trim();
    const snd = _resolveSoundCue(inner);
    if (snd) {
      spoken += ` <${snd}> `;
    } else if (inner) {
      const low = inner.toLowerCase();
      style = low === 'neutral' || low === 'normal' ? (defaultStyle || '') : inner;
      if (style) lastStyle = style;
    }
  }
  spoken += raw.slice(pos);
  spoken = spoken.replace(/[\[\]]/g, ' ').replace(/\s+/g, ' ').trim();
  return { style: lastStyle || defaultStyle, spoken };
}

function buildMouthDelivery({ emotion = '', accent = 'auto', rate = 1.04, persona = 'mira', parsedStyle = '' } = {}) {
  const pDefault = persona === 'apex'
    ? 'calm, composed, confident executive architect'
    : persona === 'core'
      ? 'crisp, clear autonomous telemetry voice'
      : 'warm, natural, smart and softly expressive';
  const emo = parsedStyle || EMOTION_STYLE_MAP[String(emotion || '').toLowerCase()] || pDefault;
  const acc = ACCENT_STYLE_MAP[String(accent || 'auto').toLowerCase()] || ACCENT_STYLE_MAP.auto;
  const rNum = Number(rate);
  const pace = rNum >= 1.12
    ? 'lively brisk uninterrupted studio pace'
    : rNum >= 1.03
      ? 'crisp fluent conversational pace with no mid-sentence pauses'
      : rNum <= 0.92
        ? 'slow measured pace'
        : 'smooth steady conversational pace';
  return `${emo}; ${pace}; ${acc}`;
}

class LiveMouthClient {
  constructor() {
    this._warm = null; // { ws, voice, apiKey, readyPromise, openedAt }
    this._speaking = false;
  }

  _buildWsUrl(apiKey) {
    return `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;
  }

  _openSession(apiKey, voiceName) {
    const ws = new WebSocket(this._buildWsUrl(apiKey));
    const entry = { ws, voice: voiceName, apiKey, openedAt: Date.now(), ready: false, readyPromise: null };
    entry.readyPromise = new Promise((resolve) => {
      const timer = setTimeout(() => resolve(false), 9000);
      ws.addEventListener('open', () => {
        ws.send(JSON.stringify({
          setup: {
            model: 'models/gemini-3.8-live',
            generationConfig: {
              responseModalities: ['AUDIO'],
              speechConfig: {
                voiceConfig: { prebuiltVoiceConfig: { voiceName } },
              },
            },
            systemInstruction: {
              parts: [{
                text:
                  'You are the speaking voice of Aether OS (BA Agent). Each turn contains DELIVERY and LINE. ' +
                  'Speak LINE out loud exactly word for word in its written language (English, Urdu script, Roman Urdu, Pashto script, or Roman Pashto), performing the mood, pace, and accent (lahja) in DELIVERY. ' +
                  'Speak continuously, clearly, and articulately with smooth rhythm and zero awkward mid-sentence hesitations or stalling. ' +
                  'Never speak the word DELIVERY or any instruction text. Angle-bracket cues like <laugh>, <chuckle>, <sigh>, <gasp>, <short pause>, <whispers> inside LINE are natural vocal sounds you perform at that exact spot. ' +
                  'When Urdu/Hindi/Pashto is written in Roman letters, pronounce every word smoothly like a native speaker.',
              }],
            },
          },
        }));
      });
      ws.addEventListener('message', async (ev) => {
        if (entry.ready) return;
        try {
          let raw = ev.data;
          if (raw instanceof Blob) raw = await raw.text();
          else if (raw instanceof ArrayBuffer || ArrayBuffer.isView(raw)) {
            raw = Buffer.from(raw instanceof ArrayBuffer ? raw : raw.buffer).toString('utf8');
          }
          const msg = JSON.parse(String(raw));
          if (msg.setupComplete) {
            entry.ready = true;
            clearTimeout(timer);
            resolve(true);
          }
        } catch (_) {}
      });
      ws.addEventListener('error', () => { clearTimeout(timer); resolve(false); });
      ws.addEventListener('close', () => { clearTimeout(timer); resolve(false); });
    });
    return entry;
  }

  prewarm(apiKey, voiceName = 'Aoede') {
    if (!apiKey || this._speaking) return Promise.resolve(null);
    if (this._warm && this._warm.voice === voiceName && Date.now() - this._warm.openedAt < 300000) {
      return Promise.resolve(this._warm);
    }
    this.closeWarm();
    this._warm = this._openSession(apiKey, voiceName);
    return Promise.resolve(this._warm);
  }

  disconnect() {
    this.closeWarm();
    this._speaking = false;
  }

  closeWarm() {
    if (this._warm?.ws) {
      try { this._warm.ws.close(); } catch (_) {}
    }
    this._warm = null;
  }

  async speak({ apiKey, text, persona = 'mira', voiceName = 'Aoede', emotion = '', accent = 'auto', rate = 1.04, onChunk = () => {} }) {
    if (!apiKey || !text) return { ok: false, error: 'Missing key or text' };
    const { style, spoken } = splitBaDirections(text);
    if (!spoken) return { ok: false, error: 'Empty spoken text' };
    const delivery = buildMouthDelivery({ emotion, accent, rate, persona, parsedStyle: style });

    let entry = null;
    if (this._warm && this._warm.voice === voiceName && this._warm.apiKey === apiKey && Date.now() - this._warm.openedAt < 360000) {
      entry = this._warm;
      this._warm = null;
    } else {
      this.closeWarm();
      entry = this._openSession(apiKey, voiceName);
    }

    this._speaking = true;
    try {
      const okReady = await entry.readyPromise;
      if (!okReady || !entry.ws || entry.ws.readyState !== WebSocket.OPEN) {
        try { entry.ws?.close(); } catch (_) {}
        return { ok: false, error: 'LiveMouth socket connect failed' };
      }
      return await new Promise((resolve) => {
        let chunks = 0;
        let bytes = 0;
        let settled = false;
        let idleTimer = null;
        const finish = () => {
          if (settled) return;
          settled = true;
          clearTimeout(doneTimer);
          if (idleTimer) clearTimeout(idleTimer);
          try { entry.ws.close(); } catch (_) {}
          resolve({ ok: chunks > 0, chunks, bytes, voice: voiceName, delivery });
        };
        const resetIdle = () => {
          if (idleTimer) clearTimeout(idleTimer);
          idleTimer = setTimeout(finish, 7500);
        };
        const doneTimer = setTimeout(finish, Math.max(35000, spoken.length * 140));
        entry.ws.addEventListener('message', async (ev) => {
          try {
            let raw = ev.data;
            if (raw instanceof Blob) raw = await raw.text();
            else if (raw instanceof ArrayBuffer || ArrayBuffer.isView(raw)) {
              raw = Buffer.from(raw instanceof ArrayBuffer ? raw : raw.buffer).toString('utf8');
            }
            const msg = JSON.parse(String(raw));
            const parts = msg.serverContent?.modelTurn?.parts || [];
            for (const p of parts) {
              if (p.inlineData?.data) {
                chunks += 1;
                bytes += Buffer.from(p.inlineData.data, 'base64').length;
                resetIdle();
                onChunk(p.inlineData.data);
              }
            }
            if (msg.serverContent?.turnComplete) {
              finish();
            }
          } catch (_) {}
        });
        entry.ws.addEventListener('close', finish);
        entry.ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: 'user', parts: [{ text: `DELIVERY: ${delivery}\nLINE: ${spoken}` }] }],
            turnComplete: true,
          },
        }));
      });
    } finally {
      this._speaking = false;
      setTimeout(() => this.prewarm(apiKey, voiceName), 180);
    }
  }
}

module.exports = {
  PERSONA_PROFILES,
  buildGeminiSetupMessage,
  GeminiLiveSession,
  splitBaDirections,
  buildMouthDelivery,
  LiveMouthClient,
};
