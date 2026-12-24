export function assemblyEnvelope(progress) {
  const p = Math.max(0, Math.min(1, Number(progress) || 0));
  return { progress: p, flare: Math.sin(p * Math.PI), radius: .65 + p * .35 };
}

export function drawProjectionBase(engine, t, progress) {
  const { waveCtx: ctx, waveCanvas: canvas } = engine;
  if (!ctx || !canvas) return;
  const w = canvas.width, h = canvas.height, boot = assemblyEnvelope(progress);
  const rx = h * .255 * boot.radius;
  ctx.save(); ctx.translate(w * .5, h * .795);
  const gradient = ctx.createRadialGradient(0, 0, 1, 0, 0, rx);
  gradient.addColorStop(0, `rgba(42,220,255,${.12 + boot.flare * .28})`);
  gradient.addColorStop(1, 'rgba(42,220,255,0)');
  ctx.save(); ctx.scale(1, .17); ctx.fillStyle = gradient; ctx.beginPath(); ctx.arc(0, 0, rx, 0, Math.PI * 2); ctx.fill(); ctx.restore();
  ctx.shadowColor = '#25d6ff'; ctx.shadowBlur = 8;
  for (let i = 0; i < 3; i++) {
    const r = rx * (1 + i * .17);
    ctx.beginPath(); ctx.strokeStyle = `rgba(82,216,250,${.36 - i * .08})`; ctx.lineWidth = 1;
    ctx.ellipse(0, 0, r, r * .115, 0, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.strokeStyle = i === 1 ? '#efba69' : '#7ae9ff';
    ctx.ellipse(0, 0, r, r * .115, 0, t * .35 + i * 2, t * .35 + i * 2 + .48); ctx.stroke();
  }
  if (progress < 1) {
    ctx.beginPath(); ctx.strokeStyle = `rgba(85,230,255,${boot.flare * .5})`;
    ctx.ellipse(0, -h * .54 * progress, rx * (.45 + boot.flare * .3), 12, 0, 0, Math.PI * 2); ctx.stroke();
  }
  ctx.restore();
}
