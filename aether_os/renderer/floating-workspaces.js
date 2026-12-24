function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = String(text);
  return el;
}

export class FloatingWorkspaces {
  constructor(root, { bridge, onCard, onMessage }) {
    this.root = root;
    this.bridge = bridge;
    this.onCard = onCard;
    this.onMessage = onMessage;
    this.entries = new Map();
    this.dismissed = new Map();
    this.drafts = new Map();
    this.dirtyFields = new Map();
    this.front = 1;
    this.resize = () => this.entries.forEach((entry) => this.position(entry, entry.x, entry.y));
    window.addEventListener('resize', this.resize);
  }

  draftFor(card) {
    if (!this.drafts.has(card.id)) this.drafts.set(card.id, {});
    if (!this.dirtyFields.has(card.id)) this.dirtyFields.set(card.id, new Set());
    const draft = this.drafts.get(card.id), dirty = this.dirtyFields.get(card.id);
    for (const field of card.fields || []) if (!dirty.has(field.key)) draft[field.key] = String(field.value || '');
    return draft;
  }

  updateDraft(id, key, value) {
    this.drafts.get(id)[key] = value;
    this.dirtyFields.get(id).add(key);
  }

  position(entry, x, y) {
    const minLeft = window.innerWidth <= 1180 ? 16 : 304;
    const minTop = window.innerWidth <= 1100 ? 156 : 140;
    const maxX = Math.max(minLeft, window.innerWidth - (entry.el.offsetWidth || 390) - 16);
    const maxY = Math.max(minTop, window.innerHeight - (entry.el.offsetHeight || 280) - 96);
    entry.x = Math.max(minLeft, Math.min(maxX, x));
    entry.y = Math.max(minTop, Math.min(maxY, y));
    entry.el.style.left = `${entry.x}px`; entry.el.style.top = `${entry.y}px`;
  }

