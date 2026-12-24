const SVG_NS = 'http://www.w3.org/2000/svg';
const COLORS = ['#43e3f2', '#37ebbd', '#be8eff', '#5db5ff'];
const finite = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Math.max(0, Number(v)) : null;
const bounded = (v) => { const n = finite(v); return n === null ? null : Math.min(100, n); };

export function matrixTelemetry(telemetry, abilities) {
  const total = finite(abilities?.total ?? telemetry?.abilities_total);
  return {
    connected: telemetry?.ok === true, facts: finite(telemetry?.memory_facts), total,
    enabled: total === null ? null : Math.max(0, total - (finite(abilities?.disabled_count) ?? 0)),
    cloud: finite(telemetry?.connected_count), jobs: finite(telemetry?.running_tasks),
    cpu: bounded(telemetry?.cpu_percent), ram: bounded(telemetry?.ram_percent),
  };
}

export function fiberCurve(sx, sy, tx, ty, lane = 0) {
  if (![sx, sy, tx, ty, lane].every(Number.isFinite)) throw new Error('Invalid fiber coordinates');
  const bend = Math.max(32, (tx - sx) * .42);
  return `M ${sx.toFixed(1)} ${sy.toFixed(1)} C ${(sx + bend).toFixed(1)} ${(sy + lane).toFixed(1)}, ${(tx - bend * .55).toFixed(1)} ${(ty - lane).toFixed(1)}, ${tx.toFixed(1)} ${ty.toFixed(1)}`;
}

export class MatrixHud {
  constructor(root, fibers) {
    this.root = root; this.fibers = fibers;
    this.cards = [...root.querySelectorAll('.matrix-card')];
    this.scopes = [...root.querySelectorAll('canvas[data-scope]')].map((canvas) => ({ canvas, ctx: canvas.getContext('2d'), type: canvas.dataset.scope }));
    this.metrics = matrixTelemetry(null, null); this.connected = false;
    this.energy = 0; this.spectrum = new Float32Array(48); this.state = 'idle';
    this.visible = true; this.destroyed = false; this.raf = 0; this.lastFrame = -Infinity; this.lastLinks = 0;
    this.motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    this.links = this.cards.map((card, i) => {
      const group = document.createElementNS(SVG_NS, 'g');
      group.style.setProperty('--fiber-color', COLORS[i]);
      const paths = ['matrix-fiber-glow', 'matrix-fiber-path', 'matrix-fiber-packet'].map((name) => {
        const p = document.createElementNS(SVG_NS, 'path');
        p.setAttribute('class', name); p.style.animationDelay = `${-i * .53}s`; group.append(p); return p;
      });
      const terminal = document.createElementNS(SVG_NS, 'circle');
      terminal.setAttribute('class', 'matrix-fiber-terminal'); terminal.setAttribute('r', '3'); group.append(terminal);
      fibers.append(group); return { paths, terminal, card };
    });
    this.onResize = () => { this.resizeScopes(); this.updateLinks(); this.requestDraw(); };
    this.onVisibility = () => { this.stop(); this.requestDraw(); };
    this.onMotion = () => { this.root.classList.remove('is-assembling'); this.stop(); this.requestDraw(); };
    window.addEventListener('resize', this.onResize);
    document.addEventListener('visibilitychange', this.onVisibility);
    this.motionQuery.addEventListener('change', this.onMotion);
    this.pointerHandlers = this.cards.map((card) => {
      const move = (e) => {
        if (this.motionQuery.matches) return;
        const r = card.getBoundingClientRect();
        card.style.setProperty('--tilt-x', `${((e.clientX - r.left) / r.width - .5) * 8}deg`);
        card.style.setProperty('--tilt-y', `${-((e.clientY - r.top) / r.height - .5) * 6}deg`);
        this.linksDirtyUntil = performance.now() + 400;
      };
      const leave = () => { card.style.removeProperty('--tilt-x'); card.style.removeProperty('--tilt-y'); this.linksDirtyUntil = performance.now() + 400; this.updateLinks(); };
      card.addEventListener('pointermove', move); card.addEventListener('pointerleave', leave);
      return { card, move, leave };
    });
    this.resizeObserver = new ResizeObserver(this.onResize); this.resizeObserver.observe(root);
    this.resizeScopes(); this.replay();
  }

