"""UI-facing web regressions: links, error recovery, read-only boundaries and packaging."""
from __future__ import annotations

import hashlib
import json
import zipfile


def test_mobile_table_is_rendered_as_responsive_role_cards():
    from legwork import jobs_page, profile

    prefs = profile.load_prefs()
    job = {"job_id": "mobile-role", "title": "Analyst", "company": "Example", "url": "https://example.test/job",
           "workstyle": "remote", "track": "dream", "score": 70, "excluded": 0, "status": "new",
           "is_read": False, "ranking_factors": {}, "likelihood": 65, "salary_min": None, "salary_max": None,
           "reasons": [], "breakdown": {}, "reasons_json": "[]", "breakdown_json": "{}", "salary_text": ""}
    body, _ = jobs_page.build([job], prefs, {}, [], reads={})
    from legwork import ui
    css = ui.studio_assets()[0].decode("utf-8")
    assert "#classic .jobs tbody tr[data-job]" in css and ".jobs .sub2" in css
    assert 'href="https://example.test/job"' in body


def test_job_links_only_allow_http_schemes():
    from legwork.jobs_page import safe_href

    assert safe_href("https://jobs.example/role/1") == "https://jobs.example/role/1"
    assert safe_href("http://jobs.example/role/1?a=1&b=2") == "http://jobs.example/role/1?a=1&amp;b=2"
    for value in ("javascript:alert(1)", "data:text/html,evil", "//jobs.example/path", "mailto:test@example.com", "http://[broken"):
        assert safe_href(value) == ""


def test_job_and_prep_views_hide_unsafe_advert_links(home, monkeypatch):
    from legwork import interview_prep, jobs_page, prep_page, profile

    prefs = profile.load_prefs()
    job = {"job_id": "bad-link", "title": "Example", "company": "Example Co", "url": "javascript:alert(1)",
           "workstyle": "remote", "track": "dream", "score": 70, "excluded": 0, "status": "new",
           "reasons": [], "breakdown": {}, "reasons_json": "[]", "breakdown_json": "{}",
           "likelihood": 70, "salary_text": "", "salary_min": None, "salary_max": None}
    job.update({"excluded": 0, "status": "new", "score": 70, "is_read": False,
                "ranking_factors": {}, "likelihood": 65, "track_record": None,
                "flags": [], "applied_here": 0, "reasons": [], "salary_min": None, "salary_max": None})
    board, _ = jobs_page.build([job], prefs, {}, [], reads={})
    assert 'href="javascript:' not in board

    monkeypatch.setattr(interview_prep, "load_pack", lambda _key: {
        "key": "app-1", "status": "ready", "title": "Analyst", "company": "Example Co",
        "sections": {"tell_me": {"text": "A grounded answer."}}, "job_id": "bad-link", "url": "javascript:alert(1)",
    })
    monkeypatch.setattr(interview_prep, "gather", lambda *_a, **_kw: {"job": job})
    monkeypatch.setattr(prep_page, "_job_row", lambda _jid: job)
    page, _ = prep_page.build("app-1")
    assert 'href="javascript:' not in page


def test_cover_and_unknown_routes_return_styled_not_found(chat_server):
    client = chat_server(chat_on=False)
    for path in ("/cover/not-a-real-job", "/this-route-does-not-exist"):
        status, page = client.get(path)
        assert status == 404, (path, page[:120])
        assert b"We couldn\xe2\x80\x99t find" in page
        assert b"href=\"/#today\"" in page or b"href=\"/#discover\"" in page


def test_read_only_dashboard_rejects_mutations_on_all_action_surfaces(chat_server):
    client = chat_server(read_only=True)
    headers = {"X-Legwork": "1"}
    profile_page = client.post("/profile/action", {"action": "settings_save", "form": {"floor": 1}}, headers=headers)
    assert profile_page[0] == 403, profile_page
    for path, body in (
        ("/prep/action", {"action": "review", "key": "app-1", "section": "why", "on": True}),
        ("/cv-studio/action", {"action": "save", "draft": "draft-1", "title": "Test"}),
    ):
        assert client.post(path, body, headers=headers)[0] == 403, path
    assert client.post("/action", {"action": "pause", "automation": "jobspy"})[0] == 403


