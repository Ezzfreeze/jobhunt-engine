/* Firefox fallback: accept a pairing postMessage only from this page's exact origin. */
(() => {
  const api = typeof browser !== "undefined" ? browser : chrome;
  const expectedOrigin = location.origin;
  window.addEventListener("message", event => {
    if (event.source !== window || event.origin !== expectedOrigin || location.hostname !== "127.0.0.1" || location.protocol !== "http:" || !/^[0-9]{1,5}$/.test(location.port)) return;
    const data = event.data;
    if (!data || data.type !== "legwork-pair-start" || data.base !== expectedOrigin || !/^[0-9a-f]{32}$/.test(String(data.code || "")) || !/^[0-9a-f]{64}$/.test(String(data.session || ""))) return;
    const send = typeof browser !== "undefined" ? api.runtime.sendMessage({ type: "legwork-pair-start", code: data.code, base: data.base }) : new Promise(resolve => api.runtime.sendMessage({ type: "legwork-pair-start", code: data.code, base: data.base }, resolve));
    Promise.resolve(send).catch(() => {});
  });
})();
