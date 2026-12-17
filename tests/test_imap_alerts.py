"""IMAP job-alert reading. No network: every test injects a fake IMAP client.

The alert emails are invented (fictional roles, companies and URLs) but shaped like the real
Totaljobs / CV-Library / jobs.ac.uk alerts.
"""
import datetime
import json
import sys

import pytest

from legwork import imap_alerts

PASSWORD = "abcd efgh ijkl mnop"

TOTALJOBS = """From: Totaljobs Job Alerts <alerts@mail.totaljobs.com>
To: alex@example.com
Subject: New jobs at Northwind Traders - Job Alerts
MIME-Version: 1.0
Content-Type: text/html; charset=utf-8

<html><body>
<table><tr><td>
  <a href="https://www.totaljobs.com/job/process-analyst/northwind-traders-job123456?utm_source=email&amp;utm_medium=alert&amp;utm_campaign=daily&amp;jobid=99887">Process Analyst</a>
  <div>Northwind Traders &middot; Bristol &middot; &pound;36,000 - &pound;42,000 per year</div>
</td></tr></table>
<table><tr><td>
  <a href="https://www.totaljobs.com/job/business-analyst/northwind-traders-job654321?utm_source=email&amp;jobid=99888">Business Analyst</a>
  <div>Northwind Traders &middot; Remote &middot; &pound;40,000 per year</div>
</td></tr></table>
<table><tr><td>
  <a href="https://www.totaljobs.com/job/process-analyst/northwind-traders-job123456?utm_source=weekly&amp;jobid=99887">Process Analyst</a>
  <div>Northwind Traders &middot; Bristol &middot; &pound;36,000 - &pound;42,000 per year</div>
</td></tr></table>
<p><a href="https://www.totaljobs.com/account/preferences?utm_source=email">Manage your alerts</a></p>
</body></html>
"""

CVLIBRARY = """From: CV-Library <alerts@cv-library.co.uk>
Subject: 2 new jobs for you in Bristol
Content-Type: text/html; charset=utf-8

<html><body><ul>
<li>
  <a href="https://www.cv-library.co.uk/candidate/jobadvert/J2048391?utm_source=alert&amp;jobid=J2048391">Operations Supervisor</a>
  <span>Company: Severnside Distribution | Location: Avonmouth | Salary: &pound;31,000 per year</span>
</li>
<li>
  <a href="https://www.cv-library.co.uk/jobs/data-analyst/22001199?utm_campaign=alerts">Data Analyst</a>
  <span>Company: Mendip Insights | Location: Bath | Salary: &pound;38,500 per year</span>
</li>
</ul>
<p><a href="https://www.cv-library.co.uk/unsubscribe?email=alex%40example.com">Unsubscribe</a></p>
</body></html>
"""

JOBSACUK = """From: jobs.ac.uk Alerts <no-reply@jobs.ac.uk>
Subject: Research Assistant - University of Avon
Content-Type: text/plain; charset="utf-8"

New jobs matching your alert:
Research Assistant
University of Avon - School of Chemistry
Location: Bristol
Salary: GBP 34,000 per annum
https://www.jobs.ac.uk/job/DHK881/research-assistant?utm_source=alert
View all:
https://www.jobs.ac.uk/alerts/manage
"""

EMPTY_HTML = """From: Reed Alerts <alerts@reed.co.uk>
Subject: Your daily job alert
Content-Type: text/html; charset=utf-8

<html><body><p>You have no new jobs today.</p>
<p><a href="https://www.reed.co.uk/account/alerts">Manage your alerts</a></p></body></html>
"""


def msg_of(raw):
    from email import message_from_string
    return message_from_string(raw)


class FakeIMAP:
    """Records every call; returns canned SEARCH/FETCH data. Never touches a socket."""

    instances = []

    def __init__(self, host="", raws=None, search_ids=None):
        self.host = host
        self.raws = list(raws if raws is not None else [])
        self.search_ids = list(search_ids if search_ids is not None else [str(i + 1) for i in range(len(self.raws))])
        self.calls = []
        self.logged_in = None
        self.selected = None
        FakeIMAP.instances.append(self)

    # -------------------------------------------------- the imaplib surface we use
    def login(self, user, password):
        self.calls.append(("LOGIN", user, password))
        self.logged_in = (user, password)
        return ("OK", [b"logged in"])

    def select(self, mailbox, readonly=False):
        self.calls.append(("SELECT", mailbox, readonly))
        self.selected = (mailbox, readonly)
        return ("OK", [b"1"])

    def search(self, charset, *criteria):
        self.calls.append(("SEARCH", charset, *criteria))
        return ("OK", [b" ".join(i.encode() for i in self.search_ids)])

    def fetch(self, ids, spec):
        self.calls.append(("FETCH", ids, spec))
        parts = []
        for i, raw in enumerate(self.raws):
            body = raw.encode("utf-8") if isinstance(raw, str) else raw
            parts.append((b"%d (BODY[] {%d}" % (i + 1, len(body)), body))
        return ("OK", parts)

    def logout(self):
        self.calls.append(("LOGOUT",))
        return ("BYE", [b"bye"])

    # -------------------------------------------------- assertions
    def verbs(self):
        return [c[0] for c in self.calls]


