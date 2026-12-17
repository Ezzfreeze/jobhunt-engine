import json
import re

from legwork import outcomes


def test_job_action_slots_recover_with_reasons_and_retry_after_stall():
    from legwork import jobs_page

    apply_html = jobs_page.render_apply("job-1", {"apply": "doing", "apply_created_at": "2000-01-01T00:00:00", "apply_error": "AI session closed"})
    assert "Taking longer than usual" in apply_html and "AI session closed" in apply_html and "Retry" in apply_html
    cover_html = jobs_page.render_coverslot(
        "job-1", {"cover": {"state": "writing", "created_at": "2000-01-01T00:00:00"}}
    )
    assert "Taking longer than usual" in cover_html and "Retry" in cover_html
    failed_html = jobs_page.render_apply("job-1", {"apply": "failed", "apply_error": "AI session closed"})
    assert "AI session closed" in failed_html and "Retry" in failed_html


def test_dashboard_job_actions_check_response_and_report_failures():
    from legwork import jobs_page

    from legwork import profile
    prefs = profile.load_prefs()
    _, script = jobs_page.build([], prefs, {}, [], reads={})
    assert "actionRequest('/action'" in script
    from legwork import ui
    assert "actionRequest" in ui.shell(None, "Test", "", chat=None)


def test_profile_prep_cover_and_automation_helpers_handle_network_errors():
    from legwork import automations_page, cover_page, prep_page, profile_page

    assert "actionRequest" in profile_page.COMMON_JS
    assert "actionRequest" in prep_page.JS
    assert "actionRequest" in cover_page._script("job", "none", None)
    conn = __import__("legwork.db", fromlist=["init_db"]).init_db()
    try:
        from legwork import automation
        automation.ensure_tables(conn)
        _, auto_script = automations_page.build(automation.snapshot(conn))
    finally:
        conn.close()
    assert "actionRequest" in auto_script


def test_page_scripts_include_shared_action_helper_once(chat_server):
    from legwork import automation, db

    client = chat_server(chat_on=False)
    for path in ("/", "/profile", "/automations", "/prep", "/cv-studio"):
        status, page = client.get(path)
        assert status == 200, path
        source = page.decode("utf-8")
        assert source.count("async function actionRequest(") == 1, path
        assert "actionTrack(" not in source, path


def test_shell_uses_only_local_font_assets(chat_server):
    client = chat_server(chat_on=False)
    status, page = client.get('/')
    assert status == 200
    assert b"fonts.googleapis" not in page and b"fonts.gstatic" not in page
    assert b"/assets/fonts/Geist-Variable.woff2" in page
    assert b"/assets/fonts/GeistMono-Variable.woff2" in page
    from urllib.request import urlopen
    for filename in ("Geist-Variable.woff2", "GeistMono-Variable.woff2"):
        with urlopen(client.origin + "/assets/fonts/" + filename) as response:
            assert response.status == 200 and response.headers.get_content_type() == "font/woff2"
            assert response.read().startswith(b"wOF2")


def test_studio_progress(chat_server):
    from legwork import pipeline

    client = chat_server(chat_on=False)
    client.token = re.search(rb'name="pipeline-token" content="([^"]+)"', client.get('/')[1])[1].decode()
    data = json.loads(re.search(rb'id="studio-data">(.*?)</script>', client.get('/')[1])[1])
    jid = data['roles'][0]['id']
    save = dict(action='save_job', job_id=jid, saved=True)
    assert client.post('/action', save)[0] == 200
    c = outcomes.conn()
    assert c.execute('SELECT status FROM jobs WHERE job_id=?', (jid,)).fetchone()[0] == 'shortlisted'
    assert not c.execute('SELECT 1 FROM applications WHERE job_id=?', (jid,)).fetchone()
    advance = dict(action='pipeline_stage', job_id=jid, from_stage='saved', stage='applied')
    assert client.post('/action', advance)[0] == 200
    assert client.post('/action', advance)[0] == 409
    assert client.post('/action', save)[0] == 409
    aid, = c.execute('SELECT app_id FROM applications WHERE job_id=?', (jid,)).fetchone()
    move = dict(action='pipeline_stage', app_id=aid, from_stage='applied', stage='interview')
    assert client.post('/action', move)[0] == 200
    assert client.post('/action', move)[0] == 409
    assert c.execute('SELECT kind FROM app_events WHERE app_id=?', (aid,)).fetchone()[0] == 'interview'
    assert not c.execute('SELECT 1 FROM agent_tasks WHERE job_id=?', (jid,)).fetchone()
    c.close()


