"""Apply queue: queue/remove, preparation (CV + letter + grounded answers), failure/retry, never submits.
Fake providers and a throwaway demo home only - no real AI CLI, browser or window."""
import json
import shutil

import pytest

from legwork import advert_read, ai_runner, apply_queue as aq, cover_letter as cl, db as dbmod

ADVERT = ("Process Analyst - Tidewater Freight, Bristol (hybrid). We are a regional freight operator moving to a "
          "single WMS. You will map our inbound and dispatch processes end to end, run workshops with shift teams, "
          "and build Power BI reporting on exceptions. Essential: process mapping (swimlane), Power BI, stakeholder "
          "engagement. Desirable: SQL, Power Automate. Salary £34,000-£38,000. ") * 2

LETTER = {"salutation": "Dear Hiring Manager,", "sign_off": "Kind regards,", "short_version": "Short.",
          "paragraphs": ["I would like to be considered for the Process Analyst role at Tidewater Freight, as you move to a single WMS.",
                         "At Northbrook Distribution I built a Power BI pick-rate and exceptions dashboard fed from WMS exports, "
                         "replacing three manual spreadsheets."]}


@pytest.fixture(scope="module")
def _demo_template(tmp_path_factory):
    import os
    from legwork import demo
    h = tmp_path_factory.mktemp("aq-demo")
    old = os.environ.get("LEGWORK_HOME")
    demo.build(h, seed_reads=False)
    if old is None:
        os.environ.pop("LEGWORK_HOME", None)
    else:
        os.environ["LEGWORK_HOME"] = old
    return h


@pytest.fixture()
def demo(_demo_template, tmp_path, monkeypatch):
    h = tmp_path / "home"
    shutil.copytree(_demo_template, h)
    monkeypatch.setenv("LEGWORK_HOME", str(h))
    monkeypatch.setattr(advert_read._Http, "page", lambda self, url: advert_read.Fetched(origin="test", status="failed",
                                                                                       note="no network in tests"))
    from legwork import cv_render, dispatch
    monkeypatch.setattr(cv_render, "find_browser", lambda: None)
    monkeypatch.setattr(cl, "DEFAULTS", dict(cl.DEFAULTS, provider="fake"))
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: None)
    advert_read.FETCHERS.clear()
    c = advert_read.conn()
    jid = c.execute("SELECT job_id FROM jobs WHERE company='Tidewater Freight' AND title='Process Analyst'").fetchone()[0]
    c.execute("UPDATE jobs SET description=? WHERE job_id=?", (ADVERT, jid))
    c.commit()
    yield {"home": h, "job_id": jid}
    advert_read.FETCHERS.clear()


def _fake(monkeypatch, why="I want this role because it uses my Power BI dashboard work on WMS exports.", boom=False):
    def fn(prompt):
        if boom:
            raise ai_runner.AIError("provider is down")
        if "TASK: COVER_DRAFT" in prompt:
            return LETTER
        if "TASK: COVER_REVIEW" in prompt:
            return {"issues": []}
        if "TASK: APPLY_WHY" in prompt:
            return {"answer": why}
        return {"likelihood": 70, "reason": "fake read", "haves": ["Power BI"], "gaps": []}
    prov = ai_runner.FakeProvider(fn=fn)
    monkeypatch.setattr(ai_runner, "get", lambda key, tools=None, model=None, **_: prov)
    # Routing falls back to auto-detection; CI machines have no AI installed, so pin one
    # (otherwise cover letters resolve to "rules" and the fake is never called).
    from legwork import ai_routing
    monkeypatch.setattr(ai_routing, "first_detected", lambda *a, **k: "claude")
    return prov


def _state(jid):
    return aq._row(aq._conn(), jid)


# ------------------------------------------------------------------ queue / remove
def test_queue_and_remove(demo):
    jid = demo["job_id"]
    assert aq.queue("nope")["ok"] is False
    r = aq.queue(jid)
    assert r["ok"] and r["state"] == "queued"
    assert aq.queue(jid)["changed"] is False          # idempotent
    assert [i["job_id"] for i in aq.list_queue()] == [jid]
    assert aq.states() == {jid: "queued"}
    assert aq.remove(jid)["changed"] is True
    assert aq.list_queue() == [] and aq.states() == {}
    assert aq.queue(jid)["changed"] is True            # can be queued again


