"""Commute check: parsing office days, the verdicts, the pre-read skip and the /commute page.

No network and no real Legwork home: the database tests use an in-memory SQLite database built from
the real schema, and the CLI test points LEGWORK_HOME at a throwaway directory under pytest's temp
dir. Advert text in the page test is deliberately hostile HTML so the escaping is checked.
"""
import json
import sqlite3

from legwork import advert_read, commute, score

PREFS = {
    "location": {
        "commutable": ["plymouth", "tavistock", "ivybridge", "saltash", "south hams"],
        "search_town": "Plymouth",
        "search_postcode": "PL1 1AA",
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


# ------------------------------------------------------------------ real-data regressions
def test_office_wording_is_never_read_as_a_place_name():
    """'in the office at least 3 days a week' used to capture the town "least 3" -> too_far."""
    text = "working in the office at least 3 days a week"
    assert commute._extract_place(text) == ""                      # not "least 3"
    assert commute.office_days(text, known_places=["plymouth"]) == (3.0, [])
    r = commute.classify(job(title="Team Manager", location="Plymouth, England, UK", remote="hybrid",
                             description="Plymouth City Council, hybrid - working in the office "
                                         "at least 3 days a week"), prefs())
    assert r["verdict"] == "local" and r["place"] == "Plymouth, England, UK", r


def test_monthly_frequency_is_normalised_not_read_as_weekly():
    """'2 days a month' was read as 2 days/week, with the unit word 'month' taken as the town."""
    days, places = commute.office_days("2 days a month in the office")
    assert days is not None and days < 1.0 and places == [], (days, places)
    assert commute._extract_place("2 days a month in the office") == ""
    # a word number and the adverb form are monthly too, and never the full week
    for text in ("two days a month in the office", "2 days monthly in the office",
                 "in the office two days a month", "two days per month on site"):
        days, _ = commute.office_days(text)
        assert days is not None and days < 1.0, (text, days)
    # fortnightly is half the rate, not the weekly one
    assert commute.office_days("2 days a fortnight in the office")[0] == 1.0


def test_no_place_means_never_too_far():
    """In doubt the verdict stays unknown/reachable: too_far needs days, a place and no way to tell."""
    r = commute.classify(job(title="Analyst", location="", remote="",
                             description="3 days a week in the office"), prefs())
    assert r["verdict"] in ("unknown", "reachable"), r
    r2 = commute.classify(job(title="Analyst", location="", remote="",
                              description="3 days a week in birmingham"), prefs())
    assert r2["verdict"] in ("unknown", "reachable"), r2


def test_job_location_decides_when_the_advert_names_no_place():
    """No valid place in the advert -> the job's own location; commutable -> local."""
    r = commute.classify(job(title="Children's Team Manager", location="Plymouth", remote="hybrid",
                             description="hybrid - at least 3 days a week in the office"), prefs())
    assert r["verdict"] == "local" and r["place"] == "Plymouth", r
    # A far place named in the advert used to override the listing's own location. Since the third
    # fix round the job's location field wins - see
    # test_job_location_wins_over_a_place_in_the_description.


# ------------------------------------------------------------------ postcodes (fix round 3)
def test_commutable_postcode_areas_default_and_explicit():
    """location.commutable_postcodes wins; unset, it is the area of search_postcode - never a built-in area."""
    assert commute.commutable_postcodes(prefs()) == ["PL"]                      # from search_postcode
    assert commute.commutable_postcodes(prefs(search_postcode=None)) == []      # no built-in area
    assert commute.commutable_postcodes(prefs(search_postcode="TQ1 1AA")) == ["TQ"]
    assert commute.commutable_postcodes(prefs(commutable_postcodes=["PL", "TQ"])) == ["PL", "TQ"]
    assert commute.commutable_postcodes(prefs(commutable_postcodes=["pl1 1ae"])) == ["PL"]


def test_postcode_in_a_commutable_area_is_local():
    p = prefs()
    for pc in ("PL11AE", "PL1 1AE", "PL6 5TR"):
        r = commute.classify(job(location=pc, remote="onsite",
                                 description="5 days a week in the office"), p)
        assert r["verdict"] == "local", (pc, r)
    # the advert's own place can be a postcode too, not just the location field
    r = commute.classify(job(title="Site Manager", location="Devon", remote="",
                             description="2 days a week in PL6 5TR"), p)
    assert r["verdict"] == "local" and "PL6 5TR" in r["place"], r


def test_postcodes_outside_the_commutable_areas_are_too_far_unless_listed():
    p = prefs()
    for pc in ("SE13QX", "SE1 3QX", "NN36FL", "NN3 6FL", "EX11AE", "EX1 1AE"):
        r = commute.classify(job(location=pc, remote="onsite",
                                 description="5 days a week in the office"), p)
        assert r["verdict"] == "too_far", (pc, r)
    # TQ is NOT in the default list ...
    tq = job(location="TQ1 1AA", remote="onsite", description="5 days a week in the office")
    assert commute.classify(tq, p)["verdict"] == "too_far"
    # ... unless the person lists it, or their search_postcode derives it
    assert commute.classify(tq, prefs(commutable_postcodes=["PL", "TQ"]))["verdict"] == "local"
    assert commute.classify(tq, prefs(search_postcode="TQ1 1AA"))["verdict"] == "local"
    # an explicitly listed area turns a too-far postcode local
    se = job(location="SE13QX", remote="onsite", description="5 days a week in the office")
    assert commute.classify(se, prefs(commutable_postcodes=["PL", "SE"]))["verdict"] == "local"


def test_job_location_wins_over_a_place_in_the_description():
    """Round 3: a commutable location is local even when the advert text names another place."""
    r = commute.classify(job(title="Rail Senior Quantity Surveyor", location="Plymouth", remote="onsite",
                             description="5 days a week in Wiltshire"), prefs())
    assert r["verdict"] == "local" and r["place"] == "Plymouth", r
    r2 = commute.classify(job(title="Rail Senior Quantity Surveyor", location="PL1 1AE", remote="onsite",
                              description="5 days a week in Wiltshire"), prefs())
    assert r2["verdict"] == "local", r2
    # a location that is NOT commutable still lets the advert's far place decide
    r3 = commute.classify(job(title="Analyst", location="Bristol, England, UK", remote="hybrid",
                              description="2 days a week in Birmingham"), prefs())
    assert r3["verdict"] == "too_far", r3


def test_country_and_region_only_locations_are_not_places():
    """Round 3: country/region words are not places, so these are unknown - never too_far."""
    generic = ["United Kingdom", "UK", "England", "Great Britain", "Scotland", "Wales",
               "Remote", "Nationwide", "Various", "Multiple locations"]
    for loc in generic:
        r = commute.classify(job(location=loc, remote="",
                                 description="5 days a week in the office"), prefs())
        assert r["verdict"] != "too_far", (loc, r)
    # "Remote" is a genuinely remote role; every other one has no place to judge at all
    for loc in generic:
        if loc == "Remote":
            continue
        r = commute.classify(job(location=loc, remote="",
                                 description="5 days a week in the office"), prefs())
        assert r["verdict"] == "unknown", (loc, r)
    assert commute.classify(job(location="Remote", remote="",
                                description="5 days a week in the office"), prefs())["verdict"] == "remote"
    # the same words in the advert text are not places either
    r = commute.classify(job(location="", remote="",
                             description="5 days a week in the United Kingdom"), prefs())
    assert r["verdict"] == "unknown", r


def test_real_adverts_from_the_board():
    """The real adverts that exposed the parsing bugs, classified end to end."""
    cases = [
        (dict(title="Children's Team Manager", location="Plymouth", remote="hybrid",
              description="Plymouth City Council, hybrid - at least 3 days a week in the office"),
         "local"),
        (dict(title="Senior Electrical Engineer", location="Remote, UK", remote="remote",
              description="remote with 2 days a month on site in Birmingham"), "occasional"),
        (dict(title="Senior Pricing Analyst", location="Bristol, England, UK", remote="onsite",
              description="5 days a week in Bristol BS10"), "too_far"),
        (dict(title="Network Analyst", location="Market Drayton", remote="hybrid",
              description="3 days a week on site"), "too_far"),
    ]
    for kw, want in cases:
        r = commute.classify(job(**kw), prefs())
        assert r["verdict"] == want, (kw, r)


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
    # needs_browser_list() opens the shared home database by default, so the in-memory one has to
    # be handed to it explicitly (like coverage() below) - otherwise it reads a real ~/.legwork.
    assert "bham" not in {j["job_id"] for j in advert_read.needs_browser_list(limit=0, prefs=p, c=c)}
    assert advert_read.needs_browser_list(limit=0, prefs=p, c=c) == []   # the only blocked one is too far
    assert advert_read.coverage(prefs=p, c=c)["unread"] == 3             # the other three, not the too-far one


# ------------------------------------------------------------------ the /commute page
def test_commute_page_escapes_advert_text():
    from legwork import commute_page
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
    assert "postcode areas: PL" in html               # the derived commutable postcode areas
    assert "is <b>off</b>" in commute_page.build(c, prefs(commute_check=False))
    assert "is <b>on</b>" in html


def test_commute_route_and_nav_are_registered():
    from legwork import ui
    assert "commute" in [k for k, _href, _label, _ic in ui.NAV]
    assert "/commute" in [href for _k, href, _l, _i in ui.NAV]
    assert ui.ICONS["commute"].startswith("<svg")
    shell = ui.shell("commute", "Commute", "<p>body</p>")
    assert 'href="/commute"' in shell


def test_cli_commute_prints_verdicts(tmp_path, monkeypatch):
    from legwork import cli, db
    monkeypatch.setenv("LEGWORK_HOME", str(tmp_path / "home"))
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
    from legwork import cli, db
    monkeypatch.setenv("LEGWORK_HOME", str(tmp_path / "home"))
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
