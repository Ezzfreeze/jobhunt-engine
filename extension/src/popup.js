const api = typeof browser !== "undefined" ? browser : chrome;
const send = (message) => typeof browser !== "undefined"
  ? browser.runtime.sendMessage(message)
  : new Promise((resolve, reject) => api.runtime.sendMessage(message, (response) => {
    const error = api.runtime.lastError;
    if (error) reject(new Error(error.message)); else resolve(response);
  }));
const $ = (id) => document.getElementById(id);
const DEFAULT_BASE = "http://127.0.0.1:8765";
let base = DEFAULT_BASE;
let paused = false;

function note(text, isError = false) {
  $("note").textContent = text || "";
  $("note").classList.toggle("error", isError);
}

function render({ connected, paused: isPaused, model, hasToken }) {
  paused = !!isPaused;
  const dot = $("status-dot");
  dot.className = "status-dot" + (connected ? (paused ? " paused" : " connected") : "");
  if (connected && paused) {
    $("connection-label").textContent = "Paused";
    $("status-detail").textContent = "Legwork won't use this browser until you resume.";
  } else if (connected) {
    $("connection-label").textContent = "Connected to Legwork";
    $("status-detail").textContent = model
      ? `Reads adverts and fills forms in this browser using ${model}.`
      : "Reads adverts and fills forms in this browser.";
  } else {
    $("connection-label").textContent = "Not connected";
    $("status-detail").textContent = hasToken
      ? "Legwork isn't responding. Is the Legwork app running on this computer?"
      : "Connect this browser to the Legwork app on this computer.";
  }
  $("pause-button").textContent = paused ? "Resume" : "Pause";
  $("connected-actions").hidden = !connected;
  $("disconnected-actions").hidden = connected;
}

async function refresh() {
  const state = await send({ type: "legwork-popup-state" });
  base = (state && state.bridgeUrl) || DEFAULT_BASE;
  $("bridge-url").value = state && state.bridgeUrl ? state.bridgeUrl : "";
  let status = { connected: false };
  if (state && state.hasToken) {
    try { status = await send({ type: "legwork-test" }) || status; } catch (_) { /* shown as not connected */ }
  }
  const connected = status.ok !== false && status.connected === true;
  render({ connected, paused: state && state.paused, model: status.active_model, hasToken: state && state.hasToken });
}

function openLegwork(path) {
  api.tabs.create({ url: base + path, active: true });
  window.close();
}

$("connect-button").addEventListener("click", () => openLegwork("/connect-browser"));
$("open-button").addEventListener("click", () => openLegwork("/"));

$("pause-button").addEventListener("click", async () => {
  try {
    const response = await send({ type: paused ? "legwork-resume" : "legwork-pause" });
    note(response && response.paused ? "Paused." : "Resumed.");
    await refresh();
  } catch (error) { note(error.message || "Couldn't change that.", true); }
});

$("send-tab-button").addEventListener("click", async () => {
  try {
    const response = await send({ type: "legwork-send-tab" });
    if (response && response.ok === false) throw new Error(response.error || "Couldn't send this page.");
    note("Sent to Legwork.");
  } catch (error) { note(error.message || "Couldn't send this page.", true); }
});

$("connection-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  note("Connecting…");
  try {
    const status = await send({ type: "legwork-connect", bridgeUrl: $("bridge-url").value.trim(), token: $("token").value.trim() });
    if (status && status.ok === false && status.error) throw new Error(status.error);
    $("token").value = "";
    note(status && status.connected ? "Connected." : "Saved. Waiting for Legwork to answer…");
    await refresh();
  } catch (error) { note(error.message || "Couldn't connect.", true); }
});

$("test-button").addEventListener("click", async () => {
  note("Checking…");
  try {
    const status = await send({ type: "legwork-test" });
    if (status && status.ok === false && status.error) throw new Error(status.error);
    note(status && status.connected ? "Legwork answered. All good." : "Legwork answered but the browser isn't connected yet.");
    await refresh();
  } catch (error) { note(error.message || "Legwork didn't answer.", true); }
});

refresh().catch(() => render({ connected: false }));
