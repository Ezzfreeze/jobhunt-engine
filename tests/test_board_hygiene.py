"""Board hygiene regressions. All AI and mailbox behavior is faked; no network is used."""
import json
import urllib.parse

import pytest

from jobhunt import advert_read, apply_queue, cli, dispatch, email_ingest, imap_alerts, profile, profile_page, score, sources
from jobhunt import suspicious, triage


@pytest.fixture()
def board(home):
    from jobhunt import db, demo

    demo.build(home)
    c = advert_read.conn()
    c.execute("DELETE FROM jobs")
    c.execute("DELETE FROM reviews")
    c.execute("DELETE FROM advert_reads")
    c.commit()
    yield c
    c.close()


def insert_job(c, *, title, company="Example Ltd", url=None, description="", status="new", score_value=60):
    jid = score.job_id({"url": url or f"https://jobs.example/{title.lower().replace(' ', '-')}", "title": title})
    c.execute("""INSERT OR REPLACE INTO jobs
        (job_id, source, title, company, location, workstyle, url, description, score,
         breakdown_json, reasons_json, flags_json, excluded, duplicate_of, status)
        VALUES (?, 'seed', ?, ?, 'Bristol', 'hybrid', ?, ?, ?, '{}', '[]', '[]', 0, NULL, ?)""",
              (jid, title, company, url or f"https://jobs.example/{title.lower().replace(' ', '-')}",
               description, score_value, status))
    c.commit()
    return jid


def fake_triage(monkeypatch, fn):
    class Fake:
        def __init__(self):
            self.prompts = []

        def json(self, prompt, timeout=120):
            self.prompts.append(prompt)
            return fn(prompt)

    provider = Fake()
    monkeypatch.setattr(advert_read, "pick_provider", lambda *a, **k: ("fake", provider))
    return provider


def test_adzuna_uses_one_exact_phrase_query_per_title_and_exclusions(monkeypatch, home):
    prefs = {
        "harvest": {"searches": [["stopgap", "team leader", "local"],
                                  ["dream", "business analyst", "remote"],
                                  ["dream", "business analyst", "local"],
                                  ["dream", "process analyst", "local"]]},
        "scoring": {"title_exclude": ["dental nurse", "HGV driver"]},
    }
    assert sources.adzuna_queries(prefs) == [
        ("business analyst", False), ("process analyst", True), ("team leader", True),
    ]
    calls = []
    monkeypatch.setattr(sources, "_get_json", lambda url, **_: calls.append(url) or {"results": []})
    prefs.update(salary={"floor": 30000}, location={"search_town": "Bristol", "search_radius_miles": 20})
    sources.fetch_adzuna(prefs, {"enabled": True, "app_id": "id", "app_key": "key", "daily_call_limit": 20})
    params = [urllib.parse.parse_qs(urllib.parse.urlsplit(url).query) for url in calls]
    assert len(params) == 3
    assert all("what_or" not in p and "what_phrase" in p for p in params)
    assert [p["what_phrase"][0] for p in params] == ["business analyst", "process analyst", "team leader"]
    assert all(p["what_exclude"] == ["dental nurse HGV driver"] for p in params)


def test_triage_batches_caches_and_drops_with_reason(board, monkeypatch):
    ids = [insert_job(board, title=f"Role {i}", company="Clinic", score_value=60) for i in range(65)]
    calls = []

    def answer(prompt):
        rows = json.loads(prompt.split("=== TITLES ===\n", 1)[1])
        calls.append(rows)
        return [{"job_id": row["job_id"], "keep": row["job_id"] != ids[0], "why": "wrong role"}
                for row in rows]

    provider = fake_triage(monkeypatch, answer)
    prefs = score.load_prefs()
    prefs["review"] = {"triage_max": 300}
    result = triage.run(board, prefs)
    assert result["triaged"] == 65 and result["dropped"] == 1
    assert [len(batch) for batch in calls] == [60, 5]
    assert "two tracks" in provider.prompts[0].lower()
    assert board.execute("SELECT status FROM jobs WHERE job_id=?", (ids[0],)).fetchone()[0] == "skipped"
    assert board.execute("SELECT reason FROM fit_feedback WHERE job_id=?", (ids[0],)).fetchone()[0] == \
        "off-target title (triage): wrong role"
    assert triage.run(board, prefs)["triaged"] == 0
    from jobhunt import fit_feedback
    assert fit_feedback.restore_triage(ids[0])["restored"]
    assert board.execute("SELECT status FROM jobs WHERE job_id=?", (ids[0],)).fetchone()[0] == "new"


