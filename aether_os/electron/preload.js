'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('aetherAPI', {
  bridgeCall: (method, route, body) => ipcRenderer.invoke('aether:bridge-call', { method, route, body }),
  getSettings: () => ipcRenderer.invoke('aether:get-settings'),
  getBackendStatus: () => ipcRenderer.invoke('aether:backend-status'),
  restartBackend: () => ipcRenderer.invoke('aether:restart-backend'),
  onBackendEvent: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:backend-event', handler);
    return () => ipcRenderer.removeListener('aether:backend-event', handler);
  },
  onBackendStatus: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:backend-status', handler);
    return () => ipcRenderer.removeListener('aether:backend-status', handler);
  },
  saveKeys: (payload) => ipcRenderer.invoke('aether:save-keys', payload),
  pickFiles: () => ipcRenderer.invoke('aether:pick-files'),
  openExternal: (url) => ipcRenderer.invoke('aether:open-external', url),
  copyText: (text) => ipcRenderer.invoke('aether:copy-text', text),
  windowControl: (action) => ipcRenderer.invoke('aether:window-control', action),

  voiceStart: (personaOrOpts) => ipcRenderer.invoke('aether:voice-start', typeof personaOrOpts === 'string' ? { persona: personaOrOpts } : (personaOrOpts || {})),
  voiceStop: () => ipcRenderer.invoke('aether:voice-stop'),
  voiceSendPcm: (base64) => ipcRenderer.send('aether:voice-pcm', base64),
  voiceAudioEnd: () => ipcRenderer.send('aether:voice-audio-end'),
  voiceSendText: (text) => ipcRenderer.invoke('aether:voice-text', { text }),
  ttsLiveMouth: (payload) => ipcRenderer.invoke('aether:tts-live-mouth', payload),
  ttsStream: (payload) => ipcRenderer.invoke('aether:tts-stream', payload),
  onTtsChunk: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:tts-chunk', handler);
    return () => ipcRenderer.removeListener('aether:tts-chunk', handler);
  },
  onVoiceEvent: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:voice-event', handler);
    return () => ipcRenderer.removeListener('aether:voice-event', handler);
  },

  floatAction: (action, payload = {}) => ipcRenderer.invoke('aether:float-action', { action, ...payload }),
  getFloatState: () => ipcRenderer.invoke('aether:float-state'),
  sendVoiceEnergy: (energy, stateName) => ipcRenderer.send('aether:voice-energy', { energy, state: stateName }),
  syncPilotState: (payload) => ipcRenderer.send('aether:pilot-sync', payload),
  onFloatCommand: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:float-command', handler);
    return () => ipcRenderer.removeListener('aether:float-command', handler);
  },
  onPilotState: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:pilot-state', handler);
    return () => ipcRenderer.removeListener('aether:pilot-state', handler);
  },
  onVoiceEnergy: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:voice-energy', handler);
    return () => ipcRenderer.removeListener('aether:voice-energy', handler);
  },
  onOverlayPreview: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:overlay-preview', handler);
    return () => ipcRenderer.removeListener('aether:overlay-preview', handler);
  },
  onHotkeyInfo: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:hotkey-info', handler);
    return () => ipcRenderer.removeListener('aether:hotkey-info', handler);
  },

  wakeStatus: () => ipcRenderer.invoke('aether:wake-status'),
  wakeToggle: (enabled) => ipcRenderer.invoke('aether:wake-toggle', { enabled }),
  onWakeEvent: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:wake-event', handler);
    return () => ipcRenderer.removeListener('aether:wake-event', handler);
  },

  phoneStatus: () => ipcRenderer.invoke('aether:phone-status'),
  phoneStart: () => ipcRenderer.invoke('aether:phone-start'),
  phoneStop: () => ipcRenderer.invoke('aether:phone-stop'),
  phoneSaveConfig: (payload) => ipcRenderer.invoke('aether:phone-config', payload),
  phoneActivateTailscale: () => ipcRenderer.invoke('aether:phone-tailscale'),
  onPhoneStatus: (callback) => {
    const handler = (_ev, payload) => callback(payload);
    ipcRenderer.on('aether:phone-status', handler);
    return () => ipcRenderer.removeListener('aether:phone-status', handler);
  },
});
