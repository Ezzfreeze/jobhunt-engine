"""Morning digest: only real reads, strong, today, still open - and the Today card."""
import datetime as dt
import shutil

import pytest

from legwork import advert_read, digest, rescore_db


@pytest.fixture(scope="module")
def _demo_template(tmp_path_factory):
    import os
    from legwork import demo
    h = tmp_path_factory.mktemp("digest-demo")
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
    return h


def _read(c, jid, like, reason="fits well", method="auto-read:claude", when=None):
    """Record a real read the way the reader does (a review, plus the timestamped advert_reads row)."""
    rescore_db.add(c, [jid, str(like), reason])
    if method:
        c.execute("INSERT OR REPLACE INTO advert_reads (job_id, method, provider, likelihood, reason, read_at) VALUES (?,?,?,?,?,?)",
                  (jid, method, "claude", like, reason, (when or dt.datetime.now()).replace(microsecond=0).isoformat()))
    c.commit()


def _ids(n=6):
    c = advert_read.conn()
    c.execute("DELETE FROM reviews")                    # the demo seeds a few reads: start from none
    c.execute("DELETE FROM advert_reads")
    c.commit()
    return c, [r[0] for r in c.execute(
        "SELECT job_id FROM jobs WHERE excluded=0 AND coalesce(status,'new')='new' AND job_id NOT IN "
        "(SELECT job_id FROM applications WHERE job_id IS NOT NULL) ORDER BY score DESC LIMIT ?", (n,))]


def test_new_matches_filters_and_sorts(demo):
    c, ids = _ids()
    _read(c, ids[0], 72, "auto-read (claude): solid fit [red flags: x]")
    _read(c, ids[1], 91)
    _read(c, ids[2], 60)                                              # below the bar
    _read(c, ids[3], 80, when=dt.datetime.now() - dt.timedelta(days=2))   # read before today
    c.execute("UPDATE reviews SET reviewed=? WHERE job_id=?", ((dt.date.today() - dt.timedelta(days=2)).isoformat(), ids[3]))
    c.commit()
    _read(c, ids[4], 85, method="auto-read:rules")
    c.execute("UPDATE reviews SET reviewed=? WHERE job_id=?", ((dt.date.today() - dt.timedelta(days=2)).isoformat(), ids[4]))
    c.commit()
    c.execute("UPDATE jobs SET status='skipped' WHERE job_id=?", (ids[1],))   # not for me
    c.commit()
    got = digest.new_matches()
    assert [m["job_id"] for m in got] == [ids[0]]
    assert got[0]["likelihood"] == 72 and got[0]["reason"] == "solid fit"
    c.execute("UPDATE jobs SET status='new' WHERE job_id=?", (ids[1],))
    c.commit()
    assert [m["likelihood"] for m in digest.new_matches()] == [91, 72]   # best first


def test_applied_and_unread_are_never_listed_and_bar_is_configurable(demo):
    c, ids = _ids()
    _read(c, ids[0], 70)
    _read(c, ids[1], 70)
    c.execute("INSERT INTO applications (job_id, title, company, applied_at, stage) VALUES (?,?,?,?,?)",
              (ids[1], "t", "c", "2026-12-01", "applied"))
    c.commit()
    assert [m["job_id"] for m in digest.new_matches()] == [ids[0]]
    assert digest.new_matches(prefs={"digest": {"min_likelihood": 75}}) == []
    assert digest.min_likelihood({}) == 65


def test_browser_read_review_without_timestamp_counts_by_day(demo):
    c, ids = _ids()
    _read(c, ids[0], 78, method=None)                                  # a plain `legwork review` from the browser sweep
    assert [m["job_id"] for m in digest.new_matches()] == [ids[0]]
    assert digest.new_matches(since=dt.datetime.now() + dt.timedelta(days=1)) == []


def test_newer_manual_review_is_not_hidden_by_old_auto_read_timestamp(demo):
    c, ids = _ids()
    old = dt.datetime.now() - dt.timedelta(days=7)
    new = dt.datetime.now().replace(microsecond=0)
    _read(c, ids[0], 60, when=old)
    rescore_db.add(c, [ids[0], "88", "manual review today"])
    c.execute("UPDATE reviews SET reviewed=? WHERE job_id=?", (new.date().isoformat(), ids[0]))
    c.commit()
    c.execute("INSERT OR REPLACE INTO advert_reads (job_id,method,provider,likelihood,reason,read_at) "
              "VALUES (?,?,?,?,?,?)", (ids[0], "auto-read:claude", "claude", 60, "old read", old.isoformat()))
    c.commit()
    got = digest.new_matches()
    assert ids[0] in {row["job_id"] for row in got}
    row = next(row for row in got if row["job_id"] == ids[0])
    assert row["likelihood"] == 88


