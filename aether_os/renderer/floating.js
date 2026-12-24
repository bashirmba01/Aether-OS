const api = window.aetherAPI;

const MODE_DESCRIPTIONS = {
  dry_run: 'Previews target highlights and step plan without clicking or typing.',
  background: 'Works inside the target app. Your pointer stays put.',
  drive: 'Uses live mouse & keyboard when needed. Press Esc twice to halt.',
};

const MODE_SHORT = {
  dry_run: 'DRY',
  background: 'BG',
  drive: 'DRV',
};

const STATUS_LABELS = {
  idle: 'Waiting for you',
  listening: 'Listening live...',
  thinking: 'Thinking...',
  executing: 'Acting in target app',
  acting: 'Acting in target app',
  speaking: 'Speaking...',
  waiting_approval: 'Needs your approval',
  waiting: 'Waiting...',
  error: 'Needs attention',
};

const orbView = document.getElementById('orb-view');
const orbBtn = document.getElementById('orb-btn');
const orbModeTag = document.getElementById('orb-mode-tag');
const popView = document.getElementById('popover-view');
const popPersonaBadge = document.getElementById('pop-persona-badge');
const popStatusText = document.getElementById('pop-status-text');
const floatMicBtn = document.getElementById('float-mic-btn');
const floatInput = document.getElementById('float-input');
const floatHotkeyBtn = document.getElementById('float-hotkey-btn');
const floatPromptForm = document.getElementById('float-prompt-form');
const modeDescEl = document.getElementById('mode-desc');
const targetSelect = document.getElementById('float-target-select');
const targetRefreshBtn = document.getElementById('float-target-refresh');
const confirmPill = document.getElementById('confirm-pill');
const confirmRing = document.getElementById('confirm-ring');
const confirmTitle = document.getElementById('confirm-title');
const confirmDetail = document.getElementById('confirm-detail');
const confirmNowBtn = document.getElementById('confirm-now-btn');
const confirmCancelBtn = document.getElementById('confirm-cancel-btn');
const nowTaskTitle = document.getElementById('now-task-title');
const nowElapsed = document.getElementById('now-elapsed');
const nowStopBtn = document.getElementById('now-stop-btn');
const clocksStrip = document.getElementById('clocks-strip');
const stepsList = document.getElementById('steps-list');
const floatLastReply = document.getElementById('float-last-reply');

const state = {
  expanded: false,
  mode: 'background',
  targetApp: '',
  persona: 'mira',
  systemState: 'idle',
  liveMicActive: false,
  activeTask: null,
  pendingApprovalTask: null,
  lastReply: '',
};

let _tickTimer = null;

