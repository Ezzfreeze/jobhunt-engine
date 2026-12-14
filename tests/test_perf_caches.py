"""Tests proving cache invalidation, index migrations, and parity for performance optimizations."""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import time

import pytest

from jobhunt import (
    advert_read,
    ai_session,
    automation,
    cover_letter,
    db,
    holdback,
    interview_prep,
    outcomes,
    paths,
    profile,
    score,
    studio,
    tools,
    track_record,
    ui,
)


def _age_file(p, seconds: float = 120.0) -> None:
    """Backdate a file's mtime past the 50 ms racy guard so the cache activates deterministically."""
    old = time.time() - seconds
    os.utime(p, (old, old))


# ------------------------------------------------------------------ file caches
def test_read_json_cached_hits_and_invalidates_on_edit_and_racy_write(tmp_path, monkeypatch):
    p = tmp_path / "sample.json"
    p.write_text(json.dumps({"floor": 30000}), encoding="utf-8")
    _age_file(p)
    paths.invalidate_file_cache(p)

    first = paths.read_json_cached(p)
    assert first == {"floor": 30000}
    # Mutating returned dict must not pollute cache
    first["floor"] = 99999
    assert paths.read_json_cached(p)["floor"] == 30000

    # Cache hit: underlying json.load must not run while file is unchanged and aged
    real_load = json.load
    calls = []

    def spy_load(*a, **k):
        calls.append(1)
        return real_load(*a, **k)

    monkeypatch.setattr(json, "load", spy_load)
    assert paths.read_json_cached(p)["floor"] == 30000
    assert calls == []

    # External edit with same byte length (30000 -> 35000) immediately invalidates via racy guard + mtime
    p.write_text(json.dumps({"floor": 35000}), encoding="utf-8")
    assert paths.read_json_cached(p)["floor"] == 35000
    assert len(calls) == 1

    # Immediate back-to-back same-byte-length write within the same NTFS tick also never returns stale data
    p.write_text(json.dumps({"floor": 38000}), encoding="utf-8")
    assert paths.read_json_cached(p)["floor"] == 38000
    assert len(calls) == 2


def test_prefs_and_cv_content_invalidate_after_save_restore_and_home_switch(tmp_path, monkeypatch):
    h1 = tmp_path / "h1"
    h2 = tmp_path / "h2"
    monkeypatch.setenv("JOBHUNT_HOME", str(h1))
    prefs = score.load_prefs()
    prefs["salary"]["floor"] = 31000
    profile.save_prefs(prefs, "test save")
    _age_file(paths.prefs_path())
    assert score.load_prefs()["salary"]["floor"] == 31000

    # Explicit atomic write invalidates immediately
    prefs2 = score.load_prefs()
    prefs2["salary"]["floor"] = 34000
    tools.write_prefs_atomic(prefs2)
    assert score.load_prefs()["salary"]["floor"] == 34000

    # Profile save + restore invalidates immediately
    prefs3 = score.load_prefs()
    prefs3["salary"]["floor"] = 36000
    snap_id = profile.save_prefs(prefs3, "bump floor")
    assert score.load_prefs()["salary"]["floor"] == 36000
    profile.restore(snap_id)
    assert score.load_prefs()["salary"]["floor"] == 34000

    # Switching JOBHUNT_HOME never leaks h1's cached prefs into h2
    monkeypatch.setenv("JOBHUNT_HOME", str(h2))
    assert score.load_prefs()["salary"]["floor"] != 36000


def test_cover_letter_save_record_invalidates_cache(home):
    job = {"job_id": "cl1", "company": "Northwind", "title": "Analyst"}
    cover_letter._save_record(job, {"method": "ai", "flags": ["check me"], "user_edited": False})
    p = cover_letter.files_for(job)["json"]
    _age_file(p)
    cv_dir = str(paths.cv_dir())
    stem = cover_letter._stem()
    names = {n.lower() for n in os.listdir(cv_dir)} if os.name == "nt" else set(os.listdir(cv_dir))
    st1 = cover_letter.state_fast(job, cv_dir=cv_dir, stem=stem, existing=names, case_fold=(os.name == "nt"))
    assert st1 == {"state": "done", "flags": 1, "edited": False, "method": "ai"}

    cover_letter._save_record(job, {"method": "ai", "flags": [], "user_edited": True})
    st2 = cover_letter.state_fast(job, cv_dir=cv_dir, stem=stem, existing=names, case_fold=(os.name == "nt"))
    assert st2 == {"state": "done", "flags": 0, "edited": True, "method": "ai"}