def test_summary_counts(demo):
    c, ids = _ids()
    _read(c, ids[0], 80)
    _read(c, ids[1], 40)
    s = digest.summary()
    assert s["strong"] == 1 and s["newly_read"] == 2 and s["unread"] > 0
    c.execute("UPDATE jobs SET first_seen=? WHERE job_id=?", (dt.datetime.now().isoformat(), ids[2]))
    c.commit()
    assert digest.summary()["new_harvested"] >= 1


def test_today_card_lists_matches_and_has_an_empty_state(demo):
    from legwork import studio
    empty = studio._digest_card()
    assert empty == ""                                                  # nothing strong: no empty box at all
    c, ids = _ids()
    _read(c, ids[0], 88, "great <b>fit</b>")
    card = studio._digest_card()
    assert "1 new strong match today" in card and "88%" in card and f'data-digest-job="{ids[0]}"' in card
    assert "great &lt;b&gt;fit&lt;/b&gt;" in card                      # advert-derived text is escaped


def test_card_is_on_the_today_page(demo):
    from legwork import studio
    body, _js = studio.dashboard([], [], set(), lambda j: "", "Alex")
    assert "No new strong matches" not in body and 'class="dg"' not in body   # empty: no box
    assert body.index('class="coastal"') < body.index('class="today-grid"')   # hero comes first


def test_digest_excludes_roles_below_discover_score_bar(demo):
    """Today must never advertise a 'strong match' that Discover filters out (e.g. far-hybrid capped at 44)."""
    c, ids = _ids()
    _read(c, ids[0], 91, "Strong CV fit, but Glasgow requires three office days weekly")
    _read(c, ids[1], 78, "Strong local match")
    c.execute("UPDATE jobs SET score=44 WHERE job_id=?", (ids[0],))
    c.execute("UPDATE jobs SET score=68 WHERE job_id=?", (ids[1],))
    c.commit()
    got = digest.new_matches()
    assert [m["job_id"] for m in got] == [ids[1]]


def test_reason_panel_one_headline_number_and_adjusted_line(demo):
    from legwork import studio
    job = {"likelihood": 64, "is_read": True, "breakdown": {"likelihood": 75},
           "reasons": ["Likelihood 75% — have: Power BI, SOPs; gaps: SAP (read full advert: auto-read (ai:x): Strong overlap with the core duties. "
                       "Second sentence. [red flags: commission only])", "pay fine"]}
    rp = studio.reason_panel(job)
    assert rp["shown"] == 64 and rp["raw"] == 75 and rp["adjusted"] is True
    assert rp["verdict"] == "Strong overlap with the core duties."
    assert [item["text"] for item in rp["haves"]] == ["Power BI", "SOPs"]
    assert [item["text"] for item in rp["gaps"]] == ["SAP"]
    assert rp["red_flags"] == ["commission only"]
    assert "Likelihood 75%" in rp["details"]                              # raw text only lives in Details
    same = studio.reason_panel(dict(job, likelihood=75))
    assert same["adjusted"] is False
    unread = studio.reason_panel({"likelihood": 65, "is_read": False, "reasons": [
        "Likelihood 65% — have: core transferable skills; gaps: none obvious (matches 3/3 skills)"]})
    assert unread["raw"] is None and unread["haves"] == [] and unread["gaps"] == []
    js = studio.read_resource_text("studio.js")
    assert "adjusted to" in js and "'Details'" in js and "'Strengths'" in js and "'Gaps'" in js


def test_discover_default_segment_and_segments_render(demo):
    from legwork import app, score, db, jobs_page
    assert jobs_page.default_segment(9, 59) == "all" and jobs_page.default_segment(10, 59) == "read"
    c = db.init_db()
    prefs = score.load_prefs()
    scored = app.load_scored(c, prefs)
    body, script = jobs_page.build(scored, prefs, {}, [], reads={j["job_id"]: "pending" for j in scored})
    assert 'data-default="all"' in body and "Read (0)" in body and f"All ({len(scored)})" in body and "Unread (" in body
    assert "legwork-discover-seg" in script


def test_discover_segment_switch_is_remembered_even_when_code_switches_it():
    """Opening a hidden role from Today switches Discover to All in code; a refresh must show the same
    list, not an older remembered segment (Dan, 17 Dec: refresh showed a different, all-unread list)."""
    import inspect
    from legwork import jobs_page
    src = inspect.getsource(jobs_page)
    assert "setSeg(b.dataset.rs,!ev.isTrusted)" not in src
    assert "setSeg(b.dataset.rs);apply()" in src