def test_prepared_pipeline_mark_applied_resumes_dispatch(chat_server, monkeypatch):
    from legwork import dispatch
    client = chat_server(chat_on=False)
    client.token = re.search(rb'name="pipeline-token" content="([^"]+)"', client.get('/')[1])[1].decode()
    c = outcomes.conn()
    jid = c.execute('SELECT job_id FROM jobs WHERE excluded=0 ORDER BY score DESC LIMIT 1').fetchone()[0]
    app_id, = c.execute("INSERT INTO applications (job_id,title,company,url,applied_at,method,stage,updated_at) "
                        "SELECT job_id,title,company,url,datetime('now'), 'claude','prepared',datetime('now') FROM jobs WHERE job_id=? "
                        "RETURNING app_id", (jid,)).fetchone()
    c.commit()
    moved = []
    monkeypatch.setattr(dispatch, 'on_application_moved', lambda aid: moved.append(aid))
    assert client.post('/action', dict(action='pipeline_stage', app_id=app_id, from_stage='prepared', stage='applied'))[0] == 200
    assert moved == [app_id]
    c.close()


def test_readonly_preview(chat_server):
    client = chat_server(read_only=True)
    client.token = re.search(rb'name="pipeline-token" content="([^"]+)"', client.get('/')[1])[1].decode()
    assert client.post('/action', dict(action='save_job', job_id='demo', saved=True))[0] == 403


def test_advert_is_text():
    from legwork.studio import dashboard
    example = '</script><b>example</b>'
    page, _ = dashboard([{'description': example}], [], set(), lambda j: '—')
    assert example not in page
    assert json.loads(re.search(r'id="studio-data">(.*?)</script>', page)[1])['roles'][0]['description'] == example


def test_fit_lines_shorten_evidence_and_desirable_gaps_without_losing_the_source():
    from legwork.studio import _clean_chip

    strength = (
        "Subcontractor coordination, works assurance and managing live operational priorities "
        "(Network Construction Supervisor at Wildanet, managing… )"
    )
    text, tag, evidence = _clean_chip(strength)
    assert len(text) <= 70 and text.endswith("…") and "(" not in text
    assert evidence == "Network Construction Supervisor at Wildanet, managing…"
    assert tag == ""

    text, tag, evidence = _clean_chip(
        "No specific Airtable experience (desirable, though strong on comparable databases and job systems)")
    assert text == "No specific Airtable experience"
    assert tag == "desirable"
    assert evidence == "though strong on comparable databases and job systems"


def test_reason_panel_sorts_must_have_gaps_and_builds_a_short_fit_summary():
    from legwork.studio import reason_panel

    panel = reason_panel({
        "reasons": ["Likelihood 75% — have: "
                    "Subcontractor coordination, works assurance and managing live operational priorities "
                    "(Network Construction Supervisor at Wildanet, managing…); gaps: "
                    "No specific Airtable experience (desirable, though strong on comparable databases and job systems), "
                    "No rail sector or railway signalling knowledge or experience"],
        "likelihood": 64,
        "is_read": True,
    })

    assert [gap["text"] for gap in panel["gaps"]] == [
        "No rail sector or railway signalling knowledge or experience",
        "No specific Airtable experience",
    ]
    assert panel["gap_tags"] == ["", "desirable"]
    assert len(panel["reason_line"]) <= 110
    assert " · No rail sector or railway" in panel["reason_line"]
    assert "Wildanet" not in panel["reason_line"]


def test_reason_panel_does_not_use_a_gap_dump_as_the_likelihood_explanation():
    from legwork.studio import reason_panel

    panel = reason_panel({
        "reasons": ["Likelihood 75% — have: Strong operations planning; detailed controls; gaps: no rail knowledge (desirable), No direct experience with rail-specific RISQS audits or Sentinel coordination/handovers, No specific Airtable experience (desirable, though strong on comparable databases and job systems) (read full advert: relevant operations background)"],
        "likelihood": 64,
        "is_read": True,
    })

    # The one-line why names the biggest MUST-HAVE gap, not a nice-to-have.
    assert panel["verdict"] == "Strong operations planning · No direct experience with rail-specific RISQS audits or Sentinel…"
    assert "Airtable" not in panel["verdict"] and len(panel["reason_line"]) <= 110


