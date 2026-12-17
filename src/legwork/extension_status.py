"""Single source of truth for browser companion store approval and extension identities."""
from __future__ import annotations

import os
import re

from . import paths

BROWSERS = ("chrome", "edge", "firefox", "opera")
COMING_SOON = "Browser companion — coming soon (in store review)"
ID_RE = re.compile(r"^[A-Za-z0-9@._-]{1,128}$")
URL_RE = re.compile(r"^https://[^\s<>\"']+$", re.IGNORECASE)


def extension_status() -> dict:
    """Return safe, packaged store metadata; empty links stay unavailable by default."""
    try:
        import json

        raw = json.loads(paths.read_resource_text("extension_stores.json"))
    except (OSError, ValueError, TypeError):
        raw = {}
    configured = raw.get("stores", {}) if isinstance(raw, dict) else {}
    stores = {}
    for browser in BROWSERS:
        value = configured.get(browser, {}) if isinstance(configured, dict) else {}
        value = value if isinstance(value, dict) else {}
        url = str(value.get("url") or "").strip()
        extension_id = str(value.get("extension_id") or "").strip()
        stores[browser] = {
            "url": url if URL_RE.fullmatch(url) else "",
            "extension_id": extension_id if ID_RE.fullmatch(extension_id) else "",
        }
    available = any(store["url"] for store in stores.values())
    if os.environ.get("LEGWORK_EXTENSION_PREVIEW") == "1":
        available = True
    return {"available": available, "stores": stores}


def extension_ids() -> dict[str, list[str]]:
    """Return Chromium origins and Firefox extension ids for dev plus configured stores."""
    status = extension_status()
    chrome_ids = {"gelaolbbjlbojnikfoakapmnddngfgif"}
    firefox_ids = {"companion@legwork.app"}
    for browser, store in status["stores"].items():
        extension_id = store["extension_id"]
        if not extension_id:
            continue
        if browser == "firefox":
            firefox_ids.add(extension_id)
        else:
            chrome_ids.add(extension_id)
    return {
        "chromium_origins": [f"chrome-extension://{item}/" for item in sorted(chrome_ids)],
        "firefox_ids": sorted(firefox_ids),
    }


def safe_store_url(value: str) -> str:
    """Escape and validate a store URL before using it in page markup."""
    from html import escape

    url = str(value or "")
    return escape(url, quote=True) if URL_RE.fullmatch(url) else ""
