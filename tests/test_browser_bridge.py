"""Security and packaging tests for the model-agnostic browser bridge."""
from __future__ import annotations

import importlib.util
import json
import queue
import re
import threading
import zipfile
from pathlib import Path

import pytest

from jobhunt import browser_bridge as bridge

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "extension"


@pytest.fixture(autouse=True)
def reset_bridge_state(monkeypatch):
    monkeypatch.setattr(bridge, "_commands", queue.Queue())
    monkeypatch.setattr(bridge, "_pending", {})
    monkeypatch.setattr(bridge, "_last_heartbeat", {})
    monkeypatch.setattr(bridge, "_latest_context", None)
    monkeypatch.setattr(bridge, "_token_cache", None)
    monkeypatch.setattr(bridge, "_active_model", None)


def auth(token=None, **extra):
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    headers.update(extra)
    return headers


def test_token_is_32_random_bytes_and_persists(home):
    first = bridge.get_token()
    token_file = home / "data" / "ext_token"
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    assert token_file.read_text(encoding="ascii").strip() == first
    assert bridge.get_token() == first
    assert bridge.verify_token(first)
    assert not bridge.verify_token(first[:-1] + ("0" if first[-1] != "0" else "1"))


def test_missing_and_bad_tokens_return_401(home):
    assert bridge.handle_http("GET", "/ext/status", {}, None)[0] == 401
    assert bridge.handle_http("GET", "/ext/status", auth("wrong"), None)[0] == 401
    token = bridge.get_token()
    code, payload = bridge.handle_http("GET", "/ext/status", auth(token), None, "Fake local model")
    assert code == 200
    assert payload["active_model"] == "Fake local model"


def test_x_legwork_token_is_also_accepted(home):
    token = bridge.get_token()
    code, payload = bridge.handle_http("GET", "/ext/status", {"X-Legwork-Token": token}, None)
    assert code == 200 and payload["ok"] is True


def test_enqueue_poll_result_round_trip(home):
    result_box = {}

    def caller():
        result_box["result"] = bridge.enqueue_command("ping", timeout=2)

    worker = threading.Thread(target=caller)
    worker.start()
    command = bridge.poll_next(wait=1)
    assert command and command["action"] == "ping"
    assert bridge.submit_result(command["id"], {"ok": True, "browser": "test"})
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert result_box["result"] == {"ok": True, "browser": "test"}
    assert not bridge.submit_result(command["id"], {"ok": True})


def test_command_timeout_returns_explicit_error(home):
    result = bridge.enqueue_command("ping", timeout=0.01)
    assert result["ok"] is False
    assert result["error"] == "timeout"
    assert result["cmd_id"]


def test_forbidden_click_submit_and_submit_like_fields_are_rejected(home):
    for action in ("click", "submit", "click_submit", "submit_application"):
        result = bridge.enqueue_command(action, timeout=0)
        assert result == {"ok": False, "blocked": "human_submit_required"}

    for field in (
        {"selector": "#submit-application", "value": "Apply"},
        {"selector": "#name", "label": "Send application"},
        {"selector": "#name", "type": "submit"},
        {"selector": "#name", "aria_label": "Complete application"},
    ):
        result = bridge.enqueue_command("fill_fields", {"fields": [field]}, timeout=0)
        assert result == {"ok": False, "blocked": "human_submit_required"}


def test_password_fields_and_password_autocomplete_are_rejected(home):
    for field in (
        {"selector": "#pw", "type": "password"},
        {"selector": "#pw", "autocomplete": "new-password"},
        {"selector": "#pw", "autocomplete": "section-user current-password"},
    ):
        result = bridge.enqueue_command("fill_fields", {"fields": [field]}, timeout=0)
        assert result == {"ok": False, "blocked": "password_field_forbidden"}


