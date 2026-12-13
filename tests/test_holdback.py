"""What's holding you back: themes from real advert reads, ranking, suggestions, page and CLI.

Everything is synthetic: jobs, reviews and advert reads are written straight into a throwaway
JOBHUNT_HOME. No network, no AI - the only provider used is a fake that counts its calls.
"""
import datetime as dt
import json
import re

from jobhunt import advert_read, db, holdback


def _iso():
    return dt.datetime.now().replace(microsecond=0).isoformat()


def _add(c, jid, gaps=None, like=40, method="auto-read:fake", status="new", excluded=0,
         duplicate_of=None, title="Role", company="Co", track="dream", red_flags=None, days_ago=0):
    when = (dt.datetime.now() - dt.timedelta(days=days_ago)).replace(microsecond=0).isoformat()
    c.execute("INSERT OR REPLACE INTO jobs (job_id, source, title, company, location, workstyle, track, score, "
              "status, excluded, duplicate_of, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (jid, "test", title, company, "Bristol", "hybrid", track, 60, status, excluded, duplicate_of, when, when))
    c.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)",
              (jid, like, "read", json.dumps([]), json.dumps(list(gaps or [])), when[:10]))
    if method:
        c.execute("INSERT OR REPLACE INTO advert_reads (job_id, method, provider, likelihood, reason, "
                  "essential_missing_json, red_flags_json, read_at) VALUES (?,?,?,?,?,?,?,?)",
                  (jid, method, "fake", like, "read", "[]", json.dumps(list(red_flags or [])), when))
    c.commit()
    return c


def _seed(n, gaps=None, **kw):
    c = advert_read.conn()
    for i in range(n):
        _add(c, "j%03d" % i, gaps=gaps or ["Power BI development"], **kw)
    return c


def _row(jid, like, gaps, title="T", company="C", track="dream", red_flags=None):
    return {"job_id": jid, "likelihood": like, "gaps": list(gaps), "red_flags": list(red_flags or []),
            "title": title, "company": company, "track": track}


class _Fake:
    """A provider that counts calls and returns a fixed wording, standing in for the AI."""

    def __init__(self, steps=None):
        self.calls, self.prompts = 0, []
        self.steps = steps

    def json(self, prompt, timeout=240):
        self.calls += 1
        self.prompts.append(prompt)
        return {"steps": self.steps if self.steps is not None else []}


# ------------------------------------------------------------------ themes
def test_themes_group_by_normalised_gap(home):
    rows = [
        _row("a", 40, ["Power BI development"]),
        _row("b", 30, ["Power BI modelling"]),
        _row("c", 50, ["PMO experience"]),
        _row("d", 20, ["current PMO role"]),
        _row("e", 25, ["office days"]),
        _row("f", 35, ["commute"]),
        _row("g", 15, ["security clearance"]),
        _row("h", 20, ["degree"]),
        _row("i", 45, ["sector experience (logistics)"]),
    ]
    t = {x["label"]: x for x in holdback.themes(rows)}
    assert t["Power BI development"]["count"] == 2 and t["Power BI development"]["avg"] == 35
    assert t["PMO / project experience"]["count"] == 2
    assert t["Office location / commute"]["count"] == 2
    assert "Security clearance" in t and "Degree" in t
    assert "Sector experience (logistics)" in t                  # sector keeps the named sector
    assert t["Power BI development"]["examples"][0].endswith("@ C")


def test_theme_count_is_roles_not_mentions_and_track_reported(home):
    rows = [_row("a", 40, ["Power BI development", "Power BI modelling"], track="stopgap"),
            _row("b", 40, ["Power BI development"], track="dream")]
    t = holdback.themes(rows)[0]
    assert t["label"] == "Power BI development" and t["count"] == 2
    assert t["tracks"] == {"stop-gap": 1, "main": 1}
    assert t["track"] in ("main", "stop-gap")


def test_themes_rank_by_count_times_shortfall(home):
    rows = [_row("a1", 30, ["Power BI development"]), _row("a2", 30, ["Power BI development"]),
            _row("a3", 30, ["Power BI modelling"]),
            _row("b1", 20, ["degree"]), _row("b2", 20, ["degree"])]
    ranked = holdback.themes(rows)
    assert ranked[0]["label"] == "Power BI development"          # 3 x 70 beats 2 x 80
    assert ranked[0]["score"] == 210 and ranked[1]["score"] == 160
    assert ranked[0]["score"] > ranked[1]["score"]


def test_red_flags_are_accepted_but_never_called_a_cv_gap(home):
    rows = [_row("a", 20, [], red_flags=["commission only"])]
    t = holdback.themes(rows)[0]
    assert t["kind"] == "red_flag"
    step = holdback.next_steps(t, lines=[])
    assert step["type"] == "Accept" and "red flag" in step["text"]