def test_triage_cap_failure_and_strict_json_keep_roles(board, monkeypatch):
    ids = [insert_job(board, title=f"Analyst {i}") for i in range(4)]
    prefs = score.load_prefs()
    prefs["review"] = {"triage_max": 2}
    provider = fake_triage(monkeypatch, lambda _prompt: {"not": "a list"})
    first = triage.run(board, prefs)
    assert first["triaged"] == 2 and first["dropped"] == 0
    assert board.execute("SELECT status FROM jobs WHERE job_id=?", (ids[0],)).fetchone()[0] == "new"
    assert triage.run(board, prefs)["triaged"] == 0
    assert len(provider.prompts) == 1
    assert triage.validate([{"job_id": ids[0], "keep": 1, "why": "not bool"}], [ids[0]]) is None


def test_triage_skips_silently_when_no_ai(board, monkeypatch):
    jid = insert_job(board, title="Dental Nurse")
    monkeypatch.setattr(advert_read, "pick_provider", lambda *a, **k: ("rules", None))
    assert triage.run(board, score.load_prefs()) == {"triaged": 0, "dropped": 0, "skipped": "no AI"}
    assert board.execute("SELECT status FROM jobs WHERE job_id=?", (jid,)).fetchone()[0] == "new"


def test_suspicious_detector_recognizes_cv_bridge_payment_and_same_domain_signup():
    prefs = {"scoring": {"suspicious_posters": ["cv-bridge"]}}
    result = suspicious.evaluate(
        {"company": "CV-BRIDGE LTD", "url": "https://cv-bridge.co.uk/jobs/project-coordinator"},
        "Project Coordinator. Pay a CV review fee to continue.",
        apply_url="https://cv-bridge.co.uk/create-account", prefs=prefs)
    assert result["legitimacy"] == "suspicious"
    assert any("cv-bridge" in row["evidence"].lower() for row in result["signals"])
    assert any("fee" in row["evidence"].lower() for row in result["signals"])
    assert any("account" in row["evidence"].lower() for row in result["signals"])
    fetched = type("Fetched", (), {"note": "source=adzuna; apply=https://cv-bridge.co.uk/create-account",
                                    "final_url": "https://jobs.example/role", "raw_html": ""})()
    assert "cv-bridge.co.uk/create-account" in suspicious.apply_url_from_fetched({"url": "https://www.adzuna.co.uk/jobs/1"}, fetched)
    generic = suspicious.evaluate({"company": "Confidential", "url": "https://jobs.example/1"}, "Generic role.")
    assert generic["legitimacy"] == "check"
    applicants_only = suspicious.evaluate({"company": "Acme", "applicant_count": 900}, "Normal advert.")
    assert applicants_only["legitimacy"] == "ok"


def test_advert_reader_validates_legitimacy_field():
    parsed = advert_read.validate({"likelihood": 60, "legitimacy": "check", "legitimacy_reason": "Employer is unnamed"},
                                  "profile", advert_read.DEFAULTS)
    assert parsed["legitimacy"] == "check" and parsed["legitimacy_reason"] == "Employer is unnamed"
    with pytest.raises(ValueError):
        advert_read.validate({"likelihood": 60, "legitimacy": "maybe"}, "profile", advert_read.DEFAULTS)


