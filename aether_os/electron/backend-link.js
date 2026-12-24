'use strict';

const http = require('node:http');
const { StringDecoder } = require('node:string_decoder');

function createSseParser(onEvent) {
  const decoder = new StringDecoder('utf8');
  let buffer = '';
  return (chunk) => {
    buffer += Buffer.isBuffer(chunk) ? decoder.write(chunk) : chunk;
    if (buffer.length > 2 * 1024 * 1024) throw new Error('SSE frame exceeded size limit');
    let match;
    while ((match = /\r?\n\r?\n/.exec(buffer))) {
      const frame = buffer.slice(0, match.index);
      buffer = buffer.slice(match.index + match[0].length);
      const lines = frame.split(/\r?\n/);
      const data = lines.filter((line) => line.startsWith('data:')).map((line) => line.slice(5).trimStart()).join('\n');
      if (!data) continue;
      try {
        const event = JSON.parse(data);
        if (event && typeof event === 'object') onEvent(event);
      } catch (_) {}
    }
  };
}

function probeHealth(baseUrl) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (result) => { if (!settled) { settled = true; resolve(result); } };
    const req = http.get(`${baseUrl}/health`, { timeout: 3500, agent: false }, (res) => {
      let data = '';
      res.setEncoding('utf8');
      res.on('data', (chunk) => {
        data += chunk;
        if (data.length > 65536) { finish({ status: 'conflict', error: 'Unexpected service on port 8765' }); req.destroy(); }
      });
      res.on('end', () => {
        let health;
        try { health = JSON.parse(data); } catch (_) {}
        const valid = res.statusCode === 200 && health?.ok === true && health.status === 'online' && health.version === 'v11';
        finish(valid ? { status: 'connected' } : { status: 'conflict', error: `Port 8765 is occupied by an incompatible backend (${health?.version || `HTTP ${res.statusCode}`}). Stop the old service, then retry.` });
      });
      res.on('error', () => finish({ status: 'conflict', error: 'Health response interrupted; port is occupied.' }));
    });
    req.on('timeout', () => { finish({ status: 'conflict', error: 'Port 8765 is not responding to /health. Check the existing process before retrying.' }); req.destroy(); });
    req.on('error', (err) => finish({ status: err.code === 'ECONNREFUSED' ? 'down' : 'conflict', error: err.code || err.message }));
  });
}

function streamBackendEvents({ baseUrl, headers, onEvent, onStatus }) {
  let stopped = false;
  let request = null;
  let timer = null;
  let retries = 0;
  function connect() {
    if (stopped) return;
    let ended = false;
    const retry = () => {
      if (ended || stopped) return;
      ended = true;
      request?.destroy();
      onStatus({ type: 'stream_status', connected: false });
      timer = setTimeout(connect, Math.min(15000, 750 * 2 ** Math.min(retries++, 5)));
      timer.unref?.();
    };
    request = http.get(`${baseUrl}/events`, { headers: { ...headers, accept: 'text/event-stream' } }, (res) => {
      if (res.statusCode !== 200 || !String(res.headers['content-type']).includes('text/event-stream')) { res.resume(); retry(); return; }
      retries = 0;
      onStatus({ type: 'stream_status', connected: true });
      const parse = createSseParser(onEvent);
      res.on('data', (chunk) => { try { parse(chunk); } catch (_) { retry(); } });
      res.on('end', retry);
      res.on('error', retry);
      res.on('close', retry);
    });
    request.setTimeout(25000, retry);
    request.on('error', retry);
  }
  connect();
  return () => { stopped = true; clearTimeout(timer); request?.destroy(); };
}

module.exports = { createSseParser, probeHealth, streamBackendEvents };