function formatElapsed(secTotal) {
  const s = Math.max(0, Math.floor(secTotal));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

function setViewExpanded(expanded) {
  state.expanded = Boolean(expanded);
  document.body.dataset.mode = state.expanded ? 'popover' : 'orb';
  orbView.hidden = state.expanded;
  popView.hidden = !state.expanded;
  if (state.expanded) {
    refreshTargetWindows();
    setTimeout(() => floatInput?.focus(), 40);
  }
}

function applyPilotState(p = {}) {
  if (p.expanded !== undefined) setViewExpanded(p.expanded);
  if (p.mode && MODE_DESCRIPTIONS[p.mode]) {
    state.mode = p.mode;
    orbModeTag.textContent = MODE_SHORT[p.mode] || 'BG';
    modeDescEl.textContent = MODE_DESCRIPTIONS[p.mode];
    document.querySelectorAll('.mode-seg-btn').forEach((btn) => {
      const active = btn.dataset.pilotMode === p.mode;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', String(active));
    });
  }
  if (p.targetApp !== undefined) {
    state.targetApp = String(p.targetApp || '');
    if (targetSelect && Array.from(targetSelect.options).some((o) => o.value === state.targetApp)) {
      targetSelect.value = state.targetApp;
    }
  }
  if (p.persona) {
    state.persona = String(p.persona);
    popPersonaBadge.textContent = state.persona.toUpperCase();
  }
  if (p.systemState) {
    state.systemState = String(p.systemState);
    document.body.dataset.state = state.systemState;
    popStatusText.textContent = p.systemLabel || STATUS_LABELS[state.systemState] || 'Ready';
  }
  if (p.liveMicActive !== undefined) {
    state.liveMicActive = Boolean(p.liveMicActive);
    floatMicBtn.classList.toggle('live', state.liveMicActive);
    if (state.liveMicActive && state.systemState === 'idle') {
      document.body.dataset.state = 'listening';
      popStatusText.textContent = 'Listening live...';
    }
  }
  if (p.hotkeyLabel) {
    floatHotkeyBtn.textContent = p.hotkeyLabel.replace('Ctrl+Shift+', '^⇧').replace('Ctrl+Alt+', '^⌥');
    floatHotkeyBtn.title = `Global voice hotkey: ${p.hotkeyLabel}`;
  }
}

function renderTaskState(task) {
  state.activeTask = task || null;
  if (!task) {
    nowTaskTitle.textContent = 'Standing by for voice or prompt';
    nowElapsed.textContent = '0:00';
    nowStopBtn.hidden = true;
    clocksStrip.hidden = true;
    renderSteps([]);
    renderApprovalPill(null);
    return;
  }

  nowTaskTitle.textContent = task.objective || task.goal || task.summary || 'Executing task';
  const running = task.status === 'running' || task.status === 'waiting_approval';
  nowStopBtn.hidden = !running;
  const startedAt = task.startedAt || task.createdAt;
  const endedAt = task.endedAt;
  const elapsedSec = task.elapsedMs
    ? task.elapsedMs / 1000
    : (startedAt ? Math.max(0, (running ? Date.now() / 1000 : (endedAt || Date.now() / 1000)) - startedAt) : 0);
  nowElapsed.textContent = formatElapsed(elapsedSec);

  if (task.clocks && (task.clocks.thinkMs || task.clocks.plannerMs || task.clocks.dispatchMs || task.clocks.actMs || task.clocks.totalMs)) {
    const c = task.clocks;
    const parts = [];
    const planMs = c.thinkMs ?? c.plannerMs;
    const actMs = c.dispatchMs ?? c.actMs;
    if (planMs) parts.push(`Plan ${Math.round(planMs)}ms`);
    if (c.gateMs) parts.push(`Gate ${Math.round(c.gateMs)}ms`);
    if (actMs) parts.push(`Act ${Math.round(actMs)}ms`);
    if (c.totalMs && !running) parts.push(`Total ${Math.round(c.totalMs)}ms`);
    clocksStrip.textContent = parts.join(' · ');
    clocksStrip.hidden = parts.length === 0;
  }

  renderSteps(Array.isArray(task.steps) ? task.steps : []);
  renderApprovalPill(running && task.approval ? task : null);

  const finalRep = task.report || task.summary;
  if (finalRep && !running) {
    state.lastReply = String(finalRep);
    floatLastReply.textContent = state.lastReply;
    floatLastReply.hidden = false;
  }
}

function renderSteps(steps) {
  stepsList.innerHTML = '';
  if (!steps.length) {
    const empty = document.createElement('li');
    empty.className = 'step-item';
    empty.dataset.stepStatus = 'pending';
    const left = document.createElement('span');
    left.className = 'step-left';
    const badge = document.createElement('span');
    badge.className = 'step-badge';
    const lbl = document.createElement('span');
    lbl.className = 'step-label';
    lbl.textContent = `Speak (${floatHotkeyBtn.textContent}) or type above to start`;
    left.append(badge, lbl);
    empty.appendChild(left);
    stepsList.appendChild(empty);
    return;
  }

  for (const step of steps) {
    const li = document.createElement('li');
    li.className = 'step-item';
    const st = String(step.status || 'done');
    li.dataset.stepStatus = st;

    const left = document.createElement('span');
    left.className = 'step-left';
    const badge = document.createElement('span');
    badge.className = 'step-badge';
    badge.textContent = st === 'done' ? '✓' : st === 'failed' ? '!' : '';
    const lbl = document.createElement('span');
    lbl.className = 'step-label';
    lbl.textContent = String(step.label || step.action || 'Step');
    left.append(badge, lbl);

    const dur = document.createElement('span');
    dur.className = 'step-dur';
    if (st === 'confirming' && step.countdownSec !== undefined) {
      dur.textContent = `in ${Math.max(0, Math.ceil(step.countdownSec))} s`;
    } else if (Number.isFinite(step.durationMs)) {
      dur.textContent = `${(step.durationMs / 1000).toFixed(1)} s`;
    } else if (st === 'running') {
      dur.textContent = 'live';
    } else {
      dur.textContent = '';
    }
    li.append(left, dur);
    stepsList.appendChild(li);
  }
  stepsList.scrollTop = stepsList.scrollHeight;
}

function renderApprovalPill(taskWithApproval) {
  state.pendingApprovalTask = taskWithApproval || null;
  if (!taskWithApproval || !taskWithApproval.approval) {
    confirmPill.hidden = true;
    return;
  }
  const ap = taskWithApproval.approval;
  confirmPill.hidden = false;
  confirmTitle.textContent = ap.reason || ap.tool || 'Confirm action';
  confirmDetail.textContent = ap.detail || 'Review before Aether performs this step.';
  const rem = Number.isFinite(ap.remainingSec) ? ap.remainingSec : (ap.expiresAt ? Math.max(0, Math.ceil(ap.expiresAt - Date.now() / 1000)) : 30);
  confirmRing.textContent = `${rem}s`;
}

async function resolveApproval(approved) {
  const pending = state.pendingApprovalTask;
  if (!pending?.approval) return;
  confirmPill.hidden = true;
  await api.bridgeCall('POST', '/pilot/confirm', {
    taskId: pending.id,
    approvalId: pending.approval.id,
    approved: Boolean(approved),
  });
}

async function refreshTargetWindows() {
  try {
    const res = await api.bridgeCall('GET', '/pilot/elements');
    const windows = Array.isArray(res?.windows) ? res.windows : [];
    const cur = state.targetApp || '';
    targetSelect.innerHTML = '';
    const autoOpt = document.createElement('option');
    autoOpt.value = '';
    autoOpt.textContent = res?.foreground?.process ? `Auto · ${res.foreground.process}` : 'Auto · Active Window';
    targetSelect.appendChild(autoOpt);
    const seen = new Set(['']);
    for (const w of windows) {
      const proc = String(w.process || '').trim();
      const title = String(w.title || '').trim();
      const val = proc || title;
      if (!val || seen.has(val)) continue;
      seen.add(val);
      const opt = document.createElement('option');
      opt.value = val;
      opt.textContent = title && title !== proc ? `${proc} — ${title.slice(0, 32)}` : proc;
      targetSelect.appendChild(opt);
    }
    if (cur && !seen.has(cur)) {
      const extra = document.createElement('option');
      extra.value = cur;
      extra.textContent = cur;
      targetSelect.appendChild(extra);
    }
    targetSelect.value = cur;
  } catch (_) {}
}

// Drag-or-click handling on collapsed Orb
let dragInfo = null;
let dragFramePending = false;
let latestDragPos = null;

orbBtn.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || state.expanded) return;
  orbBtn.setPointerCapture(e.pointerId);
  dragInfo = {
    startScreenX: e.screenX,
    startScreenY: e.screenY,
    winStartX: window.screenX,
    winStartY: window.screenY,
    moved: false,
  };
});

