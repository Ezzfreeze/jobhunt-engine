"""Browser first-run wizard validation, drafts, profile saving, and pairing."""
from __future__ import annotations

import io
import json
import struct
import threading
from http.server import ThreadingHTTPServer
from urllib.request import urlopen

import pytest

from legwork import app, paths, wizard


def answers(**overrides):
    data = {
        "name": "Taylor Example", "email": "taylor@example.test", "town": "Leeds", "radius": 25,
        "remote_ok": True, "main_family": "analyst", "stopgap_family": "operations",
        "main_titles": [], "stopgap_titles": [], "title_exclude": [], "employer_exclude": [],
        "sector_exclude": [], "ai_choice": "none", "alerts_email": "", "salary_floor": 30000,
    }
    data.update(overrides)
    return data


def test_required_step_validation_and_custom_family_titles():
    from legwork import welcome_page

    assert welcome_page.validate_step(1, answers())[0] == []
    errors, _ = welcome_page.validate_step(1, answers(name="", email="bad", radius=0))
    assert {"name is required", "enter a valid email address", "radius must be between 5 and 150 miles"} <= set(errors)
    assert welcome_page.validate_step(2, answers(main_family="analyst"))[0] == []
    assert welcome_page.validate_step(2, answers(main_family="made-up"))[0]
    assert welcome_page.validate_step(2, answers(main_family="custom", main_titles=[]))[0]
    assert welcome_page.validate_step(2, answers(main_family="custom", main_titles=["Planner"]))[0] == []


def test_draft_resume_excludes_api_key_and_progress_survives_reload(home):
    from legwork import welcome_page

    draft = {"action": "draft", "step": 5, "answers": answers(api_key="DO_NOT_PERSIST")}
    assert welcome_page.handle_action(draft)[0] == 200
    path = paths.data_dir() / "welcome_draft.json"
    contents = path.read_text(encoding="utf-8")
    assert '"api_key":' not in contents
    assert welcome_page.load_draft()["step"] == 5
    code, result = welcome_page.handle_action({"action": "validate", "step": 1, "answers": answers()})
    assert code == 200 and result["ok"]
    assert welcome_page.load_draft()["step"] == 2
    assert welcome_page.load_draft()["answers"]["town"] == "Leeds"


def test_finish_uses_cli_builder_snapshots_and_starts_scan(home, monkeypatch):
    from legwork import profile, welcome_page

    calls = []
    monkeypatch.setattr(welcome_page, "_start_first_scan", lambda: calls.append("scan"))
    assert welcome_page.finish(answers())[0] == 200
    saved = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    expected = wizard.build_prefs(name="Taylor Example", email="taylor@example.test", town="Leeds", radius=25,
                                  remote_ok=True, main_family="analyst", stopgap_family="operations",
                                  main_titles=wizard.FAMILIES["analyst"]["titles"],
                                  stopgap_titles=wizard.FAMILIES["operations"]["titles"])
    expected.setdefault("ai", {})["default"] = "rules"
    expected.setdefault("harvest", {})["jobspy_enabled"] = False
    assert saved == expected
    assert profile.history()
    assert calls == ["scan"]
    assert not (paths.data_dir() / "welcome_draft.json").exists()


def test_finish_rejects_missing_required_fields_without_writing(home):
    from legwork import welcome_page

    code, payload = welcome_page.finish(answers(name="", town=""))
    assert code == 400 and payload["ok"] is False
    assert not paths.prefs_path().exists()


def test_api_key_is_not_saved_in_draft_and_saved_once_on_finish(home, monkeypatch):
    from legwork import ai_routing, welcome_page

    key = "secret-test-key-not-for-prefs"
    saved_keys = []
    monkeypatch.setattr(ai_routing, "save_env_key", lambda env, value: saved_keys.append((env, value)) or
                        {"ok": True, "env": env, "persisted": True})
    payload = answers(ai_choice="api", api_provider="openai-compat", api_model="test-model",
                      api_base_url="https://api.example.test/v1", api_key_env="TEST_API_KEY")
    code, response = welcome_page.handle_action({"action": "validate", "step": 5,
                                                  "answers": payload, "api_key": key})
    assert code == 200 and response["ok"] is True
    assert saved_keys == []
    assert '"api_key":' not in (paths.data_dir() / "welcome_draft.json").read_text(encoding="utf-8")
    code, response = welcome_page.handle_action({"action": "finish", "answers": payload, "api_key": key})
    assert code == 200 and response["ok"] is True
    assert saved_keys == [("TEST_API_KEY", key)]
    assert key not in paths.prefs_path().read_text(encoding="utf-8")
    assert key not in json.dumps(response)


