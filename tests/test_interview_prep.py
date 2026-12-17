"""Interview prep: story bank grounding, prep packs, the person's rules, mock mode, after-interview, triggers."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from legwork import ai_runner


@pytest.fixture()
def prep_home(home):
    from legwork import demo
    demo.build(home)
    (home / "profile").mkdir(parents=True, exist_ok=True)
    (home / "profile" / "notes.md").write_text(
        "Rules for any AI: never say 'made redundant'. Keep it positive.\n", encoding="utf-8")
    return home


def _app(stage="interview"):
    from legwork import outcomes
    c = outcomes.conn()
    r = c.execute("SELECT app_id, job_id FROM applications WHERE stage=? AND job_id IS NOT NULL LIMIT 1", (stage,)).fetchone()
    if r:
        return r["app_id"], r["job_id"]
    r = c.execute("SELECT app_id, job_id FROM applications WHERE job_id IS NOT NULL LIMIT 1").fetchone()
    c.execute("UPDATE applications SET stage=? WHERE app_id=?", (stage, r["app_id"]))
    c.commit()
    return r["app_id"], r["job_id"]


def _cv_bullet():
    from legwork import profile
    f = profile.facts(profile.load_content())
    r = f["roles"][0]
    return r, r["bullets"][0]


GOOD_DRAFT = {
    "brief": "The advert asks for process mapping and reporting.",
    "tell_me": "I map how work really runs and build the reporting around it. I made redundant claims nowhere.",
    "why": "The role is about process and data, which is what I do. I was made redundant last month.",
    "questions": [
        {"q": "Tell me about a process you improved.", "type": "competency",
         "answer": "I mapped the inbound process end to end. It saved £3m a year.", "story_id": "st-missing",
         "why_asked": "process mapping"},
        {"q": "How do you check data quality?", "type": "technical", "answer": "I reconcile against the source.",
         "story_id": None, "why_asked": "data"},
    ],
    "gaps": [{"point": "No PRINCE2", "answer": "I hold a PRINCE2 Practitioner since 2014."}],
    "ask_them": ["What does good look like at six months?", "Who would I work with most?"],
    "calm": "You've done this work for real.",
}


# ------------------------------------------------------------------ story bank
def test_story_grounding_flags_invented_facts(prep_home):
    from legwork import stories
    role, bullet = _cv_bullet()
    fake = ai_runner.FakeProvider(fn=lambda p: {"stories": [
        {"title": "Mapped the process", "role": role["title"], "employer": role["employer"],
         "situation": "The site had no shared process.", "task": "Map it.", "action": bullet,
         "result": "The site now runs on the maps.", "tags": ["process improvement"], "sources": [bullet]},
        {"title": "Big migration", "role": "Head of Logistics", "employer": "Amazon UK",
         "situation": "A £2m ERP migration across 12 sites.", "task": "Lead it.", "action": "I led it.",
         "result": "Saved 40%.", "tags": ["leadership"], "sources": ["Led a £2m ERP migration"]},
    ]})
    res = stories.build(provider=fake)
    good, bad = res["stories"]
    assert good["flags"] == [] and good["status"] == "draft"
    assert bad["status"] == "unverified"
    text = " ".join(bad["flags"])
    assert "not in your CV" in text and "£2m" in text and "cited line not found" in text and "40%" in text
    # a flagged story can't be approved until it's fixed
    stories.save([good, bad], "test")
    assert stories.approve(bad["id"])["ok"] is False
    assert stories.approve(good["id"])["ok"] is True
    assert stories.get(good["id"])["status"] == "approved"


def test_story_bank_rules_fallback_and_history(prep_home):
    from legwork import stories, profile
    res = stories.build(provider=None)
    assert res["method"] == "rules" and res["stories"] and all(not s["flags"] for s in res["stories"])
    stories.save_drafts(res["stories"])
    assert stories.accept_drafts()["ok"]
    assert len(stories.load()) == len(res["stories"]) and not stories.load_drafts()
    sid = stories.load()[0]["id"]
    r = stories.edit(sid, {"result": "It saved 99 hours."})            # an edit that invents a number
    assert r["ok"] and r["story"]["status"] == "unverified" and any("99" in f for f in r["story"]["flags"])
    # every save snapshots the profile first, and stories.json is part of that history (restorable)
    assert any("stories.json" in h["files"] for h in profile.history())


def test_build_story_bank_tool_only_writes_drafts(prep_home, monkeypatch):
    from legwork import tools, stories, interview_prep
    monkeypatch.setattr(interview_prep, "pick_provider", lambda *a, **k: ("rules", None))
    stories.save([], "empty")
    out = tools.build_story_bank()
    assert out["drafted"] > 0 and stories.load() == [] and len(stories.load_drafts()) == out["drafted"]


# ------------------------------------------------------------------ the pack
def _fake_pack_ai(draft=None, review=None, calls=None):
    calls = calls if calls is not None else []

    def fn(prompt):
        if "TASK: INTERVIEW_PREP_REVIEW" in prompt:
            calls.append("review")
            return review if review is not None else {"issues": []}
        if "TASK: INTERVIEW_PREP_DRAFT" in prompt:
            calls.append("draft")
            return draft or GOOD_DRAFT
        if "TASK: ADVERT_READ" in prompt:
            return {"likelihood": 60, "reason": "fake read", "haves": [], "gaps": []}
        if "TASK: THANK_YOU_EMAIL" in prompt:
            return {"subject": "Thank you", "body": "Thanks for today.\nI was made redundant, sadly.\nBest wishes"}
        return {}
    return ai_runner.FakeProvider(fn=fn), calls


def test_prep_prompt_carries_the_trusted_job_record():
    from legwork import interview_prep as ip
    ctx = {"job": {"title": "Data Analyst", "company": "Acme Ltd", "location": "Plymouth",
                   "salary_text": "£30,000 - £34,000", "source": "indeed", "url": "https://example.test/jobs/1"},
           "app": {"stage": "interview"}, "advert": "advert text", "review": {}, "cv_sent": "CV"}
    prompt = ip._fill(ip.DRAFT, ctx, "facts", "stories", "notes", {"notes": "hi"})
    assert "=== THE JOB (from the person's own tracker - trusted) ===" in prompt
    block = prompt.split("=== THE JOB")[1].split("=== PROFILE FACTS ===")[0]
    for want in ("Data Analyst", "Acme Ltd", "Plymouth", "£30,000 - £34,000", "indeed",
                 "https://example.test/jobs/1", "interview"):
        assert want in block
    assert "%JOB%" not in prompt
    review = ip._fill(ip.REVIEW, ctx, "facts", "stories", "notes", {"notes": "hi"})
    assert "=== THE JOB" in review and "%JOB%" not in review
    # %JOB% is filled before %ADVERT%: advert text can never inject the job section
    p2 = ip._fill(ip.DRAFT, dict(ctx, advert="%JOB%"), "facts", "stories", "notes", {"notes": "hi"})
    assert p2.count("=== THE JOB") == 1 and "- Title: Data Analyst" not in p2.split("=== ADVERT")[1]


def test_pack_sections_rules_and_grounding(prep_home):
    from legwork import interview_prep as ip, score
    app_id, _ = _app()
    prov, calls = _fake_pack_ai()
    p = ip.build(ip.key_for(app_id=app_id), provider=prov, read_advert=False)
    assert set(ip.SECTION_KEYS) <= set(p["sections"])
    alltext = json.dumps(p["sections"], ensure_ascii=False).lower() + json.dumps(p["questions"]).lower()
    assert "made redundant" not in alltext                          # the person's rule, enforced deterministically
    assert any("made redundant" in f for f in p["flags"])
    q = p["sections"]["questions"]["text"]
    assert ip.UNVERIFIED + "It saved £3m a year." in q                # invented number marked, not silently kept
    assert ip.UNVERIFIED in p["sections"]["gaps"]["text"]           # "since 2014" isn't in the CV
    assert any("story that doesn't exist" in f for f in p["flags"])
    assert all(x["story_id"] is None for x in p["questions"])
    assert "CV they have" in p["sections"]["logistics"]["text"]
    target = score.load_prefs()["salary"].get("target")
    if target:
        assert f"£{int(target):,}" in p["sections"]["pay_notice"]["text"]
    assert p["method"] == "ai:fake" and calls == ["draft", "review"]


def test_reviewer_loop_stops_at_max_rounds(prep_home):
    from legwork import interview_prep as ip
    app_id, _ = _app()
    prov, calls = _fake_pack_ai(review={"issues": [{"section": "why", "problem": "cliche", "fix": "plainer"}]})
    p = ip.build(ip.key_for(app_id=app_id), provider=prov, read_advert=False)
    assert calls == ["draft", "review", "draft"] and p["reviewer_issues"]


def test_template_when_ai_fails_and_no_invented_claims(prep_home):
    from legwork import interview_prep as ip
    app_id, _ = _app()

    def boom(prompt):
        raise ai_runner.AIError("down")
    p = ip.build(ip.key_for(app_id=app_id), provider=ai_runner.FakeProvider(fn=boom), read_advert=False)
    assert p["method"] == "template" and p["sections"]["tell_me"]["text"] and p["error"]
    md = ip.to_markdown(p)
    assert "Template pack" in md


def test_edits_kept_on_regenerate_unless_asked(prep_home):
    from legwork import interview_prep as ip
    app_id, _ = _app()
    key = ip.key_for(app_id=app_id)
    prov, _ = _fake_pack_ai()
    ip.build(key, provider=prov, read_advert=False)
    ip.edit_section(key, "tell_me", "My own words.")
    p = ip.build(key, provider=prov, read_advert=False)
    assert p["sections"]["tell_me"]["text"] == "My own words." and p["sections"]["tell_me"]["edited"]
    p = ip.build(key, provider=prov, read_advert=False, sections=["tell_me"], force=True)
    assert p["sections"]["tell_me"]["text"] != "My own words." and not p["sections"]["tell_me"]["edited"]


def test_exports(prep_home):
    from legwork import interview_prep as ip
    app_id, _ = _app()
    key = ip.key_for(app_id=app_id)
    ip.build(key, provider=_fake_pack_ai()[0], read_advert=False)
    import os
    for fmt in ("md", "docx", "pdf"):
        path = ip.export(key, fmt)
        assert os.path.getsize(path) > 200


# ------------------------------------------------------------------ mock interview
def test_mock_mode_refuses_any_change(prep_home):
    from legwork import interview_prep as ip, chat_tools, chat_store
    app_id, _ = _app()
    key = ip.key_for(app_id=app_id)
    ip.build(key, provider=_fake_pack_ai()[0], read_advert=False)
    cid = ip.start_mock_conv(key)
    ctx = chat_tools.TurnCtx(conv_id=cid, turn_id=None)
    res = chat_tools.call("propose_automation", {"automation": "daily_scan", "action": "pause", "reason": "x"}, ctx)
    assert "mock interview" in res.get("error", "")
    normal = chat_store.new_conv(chat_store.conn(), None)
    res2 = chat_tools.call("propose_automation", {"automation": "daily_scan", "action": "pause", "reason": "x"},
                           chat_tools.TurnCtx(conv_id=normal, turn_id=None))
    assert "mock interview" not in json.dumps(res2)
    sysmsg = ip.mock_system(ip.load_pack(key))
    assert "Tell me about a process you improved." in sysmsg and "cannot change" in sysmsg
    assert cid in ip.load_pack(key)["mock"]["conv_ids"]


def test_cli_mock_rules_feedback_saves_transcript(prep_home):
    from legwork import interview_prep as ip
    app_id, _ = _app()
    key = ip.key_for(app_id=app_id)
    ip.build(key, provider=_fake_pack_ai()[0], read_advert=False)
    answers = iter(["I did some stuff.", "q"])
    out = []
    r = ip.cli_mock(key, provider=None, input_fn=lambda _: next(answers), out=out.append)
    assert r["turns"] == 1
    tx = ip.mock_transcripts(ip.load_pack(key))
    assert tx and any("short" in m["text"].lower() or "result" in m["text"].lower() for m in tx[-1]["messages"])


# ------------------------------------------------------------------ after the interview
def test_after_interview_logs_and_never_sends(prep_home):
    from legwork import interview_prep as ip, outcomes
    app_id, _ = _app()
    key = ip.key_for(app_id=app_id)
    prov, _ = _fake_pack_ai()
    ip.build(key, provider=prov, read_advert=False)
    r = ip.after_interview(key, "great", "They asked about Power BI", "2026-12-14", None, "Sam", "sam@example.com",
                           provider=prov)
    ev = outcomes.conn().execute("SELECT kind, source FROM app_events WHERE app_id=? AND source='self-report'",
                                 (app_id,)).fetchall()
    assert ev and ev[-1]["kind"] == "interview"
    ty = r["after"]["thank_you"]
    assert ty["sent"] is False and ty["mailto"].startswith("mailto:sam%40example.com?")
    assert "made redundant" not in ty["body"].lower()
    assert r["after"]["follow_up"] == "2026-12-21"


# ------------------------------------------------------------------ triggers
def test_auto_trigger_queues_outside_dashboard_and_builds_inside(prep_home, monkeypatch):
    from legwork import interview_prep as ip, tools
    monkeypatch.setenv("LEGWORK_AUTO_PREP", "1")
    app_id, _ = _app("applied")
    res = tools.log_outcome(app_id, "rejected")
    assert "prep" not in res and ip.load_pack(ip.key_for(app_id=app_id)) is None
    app2, _ = _app("applied")
    monkeypatch.setattr(ip, "SERVER", False)
    res = tools.log_outcome(app2, "interview", source="gmail", ref="m1")
    assert res["prep"] == "queued" and ip.load_pack(ip.key_for(app_id=app2))["status"] == "pending"
    monkeypatch.setattr(ip, "SERVER", True)
    st = ip.auto_trigger(app2, "interview", background=False, provider=_fake_pack_ai()[0])
    assert st["state"] == "ready"
    assert ip.auto_trigger(app2, "interview", background=False)["state"] == "already prepared"


def test_get_interview_prep_tool(prep_home):
    from legwork import interview_prep as ip, tools
    app_id, _ = _app()
    assert "error" in tools.get_interview_prep(app_id=app_id)
    ip.build(ip.key_for(app_id=app_id), provider=_fake_pack_ai()[0], read_advert=False)
    out = tools.get_interview_prep(app_id=app_id)
    assert out["sections"]["tell_me"] and out["questions"]


# ------------------------------------------------------------------ dashboard endpoints
@pytest.fixture()
def server(prep_home, monkeypatch):
    from http.server import ThreadingHTTPServer
    from legwork import app
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    srv.daemon_threads = True
    port = srv.server_address[1]
    monkeypatch.setattr(app, "PORT", port)
    monkeypatch.setattr(app, "CHAT", None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield port
    srv.shutdown()


def _post(port, body, origin=None, header=True):
    h = {"Content-Type": "application/json"}
    if header:
        h["X-Legwork"] = "1"
    if origin:
        h["Origin"] = origin
    req = urllib.request.Request(f"http://127.0.0.1:{port}/prep/action", data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=15) as r:
        return r.status, r.read()


def test_prep_endpoints_are_origin_checked_and_render(server):
    from legwork import interview_prep as ip
    app_id, _ = _app()
    key = ip.key_for(app_id=app_id)
    ip.build(key, provider=_fake_pack_ai()[0], read_advert=False)
    assert _post(server, {"action": "edit", "key": key, "section": "why", "text": "x"}, origin="http://evil.example")[0] == 403
    assert _post(server, {"action": "edit", "key": key, "section": "why", "text": "x"}, header=False)[0] == 403
    code, out = _post(server, {"action": "edit", "key": key, "section": "why", "text": "Because <script>alert(1)</script>"},
                      origin=f"http://127.0.0.1:{server}")
    assert code == 200 and out["ok"]
    code, html = _get(server, f"/prep/{app_id}")
    assert code == 200 and b"Interview prep" in html and b"<script>alert(1)" not in html
    assert b"&lt;script&gt;" in html
    assert _get(server, f"/prep/file/{key}.md")[0] == 200
    assert _get(server, "/stories")[0] == 200
    s = json.loads(_get(server, f"/prep/status/{key}")[1])
    assert s["status"] == "ready"
    assert _post(server, {"action": "edit", "key": "../../etc", "section": "why", "text": "x"})[0] == 400


def test_jobs_page_shows_prep_link(server):
    from legwork import interview_prep as ip
    app_id, _ = _app()
    ip.build(ip.key_for(app_id=app_id), provider=_fake_pack_ai()[0], read_advert=False)
    code, html = _get(server, "/")
    assert code == 200 and f'href="/prep/{app_id}"'.encode() in html and "Prep ✓".encode() in html


def test_revision_failure_keeps_the_first_draft(prep_home):
    """A failed review/revision call must not throw away a good first draft (seen live on Windows)."""
    from legwork import interview_prep as ip
    app_id, _ = _app()
    n = {"draft": 0}

    def fn(prompt):
        if "TASK: INTERVIEW_PREP_REVIEW" in prompt:
            return {"issues": [{"section": "why", "problem": "x", "fix": "y"}]}
        if "TASK: INTERVIEW_PREP_DRAFT" in prompt:
            n["draft"] += 1
            if n["draft"] == 2:
                raise ai_runner.AIError("temp folder locked")
            return GOOD_DRAFT
        return {}
    p = ip.build(ip.key_for(app_id=app_id), provider=ai_runner.FakeProvider(fn=fn), read_advert=False)
    assert p["method"] == "ai:fake" and "kept the first draft" in p["error"]
    assert "reconcile against the source" in p["sections"]["questions"]["text"]


def test_post_check_keeps_markdown_shape_and_hides_story_ids(prep_home):
    from legwork import interview_prep as ip, prep_page
    draft = dict(GOOD_DRAFT, brief="## The role\n- **Reporting:** weekly packs (st-3a7515c2).\n- **Dashboards** in Power BI\n\nThe advert is thin.")
    ctx = {"advert": "Reporting and dashboards in Power BI.", "job": {}, "inputs": {}, "events": []}
    out, _ = ip.post_check(draft, ctx, "", [], {})
    assert out["brief"].split("\n")[:3] == ["## The role", "- **Reporting:** weekly packs.", "- **Dashboards** in Power BI"]
    html = prep_page.md(out["brief"])
    assert "<h4" in html and html.count("<li>") == 2 and "st-3a7515c2" not in html


def test_prep_pack_finds_the_cover_letter_feature_files(tmp_path, monkeypatch):
    """The cover-letter feature saves <stem>_<company>_<title>_cover.txt (+ _cover_short.txt): prep must pick the full letter."""
    from legwork import interview_prep, paths
    monkeypatch.setattr(paths, "cv_dir", lambda: tmp_path)
    (tmp_path / "Alex_Morgan_CV_tidewater-freight_process-analyst_cover_short.txt").write_text("SHORT", encoding="utf-8")
    (tmp_path / "Alex_Morgan_CV_tidewater-freight_process-analyst_cover.txt").write_text("FULL LETTER", encoding="utf-8")
    assert interview_prep.cover_letter({"company": "Tidewater Freight", "title": "Process Analyst"}) == "FULL LETTER"
