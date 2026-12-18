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

from legwork import browser_bridge as bridge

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
    monkeypatch.setattr(bridge, "_opened_tabs", set())
    monkeypatch.setattr(bridge, "_companion_paused", False)
    monkeypatch.setattr(bridge, "_pairing_codes", {})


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


def test_http_rejects_non_loopback_clients_and_pause_is_reported(home):
    token = bridge.get_token()
    code, payload = bridge.handle_http("GET", "/ext/status", auth(token), None, client_address="192.0.2.8")
    assert code == 403 and payload["error"] == "loopback_client_required"
    bridge.set_paused(True)
    assert bridge.status()["paused"] is True
    code, payload = bridge.handle_http("GET", "/ext/poll?wait=1&paused=1", auth(token), None)
    assert code == 200 and payload["command"] is None and bridge.status()["paused"] is True
    code, payload = bridge.handle_http("POST", "/ext/control", auth(token), {"paused": False})
    assert code == 200 and payload["paused"] is False
    bridge.handle_http("GET", "/ext/poll?wait=0&paused=0", auth(token), None)
    assert bridge.status()["paused"] is False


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


def test_dashboard_handler_serves_ext_routes_with_token_loopback_and_origin_checks(home, dashboard_server):
    import urllib.error
    import urllib.request

    from legwork import browser_bridge

    base = dashboard_server
    no_token = urllib.request.Request(base + "/ext/status")
    with pytest.raises(urllib.error.HTTPError) as missing:
        urllib.request.urlopen(no_token)
    assert missing.value.code == 401

    bad = urllib.request.Request(base + "/ext/status", headers={"Authorization": "Bearer wrong"})
    with pytest.raises(urllib.error.HTTPError) as invalid:
        urllib.request.urlopen(bad)
    assert invalid.value.code == 401

    token = browser_bridge.get_token()
    req = urllib.request.Request(base + "/ext/status", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req) as response:
        assert response.status == 200

    non_extension = urllib.request.Request(base + "/ext/status", headers={
        "Authorization": f"Bearer {token}", "Origin": "https://attacker.example",
    })
    with pytest.raises(urllib.error.HTTPError) as denied_origin:
        urllib.request.urlopen(non_extension)
    assert denied_origin.value.code == 403

    handler = __import__("legwork.app", fromlist=["Handler"]).Handler
    original = handler._ext_dispatch
    def non_loopback(self):
        self.client_address = ("192.0.2.15", 12345)
        return original(self)
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(handler, "_ext_dispatch", non_loopback)
    try:
        loopback_denied = urllib.request.Request(base + "/ext/status", headers={"Authorization": f"Bearer {token}"})
        with pytest.raises(urllib.error.HTTPError) as denied_client:
            urllib.request.urlopen(loopback_denied)
        assert denied_client.value.code == 403
    finally:
        monkeypatch.undo()


def test_action_rejects_companion_operations_without_page_token(home, dashboard_server):
    import urllib.error
    import urllib.request
    import json

    req = urllib.request.Request(dashboard_server + "/action", data=json.dumps({"action": "companion_token"}).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Origin": dashboard_server,
                                          "X-Legwork-Token": "wrong"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as denied:
        urllib.request.urlopen(req)
    assert denied.value.code == 403


def test_dashboard_only_exposes_companion_token_after_click_action(home):
    from legwork import automation, automations_page, db, ui
    from legwork import web_guard

    c = db.init_db()
    automation.ensure_tables(c)
    snap = automation.snapshot(c)
    body, script = automations_page.build(snap)
    page = ui.shell("automations", "Automations", body, chat=None, script=script)
    token = bridge.get_token()
    assert token not in page and "data-copy-companion" in page
    assert "companion_token" in script
    assert web_guard.TOKEN


def test_close_tab_refuses_tabs_not_opened_by_bridge(home):
    assert bridge.enqueue_command("close_tab", {"tab_id": 7}, timeout=0) == {"ok": False, "error": "unknown_tab"}
    bridge._opened_tabs.add(8)
    result = bridge.enqueue_command("close_tab", {"tab_id": 8}, timeout=0)
    assert result["error"] == "timeout" and 8 in bridge._opened_tabs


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
    headers = auth(token, Origin="chrome-extension://gelaolbbjlbojnikfoakapmnddngfgif")
    code, context = bridge.handle_http("POST", "/ext/context", headers,
                                       {"tab_id": 7, "url": "https://jobs.example/apply", "title": "Example role"})
    assert code == 200 and context["context"]["tab_id"] == 7
    assert bridge.latest_context()["url"] == "https://jobs.example/apply"
    bridge.record_heartbeat("Firefox", "128", paused=True)
    assert bridge.status("Ollama")["connected"] is True
    assert bridge.status("Ollama")["active_model"] == "Ollama"
    code, payload = bridge.handle_http("OPTIONS", "/ext/status", {"Origin": "https://evil.example"}, None)
    assert code == 403 and payload["error"] == "origin_forbidden"


def test_extension_builder_outputs_manifests_and_archives(tmp_path):
    spec = importlib.util.spec_from_file_location("legwork_extension_build", EXTENSION / "build.py")
    assert spec and spec.loader
    build_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_module)
    build_module.DIST = tmp_path / "dist"
    build_module.build()

    required = {"background.js", "content.js", "popup.html", "popup.css", "popup.js",
                "pair.html", "pair.js", "pair-content.js", "icons/icon-16.png", "icons/icon-48.png", "icons/icon-128.png", "manifest.json"}
    targets = (
        ("chrome", "manifest.chromium.json", "legwork-chrome.zip"),
        ("edge", "manifest.chromium.json", "legwork-edge.zip"),
        ("firefox", "manifest.firefox.json", "legwork-firefox.xpi"),
        ("opera", "manifest.chromium.json", "legwork-opera.zip"),
    )
    for browser, manifest_name, archive_name in targets:
        folder = build_module.DIST / browser
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        expected_manifest = json.loads((EXTENSION / "manifests" / manifest_name).read_text(encoding="utf-8"))
        assert manifest == expected_manifest
        if browser == "firefox":
            assert "key" not in manifest
        else:
            assert "key" in manifest
        assert manifest["manifest_version"] == 3
        assert "http://127.0.0.1/*" in manifest["host_permissions"]
        if browser == "firefox":
            assert manifest["background"]["scripts"] == ["background.js"]
            assert manifest["browser_specific_settings"]["gecko"]["id"] == "companion@legwork.app"
            gecko = manifest["browser_specific_settings"]["gecko"]
            assert gecko["strict_min_version"] == "140.0"   # first Firefox with data_collection_permissions
            # AMO refuses new extensions without a data declaration; page text goes to the local app
            assert gecko["data_collection_permissions"] == {"required": ["websiteContent"]}
        else:
            assert manifest["background"]["service_worker"] == "background.js"
        with zipfile.ZipFile(build_module.DIST / archive_name) as package:
            names = set(package.namelist())
            assert names == required
            packaged_manifest = json.loads(package.read("manifest.json"))
            if browser == "firefox":
                assert packaged_manifest == expected_manifest
            else:
                assert "key" not in packaged_manifest
                assert packaged_manifest == {key: value for key, value in expected_manifest.items() if key != "key"}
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
    background = (EXTENSION / "src" / "background.js").read_text(encoding="utf-8")
    assert 'bridge("/ext/control", { method: "POST", body: { paused } })' in background
    assert "const active = params.active === true;" in background and "state.openedTabs" in background
    assert "onMessageExternal" in background and "legwork-pair-start" in background
    assert "nativeHandshake" in background and "nativeMessaging" in background
    assert 'action === "close_tab"' in background and 'action === "wait_tab"' in background