def factory_for(instance):
    """A client_factory that always hands back one prepared FakeIMAP."""
    def make(host):
        instance.host = host
        return instance
    return make


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    FakeIMAP.instances.clear()
    monkeypatch.delenv(imap_alerts.ENV_PASSWORD, raising=False)
    imap_alerts._last_check.update(at=0.0, ok=None, count=0)
    from legwork import redact
    redact._cache.update(key=None, val=None)
    yield


def prefs(enabled=True, user="alex@example.com", folder="Legwork/Alerts", since_days=3):
    return {"alerts": {"enabled": enabled, "imap_host": "imap.gmail.com", "imap_user": user,
                       "folder": folder, "since_days": since_days}}


def fake(raws, **kw):
    return FakeIMAP(raws=raws, **kw)


# ------------------------------------------------------------------ fetch
def test_fetch_selects_one_folder_read_only_and_peeks(monkeypatch):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    client = fake([TOTALJOBS])
    msgs = imap_alerts.fetch(prefs(), client_factory=factory_for(client))

    assert len(msgs) == 1 and msgs[0]["Subject"].startswith("New jobs at Northwind")
    assert client.host == "imap.gmail.com"
    assert client.logged_in == ("alex@example.com", PASSWORD)

    # the one folder, READ-ONLY, quoted the way imaplib does for a Gmail label with a slash
    assert ("SELECT", "Legwork/Alerts", True) in client.calls
    assert client.selected == ("Legwork/Alerts", True)
    # SELECT is the ONLY folder operation: no append/copy/store/expunge/close, nothing else touched
    assert client.verbs().count("SELECT") == 1
    assert client.verbs() == ["LOGIN", "SELECT", "SEARCH", "FETCH", "LOGOUT"]

    search = [c for c in client.calls if c[0] == "SEARCH"][0]
    assert search[2] == "SINCE"
    want = (datetime.date.today() - datetime.timedelta(days=3)).strftime("%d-%b-%Y")
    assert search[3] == want

    fetch = [c for c in client.calls if c[0] == "FETCH"][0]
    assert "BODY.PEEK[]" in fetch[2] and "RFC822" not in fetch[2]   # nothing marked read
    assert client.verbs()[-1] == "LOGOUT"


def test_fetch_never_marks_read_or_flags(monkeypatch):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    client = fake([TOTALJOBS, CVLIBRARY])
    assert len(imap_alerts.fetch(prefs(), client_factory=factory_for(client))) == 2
    joined = " ".join(str(c) for c in client.calls)
    for forbidden in ("STORE", "EXPUNGE", "COPY", "MOVE", "\\Seen", "\\Flagged", "CLOSE", "APPEND"):
        assert forbidden not in joined


def test_fetch_without_password_raises_and_says_nothing_secret(monkeypatch):
    with pytest.raises(RuntimeError) as e:
        imap_alerts.fetch(prefs(), client_factory=FakeIMAP)
    assert imap_alerts.ENV_PASSWORD in str(e.value)
    assert FakeIMAP.instances == []          # never even opened a connection


def test_fetch_empty_folder(monkeypatch):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    client = fake([], search_ids=[])
    assert imap_alerts.fetch(prefs(), client_factory=factory_for(client)) == []
    assert client.verbs() == ["LOGIN", "SELECT", "SEARCH", "LOGOUT"]


def test_custom_folder_is_used(monkeypatch):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    client = fake([TOTALJOBS])
    imap_alerts.fetch(prefs(folder="Alerts/Jobs"), client_factory=factory_for(client))
    assert client.selected == ("Alerts/Jobs", True)


