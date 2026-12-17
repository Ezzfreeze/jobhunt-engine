"""Browser companion release gating; all tests use temporary homes and fake launchers."""
from __future__ import annotations

from types import SimpleNamespace

from legwork import automation, db, extension_status, welcome_page


COMING_SOON = "Browser companion — coming soon (in store review)"
STORES = {name: {"url": "", "extension_id": ""} for name in ("chrome", "edge", "firefox", "opera")}


def test_extension_status_reads_packaged_empty_store_list_and_dev_override(home, monkeypatch):
    monkeypatch.delenv("LEGWORK_EXTENSION_PREVIEW", raising=False)
    status = extension_status.extension_status()
    assert status == {"available": False, "stores": STORES}

    monkeypatch.setenv("LEGWORK_EXTENSION_PREVIEW", "1")
    assert extension_status.extension_status()["available"] is True


def test_automations_hides_pairing_when_no_store_is_available(home, monkeypatch):
    from legwork import automations_page

    monkeypatch.delenv("LEGWORK_EXTENSION_PREVIEW", raising=False)
    conn = db.init_db()
    try:
        automation.ensure_tables(conn)
        body, _ = automations_page.build(automation.snapshot(conn))
    finally:
        conn.close()

    assert COMING_SOON in body
    assert "data-start-pair" not in body
    assert "data-copy-companion" not in body
    assert "data-companion-pause" not in body
    assert "python extension/build.py" not in body
    assert "8765" not in body


def test_automations_shows_only_configured_store_links_and_pairing(home, monkeypatch):
    from legwork import automations_page

    monkeypatch.setattr(
        extension_status,
        "extension_status",
        lambda: {"available": True, "stores": {
            "chrome": {"url": "https://store.example/chrome", "extension_id": "chrome-store-id"},
            "edge": {"url": "", "extension_id": ""},
            "firefox": {"url": "https://store.example/firefox", "extension_id": "firefox-store-id"},
            "opera": {"url": "", "extension_id": ""},
        }},
    )
    conn = db.init_db()
    try:
        automation.ensure_tables(conn)
        body, _ = automations_page.build(automation.snapshot(conn))
    finally:
        conn.close()

    assert 'href="https://store.example/chrome"' in body and "Add to Chrome" in body
    assert 'href="https://store.example/firefox"' in body and "Add to Firefox" in body
    assert "Add to Edge" not in body and "Add to Opera" not in body
    assert "data-start-pair" in body


def test_wizard_browser_step_is_quiet_until_extension_available(monkeypatch):
    monkeypatch.delenv("LEGWORK_EXTENSION_PREVIEW", raising=False)
    hidden = welcome_page.render()
    assert COMING_SOON in hidden
    assert '<button type="button" class="btn" data-pair-browser>' not in hidden
    assert "data-pair-browser" not in hidden

    monkeypatch.setenv("LEGWORK_EXTENSION_PREVIEW", "1")
    preview = welcome_page.render()
    assert "data-pair-browser" in preview
    assert 'id="welcome-later"' in preview
    assert 'id="welcome-next">Next</button>' in preview
    assert 'id="welcome-finish" hidden>Finish</button>' in preview
    final_step = welcome_page.render({"step": 7, "answers": {}})
    assert 'id="welcome-next">Next</button>' in final_step
    assert 'id="welcome-finish" hidden>Finish</button>' in final_step


def test_connect_browser_cli_does_not_open_pairing_before_store_approval(monkeypatch, capsys):
    from legwork import cli, extension_status, native_messaging

    opened = []
    monkeypatch.setattr(native_messaging, "bridge_url", lambda: "http://127.0.0.1:8798")
    monkeypatch.setattr(extension_status, "extension_status", lambda: {"available": False, "stores": STORES})
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url))

    assert cli.cmd_connect_browser(SimpleNamespace()) == 0
    assert opened == []
    assert COMING_SOON in capsys.readouterr().out
    monkeypatch.setattr(extension_status, "extension_status", lambda: {"available": True, "stores": STORES})
    assert cli.cmd_connect_browser(SimpleNamespace()) == 0
    assert opened == ["http://127.0.0.1:8798/connect-browser"]


def test_native_manifest_and_bridge_origins_accept_configured_ids(home, monkeypatch):
    from legwork import browser_bridge, native_messaging

    monkeypatch.setattr(extension_status, "extension_status", lambda: {"available": True, "stores": {
        "chrome": {"url": "https://store.example/chrome", "extension_id": "storechromeid"},
        "edge": {"url": "", "extension_id": ""},
        "firefox": {"url": "https://store.example/firefox", "extension_id": "store-firefox@example.test"},
        "opera": {"url": "", "extension_id": ""},
    }})
    manifest = native_messaging.manifest()
    assert "chrome-extension://storechromeid/" in manifest["allowed_origins"]
    assert "chrome-extension://gelaolbbjlbojnikfoakapmnddngfgif/" in manifest["allowed_origins"]
    assert "store-firefox@example.test" in manifest["allowed_extensions"]
    assert browser_bridge._allowed_extension_origin("chrome-extension://storechromeid")
