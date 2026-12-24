"""Clean browser-ready Settings UI for MBA AI Assistant API Keys & ERP Integration."""

SETTINGS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MBA Assistant — API Keys & Integrations</title>
  <style>
    :root {
      --bg: #070b14;
      --card: rgba(15, 23, 42, 0.88);
      --border: rgba(56, 189, 248, 0.2);
      --cyan: #22d3ee;
      --green: #10b981;
      --amber: #f59e0b;
      --text: #f8fafc;
      --muted: #94a3b8;
    }
    * { box-sizing: border-box; font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; }
    body {
      margin: 0; padding: 24px 16px 48px; min-height: 100vh; color: var(--text);
      background: radial-gradient(circle at top right, rgba(34,211,238,0.12), transparent 45%), var(--bg);
    }
    .wrap { max-width: 880px; margin: 0 auto; display: flex; flex-direction: column; gap: 18px; }
    .topbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }
    .title { font-size: 22px; font-weight: 800; letter-spacing: -0.02em; }
    .sub { font-size: 13px; color: var(--muted); margin-top: 2px; }
    .card {
      background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 18px;
      box-shadow: 0 12px 32px rgba(0,0,0,0.35);
    }
    h2 { margin: 0 0 6px; font-size: 15px; color: var(--cyan); text-transform: uppercase; letter-spacing: 0.06em; }
    p.desc { margin: 0 0 14px; font-size: 12.5px; color: var(--muted); line-height: 1.5; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
    .field { display: flex; flex-direction: column; gap: 5px; background: rgba(2,6,23,0.55); border: 1px solid rgba(148,163,184,0.15); border-radius: 12px; padding: 11px; }
    .field-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
    .field label { font-size: 12.5px; font-weight: 600; color: #e2e8f0; }
    .badge { font-size: 10.5px; padding: 2px 7px; border-radius: 999px; font-weight: 600; }
    .badge.ok { background: rgba(16,185,129,0.16); color: #34d399; border: 1px solid rgba(16,185,129,0.35); }
    .badge.no { background: rgba(148,163,184,0.12); color: #94a3b8; border: 1px solid rgba(148,163,184,0.2); }
    .field small { font-size: 11px; color: var(--muted); line-height: 1.35; }
    .field a { color: var(--cyan); font-size: 11px; text-decoration: none; }
    .field a:hover { text-decoration: underline; }
    input, select {
      width: 100%; background: rgba(15,23,42,0.95); color: #fff; border: 1px solid rgba(148,163,184,0.25);
      border-radius: 8px; padding: 8px 10px; font-size: 13px; outline: none;
    }
    input:focus, select:focus { border-color: var(--cyan); box-shadow: 0 0 0 2px rgba(34,211,238,0.18); }
    .actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; position: sticky; bottom: 14px; background: rgba(7,11,20,0.92); padding: 12px 16px; border: 1px solid var(--border); border-radius: 14px; backdrop-filter: blur(10px); }
    .btn {
      border: none; border-radius: 10px; padding: 10px 18px; font-weight: 700; font-size: 13.5px; cursor: pointer;
    }
    .btn-primary { background: linear-gradient(135deg, #06b6d4, #2563eb); color: #fff; }
    .btn-secondary { background: rgba(255,255,255,0.08); color: #e2e8f0; text-decoration: none; display: inline-flex; align-items: center; }
    #saveMsg { font-size: 13px; font-weight: 600; color: #34d399; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="topbar">
      <div>
        <div class="title">🔑 MBA Assistant — User API Keys & Cloud ERP Settings</div>
        <div class="sub">Har user apni marzi ki AI Brain, Research, Media aur MBA SoftHub ERP API keys yahan safe tareeqe se add ya update kar sakta hai.</div>
      </div>
      <a class="btn btn-secondary" href="/remote">← Back to Remote</a>
    </div>

    <div class="card">
      <h2>1. Active AI Brain & LLM Keys</h2>
      <p class="desc">Saved keys encrypted/masked status me dikhai jati hain. Agar kisi field ko khali chhodein to purani saved key mehfooz rehti hai.</p>
      <div class="grid" style="margin-bottom: 12px;">
        <div class="field">
          <label for="activeProvider">Active Default Brain</label>
          <select id="activeProvider"></select>
        </div>
        <div class="field">
          <label for="assistantName">Assistant Persona Name</label>
          <input id="assistantName" type="text" placeholder="JINN / MIRA / APEX" />
        </div>
      </div>
      <div class="grid" id="llmGrid"></div>
    </div>

    <div class="card">
      <h2>2. News, Web Research, Voice & Media API Keys</h2>
      <p class="desc">Free DuckDuckGo & Google News / Dawn RSS built-in hain. Zyada deep research, stock video aur fast voice ke liye niche optional API keys add karein.</p>
      <div class="grid" id="integrationsGrid"></div>
    </div>

    <div class="card">
      <h2>3. MBA SoftHub SaaS & ERP Connection</h2>
      <p class="desc">School, Pharmigo, Restaurant, Shopigo aur Master Admin Center ko connect karne ke liye apna portal domain aur optional Admin Secret dein.</p>
      <div class="grid">
        <div class="field">
          <label for="erpApiBase">ERP Backend URL</label>
          <input id="erpApiBase" type="text" placeholder="https://api.mbasofthub.com" />
        </div>
        <div class="field">
          <label for="erpTenant">Default Portal Domain / Tenant</label>
          <input id="erpTenant" type="text" placeholder="e.g. school.mbasofthub.com" />
        </div>
        <div class="field">
          <div class="field-head">
            <label for="erpSecret">MBA Admin Secret</label>
            <span class="badge no" id="erpSecretBadge">Not Set</span>
          </div>
          <input id="erpSecret" type="password" placeholder="Leave blank to keep saved secret" />
          <small>Sirf Master Admin Dashboard (/admin) ke stats ke liye darkaar.</small>
        </div>
      </div>
    </div>

    <div class="actions">
      <button class="btn btn-primary" id="saveAllBtn" onclick="saveAll()">💾 Save All Keys & Reload Brain</button>
      <span id="saveMsg"></span>
    </div>
  </div>

  <script>
    const TOKEN = "{{SESSION_TOKEN}}" || new URLSearchParams(location.search).get('token') || localStorage.getItem('mba_remote_token') || '';
    if (TOKEN) { try { localStorage.setItem('mba_remote_token', TOKEN); } catch (_) {} }
    function hdrs(json = false) {
      const h = {};
      if (TOKEN) h['x-mba-voice-token'] = TOKEN;
      if (json) h['Content-Type'] = 'application/json';
      return h;
    }

    let currentState = null;

    function renderSettings(data) {
      currentState = data;
      const brain = data.brain || {};
      const providers = brain.providers || {};
      const activeSel = document.getElementById('activeProvider');
      activeSel.innerHTML = '';
      const llmGrid = document.getElementById('llmGrid');
      llmGrid.innerHTML = '';

      Object.entries(providers).forEach(([pid, info]) => {
        const opt = document.createElement('option');
        opt.value = pid;
        opt.textContent = info.name || pid.toUpperCase();
        if (pid === brain.active_provider) opt.selected = true;
        activeSel.appendChild(opt);

        const box = document.createElement('div');
        box.className = 'field';
        const statusBadge = info.configured
          ? `<span class="badge ok">✓ Saved ${info.masked_key || ''}</span>`
          : `<span class="badge no">Not Set</span>`;
        const linkHtml = info.key_url ? `<a href="${info.key_url}" target="_blank" rel="noopener">Get API Key ↗</a>` : '';
        box.innerHTML = `
          <div class="field-head"><label>${pid.toUpperCase()} Model & Key</label>${statusBadge}</div>
          <input data-model-for="${pid}" type="text" value="${info.model || ''}" placeholder="Model ID" />
          ${info.requires_key ? `<input data-key-for="${pid}" type="password" placeholder="Paste new ${pid.toUpperCase()} API key (blank = keep saved)" />` : `<small>Offline engine — no API key needed.</small>`}
          <div class="field-head"><small>${info.description || ''}</small>${linkHtml}</div>
        `;
        llmGrid.appendChild(box);
      });

      document.getElementById('assistantName').value = (data.assistant && data.assistant.name) || 'JINN';

      const intGrid = document.getElementById('integrationsGrid');
      intGrid.innerHTML = '';
      Object.entries(data.integrations || {}).forEach(([k, meta]) => {
        if (k === 'erp_admin_secret') return;
        const box = document.createElement('div');
        box.className = 'field';
        const b = meta.configured
          ? `<span class="badge ok">✓ Saved ${meta.masked_key || ''}</span>`
          : `<span class="badge no">Optional</span>`;
        box.innerHTML = `
          <div class="field-head"><label>${meta.label || k}</label>${b}</div>
          <input data-integ-for="${k}" type="password" placeholder="Paste key (leave blank to keep saved)" />
          <div class="field-head"><small>${meta.required_for || ''}</small>${meta.portal_url ? `<a href="${meta.portal_url}" target="_blank" rel="noopener">Portal ↗</a>` : ''}</div>
        `;
        intGrid.appendChild(box);
      });

      const erp = data.erp || {};
      document.getElementById('erpApiBase').value = erp.api_base || 'https://api.mbasofthub.com';
      document.getElementById('erpTenant').value = erp.tenant_domain || '';
      const secBadge = document.getElementById('erpSecretBadge');
      if (erp.admin_secret_configured) {
        secBadge.className = 'badge ok';
        secBadge.textContent = '✓ Saved ' + (erp.admin_secret_masked || '');
      } else {
        secBadge.className = 'badge no';
        secBadge.textContent = 'Not Set';
      }
    }

    async function loadAll() {
      const res = await fetch('/assistant-settings', { headers: hdrs() });
      if (!res.ok) {
        document.getElementById('saveMsg').style.color = '#f87171';
        document.getElementById('saveMsg').textContent = 'Auth required or server unavailable (open via Remote/Desktop token).';
        return;
      }
      renderSettings(await res.json());
    }

    async function saveAll() {
      const btn = document.getElementById('saveAllBtn');
      const msg = document.getElementById('saveMsg');
      btn.disabled = true;
      msg.style.color = '#22d3ee';
      msg.textContent = 'Saving...';

      const providers = {};
      document.querySelectorAll('[data-model-for]').forEach(el => {
        const pid = el.getAttribute('data-model-for');
        providers[pid] = providers[pid] || {};
        providers[pid].model = el.value.trim();
      });
      document.querySelectorAll('[data-key-for]').forEach(el => {
        const pid = el.getAttribute('data-key-for');
        if (el.value.trim()) {
          providers[pid] = providers[pid] || {};
          providers[pid].api_key = el.value.trim();
        }
      });

      const integrations = {};
      document.querySelectorAll('[data-integ-for]').forEach(el => {
        const k = el.getAttribute('data-integ-for');
        if (el.value.trim()) integrations[k] = el.value.trim();
      });

      const payload = {
        active_provider: document.getElementById('activeProvider').value,
        assistant: { name: document.getElementById('assistantName').value.trim() || 'JINN' },
        providers,
        integrations,
        erp: {
          api_base: document.getElementById('erpApiBase').value.trim(),
          tenant_domain: document.getElementById('erpTenant').value.trim(),
          admin_secret: document.getElementById('erpSecret').value.trim(),
        }
      };

      try {
        const res = await fetch('/assistant-settings', {
          method: 'POST',
          headers: hdrs(true),
          body: JSON.stringify(payload),
        });
        const out = await res.json();
        if (!res.ok || !out.ok) throw new Error(out.error || 'Failed to save');
        renderSettings(out.settings || out);
        document.querySelectorAll('input[type="password"]').forEach(el => { el.value = ''; });
        msg.style.color = '#34d399';
        msg.textContent = '✓ All API keys saved & AI brain reloaded!';
      } catch (e) {
        msg.style.color = '#f87171';
        msg.textContent = 'Error: ' + e.message;
      } finally {
        btn.disabled = false;
      }
    }

    loadAll();
  </script>
</body>
</html>
"""