def test_flagging_removes_apply_queue_and_supports_restore_and_remove(board, monkeypatch, home):
    jid = insert_job(board, title="Project Coordinator")
    assert apply_queue.queue(jid)["ok"]
    flagged = suspicious.flag_job(board, jid, "Apply page requests account payment")
    assert flagged["ok"] and board.execute("SELECT status FROM jobs WHERE job_id=?", (jid,)).fetchone()[0] == "flagged"
    assert apply_queue.list_queue() == []
    assert suspicious.restore_flag(board, jid)["ok"]
    assert board.execute("SELECT status FROM jobs WHERE job_id=?", (jid,)).fetchone()[0] == "new"
    assert suspicious.flag_job(board, jid, "same evidence")["ok"]
    assert suspicious.remove_flag(board, jid)["ok"]
    assert board.execute("SELECT status FROM jobs WHERE job_id=?", (jid,)).fetchone()[0] == "removed"


def test_flag_cli_and_mcp_restore(board, capsys):
    jid = insert_job(board, title="Project Coordinator")
    assert cli.main(["flag", jid, "--evidence", "Own-domain account wall"]) == 0
    assert "Flagged" in capsys.readouterr().out
    from jobhunt import tools
    assert tools.restore_flag(jid)["ok"]
    assert board.execute("SELECT status FROM jobs WHERE job_id=?", (jid,)).fetchone()[0] == "new"


def test_suspicious_status_hidden_and_check_chip_visible(board):
    from jobhunt import jobs_page

    normal = insert_job(board, title="Project Coordinator", company="Acme")
    flagged = insert_job(board, title="Project Coordinator", company="CV Bridge", url="https://cv-bridge.co.uk/job")
    checked = insert_job(board, title="Analyst", company="Confidential", url="https://jobs.example/analyst")
    suspicious.flag_job(board, flagged, "No employer; account wall")
    suspicious.record(board, checked, "check", "No named employer", [{"signal": "unnamed-employer", "evidence": "Confidential"}])
    prefs = score.load_prefs()
    prefs["report"]["min_score_to_list"] = 0
    scored = score.score_all([dict(r) for r in board.execute("SELECT * FROM jobs WHERE status='new'")], prefs)
    body, _ = jobs_page.build(scored, prefs, {}, [], reads={}, conn=board)
    assert normal in body and checked in body
    assert 'data-job="' + flagged not in body
    assert "Check employer" in body
    assert 'id="hidden-roles"' in body and "No employer; account wall" in body


def test_queue_likelihood_uses_discover_decoration_path(board, monkeypatch):
    from jobhunt import track_record

    jid = insert_job(board, title="Business Analyst", description="Power BI SQL reporting", score_value=60)
    apply_queue.queue(jid)
    monkeypatch.setattr(track_record, "enabled", lambda _prefs: True)
    monkeypatch.setattr(track_record, "load_model", lambda *a, **k: object())
    monkeypatch.setattr(track_record, "predict_many", lambda jobs, model, prefs=None: {jid: {"adjusted": 45}})
    board.execute("UPDATE jobs SET reasons_json=? WHERE job_id=?", (json.dumps(["Likelihood 45% — read full advert: full read"]), jid))
    board.execute("INSERT INTO reviews(job_id,likelihood,reason,haves_json,gaps_json,reviewed) VALUES (?,45,'read','[]','[]','2026-12-16')", (jid,))
    board.commit()
    queue_row = apply_queue.list_queue()[0]
    board_row = dict(board.execute("SELECT * FROM jobs WHERE job_id=?", (jid,)).fetchone())
    discover = score.decorate_jobs([board_row], conn=board)[0]
    assert queue_row["likelihood"] == discover["likelihood"] == 45
    assert queue_row["likelihood_label"] == discover["likelihood_label"]