  resizeScopes() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    for (const { canvas } of this.scopes) {
      const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
      if (w && h && (canvas.width !== w || canvas.height !== h)) { canvas.width = w; canvas.height = h; }
    }
  }

  setConnected(connected) {
    this.connected = Boolean(connected); this.root.dataset.connected = String(this.connected);
    this.root.querySelectorAll('.matrix-live-caption').forEach((el) => { el.textContent = this.connected ? 'LINK ACTIVE' : 'OFFLINE'; });
  }

  updateTelemetry(telemetry, abilities) {
    this.metrics = matrixTelemetry(telemetry, abilities); this.setConnected(this.metrics.connected);
    const text = (id, value, suffix = '') => { document.getElementById(id).textContent = value === null ? `—${suffix}` : `${value}${suffix}`; };
    text('matrix-memory-count', this.metrics.facts); text('matrix-enabled-count', this.metrics.enabled);
    text('matrix-cloud-count', this.metrics.cloud); text('matrix-job-count', this.metrics.jobs);
    for (const key of ['cpu', 'ram']) {
      text(`matrix-${key}-value`, this.metrics[key], '%');
      document.getElementById(`matrix-${key}-fill`).style.width = `${this.metrics[key] ?? 0}%`;
    }
    this.requestDraw();
  }

  setState(state) {
    this.state = state || 'idle';
    document.getElementById('matrix-voice-state').textContent = ({ idle: 'STANDBY', listening: 'LISTENING', speaking: 'VOICE STREAM', thinking: 'REASONING', executing: 'EXECUTING', waiting_approval: 'APPROVAL' })[this.state] || this.state.toUpperCase();
    this.root.dataset.activity = this.state; this.requestDraw();
  }

  setAudio(energy, bins) {
    this.energy = Math.max(0, Math.min(1, Number(energy) || 0));
    if (bins) for (let i = 0; i < this.spectrum.length; i++) this.spectrum[i] = (bins[i] || 0) / 255;
  }

  setVisible(visible) {
    if (this.visible === Boolean(visible)) return;
    this.visible = Boolean(visible); this.stop();
    if (this.visible) { this.resizeScopes(); this.replay(); }
  }

  replay() {
    if (this.destroyed) return;
    clearTimeout(this.revealTimer); this.root.classList.remove('is-assembling'); this.bootTime = performance.now();
    if (!this.motionQuery.matches && this.visible) {
      void this.root.offsetWidth; this.root.classList.add('is-assembling');
      this.revealTimer = setTimeout(() => { this.root.classList.remove('is-assembling'); this.updateLinks(); }, 1800);
    }
    this.updateLinks(); this.requestDraw();
  }

  updateLinks() {
    if (this.destroyed || !this.visible || window.innerWidth <= 1080) { this.fibers.style.visibility = 'hidden'; return; }
    this.fibers.style.visibility = ''; this.fibers.setAttribute('viewBox', `0 0 ${window.innerWidth} ${window.innerHeight}`);
    const avatar = document.getElementById('avatar-stage-wrap'), rect = avatar && !avatar.hidden ? avatar.getBoundingClientRect() : null;
    const tx = rect?.width > 40 ? rect.left + rect.width * .16 : window.innerWidth * .435;
    const baseY = rect?.height > 40 ? rect.top + rect.height * .28 : window.innerHeight * .37;
    this.links.forEach(({ card, paths, terminal }, i) => {
      const r = card.getBoundingClientRect(), ty = baseY + i * 34;
      paths.forEach((p, j) => p.setAttribute('d', fiberCurve(r.right, r.top + r.height * .5 + (j === 1 ? 2 : 0), tx, ty, i * 2)));
      terminal.setAttribute('cx', tx); terminal.setAttribute('cy', ty);
    });
  }

  draw(now) {
    const t = this.motionQuery.matches || !this.connected ? 0 : now * .001;
    const busy = ['thinking', 'executing', 'speaking'].includes(this.state) ? .55 : .16;
    this.scopes.forEach(({ canvas, ctx, type }, index) => {
      if (!ctx) return;
      const w = canvas.width, h = canvas.height, color = COLORS[index] || COLORS[0];
      ctx.clearRect(0, 0, w, h); ctx.strokeStyle = '#1c3d485c'; ctx.lineWidth = 1;
      for (let x = 0; x < w; x += 20) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke(); }
      for (let y = 0; y < h; y += 12) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke(); }
      if (type === 'skills') {
        const count = 26, step = w / count;
        for (let i = 0; i < count; i++) {
          const base = this.connected ? .16 + (Math.sin(t * 2.3 + i * .64) * .5 + .5) * (.25 + busy * .3) : .10;
          const bh = h * Math.min(.96, base + this.spectrum[i] * .4);
          const gradient = ctx.createLinearGradient(0, h - bh, 0, h);
          gradient.addColorStop(0, '#83ffdd'); gradient.addColorStop(1, '#0b6e64');
          ctx.fillStyle = gradient; ctx.fillRect(i * step + 1, h - bh, Math.max(1, step - 3), bh);
          ctx.fillStyle = '#abffe7'; ctx.fillRect(i * step + 1, h - bh - 3, Math.max(1, step - 3), 1);
        }
      } else {
        for (let layer = 0; layer < 2; layer++) {
          ctx.beginPath(); ctx.strokeStyle = color; ctx.globalAlpha = layer ? .23 : .9;
          ctx.shadowColor = color; ctx.shadowBlur = layer ? 0 : 5; ctx.lineWidth = layer ? 3 : 1.3;
          for (let x = 0; x <= w; x += 2) {
            const n = x / w, envelope = Math.sin(n * Math.PI);
            const amplitude = type === 'brain' ? .12 + this.energy * .28 + busy * .11 : .15 + busy * .07;
            const y = h * .5 + Math.sin(n * 16 - t * 2.4 + layer * .4) * Math.sin(n * 5 + t * .9) * h * amplitude * envelope;
            if (!x) ctx.moveTo(x, y); else ctx.lineTo(x, y);
          }
          ctx.stroke(); ctx.shadowBlur = 0; ctx.globalAlpha = 1;
        }
        ctx.fillStyle = color; ctx.beginPath(); ctx.arc((t * 38) % Math.max(1, w), h * .5, 1.8, 0, Math.PI * 2); ctx.fill();
      }
    });
  }

  requestDraw() {
    if (this.destroyed || !this.visible || document.hidden || this.raf) return;
    if (this.motionQuery.matches) { this.draw(0); this.updateLinks(); return; }
    this.raf = requestAnimationFrame(this.frame);
  }

  frame = (now) => {
    this.raf = 0;
    if (this.destroyed || !this.visible || document.hidden) return;
    if (now - this.lastFrame >= 33) {
      this.draw(now); this.lastFrame = now;
      if (now - this.lastLinks > 100 && (now - this.bootTime < 2200 || now < this.linksDirtyUntil)) { this.updateLinks(); this.lastLinks = now; }
    }
    this.requestDraw();
  };

  stop() { cancelAnimationFrame(this.raf); this.raf = 0; }
  destroy() {
    this.destroyed = true; this.stop(); clearTimeout(this.revealTimer);
    window.removeEventListener('resize', this.onResize); document.removeEventListener('visibilitychange', this.onVisibility);
    this.motionQuery.removeEventListener('change', this.onMotion); this.resizeObserver.disconnect();
    this.pointerHandlers.forEach(({ card, move, leave }) => { card.removeEventListener('pointermove', move); card.removeEventListener('pointerleave', leave); });
    this.fibers.replaceChildren();
  }
}