def test_reason_panel_splits_parenthetical_desirable_tags_and_shortens_chips():
    from legwork.studio import reason_panel

    panel = reason_panel({
        "reasons": ["Likelihood 75% — have: Supervising contractor teams (Network Construction Supervisor at ExampleCo), Strong spreadsheets and operational systems (Excel, SQL, SharePoint), Documentation and audit-ready records; gaps: No railway signalling knowledge (desirable), No direct experience with rail-specific RISQS audits or Sentinel coordination/handovers, No specific Airtable experience (desirable, though strong on comparable databases and job systems) (read full advert: operations fit)"],
        "likelihood": 75,
        "is_read": True,
    })

    assert panel["haves"][0]["text"] == "Supervising contractor teams"
    assert "Network Construction Supervisor" in panel["haves"][0]["title"]
    assert panel["haves"][1]["text"] == "Strong spreadsheets and operational systems"
    assert len(panel["haves"]) == 3
    assert panel["haves"][1]["evidence"] == "Excel, SQL, SharePoint"
    # must-have gaps first; long lines cut at a word boundary (<= 70 chars), full text kept in title
    assert panel["gaps"][0]["text"] == "No direct experience with rail-specific RISQS audits or Sentinel…"
    assert not panel["gaps"][0]["desirable"]
    assert panel["gaps"][1]["text"] == "No railway signalling knowledge" and panel["gaps"][1]["desirable"]
    assert panel["gaps"][2]["text"] == "No specific Airtable experience"
    assert panel["gaps"][2]["evidence"] == "though strong on comparable databases and job systems"
    assert panel["gap_tags"] == ["", "desirable", "desirable"]
    assert all(len(item["text"]) <= 70 for item in panel["haves"] + panel["gaps"])
    assert panel["reason_line"].startswith("Supervising contractor teams · No direct experience")
    assert panel["more_haves"] == 0 and panel["more_gaps"] == 0


def test_studio_cards_respect_advert_reads_and_offer_not_for_me():
    """Studio must not undo advert reading: read roles first, unread ones labelled, and every card can be skipped."""
    from legwork.paths import resource
    js = resource("studio.js").read_text(encoding="utf-8")
    assert "dataset.read !== '0'" in js                      # read state comes from the board row
    assert "matches = [...live].sort" in js and "b.likelihood" in js  # one likelihood-first ranking on Today
    assert "jh-unread" in js and "'not read yet'" in js      # unread roles are labelled
    assert "' pts'" not in js and "est. ${j.likelihood}%" in js
    assert "Ranking factors:" in js
    assert "nfm jh-nfm" in js and "dataset.job = j.id" in js  # reuses the board's Not-for-me popup
    assert "new MutationObserver(() => route())" in js       # skipped roles vanish from Studio


def test_dashboard_contains_live_local_time_hero_and_reader_styles(chat_server):
    from legwork.paths import resource

    js = resource("studio.js").read_text(encoding="utf-8")
    css = resource("studio.css").read_text(encoding="utf-8")
    svg = resource("coast.svg").read_text(encoding="utf-8")
    assert "Late one - the board will still be here in the morning" in js
    assert "Late night" in js and "Good ' + period" in js
    assert "setTimeout(() => {" in js and "updateHeroAtNextHour();" in js
    assert "prefers-reduced-motion" in css
    assert "Show all ${items.length}" in js and "items.slice(0, 3)" in js
    assert "fit-columns" in js and "jh-more-toggle" in js
    assert ".jh-gap-tag" in css

    for period in ("dawn", "morning", "afternoon", "evening", "night"):
        assert f"data-time-period={period}" in css
        assert f"data-theme=dark] #studio .coastal[data-time-period={period}]" in css
    for part in ("sky", "sun", "moon", "stars", "clouds", "water", "far-hill", "trees-far",
                 "lighthouse", "lighthouse-beam"):
        assert f'class="coast-{part}' in svg
    for part in ("sky", "sun", "moon", "star", "cloud", "water", "far-hill", "tree", "lighthouse", "beam"):
        assert f"--coast-{part}" in css
    assert "1.2s" in css
    assert "opacity:0" in css and "opacity:1" in css

    client = chat_server(chat_on=False)
    status, raw = client.get("/")
    assert status == 200
    assert b"data-time-period" in raw


def test_cv_slots_show_ready_files_failure_reason_and_retry_timeout():
    from legwork import jobs_page, app, db

    ready = jobs_page.render_cvslot("job-1", {
        "draft": "done", "cv_url": "/pdf/job-1", "cv_docx": "/cv/job-1",
    })
    assert 'href="/pdf/job-1"' in ready and 'href="/cv/job-1"' in ready
    assert '>CV ready - </span>' in ready and '>Open PDF</a>' in ready
    failed = jobs_page.render_cvslot("job-1", {"draft": "failed", "draft_error": "PDF renderer is unavailable"})
    assert "PDF renderer is unavailable" in failed and "Retry" in failed and "draftcv" in failed
    building = jobs_page.render_cvslot("job-1", {"draft": "queued"})
    assert "Building your CV" in building
    old = (jobs_page.dt.datetime.now() - jobs_page.dt.timedelta(seconds=21)).isoformat(timespec="seconds")
    timed_out = jobs_page.render_cvslot("job-1", {"draft": "doing", "draft_created_at": old})
    assert "Taking longer than usual" in timed_out and ">Retry</button>" in timed_out
    recent = jobs_page.render_cvslot("job-1", {
        "draft": "doing", "draft_created_at": jobs_page.dt.datetime.now().isoformat(timespec="seconds"),
    })
    assert "Building CV" in recent