def test_closed_job_cannot_be_queued_or_prepared(demo):
    jid = demo["job_id"]
    assert aq.queue(jid)["ok"]
    c = dbmod.init_db()
    c.execute("UPDATE jobs SET status='closed' WHERE job_id=?", (jid,))
    c.commit()
    assert not aq.queue(jid)["ok"]
    res = aq.prepare(jid)
    assert not res["ok"] and "closed" in res["error"]
    assert _state(jid)["state"] == "removed"


def test_actions_validate_and_respect_read_only(demo):
    jid = demo["job_id"]
    assert aq.handle_action({"action": "apply_queue", "job_id": jid, "on": True}, read_only=True)[0] == 403
    assert aq.handle_action({"action": "apply_queue", "job_id": "../x"})[0] == 400
    assert aq.handle_action({"action": "apply_queue_nope", "job_id": jid})[0] == 400
    code, body = aq.handle_action({"action": "apply_queue", "job_id": jid, "on": True})   # LEGWORK_AUTO_APPLYQ=0: no thread
    assert code == 200 and _state(jid)["state"] == "queued"
    assert aq.handle_action({"action": "apply_queue", "job_id": jid, "on": False})[0] == 200
    assert _state(jid)["state"] == "removed"


# ------------------------------------------------------------------ prepare
def test_prepare_success_builds_files_and_answers(demo, monkeypatch):
    import os
    from legwork import paths
    (paths.profile_dir() / "candidate.md").write_text("## Hard facts\nRight to work: UK. Notice: 1 month.\n", encoding="utf-8")
    _fake(monkeypatch)
    jid = demo["job_id"]
    aq.queue(jid)
    res = aq.prepare_next()
    assert res["ok"] and res["job_id"] == jid
    row = _state(jid)
    assert row["state"] == "ready", row
    assert os.path.exists(row["cv_path"]) and os.path.exists(row["cover_path"])
    answers = {a["key"]: a for a in json.loads(row["answers_json"])}
    assert set(answers) == {"right_to_work", "notice", "salary", "commute", "why_role"}
    assert answers["salary"]["answer"] == "£34,000 per year."          # from preferences salary.target
    assert "Bristol" in answers["commute"]["answer"]
    assert answers["right_to_work"]["answer"] == "Right to work: UK."  # echoed from candidate.md, not inferred
    assert "Notice period: 1 month." in answers["notice"]["answer"] and not answers["notice"]["check"]
    assert aq.prepare_next() is None


def test_prepare_provider_failure_then_retry(demo, monkeypatch):
    jid = demo["job_id"]
    _fake(monkeypatch, boom=True)
    aq.queue(jid)
    assert aq.prepare_next()["ok"] is False
    row = _state(jid)
    assert row["state"] == "failed" and row["note"] and len(row["note"]) <= 240
    assert aq.list_queue()[0]["state"] == "failed"            # still shown, so it can be retried
    _fake(monkeypatch)                                         # provider back
    assert aq.retry(jid)["ok"]
    assert _state(jid)["state"] == "queued"
    assert aq.prepare_next()["ok"]
    assert _state(jid)["state"] == "ready"


def test_answers_never_invent_facts(demo, monkeypatch):
    """Strip the facts out of the profile: every answer that depends on them becomes a CHECK marker."""
    from legwork import paths
    prefs = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    for k in ("available_from", "base_location", "has_vehicle", "driving_licence"):
        prefs["candidate"].pop(k, None)
    prefs["salary"].pop("target", None)
    paths.prefs_path().write_text(json.dumps(prefs), encoding="utf-8")
    (paths.profile_dir() / "candidate.md").write_text("# Alex\n- Process analyst.\n", encoding="utf-8")
    nf = paths.profile_dir() / "notes.md"
    if nf.exists():
        nf.write_text("", encoding="utf-8")
    job = cl._job(demo["job_id"])
    ans = {a["key"]: a for a in aq.draft_answers(job, ADVERT, {}, None)}
    for key in ("right_to_work", "notice", "salary", "commute"):
        assert ans[key]["answer"] == aq.CHECK and ans[key]["check"], key
    assert ans["why_role"]["check"] and "CHECK" in ans["why_role"]["answer"]   # no haves, no AI: nothing made up
    blob = " ".join(a["answer"] for a in ans.values())
    assert "UK" not in blob and "£" not in blob and "month" not in blob.lower()


def test_ai_why_with_invented_claim_is_flagged(demo, monkeypatch):
    prov = _fake(monkeypatch, why="I led a £2m ERP migration across 12 sites for a national retailer.")
    job = cl._job(demo["job_id"])
    a = {x["key"]: x for x in aq.draft_answers(job, ADVERT, {}, prov)}["why_role"]
    assert a["check"] and a["answer"].startswith("[CHECK]")


