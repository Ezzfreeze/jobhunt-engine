"""Browser first-run wizard validation, draft privacy, saving, and routes."""
from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from urllib.request import urlopen

import pytest

from legwork import app, paths, wizard


def answers(**overrides):
    result = {
        "name": "Taylor Example",
        "email": "taylor@example.test",
        "town": "Leeds",
        "radius": 25,
        "remote_ok": True,
        "main_family": "analyst",
        "stopgap_family": "operations",
        "main_titles": "",
        "stopgap_titles": "",
        "title_exclude": [],
        "employer_exclude": [],
        "sector_exclude": [],
        "ai_choice": "none",
        "alerts_email": "",
    }
    result.update(overrides)
    return result


def test_required_step_validation_and_family_title_rules():
    from legwork import welcome_page

    assert welcome_page.validate_step(1, answers())[0] == []
    errors, _ = welcome_page.validate_step(1, answers(name="", email="bad", radius=0))
    assert {"name is required", "enter a valid email address", "radius must be between 5 and 150 miles"} <= set(errors)
    errors, _ = welcome_page.validate_step(2, answers(main_family="made-up"))
    assert errors
    errors, _ = welcome_page.validate_step(2, answers(main_family="custom", main_titles=""))
    assert errors
    assert welcome_page.validate_step(2, answers(main_family="custom", main_titles="Analyst, Planner"))[0] == []


def test_draft_resume_is_local_and_never_persists_api_key(home):
    from legwork import welcome_page

    payload = answers(api_key="DO_NOT_PERSIST", step=5)
    assert welcome_page.handle_action({"action": "draft", "step": 5, "answers": payload})[0] == 200
    draft_path = paths.data_dir() / "welcome_draft.json"
    saved = json.loads(draft_path.read_text(encoding="utf-8"))
    assert saved["answers"]["name"] == "Taylor Example"
    assert "api_key" not in json.dumps(saved)
    resumed = welcome_page.load_draft()
    assert resumed["step"] == 5


def test_finish_builds_cli_identical_prefs_snapshots_and_starts_scan(home, monkeypatch):
    from legwork import profile, welcome_page

    calls = []
    monkeypatch.setattr(welcome_page, "_start_first_scan", lambda: calls.append("scan"))
    result = welcome_page.finish(answers())
    assert result[0] == 200 and result[1]["ok"] is True
    saved = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    assert saved == wizard.build_prefs(
        name="Taylor Example", email="taylor@example.test", town="Leeds", radius=25,
        remote_ok=True, main_family="analyst", stopgap_family="operations")
    assert profile.history()
    assert calls == ["scan"]
    assert not (paths.data_dir() / "welcome_draft.json").exists()


def test_finish_rejects_bad_required_answers_without_writing(home):
    from legwork import welcome_page

    code, result = welcome_page.finish(answers(name="", town=""))
    assert code == 400 and result["ok"] is False
    assert not paths.prefs_path().exists()


def test_api_key_is_saved_outside_preferences_and_response(home, monkeypatch):
    from legwork import ai_routing, welcome_page

    key = "secret-test-key-not-for-prefs"
    monkeypatch.setattr(ai_routing, "save_env_key", lambda env, value: {"ok": True, "env": env, "persisted": True})
    payload = answers(
        ai_choice="api",
        api_provider="openai-compat",
        api_model="test-model",
        api_base_url="https://api.example.test/v1",
        api_key_env="TEST_API_KEY",
        api_key=key,
    )
    code, response = welcome_page.finish(payload)
    assert code == 200 and response["ok"] is True
    assert key not in paths.prefs_path().read_text(encoding="utf-8")
    assert key not in json.dumps(response)
    assert json.loads(paths.prefs_path().read_text(encoding="utf-8"))["ai"]["default"]["model"] == "test-model"


def test_every_dashboard_page_redirects_to_welcome_without_preferences(home, monkeypatch):
    from legwork import web_guard

    web_guard.set_bind("127.0.0.1")
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    server.daemon_threads = True
    monkeypatch.setattr(app, "PORT", server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with pytest.raises(Exception) as redirect:
            urlopen(base + "/profile", timeout=4)
        assert getattr(redirect.value, "code", None) == 302
        assert redirect.value.headers["Location"] == "/welcome"
        with urlopen(base + "/welcome", timeout=10) as response:
            page = response.read().decode("utf-8")
        assert "Welcome to Legwork" in page
        assert all(f'data-step="{step}"' in page for step in range(1, 8))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_welcome_html_and_errors_do_not_reflect_api_key(home):
    from legwork import welcome_page

    key = "secret-test-key-not-reflected"
    page = welcome_page.render({"answers": {"api_key": key}})
    assert key not in page
    assert "Your profile and CV stay on this computer" in page
    assert "No AI for now" in page
    assert welcome_page.validate_step(3, answers(title_exclude=["x" * 60]))[0]