# ------------------------------------------------------------------ SQLite indexes & schema_ready
def test_sqlite_indexes_created_and_schema_ready_invalidates_on_ddl_or_recreate(home):
    c = db.init_db()
    advert_read.ensure_tables(c)
    oc = outcomes.conn()
    ac = automation.conn()
    try:
        job_idxs = {r[1] for r in c.execute("PRAGMA index_list(jobs)")}
        ar_idxs = {r[1] for r in c.execute("PRAGMA index_list(advert_reads)")}
        ev_idxs = {r[1] for r in oc.execute("PRAGMA index_list(app_events)")}
        run_idxs = {r[1] for r in ac.execute("PRAGMA index_list(runs)")}
        assert "idx_jobs_board" in job_idxs
        assert "idx_advert_reads_job_at" in ar_idxs
        assert "idx_app_events_app" in ev_idxs
        assert "idx_runs_auto_at" in run_idxs

        # After all module tables exist, a single init_db settles schema_version and subsequent checks hit schema_ready
        db.init_db(c)
        assert db.schema_ready(c, "db") is True

        # In-memory DB never skips DDL
        mem = sqlite3.connect(":memory:")
        assert db.schema_ready(mem, "db") is False
        mem.close()

        # Dropping an index bumps schema_version -> schema_ready becomes False and init_db recreates it
        c.execute("DROP INDEX idx_jobs_board")
        c.commit()
        assert db.schema_ready(c, "db") is False
    finally:
        c.close()
        oc.close()
        ac.close()

    c2 = db.init_db()
    try:
        assert "idx_jobs_board" in {r[1] for r in c2.execute("PRAGMA index_list(jobs)")}
    finally:
        c2.close()


# ------------------------------------------------------------------ track_record cache & predict_many parity
def test_track_record_model_cache_invalidates_on_outcome_and_prefs(home, monkeypatch):
    db.init_db().close()
    c = outcomes.conn()
    advert_read.ensure_tables(c)
    day = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    for i in range(12):
        jid = f"tr-{i}"
        c.execute(
            "INSERT INTO jobs (job_id, source, title, company, location, workstyle, salary_min, salary_max, "
            "url, description, track, score, breakdown_json, reasons_json, flags_json, excluded, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,'applied')",
            (jid, "indeed", "Analyst", "DirectCo", "Remote", "remote", 40000, 48000,
             f"https://example.test/tr/{i}", "Reporting", "dream", 70,
             json.dumps({"likelihood": 60}), json.dumps(["Likelihood 60% (read full advert: human)"]), "[]"),
        )
        cur = c.execute(
            "INSERT INTO applications (job_id, title, company, url, applied_at, method, stage, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (jid, "Analyst", "DirectCo", f"https://example.test/tr/{i}", day + "T09:00:00",
             "company site", "interview" if i < 6 else "rejected", day + "T09:00:00"),
        )
        aid = cur.lastrowid
        outcomes.log(c, aid, "interview" if i < 6 else "rejected", day, "test", f"ref-{i}")
    c.commit()
    c.close()

    # First load fits and persists track_model
    track_record.invalidate_model_cache()
    m1 = track_record.load_model()
    assert m1["n"] == 12 and m1["positives"] == 6

    # Age DB past racy guard -> second load hits in-memory cache without refitting
    _age_file(paths.db_path())
    c_read = db.init_db()
    m_warm = track_record.load_model(c_read)
    assert m_warm["n"] == 12

    fit_calls = []
    orig_fit = track_record.fit_model

    def spy_fit(*a, **k):
        fit_calls.append(1)
        return orig_fit(*a, **k)

    monkeypatch.setattr(track_record, "fit_model", spy_fit)
    m_hit = track_record.load_model(c_read)
    assert m_hit["n"] == 12
    assert fit_calls == []
    m_hit["n"] = 999
    assert track_record.load_model(c_read)["n"] == 12
    c_read.close()

    # Logging a new outcome invalidates immediately
    c_write = outcomes.conn()
    c_write.execute(
        "INSERT INTO applications (job_id, title, company, url, applied_at, method, stage, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        ("tr-new", "Analyst", "DirectCo", "https://example.test/tr/new", day + "T09:00:00",
         "company site", "interview", day + "T09:00:00"),
    )
    c_write.commit()
    m_after = track_record.load_model(c_write)
    c_write.close()
    assert m_after["n"] == 13 and m_after["positives"] == 7
    assert len(fit_calls) == 1


