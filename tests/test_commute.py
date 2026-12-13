"""Commute check: parsing office days, the verdicts, the pre-read skip and the /commute page.

No network and no real JobHunt home: the database tests use an in-memory SQLite database built from
the real schema, and the CLI test points JOBHUNT_HOME at a throwaway directory under pytest's temp
dir. Advert text in the page test is deliberately hostile HTML so the escaping is checked.
"""
import json
import sqlite3

from jobhunt import advert_read, commute, score

PREFS = {
    "location": {
        "commutable": ["plymouth", "tavistock", "ivybridge", "saltash", "south hams"],
        "search_town": "Plymouth",
        "search_radius_miles": 25,
        "commute_minutes_max": 45,
        "remote_ok": True,
        "hybrid_ok": True,
        "relocate": False,
    },
    "salary": {"floor": 30000, "target": 34000, "strong": 40000},
    "report": {"min_score_to_list": 45},
    "scoring": {"flag_not_exclude": [], "hard_exclude": [], "employer_exclude": [],
                "overqualified_titles_penalty": [],
                "money_points": {"unknown": 4, "below_floor": 0, "floor_to_target": 9,
                                 "target_to_strong": 12, "above_strong": 15},
                "location_points": {"remote": 25, "hybrid_local": 22, "hybrid_far": 6,
                                    "onsite_commutable": 18, "onsite_far": 4}},
    "tracks": {"dream": {"label": "Dream", "weight_bonus": 6, "titles": ["analyst"], "skills": ["sql"],
                         "sectors_bonus": []},
               "stopgap": {"label": "Stop-gap", "weight_bonus": 0, "titles": ["coordinator"], "skills": [],
                           "sectors_bonus": []}},
    "review": {},
}


def prefs(**location):
    p = json.loads(json.dumps(PREFS))
    p["location"].update(location)
    return p


def job(title="Process Analyst", location="Plymouth, England, UK", description="", remote="hybrid", **kw):
    j = {"title": title, "company": "Acme Ltd", "location": location, "description": description,
         "url": "https://example.com/jobs/1", "remote": remote}
    j.update(kw)
    return j


# ------------------------------------------------------------------ office_days parsing
def test_office_days_parses_the_required_phrasings():
    assert commute.office_days("2 days a week in Birmingham") == (2.0, ["Birmingham"])
    assert commute.office_days("Hybrid (3 days office)") == (3.0, [])
    assert commute.office_days("Office-based in Leeds") == (5.0, ["Leeds"])
    assert commute.office_days("Hybrid working, 2 days per week in Warwick") == (2.0, ["Warwick"])
    assert commute.office_days("2 days a week in Cheltenham office") == (2.0, ["Cheltenham"])


def test_office_days_never_guesses_on_vague_or_remote_text():
    for text in ("fully remote", "remote with occasional travel", "remote, travel to London once a month",
                 "We are a friendly team. Apply now.", "", "Competitive salary and great benefits",
                 "3 days a week from home"):
        assert commute.office_days(text) == (None, []), text


def test_office_days_monthly_phrasings():
    days, places = commute.office_days("3 days a month in Bristol office")
    assert days is not None and 0.5 < days < 1.0 and places == ["Bristol"], (days, places)
    assert commute.office_days("Work from home with the odd day in the office") == (None, [])
    # a single day a week is a regular pattern, not occasional travel
    days, office = commute.office_days("In the office one day a week")
    assert days == 1.0 and office == []


def test_vague_text_is_unknown():
    # nothing to go on at all: no place, no office wording, no numbers
    r = commute.classify(job(description="We are a friendly team. Apply now.",
                             location="", remote="", title="Office Administrator"), prefs())
    assert r["verdict"] == "unknown"
    r2 = commute.classify(job(description="Great benefits and a pension.", location="", remote=""), prefs())
    assert r2["verdict"] == "unknown" and r2["days"] is None


def test_office_days_bare_week_needs_a_place():
    # "2 days a week" with the person's own town named is an office pattern
    assert commute.office_days("Plymouth hybrid 2 days a week", known_places=["plymouth"]) == (2.0, [])
    # ... but with no place anywhere it stays unclear
    assert commute.office_days("We work 2 days a week", known_places=["plymouth"]) == (None, [])
    # and a bare number with no week at all is never an office pattern
    assert commute.office_days("Career development after 2 years") == (None, [])


# ------------------------------------------------------------------ verdicts
def test_two_day_hybrid_in_birmingham_cheltenham_warwick_is_too_far():
    p = prefs()
    cases = [
        ("2 days a week in Birmingham", "Birmingham, England, UK"),
        ("Hybrid, 2 days a week in Cheltenham office", "Cheltenham, England, UK"),
        ("Hybrid working, 2 days per week in Warwick", "Warwick, England, UK"),
    ]
    for text, loc in cases:
        r = commute.classify(job(description=text, location=loc), p)
        assert r["verdict"] == "too_far", (text, r)
        assert r["days"] == 2.0
        assert r["place"]
        assert "commute" in r["reason"]


