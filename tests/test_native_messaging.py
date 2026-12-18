"""Native host registration and protocol tests; never write to real browser config."""
from __future__ import annotations

import io
import json
import struct
import sys
import types

from legwork import native_host, native_messaging


def test_native_manifest_uses_the_interpreter_and_fixed_browser_ids(home):
    value = native_messaging.manifest()
    assert value["name"] == "app.legwork.bridge"
    assert "args" not in value            # browsers ignore it; the launcher carries the command
    assert value["path"] == str(native_messaging.launcher_path())
    from legwork.extension_status import extension_ids
    ids = extension_ids()
    # Dev ID always allowed; packaged store IDs (Edge/Opera/Chrome) are added on top.
    assert native_messaging.CHROMIUM_ORIGIN in value["allowed_origins"]
    assert value["allowed_origins"] == ids["chromium_origins"]
    assert native_messaging.FIREFOX_ID in value["allowed_extensions"]
    assert value["allowed_extensions"] == ids["firefox_ids"]


def test_unix_native_manifest_paths_follow_config_directory(home, monkeypatch):
    monkeypatch.setattr(native_messaging, "_is_windows", lambda: False)
    monkeypatch.setattr(native_messaging.sys, "platform", "linux")
    monkeypatch.setattr(native_messaging.Path, "home", lambda: home)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "fake-config"))
    assert native_messaging.register()["ok"]
    expected = home / "fake-config" / "google-chrome" / "NativeMessagingHosts" / "app.legwork.bridge.json"
    assert expected.is_file()
    assert native_messaging.unregister()["ok"]
    assert not expected.exists()


def test_macos_native_manifest_paths_use_application_support(home, monkeypatch):
    monkeypatch.setattr(native_messaging, "_is_windows", lambda: False)
    monkeypatch.setattr(native_messaging.sys, "platform", "darwin")
    monkeypatch.setattr(native_messaging.Path, "home", lambda: home)
    dirs = native_messaging._browser_manifest_dirs()
    assert home / "Library" / "Application Support" / "Google" / "Chrome" / "NativeMessagingHosts" in dirs
    assert home / "Library" / "Application Support" / "Chromium" / "NativeMessagingHosts" in dirs
    assert home / "Library" / "Application Support" / "Microsoft Edge" / "NativeMessagingHosts" in dirs
    assert home / "Library" / "Application Support" / "BraveSoftware" / "Brave-Browser" / "NativeMessagingHosts" in dirs
    assert home / "Library" / "Application Support" / "Vivaldi" / "NativeMessagingHosts" in dirs
    assert home / "Library" / "Application Support" / "Mozilla" / "NativeMessagingHosts" in dirs


def test_native_register_and_unregister_touch_only_legwork_home(home, monkeypatch):
    monkeypatch.setattr(native_messaging, "_is_windows", lambda: True)
    monkeypatch.setitem(sys.modules, "winreg", types.SimpleNamespace())  # no keys touched: _registry_paths is empty
    monkeypatch.setattr(native_messaging, "_registry_paths", lambda: [])
    monkeypatch.setattr(native_messaging, "status", lambda: {"registered": native_messaging.manifest_path().exists()})
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "fake-config"))
    result = native_messaging.register()
    assert result["ok"] and native_messaging.status()["registered"]
    assert native_messaging.manifest_path().is_file()
    assert native_messaging.unregister()["ok"]
    assert not native_messaging.manifest_path().exists()
    assert not any((home / "fake-config").rglob("*.json"))


def test_native_host_limits_protocol_messages_and_requires_configured_loopback(home):
    native_messaging.set_bridge_url("http://127.0.0.1:8799")
    request = json.dumps({"type": "hello"}).encode()
    output = io.BytesIO()
    assert native_host.run(io.BytesIO(struct.pack("<I", len(request)) + request), output) == 0
    size = struct.unpack("<I", output.getvalue()[:4])[0]
    response = json.loads(output.getvalue()[4:4 + size])
    assert response["base"] == "http://127.0.0.1:8799" and response["token"]
    huge = io.BytesIO(struct.pack("<I", native_host.MAX_MESSAGE + 1))
    assert native_host.run(huge, io.BytesIO()) == 1
    try:
        native_messaging.set_bridge_url("http://127.0.0.2:8799")
    except ValueError:
        pass
    else:
        raise AssertionError("non-loopback bridge URL was accepted")


def test_launcher_runs_this_interpreter_with_this_home(home, monkeypatch):
    for windows in (True, False):
        monkeypatch.setattr(native_messaging, "_is_windows", lambda w=windows: w)
        path = native_messaging.write_launcher()
        text = path.read_text(encoding="utf-8")
        assert "-m legwork native-host" in text and str(home) in text
        assert str(native_messaging.Path(sys.executable).resolve().parent) in text
        if windows:
            assert path.suffix == ".bat" and text.startswith("@echo off") and "%*" not in text
        else:
            assert path.suffix == ".sh" and text.startswith("#!/bin/sh")
