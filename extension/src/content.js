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
  const isChoice = (el) => el instanceof HTMLInputElement && ["radio", "checkbox"].includes(el.type.toLowerCase());
  function selectorFor(el) {
    if (el.id) return `#${CSS.escape(el.id)}`;
    // Each radio/checkbox option needs its own selector, or only the first option of a group could be set.
    if (isChoice(el) && el.getAttribute("name")) {
      return `input[type="${el.type.toLowerCase()}"][name="${CSS.escape(el.getAttribute("name"))}"][value="${CSS.escape(el.getAttribute("value") || "on")}"]`;
    }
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
  // The question a radio/checkbox option answers: its labels only say "Yes"/"No", so look at the group.
  function groupQuestion(el) {
    const text = (node) => (node && (node.innerText || node.textContent) || "").replace(/\s+/g, " ").trim().slice(0, 300);
    const fieldset = el.closest("fieldset");
    const legend = fieldset && fieldset.querySelector("legend");
    if (text(legend)) return text(legend);
    const group = el.closest('[role="radiogroup"], [role="group"]');
    if (group) {
      const ids = (group.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean)
        .map((id) => text(document.getElementById(id))).filter(Boolean);
      if (ids.length) return ids.join(" ");
      if (group.getAttribute("aria-label")) return group.getAttribute("aria-label").trim().slice(0, 300);
    }
    // Otherwise only a plain <label> (no `for`) placed right before the group's container counts; anything
    // looser could pick up a neighbouring question, so the option is left for the person instead.
    const name = el.getAttribute("name");
    let container = el.parentElement;
    if (name) {
      const members = Array.from(document.querySelectorAll(`input[name="${CSS.escape(name)}"]`));
      for (let depth = 0; container && depth < 6 && !members.every((m) => container.contains(m)); depth += 1) {
        container = container.parentElement;
      }
      if (!container || !members.every((m) => container.contains(m))) return "";
    }
    const prev = container && container.previousElementSibling;
    if (prev && prev.localName === "label" && !prev.htmlFor && !prev.querySelector("input, select, textarea")) return text(prev);
    return "";
  }
  function readPage() {
    const clone = document.body ? document.body.cloneNode(true) : document.documentElement.cloneNode(true);
    clone.querySelectorAll("script, style, noscript, svg, iframe, canvas, input, textarea, select, button").forEach((el) => el.remove());
    return { ok: true, url: location.href, title: document.title, text: (clone.innerText || clone.textContent || "").replace(/\n{3,}/g, "\n\n").trim().slice(0, MAX_PAGE_CHARS) };
  }
  const isFileInput = (el) => el instanceof HTMLInputElement && el.type.toLowerCase() === "file";
  function inspectForm() {
    // File inputs are listed even when hidden: many application systems hide the real input behind a drop zone.
    const fields = Array.from(document.querySelectorAll("input, textarea, select"))
      .filter((el) => (isVisible(el) || isFileInput(el)) && !isPassword(el)).map((el) => ({
      label: fieldLabel(el), tag: el.localName, type: el.type || el.localName,
      name: el.name || "", selector: selectorFor(el), required: Boolean(el.required),
      question: isChoice(el) ? groupQuestion(el) : "",
      accept: isFileInput(el) ? (el.getAttribute("accept") || "") : "",
      options: el instanceof HTMLSelectElement ? Array.from(el.options).filter((o) => !o.disabled).map((o) => ({ label: o.text.trim(), value: o.value })) : []
    }));
    return { ok: true, url: location.href, fields };
  }
  const ATTACH_EXT = [".pdf", ".docx", ".doc", ".txt"];
  const ATTACH_MIME = ["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/msword", "text/plain"];
  const MAX_ATTACH_BYTES = 5 * 1024 * 1024;
  function acceptAllows(accept, filename, mime) {
    const rules = String(accept || "").split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
    if (!rules.length) return true;
    const name = filename.toLowerCase();
    return rules.some((rule) => rule.startsWith(".") ? name.endsWith(rule)
      : rule.endsWith("/*") ? mime.startsWith(rule.slice(0, -1)) : rule === mime);
  }
  // Puts a file Legwork generated (the tailored CV / cover letter) into a file input. Never clicks anything.
  function attachFile(params) {
    const selector = String(params.selector || "");
    const filename = String(params.filename || "");
    const mime = String(params.mime || "").toLowerCase();
    let el;
    try { el = selector ? document.querySelector(selector) : null; } catch (_) { el = null; }
    if (!isFileInput(el)) return { ok: false, selector, error: "not_a_file_input" };
    if (isSubmitLike(el)) return { ok: false, selector, blocked: "human_submit_required" };
    if (/[\/]/.test(filename) || !ATTACH_EXT.some((ext) => filename.toLowerCase().endsWith(ext))) return { ok: false, selector, error: "bad_filename" };
    if (!ATTACH_MIME.includes(mime)) return { ok: false, selector, error: "bad_mime" };
    if (!acceptAllows(el.getAttribute("accept"), filename, mime)) return { ok: false, selector, error: "accept_mismatch", accept: el.getAttribute("accept") || "" };
    let bytes;
    try {
      const raw = atob(String(params.data_b64 || ""));
      bytes = new Uint8Array(raw.length);
      for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
    } catch (_) { return { ok: false, selector, error: "bad_data" }; }
    if (!bytes.length || bytes.length > MAX_ATTACH_BYTES) return { ok: false, selector, error: "bad_size" };
    const file = new File([bytes], filename, { type: mime });
    const transfer = new DataTransfer();
    transfer.items.add(file);
    el.files = transfer.files;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return { ok: true, selector, filename, size: bytes.length };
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
    const ALLOWED = ["read_page", "inspect_form", "fill_fields", "attach_file", "highlight_submit"];
    if (!ALLOWED.includes(action) && (["click", "submit", "click_submit"].includes(action.toLowerCase()) || NEVER_SUBMIT_RE.test(action))) {
      sendResponse({ ok: false, blocked: "human_submit_required" });
      return false;
    }
    let result;
    switch (action) {
      case "read_page": result = readPage(); break;
      case "inspect_form": result = inspectForm(); break;
      case "fill_fields": result = fillFields(params); break;
      case "attach_file": result = attachFile(params); break;
      case "highlight_submit": result = highlightSubmit(); break;
      default: result = { ok: false, error: "Unsupported content action." };
    }
    sendResponse(result);
    return false;
  });
})();