def test_commute_flags_unlisted_location(demo):
    job = dict(cl._job(demo["job_id"]), location="Aberdeen", workstyle="onsite")
    a = {x["key"]: x for x in aq.draft_answers(job, ADVERT, {}, None)}["commute"]
    assert a["check"] and "Aberdeen" in a["answer"]


def test_prepare_claim_loses_to_a_concurrent_remove(demo, monkeypatch):
    """prepare() read 'queued', then the person removed it before the claim: the conditional claim
    changes no row, so nothing is built and the row stays removed."""
    jid = demo["job_id"]
    aq.queue(jid)
    real_row = aq._row
    fired = []

    def row_then_remove(c, job_id):
        r = real_row(c, job_id)
        if not fired:
            fired.append(True)
            aq.remove(job_id)      # the interleaving: remove lands between the read and the claim
        return r
    monkeypatch.setattr(aq, "_row", row_then_remove)
    called = []
    monkeypatch.setattr(aq, "draft_answers", lambda *a, **k: called.append(True))
    assert not aq.prepare(jid)["ok"]
    assert _state(jid)["state"] == "removed" and not called


def test_second_preparer_cannot_claim_a_fresh_preparing_row(demo):
    jid = demo["job_id"]
    aq.queue(jid)
    c = aq._conn()
    c.execute("UPDATE apply_queue SET state='preparing', updated_at=? WHERE job_id=?", (aq.dbmod.now(), jid))
    c.commit()
    assert not aq.prepare(jid)["ok"]
    assert _state(jid)["state"] == "preparing"


def test_remove_before_prepare_claim_prevents_material_generation(demo, monkeypatch):
    jid = demo["job_id"]
    aq.queue(jid)
    assert aq.remove(jid)["ok"]
    called = []
    monkeypatch.setattr(aq, "draft_answers", lambda *args, **kwargs: called.append(True))
    result = aq.prepare(jid)
    assert not result["ok"]
    assert _state(jid)["state"] == "removed"
    assert not called


def test_removed_while_preparing_is_not_resurrected(demo, monkeypatch):
    jid = demo["job_id"]
    prov = _fake(monkeypatch)
    orig = prov.fn
    def fn(prompt):
        aq.remove(jid)                  # the person unstars it mid-way
        return orig(prompt)
    prov.fn = fn
    aq.queue(jid)
    res = aq.prepare_next()
    assert _state(jid)["state"] == "removed"
    assert not res["ok"] and not res.get("handoff_queued")
    c = dbmod.init_db()
    assert not c.execute("SELECT 1 FROM agent_tasks WHERE job_id=? AND action='apply'", (jid,)).fetchone()


# ------------------------------------------------------------------ never submits
def test_nothing_submits_or_applies(demo, monkeypatch):
    _fake(monkeypatch)
    jid = demo["job_id"]
    c = dbmod.init_db()
    n_apps = c.execute("SELECT count(*) FROM applications").fetchone()[0]
    aq.queue(jid)
    aq.kick(sync=True)
    assert _state(jid)["state"] == "ready"
    assert c.execute("SELECT count(*) FROM applications").fetchone()[0] == n_apps       # nothing recorded as applied
    assert not c.execute("SELECT 1 FROM agent_tasks WHERE action='apply'").fetchone()   # no hand-off started
    assert c.execute("SELECT status FROM jobs WHERE job_id=?", (jid,)).fetchone()[0] != "applied"
    import inspect
    src = inspect.getsource(aq)
    assert "subprocess" not in src and "Popen" not in src
    # The fixture has no browser-capable worker, so a materials-only queue must not start a hand-off.
    assert not c.execute("SELECT 1 FROM agent_tasks WHERE action='apply'").fetchone()


def test_ready_auto_handoff_uses_prepared_files_and_dedupes(demo, monkeypatch):
    from legwork import dispatch, paths
    jid = demo["job_id"]
    _fake(monkeypatch)
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "claude")
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/claude.exe")
    kicked = []
    monkeypatch.setattr(dispatch, "kick_async", lambda: kicked.append(True))
    aq.queue(jid)
    assert aq.prepare(jid)["ok"]
    row = _state(jid)
    assert row["state"] == "ready" and kicked == [True]
    c = dbmod.init_db()
    task = c.execute("SELECT * FROM agent_tasks WHERE job_id=? AND action='apply'", (jid,)).fetchone()
    assert task and task["status"] == "queued"
    prompt = dispatch.prompt_for(c, task, "claude")
    assert row["cv_path"] in prompt and row["cover_path"] in prompt
    assert str(paths.data_dir() / f"answers_{jid}.md") in prompt
    assert aq.enqueue_handoff(jid) is False and len(kicked) == 1


