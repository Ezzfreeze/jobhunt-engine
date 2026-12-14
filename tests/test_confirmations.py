"""Application-confirmation detection uses only canned messages and fake IMAP."""
from __future__ import annotations

import datetime as dt
import email.utils

from jobhunt import confirmations, db, score, tools


TODAY = dt.date.today().isoformat()


def _email(sender, subject, body, message_id="message-1", date=None):
    return {
        "from_addr": sender,
        "display_name": "",
        "subject": subject,
        "snippet": body,
        "body": body,
        "received_at": date or TODAY,
        "message_id": message_id,
        "source": "imap",
    }


def _app(home, title="Technical Support Analyst", company="Northwind Traders", stage="prepared", date=None):
    c = db.init_db()
    job = score.score_job({"title": title, "company": company, "location": "Bristol",
                           "url": "https://example.test/" + title.lower().replace(" ", "-"),
                           "description": "Customer support and technical troubleshooting"})
    db.upsert_job(c, job)
    result = tools.log_application(job_id=job["job_id"], method="company site", stage="prepared")
    if date:
        c.execute("UPDATE applications SET applied_at=? WHERE app_id=?", (date + "T09:00:00", result["app_id"]))
        c.commit()
    return c, result["app_id"]


def _messages_for(app):
    title = app["title"]
    company = app["company"]
    return [
        _email("jobs-noreply@linkedin.com", "Candidate, your application was sent to " + company,
               "Your application has been sent. Role: " + title + ".", "linkedin-1"),
        _email("person@northwind.teamtailor-mail.com", "We have received your application!",
               "Thank you so much for your interest in the " + title + " role!", "teamtailor-1"),
        _email("hello@northwind.example", "Application Confirmation",
               "We have received your application for " + title + " at " + company + ".", "company-1"),
    ]


def test_classifies_confirmation_subject_and_opening_body():
    assert confirmations.classify(_email("noreply@example.test", "Application Confirmation", "Thanks")) == "confirmation"
    assert confirmations.classify(_email("noreply@example.test", "A quick update", "Thank you for applying for this role.")) == "confirmation"
    assert confirmations.classify(_email("noreply@example.test", "A quick update", "We have received your application.")) == "confirmation"


def test_real_world_shapes_match_right_application(home):
    c, app_id = _app(home)
    app = dict(c.execute("SELECT * FROM applications WHERE app_id=?", (app_id,)).fetchone())
    messages = _messages_for(app)
    for msg in messages:
        assert confirmations.classify(msg) == "confirmation"
        result = confirmations.match(msg, [app])
        assert result and result[0] == app_id


def test_linkedin_alert_and_rejection_are_not_confirmations(home):
    c, app_id = _app(home)
    app = dict(c.execute("SELECT * FROM applications WHERE app_id=?", (app_id,)).fetchone())
    alert = _email("jobs-noreply@linkedin.com", "Jobs you may be interested in", "Recommended jobs for you")
    rejection = _email("jobs-noreply@linkedin.com", "Your application was received",
                       "Unfortunately, you have not been successful. We selected other candidates.")
    assert confirmations.classify(alert) is None
    assert confirmations.match(alert, [app]) is None
    assert confirmations.classify(rejection) is None
    assert confirmations.match(rejection, [app]) is None


def test_equal_same_company_matches_are_not_guessed(home):
    c, first = _app(home, title="Technical Support Analyst", company="Northwind Traders")
    _, second = _app(home, title="Customer Support Advisor", company="Northwind Traders")
    apps = [dict(row) for row in c.execute("SELECT * FROM applications WHERE app_id IN (?,?)", (first, second))]
    msg = _email("hello@northwind.example", "Application Confirmation", "We received your application.")
    assert confirmations.match(msg, apps) is None