def test_title_exclusion_validation_preview_snapshot_and_whole_phrase(board, monkeypatch, home):
    from jobhunt import db, rescore_db

    dental = insert_job(board, title="Dental Nurse", company="Clinic")
    unrelated = insert_job(board, title="Nurse Coordinator", company="Hospital")
    old = profile.load_prefs()
    _, errors = profile.apply_settings(old, {"title_exclude": ["x"]})
    assert errors
    _, errors = profile.apply_settings(old, {"title_exclude": ["[a-z]+"]})
    assert errors
    code, preview = profile_page.handle_action({"action": "settings_preview", "form": {"title_exclude": ["dental nurse"]}})
    assert code == 200 and preview["would_hide"] == 1
    profile_page.handle_action({"action": "settings_save", "form": {"title_exclude": ["dental nurse"]}})
    assert profile.history() and profile.load_prefs()["scoring"]["title_exclude"] == ["dental nurse"]
    assert score.check_exclude({"title": "Senior Dental Nurse"}, profile.load_prefs())[0]
    assert not score.check_exclude({"title": "Dental Nursing Coordinator"}, profile.load_prefs())[0]
    rescore_db.rescore(db.init_db())
    assert board.execute("SELECT excluded FROM jobs WHERE job_id=?", (dental,)).fetchone()[0] == 1
    assert board.execute("SELECT excluded FROM jobs WHERE job_id=?", (unrelated,)).fetchone()[0] == 0


def test_profile_page_has_blocked_title_editor_and_server_count(board):
    from jobhunt import profile_page

    body, _ = profile_page.build()
    assert "Never show me these jobs" in body
    code, result = profile_page.handle_action({"action": "settings_preview", "form": {"title_exclude": ["Dental Nurse"]}})
    assert code == 200 and isinstance(result["would_hide"], int)


def test_not_for_me_title_block_proposal_requires_confirmed_save(board):
    from jobhunt import jobs_page

    jid = insert_job(board, title="Dental Nurse - Private Clinic")
    phrase = profile.title_block_candidate("Dental Nurse - Private Clinic")
    assert phrase == "dental nurse"
    proposal = profile_page.handle_action({"action": "title_block_preview", "phrase": phrase})
    assert proposal[0] == 200 and proposal[1]["would_hide"] >= 1
    assert phrase not in profile.load_prefs()["scoring"].get("title_exclude", [])
    saved = profile_page.handle_action({"action": "title_block_save", "phrase": phrase})
    assert saved[0] == 200 and profile.load_prefs()["scoring"]["title_exclude"] == [phrase]
    assert profile.history()


def test_wizard_asks_once_for_blocked_titles(monkeypatch):
    from types import SimpleNamespace
    from jobhunt import setup as setup_module

    prompts = []
    wizard = setup_module.Wizard(SimpleNamespace(yes=False, dry_run=True, force=True, provider="none", cv=None,
                                                 town="Bristol", nearby="", radius=25, no_remote=False, floor=30000,
                                                 main_family=None, stopgap_family=None, exclude="", interview=False,
                                                 answers=None, connect="", name=""),
                                input_fn=lambda prompt="": prompts.append(prompt) or "dental nurse", out=lambda _: None)
    # This focused test drives the pure collector rather than the full setup wizard's unrelated prompts.
    assert callable(getattr(wizard, "ask_title_excludes", None))
    assert wizard.ask_title_excludes() == ["dental nurse"]
    assert sum("Any kinds of job you never want to see?" in p for p in prompts) == 1


def test_dispatch_apply_prompt_has_account_wall_and_ats_allowlist(board, monkeypatch):
    jid = insert_job(board, title="Project Coordinator", company="CV Bridge")
    board.execute("INSERT INTO agent_tasks(job_id,action,status) VALUES (?,'apply','queued')", (jid,))
    task = board.execute("SELECT * FROM agent_tasks WHERE job_id=?", (jid,)).fetchone()
    monkeypatch.setattr(dispatch, "cli_hint", lambda: "jobhunt cli")
    prompt = dispatch.prompt_for(board, task, "claude")
    for term in ("account", "payment", "jobhunt flag", "Workday", "Greenhouse", "Lever", "Ashby",
                 "Teamtailor", "SuccessFactors", "Oracle", "Workable", "PeopleHR", "iCIMS",
                 "SmartRecruiters", "Jobvite", "TalentLink", "NHS Jobs", "Civil Service Jobs"):
        assert term.lower() in prompt.lower()
    assert "Never create accounts on the poster's site" in prompt
    assert "don't create accounts on the poster's own site" in dispatch.rules().lower()