# ------------------------------------------------------------------ parse
def test_parse_totaljobs_like():
    jobs = imap_alerts.parse(msg_of(TOTALJOBS))
    assert len(jobs) == 2                                  # the duplicate link is deduped
    assert jobs[0]["title"] == "Process Analyst"
    assert jobs[0]["company"] == "Northwind Traders"
    assert jobs[0]["location"] == "Bristol"
    assert jobs[0]["salary_text"].startswith("£36,000")
    assert jobs[0]["source"] == "totaljobs-alert"
    assert jobs[0]["url"] == ("https://www.totaljobs.com/job/process-analyst/"
                              "northwind-traders-job123456?jobid=99887")
    for j in jobs:
        assert "utm_" not in j["url"] and "cid=" not in j["url"]
    assert jobs[1]["remote"] == "remote"


def test_parse_cvlibrary_like():
    jobs = imap_alerts.parse(msg_of(CVLIBRARY))
    assert [j["title"] for j in jobs] == ["Operations Supervisor", "Data Analyst"]
    assert jobs[0]["source"] == "cvlibrary-alert"
    assert jobs[0]["company"] == "Severnside Distribution"
    assert jobs[0]["location"] == "Avonmouth"
    assert jobs[0]["url"] == "https://www.cv-library.co.uk/candidate/jobadvert/J2048391?jobid=J2048391"
    assert jobs[1]["company"] == "Mendip Insights" and jobs[1]["location"] == "Bath"


def test_parse_jobsacuk_plain_text_like():
    jobs = imap_alerts.parse(msg_of(JOBSACUK))
    assert len(jobs) == 1
    assert jobs[0]["title"] == "Research Assistant"
    assert jobs[0]["location"] == "Bristol"
    assert jobs[0]["url"] == "https://www.jobs.ac.uk/job/DHK881/research-assistant"
    assert jobs[0]["source"] == "jobsacuk-alert"


def test_parse_empty_body_returns_nothing():
    assert imap_alerts.parse(msg_of(EMPTY_HTML)) == []
    assert imap_alerts.parse(None) == []


def test_parse_plain_message_without_links_returns_nothing():
    raw = ("From: Reed Alerts <alerts@reed.co.uk>\nSubject: jobs\n"
           "Content-Type: text/plain; charset=utf-8\n\nNo new jobs today.\n")
    assert imap_alerts.parse(msg_of(raw)) == []


def test_parse_all_dedupes_across_emails():
    twice = TOTALJOBS + "\n" + CVLIBRARY + "\n" + TOTALJOBS
    jobs = imap_alerts.parse_all([msg_of(TOTALJOBS), msg_of(CVLIBRARY), msg_of(TOTALJOBS)])
    assert len(jobs) == 4
    assert len({j["url"] for j in jobs}) == 4
    assert len(imap_alerts.parse(msg_of(twice))) == 4


def test_clean_url_keeps_real_params():
    cleaned = imap_alerts.clean_url(
        "https://x.example.com/job/1?jobid=42&utm_source=e&gclid=z&ref=home&page=2#top")
    assert cleaned == "https://x.example.com/job/1?jobid=42&page=2"


def test_source_for_sender_fallback_is_generic():
    raw = ("From: Someone <hello@unknown-board.example>\nSubject: jobs\n"
           "Content-Type: text/html\n\n"
           '<a href="https://unknown-board.example/job/1">Night Porter</a>')
    jobs = imap_alerts.parse(msg_of(raw))
    assert jobs and jobs[0]["source"] == "email-alert"


# ------------------------------------------------------------------ run
def test_run_writes_seed_scores_and_logs(monkeypatch, home):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    monkeypatch.setattr(imap_alerts, "fetch", lambda p, **kw: [msg_of(TOTALJOBS), msg_of(CVLIBRARY)])
    ran = {}

    def fake_daily(**kw):
        ran.update(kw)
        return {"scored": 4}, "Scored 4 (4 new) · 2 above bar"
    import legwork.run_daily as run_daily
    monkeypatch.setattr(run_daily, "run", fake_daily)

    res = imap_alerts.run(prefs())
    assert res["emails"] == 2 and res["jobs"] == 4 and res["status"] == "ok"
    assert res["seed"].endswith(".json") and ran == {"seed_only": res["seed"]}

    saved = json.loads(open(res["seed"], encoding="utf-8").read())
    assert len(saved) == 4 and saved[0]["title"] == "Process Analyst"

    from legwork import automation
    row = automation.conn().execute(
        "SELECT * FROM runs WHERE automation='imap_alerts' ORDER BY rowid DESC LIMIT 1").fetchone()
    assert row and row["new"] == 4