def test_inspection_strips_password_fields_and_values(home):
    cleaned = bridge._sanitise_result("inspect_form", {"ok": True, "fields": [
        {"selector": "#name", "label": "Name", "value": "Alex", "type": "text"},
        {"selector": "#pw", "label": "Password", "value": "secret", "type": "password"},
        {"selector": "#pw2", "autocomplete": "current-password", "type": "text"},
    ]})
    assert cleaned["fields"] == [{"selector": "#name", "label": "Name", "type": "text"}]


def test_blocked_schemes_refused_for_page_actions(home):
    for url in ("chrome://settings", "edge://settings", "about:config", "moz-extension://abc/page", "chrome-extension://abc/page", "file:///tmp/apply.html"):
        for action in ("read_page", "inspect_form", "fill_fields"):
            result = bridge.enqueue_command(action, {"url": url, "fields": []}, timeout=0)
            assert result == {"ok": False, "blocked": "unsupported_scheme"}
        assert bridge.read_url(url) == {"ok": False, "blocked": "unsupported_scheme"}


def test_non_http_url_is_rejected_and_loopback_bind_is_enforced(home):
    assert bridge.enqueue_command("open_tab", {"url": "javascript:alert(1)"}, timeout=0)["blocked"] == "unsupported_scheme"
    with pytest.raises(ValueError, match="127.0.0.1"):
        bridge.create_server("0.0.0.0", 8765)


def test_http_routes_poll_result_context_and_heartbeat(home):
    token = bridge.get_token()
    headers = auth(token, Origin="chrome-extension://abcdefgh")
    code, context = bridge.handle_http("POST", "/ext/context", headers,
                                       {"tab_id": 7, "url": "https://jobs.example/apply", "title": "Example role"})
    assert code == 200 and context["context"]["tab_id"] == 7
    assert bridge.latest_context()["url"] == "https://jobs.example/apply"
    bridge.record_heartbeat("Firefox", "128")
    assert bridge.status("Ollama")["connected"] is True
    assert bridge.status("Ollama")["active_model"] == "Ollama"
    code, payload = bridge.handle_http("OPTIONS", "/ext/status", {"Origin": "https://evil.example"}, None)
    assert code == 403 and payload["error"] == "origin_forbidden"


def test_extension_builder_outputs_manifests_and_archives():
    spec = importlib.util.spec_from_file_location("legwork_extension_build", EXTENSION / "build.py")
    assert spec and spec.loader
    build_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_module)
    build_module.build()

    required = {"background.js", "content.js", "popup.html", "popup.css", "popup.js",
                "icons/icon-16.png", "icons/icon-48.png", "icons/icon-128.png", "manifest.json"}
    for browser, archive_name in (("chrome", "legwork-chrome.zip"), ("edge", "legwork-edge.zip"),
                                  ("firefox", "legwork-firefox.xpi")):
        folder = EXTENSION / "dist" / browser
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["manifest_version"] == 3
        assert "http://127.0.0.1/*" in manifest["host_permissions"]
        if browser == "firefox":
            assert manifest["background"]["scripts"] == ["background.js"]
            assert manifest["browser_specific_settings"]["gecko"]["strict_min_version"] == "128.0"
        else:
            assert manifest["background"]["service_worker"] == "background.js"
        with zipfile.ZipFile(EXTENSION / "dist" / archive_name) as package:
            names = set(package.namelist())
            assert required <= names
            assert json.loads(package.read("manifest.json"))["manifest_version"] == 3
            assert package.read("icons/icon-16.png").startswith(b"\x89PNG\r\n\x1a\n")


def test_content_script_contains_never_submit_and_password_gates():
    source = (EXTENSION / "src" / "content.js").read_text(encoding="utf-8")
    assert "NEVER_SUBMIT_RE" in source
    assert "human_submit_required" in source
    assert "button[type='submit']" in source
    assert 'el.type.toLowerCase() === "password"' in source
    assert "PASSWORD_AUTOCOMPLETE_RE" in source
    assert "MAX_PAGE_CHARS = 30000" in source
    assert "case \"highlight_submit\"" in source