INDEED_ALERT = """From: Indeed Alerts <alert@indeed.com>
Subject: Jobs matching your search
Content-Type: text/html; charset=utf-8

<html><body>
<table><tr><td><a href="https://uk.indeed.com/rc/clk?jk=abc123def456&amp;from=email">Project Coordinator</a>
<div>Example Employer · Bristol</div></td></tr></table>
<table><tr><td><a href="https://uk.indeed.com/pagead/clk?jk=aa11bb22cc33&amp;ad=1">Business Analyst</a>
<div>Other Employer · Remote</div></td></tr></table>
</body></html>
"""


def test_indeed_alert_links_keep_each_job_key_and_normalize():
    from email import message_from_string

    jobs = imap_alerts.parse(message_from_string(INDEED_ALERT))
    assert [job["url"] for job in jobs] == [
        "https://uk.indeed.com/viewjob?jk=abc123def456",
        "https://uk.indeed.com/viewjob?jk=aa11bb22cc33",
    ]
    normalized = email_ingest.normalize([{"title": "Analyst", "url": "https://uk.indeed.com/rc/clk?jk=abc123"}], "indeed-alert")
    assert normalized[0]["url"] == "https://uk.indeed.com/viewjob?jk=abc123"


def test_alert_relink_dry_run_and_repair_uses_per_job_ids(board, monkeypatch, tmp_path):
    from email import message_from_string

    first = insert_job(board, title="Project Coordinator", company="Example Employer", url="https://uk.indeed.com/jobs?q=coordinator")
    second = insert_job(board, title="Business Analyst", company="Other Employer", url="https://uk.indeed.com/jobs?q=analyst")
    messages = [message_from_string(INDEED_ALERT)]
    monkeypatch.setattr(imap_alerts, "fetch", lambda prefs, **kwargs: messages)
    prefs = {"alerts": {"enabled": True, "imap_user": "fake@example.test"}}
    from jobhunt import indeed_relink
    dry = indeed_relink.relink(prefs, dry_run=True, c=board)
    assert dry["relinked"] == 2 and dry["written"] is False
    assert board.execute("SELECT url FROM jobs WHERE job_id=?", (first,)).fetchone()[0].endswith("jobs?q=coordinator")
    done = indeed_relink.relink(prefs, dry_run=False, c=board)
    assert done["relinked"] == 2 and done["written"] is True
    assert board.execute("SELECT url FROM jobs WHERE job_id=?", (first,)).fetchone()[0] == "https://uk.indeed.com/viewjob?jk=abc123def456"
    assert board.execute("SELECT url FROM jobs WHERE job_id=?", (second,)).fetchone()[0] == "https://uk.indeed.com/viewjob?jk=aa11bb22cc33"


def test_alerts_relink_cli_is_registered():
    parser = cli.build_parser()
    args = parser.parse_args(["alerts", "relink", "--dry-run"])
    assert args.aact == "relink" and args.dry_run is True


def test_mcp_server_registers_flag_and_restore(board):
    pytest.importorskip("mcp")
    import asyncio
    from jobhunt import mcp_server, tools

    server = mcp_server.build_server()
    names = {tool.name for tool in asyncio.run(server.list_tools())}
    assert "flag_job" in names
    jid = insert_job(board, title="Project Coordinator")
    assert tools.flag_job(jid, "account wall")["ok"]
    assert tools.restore_flag(jid)["ok"]