  upsert(card) {
    if (!card?.id || !/image|design|code|email|call|approval_action|canvas/.test(`${card.kind} ${card.actionType}`)) return;
    const signature = JSON.stringify(card);
    if (this.dismissed.get(card.id) === signature) return;
    let entry = this.entries.get(card.id);
    if (entry?.signature === signature) return;
    if (!entry && this.entries.size >= 6) {
      const oldest = [...this.entries.values()].find((e) => e.card.status !== 'waiting_approval');
      if (!oldest) return; // All approval cards remain available in the conversation.
      oldest.el.remove(); this.entries.delete(oldest.card.id);
    }
    if (!entry) {
      entry = { el: element('article', 'workspace-card'), draft: {}, x: window.innerWidth - 425, y: 215 + this.entries.size * 25 };
      entry.el.dataset.workspaceId = card.id;
      this.entries.set(card.id, entry); this.root.append(entry.el);
    }
    entry.card = card; entry.signature = signature;
    entry.imageUrl = '';
    entry.draft = this.draftFor(card);
    const waiting = card.status === 'waiting_approval';
    const head = element('header', 'workspace-head');
    head.tabIndex = 0;
    head.setAttribute('aria-label', `${card.title || 'Artifact'}; drag or use arrow keys to move`);
    head.append(element('span', '', card.title || (card.kind === 'image_result' ? 'DESIGN RESULT' : 'ARTIFACT WORKSPACE')));
    const close = element('button', 'workspace-close', '×');
    close.type = 'button'; close.setAttribute('aria-label', 'Close workspace');
    close.onclick = () => { this.dismissed.set(card.id, signature); entry.el.remove(); this.entries.delete(card.id); };
    head.append(close);
    let drag;
    head.onpointerdown = (e) => {
      if (e.target.closest('button')) return;
      drag = [e.clientX - entry.x, e.clientY - entry.y];
      head.setPointerCapture(e.pointerId); entry.el.style.zIndex = ++this.front;
    };
    head.onpointermove = (e) => { if (drag) this.position(entry, e.clientX - drag[0], e.clientY - drag[1]); };
    head.onpointerup = head.onpointercancel = () => { drag = null; };
    head.onkeydown = (e) => {
      if (!e.key.startsWith('Arrow') || e.target !== head) return;
      e.preventDefault();
      this.position(entry, entry.x + (e.key === 'ArrowLeft' ? -16 : e.key === 'ArrowRight' ? 16 : 0), entry.y + (e.key === 'ArrowUp' ? -16 : e.key === 'ArrowDown' ? 16 : 0));
    };
    const body = element('div', 'workspace-body');
    body.append(element('span', 'workspace-status', String(card.status || 'READY').replaceAll('_', ' ').toUpperCase()));
    if (card.imagePath) {
      const image = element('img'); image.alt = card.prompt || 'Generated artifact preview'; body.append(image);
      this.bridge('GET', '/media/preview?path=' + encodeURIComponent(card.imagePath)).then((r) => {
        if (entry.signature === signature && r?.ok && /^data:image\/(png|jpeg|webp|gif);base64,/i.test(r.dataUrl || '')) {
          image.src = r.dataUrl; entry.imageUrl = r.dataUrl;
        }
      }).catch(() => this.onMessage('Image preview unavailable.'));
    }
    if (card.code || card.content || card.result) body.append(element('pre', '', card.code || card.content || card.result));
    for (const field of card.fields || []) {
      if (!(field.key in entry.draft)) entry.draft[field.key] = String(field.value || '');
      const label = element('label', 'workspace-field', field.label || field.key);
      const input = element(field.multiline ? 'textarea' : 'input');
      if (field.multiline) input.rows = 3;
      input.value = waiting ? entry.draft[field.key] : String(field.value || '');
      input.readOnly = !(waiting && field.editable);
      input.oninput = () => { this.updateDraft(card.id, field.key, input.value); };
      label.append(input); body.append(label);
    }
    const actions = element('div', 'workspace-actions');
    const button = (label, action, className = '') => {
      const b = element('button', className, label); b.type = 'button';
      b.onclick = async () => {
        b.disabled = true;
        try { await action(); } catch (e) { this.onMessage(e.message || 'Action failed.'); } finally { b.disabled = false; }
      };
      actions.append(b);
    };
    const refineForm = element('form', 'workspace-refine');
    const prompt = element('input'); prompt.placeholder = 'Refine this artifact…'; prompt.setAttribute('aria-label', 'Refinement prompt');
    prompt.value = entry.prompt || ''; prompt.oninput = () => { entry.prompt = prompt.value; };
    const submit = element('button', '', 'Refine →'); submit.type = 'submit';
    const refine = async (request) => {
      if (!request.trim()) { prompt.focus(); return; }
      const context = JSON.stringify({
        artifactId: card.id,
        kind: card.kind,
        actionType: card.actionType,
        status: card.status,
        imagePath: card.imagePath,
        code: card.code,
        fields: entry.draft,
      }).slice(0, 16000);
      const isImageArt = /image|design/.test(String(card.kind || ''));
      const res = await this.bridge('POST', '/work/task', {
        text: `Refine this artifact draft only (update fields in place without dispatching any external message or call). Request: ${request}\nArtifact: ${context}`,
        async: isImageArt,
      });
      if (res?.ok === false) throw new Error(res.error || 'Refinement failed');
      (res?.cards || []).forEach(this.onCard);
      if (res?.card) this.onCard(res.card);
      this.onMessage(res?.report || res?.error || (res?.taskId ? `Refinement queued · ${res.taskId}` : 'Draft refined.'));
    };
    if (/image|design/.test(card.kind)) for (const chip of ['Enhance', 'Remove BG']) button(chip, () => refine(chip));
    button('Edit', async () => {
      const input = body.querySelector('input:not([readonly]),textarea:not([readonly])');
      if (input) {
        input.focus();
        return;
      }
      if (/^(email_send|whatsapp_send|social_reply|calendar_event)$/.test(String(card.actionType || ''))) {
        const cleanDraft = {};
        for (const [k, v] of Object.entries(entry.draft || {})) {
          cleanDraft[k] = /^UNAVAILABLE$/i.test(String(v || '').trim()) ? '' : String(v || '');
        }
        const created = await this.bridge('POST', '/cards/create', { actionType: card.actionType, ...cleanDraft });
        if (created?.card) this.onCard(created.card);
        this.onMessage('New editable draft opened — edit fields and click Approve & Send.');
        return;
      }
      prompt.focus();
    });
    if (waiting) {
      button(/email/.test(card.actionType) ? 'Approve & Send' : /call/.test(card.actionType) ? 'Approve Call' : 'Approve', async () => {
        const res = await this.bridge('POST', '/cards/approve', { cardId: card.id, fields: entry.draft });
        if (res?.card) this.onCard(res.card);
        this.onMessage(res?.result || res?.error || 'Approval submitted.');
      }, 'workspace-approve');
      button('Reject', async () => {
        const res = await this.bridge('POST', '/cards/reject', { cardId: card.id });
        if (res?.card) this.onCard(res.card);
        this.onMessage(res?.error || 'Rejection submitted.');
      });
    }
    button('Save', () => {
      const data = entry.imageUrl || URL.createObjectURL(new Blob([card.code || card.content || JSON.stringify({ ...card, fields: entry.draft }, null, 2)], { type: 'text/plain;charset=utf-8' }));
      const extension = entry.imageUrl ? entry.imageUrl.match(/^data:image\/(\w+)/)[1].replace('jpeg', 'jpg') : 'txt';
      const link = element('a'); link.href = data; link.download = `aether-${String(card.id).replace(/[^a-z0-9_-]/gi, '_')}.${extension}`;
      link.click();
      if (!entry.imageUrl) setTimeout(() => URL.revokeObjectURL(data), 1000);
    });
    refineForm.onsubmit = async (e) => {
      e.preventDefault(); submit.disabled = true;
      try { await refine(prompt.value); } catch (error) { this.onMessage(error.message); } finally { submit.disabled = false; }
    };
    refineForm.append(prompt, submit);
    entry.el.replaceChildren(head, body, actions, refineForm);
    this.position(entry, entry.x, entry.y);
  }

  destroy() {
    window.removeEventListener('resize', this.resize);
    this.entries.clear(); this.dismissed.clear(); this.drafts.clear(); this.dirtyFields.clear(); this.root.replaceChildren();
  }
}