orbBtn.addEventListener('pointermove', (e) => {
  if (!dragInfo) return;
  const dx = e.screenX - dragInfo.startScreenX;
  const dy = e.screenY - dragInfo.startScreenY;
  if (!dragInfo.moved && Math.hypot(dx, dy) > 5) dragInfo.moved = true;
  if (!dragInfo.moved) return;
  latestDragPos = { x: dragInfo.winStartX + dx, y: dragInfo.winStartY + dy };
  if (!dragFramePending) {
    dragFramePending = true;
    requestAnimationFrame(() => {
      dragFramePending = false;
      if (latestDragPos) api.floatAction('drag-move', latestDragPos);
    });
  }
});

orbBtn.addEventListener('pointerup', (e) => {
  if (!dragInfo) return;
  const info = dragInfo;
  dragInfo = null;
  if (info.moved) {
    api.floatAction('drag-end', {
      x: info.winStartX + (e.screenX - info.startScreenX),
      y: info.winStartY + (e.screenY - info.startScreenY),
    });
  } else {
    api.floatAction('expand');
  }
});

orbBtn.addEventListener('contextmenu', (e) => {
  e.preventDefault();
  api.floatAction('expand');
});

document.getElementById('pop-collapse-btn').addEventListener('click', () => api.floatAction('collapse'));
document.getElementById('pop-studio-btn').addEventListener('click', () => api.floatAction('open-studio'));
document.getElementById('pop-settings-btn').addEventListener('click', () => api.floatAction('open-settings'));

