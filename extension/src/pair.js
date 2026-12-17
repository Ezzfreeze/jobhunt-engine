/* Explicit confirmation page for dashboard-initiated extension pairing. */
(() => {
  const api = typeof browser !== "undefined" ? browser : chrome;
  const note = document.getElementById("pair-note");
  const rawBase = "http://127.0.0.1";
  const senderIsNotExtension = () => !location.href.startsWith(api.runtime.getURL("pair.html"));
  document.getElementById("pair-origin").textContent = "Legwork on this computer";
  const invoke = (fn, ...args) => typeof browser !== "undefined" ? Promise.resolve(fn(...args)) : new Promise((resolve, reject) => fn(...args, value => {
    const err = api.runtime.lastError; if (err) reject(new Error(err.message)); else resolve(value);
  }));
  document.getElementById("no-button").addEventListener("click", () => { note.textContent = "Connection declined."; });
  document.getElementById("yes-button").addEventListener("click", async event => {
    const button = event.currentTarget; button.disabled = true; note.textContent = "Connecting to your local Legwork…";
    try {
      if (senderIsNotExtension()) throw new Error("Open this confirmation from the Legwork browser extension.");
      const pending = await invoke(api.storage.local.get.bind(api.storage.local), ["pendingPair"]);
      const request = pending.pendingPair;
      if (!request || Date.now() - request.at > 120000) throw new Error("Pairing request expired. Start again in Legwork.");
      const base = new URL(request.base);
      if (base.protocol !== "http:" || base.hostname !== "127.0.0.1" || base.username || base.password || base.search || base.hash) throw new Error("Only a local Legwork address is allowed.");
      const status = await new Promise((resolve, reject) => {
        if (typeof browser !== "undefined") {
          browser.runtime.sendMessage({ type: "legwork-pair-request" }).then(resolve, reject);
          return;
        }
        api.runtime.sendMessage({ type: "legwork-pair-request" }, response => {
          const error = api.runtime.lastError; if (error) reject(new Error(error.message)); else resolve(response);
        });
      });
      if (!status || status.ok === false) throw new Error(status?.error || "The pairing code expired or was already used.");
      note.textContent = "Connected. You can close this tab.";
    } catch (error) { note.textContent = error.message || "Could not connect."; button.disabled = false; }
  });
})();
