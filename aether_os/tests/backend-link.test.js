'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { createSseParser, probeHealth, streamBackendEvents } = require('../electron/backend-link');

test('SSE parses split UTF-8, CRLF, comments, malformed JSON and multiline data', () => {
  const events = [];
  const parse = createSseParser((e) => events.push(e));
  const bytes = Buffer.from(': hi\r\n\r\nevent: emotion\r\ndata: {"type":"emotion",\r\ndata: "emotion":"پښتو"}\r\n\r\ndata: nope\n\ndata: {"type":"heartbeat"}\n\n');
  for (let i = 0; i < bytes.length; i += 3) parse(bytes.subarray(i, i + 3));
  assert.deepEqual(events, [{ type: 'emotion', emotion: 'پښتو' }, { type: 'heartbeat' }]);
});

test('SSE reconnects after a rejected connection and stops all retries on dispose', async () => {
  let requests = 0;
  const server = http.createServer((_req, res) => {
    requests++;
    if (requests === 1) { res.writeHead(503).end(); return; }
    res.writeHead(200, { 'content-type': 'text/event-stream' });
    res.write('event: snapshot\ndata: {"type":"snapshot","tasks":[]}\n\n');
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  let stop;
  try {
    const result = await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('SSE reconnect timed out')), 4000);
      stop = streamBackendEvents({
        baseUrl: `http://127.0.0.1:${server.address().port}`, headers: {}, onStatus: () => {},
        onEvent: (event) => { clearTimeout(timeout); resolve(event); },
      });
    });
    assert.equal(result.type, 'snapshot');
    assert.equal(requests, 2);
    stop();
    await new Promise((r) => setTimeout(r, 1000));
    assert.equal(requests, 2);
  } finally { stop?.(); server.closeAllConnections(); await new Promise((r) => server.close(r)); }
});

test('health rejects legacy and non-200 services and accepts v11 only', async () => {
  let body = { ok: true, status: 'online', version: 'v11' };
  let status = 200;
  const routes = [];
  const server = http.createServer((req, res) => { routes.push(req.url); res.writeHead(status).end(JSON.stringify(body)); });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const url = `http://127.0.0.1:${server.address().port}`;
  try {
    assert.equal((await probeHealth(url)).status, 'connected');
    body.version = 'v10';
    assert.equal((await probeHealth(url)).status, 'conflict');
    body = 'broken';
    assert.equal((await probeHealth(url)).status, 'conflict');
    status = 404;
    assert.equal((await probeHealth(url)).status, 'conflict');
    assert.ok(routes.every((r) => r === '/health'));
  } finally { await new Promise((r) => server.close(r)); }
  assert.equal((await probeHealth(url)).status, 'down');
});

test('SSE transport forwards events and disposes without reconnecting', async () => {
  const server = http.createServer((_req, res) => {
    res.writeHead(200, { 'content-type': 'text/event-stream' });
    res.write('data: {"type":"heartbeat"}\n\n');
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  let stop;
  try {
    const event = await new Promise((resolve) => {
      stop = streamBackendEvents({ baseUrl: `http://127.0.0.1:${server.address().port}`, headers: {}, onEvent: resolve, onStatus: () => {} });
    });
    assert.equal(event.type, 'heartbeat');
  } finally {
    stop?.();
    server.closeAllConnections();
    await new Promise((r) => server.close(r));
  }
});
