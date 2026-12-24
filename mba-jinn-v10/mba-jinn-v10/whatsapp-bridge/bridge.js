// MBA JINN — WhatsApp bridge (c) 2026 Bashir — MIT License.
// A small Node.js service that links one WhatsApp account (via whatsapp-web.js)
// to the MBA JINN Python assistant through a local HTTP API.
//
// Env vars:
//   PORT        HTTP port to bind (default 8762) — binds to 127.0.0.1 only.
//   WEBHOOK_URL Where incoming WhatsApp messages are POSTed
//               (default http://127.0.0.1:8763/whatsapp/incoming)
//
// Setup:  cd whatsapp-bridge && npm install && node bridge.js
// Then scan the QR code shown in the terminal with
// WhatsApp -> Settings -> Linked devices -> Link a device.
// The session persists in .wwebjs_auth/ so pairing is one-time.

const fs = require("fs");
const path = require("path");
const express = require("express");
const qrcodeTerminal = require("qrcode-terminal");
const QRCode = require("qrcode");
const { Client, LocalAuth } = require("whatsapp-web.js");

const PORT = parseInt(process.env.PORT || "8762", 10);
const WEBHOOK_URL =
  process.env.WEBHOOK_URL || "http://127.0.0.1:8765/whatsapp/incoming";

function resolveVoiceToken() {
  if (process.env.STONIC_VOICE_TOKEN) return process.env.STONIC_VOICE_TOKEN.trim();
  try {
    const tf = path.join(process.env.APPDATA || "", "MBACopilotPro", "session_token.txt");
    if (fs.existsSync(tf)) return fs.readFileSync(tf, "utf8").trim();
  } catch (_) {}
  return "";
}

function findChromeExe() {
  for (const p of [
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  ]) {
    if (fs.existsSync(p)) return p;
  }
  return undefined;
}

// ---------------------------------------------------------------------------
// WhatsApp client (LocalAuth keeps the session on disk: .wwebjs_auth/)
// ---------------------------------------------------------------------------
const chromeExe = findChromeExe();
const client = new Client({
  authStrategy: new LocalAuth(),
  puppeteer: {
    headless: true,
    ...(chromeExe ? { executablePath: chromeExe } : {}),
    args: ["--no-sandbox", "--disable-setuid-sandbox"],
  },
});

let connected = false;
let wid = null;

client.on("qr", async (qr) => {
  // 1) printable QR for the terminal
  qrcodeTerminal.generate(qr, { small: true });
  // 2) qr.png for users pairing from a remote/SSH session
  try {
    await QRCode.toFile("qr.png", qr, { width: 512 });
    console.log("QR also saved to qr.png — open it and scan with WhatsApp.");
  } catch (err) {
    console.error("Could not save qr.png:", err.message);
  }
  console.log("\n=== PAIRING ===");
  console.log("On your phone: WhatsApp -> Settings -> Linked devices");
  console.log("              -> Link a device -> scan the QR above.");
  console.log("Session persists on disk, so this is a one-time step.");
  console.log("Keep the phone online while the bridge is running.\n");
});

client.on("authenticated", () => {
  console.log("WhatsApp authentication OK (session saved).");
});

client.on("ready", () => {
  connected = true;
  wid = client.info ? client.info.wid.user : null;
  console.log("WhatsApp bridge ready. Logged in as", wid);
});

client.on("auth_failure", (msg) => {
  console.error("WhatsApp auth failure:", msg);
  console.error(
    "If pairing is broken, stop the bridge, delete .wwebjs_auth/, and re-pair."
  );
});

client.on("disconnected", (reason) => {
  connected = false;
  wid = null;
  console.error("WhatsApp disconnected:", reason);
});

client.initialize();

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function normalizeTo(to) {
  // whatsapp-web.js needs "<digits>@c.us"; accept bare numbers or full JIDs.
  let s = String(to || "").trim();
  if (!s) return "";
  if (!s.includes("@")) {
    s = s.replace(/\D/g, "");
    if (s) s = s + "@c.us";
  }
  return s;
}

// ---------------------------------------------------------------------------
// Incoming WhatsApp message -> POST to the Python receiver webhook
// ---------------------------------------------------------------------------
const incomingQueue = [];

client.on("message", async (msg) => {
  try {
    if (msg.fromMe) return;
    if (msg.from === "status@broadcast") return;

    const payload = {
      from: msg.from,
      chatId: msg.from,
      body: msg.body || "",
      timestamp: msg.timestamp || Math.floor(Date.now() / 1000),
    };
    console.log(
      `Incoming from ${msg.from}: ${(msg.body || "").slice(0, 60)}`
    );

    const tok = resolveVoiceToken();
    let forwarded = false;
    try {
      const res = await fetch(WEBHOOK_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(tok ? { "x-mba-voice-token": tok, "x-stonic-voice-token": tok } : {}),
        },
        body: JSON.stringify(payload),
      });
      forwarded = res.ok;
      if (!res.ok) {
        console.error(
          `Webhook ${WEBHOOK_URL} returned ${res.status} for message from ${msg.from}`
        );
      }
    } catch (_) {}
    if (!forwarded) {
      incomingQueue.push(payload);
      if (incomingQueue.length > 100) incomingQueue.shift();
    }
  } catch (err) {
    // Never crash on webhook failures.
    console.error("Failed to forward incoming message to webhook:", err.message);
  }
});

// ---------------------------------------------------------------------------
// Local HTTP API (127.0.0.1 only)
// ---------------------------------------------------------------------------
const app = express();
app.use(express.json());

// GET /messages -> drain queued messages when webhook was unavailable
app.get("/messages", (req, res) => {
  const drained = incomingQueue.splice(0, incomingQueue.length);
  res.json(drained);
});

// GET /status -> { connected, wid, message }
app.get("/status", (req, res) => {
  res.json({
    connected,
    wid,
    message: connected
      ? `Logged in as ${wid}`
      : "Not connected. Start bridge pairing (node bridge.js) and scan the QR.",
  });
});

// POST /send { to, message } -> { ok: true, id } | 400 | 500
app.post("/send", async (req, res) => {
  const { to, message } = req.body || {};
  const chatId = normalizeTo(to);
  if (!chatId || !message) {
    return res
      .status(400)
      .json({ ok: false, error: 'Both "to" and "message" are required.' });
  }
  if (!connected) {
    return res
      .status(500)
      .json({ ok: false, error: "WhatsApp client not connected." });
  }
  try {
    const sent = await client.sendMessage(chatId, message);
    res.json({ ok: true, id: sent && sent.id ? sent.id._serialized : null });
  } catch (err) {
    console.error("sendMessage failed:", err.message);
    res.status(500).json({ ok: false, error: err.message });
  }
});

app.listen(PORT, "127.0.0.1", () => {
  console.log(`WhatsApp bridge API listening on http://127.0.0.1:${PORT}`);
});