def test_state_poll_passes_task_error_and_creation_time_to_cv_slot(home):
    from legwork import app, db, demo

    demo.build(home)
    conn = db.init_db()
    job = dict(conn.execute("SELECT * FROM jobs ORDER BY score DESC LIMIT 1").fetchone())
    task_id = db.enqueue_task(conn, job["job_id"], "draft_cv")
    db.set_task(conn, task_id, "failed", "renderer stopped")
    scored = [dict(job, reasons=[], score=job.get("score") or 0)]
    state = app.build_state(conn, scored, prefs={"candidate": {"name": "Alex Morgan"}})[job["job_id"]]
    rendered = app.state_html(scored, {job["job_id"]: state}, c=conn)[job["job_id"]]["cvslot"]
    assert "renderer stopped" in rendered and "Retry CV" in rendered
    conn.close()


def test_cover_letter_failure_slot_exposes_reason_and_retry():
    from legwork import jobs_page

    rendered = jobs_page.render_coverslot("job-1", {
        "cover": {"state": "failed", "error": "No provider is configured"},
    })
    assert "No provider is configured" in rendered and "coverbtn" in rendered


def test_legwork_entrypoint_and_dashboard_brand(chat_server):
    """The Legwork entry point exists in pyproject, and the dashboard renders Legwork + logo + favicon."""
    from pathlib import Path
    from legwork.paths import resource
    root = Path(__file__).resolve().parents[1]
    toml_text = (root / "pyproject.toml").read_text(encoding="utf-8")
    try:
        import tomllib
        scripts = tomllib.loads(toml_text)["project"]["scripts"]
    except ImportError:  # Python 3.10
        scripts_block = re.search(r"\[project\.scripts\](.*?)(?:\n\[|\Z)", toml_text, re.S).group(1)
        scripts = dict(re.findall(r'^(\w+)\s*=\s*"([^"]+)"', scripts_block, re.M))
    assert scripts == {"legwork": "legwork.cli:main"}

    brand_svgs = ("logo-mark.svg", "logo-mark-light.svg", "logo-mark-mono.svg", "logo-mark-mono-white.svg",
                  "logo-wordmark.svg", "logo-wordmark-light.svg", "favicon.svg")
    for name in (*brand_svgs, "brand.md"):
        pkg_copy = resource(f"brand/{name}").read_text(encoding="utf-8")
        doc_copy = (root / "docs" / "brand" / name).read_text(encoding="utf-8")
        assert pkg_copy == doc_copy and pkg_copy.strip()

    mark_path = re.search(r'<path d="([^"]+)"', resource("brand/logo-mark.svg").read_text(encoding="utf-8")).group(1)
    for svg_name in brand_svgs:
        assert mark_path in resource(f"brand/{svg_name}").read_text(encoding="utf-8")
    assert 'fill="#000000"' in resource("brand/logo-mark-mono.svg").read_text(encoding="utf-8")
    assert 'fill="#ffffff"' in resource("brand/logo-mark-mono-white.svg").read_text(encoding="utf-8")
    assert 'fill="#e8f3dc"' in resource("brand/logo-mark-light.svg").read_text(encoding="utf-8")
    assert 'fill="#edf4eb"' in resource("brand/logo-wordmark-light.svg").read_text(encoding="utf-8")

    client = chat_server(chat_on=False)
    status, raw = client.get("/")
    html = raw.decode("utf-8")
    assert status == 200
    assert "<title>Jobs · Legwork</title>" in html
    assert 'class="lw-mark"' in html and mark_path in html
    # theme CSS may be inline or in the versioned /assets/*.css the page links to
    css = html
    for href in re.findall(r'href="(/assets/[^\"]+\.css[^\"]*)"', html):
        a_status, a_raw = client.get(href)
        assert a_status == 200, href
        css += a_raw.decode("utf-8")
    assert "prefers-color-scheme:dark" in css and "html:not([data-theme=light])" in css
    assert "html[data-theme=dark]" in css and ".lw-mark>rect{fill:var(--lw-bg)}" in css
    assert 'href="/favicon.svg"' in html
    assert 'href="/#today"' in html and 'class="jh-brand"' in html

    f_status, fav = client.get("/favicon.svg")
    assert f_status == 200 and mark_path.encode("utf-8") in fav
    for svg_name in brand_svgs:
        m_status, asset = client.get(f"/brand/{svg_name}")
        assert m_status == 200 and mark_path.encode("utf-8") in asset