def test_confirm_apply_is_idempotent_and_logs_both_events(home):
    c, app_id = _app(home)
    msg = _email("person@northwind.teamtailor-mail.com", "We have received your application!",
                 "Thank you for your interest in Technical Support Analyst.", "teamtailor-id")
    first = confirmations.apply(c, app_id, msg)
    again = confirmations.apply(c, app_id, msg)
    row = c.execute("SELECT stage FROM applications WHERE app_id=?", (app_id,)).fetchone()
    events = [tuple(r) for r in c.execute(
        "SELECT kind, source, ref FROM app_events WHERE app_id=? ORDER BY kind", (app_id,))]
    assert first["changed"] and first["stage"] == "applied"
    assert again["duplicate"] and not again["changed"]
    assert row["stage"] == "applied"
    assert events == [("ack", "imap", "teamtailor-id"), ("applied", "imap", "teamtailor-id")]


def test_log_application_upgrades_prepared_by_job_id_and_date(home):
    c, app_id = _app(home)
    row = c.execute("SELECT job_id FROM applications WHERE app_id=?", (app_id,)).fetchone()
    result = tools.log_application(job_id=row["job_id"], stage="applied", applied_on="2026-12-02")
    rows = c.execute("SELECT app_id, stage, applied_at FROM applications WHERE job_id=?", (row["job_id"],)).fetchall()
    events = c.execute("SELECT kind FROM app_events WHERE app_id=? AND kind='applied'", (app_id,)).fetchall()
    assert result["app_id"] == app_id
    assert len(rows) == 1 and rows[0]["stage"] == "applied"
    assert rows[0]["applied_at"] == "2026-12-02T09:00:00"
    assert len(events) == 1


def test_log_application_upgrades_unique_exact_manual_match(home):
    c, app_id = _app(home)
    c.execute("UPDATE applications SET job_id=NULL WHERE app_id=?", (app_id,))
    c.commit()
    result = tools.log_application(title="Technical Support Analyst", company="Northwind Traders", stage="applied")
    rows = c.execute("SELECT app_id, stage FROM applications WHERE title=? AND company=?",
                      ("Technical Support Analyst", "Northwind Traders")).fetchall()
    assert result["app_id"] == app_id and len(rows) == 1 and rows[0]["stage"] == "applied"


def test_reply_on_prepared_infers_application_before_outcome(home):
    c, app_id = _app(home)
    result = tools.log_outcome(app_id, "screening", date="2026-12-03", source="gmail", ref="reply-id")
    app = c.execute("SELECT stage, applied_at FROM applications WHERE app_id=?", (app_id,)).fetchone()
    events = [tuple(r) for r in c.execute(
        "SELECT kind, source, ref FROM app_events WHERE app_id=? ORDER BY event_id", (app_id,))]
    assert result["stage"] == "screening"
    assert app["applied_at"] == "2026-12-03T09:00:00"
    assert events[0] == ("applied", "inferred from screening reply", "reply-id")
    assert events[1] == ("screening", "gmail", "reply-id")


def test_match_requires_recent_application_and_unacked_applied_stage(home):
    c, app_id = _app(home, date=(dt.date.today() - dt.timedelta(days=15)).isoformat())
    app = dict(c.execute("SELECT * FROM applications WHERE app_id=?", (app_id,)).fetchone())
    msg = _messages_for(app)[0]
    assert confirmations.match(msg, [app]) is None
    app["applied_at"] = (dt.date.today() + dt.timedelta(days=1)).isoformat() + "T09:00:00"
    assert confirmations.match(msg, [app]) is None
    app["applied_at"] = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    app["stage"] = "applied"
    assert confirmations.match(msg, [app])
    app["has_ack"] = True
    assert confirmations.match(msg, [app]) is None


def test_cli_and_mcp_include_confirm_applied(home):
    from jobhunt import cli, dispatch, mcp_server
    assert "confirm-applied" in dispatch.SWEEP_PROMPTS["gmail"]
    parser = cli.build_parser()
    assert parser.parse_args(["confirm-applied", "4", "--source", "gmail", "--ref", "mail-4"]).cmd == "confirm-applied"
    server = mcp_server.build_server()
    import asyncio
    names = {tool.name for tool in asyncio.run(server.list_tools())}
    assert "confirm_applied" in names


