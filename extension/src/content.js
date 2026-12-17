/* Legwork Companion page-side extraction/fill helpers. No submit action exists here. */
(() => {
  const MAX_PAGE_CHARS = 30000;
  const NEVER_SUBMIT_RE = /(?:submit|send\s+application|apply\s+now|confirm\s+application|complete\s+application|finish\s+application|submit\s+application)/i;
  const PASSWORD_AUTOCOMPLETE_RE = /(?:^|\s)(?:current-password|new-password|password)(?:\s|$)/i;
  const isVisible = (el) => {
    if (!(el instanceof Element) || !el.isConnected) return false;
    const style = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== "none" && style.visibility !== "hidden" && Number(style.opacity) !== 0 && rect.width > 0 && rect.height > 0;
  };
  const isPassword = (el) => el instanceof HTMLInputElement && (
    el.type.toLowerCase() === "password" || /password/i.test(el.getAttribute("autocomplete") || "")
  );
  const isSubmitLike = (el) => {
    if (!(el instanceof Element)) return false;
    if (el.matches("form, button[type='submit'], input[type='submit']")) return true;
    const values = [el.textContent, el.getAttribute("aria-label"), el.getAttribute("value"), el.id, el.getAttribute("name")];
    return values.some((value) => value && NEVER_SUBMIT_RE.test(value.trim()));
  };
  function selectorFor(el) {
    if (el.id) return `#${CSS.escape(el.id)}`;
    const parts = [];
    let node = el;
    while (node && node.nodeType === Node.ELEMENT_NODE && parts.length < 6) {
      let part = node.localName;
      if (node.getAttribute("name")) part += `[name="${CSS.escape(node.getAttribute("name"))}"]`;
      else if (node.parentElement) {
        const siblings = Array.from(node.parentElement.children).filter((item) => item.localName === node.localName);
        if (siblings.length > 1) part += `:nth-of-type(${siblings.indexOf(node) + 1})`;
      }
      parts.unshift(part);
      if (node.id) { parts[0] = `#${CSS.escape(node.id)}`; break; }
      node = node.parentElement;
    }
    return parts.join(" > ");
  }
  function fieldLabel(el) {
    const labels = el.labels ? Array.from(el.labels).map((label) => label.innerText.trim()).filter(Boolean) : [];
    if (labels.length) return labels.join(" ");
    const aria = el.getAttribute("aria-label") || el.getAttribute("placeholder") || "";
    if (aria) return aria.trim();
    const labelledBy = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean)
      .map((id) => document.getElementById(id)?.innerText.trim()).filter(Boolean);
    if (labelledBy.length) return labelledBy.join(" ");
    return el.name || el.id || "";
  }
  function readPage() {
    const clone = document.body ? document.body.cloneNode(true) : document.documentElement.cloneNode(true);
    clone.querySelectorAll("script, style, noscript, svg, iframe, canvas, input, textarea, select, button").forEach((el) => el.remove());
    return { ok: true, url: location.href, title: document.title, text: (clone.innerText || clone.textContent || "").replace(/\n{3,}/g, "\n\n").trim().slice(0, MAX_PAGE_CHARS) };
  }
  function inspectForm() {
    const fields = Array.from(document.querySelectorAll("input, textarea, select")).filter((el) => isVisible(el) && !isPassword(el)).map((el) => ({
      label: fieldLabel(el), tag: el.localName, type: el.type || el.localName,
      name: el.name || "", selector: selectorFor(el),
      options: el instanceof HTMLSelectElement ? Array.from(el.options).filter((o) => !o.disabled).map((o) => ({ label: o.text.trim(), value: o.value })) : []
    }));
    return { ok: true, url: location.href, fields };
  }
  function fillFields(params) {
    const entries = Array.isArray(params.fields) ? params.fields : [];
    const filled = [], rejected = [];
    for (const entry of entries) {
      const selector = String(entry.selector || "");
      let el;
      try { el = selector ? document.querySelector(selector) : null; } catch (_) { el = null; }
      if (!el || !isVisible(el)) { rejected.push({ selector, reason: "field_not_found_or_visible" }); continue; }
      if (isPassword(el)) { rejected.push({ selector, reason: "password_field_forbidden" }); continue; }
      if (isSubmitLike(el)) { rejected.push({ selector, reason: "human_submit_required" }); continue; }
      if (!(el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement)) {
        rejected.push({ selector, reason: "unsupported_field" }); continue;
      }
      if (el instanceof HTMLInputElement && ["button", "submit", "image", "reset", "file", "hidden"].includes(el.type.toLowerCase())) {
        rejected.push({ selector, reason: "unsupported_input_type" }); continue;
      }
      if (el instanceof HTMLInputElement && ["checkbox", "radio"].includes(el.type.toLowerCase())) {
        el.checked = entry.value === true || entry.value === "true" || entry.value === 1 || entry.value === "1";
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
        filled.push({ selector, value: el.checked });
        continue;
      }
      const value = entry.value == null ? "" : String(entry.value);
      const setter = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const descriptor = Object.getOwnPropertyDescriptor(setter, "value");
      if (descriptor && descriptor.set) descriptor.set.call(el, value); else el.value = value;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      el.dispatchEvent(new Event("blur", { bubbles: false }));
      filled.push({ selector, value });
    }
    return { ok: rejected.length === 0, filled, rejected };
  }
  function highlightSubmit() {
    const candidates = Array.from(document.querySelectorAll("button, input[type='submit'], input[type='button'], [role='button'], a"))
      .filter((el) => isVisible(el) && isSubmitLike(el));
    if (!candidates.length) return { ok: false, error: "No Submit/Review button found." };
    const button = candidates.find((el) => NEVER_SUBMIT_RE.test([el.textContent, el.getAttribute("aria-label"), el.getAttribute("value"), el.id].filter(Boolean).join(" "))) || candidates[0];
    button.style.setProperty("outline", "3px solid #155540", "important");
    button.style.setProperty("outline-offset", "3px", "important");
    button.scrollIntoView({ behavior: "smooth", block: "center" });
    const old = document.getElementById("legwork-review-toast");
    if (old) old.remove();
    const toast = document.createElement("div");
    toast.id = "legwork-review-toast";
    toast.textContent = "Filled by Legwork — review every field and click Submit yourself.";
    Object.assign(toast.style, { position: "fixed", right: "20px", bottom: "20px", zIndex: "2147483647", maxWidth: "360px", padding: "14px 18px", borderRadius: "10px", background: "#155540", color: "#fff", font: "14px/1.4 system-ui, sans-serif", boxShadow: "0 4px 20px #0003" });
    document.documentElement.appendChild(toast);
    setTimeout(() => toast.remove(), 9000);
    return { ok: true, highlighted: true };
  }
  function blockedScheme() {
    return /^(?:chrome|edge|about|moz-extension|chrome-extension|file):/i.test(location.protocol + "//");
  }
  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message?.type !== "legwork-command") return false;
    if (blockedScheme()) { sendResponse({ ok: false, blocked: "unsupported_scheme" }); return false; }
    const params = message.params || {};
    const action = String(message.action || "");
    // Exact allowlist first: highlight_submit only outlines the button (never clicks), so it must not
    // trip the never-submit name guard. Every other action, including any submit-like name, is blocked.
    const ALLOWED = ["read_page", "inspect_form", "fill_fields", "highlight_submit"];
    if (!ALLOWED.includes(action) && (["click", "submit", "click_submit"].includes(action.toLowerCase()) || NEVER_SUBMIT_RE.test(action))) {
      sendResponse({ ok: false, blocked: "human_submit_required" });
      return false;
    }
    let result;
    switch (action) {
      case "read_page": result = readPage(); break;
      case "inspect_form": result = inspectForm(); break;
      case "fill_fields": result = fillFields(params); break;
      case "highlight_submit": result = highlightSubmit(); break;
      default: result = { ok: false, error: "Unsupported content action." };
    }
    sendResponse(result);
    return false;
  });
})();