def test_mark_applied_records_like_apply_log(demo, monkeypatch):
    _fake(monkeypatch)
    jid = demo["job_id"]
    aq.queue(jid)
    aq.kick(sync=True)
    res = aq.mark_applied(jid)
    assert res["ok"]
    c = dbmod.init_db()
    r = c.execute("SELECT stage, method FROM applications WHERE job_id=?", (jid,)).fetchone()
    assert (r["stage"], r["method"]) == ("applied", "apply-queue")
    assert _state(jid)["state"] == "done" and aq.list_queue() == []
    assert aq.mark_applied(jid)["ok"] is False


def test_auto_prepare_pref_off_keeps_jobs_waiting(demo, monkeypatch):
    from legwork import paths
    prefs = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    prefs["apply_queue"] = {"auto_prepare": False}
    paths.prefs_path().write_text(json.dumps(prefs), encoding="utf-8")
    assert aq.cfg()["auto_prepare"] is False
    monkeypatch.delenv("LEGWORK_AUTO_APPLYQ")
    started = []
    class T:
        def __init__(self, *a, **k):
            pass

        def start(self):
            started.append(1)
    monkeypatch.setattr(aq.threading, "Thread", T)
    monkeypatch.setattr(aq, "_worker_on", False)
    assert aq.kick() is False and not started
    assert aq.kick(force=True) is True and started          # "Prepare now"
    aq._worker_on = False


# ------------------------------------------------------------------ UI
def test_ui_rows_section_and_routes(demo, monkeypatch):
    from legwork import apply_queue_page as pg, studio
    _fake(monkeypatch)
    jid = demo["job_id"]
    assert "queuebtn" in pg.render_queueslot(jid, None) and 'data-queued="0"' in pg.render_queueslot(jid, None)
    assert 'data-queued="1"' in pg.render_queueslot(jid, "ready")
    assert " hidden" in pg.section().split('id="aq-ready"')[1][:10]            # nothing queued: block hidden
    aq.queue(jid)
    html = pg.fragment()
    assert "Waiting to prepare" in html and 'data-busy="1"' in html
    aq.kick(sync=True)
    html = pg.fragment()
    for needle in (f"/pdf/{jid}", f"/cover/{jid}", "Drafted answers", 'data-aq="copy"', "applybtn"):
        assert needle in html
    assert "Process Analyst" in html and "Tidewater" in html
    assert "aq-ready" in studio._ready_to_apply_section()
    c = aq._conn()
    c.execute("UPDATE apply_queue SET state='failed', note='AI provider failed' WHERE job_id=?", (jid,))
    c.commit()
    html = pg.fragment()
    assert "AI provider failed" in html and 'data-aq="retry"' in html


def test_queue_hygiene_closes_completed_application(demo):
    jid = demo["job_id"]
    aq.queue(jid)
    c = dbmod.init_db()
    c.execute("INSERT INTO applications (job_id,title,company,applied_at,stage,updated_at) "
              "SELECT job_id,title,company,datetime('now'),'applied',datetime('now') FROM jobs WHERE job_id=?", (jid,))
    c.commit()
    assert aq.list_queue() == []
    assert aq._row(aq._conn(), jid)["state"] == "done"


def test_ready_submit_card_shows_age_warning_actions_and_task_note(demo, monkeypatch):
    import datetime as _dt
    from legwork import apply_queue_page as page, tools
    jid = demo["job_id"]
    result = tools.log_application(jid, method="SuccessFactors", stage="prepared")
    c = dbmod.init_db()
    c.execute("UPDATE applications SET applied_at=? WHERE app_id=?",
              ((_dt.datetime.now() - _dt.timedelta(hours=1)).isoformat(timespec="seconds"), result["app_id"]))
    c.execute("INSERT INTO agent_tasks (job_id, action, status, result, created_at, updated_at) "
              "VALUES (?, 'apply', 'done', 'stopped on questions page - check commute answer', ?, ?)",
              (jid, dbmod.now(), dbmod.now()))
    c.commit()
    html = page.prepared_section(c)
    c.close()
    for needle in ("Ready for you to submit", "Waiting", "Some sites log you out", "SuccessFactors",
                   "stopped on questions page", "I submitted it", "Not applying", "Notify me when a form is ready"):
        assert needle in html
    from legwork import dispatch
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "claude")
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/claude.exe")
    assert "Queue to apply - prepares CV, cover letter and answers, then prepares a form for you to review and submit" in page.render_queueslot(jid, None)