def test_action_companion_operations_with_page_token(home, dashboard_server):
    import json
    import urllib.request
    from legwork import web_guard

    def post(body):
        req = urllib.request.Request(dashboard_server + "/action", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Origin": dashboard_server,
                                              "X-Legwork-Token": web_guard.TOKEN}, method="POST")
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())

    status, body = post({"action": "companion_token"})
    assert status == 200 and body.get("ok") is True
    status, body = post({"action": "companion_pause", "paused": True})
    assert status == 200 and body == {"ok": True, "paused": True}


def test_chromium_pairing_listener_is_not_gated_on_browser_namespace():
    # Chrome now defines `browser` as well; gating on it left Chrome with no pairing listener.
    from pathlib import Path
    background = (Path(__file__).resolve().parents[1] / "extension" / "src" / "background.js").read_text(encoding="utf-8")
    assert 'if (typeof browser === "undefined") api.runtime.onMessageExternal' not in background
    assert 'legwork-pair-start" && typeof browser' not in background
    assert background.count("lastPairCode === message.code") == 2   # both routes de-duplicated


def test_every_pairing_page_sends_the_code_the_extension_requires():
    # pair-content.js drops any legwork-pair-start message without a 32-hex code.
    import re
    from pathlib import Path
    src = Path(__file__).resolve().parents[1] / "src" / "legwork"
    for name in ("automations_page.py", "welcome_page.py"):
        text = (src / name).read_text(encoding="utf-8")
        for call in re.findall(r"postMessage\(\{type:['\"]legwork-pair-start['\"][^}]*\}", text):
            assert "code" in call, (name, call)


def test_native_disconnect_reads_last_error_and_handshake_skipped_when_paired():
    background = (EXTENSION / "src" / "background.js").read_text(encoding="utf-8")
    handler = background.split("port.onDisconnect.addListener(", 1)[1][:400]
    assert "api.runtime.lastError" in handler
    handshake = background.split("async function nativeHandshake()", 1)[1].split("connectNative(NATIVE_HOST)", 1)[0]
    assert 'storageGet(["token"])' in handshake and "saved.token" in handshake
    # every other callback-style API goes through a helper that reads lastError
    assert "const err = api.runtime.lastError;" in background
    for name in ("popup.js", "pair.js"):
        assert "api.runtime.lastError" in (EXTENSION / "src" / name).read_text(encoding="utf-8")


def test_popup_keeps_connection_details_out_of_the_main_view():
    from pathlib import Path
    src = Path(__file__).resolve().parents[1] / "extension" / "src"
    html = (src / "popup.html").read_text(encoding="utf-8")
    background = (src / "background.js").read_text(encoding="utf-8")
    main, _, advanced = html.partition('<details class="advanced">')
    assert "bridge-url" not in main and 'id="token"' not in main      # manual setup only under Advanced
    assert "bridge-url" in advanced and 'id="token"' in advanced
    assert 'id="connect-button"' in main
    assert "token: cfg.token" not in background and "hasToken: !!cfg.token" in background
