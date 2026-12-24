const api = window.aetherAPI;
const layer = document.getElementById('layer');

function renderPreview(ev) {
  layer.innerHTML = '';
  if (!ev || ev.cleared || ev.withdrawn || ev.type === 'pilot_halted') {
    return;
  }

  const outcome = String(ev.outcome || ev.mode || 'background').toLowerCase();

  if (ev.rect && ev.rect.width > 2 && ev.rect.height > 2) {
    const box = document.createElement('div');
    box.className = 'target-box';
    box.dataset.outcome = outcome;
    box.style.left = `${Math.round(ev.rect.x)}px`;
    box.style.top = `${Math.round(ev.rect.y)}px`;
    box.style.width = `${Math.round(ev.rect.width)}px`;
    box.style.height = `${Math.round(ev.rect.height)}px`;
    layer.appendChild(box);
  }

  if (Array.isArray(ev.numbers) && ev.numbers.length) {
    for (const item of ev.numbers) {
      if (!Number.isFinite(item?.x) || !Number.isFinite(item?.y)) continue;
      const badge = document.createElement('div');
      badge.className = 'target-num-badge';
      badge.textContent = String(item.n ?? '');
      badge.style.left = `${Math.max(14, Math.round(item.x))}px`;
      badge.style.top = `${Math.max(14, Math.round(item.y))}px`;
      layer.appendChild(badge);
    }
    return;
  }

  let lx = null;
  let ly = null;
  if (Number.isFinite(ev.x) && Number.isFinite(ev.y)) {
    const dot = document.createElement('div');
    dot.className = 'target-dot';
    dot.style.left = `${Math.round(ev.x)}px`;
    dot.style.top = `${Math.round(ev.y)}px`;
    layer.appendChild(dot);
    lx = ev.x + 16;
    ly = ev.y - 32;
  } else if (ev.rect) {
    lx = ev.rect.x;
    ly = ev.rect.y - 30;
  }

  if (ev.label && lx !== null && ly !== null) {
    const pill = document.createElement('div');
    pill.className = 'target-label';
    pill.textContent = String(ev.label).slice(0, 72);
    pill.style.left = `${Math.max(8, Math.round(lx))}px`;
    pill.style.top = `${Math.max(8, Math.round(ly))}px`;
    layer.appendChild(pill);
  }
}

api.onOverlayPreview?.(renderPreview);