def test_dashboard_serves_queue(chat_server, demo, monkeypatch):
    _fake(monkeypatch)
    client = chat_server(chat_on=False)
    jid = aq._conn().execute("SELECT job_id FROM jobs WHERE excluded=0 ORDER BY score DESC").fetchone()[0]
    st, page = client.get("/")
    assert st == 200 and b"queuebtn" in page and b'id="aq-ready"' in page
    assert client.post("/action", {"action": "apply_queue", "job_id": jid, "on": True})[0] == 200
    assert _state(jid)["state"] == "queued"
    st, frag = client.get("/apply-queue/section")
    assert st == 200 and b"Waiting to prepare" in frag
    st, state = client.get("/state")
    payload = json.loads(state)
    assert payload[jid]["queue"].count("queuebtn") and 'data-queued="1"' in payload[jid]["queue"]
    assert payload["prepared_count"] == 0 and payload["latest_prepared"] is None
    from legwork import tools
    prepared = tools.log_application(jid, method="SuccessFactors", stage="prepared")
    st, state = client.get("/state")
    payload = json.loads(state)
    assert payload["prepared_count"] == 1 and payload["latest_prepared"]["app_id"] == prepared["app_id"]
    assert payload["prepared_ids"] == [prepared["app_id"]]


# ------------------------------------------------------------------ calm Today layout
def test_apply_queue_is_compact_rows_with_inline_review(demo, monkeypatch):
    from legwork import apply_queue_page as pg
    _fake(monkeypatch)
    jid = demo["job_id"]
    aq.queue(jid)
    aq.kick(sync=True)
    html = pg.fragment()
    assert 'class="aq-row"' in html and "data-aq-toggle" in html and ">Review<" in html
    assert '<div class="aq-more" hidden>' in html                 # CV/cover/answers/actions live in the expanded row
    for needle in (f"/pdf/{jid}", "Drafted answers", "applybtn", 'data-aq="remove"'):
        assert needle in html
    assert "aq-all" not in html                                    # <= 3 rows: no "Show all"


def test_apply_queue_shows_three_rows_then_show_all(demo, monkeypatch):
    from legwork import apply_queue_page as pg
    c = aq._conn()
    ids = [r[0] for r in c.execute("SELECT job_id FROM jobs WHERE excluded=0 AND job_id NOT IN (SELECT job_id FROM applications WHERE job_id IS NOT NULL) AND COALESCE(status,'') NOT IN ('applied','closed') LIMIT 5")]
    for i in ids:
        c.execute("INSERT OR REPLACE INTO apply_queue(job_id,queued_at,state) VALUES (?,?,?)", (i, "2026-12-16T09:00:00", "queued"))
    c.commit()
    html = pg.fragment()
    assert html.count('class="aq-item') == 5 and html.count("aq-item aq-extra") == 2
    assert "Show all (5)" in html and 'data-count="5"' in html
    assert "Ready to apply" in pg.live_fragment() and 'class="aq-count">5<' in pg.live_fragment()


def test_hero_summary_counts_and_links(demo):
    from legwork import studio
    html = studio.hero_summary_html({"ready_submit": 1, "ready_apply": 3, "interviews": 2, "unread": 32})
    assert "1 form ready to submit" in html and "3 ready to apply" in html and "2 interviews" in html and "32 unread" in html
    assert 'href="#ready-submit"' in html and 'href="#aq-ready"' in html and 'href="#pipeline"' in html and 'href="#discover"' in html
    assert studio.hero_summary_html({"ready_submit": 0, "ready_apply": 0, "interviews": 0, "unread": 0}) == ""
    n = studio.hero_counts([{"stage": "interview"}, {"stage": "applied"}, {"stage": "screening"}], {"unread": 4})
    assert n["interviews"] == 2 and n["unread"] == 4


def test_today_order_hero_first_notify_in_header_or_hero(demo, monkeypatch):
    from legwork import studio
    body, _ = studio.dashboard([], [], set(), lambda j: "", "Alex")
    assert body.index('class="coastal"') < body.index('id="ready-submit"') < body.index('class="today-grid"') < body.index('id="aq-ready"')
    assert 'id="hero-notify"' in body and body.count("<input type=\"checkbox\" data-notify>") == 2      # hero link + section header, never floating alone
    assert 'No new strong matches' not in body
