/* Legwork Companion background worker (shared by Chromium and Firefox MV3). */
(() => {
  const api = typeof browser !== "undefined" ? browser : chrome;
  const DEFAULT_BASE = "http://127.0.0.1:8765";
  const POLL_INTERVAL_MS = 1200;
  const NATIVE_HOST = "app.legwork.bridge";
  const PAUSE_POLL_INTERVAL_MS = 2500;
  const state = { enabled: false, paused: false, lastHeartbeat: null, polling: false, openedTabs: new Set() };

  const promiseApi = typeof browser !== "undefined";
  const callbackCall = (fn, ...args) => promiseApi
    ? Promise.resolve(fn(...args))
    : new Promise((resolve, reject) => {
      fn(...args, (value) => {
        const err = api.runtime.lastError;
        if (err) reject(new Error(err.message)); else resolve(value);
      });
    });
  const storageGet = (keys) => callbackCall(api.storage.local.get.bind(api.storage.local), keys);
  const storageSet = (values) => callbackCall(api.storage.local.set.bind(api.storage.local), values);

  // The MV3 worker can be stopped between pages of a form; keep the opened-tab list in session storage.
  const sessionStore = api.storage && api.storage.session;
  let openedLoaded = false;
  async function loadOpenedTabs() {
    if (openedLoaded || !sessionStore) return;
    openedLoaded = true;
    try {
      const saved = await callbackCall(sessionStore.get.bind(sessionStore), ["openedTabs"]);
      for (const id of (saved && saved.openedTabs) || []) if (Number.isInteger(id)) state.openedTabs.add(id);
    } catch (_) { /* session storage unavailable: in-memory only */ }
  }
  async function saveOpenedTabs() {
    if (!sessionStore) return;
    try { await callbackCall(sessionStore.set.bind(sessionStore), { openedTabs: Array.from(state.openedTabs) }); } catch (_) { }
  }

  function normaliseBase(raw) {
    let url;
    try { url = new URL(raw || DEFAULT_BASE); } catch (_) { throw new Error("Enter a valid loopback URL."); }
    if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" || url.username || url.password || url.search || url.hash) {
      throw new Error("The bridge URL must use http://127.0.0.1 and cannot point to another host.");
    }
    return url.origin;
  }

  async function settings() {
    const saved = await storageGet(["bridgeUrl", "token", "enabled", "paused"]);
    state.enabled = saved.enabled === true;
    state.paused = saved.paused === true;
    return { base: normaliseBase(saved.bridgeUrl || DEFAULT_BASE), token: saved.token || "" };
  }

  async function bridge(path, options = {}) {
    const cfg = await settings();
    if (!cfg.token) throw new Error("Set the bridge token in the popup.");
    const response = await fetch(cfg.base + path, {
      method: options.method || "GET",
      headers: { Authorization: `Bearer ${cfg.token}`, ...(options.body ? { "Content-Type": "application/json" } : {}) },
      body: options.body ? JSON.stringify(options.body) : undefined,
      cache: "no-store"
    });
    if (!response.ok) throw new Error((await response.text()) || `Bridge returned ${response.status}`);
    return response.status === 204 ? {} : response.json();
  }

  async function activeTab() {
    const tabs = await callbackCall(api.tabs.query.bind(api.tabs), { active: true, lastFocusedWindow: true });
    return tabs && tabs[0];
  }

  async function sendTabToBridge(tab) {
    if (!tab || !Number.isInteger(tab.id)) throw new Error("No active tab is available.");
    let url;
    try { url = new URL(tab.url || ""); } catch (_) { throw new Error("This browser page cannot be shared with Legwork."); }
    if (!/^https?:$/.test(url.protocol)) throw new Error("Only HTTP(S) pages can be shared with Legwork.");
    return bridge("/ext/context", { method: "POST", body: { tab_id: tab.id, url: url.href, title: tab.title || "" } });
  }

  async function contentCommand(tabId, action, params = {}) {
    const result = await callbackCall(api.tabs.sendMessage.bind(api.tabs), tabId, { type: "legwork-command", action, params });
    return result || { ok: false, error: "No response from the page." };
  }

  async function execute(command) {
    // Opened-tab list first: a restarted worker must know its tabs before any command runs.
    await loadOpenedTabs();
    const action = command.action;
    const params = command.params || {};
    if (action === "ping") return { ok: true, browser: api.runtime.getManifest().name, version: api.runtime.getManifest().version };
    if (action === "list_tabs") {
      const tabs = await callbackCall(api.tabs.query.bind(api.tabs), {});
      return { ok: true, tabs: tabs.map(({ id, title, url, active }) => ({ id, title, url, active })) };
    }
    if (action === "open_tab") {
      await loadOpenedTabs();
      const url = new URL(String(params.url || ""));
      if (!/^https?:$/.test(url.protocol)) return { ok: false, error: "Only HTTP(S) tabs can be opened." };
      // Background by default (advert reads); the form-fill flow asks for a visible tab so the person sees it.
      const active = params.active === true;
      const tab = await callbackCall(api.tabs.create.bind(api.tabs), { url: url.href, active });
      if (Number.isInteger(tab.id)) { state.openedTabs.add(tab.id); await saveOpenedTabs(); }
      return { ok: true, tab: { id: tab.id, title: tab.title || "", url: tab.url || url.href } };
    }
    if (action === "wait_tab" || action === "close_tab") await loadOpenedTabs();
    if (action === "wait_tab") {
      const tabId = Number.isInteger(params.tab_id) ? params.tab_id : null;
      if (!Number.isInteger(tabId) || !state.openedTabs.has(tabId)) return { ok: false, error: "unknown_tab" };
      const timeoutMs = Math.max(0, Math.min(Number(params.timeout_ms) || 15000, 15000));
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        try {
          const tab = await callbackCall(api.tabs.get.bind(api.tabs), tabId);
          if (!tab || tab.status === "complete") return { ok: true, tab_id: tabId };
        } catch (_) { return { ok: false, error: "tab_closed" }; }
        await new Promise(resolve => setTimeout(resolve, 150));
      }
      return { ok: false, error: "load_timeout" };
    }
    if (action === "close_tab") {
      const tabId = Number.isInteger(params.tab_id) ? params.tab_id : null;
      if (!Number.isInteger(tabId) || !state.openedTabs.has(tabId)) return { ok: false, error: "unknown_tab" };
      await callbackCall(api.tabs.remove.bind(api.tabs), tabId);
      state.openedTabs.delete(tabId);
      await saveOpenedTabs();
      return { ok: true, tab_id: tabId };
    }
    if (["inspect_form", "fill_fields", "attach_file", "highlight_submit"].includes(action)) {
      // Form actions only ever target a tab this extension opened for Legwork, never any other tab.
      await loadOpenedTabs();
      if (!Number.isInteger(params.tab_id) || !state.openedTabs.has(params.tab_id)) return { ok: false, error: "unknown_tab" };
      return contentCommand(params.tab_id, action, params);
    }
    const tabId = Number.isInteger(params.tab_id) ? params.tab_id : (await activeTab())?.id;
    if (!Number.isInteger(tabId)) return { ok: false, error: "No target tab." };
    if (!["read_page", "inspect_form", "fill_fields", "attach_file", "highlight_submit"].includes(action)) {
      return { ok: false, error: "Unsupported action." };
    }
    return contentCommand(tabId, action, params);
  }

  async function pollOnce() {
    if (!state.enabled || state.polling) return;
    if (state.paused) {
      try {
        const cfg = await settings();
        if (cfg.token) {
          const manifest = api.runtime.getManifest();
          const query = `?wait=0&browser=${encodeURIComponent(manifest.name)}&version=${encodeURIComponent(manifest.version)}&paused=1`;
          await bridge(`/ext/poll${query}`);
        }
      } catch (_) { /* a paused bridge may be disconnected */ }
      return;
    }
    state.polling = true;
    try {
      const manifest = api.runtime.getManifest();
      const response = await bridge(`/ext/poll?wait=1&browser=${encodeURIComponent(manifest.name)}&version=${encodeURIComponent(manifest.version)}&paused=0`);
      if (response && response.command) {
        const cmd = response.command;
        let result;
        try { result = await execute(cmd); }
        catch (error) { result = { ok: false, error: String(error && error.message || error) }; }
        await bridge("/ext/result", { method: "POST", body: { cmd_id: cmd.id, result } });
      }
      state.lastHeartbeat = Date.now();
    } catch (_) {
      // Connection errors are surfaced in popup status; the polling loop remains resilient.
    } finally {
      state.polling = false;
    }
  }

  async function nativeHandshake() {
    if (!api.runtime.connectNative || !(api.runtime.getManifest().permissions || []).includes("nativeMessaging")) return false;
    const saved = await storageGet(["token"]);
    if (saved && saved.token) return false;   // already paired: no native handshake needed
    return new Promise(resolve => {
      let port;
      try { port = api.runtime.connectNative(NATIVE_HOST); } catch (_) { resolve(false); return; }
      const timer = setTimeout(() => { try { port.disconnect(); } catch (_) {} resolve(false); }, 2500);
      port.onMessage.addListener(async message => {
        clearTimeout(timer);
        if (!message || message.type !== "hello" || !message.base || !message.token) { try { port.disconnect(); } catch (_) {} resolve(false); return; }
        try {
          const base = normaliseBase(message.base);
          await storageSet({ bridgeUrl: base, token: String(message.token), enabled: true });
          state.enabled = true;
          try { port.disconnect(); } catch (_) {}
          resolve(true);
        } catch (_) { try { port.disconnect(); } catch (_) {} resolve(false); }
      });
      port.onDisconnect.addListener(() => {
        // Reading lastError marks it handled (a missing native host is normal) - no "Unchecked runtime.lastError".
        void (api.runtime.lastError && api.runtime.lastError.message);
        clearTimeout(timer); resolve(false);
      });
      port.postMessage({ type: "hello" });
    });
  }

  async function startLoop() {
    await settings();
    if (!state.enabled) await nativeHandshake();
    if (!state.timer) state.timer = setInterval(pollOnce, POLL_INTERVAL_MS);
    pollOnce();
  }

  async function setEnabled(enabled) {
    state.enabled = enabled;
    await storageSet({ enabled });
    if (enabled) await startLoop();
  }

  async function setPaused(paused) {
    state.paused = paused;
    await storageSet({ paused });
    const cfg = await settings();
    if (cfg.token) {
      await bridge("/ext/control", { method: "POST", body: { paused } });
    }
  }

  // Chrome now defines `browser` too, so never gate the Chromium path on it.
  let lastPairCode = "";
  api.runtime.onMessageExternal && api.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
    (async () => {
      if (message?.type !== "legwork-pair-start" || !sender?.tab?.url || !/^[0-9a-f]{32}$/.test(String(message.code || "")) || !/^[0-9a-f]{64}$/.test(String(message.session || ""))) return { ok: false, error: "Unsupported external message." }
      const senderUrl = new URL(sender.tab.url);
      if (senderUrl.protocol !== "http:" || senderUrl.hostname !== "127.0.0.1" || !senderUrl.port || senderUrl.origin !== message.base) return { ok: false, error: "Pairing request must come from the Legwork page on this computer." };
      if (lastPairCode === message.code) return { ok: true };   // same request also arrived via the page script
      lastPairCode = message.code;
      await storageSet({ pendingPair: { code: message.code, base: message.base, at: Date.now() } });
      await callbackCall(api.tabs.create.bind(api.tabs), { url: api.runtime.getURL("pair.html"), active: true });
      return { ok: true };
    })().then(sendResponse).catch(error => sendResponse({ ok: false, error: String(error.message || error) }));
    return true;
  });

  api.runtime.onInstalled.addListener(() => { startLoop(); });
  api.runtime.onStartup && api.runtime.onStartup.addListener(() => { startLoop(); });
  api.runtime.onMessage.addListener((message, sender, sendResponse) => {
    (async () => {
      if (message?.type === "legwork-connect") {
        const base = normaliseBase(message.bridgeUrl || DEFAULT_BASE);
        await storageSet({ bridgeUrl: base, token: String(message.token || ""), enabled: true });
        await setEnabled(true);
        return bridge("/ext/status");
      }
      if (message?.type === "legwork-pair-request") {
        const requestUrl = sender?.url || "";
        if (!requestUrl.startsWith(api.runtime.getURL("pair.html"))) return { ok: false, error: "Confirm pairing in the Legwork extension page." };
        const saved = await storageGet(["pendingPair"]); const pending = saved.pendingPair;
        if (!pending || Date.now() - pending.at > 120000) return { ok: false, error: "Pairing request expired. Start again in Legwork." };
        const base = normaliseBase(pending.base);
        const response = await fetch(base + "/ext/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: pending.code }), cache: "no-store" });
        const result = await response.json();
        if (!response.ok || !result.ok || !result.token) return { ok: false, error: "Pairing code expired or already used." };
        await storageSet({ bridgeUrl: base, token: result.token, enabled: true, pendingPair: null });
        state.enabled = true; if (!state.timer) state.timer = setInterval(pollOnce, POLL_INTERVAL_MS); pollOnce();
        return { ok: true };
      }
      if (message?.type === "legwork-pair-start" && sender?.tab?.url && /^[0-9a-f]{32}$/.test(String(message.code || "")) && /^[0-9a-f]{64}$/.test(String(message.session || ""))) {
        const senderUrl = new URL(sender.tab.url);
        if (senderUrl.protocol !== "http:" || senderUrl.hostname !== "127.0.0.1" || !senderUrl.port || senderUrl.origin !== message.base) return { ok: false, error: "Pairing request must come from the Legwork page on this computer." };
        if (lastPairCode === message.code) return { ok: true };
        lastPairCode = message.code;
        await storageSet({ pendingPair: { code: message.code, base: message.base, at: Date.now() } });
        const url = api.runtime.getURL("pair.html");
        await callbackCall(api.tabs.create.bind(api.tabs), { url, active: true });
        return { ok: true };
      }
      if (message?.type === "legwork-test") return bridge("/ext/status");
      if (message?.type === "legwork-pause") { await setPaused(true); return { ok: true, paused: true }; }
      if (message?.type === "legwork-resume") { await setPaused(false); return { ok: true, paused: false }; }
      if (message?.type === "legwork-toggle") { await setEnabled(message.enabled === true); return { ok: true, enabled: state.enabled }; }
      if (message?.type === "legwork-send-tab") return sendTabToBridge(await activeTab());
      if (message?.type === "legwork-popup-state") {
        const cfg = await settings();
        return { enabled: state.enabled, paused: state.paused, lastHeartbeat: state.lastHeartbeat, bridgeUrl: cfg.base, hasToken: !!cfg.token };   // never hand the token to the popup
      }
      return { ok: false, error: "Unknown message." };
    })().then(sendResponse).catch((error) => sendResponse({ ok: false, error: String(error.message || error) }));
    return true;
  });

  startLoop();
})();
