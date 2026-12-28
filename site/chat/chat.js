"use strict";

(() => {
  const DEFAULT_ROOM = "appalachia";
  const DEFAULT_PASS = "owl76-appalachia-public-v1";
  const PBKDF2_ITERS = 100000;
  const NICK_COLORS = ["#6ee7b7", "#93c5fd", "#f9a8d4", "#fcd34d", "#c4b5fd", "#67e8f9", "#fdba74"];

  const EMOJIS = {
    ":owl:": "🦉", ":vault:": "☢️", ":nuka:": "🥤", ":rad:": "☢️",
    ":fire:": "🔥", ":heart:": "❤️", ":sparkles:": "✨", ":thumbsup:": "👍",
    ":thumbsdown:": "👎", ":gg:": "🏆", ":skull:": "💀", ":star:": "⭐",
    ":smile:": "😄", ":laugh:": "😂", ":wink:": "😉", ":cry:": "😢",
    ":cool:": "😎", ":rocket:": "🚀", ":wrench:": "🔧", ":shield:": "🛡️",
    ":warn:": "⚠️", ":check:": "✅", ":cross:": "❌", ":cat:": "🐱",
    ":party:": "🎉", ":coffee:": "☕", ":eyes:": "👀", ":wave:": "👋",
    ":zap:": "⚡", ":lock:": "🔒", ":camera:": "📸", ":crown:": "👑",
  };

  const els = {
    dot: document.getElementById("connDot"),
    roomPill: document.getElementById("roomPill"),
    btnSettings: document.getElementById("btnSettings"),
    drawer: document.getElementById("settingsDrawer"),
    inpNick: document.getElementById("inpNick"),
    inpRoom: document.getElementById("inpRoom"),
    inpPass: document.getElementById("inpPass"),
    btnSaveSettings: document.getElementById("btnSaveSettings"),
    btnAuthAction: document.getElementById("btnAuthAction"),
    authBadge: document.getElementById("authBadge"),
    feed: document.getElementById("feed"),
    status: document.getElementById("statusLine"),
    emojiBar: document.getElementById("emojiBar"),
    btnEmoji: document.getElementById("btnEmoji"),
    form: document.getElementById("chatForm"),
    inpMsg: document.getElementById("inpMsg"),
    btnSend: document.getElementById("btnSend"),
  };

  const keyCache = new Map();
  const encoder = new TextEncoder();
  const decoder = new TextDecoder("utf-8", { fatal: true });

  // Migrate away from persisting room passphrase in localStorage.
  localStorage.removeItem("owlchat_pass");

  const state = {
    nick: sanitizeNick(localStorage.getItem("owlchat_nick") || "VaultDweller"),
    room: sanitizeRoom(localStorage.getItem("owlchat_room") || DEFAULT_ROOM),
    pass: sessionStorage.getItem("owlchat_pass") || "",
    accessToken: "", // Auth0 access token lives strictly in memory (never web storage).
    authConfig: { enabled: false, domain: "", clientId: "", audience: "", required: false },
    seen: new Set(),
    lastId: 0,
    messages: [],
    polling: false,
  };

  function sanitizeRoom(raw) {
    const clean = String(raw || "").trim().toLowerCase().replace(/[^a-z0-9_-]/g, "").slice(0, 32);
    return /^[a-z0-9_-]{2,32}$/.test(clean) ? clean : DEFAULT_ROOM;
  }

  function sanitizeNick(raw) {
    const clean = String(raw || "").trim().replace(/[^A-Za-z0-9_.-]/g, "").slice(0, 24);
    return /^[A-Za-z0-9_.-]{2,24}$/.test(clean) ? clean : "VaultDweller";
  }

  function effectivePass() {
    return (state.pass || "").trim() || DEFAULT_PASS;
  }

  function b64Encode(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }

  function b64Decode(str) {
    const bin = atob(str);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function b64UrlEncode(bytes) {
    return b64Encode(bytes).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function randomBase64Url(numBytes) {
    return b64UrlEncode(crypto.getRandomValues(new Uint8Array(numBytes)));
  }

  function updateAuthUi() {
    if (!els.btnAuthAction || !els.authBadge) return;
    const enabled = Boolean(state.authConfig && state.authConfig.enabled);
    els.btnAuthAction.hidden = !enabled;
    const signedIn = Boolean(state.accessToken);
    els.authBadge.hidden = !(enabled && signedIn);
    els.btnAuthAction.textContent = signedIn ? "Sign out (Auth0)" : "Sign in with Auth0";
  }

  async function initAuth0() {
    try {
      const res = await fetch("/api/chat/auth-config", { cache: "no-store" });
      if (!res.ok) return;
      const cfg = await res.json();
      if (!cfg || !cfg.enabled || !cfg.domain || !cfg.clientId || !cfg.audience) return;
      state.authConfig = cfg;
      updateAuthUi();

      // Handle OAuth 2.0 Authorization Code + PKCE callback
      const params = new URLSearchParams(window.location.search);
      const code = params.get("code");
      const returnedState = params.get("state");
      if (code && returnedState) {
        const expectedState = sessionStorage.getItem("owlchat_oauth_state") || "";
        const verifier = sessionStorage.getItem("owlchat_pkce_verifier") || "";
        sessionStorage.removeItem("owlchat_oauth_state");
        sessionStorage.removeItem("owlchat_pkce_verifier");
        window.history.replaceState({}, document.title, window.location.pathname);
        if (!verifier || !expectedState || returnedState !== expectedState) {
          els.status.textContent = "Sign-in state mismatch — please try again.";
          setDot("dot-warn");
          return;
        }
        const redirectUri = `${window.location.origin}${window.location.pathname}`;
        const tokenRes = await fetch(`https://${cfg.domain}/oauth/token`, {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams({
            grant_type: "authorization_code",
            client_id: cfg.clientId,
            code,
            code_verifier: verifier,
            redirect_uri: redirectUri,
          }),
        });
        if (!tokenRes.ok) {
          els.status.textContent = "Auth0 token exchange failed.";
          setDot("dot-err");
          return;
        }
        const tok = await tokenRes.json();
        if (tok && typeof tok.access_token === "string") {
          state.accessToken = tok.access_token;
          updateAuthUi();
          els.status.textContent = "Signed in with Auth0 — messages show ✓ Verified.";
        }
      }
    } catch {
      // Optional Auth0 config unavailable; public E2E lobby continues normally.
    }
  }

  async function handleAuthButton() {
    if (state.accessToken) {
      state.accessToken = "";
      updateAuthUi();
      els.status.textContent = "Signed out of Auth0.";
      return;
    }
    const cfg = state.authConfig;
    if (!cfg || !cfg.enabled) return;
    const verifier = randomBase64Url(48);
    const challengeHash = await crypto.subtle.digest("SHA-256", encoder.encode(verifier));
    const challenge = b64UrlEncode(new Uint8Array(challengeHash));
    const oauthState = randomBase64Url(24);
    sessionStorage.setItem("owlchat_pkce_verifier", verifier);
    sessionStorage.setItem("owlchat_oauth_state", oauthState);
    const redirectUri = `${window.location.origin}${window.location.pathname}`;
    const qs = new URLSearchParams({
      response_type: "code",
      client_id: cfg.clientId,
      redirect_uri: redirectUri,
      scope: "openid profile",
      audience: cfg.audience,
      state: oauthState,
      code_challenge: challenge,
      code_challenge_method: "S256",
    });
    window.location.assign(`https://${cfg.domain}/authorize?${qs}`);
  }

  async function hmacSha256(keyBytes, dataBytes) {
    const key = await crypto.subtle.importKey("raw", keyBytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    return new Uint8Array(await crypto.subtle.sign("HMAC", key, dataBytes));
  }

  async function deriveRoomKeys(passphrase, room) {
    const ck = `${passphrase}\n${room}`;
    if (keyCache.has(ck)) return keyCache.get(ck);
    const salt = encoder.encode(`owlmanager76-chat-v1:${room}`);
    const baseKey = await crypto.subtle.importKey("raw", encoder.encode(passphrase), "PBKDF2", false, ["deriveBits"]);
    const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", salt, iterations: PBKDF2_ITERS, hash: "SHA-256" }, baseKey, 256);
    const master = new Uint8Array(bits);
    const kEnc = await hmacSha256(master, encoder.encode("enc"));
    const kMac = await hmacSha256(master, encoder.encode("mac"));
    const pair = { kEnc, kMac };
    if (keyCache.size > 32) keyCache.clear();
    keyCache.set(ck, pair);
    return pair;
  }

  async function sha256CtrXor(kEnc, nonce, data) {
    const out = new Uint8Array(data.length);
    const blocks = Math.ceil(data.length / 32);
    for (let counter = 0; counter < blocks; counter++) {
      const buf = new Uint8Array(kEnc.length + nonce.length + 4);
      buf.set(kEnc, 0);
      buf.set(nonce, kEnc.length);
      const off = kEnc.length + nonce.length;
      buf[off] = (counter >>> 24) & 0xff;
      buf[off + 1] = (counter >>> 16) & 0xff;
      buf[off + 2] = (counter >>> 8) & 0xff;
      buf[off + 3] = counter & 0xff;
      const ks = new Uint8Array(await crypto.subtle.digest("SHA-256", buf));
      const base = counter * 32;
      const len = Math.min(32, data.length - base);
      for (let i = 0; i < len; i++) out[base + i] = data[base + i] ^ ks[i];
    }
    return out;
  }

  async function computeTag(kMac, room, nonce, ct) {
    const prefix = encoder.encode(`v1|${room}|`);
    const sep = encoder.encode("|");
    const joined = new Uint8Array(prefix.length + nonce.length + sep.length + ct.length);
    joined.set(prefix, 0);
    joined.set(nonce, prefix.length);
    joined.set(sep, prefix.length + nonce.length);
    joined.set(ct, prefix.length + nonce.length + sep.length);
    return hmacSha256(kMac, joined);
  }

  function constTimeEqual(a, b) {
    if (a.length !== b.length) return false;
    let diff = 0;
    for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
    return diff === 0;
  }

  async function encryptMessage(text, passphrase, room) {
    const pt = encoder.encode(text);
    const { kEnc, kMac } = await deriveRoomKeys(passphrase, room);
    const nonce = crypto.getRandomValues(new Uint8Array(16));
    const ct = await sha256CtrXor(kEnc, nonce, pt);
    const tag = await computeTag(kMac, room, nonce, ct);
    return { v: 1, n: b64Encode(nonce), c: b64Encode(ct), t: b64Encode(tag) };
  }

  async function decryptMessage(env, passphrase, room) {
    if (!env || env.v !== 1 || typeof env.n !== "string" || typeof env.c !== "string" || typeof env.t !== "string") {
      throw new Error("Malformed envelope");
    }
    const nonce = b64Decode(env.n);
    const ct = b64Decode(env.c);
    const tag = b64Decode(env.t);
    if (nonce.length !== 16 || tag.length !== 32) throw new Error("Invalid envelope size");
    const { kEnc, kMac } = await deriveRoomKeys(passphrase, room);
    const expected = await computeTag(kMac, room, nonce, ct);
    if (!constTimeEqual(expected, tag)) throw new Error("MAC mismatch");
    return decoder.decode(await sha256CtrXor(kEnc, nonce, ct));
  }

  function expandEmojis(text) {
    return text.replace(/:[a-z0-9_]+:/gi, (m) => EMOJIS[m.toLowerCase()] || m);
  }

  function appendInlineMarkdown(parent, rawText) {
    const text = expandEmojis(rawText);
    const tokenRe = /(`[^`\n]+`|\*\*[^*\n]+\*\*|~~[^~\n]+~~|\*[^*\n]+\*|https:\/\/[^\s<>&"']+)/g;
    let last = 0;
    let match;
    while ((match = tokenRe.exec(text)) !== null) {
      if (match.index > last) {
        parent.appendChild(document.createTextNode(text.slice(last, match.index)));
      }
      const tok = match[0];
      if (tok.startsWith("`") && tok.endsWith("`")) {
        const el = document.createElement("code");
        el.textContent = tok.slice(1, -1);
        parent.appendChild(el);
      } else if (tok.startsWith("**") && tok.endsWith("**")) {
        const el = document.createElement("strong");
        el.textContent = tok.slice(2, -2);
        parent.appendChild(el);
      } else if (tok.startsWith("~~") && tok.endsWith("~~")) {
        const el = document.createElement("del");
        el.textContent = tok.slice(2, -2);
        parent.appendChild(el);
      } else if (tok.startsWith("*") && tok.endsWith("*")) {
        const el = document.createElement("em");
        el.textContent = tok.slice(1, -1);
        parent.appendChild(el);
      } else if (tok.startsWith("https://")) {
        const a = document.createElement("a");
        a.href = tok;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = tok;
        parent.appendChild(a);
      } else {
        parent.appendChild(document.createTextNode(tok));
      }
      last = tokenRe.lastIndex;
    }
    if (last < text.length) {
      parent.appendChild(document.createTextNode(text.slice(last)));
    }
  }

  function renderMessages() {
    els.feed.replaceChildren();
    if (!state.messages.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "No messages yet. Say hi with :owl: or **bold** markdown!";
      els.feed.appendChild(empty);
      return;
    }
    for (const m of state.messages) {
      const card = document.createElement("div");
      card.className = "msg";

      const meta = document.createElement("div");
      meta.className = "msg-meta";
      const nickEl = document.createElement("span");
      nickEl.className = "msg-nick";
      nickEl.textContent = m.nick;
      const colorSum = Array.from(m.nick).reduce((a, ch) => a + ch.charCodeAt(0), 0);
      nickEl.classList.add(`nick-c-${colorSum % NICK_COLORS.length}`);

      const timeEl = document.createElement("span");
      timeEl.className = "msg-time";
      const dt = new Date(m.ts * 1000);
      timeEl.textContent = Number.isNaN(dt.getTime()) ? "--:--" : dt.toTimeString().slice(0, 5);

      meta.append(nickEl);
      if (m.verified) {
        const vb = document.createElement("span");
        vb.className = "msg-verified";
        vb.textContent = "✓";
        vb.title = "Verified Auth0 identity";
        meta.append(vb);
      }
      meta.append(timeEl);
      card.appendChild(meta);

      const body = document.createElement("div");
      body.className = m.decrypted ? "msg-body" : "msg-body msg-locked";
      if (!m.decrypted) {
        body.textContent = m.text;
      } else {
        const lines = String(m.text).split("\n");
        lines.forEach((line, idx) => {
          if (idx > 0) body.appendChild(document.createElement("br"));
          if (line.startsWith("> ")) {
            const q = document.createElement("span");
            q.className = "msg-quote";
            appendInlineMarkdown(q, line.slice(2));
            body.appendChild(q);
          } else {
            appendInlineMarkdown(body, line);
          }
        });
      }
      card.appendChild(body);
      els.feed.appendChild(card);
    }
    els.feed.scrollTop = els.feed.scrollHeight;
  }

  function setDot(cls) {
    els.dot.className = `dot ${cls}`;
  }

  async function poll() {
    if (state.polling) return;
    state.polling = true;
    try {
      const qs = new URLSearchParams({ room: state.room, after: String(state.lastId), limit: "50" });
      const res = await fetch(`/api/chat/messages?${qs}`, { cache: "no-store" });
      if (res.status === 429) {
        els.status.textContent = "Rate limited — waiting…";
        setDot("dot-warn");
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      let changed = false;
      for (const item of data.messages || []) {
        if (state.seen.has(item.id)) continue;
        state.seen.add(item.id);
        state.lastId = Math.max(state.lastId, item.id);
        try {
          const text = await decryptMessage(item.payload, effectivePass(), item.room || state.room);
          state.messages.push({ id: item.id, nick: sanitizeNick(item.nick), ts: item.ts, text, decrypted: true, verified: Boolean(item.verified) });
        } catch {
          state.messages.push({
            id: item.id,
            nick: sanitizeNick(item.nick),
            ts: item.ts,
            text: "[Encrypted message — wrong room passphrase]",
            decrypted: false,
            verified: Boolean(item.verified),
          });
        }
        changed = true;
      }
      if (state.messages.length > 200) state.messages = state.messages.slice(-200);
      if (changed || !state.messages.length) renderMessages();
      setDot("dot-ok");
      els.status.textContent = `Connected • #${state.room} • ${state.messages.length} encrypted msg(s)`;
    } catch (err) {
      setDot("dot-err");
      els.status.textContent = `Connection issue: ${err.message || err}`;
    } finally {
      state.polling = false;
    }
  }

  function applySettings() {
    state.nick = sanitizeNick(els.inpNick.value);
    state.room = sanitizeRoom(els.inpRoom.value);
    state.pass = els.inpPass.value.trim();
    localStorage.setItem("owlchat_nick", state.nick);
    localStorage.setItem("owlchat_room", state.room);
    localStorage.removeItem("owlchat_pass");
    if (state.pass) {
      sessionStorage.setItem("owlchat_pass", state.pass);
    } else {
      sessionStorage.removeItem("owlchat_pass");
    }
    els.inpNick.value = state.nick;
    els.inpRoom.value = state.room;
    els.roomPill.textContent = `#${state.room}`;
    els.inpMsg.placeholder = `Message #${state.room} (**bold**, *italic*, :owl:)…`;
    state.messages = [];
    state.seen.clear();
    state.lastId = 0;
    els.drawer.hidden = true;
    renderMessages();
    poll();
  }

  // Build emoji picker
  Object.entries(EMOJIS).slice(0, 20).forEach(([code, glyph]) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "icon-btn";
    b.textContent = glyph;
    b.title = code;
    b.addEventListener("click", () => {
      els.inpMsg.value += (els.inpMsg.value ? " " : "") + code + " ";
      els.inpMsg.focus();
    });
    els.emojiBar.appendChild(b);
  });

  els.btnSettings.addEventListener("click", () => { els.drawer.hidden = !els.drawer.hidden; });
  els.btnSaveSettings.addEventListener("click", applySettings);
  if (els.btnAuthAction) els.btnAuthAction.addEventListener("click", handleAuthButton);
  els.btnEmoji.addEventListener("click", () => { els.emojiBar.hidden = !els.emojiBar.hidden; });

  els.form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = els.inpMsg.value.trim();
    if (!text) return;
    els.btnSend.disabled = true;
    try {
      const env = await encryptMessage(text, effectivePass(), state.room);
      const headers = { "Content-Type": "application/json" };
      if (state.accessToken) headers.Authorization = `Bearer ${state.accessToken}`;
      const res = await fetch("/api/chat/messages", {
        method: "POST",
        headers,
        body: JSON.stringify({ room: state.room, nick: state.nick, payload: env }),
      });
      if (res.status === 401) {
        els.status.textContent = "Authentication required — sign in with Auth0 in settings.";
        setDot("dot-warn");
        return;
      }
      if (res.status === 409) {
        els.status.textContent = "Duplicate message blocked (replay protection).";
        setDot("dot-warn");
        return;
      }
      if (res.status === 429) {
        els.status.textContent = "Sending too fast — slow down for a few seconds.";
        setDot("dot-warn");
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const saved = data.message || {};
      if (saved.id && !state.seen.has(saved.id)) {
        state.seen.add(saved.id);
        state.lastId = Math.max(state.lastId, saved.id);
        state.messages.push({ id: saved.id, nick: state.nick, ts: saved.ts || Math.floor(Date.now() / 1000), text, decrypted: true, verified: Boolean(saved.verified) });
      }
      els.inpMsg.value = "";
      renderMessages();
      setDot("dot-ok");
    } catch (err) {
      setDot("dot-err");
      els.status.textContent = `Send failed: ${err.message || err}`;
    } finally {
      els.btnSend.disabled = false;
    }
  });

  // Hydrate initial controls
  els.inpNick.value = state.nick;
  els.inpRoom.value = state.room;
  els.inpPass.value = state.pass;
  els.roomPill.textContent = `#${state.room}`;
  els.inpMsg.placeholder = `Message #${state.room} (**bold**, *italic*, :owl:)…`;
  renderMessages();
  initAuth0();
  poll();
  setInterval(poll, 4500);
})();