def test_provider_test_uses_existing_provider_test_and_redacts_reply(home, monkeypatch):
    from legwork import ai_routing, welcome_page

    calls = []
    monkeypatch.setattr(ai_routing, "test_provider", lambda spec, api_key_override=None: calls.append(api_key_override) or
                        {"ok": True, "reply": "internal reply", "ms": 1})
    payload = answers(ai_choice="api", api_provider="openai-compat", api_model="test-model",
                      api_base_url="https://api.example.test/v1", api_key_env="TEST_API_KEY")
    code, response = welcome_page.handle_action({"action": "test_ai", "answers": payload, "api_key": "secret"})
    assert code == 200 and response == {"ok": True, "ms": 1}
    assert calls == ["secret"]


def test_cv_upload_uses_existing_grounded_diff_and_confirmed_save(home, monkeypatch, tmp_path):
    from legwork import profile, profile_page, welcome_page

    monkeypatch.setattr(profile_page, "PROVIDER", lambda: None)
    cv = tmp_path / "facts.txt"
    cv.write_text("Taylor Example\nBusiness Analyst - Example Co\n2020 - 2024\nSkills: Excel", encoding="utf-8")
    status, result = profile_page.handle_upload(cv.name, cv.read_bytes())
    assert status == 200
    for _ in range(100):
        job = profile.job_get(result["job"])
        if job and job["state"] != "running":
            break
        threading.Event().wait(0.02)
    assert job["state"] == "done"
    assert not profile.load_content()
    ids = [change["id"] for change in job["result"]["changes"] if not change["kind"].endswith("remove")]
    assert ids
    assert welcome_page.handle_action({"action": "approve_cv", "job": result["job"], "selected": ids}) == \
        (200, {"ok": True, "applied": len(ids)})
    assert profile.load_content() and profile.history()


def test_new_dashboard_pages_redirect_to_welcome(home, monkeypatch):
    from legwork import web_guard

    web_guard.set_bind("127.0.0.1")
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    server.daemon_threads = True
    monkeypatch.setattr(app, "PORT", server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        response = urlopen(base + "/profile", timeout=4)
        assert response.url.endswith("/welcome") and response.status == 200
        page = response.read().decode("utf-8")
        assert "Welcome to Legwork" in page
        assert all(f'data-step="{n}"' in page for n in range(1, 8))
        assert not paths.prefs_path().exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_pairing_code_is_single_use_expires_and_checks_extension_origin(home, monkeypatch):
    from legwork import browser_bridge

    monkeypatch.setattr(browser_bridge, "_pairing_codes", {})
    clock = [1000.0]
    monkeypatch.setattr(browser_bridge.time, "monotonic", lambda: clock[0])
    code, session = browser_bridge.create_pairing_code()
    assert browser_bridge.pairing_status(session) is False
    token = browser_bridge.get_token()
    chromium = {"Origin": "chrome-extension://gelaolbbjlbojnikfoakapmnddngfgif"}
    assert browser_bridge.handle_http("POST", "/ext/pair", {"Origin": "https://bad.example"}, {"code": code})[0] == 403
    assert browser_bridge.handle_http("POST", "/ext/pair", chromium, {"code": "wrong"})[0] == 403
    assert browser_bridge._consume_pairing_code(code)
    assert browser_bridge.verify_token(token)
    assert browser_bridge.pairing_status(session)
    assert not browser_bridge._consume_pairing_code(code)
    expired, _ = browser_bridge.create_pairing_code()
    clock[0] += 120
    assert not browser_bridge._consume_pairing_code(expired)


def test_native_host_only_answers_hello(home):
    from legwork import native_host, native_messaging

    native_messaging.set_bridge_url("http://127.0.0.1:8799")
    request = json.dumps({"type": "hello"}).encode()
    output = io.BytesIO()
    assert native_host.run(io.BytesIO(struct.pack("<I", len(request)) + request), output) == 0
    size = struct.unpack("<I", output.getvalue()[:4])[0]
    response = json.loads(output.getvalue()[4:4 + size])
    assert response["type"] == "hello" and response["base"] == "http://127.0.0.1:8799"
    assert native_host.run(io.BytesIO(struct.pack("<I", 2**20 + 1)), io.BytesIO()) == 1


def test_render_never_inlines_api_key_and_includes_all_seven_steps(home):
    from legwork import welcome_page

    key = "secret-must-not-be-rendered"
    page = welcome_page.render({"step": 1, "answers": {"api_key": key}})
    assert key not in page
    assert "No AI for now" in page
    assert all(f'data-step="{n}"' in page for n in range(1, 8))
    assert welcome_page.validate_step(3, answers(title_exclude=["x" * 60]))[0]