# ------------------------------------------------------------------ next steps
_POWERBI = {"key": "powerbi", "label": "Power BI development", "kind": "gap", "type": None,
            "course": "Microsoft PL-300 (Power BI Data Analyst)", "cv": r"(power bi|powerbi)"}


def test_cv_wording_only_when_cv_evidence_exists_and_quotes_it(home):
    lines = ["Built a Power BI pick-rate dashboard fed from WMS exports", "Skill: SQL"]
    step = holdback.next_steps(_POWERBI, lines=lines)
    assert step["type"] == "CV wording"
    assert "Built a Power BI pick-rate dashboard fed from WMS exports" in step["text"]
    other = holdback.next_steps(_POWERBI, lines=["Skill: SQL"])
    assert other["type"] == "Short course"                       # no CV evidence -> not CV wording


def test_course_suggestions_never_claim_the_person_holds_them(home):
    step = holdback.next_steps(_POWERBI, lines=[])
    assert step["type"] == "Short course" and "Microsoft PL-300" in step["text"]
    low = step["text"].lower()
    assert "not on your cv yet" in low
    assert "you have" not in low and "you hold" not in low and "already" not in low
    pmo = holdback.next_steps({"key": "pmo", "label": "PMO / project experience", "kind": "gap",
                               "type": None, "course": "APM PFQ / PRINCE2 Foundation",
                               "cv": r"(pmo|prince2)"}, lines=[])
    assert pmo["type"] == "Short course" and "PRINCE2" in pmo["text"]


def test_hard_and_search_themes_get_their_own_step_type(home):
    clearance = {"key": "clearance", "label": "Security clearance", "kind": "gap", "type": "Accept"}
    assert holdback.next_steps(clearance)["type"] == "Accept"
    loc = {"key": "location", "label": "Office location / commute", "kind": "gap", "type": "Search change"}
    assert holdback.next_steps(loc)["type"] == "Search change"
    sec = {"key": "sector:logistics", "label": "Sector experience (logistics)", "kind": "gap",
           "type": "Search change"}
    assert holdback.next_steps(sec)["type"] == "Search change"


# ------------------------------------------------------------------ reads / insights
def test_reads_only_real_open_and_recent(home):
    c = advert_read.conn()
    _add(c, "keep", gaps=["degree"])
    _add(c, "rules", gaps=["degree"], method="auto-read:rules")        # keyword guess, not a read
    _add(c, "applied", gaps=["degree"], status="applied")              # not an open role
    _add(c, "excluded", gaps=["degree"], excluded=1)
    _add(c, "dupe", gaps=["degree"], duplicate_of="keep")
    _add(c, "old", gaps=["degree"], days_ago=90)                       # outside the window
    ids = {r["job_id"] for r in holdback.reads(days=30)}
    assert ids == {"keep"}
    long_ids = {r["job_id"] for r in holdback.reads(days=365)}
    assert long_ids == {"keep", "old"}          # wider window, still real reads of open roles only
    assert "rules" not in long_ids
    assert "applied" not in long_ids and "excluded" not in long_ids and "dupe" not in long_ids


def test_insights_empty_state_below_ten_reads(home):
    _seed(9)
    res = holdback.insights(days=30)
    assert res["empty"] is True and res["reads"] == 9 and res["themes"] == []
    assert "10" in res["note"]
    c = advert_read.conn()
    _add(c, "tenth", gaps=["degree"])
    res = holdback.insights(days=30)
    assert res["empty"] is False and res["reads"] == 10 and res["themes"]


def test_insights_are_built_from_stored_reads(home):
    c = advert_read.conn()
    for i in range(6):
        _add(c, "p%02d" % i, gaps=["Power BI development"], like=30)
    for i in range(4):
        _add(c, "d%02d" % i, gaps=["degree"], like=20)
    res = holdback.insights(days=30)
    assert res["reads"] == 10 and not res["empty"]
    top = res["themes"][0]
    assert top["label"] == "Power BI development" and top["count"] == 6
    assert top["next_step"]["type"] in ("CV wording", "Short course")


# ------------------------------------------------------------------ page + CLI
def test_page_escapes_everything(home):
    from jobhunt import insights_page
    c = advert_read.conn()
    for i in range(10):
        _add(c, "j%02d" % i, gaps=["Power BI development"],
             title="Role <script>alert(1)</script>", company="Acme & Sons")
    body, script = insights_page.build()
    assert "<script>alert" not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "Acme &amp; Sons" in body
    assert "data-insight-ask" in script              # the only script is the Ask AI click handler
    assert "<script>alert" not in script


def test_page_empty_state(home):
    from jobhunt import insights_page
    _seed(3)
    body, _ = insights_page.build()
    assert "Not enough reads yet" in body and "Role" not in body