floatMicBtn.addEventListener('click', () => api.floatAction('voice-toggle'));
floatHotkeyBtn.addEventListener('click', () => api.floatAction('voice-toggle'));

floatPromptForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = floatInput.value.trim();
  if (!text) return;
  floatInput.value = '';
  document.body.dataset.state = 'thinking';
  popStatusText.textContent = 'Planning...';
  const res = await api.bridgeCall('POST', '/pilot/run', {
    text,
    mode: state.mode,
    targetApp: state.targetApp,
    async: true,
  });
  if (res?.task) renderTaskState(res.task);
  if (res?.ok === false && res?.error) {
    floatLastReply.textContent = String(res.error);
    floatLastReply.hidden = false;
  }
});

document.querySelectorAll('.mode-seg-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    const mode = btn.dataset.pilotMode;
    applyPilotState({ mode });
    api.floatAction('mode-set', { mode, targetApp: state.targetApp });
  });
});

targetSelect.addEventListener('change', () => {
  state.targetApp = targetSelect.value;
  api.floatAction('mode-set', { mode: state.mode, targetApp: state.targetApp });
});
targetRefreshBtn.addEventListener('click', () => refreshTargetWindows());

nowStopBtn.addEventListener('click', async () => {
  await api.bridgeCall('POST', '/pilot/stop', { taskId: state.activeTask?.id });
});
confirmNowBtn.addEventListener('click', () => resolveApproval(true));
confirmCancelBtn.addEventListener('click', () => resolveApproval(false));

document.querySelectorAll('.qchip').forEach((chip) => {
  chip.addEventListener('click', async () => {
    if (chip.dataset.drawerTab) {
      api.floatAction('open-drawer', { tab: chip.dataset.drawerTab });
    } else if (chip.dataset.prompt) {
      floatInput.value = chip.dataset.prompt;
      floatPromptForm.requestSubmit();
    }
  });
});

window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && state.expanded && !floatInput.value) {
    const active = state.activeTask && (state.activeTask.status === 'running' || state.activeTask.status === 'waiting_approval');
    if (!active) api.floatAction('collapse');
  }
});

