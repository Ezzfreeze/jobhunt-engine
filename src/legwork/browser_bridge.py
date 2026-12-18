"""Authenticated loopback bridge for the Legwork browser companion.

The bridge is deliberately independent of the dashboard and any AI provider. A future
integration can call ``read_url`` / ``inspect_form`` / ``fill_form`` / ``highlight_submit``
from whichever model/tool adapter Legwork has selected.
"""
from __future__ import annotations

import hmac
import json
import os
import queue
import re
import secrets
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import extension_status, paths

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
TOKEN_FILE = "ext_token"
MAX_BODY_BYTES = 1_000_000
MAX_WAIT_SECONDS = 25.0
MAX_PAGE_CHARS = 30_000
ALLOWED_ACTIONS = frozenset({
    "ping", "list_tabs", "open_tab", "wait_tab", "close_tab", "read_page", "inspect_form", "fill_fields", "attach_file",
    "highlight_submit",
})
# Form actions are bound to tabs Legwork opened (open_tab); read_page may still read a tab the person shared.
TAB_BOUND_ACTIONS = frozenset({"inspect_form", "fill_fields", "attach_file", "highlight_submit"})
# attach_file: only documents Legwork generated (CV / cover letter); the content script checks these again.
ATTACH_EXTENSIONS = frozenset({".pdf", ".docx", ".doc", ".txt"})
ATTACH_MIMES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".txt": "text/plain",
}
# The file travels bridge -> extension inside the poll response (base64, ~4/3 bigger); the extension's reply is
# a few bytes, so MAX_BODY_BYTES (extension -> bridge) is unaffected. Keep uploads modest.
MAX_ATTACH_BYTES = 5 * 1024 * 1024
FORBIDDEN_SUBMIT_RE = re.compile(
    r"(?:submit|send\s+application|apply\s+now|confirm\s+application|"
    r"complete\s+application|finish\s+application|submit\s+application)", re.IGNORECASE
)
PASSWORD_RE = re.compile(r"(?:^|[\s_-])(?:current-password|new-password|password)(?:$|[\s_-])", re.IGNORECASE)
BLOCKED_SCHEMES = frozenset({
    "chrome", "edge", "about", "moz-extension", "chrome-extension", "file",
})

_lock = threading.RLock()
_commands: queue.Queue[dict[str, Any]] = queue.Queue()
_pending: dict[str, dict[str, Any]] = {}
_last_heartbeat: dict[str, Any] = {}
_latest_context: dict[str, Any] | None = None
_token_cache: tuple[str, str] | None = None
_active_model: str | None = None
_opened_tabs: set[int] = set()
_companion_paused = False
_pairing_codes: dict[str, dict[str, Any]] = {}
_PAIR_CODE_TTL = 120.0


def create_pairing_code(now: float | None = None, session: str | None = None) -> tuple[str, str]:
    """Create a random, single-use pairing code and an opaque status session."""
    timestamp = time.monotonic() if now is None else float(now)
    session = session or secrets.token_hex(32)
    if not re.fullmatch(r"[0-9a-f]{64}", str(session)):
        raise ValueError("invalid pairing session")
    code = secrets.token_hex(16)
    with _lock:
        for old, item in list(_pairing_codes.items()):
            if timestamp >= item["expires"]:
                _pairing_codes.pop(old, None)
        _pairing_codes[code] = {"session": session, "expires": timestamp + _PAIR_CODE_TTL, "paired": False}
    return code, session


def pairing_status(session: str, now: float | None = None) -> bool:
    timestamp = time.monotonic() if now is None else float(now)
    with _lock:
        for code, item in list(_pairing_codes.items()):
            if timestamp >= item["expires"]:
                _pairing_codes.pop(code, None)
        item = _pairing_codes.get("status:" + str(session))
        return bool(item and item["session"] == session and item["paired"])


def _consume_pairing_code(code: str, now: float | None = None) -> bool:
    timestamp = time.monotonic() if now is None else float(now)
    if not isinstance(code, str) or not re.fullmatch(r"[0-9a-f]{32}", code):
        return False
    with _lock:
        item = _pairing_codes.get(code)
        if not item or timestamp >= item["expires"]:
            _pairing_codes.pop(code, None)
            return False
        item["paired"] = True
        _pairing_codes.pop(code, None)
        # Keep a status-only result separate from the consumed bearer credential.
        _pairing_codes["status:" + item["session"]] = {
            "session": item["session"], "expires": timestamp + _PAIR_CODE_TTL, "paired": True,
        }
        return True