def test_action_rejects_bad_or_missing_json_without_enqueuing(chat_server):
    client = chat_server(chat_on=False)
    before = client.get("/tasks")[1]
    assert client.raw("/action", b"not json")[0] == 400
    assert client.raw("/action", b"{}") [0] == 400
    after = client.get("/tasks")[1]
    assert before == after


def test_extension_store_archives_strip_key_and_are_reproducible(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "legwork_extension_build", Path(__file__).resolve().parents[1] / "extension" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)

    src = tmp_path / "source"
    manifests = tmp_path / "manifests"
    icons = tmp_path / "icons"
    dist = tmp_path / "dist"
    src.mkdir(); manifests.mkdir(); icons.mkdir()
    (src / "background.js").write_text("self.onmessage = null;\n", encoding="utf-8")
    monkeypatch.setattr(build, "ASSETS", ("background.js",))
    monkeypatch.setattr(build, "SOURCE", src)
    monkeypatch.setattr(build, "MANIFESTS", manifests)
    monkeypatch.setattr(build, "ICONS", icons)
    monkeypatch.setattr(build, "DIST", dist)
    for size in build.ICON_SIZES:
        build._write_icon(icons / f"icon-{size}.png", size)
    for browser, manifest_name, archive_name in build.BUILD_TARGETS:
        manifest = {"manifest_version": 3, "key": "development-only", "name": browser}
        (manifests / manifest_name).write_text(json.dumps(manifest), encoding="utf-8")
        build._copy_build(browser, manifest_name, archive_name)
        unpacked = json.loads((dist / browser / "manifest.json").read_text(encoding="utf-8"))
        assert unpacked["key"] == "development-only"
        archive = dist / archive_name
        with zipfile.ZipFile(archive) as package:
            store_manifest = json.loads(package.read("manifest.json"))
            assert "key" not in store_manifest
        first_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
        build._copy_build(browser, manifest_name, archive_name)
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == first_hash


def test_stale_task_can_be_retried_but_fresh_one_is_not_duplicated(home):
    from legwork import db, ui_actions

    conn = db.init_db()
    try:
        tid = db.enqueue_task(conn, "job-x", "cover_letter")
        assert ui_actions.task_in_flight(conn, "job-x", "cover_letter", ui_actions.COVER_TIMEOUT_SECONDS)
        conn.execute("UPDATE agent_tasks SET created_at='2000-01-01T00:00:00' WHERE task_id=?", (tid,))
        assert not ui_actions.task_in_flight(conn, "job-x", "cover_letter", ui_actions.COVER_TIMEOUT_SECONDS)
        row = conn.execute("SELECT status, result FROM agent_tasks WHERE task_id=?", (tid,)).fetchone()
        assert row["status"] == "failed" and "retried" in row["result"]
    finally:
        conn.close()


def test_action_helper_keeps_slow_requests_alive_and_offers_retry():
    from legwork import ui_actions

    assert "Taking longer than usual — Retry" in ui_actions.JS
    assert "AbortController" not in ui_actions.JS   # a slow AI call must still finish
    assert "Connection lost" in ui_actions.JS


def test_prep_page_without_a_pack_offers_build(home, monkeypatch):
    from legwork import interview_prep, prep_page

    monkeypatch.setattr(interview_prep, "load_pack", lambda _key: None)
    monkeypatch.setattr(interview_prep, "gather", lambda *_a, **_kw: {"job": {"title": "Analyst", "company": "Example"}})
    body, script = prep_page.build("job-abc")
    assert "data-build" in body and "No prep pack yet" in body and script


def test_chat_stream_rejects_bad_cursor_before_streaming(chat_server):
    client = chat_server()
    status, body = client.raw("/chat/stream", {"turn_id": "x", "after": "abc"})
    assert status == 400 and b"HTTP/1." not in body