// Subscriptions from Main & Backend
api.onPilotState?.((p) => applyPilotState(p));
api.onHotkeyInfo?.((hk) => {
  if (hk?.talk) applyPilotState({ hotkeyLabel: hk.talk });
});
api.onVoiceEnergy?.((ev) => {
  const e = Number(ev?.energy || 0);
  document.documentElement.style.setProperty('--orb-energy', Math.max(0, Math.min(1, e)).toFixed(3));
});
api.onVoiceEvent?.((ev) => {
  if (!ev?.type) return;
  if (ev.type === 'ready') applyPilotState({ liveMicActive: true, systemState: 'listening', systemLabel: 'Listening live...' });
  else if (ev.type === 'audio_chunk') applyPilotState({ systemState: 'speaking', systemLabel: 'Speaking...' });
  else if (ev.type === 'turn_complete') applyPilotState({ systemState: state.liveMicActive ? 'listening' : 'idle', systemLabel: state.liveMicActive ? 'Listening live...' : 'Waiting for you' });
  else if (ev.type === 'closed' || ev.type === 'error') applyPilotState({ liveMicActive: false, systemState: 'idle', systemLabel: 'Waiting for you' });
  else if (ev.type === 'output_transcript' && ev.text) {
    floatLastReply.textContent = String(ev.text);
    floatLastReply.hidden = false;
  }
});
api.onBackendEvent?.((ev) => {
  if (!ev?.type) return;
  if (ev.type === 'snapshot') {
    if (ev.pilot) applyPilotState(ev.pilot);
    const list = Array.isArray(ev.tasks) ? ev.tasks : [];
    const active = list.find((t) => t.status === 'running' || t.status === 'waiting_approval') || list[0];
    if (active) renderTaskState(active);
  } else if (ev.type === 'task_progress' && ev.task) {
    renderTaskState(ev.task);
    const running = ev.task.status === 'running' || ev.task.status === 'waiting_approval';
    applyPilotState({
      systemState: ev.task.waitingApproval ? 'waiting_approval' : running ? 'executing' : ev.task.status === 'failed' ? 'error' : 'idle',
      systemLabel: ev.task.activity || (running ? 'Executing...' : 'Waiting for you'),
    });
  } else if (ev.type === 'pilot_mode') {
    applyPilotState({ mode: ev.mode, targetApp: ev.targetApp });
  } else if (ev.type === 'pilot_halted') {
    applyPilotState({ systemState: 'idle', systemLabel: 'Stopped (Esc×2)' });
    renderApprovalPill(null);
  } else if (ev.type === 'clock_report') {
    const c = ev.clocks || ev;
    const parts = [];
    const planMs = c.thinkMs ?? c.plannerMs;
    const actMs = c.dispatchMs ?? c.actMs;
    if (planMs) parts.push(`Plan ${Math.round(planMs)}ms`);
    if (c.gateMs) parts.push(`Gate ${Math.round(c.gateMs)}ms`);
    if (actMs) parts.push(`Act ${Math.round(actMs)}ms`);
    if (c.totalMs) parts.push(`Total ${Math.round(c.totalMs)}ms`);
    if (parts.length) {
      clocksStrip.textContent = parts.join(' · ');
      clocksStrip.hidden = false;
    }
  }
});

// Live elapsed & approval countdown ticker
_tickTimer = setInterval(() => {
  const t = state.activeTask;
  if (t && (t.status === 'running' || t.status === 'waiting_approval')) {
    const started = t.startedAt || t.createdAt;
    if (started) {
      nowElapsed.textContent = formatElapsed(Date.now() / 1000 - started);
    }
    if (t.approval?.expiresAt) {
      const rem = Math.max(0, Math.ceil(t.approval.expiresAt - Date.now() / 1000));
      confirmRing.textContent = `${rem}s`;
    }
  }
}, 250);

// Boot hydrate
(async () => {
  try {
    const st = await api.getFloatState();
    if (st) applyPilotState(st);
    const tr = await api.bridgeCall('GET', '/work/tasks');
    const tasks = Array.isArray(tr?.tasks) ? tr.tasks : [];
    const cur = tasks.find((t) => t.status === 'running' || t.status === 'waiting_approval') || tasks[0];
    if (cur) renderTaskState(cur);
  } catch (_) {}
})();
