# MBA Jinn / Aether OS — Mobile Companion PWA
# Serves responsive holographic mobile UI on /remote and /mobile

REMOTE_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover">
  <meta name="theme-color" content="#040812">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="apple-mobile-web-app-title" content="MIRA AI">
  <link rel="icon" href="/remote/icon.svg" type="image/svg+xml">
  <link id="pwaManifestLink" rel="manifest" href="/manifest.json">
  <title>MIRA — Aether OS Mobile</title>
  <style>
    :root {
      --bg: #040812;
      --card-bg: rgba(11, 20, 36, 0.82);
      --card-border: rgba(0, 242, 254, 0.16);
      --accent: #00f2fe;
      --emerald: #10b981;
      --amber: #f59e0b;
      --rose: #f43f5e;
      --text: #eef6ff;
      --muted: #8aa0bd;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: radial-gradient(circle at 50% -10%, rgba(0, 242, 254, 0.14), transparent 55%), var(--bg);
      color: var(--text);
      min-height: 100vh;
      overflow-x: hidden;
    }
    .wrap { max-width: 560px; margin: 0 auto; padding: 12px 13px 96px; display: flex; flex-direction: column; gap: 12px; }
    header { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .brand { display: flex; align-items: center; gap: 9px; }
    .logo-dot {
      width: 34px; height: 34px; border-radius: 10px;
      background: radial-gradient(circle at 35% 30%, #e0fcff, #00f2fe 58%, #0284c7);
      box-shadow: 0 0 18px rgba(0, 242, 254, 0.45);
      display: grid; place-items: center; color: #03131d; font-weight: 900; font-size: 13px;
    }
    .brand-title { font-size: 15px; font-weight: 800; letter-spacing: 0.02em; }
    .brand-sub { font-size: 11px; color: var(--muted); }
    .pill {
      display: inline-flex; align-items: center; gap: 6px; font-size: 11px; font-weight: 700;
      padding: 5px 10px; border-radius: 999px;
      border: 1px solid rgba(16, 185, 129, 0.35); background: rgba(16, 185, 129, 0.12); color: #6ee7b7;
      cursor: pointer;
    }
    .pill.offline { border-color: rgba(244, 63, 94, 0.45); background: rgba(244, 63, 94, 0.14); color: #fda4af; }
    .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--emerald); box-shadow: 0 0 8px var(--emerald); animation: pulse 2s infinite; }
    .pill.offline .dot { background: var(--rose); box-shadow: 0 0 8px var(--rose); }
    @keyframes pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.45; transform: scale(0.85); } }

    .banner {
      display: none; padding: 10px 12px; border-radius: 14px; font-size: 12px; line-height: 1.45;
      border: 1px solid rgba(245, 158, 11, 0.4); background: rgba(245, 158, 11, 0.12); color: #fde68a;
      justify-content: space-between; align-items: center; gap: 10px;
    }
    .banner.show { display: flex; }
    .install-banner {
      display: none; padding: 10px 12px; border-radius: 14px;
      border: 1px solid rgba(0, 242, 254, 0.35); background: rgba(0, 242, 254, 0.10);
      font-size: 12px; justify-content: space-between; align-items: center; gap: 10px;
    }
    .install-banner.show { display: flex; }

    /* Top Nav Tabs */
    .nav-tabs {
      display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px;
      background: rgba(8, 15, 29, 0.86); padding: 5px; border-radius: 14px;
      border: 1px solid rgba(0, 242, 254, 0.14);
    }
    .ntab {
      border: none; background: transparent; color: var(--muted); font-size: 12px; font-weight: 700;
      padding: 9px 6px; border-radius: 10px; cursor: pointer;
    }
    .ntab.active { background: rgba(0, 242, 254, 0.16); color: var(--accent); box-shadow: inset 0 0 0 1px rgba(0, 242, 254, 0.35); }
    .tab-pane { display: none; flex-direction: column; gap: 12px; }
    .tab-pane.active { display: flex; }

    .card {
      background: var(--card-bg); border: 1px solid var(--card-border); border-radius: 20px; padding: 14px;
      backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
    }
    .card-hd {
      display: flex; justify-content: space-between; align-items: center;
      font-size: 11px; font-weight: 700; letter-spacing: 0.10em;
      text-transform: uppercase; color: var(--muted); margin-bottom: 10px;
    }

    /* Hologram Stage */
    .holo-stage {
      display: flex; flex-direction: column; align-items: center; gap: 10px; padding: 12px 10px;
      background: radial-gradient(circle at 50% 45%, rgba(0, 242, 254, 0.12), rgba(4, 8, 18, 0.65) 74%);
    }
    .holo-top { width: 100%; display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; }
    .persona-tabs { display: flex; gap: 5px; }
    .ptab {
      background: rgba(255, 255, 255, 0.05); border: 1px solid rgba(255, 255, 255, 0.1);
      color: var(--muted); padding: 4px 9px; border-radius: 999px; font-size: 11px; font-weight: 700; cursor: pointer;
    }
    .ptab.active { background: rgba(0, 242, 254, 0.16); border-color: rgba(0, 242, 254, 0.55); color: var(--accent); }
    #holoOrb { width: 150px; height: 150px; display: block; }
    .holo-state-lbl { font-size: 12px; font-weight: 700; color: var(--accent); letter-spacing: 0.06em; text-transform: uppercase; text-align: center; }

    .btn {
      border: 1px solid rgba(255, 255, 255, 0.14); background: rgba(255, 255, 255, 0.06);
      color: var(--text); border-radius: 12px; padding: 9px 11px; font-size: 12.5px; font-weight: 600;
      cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    }
    .btn:active { transform: scale(0.97); }
    .btn-primary { background: linear-gradient(135deg, #00f2fe 0%, #0284c7 100%); border: none; color: #03121b; font-weight: 800; }
    .btn-call {
      flex: 1; height: 46px; font-size: 13.5px; font-weight: 800;
      background: linear-gradient(135deg, rgba(16, 185, 129, 0.28), rgba(5, 150, 105, 0.45));
      border: 1px solid rgba(16, 185, 129, 0.65); color: #a7f3d0;
    }
    .btn-call.in-call {
      background: linear-gradient(135deg, rgba(244, 63, 94, 0.38), rgba(225, 29, 72, 0.65));
      border-color: #fb7185; color: #ffe4e6; box-shadow: 0 0 22px rgba(244, 63, 94, 0.45);
    }
    .btn-talk {
      flex: 1; height: 46px; font-size: 13.5px; font-weight: 700;
      background: linear-gradient(135deg, rgba(0, 242, 254, 0.2), rgba(14, 165, 233, 0.28));
      border: 1px solid rgba(0, 242, 254, 0.55); color: #e0fcff;
    }
    .btn-talk.recording {
      background: linear-gradient(135deg, rgba(244, 63, 94, 0.35), rgba(225, 29, 72, 0.55));
      border-color: #fb7185; animation: pulse 1s infinite;
    }
    .btn-sm { padding: 5px 9px; font-size: 11px; border-radius: 999px; }
    .btn-active { background: rgba(16, 185, 129, 0.22); border-color: rgba(16, 185, 129, 0.6); color: #6ee7b7; }

    .voice-controls { display: flex; gap: 8px; width: 100%; }
    .cam-wrap {
      position: relative; width: 100%; border-radius: 14px; overflow: hidden;
      background: #02050c; border: 1px solid rgba(0, 242, 254, 0.16); display: none; margin-bottom: 10px;
    }
    .cam-wrap.show { display: block; }
    #camVideo { width: 100%; max-height: 220px; object-fit: cover; display: block; }
    .cam-overlay-badge {
      position: absolute; top: 8px; left: 8px; background: rgba(4, 8, 18, 0.8); color: #6ee7b7;
      border: 1px solid rgba(16, 185, 129, 0.45); padding: 3px 8px; border-radius: 999px; font-size: 11px; font-weight: 700;
    }
    .cam-row { display: flex; gap: 7px; flex-wrap: wrap; }

    textarea, input[type="text"], input[type="email"] {
      width: 100%; background: rgba(4, 8, 18, 0.85); border: 1px solid rgba(255, 255, 255, 0.12);
      border-radius: 12px; padding: 10px 12px; color: #fff; font-size: 14px; outline: none;
    }
    textarea { min-height: 70px; resize: vertical; }
    textarea:focus, input:focus { border-color: rgba(0, 242, 254, 0.6); }
    .send-row { display: flex; gap: 8px; margin-top: 8px; }
    .chat-box {
      margin-top: 10px; padding: 12px; border-radius: 14px;
      background: rgba(0, 0, 0, 0.36); border: 1px solid rgba(255, 255, 255, 0.06);
      font-size: 13px; line-height: 1.55; max-height: 250px; overflow-y: auto; white-space: pre-wrap; display: none;
    }
    .chat-box.show { display: block; }

    .grid-2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
    .qbtn {
      background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(255, 255, 255, 0.08);
      border-radius: 14px; padding: 10px; color: var(--text); text-align: left;
      display: flex; align-items: center; gap: 8px; cursor: pointer;
    }
    .qico { width: 30px; height: 30px; border-radius: 8px; background: rgba(0, 242, 254, 0.08); display: grid; place-items: center; font-size: 15px; flex-shrink: 0; }
    .qlbl { font-size: 12px; font-weight: 700; }
    .qsub { font-size: 10px; color: var(--muted); }

    .slider-row { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; font-size: 12px; }
    .slider-row input[type="range"] { flex: 1; accent-color: var(--accent); }
    .pc-img { width: 100%; border-radius: 12px; border: 1px solid rgba(0, 242, 254, 0.28); margin-top: 8px; display: none; }
    .pc-img.show { display: block; }

    .cards-list { display: flex; flex-direction: column; gap: 10px; }
    .acard { background: rgba(4, 10, 22, 0.85); border: 1px solid rgba(245, 158, 11, 0.38); border-radius: 14px; padding: 11px; }
    .acard.sent { border-color: rgba(16, 185, 129, 0.4); }
    .acard-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .acard-title { font-size: 13px; font-weight: 700; }
    .acard-badge { font-size: 10px; padding: 2px 8px; border-radius: 999px; background: rgba(245, 158, 11, 0.18); color: #fcd34d; font-weight: 700; }
    .acard.sent .acard-badge { background: rgba(16, 185, 129, 0.18); color: #6ee7b7; }
    .acard-field { margin-bottom: 6px; }
    .acard-field label { display: block; font-size: 10px; color: var(--muted); text-transform: uppercase; margin-bottom: 2px; }
    .acard-actions { display: flex; gap: 8px; margin-top: 8px; }

    .stats-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
    .sbox { background: rgba(0, 0, 0, 0.25); border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 12px; padding: 8px; text-align: center; }
    .sval { font-size: 13px; font-weight: 700; color: var(--accent); }
    .slbl { font-size: 10px; color: var(--muted); text-transform: uppercase; margin-top: 2px; }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div class="brand">
        <div class="logo-dot">M</div>
        <div>
          <div class="brand-title">MIRA · Aether OS</div>
          <div class="brand-sub" id="connSub">Mobile Companion PWA</div>
        </div>
      </div>
      <button type="button" class="pill" id="connPill" onclick="checkConnectionHealth(true)">
        <span class="dot"></span>
        <span id="hostStatus">Connecting...</span>
      </button>
    </header>

    <div id="httpWarnBanner" class="banner">
      <span>LAN HTTP mode: live mic/camera need HTTPS (run Aether OS Phone Bridge or Tailscale). Photo Upload &amp; text commands still work!</span>
    </div>

    <div id="offlineBanner" class="banner">
      <span id="offlineMsg">PC Agent offline ya link expire ho gaya. Aether OS open karein aur retry dabayein.</span>
      <button type="button" class="btn btn-sm btn-primary" onclick="trySwitchEndpoint()">Switch / Retry</button>
    </div>

    <div id="installBanner" class="install-banner">
      <span>Install <b>MIRA AI</b> on your Phone Home Screen</span>
      <button type="button" class="btn btn-primary btn-sm" id="installPwaBtn">Install App</button>
    </div>

    <nav class="nav-tabs">
      <button type="button" class="ntab active" data-tab="voice" onclick="switchTab('voice', this)">🎙️ Call &amp; Cam</button>
      <button type="button" class="ntab" data-tab="pc" onclick="switchTab('pc', this)">🖥️ PC &amp; Tasks</button>
      <button type="button" class="ntab" data-tab="comms" onclick="switchTab('comms', this)">💬 Comms &amp; Cards</button>
    </nav>

    <!-- TAB 1: CALL & CAMERA -->
    <section class="tab-pane active" id="pane-voice">
      <div class="card holo-stage">
        <div class="holo-top">
          <div class="persona-tabs">
            <button type="button" class="ptab active" data-p="mira" onclick="setPersona('mira')">MIRA</button>
            <button type="button" class="ptab" data-p="apex" onclick="setPersona('apex')">APEX</button>
            <button type="button" class="ptab" data-p="core" onclick="setPersona('core')">CORE 0</button>
          </div>
          <button type="button" id="voiceToggleBtn" class="btn btn-sm btn-active" onclick="toggleRemoteVoice()">🔊 Voice: ON</button>
        </div>

        <canvas id="holoOrb" width="300" height="300"></canvas>
        <div class="holo-state-lbl" id="orbStateLbl">MIRA ONLINE · READY</div>

        <div class="voice-controls">
          <button type="button" id="callBtn" class="btn btn-call" onclick="toggleVoiceCall()">📞 Start Voice Call</button>
          <button type="button" id="talkBtn" class="btn btn-talk" onclick="toggleSingleVoiceCapture()">🎙️ Tap to Talk</button>
        </div>
      </div>

      <!-- Command / Chat Console -->
      <div class="card">
        <div class="card-hd">
          <span>Direct Chat &amp; Command</span>
          <span id="emotionBadge" style="color:#34d399;">calm</span>
        </div>
        <textarea id="promptInput" placeholder="Bolein ya likhein (e.g. 'jahmedlid4@gmail.com ko email bhejo...', 'WhatsApp par Bashir ko salam bhejo', 'PC mein VS Code kholo')..."></textarea>
        <div class="send-row">
          <button type="button" class="btn btn-primary" style="flex:1; height:42px;" id="sendBtn" onclick="sendCommand(false)">Execute Now ➔</button>
          <button type="button" class="btn" onclick="attachCameraHint()" title="Send with Live Camera">📷+Send</button>
        </div>
        <div class="chat-box" id="outputBox"></div>
      </div>

      <!-- Phone Camera Vision -->
      <div class="card">
        <div class="card-hd">
          <span>Phone Camera Vision</span>
          <span id="camStatusTxt" style="color: var(--accent);">Standby</span>
        </div>
        <div class="cam-wrap" id="camWrap">
          <video id="camVideo" autoplay playsinline muted></video>
          <div class="cam-overlay-badge" id="camOverlay">CAMERA READY</div>
        </div>
        <canvas id="camCanvas" style="display:none;"></canvas>
        <input type="file" id="camFileInput" accept="image/*" capture="environment" style="display:none;" onchange="handlePhotoFile(this)">
        <div class="cam-row">
          <button type="button" class="btn" id="camStartBtn" onclick="toggleCamera()">📷 Start Camera</button>
          <button type="button" class="btn" id="camFlipBtn" onclick="flipCamera()" style="display:none;">🔄 Flip</button>
          <button type="button" class="btn btn-primary" onclick="snapAndAskCamera()">👁️ Look &amp; Tell</button>
          <button type="button" class="btn" id="camWatchBtn" onclick="toggleLiveWatch()">🔴 Watch: OFF</button>
          <button type="button" class="btn" onclick="document.getElementById('camFileInput').click()">📸 Photo</button>
        </div>
      </div>
    </section>

    <!-- TAB 2: PC & TASKS CONTROL -->
    <section class="tab-pane" id="pane-pc">
      <div class="card">
        <div class="card-hd"><span>Autonomous Agent Task (Full PC / Browser)</span></div>
        <textarea id="taskInput" placeholder="Complex multi-step PC task dein (e.g. 'Desktop par Report folder banao', 'Chrome par Gmail khol kar reply dekho')..."></textarea>
        <div class="send-row">
          <button type="button" class="btn btn-primary" style="flex:1; height:42px;" id="runTaskBtn" onclick="runWorkTask()">⚡ Run Autonomous Task</button>
        </div>
        <div class="chat-box" id="pcTaskOut"></div>
      </div>

      <div class="card">
        <div class="card-hd">
          <span>Live PC Screen &amp; Windows</span>
          <button type="button" class="btn btn-sm" id="pcLiveBtn" onclick="togglePcAutoRefresh()">🔄 Auto: OFF</button>
        </div>
        <div class="cam-row">
          <button type="button" class="btn btn-primary" style="flex:1;" onclick="capturePcScreen()">🖥️ Capture PC Screen</button>
          <button type="button" class="btn" onclick="sysCtrl({action:'list_windows'})">🪟 Open Windows</button>
        </div>
        <img id="pcScreenImg" class="pc-img" alt="PC Live Desktop">
        <div id="pcWinMeta" style="font-size:11px; color:var(--muted); margin-top:6px;"></div>
      </div>

      <div class="card">
        <div class="card-hd"><span>PC Hardware, Media &amp; App Launcher</span></div>
        <div class="slider-row">
          <span style="width:70px;">🔊 Volume</span>
          <input type="range" id="volRange" min="0" max="100" value="60" onchange="sysCtrl({action:'set_volume', level:Number(this.value)})">
          <button type="button" class="btn btn-sm" onclick="sysCtrl({action:'mute'})">Mute</button>
        </div>
        <div class="slider-row">
          <span style="width:70px;">☀️ Bright</span>
          <input type="range" id="brightRange" min="10" max="100" value="70" onchange="sysCtrl({action:'set_brightness', level:Number(this.value)})">
        </div>
        <div class="cam-row" style="margin-bottom:10px;">
          <button type="button" class="btn" style="flex:1;" onclick="sysCtrl({action:'media_control', subaction:'prev'})">⏮</button>
          <button type="button" class="btn" style="flex:1;" onclick="sysCtrl({action:'media_control', subaction:'play_pause'})">⏯</button>
          <button type="button" class="btn" style="flex:1;" onclick="sysCtrl({action:'media_control', subaction:'next'})">⏭</button>
        </div>
        <div class="send-row">
          <input type="text" id="launchAppInput" placeholder="App name (chrome, whatsapp, notepad)...">
          <button type="button" class="btn btn-primary" onclick="launchPcApp()">Launch</button>
        </div>
        <div class="cam-row" style="margin-top:8px;">
          <button type="button" class="btn" style="flex:1;" onclick="sysCtrl({action:'pc_power', power_action:'lock', confirmed:true})">🔒 Lock PC</button>
          <button type="button" class="btn" style="flex:1;" onclick="sysCtrl({action:'pc_power', power_action:'sleep'})">🌙 Sleep (Card)</button>
        </div>
      </div>

      <div class="card">
        <div class="card-hd"><span>Workstation Telemetry</span></div>
        <div class="stats-row">
          <div class="sbox"><div class="sval" id="statBrain">Local</div><div class="slbl">AI Brain</div></div>
          <div class="sbox"><div class="sval" id="statSkills">24</div><div class="slbl">Skills</div></div>
          <div class="sbox"><div class="sval" id="statCam">Ready</div><div class="slbl">Status</div></div>
        </div>
      </div>
    </section>

    <!-- TAB 3: COMMS & APPROVAL CARDS -->
    <section class="tab-pane" id="pane-comms">
      <div class="card">
        <div class="card-hd"><span>Quick WhatsApp Message / Call</span></div>
        <input type="text" id="waToInput" placeholder="Contact name or number (e.g. Bashir or 0300...)" style="margin-bottom:8px;">
        <textarea id="waMsgInput" placeholder="WhatsApp message ya call topic..."></textarea>
        <div class="send-row">
          <button type="button" class="btn btn-primary" style="flex:1;" onclick="mobileSendWhatsApp()">Send WhatsApp</button>
          <button type="button" class="btn" onclick="mobileCallWhatsApp(false)">📞 Voice</button>
          <button type="button" class="btn" onclick="mobileCallWhatsApp(true)">📹 Video</button>
        </div>
      </div>

      <div class="card">
        <div class="card-hd"><span>Quick Gmail Send</span></div>
        <input type="email" id="gmToInput" placeholder="Recipient email (e.g. jahmedlid4@gmail.com)" style="margin-bottom:8px;">
        <input type="text" id="gmSubjInput" placeholder="Subject" style="margin-bottom:8px;">
        <textarea id="gmBodyInput" placeholder="Message body..."></textarea>
        <div class="send-row">
          <button type="button" class="btn btn-primary" style="flex:1;" onclick="mobileSendEmail(true)">✉️ Send Immediately</button>
          <button type="button" class="btn" onclick="mobileSendEmail(false)">Draft Card</button>
        </div>
      </div>

      <div class="card">
        <div class="card-hd">
          <span>Action &amp; Approval Cards</span>
          <button type="button" class="btn btn-sm" onclick="refreshCards()">↻ Refresh</button>
        </div>
        <div class="cards-list" id="cardsList"><div style="font-size:12px;color:var(--muted);">No pending cards.</div></div>
      </div>

      <div class="card">
        <div class="card-hd"><span>Quick Settings</span></div>
        <button type="button" class="btn" style="width:100%;" onclick="openSettingsPage()">🔑 API Keys &amp; ERP Settings ↗</button>
      </div>
    </section>
  </div>

  <script>
    const INITIAL_TOKEN = "{{SESSION_TOKEN}}";
    const URL_TOKEN = new URLSearchParams(location.search).get('token') || '';
    const ACTIVE_INIT_TOKEN = (INITIAL_TOKEN && INITIAL_TOKEN.indexOf('{{') === -1) ? INITIAL_TOKEN : URL_TOKEN;
    if (ACTIVE_INIT_TOKEN) {
      try { localStorage.setItem('mba_remote_token', ACTIVE_INIT_TOKEN); } catch (_) {}
    }

    function getSessionToken() {
      let tok = ACTIVE_INIT_TOKEN || localStorage.getItem('mba_remote_token') || localStorage.getItem('stonic_token') || '';
      if (!tok) {
        tok = (window.prompt('Enter Aether OS session token (shown in Aether OS -> Phone Link):') || '').trim();
        if (tok) {
          try { localStorage.setItem('mba_remote_token', tok); } catch (_) {}
        }
      }
      return tok;
    }

    function authHeaders(extra = {}) {
      const tok = getSessionToken();
      return {
        ...extra,
        ...(tok ? { 'x-mba-voice-token': tok, 'x-stonic-voice-token': tok } : {}),
      };
    }

    let pcOnline = false;
    function setConnState(online, msg) {
      pcOnline = Boolean(online);
      const pill = document.getElementById('connPill');
      const st = document.getElementById('hostStatus');
      const offB = document.getElementById('offlineBanner');
      if (pill) pill.classList.toggle('offline', !online);
      if (st) st.innerText = msg || (online ? 'Connected' : 'Reconnecting...');
      if (offB) offB.classList.toggle('show', !online);
    }

    async function safeFetchJson(url, opts = {}) {
      try {
        const res = await fetch(url, opts);
        const ct = String(res.headers.get('content-type') || '').toLowerCase();
        const raw = await res.text();
        const trimmed = raw.trim();
        if (!trimmed || trimmed.startsWith('<') || ct.includes('text/html')) {
          setConnState(false, 'PC Offline');
          return {
            ok: false,
            connectionError: true,
            status: res.status,
            error: `PC Engine offline or tunnel reconnecting (HTTP ${res.status}). Keep Aether OS open on PC.`,
          };
        }
        const data = JSON.parse(trimmed);
        if (res.status >= 400 && data && data.ok === undefined && !data.error) {
          data.ok = false;
        }
        setConnState(true, 'Connected');
        return data;
      } catch (err) {
        setConnState(false, 'Offline');
        return { ok: false, connectionError: true, error: err?.message || 'Network unreachable' };
      }
    }

    async function checkConnectionHealth(manual = false) {
      const d = await safeFetchJson('/status', { headers: authHeaders() });
      if (d && d.status === 'online') {
        if (d.provider) document.getElementById('statBrain').innerText = d.provider;
        if (d.skills_count !== undefined) document.getElementById('statSkills').innerText = d.skills_count;
        const info = await safeFetchJson('/remote/info', { headers: authHeaders() });
        if (info && info.ok) {
          try {
            if (info.lan_url) localStorage.setItem('mba_lan_url', info.lan_url);
            if (info.public_url) localStorage.setItem('mba_public_url', info.public_url);
          } catch (_) {}
        }
        return true;
      }
      if (manual) {
        const om = document.getElementById('offlineMsg');
        if (om) om.innerText = d?.error || 'PC unreachable. Open Aether OS on your computer.';
      }
      return false;
    }

    function trySwitchEndpoint() {
      const lanUrl = localStorage.getItem('mba_lan_url') || '';
      const pubUrl = localStorage.getItem('mba_public_url') || '';
      if (location.protocol === 'https:' && lanUrl) {
        window.location.href = lanUrl;
      } else if (pubUrl) {
        window.location.href = pubUrl;
      } else {
        checkConnectionHealth(true);
      }
    }

    (function setupPwaMeta() {
      const tok = ACTIVE_INIT_TOKEN || localStorage.getItem('mba_remote_token') || '';
      const mf = document.getElementById('pwaManifestLink');
      if (mf && tok) mf.href = `/manifest.json?token=${encodeURIComponent(tok)}`;
      if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1')) {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
      }
      if (!window.isSecureContext && location.hostname !== 'localhost' && location.hostname !== '127.0.0.1') {
        document.getElementById('httpWarnBanner').classList.add('show');
        document.getElementById('statCam').innerText = 'Need HTTPS';
      } else {
        document.getElementById('connSub').innerText = location.protocol === 'https:' ? 'Secure HTTPS Anywhere' : 'Local Bridge';
      }
    })();

    let deferredPrompt = null;
    window.addEventListener('beforeinstallprompt', (e) => {
      e.preventDefault();
      deferredPrompt = e;
      document.getElementById('installBanner').classList.add('show');
    });
    document.getElementById('installPwaBtn')?.addEventListener('click', async () => {
      if (!deferredPrompt) return;
      deferredPrompt.prompt();
      await deferredPrompt.userChoice;
      deferredPrompt = null;
      document.getElementById('installBanner').classList.remove('show');
    });

    function switchTab(id, btn) {
      document.querySelectorAll('.ntab').forEach((b) => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.tab-pane').forEach((p) => p.classList.toggle('active', p.id === `pane-${id}`));
      if (id === 'comms') refreshCards();
    }

    let currentPersona = localStorage.getItem('mba_remote_persona') || 'mira';
    let orbState = 'idle';
    let remoteVoiceEnabled = localStorage.getItem('mba_remote_voice') !== 'off';
    let remoteAudio = null;

    function setOrbState(state, labelText) {
      orbState = state || 'idle';
      const el = document.getElementById('orbStateLbl');
      if (el) el.innerText = labelText || `${currentPersona.toUpperCase()} · ${orbState.toUpperCase()}`;
    }

    function setPersona(p) {
      currentPersona = p;
      try { localStorage.setItem('mba_remote_persona', p); } catch (_) {}
      document.querySelectorAll('.ptab').forEach((b) => b.classList.toggle('active', b.dataset.p === p));
      if (!inVoiceCall) setOrbState('idle', `${p.toUpperCase()} ONLINE · READY`);
    }

    // Animated Hologram Canvas
    (function startHoloLoop() {
      const c = document.getElementById('holoOrb');
      if (!c) return;
      const g = c.getContext('2d');
      let t = 0;
      function frame() {
        t += orbState === 'thinking' ? 0.065 : (orbState === 'speaking' ? 0.05 : (orbState === 'listening' ? 0.045 : 0.02));
        const w = c.width, h = c.height, cx = w / 2, cy = h / 2;
        g.clearRect(0, 0, w, h);
        const colorMain = orbState === 'listening' ? '244, 63, 94' : (orbState === 'thinking' ? '245, 158, 11' : (orbState === 'speaking' ? '16, 185, 129' : '0, 242, 254'));
        const pulse = orbState === 'speaking' ? (1 + 0.11 * Math.sin(t * 5)) : (orbState === 'listening' ? (1 + 0.08 * Math.sin(t * 4)) : (1 + 0.03 * Math.sin(t * 2)));
        for (let rIdx = 0; rIdx < 3; rIdx++) {
          const rad = (68 + rIdx * 20) * pulse;
          g.save();
          g.translate(cx, cy);
          g.rotate(t * (rIdx % 2 === 0 ? 0.55 : -0.42) + rIdx);
          g.beginPath();
          g.strokeStyle = `rgba(${colorMain}, ${0.24 + (2 - rIdx) * 0.14})`;
          g.lineWidth = rIdx === 0 ? 2.6 : 1.5;
          g.setLineDash(rIdx === 1 ? [14, 9] : (rIdx === 2 ? [5, 8] : []));
          g.arc(0, 0, rad, 0, Math.PI * 2);
          g.stroke();
          g.restore();
        }
        const coreR = 46 * pulse;
        const grad = g.createRadialGradient(cx - 10, cy - 12, 5, cx, cy, coreR + 24);
        grad.addColorStop(0, '#ffffff');
        grad.addColorStop(0.4, `rgba(${colorMain}, 0.92)`);
        grad.addColorStop(0.76, `rgba(${colorMain}, 0.24)`);
        grad.addColorStop(1, 'rgba(4, 8, 18, 0)');
        g.fillStyle = grad;
        g.beginPath();
        g.arc(cx, cy, coreR + 24, 0, Math.PI * 2);
        g.fill();
        requestAnimationFrame(frame);
      }
      requestAnimationFrame(frame);
    })();

    function openSettingsPage() {
      const tok = getSessionToken();
      window.location.href = tok ? `/settings?token=${encodeURIComponent(tok)}` : '/settings';
    }

    function syncVoiceLabels() {
      const vb = document.getElementById('voiceToggleBtn');
      if (vb) {
        vb.innerText = remoteVoiceEnabled ? '🔊 Voice: ON' : '🔇 Voice: OFF';
        vb.classList.toggle('btn-active', remoteVoiceEnabled);
      }
    }
    syncVoiceLabels();

    function toggleRemoteVoice() {
      remoteVoiceEnabled = !remoteVoiceEnabled;
      try { localStorage.setItem('mba_remote_voice', remoteVoiceEnabled ? 'on' : 'off'); } catch (_) {}
      if (!remoteVoiceEnabled && remoteAudio) { try { remoteAudio.pause(); } catch (_) {} }
      syncVoiceLabels();
    }

    function playInlineOrFetchAudio(audioB64, mime, fallbackSpeechText, emotion) {
      if (!remoteVoiceEnabled) return Promise.resolve();
      if (remoteAudio) { try { remoteAudio.pause(); } catch (_) {} remoteAudio = null; }
      return new Promise(async (resolve) => {
        let finalB64 = audioB64 || '';
        let finalMime = mime || 'audio/mp3';
        if (!finalB64 && fallbackSpeechText) {
          const d = await safeFetchJson('/tts', {
            method: 'POST',
            headers: authHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify({
              text: String(fallbackSpeechText).slice(0, 650),
              emotion: emotion || 'neutral',
              persona: currentPersona === 'mira' ? 'soulmate' : (currentPersona === 'apex' ? 'jarvis' : currentPersona),
            }),
          });
          if (d && d.status === 'ok' && d.audio) {
            finalB64 = d.audio;
            finalMime = d.format || d.mime || 'audio/mp3';
          }
        }
        if (!finalB64) { resolve(); return; }
        try {
          setOrbState('speaking', `${currentPersona.toUpperCase()} SPEAKING...`);
          remoteAudio = new Audio(`data:${finalMime};base64,${finalB64}`);
          remoteAudio.onended = () => {
            setOrbState(inVoiceCall ? 'listening' : 'idle', inVoiceCall ? `IN CALL (${formatCallTimer()}) · LISTENING` : `${currentPersona.toUpperCase()} ONLINE · READY`);
            resolve();
          };
          remoteAudio.onerror = () => { setOrbState('idle'); resolve(); };
          await remoteAudio.play();
        } catch (_) {
          setOrbState('idle');
          resolve();
        }
      });
    }

    // Live Phone Call Mode with Auto VAD + Barge-in
    let inVoiceCall = false;
    let callStream = null;
    let callAudioCtx = null;
    let callTimerInt = null;
    let callStartMs = 0;
    let callRecorder = null;
    let callBusy = false;

    function formatCallTimer() {
      const s = Math.max(0, Math.floor((Date.now() - callStartMs) / 1000));
      const mm = String(Math.floor(s / 60)).padStart(2, '0');
      const ss = String(s % 60).padStart(2, '0');
      return `${mm}:${ss}`;
    }

    async function toggleVoiceCall() {
      if (inVoiceCall) {
        stopVoiceCall();
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === 'undefined') {
        alert('Phone Call voice mode requires HTTPS (open via Aether OS Phone Link URL).');
        return;
      }
      if (!remoteVoiceEnabled) toggleRemoteVoice();
      try {
        callStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      } catch (err) {
        alert('Microphone access denied: ' + err.message);
        return;
      }

      inVoiceCall = true;
      callStartMs = Date.now();
      const cb = document.getElementById('callBtn');
      cb.classList.add('in-call');
      cb.innerText = '📵 End Call (00:00)';
      callTimerInt = setInterval(() => {
        if (inVoiceCall) cb.innerText = `📵 End Call (${formatCallTimer()})`;
      }, 1000);

      setOrbState('listening', 'CALL CONNECTED · SPEAK NOW');
      startCallVadLoop();
    }

    function stopVoiceCall() {
      inVoiceCall = false;
      callBusy = false;
      clearInterval(callTimerInt);
      try { if (callRecorder && callRecorder.state !== 'inactive') callRecorder.stop(); } catch (_) {}
      callRecorder = null;
      if (callStream) { callStream.getTracks().forEach((t) => t.stop()); callStream = null; }
      if (callAudioCtx) { try { callAudioCtx.close(); } catch (_) {} callAudioCtx = null; }
      if (remoteAudio) { try { remoteAudio.pause(); } catch (_) {} }
      const cb = document.getElementById('callBtn');
      if (cb) { cb.classList.remove('in-call'); cb.innerText = '📞 Start Voice Call'; }
      setOrbState('idle', `${currentPersona.toUpperCase()} ONLINE · READY`);
    }

    function startCallVadLoop() {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC || !callStream) return;
      callAudioCtx = new AC();
      const src = callAudioCtx.createMediaStreamSource(callStream);
      const analyser = callAudioCtx.createAnalyser();
      analyser.fftSize = 1024;
      src.connect(analyser);
      const buf = new Uint8Array(analyser.frequencyBinCount);

      let speaking = false;
      let speechStartTs = 0;
      let lastVoiceTs = 0;
      let segChunks = [];
      const mimePref = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' :
                       (MediaRecorder.isTypeSupported('audio/mp4') ? 'audio/mp4' : '');

      const tick = () => {
        if (!inVoiceCall) return;
        analyser.getByteTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) {
          const v = (buf[i] - 128) / 128;
          sum += v * v;
        }
        const rms = Math.sqrt(sum / buf.length);
        const now = Date.now();

        // Barge-in if user speaks clearly while AI is talking
        if (remoteAudio && !remoteAudio.paused && rms > 0.085) {
          try { remoteAudio.pause(); } catch (_) {}
        }

        if (!callBusy && (!remoteAudio || remoteAudio.paused)) {
          if (rms > 0.032) {
            lastVoiceTs = now;
            if (!speaking) {
              speaking = true;
              speechStartTs = now;
              segChunks = [];
              callRecorder = mimePref ? new MediaRecorder(callStream, { mimeType: mimePref }) : new MediaRecorder(callStream);
              callRecorder.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) segChunks.push(ev.data); };
              callRecorder.onstop = async () => {
                const dur = Date.now() - speechStartTs;
                const chunksCopy = segChunks.slice();
                segChunks = [];
                if (!inVoiceCall || dur < 380 || !chunksCopy.length) return;
                callBusy = true;
                const blob = new Blob(chunksCopy, { type: (callRecorder && callRecorder.mimeType) || 'audio/webm' });
                await submitRecordedVoice(blob, 'outputBox', false);
                callBusy = false;
              };
              callRecorder.start();
              setOrbState('listening', `IN CALL (${formatCallTimer()}) · HEARING YOU`);
            }
          } else if (speaking && ((now - lastVoiceTs > 1150) || (now - speechStartTs > 15000))) {
            speaking = false;
            try { if (callRecorder && callRecorder.state !== 'inactive') callRecorder.stop(); } catch (_) {}
          }
        }
        setTimeout(tick, 90);
      };
      tick();
    }

    // Single Push/Tap Talk
    let isRecording = false;
    let mediaRecorder = null;
    let audioChunks = [];
    let micStream = null;
    let maxRecTimer = null;

    async function toggleSingleVoiceCapture() {
      if (inVoiceCall) { stopVoiceCall(); return; }
      const btn = document.getElementById('talkBtn');
      if (isRecording && mediaRecorder) {
        clearTimeout(maxRecTimer);
        mediaRecorder.stop();
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === 'undefined') {
        startBrowserSpeechFallback();
        return;
      }
      try {
        if (remoteAudio) { try { remoteAudio.pause(); } catch (_) {} }
        micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
        audioChunks = [];
        const mimePref = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' :
                         (MediaRecorder.isTypeSupported('audio/mp4') ? 'audio/mp4' : '');
        mediaRecorder = mimePref ? new MediaRecorder(micStream, { mimeType: mimePref }) : new MediaRecorder(micStream);
        mediaRecorder.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) audioChunks.push(ev.data); };
        mediaRecorder.onstop = async () => {
          isRecording = false;
          btn.classList.remove('recording');
          btn.innerText = '🎙️ Tap to Talk';
          if (micStream) { micStream.getTracks().forEach((t) => t.stop()); micStream = null; }
          if (!audioChunks.length) { setOrbState('idle'); return; }
          const blob = new Blob(audioChunks, { type: mediaRecorder.mimeType || 'audio/webm' });
          await submitRecordedVoice(blob, 'outputBox', false);
        };
        mediaRecorder.start();
        isRecording = true;
        btn.classList.add('recording');
        btn.innerText = '⏹ Stop & Send';
        setOrbState('listening', 'LISTENING TO YOUR VOICE...');
        maxRecTimer = setTimeout(() => { if (isRecording && mediaRecorder) mediaRecorder.stop(); }, 18000);
      } catch (err) {
        setOrbState('idle');
        startBrowserSpeechFallback();
      }
    }

    function blobToBase64(blob) {
      return new Promise((resolve, reject) => {
        const r = new FileReader();
        r.onload = () => resolve(String(r.result || '').split(',')[1] || '');
        r.onerror = reject;
        r.readAsDataURL(blob);
      });
    }

    async function submitRecordedVoice(blob, outId = 'outputBox', resetOrb = true) {
      const out = document.getElementById(outId);
      if (out) { out.classList.add('show'); out.innerText = '⚡ MIRA aapki awaz process kar rahi hai...'; }
      setOrbState('thinking', 'THINKING & EXECUTING...');
      const audioBase64 = await blobToBase64(blob);
      const frameUrl = captureCameraFrameDataUrl();
      const d = await safeFetchJson('/remote/voice', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          audioBase64,
          mimeType: blob.type || 'audio/webm',
          imageDataUrl: frameUrl,
          persona: currentPersona,
          withAudio: remoteVoiceEnabled,
        }),
      });
      if (!d || d.ok === false) {
        if (out) out.innerText = '❌ ' + (d?.error || 'Voice request failed');
        setOrbState(inVoiceCall ? 'listening' : 'idle');
        return;
      }
      const head = d.transcript ? `You (🎙️): ${d.transcript}\n\n` : '';
      const txt = d.reply || 'Done.';
      if (out) out.innerText = head + txt;
      if (d.emotion) document.getElementById('emotionBadge').innerText = d.emotion;
      refreshCards();
      if (remoteVoiceEnabled) await playInlineOrFetchAudio(d.audio, d.mime, d.speechText || txt, d.emotion);
      if (resetOrb) setOrbState(inVoiceCall ? 'listening' : 'idle');
    }

    function startBrowserSpeechFallback() {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) { alert('Voice requires HTTPS link from Aether OS. Type command below meanwhile.'); return; }
      const rec = new SR();
      rec.continuous = false;
      rec.interimResults = false;
      rec.lang = 'en-US';
      const btn = document.getElementById('talkBtn');
      rec.onstart = () => { btn.classList.add('recording'); setOrbState('listening', 'LISTENING...'); };
      rec.onend = () => { btn.classList.remove('recording'); setOrbState('idle'); };
      rec.onresult = (e) => {
        document.getElementById('promptInput').value = e.results[0][0].transcript;
        sendCommand(false);
      };
      rec.start();
    }

    // Camera Controls (Sequential non-overlapping Watch)
    let camStream = null;
    let camFacing = 'environment';
    let watchActive = false;
    let watchTimer = null;

    async function toggleCamera() {
      if (camStream) {
        camStream.getTracks().forEach((t) => t.stop());
        camStream = null;
        document.getElementById('camWrap').classList.remove('show');
        document.getElementById('camStartBtn').innerText = '📷 Start Camera';
        document.getElementById('camFlipBtn').style.display = 'none';
        document.getElementById('camStatusTxt').innerText = 'Standby';
        if (watchActive) toggleLiveWatch();
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        alert('Live camera requires HTTPS link from Aether OS. Use 📸 Photo button meanwhile.');
        return;
      }
      try {
        camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: camFacing, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
        document.getElementById('camVideo').srcObject = camStream;
        document.getElementById('camWrap').classList.add('show');
        document.getElementById('camStartBtn').innerText = '⏹ Stop Camera';
        document.getElementById('camFlipBtn').style.display = 'inline-flex';
        document.getElementById('camStatusTxt').innerText = camFacing === 'environment' ? 'Back Live' : 'Front Live';
      } catch (err) {
        alert('Camera error (' + err.message + '). Ensure HTTPS & allow permission.');
      }
    }

    async function flipCamera() {
      camFacing = camFacing === 'environment' ? 'user' : 'environment';
      if (camStream) { await toggleCamera(); await toggleCamera(); }
    }

    function captureCameraFrameDataUrl() {
      const v = document.getElementById('camVideo');
      if (!camStream || !v || !v.videoWidth) return '';
      const canvas = document.getElementById('camCanvas');
      const maxW = 768;
      const scale = Math.min(1, maxW / v.videoWidth);
      canvas.width = Math.round(v.videoWidth * scale);
      canvas.height = Math.round(v.videoHeight * scale);
      canvas.getContext('2d').drawImage(v, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL('image/jpeg', 0.78);
    }

    async function snapAndAskCamera(customPrompt = '') {
      let frameUrl = captureCameraFrameDataUrl();
      if (!frameUrl) {
        await toggleCamera();
        await new Promise((r) => setTimeout(r, 700));
        frameUrl = captureCameraFrameDataUrl();
      }
      if (!frameUrl) { document.getElementById('camFileInput').click(); return; }
      await sendVisionFrame(frameUrl, customPrompt || document.getElementById('promptInput').value.trim());
    }

    function handlePhotoFile(inp) {
      const file = inp.files && inp.files[0];
      if (!file) return;
      const r = new FileReader();
      r.onload = () => { if (r.result) sendVisionFrame(String(r.result), document.getElementById('promptInput').value.trim()); };
      r.readAsDataURL(file);
      inp.value = '';
    }

    async function sendVisionFrame(imageDataUrl, promptText) {
      const out = document.getElementById('outputBox');
      out.classList.add('show');
      out.innerText = '👁️ MIRA phone camera dekh rahi hai...';
      setOrbState('thinking', 'ANALYZING CAMERA VIEW...');
      const d = await safeFetchJson('/remote/vision', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ imageDataUrl, prompt: promptText, persona: currentPersona, withAudio: remoteVoiceEnabled }),
      });
      if (!d || d.ok === false) {
        setOrbState('idle');
        out.innerText = '❌ ' + (d?.error || 'Vision unavailable');
        return;
      }
      const txt = d.reply || d.description || 'Camera inspected.';
      out.innerText = (promptText ? `You: ${promptText}\n\n` : '') + txt;
      if (d.cards && d.cards.length) renderCards(d.cards);
      setOrbState('idle');
      if (remoteVoiceEnabled) await playInlineOrFetchAudio(d.audio, d.mime, d.speechText || txt, d.emotion);
    }

    function toggleLiveWatch() {
      const btn = document.getElementById('camWatchBtn');
      if (watchActive) {
        watchActive = false;
        clearTimeout(watchTimer);
        btn.innerText = '🔴 Watch: OFF';
        btn.classList.remove('btn-active');
        return;
      }
      if (!camStream) { toggleCamera().then(() => { if (camStream) toggleLiveWatch(); }); return; }
      watchActive = true;
      btn.innerText = '🟢 Watch: ON';
      btn.classList.add('btn-active');
      scheduleNextWatch();
    }

    function scheduleNextWatch() {
      if (!watchActive) return;
      watchTimer = setTimeout(async () => {
        if (!watchActive) return;
        const frame = captureCameraFrameDataUrl();
        if (frame && orbState === 'idle' && pcOnline) {
          await sendVisionFrame(frame, 'Briefly describe what is visible on camera right now in 1 crisp sentence.');
        }
        if (watchActive) scheduleNextWatch();
      }, 5500);
    }

    // Text Command
    async function sendCommand(includeCam = false) {
      const inp = document.getElementById('promptInput');
      const text = inp.value.trim();
      const frame = includeCam ? captureCameraFrameDataUrl() : '';
      if (!text && !frame) return;
      const sendBtn = document.getElementById('sendBtn');
      const out = document.getElementById('outputBox');
      sendBtn.disabled = true;
      sendBtn.innerText = 'Running...';
      out.classList.add('show');
      out.innerText = '⚡ MIRA PC par command execute kar rahi hai...';
      setOrbState('thinking', 'EXECUTING ON PC...');
      try {
        const d = await safeFetchJson('/ask', {
          method: 'POST',
          headers: authHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ text, persona: currentPersona, imageDataUrl: frame }),
        });
        const txt = d.reply || d.error || d.status || 'Done.';
        out.innerText = d.ok === false ? ('❌ ' + txt) : txt;
        if (d.emotion) document.getElementById('emotionBadge').innerText = d.emotion;
        setOrbState('idle');
        refreshCards();
        if (remoteVoiceEnabled && d.ok !== false && (d.speechText || d.reply)) {
          await playInlineOrFetchAudio('', '', d.speechText || d.reply, d.emotionHint || d.emotion);
        }
      } finally {
        sendBtn.disabled = false;
        sendBtn.innerText = 'Execute Now ➔';
      }
    }

    function attachCameraHint() {
      if (!camStream) { snapAndAskCamera(document.getElementById('promptInput').value.trim()); return; }
      sendCommand(true);
    }

    // Full PC Control & Autonomous Tasks (Tab 2)
    async function runWorkTask() {
      const txt = document.getElementById('taskInput').value.trim();
      const out = document.getElementById('pcTaskOut');
      const btn = document.getElementById('runTaskBtn');
      if (!txt) return;
      btn.disabled = true;
      btn.innerText = 'Executing Task...';
      out.classList.add('show');
      out.innerText = '⚡ Autonomous Workstation Task running...';
      try {
        const d = await safeFetchJson('/work/task', {
          method: 'POST',
          headers: authHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ task: 'mobile-task', text: txt, async: false }),
        });
        out.innerText = d.report || d.result || d.error || 'Task finished.';
        refreshCards();
      } finally {
        btn.disabled = false;
        btn.innerText = '⚡ Run Autonomous Task';
      }
    }

    async function sysCtrl(payload) {
      const meta = document.getElementById('pcWinMeta');
      const d = await safeFetchJson('/system/control', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(payload),
      });
      if (meta) {
        meta.innerText = d.result || d.error || JSON.stringify(d).slice(0, 180);
      }
      if (d && d.requiresApproval) refreshCards();
    }

    function launchPcApp() {
      const appName = document.getElementById('launchAppInput').value.trim();
      if (appName) sysCtrl({ action: 'launch_app', app: appName });
    }

    async function capturePcScreen() {
      const img = document.getElementById('pcScreenImg');
      const meta = document.getElementById('pcWinMeta');
      const d = await safeFetchJson('/desktop/screenshot', { headers: authHeaders() });
      if (d && d.ok && d.imageDataUrl) {
        img.src = d.imageDataUrl;
        img.classList.add('show');
        if (meta) meta.innerText = d.activeWindow?.title ? `Active: ${d.activeWindow.title}` : 'Live PC Screen updated';
      } else if (meta) {
        meta.innerText = d?.error || 'Could not capture PC screen';
      }
    }

    let pcRefreshTimer = null;
    function togglePcAutoRefresh() {
      const btn = document.getElementById('pcLiveBtn');
      if (pcRefreshTimer) {
        clearInterval(pcRefreshTimer);
        pcRefreshTimer = null;
        btn.innerText = '🔄 Auto: OFF';
        btn.classList.remove('btn-active');
      } else {
        btn.innerText = '🟢 Auto: ON';
        btn.classList.add('btn-active');
        capturePcScreen();
        pcRefreshTimer = setInterval(() => { if (pcOnline) capturePcScreen(); }, 3500);
      }
    }

    // Tab 3: WhatsApp, Gmail & Cards
    async function mobileSendWhatsApp() {
      const c = document.getElementById('waToInput').value.trim();
      const m = document.getElementById('waMsgInput').value.trim();
      if (!c || !m) { alert('Enter both WhatsApp contact and message.'); return; }
      const d = await safeFetchJson('/ask', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ text: `Send WhatsApp message to '${c}' saying '${m}'` }),
      });
      alert(d.reply || d.error || 'Dispatched.');
      refreshCards();
    }

    async function mobileCallWhatsApp(video) {
      const c = document.getElementById('waToInput').value.trim();
      if (!c) { alert('Enter contact name first.'); return; }
      const d = await safeFetchJson('/whatsapp/call', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ contact: c, video: Boolean(video) }),
      });
      alert(d.result || d.error || 'WhatsApp call started.');
    }

    async function mobileSendEmail(immediate) {
      const to = document.getElementById('gmToInput').value.trim();
      const su = document.getElementById('gmSubjInput').value.trim() || 'Message';
      const bd = document.getElementById('gmBodyInput').value.trim();
      if (!to || !bd) { alert('Enter both recipient email and message body.'); return; }
      const prompt = immediate
        ? `Send email to ${to} subject '${su}' body '${bd}' confirmed`
        : `Draft email to ${to} subject '${su}' body '${bd}'`;
      const d = await safeFetchJson('/ask', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ text: prompt }),
      });
      alert(d.reply || d.error || 'Processed.');
      refreshCards();
    }

    function renderCards(cards) {
      const list = document.getElementById('cardsList');
      const visible = (cards || []).slice(0, 8);
      if (!visible.length) { list.innerHTML = '<div style="font-size:12px;color:var(--muted);">No recent action cards.</div>'; return; }
      list.innerHTML = visible.map((c) => {
        const isSent = c.status === 'sent' || c.status === 'approved';
        const isPending = c.status === 'waiting_approval';
        const fieldsHtml = (c.fields || []).map((f) => {
          const val = String(f.value || '').replace(/"/g, '&quot;');
          const lbl = String(f.label || f.key || '');
          const key = String(f.key || '');
          if (f.multiline) return `<div class="acard-field"><label>${lbl}</label><textarea data-cid="${c.id}" data-key="${key}">${String(f.value || '').replace(/</g, '&lt;')}</textarea></div>`;
          return `<div class="acard-field"><label>${lbl}</label><input type="text" data-cid="${c.id}" data-key="${key}" value="${val}"></div>`;
        }).join('');
        const actionsHtml = isPending
          ? `<div class="acard-actions"><button type="button" class="btn btn-primary" style="flex:1;" onclick="approveCard('${c.id}')">✓ Approve &amp; Execute</button><button type="button" class="btn" onclick="rejectCard('${c.id}')">✕ Cancel</button></div>`
          : `<div style="font-size:11px; color:var(--muted); margin-top:4px;">${String(c.result || '').slice(0, 160)}</div>`;
        return `<div class="acard ${isSent ? 'sent' : ''}"><div class="acard-hd"><span class="acard-title">${c.title || c.actionType}</span><span class="acard-badge">${c.badge || c.status}</span></div>${fieldsHtml}${actionsHtml}</div>`;
      }).join('');
    }

    async function refreshCards() {
      const d = await safeFetchJson('/ui/feed?limit=8', { headers: authHeaders() });
      if (d && Array.isArray(d.cards)) renderCards(d.cards);
    }

    async function approveCard(cardId) {
      const fields = {};
      document.querySelectorAll(`[data-cid="${cardId}"]`).forEach((el) => { fields[el.dataset.key] = el.value; });
      const d = await safeFetchJson('/cards/approve', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ cardId, fields }),
      });
      alert(d.result || (d.ok ? 'Executed!' : 'Failed.'));
      refreshCards();
    }

    async function rejectCard(cardId) {
      await safeFetchJson('/cards/reject', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ cardId, reason: 'Cancelled from phone PWA' }),
      });
      refreshCards();
    }

    setPersona(currentPersona);
    checkConnectionHealth();
    refreshCards();
    setInterval(() => { checkConnectionHealth(); }, 12000);
    setInterval(() => { if (pcOnline) refreshCards(); }, 18000);
  </script>
</body>
</html>
"""
