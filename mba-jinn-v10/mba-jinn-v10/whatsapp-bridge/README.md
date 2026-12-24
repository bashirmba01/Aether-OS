# MBA JINN WhatsApp Bridge

A small Node.js service that links one WhatsApp account to the MBA JINN Python
assistant via a local HTTP API. It uses **whatsapp-web.js** (WhatsApp Web
automation — unofficial, the same style as the original MBA JINN app).

## Pairing (one-time)

1. Install Node.js 18 or newer (check: `node --version`).
2. Install dependencies:
   ```
   cd whatsapp-bridge
   npm install
   ```
3. Start the bridge:
   ```
   node bridge.js
   ```
4. A QR code prints in the terminal **and** is saved as `qr.png` in this folder
   (handy when pairing over SSH).
5. On your phone: **WhatsApp → Settings → Linked devices → Link a device**,
   then scan the QR code.
6. The bridge logs `WhatsApp bridge ready`. The session is saved in
   `.wwebjs_auth/`, so pairing is one-time — after a restart no QR is needed.
7. Keep the phone online while the bridge is running.

**Roman Urdu:** Pehle `npm install`, phir `node bridge.js` chalayein. Terminal
mein QR code aayega (aur `qr.png` file bhi ban jayegi). Phone par WhatsApp
kholain → Settings → Linked devices → Link a device → QR scan kar lein. Bas
ek dafa pairing karni hai; aglay runs par QR nahi aayega. Phone ka internet
on rakhain jab tak bridge chal raha ho.

## Environment variables

| Variable    | Default                                        | Purpose                          |
|-------------|------------------------------------------------|----------------------------------|
| `PORT`      | `8762`                                         | HTTP API port (binds 127.0.0.1)  |
| `WEBHOOK_URL` | `http://127.0.0.1:8763/whatsapp/incoming`   | Where incoming messages are POSTed |

## API reference

All endpoints bind to `127.0.0.1` only (local machine).

### `GET /status`

Returns connection state:

```json
{ "connected": true, "wid": "923001234567", "message": "Logged in as ..." }
```

### `POST /send`

Send a message. `to` may be a bare number (`923001234567`) or a full JID
(`923001234567@c.us`); bare numbers are normalized automatically.

Request:

```json
{ "to": "923001234567", "message": "Hello from MBA JINN" }
```

Response (success):

```json
{ "ok": true, "id": "true_923001234567@c.us_..." }
```

Errors: `400` when `to` or `message` is missing; `500` when the WhatsApp
client is not connected or sending failed (`{ "ok": false, "error": "..." }`).

### Incoming messages (webhook)

Every incoming message (except your own and status updates) is POSTed as JSON
to `WEBHOOK_URL`:

```json
{ "from": "923001234567@c.us", "body": "hello", "timestamp": 1758979200 }
```

## Honest notes

- This is **unofficial WhatsApp Web automation**, not the official WhatsApp
  Business API. If the number is used for spam or abuse, WhatsApp can flag or
  ban it. Use a normal, conversational pace; avoid bulk messaging.
- The linked device needs the phone to stay online (WhatsApp Web requirement).
- `qr.png` and `.wwebjs_auth/` are session secrets — never share them.

## Troubleshooting

- **QR expired:** codes expire after ~60 seconds; just restart `node bridge.js`
  to get a fresh one.
- **Session lost / keeps asking for QR:** stop the bridge, delete the
  `.wwebjs_auth/` folder, and re-pair from scratch.
- **Phone shows linked but bridge not ready:** keep the phone online and
  restart the bridge; check for `WhatsApp bridge ready` in the logs.
- **`EADDRINUSE`:** another copy of the bridge is running, or the port is
  taken — set `PORT=8770` (or another free port) and update the Python client
  accordingly (`whatsapp.bridge_url` in config or the env you wire it from).