def test_track_record_predict_many_matches_predict_and_active_factors():
    rows = (
        [{"label": 0, "employer_type": "agency", "board": "indeed", "track": "main",
          "workstyle": "onsite", "salary_band": "35k_40k", "read_likelihood": 55} for _ in range(12)]
        + [{"label": 1, "employer_type": "direct", "board": "reed", "track": "stopgap",
            "workstyle": "remote", "salary_band": "45k_plus", "read_likelihood": 55} for _ in range(12)]
    )
    model = {
        "n": len(rows),
        "confidence": "medium",
        "calibration": track_record.calibration_curve(rows),
        "factors": track_record.factors(rows),
    }
    jobs = [
        {"job_id": "a", "title": "Business Analyst", "company": "Hays Recruitment", "source": "indeed",
         "workstyle": "onsite", "track": "dream", "salary_min": 36000, "breakdown": {"likelihood": 70},
         "reasons": ["Likelihood 70% (read full advert: ai)"]},
        {"job_id": "b", "title": "Ops Analyst", "company": "Northwind Ltd", "source": "reed",
         "workstyle": "remote", "track": "stopgap", "salary_min": 50000, "breakdown": {"likelihood": 80},
         "reasons": ["Likelihood 80%"]},
    ]
    batch = track_record.predict_many(jobs, model)
    for j in jobs:
        assert batch[j["job_id"]] == track_record.predict(j, model)


# ------------------------------------------------------------------ holdback cache
def test_holdback_cache_invalidates_on_db_write_and_cv_update(home, monkeypatch):
    c = advert_read.conn()
    today = dt.datetime.now().replace(microsecond=0).isoformat()
    for i in range(10):
        jid = f"hb-{i}"
        c.execute(
            "INSERT INTO jobs (job_id, source, title, company, location, workstyle, url, track, score, excluded, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,0,'new')",
            (jid, "indeed", "Analyst", "Acme", "Bristol", "hybrid", f"https://example.test/hb/{i}", "dream", 65),
        )
        c.execute(
            "INSERT INTO advert_reads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (jid, "ai", "fake", 35, "Missing Power BI", json.dumps(["Power BI development"]),
             "[]", "[]", "£40k", "hybrid", None, 60, 45, today),
        )
    c.commit()
    c.close()

    holdback.invalidate_cache()
    cv_path = paths.cv_content_path()
    cv_path.write_text(json.dumps({"name": "Alex Morgan", "skill_groups": {"tools": ["Tools", "Excel"]}}), encoding="utf-8")
    _age_file(paths.db_path())
    _age_file(cv_path)

    res1 = holdback.insights(days=30)
    assert res1["reads"] == 10 and res1["themes"][0]["next_step"]["type"] == "Short course"

    # Cache hit on unchanged aged DB + CV
    read_calls = []
    orig_reads = holdback.reads

    def spy_reads(*a, **k):
        read_calls.append(1)
        return orig_reads(*a, **k)

    monkeypatch.setattr(holdback, "reads", spy_reads)
    res_hit = holdback.insights(days=30)
    assert res_hit["reads"] == 10 and read_calls == []

    # Updating CV content invalidates cache and flips next step to CV wording
    cv_path.write_text(
        json.dumps({"name": "Alex Morgan", "skill_groups": {"tools": ["Tools", "Excel, Power BI"]}}),
        encoding="utf-8",
    )
    paths.invalidate_file_cache(cv_path)
    res2 = holdback.insights(days=30)
    assert len(read_calls) == 1
    assert res2["themes"][0]["next_step"]["type"] == "CV wording"

    # Adding another read in DB invalidates cache
    c2 = advert_read.conn()
    c2.execute(
        "INSERT INTO jobs (job_id, source, title, company, location, workstyle, url, track, score, excluded, status) "
        "VALUES ('hb-10','indeed','Analyst','Acme','Bristol','hybrid','https://example.test/hb/10','dream',65,0,'new')"
    )
    c2.execute(
        "INSERT INTO advert_reads VALUES ('hb-10','ai','fake',35,'Missing Power BI',?,'[]','[]','£40k','hybrid',NULL,60,45,?)",
        (json.dumps(["Power BI development"]), today),
    )
    c2.commit()
    c2.close()
    res3 = holdback.insights(days=30)
    assert res3["reads"] == 11 and len(read_calls) == 2