def test_plymouth_hybrid_two_days_is_local():
    r = commute.classify(job(description="Plymouth hybrid 2 days a week", location="Plymouth, England, UK"), prefs())
    assert r["verdict"] == "local" and r["days"] == 2.0


def test_fully_remote_is_remote():
    r = commute.classify(job(title="Data Analyst", location="Remote, UK", remote="remote",
                             description="Fully remote within the UK."), prefs())
    assert r["verdict"] == "remote" and r["days"] is None


def test_remote_with_travel_to_london_once_a_month_is_occasional():
    r = commute.classify(job(title="Data Analyst", location="Remote, UK", remote="remote",
                             description="Remote, travel to London once a month."), prefs())
    assert r["verdict"] == "occasional" and r["days"] is None
    assert "London" in r["place"]


def test_office_based_in_leeds_is_too_far():
    r = commute.classify(job(title="Document Controller", location="Leeds, England, UK", remote="onsite",
                             description="Office-based in Leeds, 5 days a week."), prefs())
    assert r["verdict"] == "too_far" and r["days"] == 5.0


def test_prefs_switches_are_respected():
    p_far = prefs()
    bham = job(description="2 days a week in Birmingham", location="Birmingham, England, UK")
    assert commute.classify(bham, p_far)["verdict"] == "too_far"
    # local roles are unaffected by the switches
    local = job(description="Plymouth hybrid 2 days a week", location="Plymouth, England, UK")
    assert commute.classify(local, p_far)["verdict"] == "local"
    assert commute.classify(local, prefs(hybrid_ok=False))["verdict"] == "too_far"
    # remote switched off: a fully remote role is no good either
    remote = job(location="Remote, UK", remote="remote", description="Fully remote.")
    assert commute.classify(remote, prefs())["verdict"] == "remote"
    assert commute.classify(remote, prefs(remote_ok=False))["verdict"] == "too_far"
    # relocating: distance is not a consideration
    assert commute.classify(bham, prefs(relocate=True))["verdict"] in ("reachable", "remote")
    # the whole check can be switched off
    assert commute.enabled(prefs()) is True
    assert commute.enabled(prefs(commute_check=False)) is False
    assert commute.enabled(prefs(commute_check="off")) is False


def test_flag_text_names_days_and_place():
    r = commute.classify(job(description="2 days a week in Birmingham", location="Birmingham, England, UK"), prefs())
    assert commute.flag_text(r) == "office days too far (2 days/week in Birmingham)"


# ------------------------------------------------------------------ candidates() skips too_far
DB_SCHEMA = """CREATE TABLE jobs (
  job_id TEXT PRIMARY KEY, source TEXT, title TEXT, company TEXT, location TEXT, workstyle TEXT,
  salary_min INTEGER, salary_max INTEGER, salary_text TEXT, url TEXT UNIQUE, description TEXT,
  posted TEXT, track TEXT, score INTEGER, breakdown_json TEXT, reasons_json TEXT, flags_json TEXT,
  excluded INTEGER DEFAULT 0, first_seen TEXT, last_seen TEXT, status TEXT DEFAULT 'new',
  duplicate_of TEXT, also_json TEXT);
CREATE TABLE reviews (job_id TEXT PRIMARY KEY, likelihood INTEGER, reason TEXT, haves_json TEXT,
  gaps_json TEXT, reviewed TEXT);
CREATE TABLE adverts (job_id TEXT PRIMARY KEY, text TEXT, origin TEXT, status TEXT, note TEXT,
  chars INTEGER, fetched_at TEXT);
CREATE TABLE advert_reads (job_id TEXT PRIMARY KEY, method TEXT, provider TEXT, likelihood INTEGER,
  reason TEXT, essential_missing_json TEXT, red_flags_json TEXT, dropped_haves_json TEXT,
  salary_found TEXT, workstyle_found TEXT, closing_date TEXT, pre_score INTEGER, post_score INTEGER,
  read_at TEXT);"""


def _cand_db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(DB_SCHEMA)
    rows = [
        ("bham", "Process Analyst", "Birmingham, England, UK", "hybrid",
         "Hybrid, 2 days a week in Birmingham office.", 80),
        ("plym", "Process Analyst", "Plymouth, England, UK", "hybrid",
         "Hybrid, 2 days a week in Plymouth.", 78),
        ("remote", "Data Analyst", "Remote, UK", "remote", "Fully remote within the UK.", 76),
        ("vague", "Operations Analyst", "Bristol, England, UK", "hybrid", "Great benefits.", 74),
    ]
    for jid, title, loc, ws, desc, sc in rows:
        c.execute("INSERT INTO jobs (job_id, source, title, company, location, workstyle, description, "
                  "score, excluded, status, first_seen) VALUES (?,?,?,?,?,?,?,?,0,'new','2026-01-01T09:00:00')",
                  (jid, "seed", title, "Acme Ltd", loc, ws, desc, sc))
    c.commit()
    return c