def test_run_without_password_warns_and_writes_nothing(monkeypatch, home):
    res = imap_alerts.run(prefs())
    assert res["jobs"] == 0 and res["status"] == "warn" and res["seed"] is None
    assert imap_alerts.ENV_PASSWORD in res["note"] and PASSWORD not in res["note"]
    assert not list((home / "data").glob("seed_imap_*.json"))


def test_run_disabled_does_nothing(monkeypatch, home):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    res = imap_alerts.run(prefs(enabled=False))
    assert res["status"] == "warn" and res["seed"] is None
    assert not list((home / "data").glob("seed_imap_*.json"))


def test_run_login_failure_is_a_warn_note_never_the_password(monkeypatch, home, capsys):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    client = fake([TOTALJOBS])

    def boom(user, password):
        raise RuntimeError("authentication failed for " + password)

    monkeypatch.setattr(client, "login", boom)
    real_fetch = imap_alerts.fetch

    def through_fake(p, **kw):
        return real_fetch(p, client_factory=factory_for(client))
    monkeypatch.setattr(imap_alerts, "fetch", through_fake)

    res = imap_alerts.run(prefs(), trigger="cli")
    assert res["status"] == "failed" and res["seed"] is None
    assert "<password>" in res["note"] and PASSWORD not in res["note"]
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err

    from legwork import automation
    row = automation.conn().execute(
        "SELECT * FROM runs WHERE automation='imap_alerts' ORDER BY rowid DESC LIMIT 1").fetchone()
    assert row and row["status"] in ("failed", "warn") and PASSWORD not in (row["note"] or "")


def test_dry_run_writes_nothing(monkeypatch, home):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    monkeypatch.setattr(imap_alerts, "fetch", lambda p, **kw: [msg_of(TOTALJOBS)])
    called = []
    import legwork.run_daily as run_daily
    monkeypatch.setattr(run_daily, "run", lambda **kw: called.append(kw))

    res = imap_alerts.run(prefs(), dry_run=True)
    assert res["emails"] == 1 and res["jobs"] == 2 and res["seed"] is None
    assert called == [] and not list((home / "data").glob("seed_imap_*.json"))

    from legwork import automation
    rows = automation.conn().execute("SELECT count(*) n FROM runs WHERE automation='imap_alerts'").fetchone()
    assert rows["n"] == 0


# ------------------------------------------------------------------ password hygiene
def test_password_is_redacted_from_logs_and_reports(monkeypatch, home):
    from legwork import redact, sources
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    assert PASSWORD in sources.configured_key_values({})
    out = redact.scrub("login failed with " + PASSWORD + " at imap.gmail.com")
    assert PASSWORD not in out
    assert any(PASSWORD in h["text"] for h in redact.leak_scan("password " + PASSWORD))


def test_password_is_never_in_preferences():
    text = json.dumps(prefs()) + json.dumps(imap_alerts.DEFAULTS)
    assert PASSWORD not in text
    assert "password" not in text.lower()


# ------------------------------------------------------------------ doctor
def test_doctor_states(monkeypatch):
    assert imap_alerts.status(prefs(enabled=False)) == "off"
    assert imap_alerts.status(prefs(user="")) == "enabled but no password"
    assert imap_alerts.status(prefs()) == "enabled but no password"
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    assert imap_alerts.status(prefs()) == "on (folder Legwork/Alerts)"
    assert imap_alerts.status(prefs(folder="Legwork/Alerts/Daily")) == "on (folder Legwork/Alerts/Daily)"


def test_doctor_login_failed_only_after_a_check(monkeypatch):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)

    def boom(p, **kw):
        raise RuntimeError("nope")
    monkeypatch.setattr(imap_alerts, "fetch", boom)

    assert imap_alerts.status(prefs()) == "on (folder Legwork/Alerts)"   # no check run yet
    assert imap_alerts.login_check(prefs()) is False
    assert imap_alerts.status(prefs()) == "login failed"                 # now it is reported
    assert imap_alerts.status(prefs(enabled=False)) == "off"


def test_doctor_row_never_prints_the_password(monkeypatch, home):
    from legwork import ops, score
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    prefs_now = score.load_prefs()
    prefs_now["alerts"] = {"enabled": True, "imap_user": "alex@example.com",
                           "folder": "Legwork/Alerts", "since_days": 3}
    monkeypatch.setattr(score, "load_prefs", lambda *a, **k: prefs_now)
    rows = ops.doctor_checks(network=False)
    text = json.dumps(rows)
    assert PASSWORD not in text
    assert [r["check"] for r in rows].count("IMAP alerts") == 1