def test_imap_scan_searches_inbox_read_only_and_applies(home, monkeypatch):
    from jobhunt import imap_alerts

    class FakeIMAP:
        def __init__(self, host):
            self.host = host
            self.calls = []

        def login(self, user, password):
            self.calls.append(("LOGIN", user, password))
            return "OK", [b"logged in"]

        def select(self, mailbox, readonly=False):
            self.calls.append(("SELECT", mailbox, readonly))
            return "OK", [b"1"]

        def search(self, charset, *terms):
            self.calls.append(("SEARCH", charset, *terms))
            return "OK", [b"1"] if "SUBJECT" in terms else [b""]

        def fetch(self, identifier, spec):
            self.calls.append(("FETCH", identifier, spec))
            raw = ("From: Northwind Team <person@northwind.teamtailor-mail.com>\r\n"
                   "To: alex@example.test\r\nSubject: We have received your application!\r\n"
                   "Date: " + email.utils.formatdate(localtime=False, usegmt=True) + "\r\n"
                   "Message-ID: <imap-message-1>\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
                   "Thank you so much for your interest in the Technical Support Analyst role!").encode()
            header, body = raw.split(b"\r\n\r\n", 1)
            return "OK", [(b"1 (BODY[HEADER]", header + b"\r\n"), (b"1 (BODY[TEXT]<0>", body[:2048])]

        def logout(self):
            self.calls.append(("LOGOUT",))

    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, "fake-password")
    c, app_id = _app(home)
    fake_client = FakeIMAP("imap.gmail.com")
    prefs = {"alerts": {"enabled": True, "imap_host": "imap.gmail.com", "imap_user": "alex@example.test"}}
    res = confirmations.scan_imap(prefs=prefs, client_factory=lambda host: fake_client, trigger="test")
    row = c.execute("SELECT stage FROM applications WHERE app_id=?", (app_id,)).fetchone()
    assert res["new"] == 1 and res["moved"][0]["app_id"] == app_id
    assert row["stage"] == "applied"
    assert ("SELECT", "INBOX", True) in fake_client.calls
    assert all("BODY.PEEK" in call[2] for call in fake_client.calls if call[0] == "FETCH")
    assert all(call[0] not in ("STORE", "EXPUNGE", "COPY", "APPEND") for call in fake_client.calls)
    assert fake_client.calls[-1] == ("LOGOUT",)


def test_imap_dry_run_does_not_write_outcomes(home, monkeypatch):
    from jobhunt import imap_alerts
    c, app_id = _app(home)
    msg = _messages_for(dict(c.execute("SELECT * FROM applications WHERE app_id=?", (app_id,)).fetchone()))[0]
    monkeypatch.setattr(confirmations, "_fetch_inbox", lambda *a, **kw: [msg])
    prefs = {"alerts": {"enabled": True, "imap_user": "test@example.test"}}
    result = confirmations.scan_imap(prefs=prefs, dry_run=True)
    assert result["new"] == 1
    assert c.execute("SELECT stage FROM applications WHERE app_id=?", (app_id,)).fetchone()[0] == "prepared"
    assert c.execute("SELECT count(*) FROM app_events WHERE app_id=?", (app_id,)).fetchone()[0] == 0


def test_disabled_imap_explains_gmail_option(home):
    result = confirmations.scan_imap(prefs={"alerts": {"enabled": False}})
    assert result["status"] == "warn" and "Gmail sweep" in result["note"]


def test_confirm_applied_tool_requires_message_reference(home):
    _, app_id = _app(home)
    result = tools.confirm_applied(app_id, "gmail", "", date=TODAY)
    assert "error" in result and "message id" in result["error"]


def test_automation_registry_includes_apply_detection(home):
    from jobhunt import automation
    assert any(row[0] == "apply_detect" for row in automation.all_automations())


def test_cli_confirm_applied_twice_is_a_quiet_no_op(monkeypatch, capsys):
    """A repeat confirm-applied for the same message id used to crash the CLI (KeyError 'source')."""
    from jobhunt import cli, tools
    monkeypatch.setattr(tools, "confirm_applied",
                        lambda *a, **k: {"ok": True, "app_id": 7, "stage": "applied", "changed": False, "duplicate": True})

    class A:
        app_id, source, ref, date, note = 7, "gmail", "m1", None, ""
    assert cli.cmd_confirm_applied(A()) == 0
    assert "already recorded" in capsys.readouterr().out
