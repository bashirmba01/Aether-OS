'use strict';

const { chromium } = require('playwright');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

async function main() {
  const root = path.resolve(__dirname, '..', 'renderer');
  const out = path.resolve(__dirname, '..', 'artifacts', 'verification');
  fs.mkdirSync(out, { recursive: true });
  const server = http.createServer((req, res) => {
    const file = path.resolve(root, '.' + new URL(req.url, 'http://localhost').pathname);
    if (!file.startsWith(root + path.sep)) { res.writeHead(403).end(); return; }
    fs.readFile(file, (err, data) => {
      if (err) { res.writeHead(404).end(); return; }
      res.setHeader('Content-Type', file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : 'text/html');
      res.end(data);
    });
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  let browser;
  const errors = [];
  try {
    browser = await chromium.launch({ headless: true, args: ['--enable-unsafe-swiftshader'] });
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1,
      ...(process.env.AETHER_RECORD_MOTION === '1' ? { recordVideo: { dir: path.join(out, 'motion'), size: { width: 1440, height: 900 } } } : {}),
    });
    page.setDefaultTimeout(60000);
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    await page.addInitScript(() => {
      if (!localStorage.getItem('aether_os_settings_v1')) localStorage.setItem('aether_os_settings_v1', JSON.stringify({ holoQuality: 'ultra' }));
      window.__calls = [];
      window.__emitBackend = () => {};
      window.aetherAPI = {
        bridgeCall: async (method, route, body) => {
          window.__calls.push({ method, route, body });
          if (route === '/abilities') return { ok: true, total: 244, abilities: [], disabled_count: 0 };
          if (route.startsWith('/media/preview')) return { ok: true, dataUrl: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=' };
          if (route.startsWith('/ui/feed')) return { ok: true, brain: { state: 'idle' }, cards: [] };
          if (route === '/system/telemetry') return { ok: true, cpu_percent: 12, ram_percent: 38, volume: 60, windows: [], memory_facts: 84 };
          if (route === '/brain-settings') return { ok: true, active_provider: 'gemini', providers: { gemini: { model: 'gemini-3.8-live', configured: true } } };
          if (route === '/work/task') return { ok: true, report: 'Refinement queued', cards: [] };
          if (route === '/cards/approve') return { ok: true, card: { id: body.cardId, kind: 'approval_action', status: 'sent', title: 'Email approved', fields: [] }, result: 'Approved (fixture only)' };
          return { ok: true, tasks: [], agents: [], templates: [], presets: [], apps: [] };
        },
        getSettings: async () => ({}),
        getBackendStatus: async () => ({ status: 'connected' }),
        onBackendStatus: (callback) => { window.__emitStatus = callback; return () => {}; },
        onBackendEvent: (cb) => { window.__emitBackend = cb; return () => {}; },
        onVoiceEvent: () => () => {},
        onTtsChunk: () => () => {},
        copyText: async () => true,
        windowControl: async () => true,
      };
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html`);
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(out, '09-holographic-opening.png') });
    await page.waitForTimeout(3200);
    assert.deepEqual(errors, [], 'Renderer startup must be error-free');
    await page.screenshot({ path: path.join(out, '01-mira.png') });
    assert.equal(await page.locator('#holo-canvas').evaluate((c) => Boolean(c.getContext('webgl2'))), true);
    assert.match(await page.locator('#assembly-label').textContent(), /COMPLETE/);
    assert.equal(await page.locator('[data-tab="skills"]').textContent(), '244 ABILITIES');
    assert.equal(await page.locator('#matrix-memory-count').textContent(), '84');
    assert.equal(await page.locator('#matrix-enabled-count').textContent(), '244');
    const memoryScope = page.locator('[data-scope="memory"]');
    const scopeBefore = await memoryScope.evaluate((canvas) => canvas.toDataURL());
    await page.waitForTimeout(180);
    assert.notEqual(await memoryScope.evaluate((canvas) => canvas.toDataURL()), scopeBefore, 'Memory activity trace must animate');
    await page.locator('[data-matrix="memory"]').click();
    assert.equal(await page.locator('[data-panel="memory"]').evaluate((el) => el.classList.contains('active')), true);
    await page.locator('#drawer-close-btn').click();
    await page.locator('[data-matrix="skills"]').click();
    assert.equal(await page.locator('[data-panel="skills"]').evaluate((el) => el.classList.contains('active')), true);
    await page.locator('#drawer-close-btn').click();
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.waitForTimeout(150);
    const reducedScope = await memoryScope.evaluate((canvas) => canvas.toDataURL());
    await page.waitForTimeout(180);
    assert.equal(await memoryScope.evaluate((canvas) => canvas.toDataURL()), reducedScope, 'Reduced motion trace must remain static');
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.locator('#matrix-replay').click();
    await page.waitForTimeout(2800);
    await page.screenshot({ path: path.join(out, '10-neural-subsystems.png') });
    const hasModes = await page.locator('[data-stage="reactor"]').count();
    if (hasModes) {
      await page.locator('[data-stage="reactor"]').click();
      await page.waitForTimeout(400);
    }
    await page.screenshot({ path: path.join(out, '02-reactor.png') });
    await page.evaluate(() => window.__emitBackend({
      type: 'card_created',
      card: { id: 'visual-design', kind: 'code_result', title: 'DESIGN RESULT', status: 'done', code: 'const studio = { mode: "holographic", ready: true };', result: 'Aether studio artifact · ready for refinement', fields: [] },
    }));
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(out, '03-floating-canvas.png') });
    const workspace = page.locator('[data-workspace-id="visual-design"]');
    assert.equal(await workspace.count(), 1);
    const before = await workspace.boundingBox();
    await workspace.locator('.workspace-head').focus();
    await page.keyboard.press('ArrowLeft');
    assert.ok((await workspace.boundingBox()).x < before.x);
    await workspace.locator('.workspace-refine input').fill('Use a warmer palette');
    await workspace.locator('.workspace-refine button').click();
    assert.equal(await page.evaluate(() => window.__calls.some((c) => c.route === '/work/task' && c.body.text.includes('warmer palette') && c.body.text.includes('visual-design'))), true);
    const downloadPromise = page.waitForEvent('download');
    await workspace.getByRole('button', { name: 'Save', exact: true }).click();
    const download = await downloadPromise;
    await download.saveAs(path.join(out, 'saved-artifact.txt'));
    assert.match(fs.readFileSync(path.join(out, 'saved-artifact.txt'), 'utf8'), /holographic/);
    await workspace.getByRole('button', { name: 'Close workspace' }).click();
    await page.evaluate(() => window.__emitBackend({ type: 'card_created', card: { id: 'image-fixture', kind: 'image_result', title: 'DESIGN RESULT', imagePath: 'fixture.png', status: 'done' } }));
    const imageWorkspace = page.locator('[data-workspace-id="image-fixture"]');
    await page.waitForFunction(() => document.querySelector('[data-workspace-id="image-fixture"] img')?.naturalWidth > 0);
    await imageWorkspace.getByRole('button', { name: 'Enhance', exact: true }).click();
    await imageWorkspace.getByRole('button', { name: 'Remove BG', exact: true }).click();
    assert.equal(await page.evaluate(() => window.__calls.filter((c) => c.route === '/work/task' && c.body.text.includes('image-fixture')).length), 2);
    await imageWorkspace.getByRole('button', { name: 'Close workspace' }).click();
    if (hasModes) {
      await page.locator('[data-stage="cad"]').click();
      await page.waitForTimeout(400);
    }
    await page.screenshot({ path: path.join(out, '04-cad.png') });
    const obj = 'v 0 0 0\nv 10 0 0\nv 0 10 0\nf 1 2 3\n';
    await page.locator('#cad-file').setInputFiles({ name: 'triangle.obj', mimeType: 'text/plain', buffer: Buffer.from(obj) });
    await page.waitForFunction(() => document.getElementById('cad-detail').textContent.includes('3 edges'));
    await page.locator('#cad-interaction').focus();
    await page.keyboard.press('ArrowRight');
    await page.keyboard.press('+');
    await page.locator('#cad-file').setInputFiles({ name: 'broken.obj', mimeType: 'text/plain', buffer: Buffer.from('f 1 2 3') });
    await page.waitForFunction(() => document.getElementById('cad-detail').textContent.includes('Cannot load model'));
    await page.locator('#cad-reset').click();
    const binaryStl = Buffer.alloc(134);
    binaryStl.writeUInt32LE(1, 80); binaryStl.writeFloatLE(1, 108); binaryStl.writeFloatLE(1, 124);
    await page.locator('#cad-file').setInputFiles({ name: 'triangle.stl', mimeType: 'application/octet-stream', buffer: binaryStl });
    await page.waitForFunction(() => document.getElementById('cad-detail').textContent.includes('triangle.stl'));
    await page.locator('#open-deck-btn').click();
    await page.waitForFunction(() => document.getElementById('control-drawer').open);
    await page.screenshot({ path: path.join(out, '05-control-deck.png') });
    await page.locator('#drawer-close-btn').click();
    if (await page.locator('#zen-toggle').count()) {
      await page.locator('[data-stage="holo"]').click();
      await page.waitForTimeout(2800);
      await page.locator('#zen-toggle').click();
      assert.equal(await page.locator('#core-matrix-hud').isVisible(), false);
      assert.equal(await page.locator('#prompt-input').isVisible(), true);
      await page.screenshot({ path: path.join(out, '06-zen.png') });
      await page.reload();
      await page.waitForFunction(() => document.body.classList.contains('zen-hud'));
      await page.locator('#zen-toggle').click();
    }
    await page.evaluate(() => window.__emitBackend({ type: 'emotion', emotion: 'happy', colour: '#34d399' }));
    assert.equal(await page.locator('#emotion-label').textContent(), 'HAPPY');
    await page.evaluate(() => window.__emitBackend({ type: 'card_created', card: { id: 'email-fixture', kind: 'approval_action', actionType: 'email_send', title: 'EMAIL DRAFT', status: 'waiting_approval', fields: [{ key: 'to', label: 'To', value: 'fixture@example.invalid', editable: true }, { key: 'body', label: 'Body', value: 'Original draft', editable: true, multiline: true }] } }));
    const email = page.locator('[data-workspace-id="email-fixture"]');
    await email.getByLabel('Body', { exact: true }).fill('Edited draft');
    await page.evaluate(() => window.__emitBackend({ type: 'card_updated', card: { id: 'email-fixture', kind: 'approval_action', actionType: 'email_send', title: 'EMAIL DRAFT · SYNC', status: 'waiting_approval', fields: [{ key: 'to', label: 'To', value: 'fixture@example.invalid', editable: true }, { key: 'body', label: 'Body', value: 'Server draft', editable: true, multiline: true }] } }));
    assert.equal(await email.getByLabel('Body', { exact: true }).inputValue(), 'Edited draft');
    assert.equal(await email.count(), 1);
    await email.getByRole('button', { name: 'Approve & Send' }).click();
    assert.equal(await page.evaluate(() => window.__calls.some((c) => c.route === '/cards/approve' && c.body.cardId === 'email-fixture' && c.body.fields.body === 'Edited draft')), true);
    await page.locator('.persona-btn[data-persona="apex"]').click();
    await page.waitForTimeout(2800);
    await page.screenshot({ path: path.join(out, '07-apex.png') });
    await page.locator('.persona-btn[data-persona="core"]').click();
    await page.waitForTimeout(2800);
    await page.screenshot({ path: path.join(out, '08-core.png') });
    await page.locator('#open-deck-btn').click();
    await page.locator('[data-tab="settings"]').click();
    await page.locator('#avatar-file-input').setInputFiles({ name: 'portrait.png', mimeType: 'image/png', buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=', 'base64') });
    await page.waitForFunction(() => document.body.dataset.stageMode === 'photo');
    assert.equal(await page.locator('#avatar-stage-wrap').isVisible(), true);
    await page.locator('#holo-stage-mode').selectOption('hybrid');
    assert.equal(await page.locator('body').getAttribute('data-stage-mode'), 'hybrid');
    await page.locator('#drawer-close-btn').click();
    await page.locator('[data-stage="reactor"]').click();
    assert.equal(await page.locator('#avatar-stage-wrap').isVisible(), false);
    await page.evaluate(async () => {
      const { AetherAudioEngine } = await import('/audio-engine.js');
      const engine = new AetherAudioEngine((energy) => { window.__pcmEnergy = Math.max(window.__pcmEnergy || 0, energy); });
      const samples = new Int16Array(12000);
      for (let i = 0; i < samples.length; i++) samples[i] = Math.sin(i / 24000 * Math.PI * 2 * 440) * 20000;
      const bytes = new Uint8Array(samples.buffer);
      let binary = '';
      for (const byte of bytes) binary += String.fromCharCode(byte);
      window.__pcmEnergy = 0;
      engine.enqueuePcm24k(btoa(binary), true);
      window.__testAudio = engine;
    });
    await page.waitForFunction(() => window.__pcmEnergy > 0.01);
    await page.evaluate(() => window.__testAudio.destroy());
    await page.setViewportSize({ width: 1020, height: 680 });
    await page.waitForTimeout(350);
    const systemPanel = await page.locator('[data-matrix="system"]').boundingBox();
    assert.ok(systemPanel.y + systemPanel.height < 610, 'Subsystem stack must fit the supported small window');
    await page.screenshot({ path: path.join(out, '11-small-window.png') });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.evaluate(() => window.__emitStatus({ status: 'down' }));
    assert.equal(await page.locator('#core-matrix-hud').getAttribute('data-connected'), 'false');
    assert.equal(await page.locator('.matrix-live-caption').first().textContent(), 'OFFLINE');
    await page.waitForTimeout(100);
    const offlineScope = await memoryScope.evaluate((canvas) => canvas.toDataURL());
    await page.waitForTimeout(180);
    assert.equal(await memoryScope.evaluate((canvas) => canvas.toDataURL()), offlineScope, 'Offline activity trace must not pretend to be live');
    await page.evaluate(() => window.__emitStatus({ status: 'connected' }));
    assert.deepEqual(errors, [], 'Browser console and page errors');
    fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify({ viewport: '1440x900', errors, upgradedViewsAvailable: Boolean(hasModes), subsystemMotion: true, reducedMotion: true, offlineState: true, smallWindow: '1020x680' }, null, 2));
    const video = page.video();
    await page.close();
    if (video) await video.saveAs(path.join(out, 'holographic-hud-motion.webm'));
    console.log(`Visual checkpoint passed (1440x900; ${hasModes ? 'upgraded' : 'baseline'} views). Screenshots: ${out}`);
  } finally {
    if (browser) await browser.close();
    await new Promise((r) => server.close(r));
  }
}
main().catch((e) => { console.error(e); process.exitCode = 1; });
