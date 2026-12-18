"""The scheduled run hands advert reading to the dashboard, where the browser companion is connected."""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from legwork import advert_read, automation, browser_bridge, native_messaging


def _post(base, path, token=None, headers=None):
    hdrs = {"Content-Type": "application/json"}
    if token:
        hdrs["Authorization"] = "Bearer " + token
    hdrs.update(headers or {})
    req = urllib.request.Request(base + path, data=b"{}", method="POST", headers=hdrs)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_route_requires_token_and_rejects_browser_origin(dashboard_server, monkeypatch):
    called = []
    monkeypatch.setattr(advert_read, "run", lambda **k: called.append(k) or {})
    monkeypatch.setattr(browser_bridge, "status", lambda *a, **k: {"connected": True, "paused": False})
    assert _post(dashboard_server, "/cli/advert-read")[0] == 401
    assert _post(dashboard_server, "/cli/advert-read", token="0" * 64)[0] == 401
    code, _ = _post(dashboard_server, "/cli/advert-read", token=browser_bridge.get_token(),
                    headers={"Origin": "https://evil.example"})
    assert code == 403 and called == []


def test_route_declines_when_companion_not_connected(dashboard_server, monkeypatch):
    called = []
    monkeypatch.setattr(advert_read, "run", lambda **k: called.append(k) or {})
    monkeypatch.setattr(browser_bridge, "status", lambda *a, **k: {"connected": False})
    code, body = _post(dashboard_server, "/cli/advert-read", token=browser_bridge.get_token())
    assert code == 200 and body["ok"] is False and "not connected" in body["reason"] and called == []


def test_route_reads_in_dashboard_and_returns_result_and_log(dashboard_server, monkeypatch):
    def fake_run(**k):
        k["log"]("Advert reading: 3 read, routes: companion 3")
        return {"read": 3, "needs_browser": 0}
    monkeypatch.setattr(advert_read, "run", fake_run)
    monkeypatch.setattr(browser_bridge, "status", lambda *a, **k: {"connected": True, "paused": False})
    code, body = _post(dashboard_server, "/cli/advert-read", token=browser_bridge.get_token())
    assert code == 200 and body["ok"] and body["result"]["read"] == 3
    assert body["log"] == ["Advert reading: 3 read, routes: companion 3"]
    assert "advert_read" not in automation._running


def test_route_reports_busy_instead_of_starting_a_second_reader(dashboard_server, monkeypatch):
    monkeypatch.setattr(advert_read, "run", lambda **k: (_ for _ in ()).throw(AssertionError("must not run")))
    monkeypatch.setattr(browser_bridge, "status", lambda *a, **k: {"connected": True, "paused": False})
    automation._running.add("advert_read")
    try:
        code, body = _post(dashboard_server, "/cli/advert-read", token=browser_bridge.get_token())
    finally:
        automation._running.discard("advert_read")
    assert code == 200 and body.get("busy") is True


def test_scheduled_run_uses_dashboard_then_falls_back(dashboard_server, monkeypatch):
    # The scheduled process has no companion of its own; the dashboard (same module in this test) does.
    calls = {"status": 0}

    def status(*a, **k):
        calls["status"] += 1
        return {"connected": calls["status"] > 1, "paused": False}   # 1st call = the scheduled process

    monkeypatch.setattr(browser_bridge, "status", status)
    monkeypatch.setattr(native_messaging, "bridge_url", lambda: dashboard_server)
    monkeypatch.setattr(advert_read, "auto_enabled", lambda prefs=None: True)
    ran = []
    monkeypatch.setattr(advert_read, "run", lambda **k: ran.append(k["trigger"]) or {"read": 2})
    lines = []
    got = advert_read.auto_after_run(prefs={}, log=lines.append)
    assert got == {"read": 2} and ran == ["after run (dashboard)"]

    # Dashboard not running: read locally.
    monkeypatch.setattr(native_messaging, "bridge_url", lambda: None)
    monkeypatch.setattr(browser_bridge, "status", lambda *a, **k: {"connected": False})
    ran.clear()
    assert advert_read.auto_after_run(prefs={}, log=lines.append) == {"read": 2}
    assert ran == ["after run"]


def test_dashboard_unreachable_falls_back_to_local_read(home, monkeypatch):
    monkeypatch.setattr(browser_bridge, "status", lambda *a, **k: {"connected": False})
    monkeypatch.setattr(native_messaging, "bridge_url", lambda: "http://127.0.0.1:9")   # nothing listening
    monkeypatch.setattr(advert_read, "auto_enabled", lambda prefs=None: True)
    ran = []
    monkeypatch.setattr(advert_read, "run", lambda **k: ran.append(k["trigger"]) or {"read": 1})
    lines = []
    assert advert_read.auto_after_run(prefs={}, log=lines.append) == {"read": 1}
    assert ran == ["after run"] and any("not reachable" in l for l in lines)