# ------------------------------------------------------------------ ai_session / interview_prep / scheduler / enrich
def test_ai_session_trust_state_invalidates_on_config_change(home, tmp_path, monkeypatch):
    cfg = tmp_path / "claude.json"
    monkeypatch.setenv("CLAUDE_CONFIG_PATH", str(cfg))
    h_str = str(paths.home())
    cfg.write_text(json.dumps({"projects": {h_str: {"hasTrustDialogAccepted": False}}}), encoding="utf-8")
    _age_file(cfg)
    assert ai_session.trust_state("claude") is False

    cfg.write_text(json.dumps({"projects": {h_str: {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
    assert ai_session.trust_state("claude") is True


def test_interview_prep_status_for_apps_invalidates_on_save_pack(home):
    assert interview_prep.status_for_apps([1, 2]) == {}
    interview_prep.save_pack({"key": "app-1", "status": "building"})
    assert interview_prep.status_for_apps([1, 2]) == {1: {"status": "building", "follow_up": None}}

    _age_file(interview_prep.pack_path("app-1"))
    assert interview_prep.status_for_apps([1])[1]["status"] == "building"

    interview_prep.save_pack({"key": "app-1", "status": "ready", "after": {"follow_up": "2026-12-20"}})
    assert interview_prep.status_for_apps([1]) == {1: {"status": "ready", "follow_up": "2026-12-20"}}


def test_automation_scheduler_caches_and_revalidates_in_background(monkeypatch):
    calls = []

    def fake_query():
        calls.append(1)
        return {"next": f"2026-12-15T07:3{len(calls)}:00", "wake": True}

    monkeypatch.setattr(automation, "_query_scheduler", fake_query)
    with automation._sched_lock:
        automation._sched.update(at=None, val={})
        automation._sched_refreshing = False

    v1 = automation.scheduler()
    assert len(calls) == 1 and v1["next"] == "2026-12-15T07:31:00"
    # Fresh hit does not re-query
    assert automation.scheduler() == v1 and len(calls) == 1

    # Expired TTL returns stale immediately and refreshes in background
    with automation._sched_lock:
        automation._sched["at"] = dt.datetime.now() - dt.timedelta(seconds=automation._SCHED_TTL_S + 5)
    v_stale = automation.scheduler()
    assert v_stale == v1
    deadline = time.time() + 3.0
    while (len(calls) < 2 or automation._sched_refreshing) and time.time() < deadline:
        time.sleep(0.02)
    assert len(calls) == 2
    assert automation.scheduler()["next"] == "2026-12-15T07:32:00"


def test_outcomes_enrich_skips_noop_writes(home):
    db.init_db().close()
    c = outcomes.conn()
    c.execute(
        "INSERT INTO jobs (job_id, source, title, company, location, workstyle, salary_min, url, track, score, breakdown_json) "
        "VALUES ('en1','indeed','Business Analyst','Acme','Remote','remote',42000,'https://example.test/en1','dream',70,'{\"likelihood\":60}')"
    )
    c.execute(
        "INSERT INTO applications (job_id, title, company, url, applied_at, method, stage, updated_at) "
        "VALUES ('en1','Business Analyst','Acme','https://example.test/en1','2026-01-01T10:00:00','company site','applied','2026-01-01T10:00:00')"
    )
    c.commit()
    assert outcomes.enrich(c) == 1
    before = c.total_changes
    assert outcomes.enrich(c) == 1
    assert c.total_changes == before
    c.close()


# ------------------------------------------------------------------ HTTP assets & lazy job description endpoint
def test_static_assets_and_lazy_job_description_endpoint(chat_server):
    client = chat_server(chat_on=True)
    for route, expected_ct in (
        ("/assets/app.css?v=test", "text/css"),
        ("/assets/chat.css?v=test", "text/css"),
        ("/assets/chat.js?v=test", "application/javascript"),
        ("/assets/studio.css?v=test", "text/css"),
        ("/assets/studio.js?v=test", "application/javascript"),
    ):
        status, body = client.get(route)
        assert status == 200 and len(body) > 50, f"{route} failed"
    assert client.get("/assets/missing.css")[0] == 404

    # Verify CSS compression preserves descendant focus selectors and calc spacing
    compressed = ui.compress_css("#studio :focus-visible { width: calc(100% + 4px); /* c */ }")
    assert "#studio :focus-visible{" in compressed
    assert "calc(100% + 4px)" in compressed

    # Verify lazy description in studio.dashboard beyond INLINE_DESC_LIMIT and /job-desc/<id>
    many = [{"job_id": f"j{i}", "title": f"Role {i}", "description": f"Full text {i}"}
            for i in range(studio.INLINE_DESC_LIMIT + 3)]
    page, _ = studio.dashboard(many, [], set(), lambda j: "—")
    import re
    payload = json.loads(re.search(r'id="studio-data">(.*?)</script>', page)[1])
    assert payload["roles"][0]["description"] == "Full text 0"
    assert "description" not in payload["roles"][studio.INLINE_DESC_LIMIT]
    assert payload["roles"][studio.INLINE_DESC_LIMIT]["has_desc"] == 1

    c = db.init_db()
    jid = c.execute("SELECT job_id FROM jobs LIMIT 1").fetchone()[0]
    c.close()
    st, raw = client.get(f"/job-desc/{jid}")
    assert st == 200 and "description" in json.loads(raw)
    assert client.get("/job-desc/does-not-exist-999")[0] == 404
    assert client.get("/job-desc/bad$id")[0] == 400
