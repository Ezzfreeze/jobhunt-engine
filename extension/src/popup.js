const api = typeof browser !== "undefined" ? browser : chrome;
const send = (message) => typeof browser !== "undefined"
  ? browser.runtime.sendMessage(message)
  : new Promise((resolve, reject) => api.runtime.sendMessage(message, (response) => {
    const error = api.runtime.lastError;
    if (error) reject(new Error(error.message)); else resolve(response);
  }));
const $ = (id) => document.getElementById(id);
const form = $("connection-form");
const urlInput = $("bridge-url");
const tokenInput = $("token");
const DEFAULT_BRIDGE_URL = "";
const note = $("note");

function showMessage(text, isError = false) {
  note.textContent = text;
  note.classList.toggle("error", isError);
}
function setStatus(status, connected = true) {
  const dot = $("status-dot");
  dot.className = "status-dot" + (status.paused ? " paused" : connected ? " connected" : "");
  $("connection-label").textContent = status.paused ? "Connection paused" : connected ? "Connected to Legwork" : "Not connected";
  const model = status.active_model || status.activeModel || status.model || "Legwork AI model";
  $("model-label").textContent = connected ? `Active model: ${model}` : "Connect to your local Legwork bridge.";
  $("pause-button").textContent = status.paused ? "Resume" : "Pause";
}
async function refreshStatus() {
  const state = await send({ type: "legwork-popup-state" });
  if (state?.ok === false && state.error) throw new Error(state.error);
  urlInput.value = state.bridgeUrl || DEFAULT_BRIDGE_URL;
  tokenInput.value = "";
  tokenInput.readOnly = false;
  $("pause-button").disabled = !state.enabled;
  $("pause-button").textContent = state.paused ? "Resume" : "Pause";
  try {
    const status = state.token ? await send({ type: "legwork-test" }) : { connected: false };
    const connected = status?.ok !== false && status?.connected === true;
    setStatus({ ...status, paused: state.paused }, connected);
    if (!connected && state.token) showMessage("Token saved — waiting for the first heartbeat.");
  } catch (_) {
    setStatus({ paused: state.paused }, false);
  }
}
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showMessage("Connecting to your local Legwork bridge…");
  try {
    const status = await send({ type: "legwork-connect", bridgeUrl: urlInput.value.trim(), token: tokenInput.value.trim() });
    if (status?.ok === false && status.error) throw new Error(status.error);
    const connected = status?.connected === true;
    setStatus(status || {}, connected);
    showMessage(connected ? "Connected. Legwork will never submit an application." : "Token saved — waiting for the first heartbeat.");
  } catch (error) { showMessage(error.message || "Could not connect.", true); return; }
  refreshStatus().catch(() => {});
});
$("test-button").addEventListener("click", async () => {
  showMessage("Testing the local bridge…");
  try {
    const status = await send({ type: "legwork-test" });
    if (status?.ok === false && status.error) throw new Error(status.error);
    const connected = status?.ok !== false && status?.connected === true;
    setStatus(status || {}, connected);
    showMessage(connected ? "Bridge connection verified." : "Token is valid — waiting for the first heartbeat.");
  } catch (error) { showMessage(error.message || "Bridge test failed.", true); setStatus({}, false); }
});
$("pause-button").addEventListener("click", async () => {
  try {
    const paused = $("pause-button").textContent !== "Resume";
    const response = await send({ type: paused ? "legwork-pause" : "legwork-resume" });
    const status = await send({ type: "legwork-test" });
    setStatus({ paused: response.paused, ...status }, status?.ok !== false && status?.connected === true);
    showMessage(paused ? "Bridge polling paused." : "Bridge polling resumed.");
  } catch (error) { showMessage(error.message || "Could not change bridge state.", true); }
});
$("send-tab-button").addEventListener("click", async () => {
  try {
    const response = await send({ type: "legwork-send-tab" });
    if (response?.ok === false) throw new Error(response.error || "Could not send this tab.");
    showMessage("Current tab sent to Legwork.");
  } catch (error) { showMessage(error.message || "Could not send this tab.", true); }
});
refreshStatus().catch((error) => showMessage(error.message || "Bridge is not connected.", true));