def test_cli_insights_json_and_text(home, capsys):
    from jobhunt import cli
    _seed(10, title="Process Analyst")
    assert cli.main(["insights", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["reads"] == 10 and out["themes"]
    assert cli.main(["insights", "--days", "7"]) == 0
    text = capsys.readouterr().out
    assert "What's holding you back" in text and "based on 10 reads" in text


def test_cli_insights_handles_an_empty_home(home, capsys):
    from jobhunt import cli
    db.init_db()
    assert cli.main(["insights", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["empty"] is True and out["reads"] == 0


# ------------------------------------------------------------------ optional AI wording
def test_no_ai_call_unless_ai_wording_is_enabled(home, monkeypatch):
    _seed(10)
    fake = _Fake(steps=["Try this instead"] * 5)
    monkeypatch.setattr(holdback, "pick_provider", lambda name=None, prefs=None: ("fake", fake))
    off = holdback.insights(days=30, prefs={"insights": {"ai_wording": False}}, provider=None)
    assert fake.calls == 0 and all(not t["next_step"].get("ai_wording") for t in off["themes"])
    on = holdback.insights(days=30, prefs={"insights": {"ai_wording": True}}, provider=None)
    assert fake.calls == 1
    assert on["themes"][0]["next_step"]["text"] == "Try this instead"
    assert on["themes"][0]["next_step"]["ai_wording"] is True
    assert [t["count"] for t in on["themes"]] == [t["count"] for t in off["themes"]]   # counts never from AI
    assert "TASK: INSIGHTS_WORDING" in fake.prompts[0]


def test_ai_wording_that_invents_a_number_is_discarded(home):
    _seed(10)
    fake = _Fake(steps=["Do 99 things"] * 5)
    res = holdback.insights(days=30, prefs={"insights": {"ai_wording": True}}, provider=fake)
    assert fake.calls == 1
    assert "99" not in res["themes"][0]["next_step"]["text"]
    assert not res["themes"][0]["next_step"].get("ai_wording")


def test_teaser_points_at_insights_only_when_there_is_something(home):
    _seed(3)
    assert holdback.teaser() == ""
    c = advert_read.conn()
    for i in range(3, 10):
        _add(c, "j%03d" % i, gaps=["Power BI development"])
    line = holdback.teaser()
    assert "Top thing holding you back" in line and "/insights" in line
    assert line.count("\n") == 0


def test_classify_is_deterministic_and_readable(home):
    assert holdback.classify("Power BI modelling") == holdback.classify("power bi modelling")
    key, label, _ = holdback.classify("SQL")
    assert key == "sql" and label == "SQL"
    key, label, _ = holdback.classify("experience in the healthcare sector")
    assert label == "Sector experience (healthcare)"
    assert holdback.classify("") is None
    assert holdback.classify("Power BI modelling")[1] == "Power BI development"


# ------------------------------------------------------------------ Ask AI per theme
_PREFS = {"location": {"search_town": "Bristol"}}
_ASK_COURSE = {"key": "powerbi", "label": "Power BI development", "kind": "gap", "type": None,
               "count": 6, "examples": ["BI Analyst @ Acme", "Data Analyst @ Beta", "BI Analyst @ Acme"],
               "course": "Microsoft PL-300 (Power BI Data Analyst)", "cv": r"(power bi|powerbi)",
               "next_step": {"type": "Short course",
                             "text": "Short course: Microsoft PL-300. It is not on your CV yet."}}


def test_course_ai_prompt_carries_theme_count_examples_and_town(home):
    p = holdback.ai_prompt(_ASK_COURSE, _PREFS)
    assert "Power BI development" in p and "6 roles" in p
    assert "BI Analyst @ Acme" in p and "Data Analyst @ Beta" in p
    assert p.count("BI Analyst @ Acme") == 1                     # the same example is not repeated
    assert "I'm near Bristol" in p
    assert "cost (GBP)" in p and "free Skills Bootcamps" in p and "Advanced Learner Loan" in p
    assert "best value option first" in p and "official course pages" in p
    assert "for 1 role I'm targeting" in holdback.ai_prompt({**_ASK_COURSE, "count": 1}, _PREFS)


def test_course_ai_prompt_never_claims_the_person_holds_the_qualification(home):
    p = holdback.ai_prompt(_ASK_COURSE, _PREFS)
    low = p.lower()
    assert "i'm missing power bi development" in low
    assert re.search(r"i (already )?(have|hold|completed|finished|got|earned)[^.]{0,40}power bi", low) is None
    for bad in ("i hold", "i am certified", "i've completed", "already qualified", "my pl-300"):
        assert bad not in low
    assert "don't recommend anything i already have on my cv" in low      # ask, never assume


def test_cv_wording_ai_prompt_quotes_the_line_and_bans_new_facts(home):
    line = "Built a Power BI pick-rate dashboard fed from WMS exports"
    t = {"key": "powerbi", "label": "Power BI development", "kind": "gap", "count": 4,
         "cv": r"(power bi|powerbi)",
         "next_step": {"type": "CV wording",
                       "text": 'CV wording: your CV already shows this - surface it near the top for these '
                               'roles and quote it as is: "' + line + '".'}}
    p = holdback.ai_prompt(t, _PREFS)
    assert 'My CV already shows: "' + line + '"' in p
    assert "2-3" in p and "no new facts or numbers" in p
    assert "you have" not in p.lower()


def test_cv_wording_ai_prompt_falls_back_to_the_cv_when_the_step_was_reworded(home):
    d = home / "profile"
    d.mkdir(parents=True, exist_ok=True)
    (d / "cv_content.json").write_text(json.dumps(
        {"name": "Alex Morgan", "skill_groups": {"core": ["Tools", "SQL, Power BI, Excel"]}}), encoding="utf-8")
    t = {"key": "powerbi", "label": "Power BI development", "kind": "gap", "count": 3,
         "cv": r"(power bi|powerbi)", "next_step": {"type": "CV wording", "text": "Surface it near the top."}}
    assert 'My CV already shows: "Skill: Power BI"' in holdback.ai_prompt(t, _PREFS)


def test_search_and_hard_bar_ai_prompts_use_their_own_template(home):
    loc = {"key": "location", "label": "Office location / commute", "kind": "gap", "count": 5,
           "next_step": {"type": "Search change", "text": "Search change: tighten your location filters."}}
    p = holdback.ai_prompt(loc, _PREFS)
    assert "5 roles are marked down for Office location / commute" in p
    assert "saved searches and filters" in p and "which preference to change" in p
    cl = {"key": "clearance", "label": "Security clearance", "kind": "gap", "count": 3,
          "next_step": {"type": "Accept", "text": "Accept: security clearance is a hard requirement."}}
    a = holdback.ai_prompt(cl, _PREFS)
    assert "Roles needing Security clearance keep appearing" in a
    assert "roles that sponsor it" in a and "filter me out" not in a and "help me filter them out" in a
    deg = {"key": "degree", "label": "Degree", "kind": "gap", "count": 7,
           "next_step": {"type": "Accept", "text": "Accept: a degree is a fixed requirement."}}
    d = holdback.ai_prompt(deg, _PREFS)                       # still worth researching, not a hard bar
    assert "I'm missing Degree for 7 roles I'm targeting" in d
    assert "courses or certifications" in d and "keep appearing" not in d


def test_page_renders_one_ask_ai_button_per_theme_with_its_prompt(home):
    from jobhunt import insights_page
    c = advert_read.conn()
    for i in range(6):
        _add(c, "p%d" % i, gaps=["Power BI development"], title="BI Analyst", company="Acme")
    for i in range(4):
        _add(c, "d%d" % i, gaps=["security clearance"], title="Analyst", company="Beta")
    body, script = insights_page.build()
    assert body.count("data-insight-ask") == 2
    assert '<button class="btn sm" data-insight-ask data-prompt="' in body
    assert 'data-insight-label="Power BI development"' in body
    assert "I&#x27;m missing Power BI development for 6 roles I&#x27;m targeting" in body
    assert "Roles needing Security clearance keep appearing" in body
    assert "Ask AI</button>" in body and "data-insight-ask" in script


def test_page_ask_ai_prompt_is_escaped_and_no_ai_is_called_server_side(home, monkeypatch):
    from jobhunt import insights_page
    _seed(10, title='Role " onmouseover="alert(1)', company="Acme & Sons")
    fake = _Fake(steps=["Try this instead"] * 5)
    monkeypatch.setattr(holdback, "pick_provider", lambda name=None, prefs=None: ("fake", fake))
    body, script = insights_page.build()
    assert fake.calls == 0                                        # the prompt is a template, not a call
    assert body.count("data-insight-ask") == 1
    assert 'onmouseover="alert(1)' not in body                     # nothing breaks out of the attribute
    assert "&quot; onmouseover=&quot;alert(1)" in body
    assert "<script>alert" not in body


def test_dashboard_serves_the_ask_ai_buttons(chat_server):
    cl = chat_server(chat_on=False)              # no chat panel: the click falls back to a copyable box
    c = advert_read.conn()
    for i in range(10):
        _add(c, "s%02d" % i, gaps=["security clearance"], title="BI Analyst", company="Acme")
    code, html = cl.get("/insights")
    assert code == 200
    assert b"data-insight-ask" in html and b"data-prompt=" in html and b"Ask AI</button>" in html
    assert b"Roles needing Security clearance keep appearing" in html
    assert b'id="jhchat"' not in html and b"data-askai" not in html