def test_candidates_skips_too_far_and_counts_it():
    c = _cand_db()
    skipped = {}
    ids = {j["job_id"] for j in advert_read.candidates(c, prefs(), skipped=skipped)}
    assert "bham" not in ids                      # unreachable office days: never sent to an AI
    assert {"plym", "remote", "vague"} <= ids     # local, remote and unclear roles still get read
    assert skipped["too_far"] == 1
    assert skipped["examples"] == ["office days too far (2 days/week in Birmingham)"]
    # --job forces one through (a deliberate look at a role off the normal path)
    assert advert_read.candidates(c, prefs(), job_id="bham")[0]["job_id"] == "bham"


def test_commute_check_off_restores_the_old_behaviour():
    c = _cand_db()
    skipped = {}
    ids = {j["job_id"] for j in advert_read.candidates(c, prefs(commute_check=False), skipped=skipped)}
    assert "bham" in ids and not skipped          # nothing skipped when the check is off


def test_score_caps_too_far_at_25_with_the_flag_and_never_excludes():
    bham = job(description="Hybrid, 2 days a week in Birmingham office.", location="Birmingham, England, UK")
    capped = score.score_job(bham, prefs())
    assert capped["score"] <= 25
    assert "office days too far" in " ".join(capped["flags"])
    assert "office days too far" in capped["reasons"][0]
    assert capped["excluded"] is False            # visible under a filter, just capped
    off = score.score_job(bham, prefs(commute_check=False))
    assert off["score"] > 25                      # the old behaviour comes back
    assert not [f for f in off["flags"] if "office days" in f]


def test_needs_browser_list_and_coverage_ignore_too_far():
    c = _cand_db()
    c.execute("INSERT INTO adverts VALUES ('bham','x','http:x','needs_browser','',4,'2026-01-01T09:00:00')")
    c.commit()
    p = prefs()
    assert "bham" not in {j["job_id"] for j in advert_read.needs_browser_list(limit=0, prefs=p)}
    assert advert_read.needs_browser_list(limit=0, prefs=p) == []   # the only blocked one is too far
    assert advert_read.coverage(prefs=p, c=c)["unread"] == 3        # the other three, not the too-far one


# ------------------------------------------------------------------ the /commute page
def test_commute_page_escapes_advert_text():
    from jobhunt import commute_page
    c = _cand_db()
    # a hostile advert: the title is rendered on the page, the description must never be
    c.execute("UPDATE jobs SET title=?, description=? WHERE job_id='bham'",
              ("<script>alert(1)</script> Analyst", "<img src=x onerror=alert(2)> 2 days a week in Birmingham"))
    c.commit()
    html = commute_page.build(c, prefs())
    assert "<script>alert(1)</script>" not in html
    assert "<img src=x" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html      # the title, escaped
    assert "Too far" in html and "office days too far" in html
    assert "2 days/week in Birmingham" in html
    # the toggle explanation is on the page, both states
    assert "commute_check" in html
    assert "is <b>off</b>" in commute_page.build(c, prefs(commute_check=False))
    assert "is <b>on</b>" in html


def test_commute_route_and_nav_are_registered():
    from jobhunt import ui
    assert "commute" in [k for k, _href, _label, _ic in ui.NAV]
    assert "/commute" in [href for _k, href, _l, _i in ui.NAV]
    assert ui.ICONS["commute"].startswith("<svg")
    shell = ui.shell("commute", "Commute", "<p>body</p>")
    assert 'href="/commute"' in shell


def test_cli_commute_prints_verdicts(tmp_path, monkeypatch):
    from jobhunt import cli, db
    monkeypatch.setenv("JOBHUNT_HOME", str(tmp_path / "home"))
    c = db.init_db()
    c.execute("INSERT INTO jobs (job_id, source, title, company, location, workstyle, description, "
              "score, excluded, status, first_seen) VALUES ('bham','seed','Process Analyst','Acme Ltd',"
              "'Birmingham, England, UK','hybrid','Hybrid, 2 days a week in Birmingham office.',80,0,'new',"
              "'2026-01-01T09:00:00')")
    c.commit()
    c.close()
    assert cli.main(["commute"]) == 0
    assert cli.main(["commute", "--job", "bham"]) == 0
    assert cli.main(["commute", "--job", "nope"]) == 2


def test_cli_commute_json_output(tmp_path, monkeypatch, capsys):
    from jobhunt import cli, db
    monkeypatch.setenv("JOBHUNT_HOME", str(tmp_path / "home"))
    c = db.init_db()
    c.execute("INSERT INTO jobs (job_id, source, title, company, location, workstyle, description, "
              "score, excluded, status, first_seen) VALUES ('bham','seed','Process Analyst','Acme Ltd',"
              "'Birmingham, England, UK','hybrid','2 days a week in Birmingham office.',80,0,'new',"
              "'2026-01-01T09:00:00')")
    c.commit()
    c.close()
    capsys.readouterr()
    assert cli.main(["commute", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out[0]["verdict"] == "too_far" and out[0]["days"] == 2.0