# ------------------------------------------------------------------ the daily run hook
def test_run_daily_calls_imap_after_harvest(monkeypatch, home):
    from legwork import advert_read, db, rescore_db, run_daily, score
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    prefs_now = score.load_prefs()
    prefs_now["alerts"] = {"enabled": True, "imap_user": "alex@example.com", "folder": "Legwork/Alerts"}
    monkeypatch.setattr(score, "load_prefs", lambda *a, **k: prefs_now)
    monkeypatch.setattr(advert_read, "auto_enabled", lambda p=None: False)
    monkeypatch.setattr(run_daily, "pull_sources", lambda p: [])
    monkeypatch.setattr(rescore_db, "conn", db.init_db)
    monkeypatch.setattr(rescore_db, "rescore", lambda c: None)
    monkeypatch.setattr(imap_alerts, "fetch", lambda p, **kw: [msg_of(TOTALJOBS)])

    run_daily.run()
    from legwork import paths
    seed = paths.data_dir() / ("seed_imap_" + datetime.date.today().isoformat() + ".json")
    assert seed.exists()
    assert [j["title"] for j in json.loads(seed.read_text(encoding="utf-8"))] == \
        ["Process Analyst", "Business Analyst"]

    from legwork import automation
    row = automation.conn().execute(
        "SELECT * FROM runs WHERE automation='imap_alerts' ORDER BY rowid DESC LIMIT 1").fetchone()
    assert row and row["trigger"] == "schedule" and row["new"] == 2


def test_run_daily_skips_imap_when_off(monkeypatch, home):
    from legwork import advert_read, db, rescore_db, run_daily, score
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    prefs_now = score.load_prefs()
    prefs_now["alerts"] = {"enabled": False, "imap_user": "alex@example.com", "folder": "Legwork/Alerts"}
    monkeypatch.setattr(score, "load_prefs", lambda *a, **k: prefs_now)
    monkeypatch.setattr(advert_read, "auto_enabled", lambda p=None: False)
    monkeypatch.setattr(run_daily, "pull_sources", lambda p: [])
    monkeypatch.setattr(rescore_db, "conn", db.init_db)
    monkeypatch.setattr(rescore_db, "rescore", lambda c: None)

    def boom(p, **kw):
        raise AssertionError("IMAP alerts must not run when alerts.enabled is false")
    monkeypatch.setattr(imap_alerts, "fetch", boom)

    run_daily.run()
    assert not list((home / "data").glob("seed_imap_*.json"))



def test_poll_scores_only_new_roles_and_stays_silent_when_nothing_is_new(monkeypatch, home):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    monkeypatch.setattr(imap_alerts, "fetch", lambda p, **kw: [msg_of(TOTALJOBS), msg_of(CVLIBRARY)])
    scored = []
    res = imap_alerts.poll(prefs(), scorer=scored.append)
    assert res["status"] == "ok" and res["new"] == 4 and len(scored) == 1
    assert len(json.loads(open(scored[0], encoding="utf-8").read())) == 4

    from legwork import automation
    runs = lambda: automation.conn().execute("SELECT count(*) FROM runs WHERE automation='imap_alerts'").fetchone()[0]
    before = runs()
    again = imap_alerts.poll(prefs(), scorer=scored.append)   # same emails 15 minutes later
    assert again == {"status": "ok", "new": 0, "note": ""}
    assert len(scored) == 1 and runs() == before


def test_poll_is_off_without_password_or_when_disabled(monkeypatch, home):
    called = []
    monkeypatch.setattr(imap_alerts, "fetch", lambda p, **kw: called.append(1) or [])
    assert imap_alerts.poll(prefs())["status"] == "off"
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)
    assert imap_alerts.poll(prefs(enabled=False))["status"] == "off"
    assert not called


def test_poll_minutes_defaults_to_15_and_never_below_5():
    assert imap_alerts.config({})["poll_minutes"] == 15
    assert imap_alerts.config({"alerts": {"poll_minutes": 1}})["poll_minutes"] == 5
    assert imap_alerts.config({"alerts": {"poll_minutes": 0}})["poll_minutes"] == 0
    assert imap_alerts.config({"alerts": {"poll_minutes": "x"}})["poll_minutes"] == 15


def test_poll_read_failure_never_leaks_the_password(monkeypatch, home):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, PASSWORD)

    def boom(p, **kw):
        raise OSError("login failed for " + PASSWORD)
    monkeypatch.setattr(imap_alerts, "fetch", boom)
    res = imap_alerts.poll(prefs())
    assert res["status"] == "failed" and PASSWORD not in res["note"]