def _allowed_extension_origin(origin: str) -> bool:
    """Allow configured Chromium identities and browser-assigned Firefox UUID origins."""
    ids = extension_status.extension_ids()
    return origin in {value.rstrip("/") for value in ids["chromium_origins"]} or bool(
        re.fullmatch(r"moz-extension://[A-Za-z0-9-]+", str(origin), re.IGNORECASE)
    )


def get_token() -> str:
    """Return the persistent 32-byte random bearer token (hex encoded)."""
    global _token_cache
    token_path = paths.data_dir() / TOKEN_FILE
    cache_key = str(token_path.resolve())
    with _lock:
        if _token_cache and _token_cache[0] == cache_key and token_path.is_file():
            return _token_cache[1]
        token_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            token = token_path.read_text(encoding="ascii").strip()
            if not re.fullmatch(r"[0-9a-f]{64}", token):
                raise ValueError("invalid token format")
        except (OSError, ValueError, UnicodeError):
            token = secrets.token_hex(32)
            temp_path = token_path.with_name(f".{TOKEN_FILE}.{secrets.token_hex(8)}.tmp")
            try:
                with temp_path.open("x", encoding="ascii") as stream:
                    stream.write(token + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    os.chmod(temp_path, 0o600)
                except OSError:
                    pass
                os.replace(temp_path, token_path)
            finally:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        _token_cache = (cache_key, token)
        return token


def verify_token(token: str | None) -> bool:
    """Constant-time validation for a supplied extension token."""
    return isinstance(token, str) and bool(token) and hmac.compare_digest(get_token(), token)


def set_paused(paused: bool) -> None:
    """Pause/resume extension polling and the dashboard's companion reader."""
    global _companion_paused
    with _lock:
        _companion_paused = bool(paused)


def status(active_model: str | None = None) -> dict[str, Any]:
    """Return local connection and selected-model metadata for the popup."""
    with _lock:
        heartbeat = dict(_last_heartbeat) if _last_heartbeat else None
        current_model = active_model if active_model is not None else _active_model
        paused = bool(_companion_paused or (heartbeat and heartbeat.get("paused")))
    connected = bool(heartbeat and time.time() - heartbeat.get("at", 0) < 45)
    result: dict[str, Any] = {
        "ok": True, "connected": connected, "paused": paused, "active_model": current_model,
        "browser": heartbeat.get("browser") if heartbeat else None,
        "version": heartbeat.get("version") if heartbeat else None,
        "last_heartbeat": heartbeat.get("at") if heartbeat else None,
    }
    return result


def _is_password_field(field: dict[str, Any]) -> bool:
    return str(field.get("type", "")).strip().lower() == "password" or "password" in str(
        field.get("autocomplete", "")
    ).lower()


def _field_is_forbidden_target(field: dict[str, Any]) -> bool:
    if str(field.get("type", "")).lower() == "submit":
        return True
    if str(field.get("tag", "")).lower() == "form":
        return True
    selector = str(field.get("selector", "")).strip().lower()
    if re.fullmatch(r"form(?:#[\w-]+|\.[-\w]+)*", selector):
        return True
    if str(field.get("tag", "")).lower() == "button" and str(field.get("type", "")).lower() == "submit":
        return True
    if str(field.get("tag", "")).lower() == "input" and str(field.get("type", "")).lower() == "submit":
        return True
    return any(FORBIDDEN_SUBMIT_RE.search(str(field.get(key, ""))) for key in (
        "selector", "name", "id", "label", "aria_label", "value", "text",
    ))


def _safe_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(str(url))
    except (TypeError, ValueError):
        return False
    return parsed.scheme.lower() not in BLOCKED_SCHEMES and parsed.scheme.lower() in {"http", "https"}


def _validate_command(action: str, params: dict[str, Any] | None) -> dict[str, Any]:
    if action not in ALLOWED_ACTIONS:
        action_text = action.lower().replace("_", " ").replace("-", " ")
        is_click_or_submit = action_text.startswith(("click", "submit"))
        is_submit_target = bool(FORBIDDEN_SUBMIT_RE.search(action_text))
        return {"ok": False, "blocked": "human_submit_required"} if is_click_or_submit or is_submit_target else {"ok": False, "error": "unsupported_action"}
    safe_params = dict(params or {})
    if action in {"read_page", "inspect_form", "fill_fields", "attach_file", "highlight_submit"}:
        target_url = safe_params.get("url")
        if target_url is not None and not _safe_url(str(target_url)):
            return {"ok": False, "blocked": "unsupported_scheme"}
    if action == "open_tab":
        if not _safe_url(str(safe_params.get("url", ""))):
            return {"ok": False, "blocked": "unsupported_scheme"}
    if action == "attach_file":
        problem = _attach_problem(safe_params)
        if problem:
            return {"ok": False, "error": problem}
    if action == "fill_fields":
        fields = safe_params.get("fields")
        if not isinstance(fields, list):
            return {"ok": False, "error": "fields_must_be_a_list"}
        for field in fields:
            if not isinstance(field, dict):
                return {"ok": False, "error": "invalid_field"}
            if _is_password_field(field):
                return {"ok": False, "blocked": "password_field_forbidden"}
            if _field_is_forbidden_target(field):
                return {"ok": False, "blocked": "human_submit_required"}
    return {"ok": True, "params": safe_params}


def _attach_problem(params: dict[str, Any]) -> str | None:
    """Why an attach_file command is refused, or None when it is acceptable."""
    import base64
    import binascii
    tab_id = params.get("tab_id")
    if not isinstance(tab_id, int) or isinstance(tab_id, bool):
        return "tab_id_required"
    selector = params.get("selector")
    if not isinstance(selector, str) or not selector.strip() or len(selector) > 1000:
        return "selector_required"
    if _field_is_forbidden_target({"selector": selector}):
        return "human_submit_required"
    filename = params.get("filename")
    if (not isinstance(filename, str) or not filename or len(filename) > 120 or "/" in filename or "\\" in filename
            or ".." in filename or ":" in filename or filename.startswith(".")):
        return "bad_filename"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ATTACH_EXTENSIONS:
        return "bad_filename"
    if params.get("mime") != ATTACH_MIMES[ext]:
        return "bad_mime"
    data = params.get("data_b64")
    if not isinstance(data, str) or not data or len(data) > (MAX_ATTACH_BYTES * 4) // 3 + 8:
        return "file_too_large" if isinstance(data, str) and data else "data_required"
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return "bad_data"
    if not raw or len(raw) > MAX_ATTACH_BYTES:
        return "file_too_large" if raw else "data_required"
    return None


def _sanitise_result(action: str, result: Any) -> Any:
    """Strip secrets and enforce Never-Submit on extension-returned structures too."""
    if not isinstance(result, dict):
        return result
    cleaned = dict(result)
    if action == "inspect_form":
        fields = cleaned.get("fields")
        if isinstance(fields, list):
            cleaned["fields"] = [
                {k: v for k, v in field.items() if k not in {"value", "current_value", "password", "autocomplete"}}
                for field in fields if isinstance(field, dict) and not _is_password_field(field)
            ]
    if action == "fill_fields":
        for key in ("filled", "rejected"):
            values = cleaned.get(key)
            if isinstance(values, list):
                cleaned[key] = [
                    item for item in values if not isinstance(item, dict)
                    or (not _is_password_field(item) and not _field_is_forbidden_target(item))
                ]
        rejected = cleaned.setdefault("rejected", [])
        if isinstance(rejected, list):
            rejected.extend({"selector": field.get("selector", ""), "reason": "password_field_forbidden"}
                            for field in result.get("filled", [])
                            if isinstance(field, dict) and _is_password_field(field))
        if any(isinstance(item, dict) and _field_is_forbidden_target(item) for item in result.get("filled", [])):
            return {"ok": False, "blocked": "human_submit_required"}
    if action == "read_page" and isinstance(cleaned.get("text"), str):
        cleaned["text"] = cleaned["text"][:MAX_PAGE_CHARS]
    return cleaned


def is_opened_tab(tab_id: Any) -> bool:
    """True for a tab id the companion opened for Legwork in this session."""
    if not isinstance(tab_id, int) or isinstance(tab_id, bool):
        return False
    with _lock:
        return tab_id in _opened_tabs


def enqueue_command(action: str, params: dict[str, Any] | None = None, timeout: float = 25.0) -> dict[str, Any]:
    """Queue an extension command and synchronously await its response."""
    params = dict(params or {})
    if action == "close_tab":
        tab_id = params.get("tab_id")
        if not isinstance(tab_id, int) or isinstance(tab_id, bool):
            return {"ok": False, "error": "unknown_tab"}
        with _lock:
            if tab_id not in _opened_tabs:
                return {"ok": False, "error": "unknown_tab"}
    validation = _validate_command(action, params)
    if not validation.get("ok"):
        return validation
    if action in TAB_BOUND_ACTIONS and not is_opened_tab(params.get("tab_id")):
        # form actions only ever target a tab Legwork itself opened (the extension enforces this too)
        return {"ok": False, "error": "unknown_tab"}
    cmd_id = uuid.uuid4().hex
    pending = {"id": cmd_id, "action": action, "params": validation["params"],
               "created": time.monotonic(), "event": threading.Event(), "result": None}
    with _lock:
        _pending[cmd_id] = pending
        _commands.put(pending)
    try:
        if not pending["event"].wait(max(0.0, min(float(timeout), 3600.0))):
            with _lock:
                _pending.pop(cmd_id, None)
            return {"ok": False, "error": "timeout", "cmd_id": cmd_id}
        result = pending.get("result")
        cleaned = _sanitise_result(action, result)
        with _lock:
            if action == "open_tab" and isinstance(cleaned, dict) and cleaned.get("ok"):
                tab = cleaned.get("tab") or {}
                tab_id = tab.get("id") if isinstance(tab, dict) else None
                if isinstance(tab_id, int) and not isinstance(tab_id, bool):
                    _opened_tabs.add(tab_id)
            elif action == "close_tab" and isinstance(cleaned, dict) and cleaned.get("ok"):
                _opened_tabs.discard(params["tab_id"])
        return cleaned
    finally:
        with _lock:
            _pending.pop(cmd_id, None)


def poll_next(wait: float = 0.0) -> dict[str, Any] | None:
    """Return the next queued command, optionally waiting for one to arrive."""
    deadline = time.monotonic() + max(0.0, min(float(wait), MAX_WAIT_SECONDS))
    while True:
        remaining = max(0.0, deadline - time.monotonic())
        try:
            item = _commands.get(timeout=remaining) if remaining else _commands.get_nowait()
        except queue.Empty:
            return None
        with _lock:
            if _pending.get(item["id"]) is not item or item["event"].is_set():
                continue
            return {"id": item["id"], "action": item["action"], "params": item["params"]}


def submit_result(cmd_id: str, result: Any) -> bool:
    """Complete a pending command; late or unknown IDs are ignored."""
    if not isinstance(result, (dict, list, str, int, float, bool, type(None))):
        result = {"ok": False, "error": "invalid_result"}
    with _lock:
        pending = _pending.get(str(cmd_id))
        if pending is None or pending["event"].is_set():
            return False
        pending["result"] = result
        pending["event"].set()
        return True


def record_heartbeat(browser_name: str, version: str, paused: bool = False) -> None:
    """Record the last browser extension poll and pause state for status reporting."""
    with _lock:
        _last_heartbeat.clear()
        _last_heartbeat.update(browser=str(browser_name)[:80], version=str(version)[:40],
                               paused=bool(paused), at=time.time())


def read_url(url: str, timeout: float = 25.0) -> dict[str, Any]:
    """Read a page already open in the companion browser by exact URL."""
    if not _safe_url(url):
        return {"ok": False, "blocked": "unsupported_scheme"}
    tabs = enqueue_command("list_tabs", timeout=timeout)
    if not tabs.get("ok"):
        return tabs
    tab = next((row for row in tabs.get("tabs", []) if row.get("url") == url), None)
    if not tab:
        return {"ok": False, "error": "url_not_open_in_browser"}
    return enqueue_command("read_page", {"tab_id": tab.get("id"), "url": url}, timeout=timeout)


def inspect_form(tab_id: int, timeout: float = 25.0) -> dict[str, Any]:
    return enqueue_command("inspect_form", {"tab_id": int(tab_id)}, timeout=timeout)


def fill_form(tab_id: int, fields: list[dict[str, Any]], timeout: float = 25.0) -> dict[str, Any]:
    return enqueue_command("fill_fields", {"tab_id": int(tab_id), "fields": fields}, timeout=timeout)


def attach_file(tab_id: int, selector: str, filename: str, mime: str, data_b64: str,
                timeout: float = 25.0) -> dict[str, Any]:
    return enqueue_command("attach_file", {"tab_id": int(tab_id), "selector": selector, "filename": filename,
                                           "mime": mime, "data_b64": data_b64}, timeout=timeout)


def highlight_submit(tab_id: int, timeout: float = 25.0) -> dict[str, Any]:
    return enqueue_command("highlight_submit", {"tab_id": int(tab_id)}, timeout=timeout)


def latest_context() -> dict[str, Any] | None:
    """Return the most recently shared tab descriptor, if one has been sent."""
    with _lock:
        return dict(_latest_context) if _latest_context else None


def _extract_token(headers: dict[str, Any]) -> str | None:
    normalised = {str(key).lower(): str(value) for key, value in (headers or {}).items()}
    auth = normalised.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return normalised.get("x-legwork-token")


def _decode_body(body: bytes | str | dict[str, Any] | None) -> dict[str, Any]:
    if body is None:
        return {}
    if isinstance(body, dict):
        return body
    raw = body.encode("utf-8") if isinstance(body, str) else bytes(body)
    if len(raw) > MAX_BODY_BYTES:
        raise ValueError("request_body_too_large")
    if not raw:
        return {}
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("json_object_required")
    return value


def pairing_entry_available() -> bool:
    return extension_status.extension_status()["available"]


def handle_http(method: str, path: str, headers: dict[str, Any] | None, body: bytes | str | dict[str, Any] | None,
                active_model: str | None = None, client_address: str = "127.0.0.1") -> tuple[int, dict[str, Any]]:
    """Handle a small authenticated HTTP API; returns an HTTP status and JSON body."""
    global _latest_context, _active_model
    if active_model is not None:
        with _lock:
            _active_model = str(active_model)[:160]
    method = str(method).upper()
    if client_address not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return 403, {"ok": False, "error": "loopback_client_required"}
    try:
        parsed = urllib.parse.urlsplit(str(path))
    except ValueError:
        return 400, {"ok": False, "error": "invalid_path"}
    route = parsed.path
    normalised_headers = {str(key).lower(): value for key, value in (headers or {}).items()}
    origin = str(normalised_headers.get("origin", ""))
    if not route.startswith("/ext/"):
        return 404, {"ok": False, "error": "not_found"}
    if method == "OPTIONS":
        requested_method = str(normalised_headers.get("access-control-request-method", "")).upper()
        if route == "/ext/pair" and requested_method != "POST":
            return 403, {"ok": False, "error": "preflight_method_forbidden"}
        if origin and not _allowed_extension_origin(origin):
            return 403, {"ok": False, "error": "origin_forbidden"}
        return 204, {"ok": True}
    if origin and not _allowed_extension_origin(origin):
        return 403, {"ok": False, "error": "origin_forbidden"}
    if route == "/ext/pair-code" and method == "GET":
        return 404, {"ok": False, "error": "not_found"}
    if route == "/ext/pair" and method == "POST":
        if not origin or not _allowed_extension_origin(origin):
            return 403, {"ok": False, "error": "extension_origin_required"}
        try:
            data = _decode_body(body)
        except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
            return 400, {"ok": False, "error": str(exc) or "invalid_json"}
        code = data.get("code")
        if not _consume_pairing_code(code):
            return 403, {"ok": False, "error": "invalid_or_expired_pairing_code"}
        return 200, {"ok": True, "token": get_token()}
    if route == "/ext/status":
        query = urllib.parse.parse_qs(parsed.query)
        if "session" in query and method == "GET":
            return 200, {"ok": True, "paired": pairing_status((query.get("session") or [""])[0])}
    if not verify_token(_extract_token(headers or {})):
        return 401, {"ok": False, "error": "unauthorized"}
    try:
        data = _decode_body(body)
    except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
        return 400, {"ok": False, "error": str(exc) or "invalid_json"}

    # Existing token-authenticated endpoints keep their bearer and loopback checks.
    if route == "/ext/status" and method == "GET":
        return 200, status(active_model)
    if route == "/ext/control" and method == "POST":
        global _companion_paused
        paused = data.get("paused")
        if not isinstance(paused, bool):
            return 400, {"ok": False, "error": "paused_boolean_required"}
        with _lock:
            _companion_paused = paused
        return 200, {"ok": True, "paused": paused}
    if route == "/ext/poll" and method == "GET":
        query = urllib.parse.parse_qs(parsed.query)
        extension_paused = query.get("paused", ["0"])[0] == "1"
        try:
            wait = float(query.get("wait", ["0"])[0])
        except (TypeError, ValueError):
            wait = 0.0
        with _lock:
            globally_paused = _companion_paused
        paused = extension_paused or globally_paused
        command = None if paused else poll_next(wait)
        browser_name = query.get("browser", ["unknown"])[0]
        version = query.get("version", [""])[0]
        record_heartbeat(str(browser_name), str(version), paused=paused)
        return 200, {"ok": True, "command": command}
    if route == "/ext/result" and method == "POST":
        cmd_id = data.get("cmd_id") or data.get("id")
        if not isinstance(cmd_id, str) or "result" not in data:
            return 400, {"ok": False, "error": "cmd_id_and_result_required"}
        if not submit_result(cmd_id, data["result"]):
            return 404, {"ok": False, "error": "unknown_or_expired_command"}
        return 200, {"ok": True}
    if route == "/ext/context" and method == "POST":
        tab_id = data.get("tab_id")
        url = str(data.get("url", ""))
        if not isinstance(tab_id, int) or isinstance(tab_id, bool) or not _safe_url(url):
            return 400, {"ok": False, "error": "valid_tab_and_http_url_required"}
        context = {"tab_id": tab_id, "url": url, "title": str(data.get("title", ""))[:500], "at": time.time()}
        with _lock:
            _latest_context = context
        return 200, {"ok": True, "context": context}
    return (405, {"ok": False, "error": "method_not_allowed"}) if route in {
        "/ext/status", "/ext/control", "/ext/poll", "/ext/result", "/ext/context",
    } else (404, {"ok": False, "error": "not_found"})


class BridgeRequestHandler(BaseHTTPRequestHandler):
    """HTTP adapter for ``handle_http``. Bind its server only to 127.0.0.1."""
    server_version = "LegworkBrowserBridge/1"

    def _dispatch(self) -> None:
        client = self.client_address[0]
        if client not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        length_text = self.headers.get("Content-Length", "0")
        try:
            length = int(length_text)
        except ValueError:
            length = MAX_BODY_BYTES + 1
        if length < 0 or length > MAX_BODY_BYTES:
            code, response = 413, {"ok": False, "error": "request_body_too_large"}
        else:
            raw_body = self.rfile.read(length) if length else b""
            code, response = handle_http(self.command, self.path, self.headers, raw_body,
                                         client_address=self.client_address[0])
        raw = json.dumps(response, ensure_ascii=False).encode("utf-8")
        origin = self.headers.get("Origin", "")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        if origin and _allowed_extension_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            from . import compat
            self.send_header("Access-Control-Allow-Headers", ", ".join(
                ("Authorization", "Content-Type", "X-Legwork-Token", compat.LEGACY_TOKEN_HEADER)
            ))
            self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()
        if code != 204:
            self.wfile.write(raw)

    do_GET = _dispatch
    do_POST = _dispatch
    do_OPTIONS = _dispatch

    def log_message(self, _format: str, *_args: Any) -> None:
        return


def create_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    """Create the bridge HTTP server, refusing any bind address beyond IPv4 loopback."""
    if host != DEFAULT_HOST:
        raise ValueError("The browser bridge must bind to 127.0.0.1 only.")
    server = ThreadingHTTPServer((DEFAULT_HOST, int(port)), BridgeRequestHandler)
    server.daemon_threads = True
    return server
