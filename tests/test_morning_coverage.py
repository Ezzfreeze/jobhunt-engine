"""Coverage: the browser-read backlog drains, and the numbers are visible. No AI, no browser, no network."""
import datetime as dt
import json
import shutil

import pytest

from legwork import advert_read, ai_runner, automation, dispatch


@pytest.fixture(scope="module")
def _demo_template(tmp_path_factory):
    import os
    from legwork import demo
    h = tmp_path_factory.mktemp("morning-demo")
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
    monkeypatch.setattr(advert_read._Http, "page", lambda self, url: advert_read.Fetched(
        origin="test", status="failed", note="no network in tests"))
    advert_read.FETCHERS.clear()
    c = advert_read.conn()
    c.execute("DELETE FROM agent_tasks")
    c.commit()
    yield h
    advert_read.FETCHERS.clear()


def _prefs(**review):
    from legwork import score
    p = score.load_prefs()
    p["review"] = dict(p.get("review") or {}, **review)
    return p


def _block(c, jids, days_ago=0):
    at = (dt.datetime.now() - dt.timedelta(days=days_ago)).replace(microsecond=0).isoformat()
    for j in jids:
        c.execute("INSERT OR REPLACE INTO adverts (job_id, text, origin, status, note, chars, fetched_at) "
                  "VALUES (?,?,?,?,?,?,?)", (j, "", "test", "needs_browser", "", 0, at))
    c.commit()


def _fake_trigger(monkeypatch):
    """Stands in for automation.trigger: queues the task row like the real one but never starts an AI."""
    calls = []

    def trig(key):
        calls.append(key)
        ac = automation.conn()
        ac.execute("INSERT INTO agent_tasks (job_id, action, status, created_at, updated_at) VALUES (NULL,?,?,?,?)",
                   (f"sweep:{key}", "queued", automation.now(), automation.now()))
        ac.commit()
        return {"ok": True, "state": "queued"}

    monkeypatch.setattr(automation, "trigger", trig)
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "claude")
    return calls


def _finish_sweep():
    ac = automation.conn()
    ac.execute("UPDATE agent_tasks SET status='done' WHERE action='sweep:browser_read'")
    ac.commit()


# ------------------------------------------------------------------ the sweep re-runs while a backlog remains
def test_browser_sweep_reruns_after_finishing_up_to_the_daily_max(demo, monkeypatch):
    calls = _fake_trigger(monkeypatch)
    p = _prefs(browser_sweeps_per_day=3)
    assert advert_read.queue_browser_reads(40, p) is True
    assert advert_read.queue_browser_reads(40, p) is False       # one is still queued: never two at once
    _finish_sweep()
    assert advert_read.queue_browser_reads(40, p) is True        # finished + backlog left -> go again, same day
    _finish_sweep()
    assert advert_read.queue_browser_reads(40, p) is True
    _finish_sweep()
    assert advert_read.queue_browser_reads(40, p) is False       # 3 a day is the ceiling
    assert len(calls) == 3


def test_finishing_a_browser_sweep_queues_the_next_while_a_backlog_remains(demo, monkeypatch):
    calls = _fake_trigger(monkeypatch)
    monkeypatch.setattr(dispatch, "kick_async", lambda: None)
    monkeypatch.setattr(advert_read, "needs_browser_list", lambda limit=None, prefs=None: [{"job_id": "x"}] * 30)
    assert advert_read.queue_browser_reads(30) is True
    tid = automation.conn().execute("SELECT task_id FROM agent_tasks WHERE action='sweep:browser_read'").fetchone()[0]
    monkeypatch.setattr(advert_read, "needs_browser_list", lambda limit=None, prefs=None: [{"job_id": "x"}] * 5)
    dispatch.finish(tid, "ok", "read 25")
    assert len(calls) == 2                                     # it made progress: hand the rest over straight away
    monkeypatch.setattr(advert_read, "needs_browser_list", lambda limit=None, prefs=None: [])
    tid2 = automation.conn().execute("SELECT max(task_id) FROM agent_tasks").fetchone()[0]
    dispatch.finish(tid2, "ok", "read 5")
    assert len(calls) == 2                                     # backlog empty -> nothing more


def test_sweeps_per_day_is_configurable_and_no_backlog_means_no_sweep(demo, monkeypatch):
    calls = _fake_trigger(monkeypatch)
    assert advert_read.queue_browser_reads(0, _prefs()) is False
    p = _prefs(browser_sweeps_per_day=1)
    assert advert_read.queue_browser_reads(5, p) is True
    _finish_sweep()
    assert advert_read.queue_browser_reads(5, p) is False
    assert len(calls) == 1


def test_only_claude_gets_browser_sweeps(demo, monkeypatch):
    calls = _fake_trigger(monkeypatch)
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "codex")
    assert advert_read.queue_browser_reads(9, _prefs()) is False and not calls


def test_run_hands_over_the_whole_backlog_not_just_todays_new_blocks(demo, monkeypatch):
    calls = _fake_trigger(monkeypatch)
    c = advert_read.conn()
    p = _prefs()
    top = advert_read.candidates(c, p)[:3]
    _block(c, [j["job_id"] for j in top], days_ago=6)            # blocked last week; nothing new is blocked today
    res = advert_read.run(limit=1, prefs=p, provider="rules", trigger="after run", log=lambda *_: None)
    assert res["needs_browser"] == 0 and calls == ["browser_read"]
    assert "browser reads handed" in res["note"]


# ------------------------------------------------------------------ sizing and ordering
def test_needs_browser_list_is_best_first_newest_first_and_sized_from_prefs(demo):
    c = advert_read.conn()
    p = _prefs()
    cands = advert_read.candidates(c, p)
    ids = [j["job_id"] for j in cands[:6]]
    _block(c, ids)
    for k, jid in enumerate(ids):                                # equal score, differing age
        c.execute("UPDATE jobs SET score=80, first_seen=? WHERE job_id=?", (f"2026-12-0{k + 1}T08:00:00", jid))
    c.execute("UPDATE jobs SET score=95 WHERE job_id=?", (ids[0],))
    c.commit()
    rows = advert_read.needs_browser_list(limit=0, prefs=p)
    got = [r["job_id"] for r in rows]
    assert got[0] == ids[0]
    assert got[1:] == list(reversed(ids[1:]))                    # then newest first among equals
    assert advert_read.cfg(p)["browser_batch"] == 25
    assert len(advert_read.needs_browser_list(prefs=_prefs(browser_batch=2))) == 2
    assert len(advert_read.needs_browser_list(limit=3, prefs=p)) == 3


def test_sweep_prompt_carries_the_configured_batch(demo, monkeypatch):
    c = dispatch.conn()
    c.execute("INSERT INTO agent_tasks (job_id, action, status, created_at, updated_at) VALUES (NULL,'sweep:browser_read','queued','x','x')")
    c.commit()
    t = c.execute("SELECT * FROM agent_tasks WHERE action='sweep:browser_read'").fetchone()
    txt = dispatch.prompt_for(c, t, "claude")
    assert "up to 25 of" in txt and "{batch}" not in txt
    monkeypatch.setattr(advert_read, "cfg", lambda prefs=None: dict(advert_read.DEFAULTS, browser_batch=7))
    assert "up to 7 of" in dispatch.prompt_for(c, t, "claude")


def test_candidates_best_first_so_the_cap_leaves_the_weakest(demo):
    from legwork import score
    c = advert_read.conn()
    cands = advert_read.candidates(c, _prefs())
    ranks = [(j["likelihood"], j["score"]) for j in cands]
    assert ranks == sorted(ranks, key=lambda rank: (-rank[0], -rank[1]))
    assert all(j["likelihood"] <= score.UNREAD_CAP for j in cands)


def test_failed_fetch_is_retried_after_a_couple_of_days_not_a_month(demo):
    c = advert_read.conn()
    p = _prefs()
    j = advert_read.candidates(c, p)[0]["job_id"]
    for days, expect in ((0, False), (3, True)):
        at = (dt.datetime.now() - dt.timedelta(days=days)).replace(microsecond=0).isoformat()
        c.execute("INSERT OR REPLACE INTO adverts (job_id, text, origin, status, note, chars, fetched_at) "
                  "VALUES (?,?,?,?,?,?,?)", (j, "", "test", "failed", "HTTP 500", 0, at))
        c.commit()
        assert (j in {x["job_id"] for x in advert_read.candidates(c, p)}) is expect


# ------------------------------------------------------------------ coverage numbers
def test_coverage_counts(demo):
    c = advert_read.conn()
    p = _prefs()
    base = advert_read.coverage(p)
    assert set(base) == {"unread", "needs_browser", "fetch", "linkedin_guest", "companion",
                         "still_needs_browser", "read_today", "failed"}
    assert base["unread"] > 4 and base["needs_browser"] == 0 and base["failed"] == 0
    ids = [j["job_id"] for j in advert_read.candidates(c, p)[:4]]
    _block(c, ids[:2])
    c.execute("INSERT OR REPLACE INTO adverts (job_id, text, origin, status, note, chars, fetched_at) VALUES (?,?,?,?,?,?,?)",
              (ids[2], "", "t", "failed", "", 0, automation.now()))
    from legwork import rescore_db
    rescore_db.add(c, [ids[3], "70", "read it in the browser"])    # a browser read lands as a plain review
    cov = advert_read.coverage(p)
    assert cov["needs_browser"] == 2 and cov["failed"] == 1
    assert cov["still_needs_browser"] == 2 and cov["fetch"] > 0
    assert cov["unread"] == base["unread"] - 1
    assert cov["read_today"] == base["read_today"] + 1
    assert "2 need the browser" in advert_read.coverage_line(cov)


def test_coverage_labels_adzuna_companion_route_only_when_connected(demo, monkeypatch):
    from legwork import browser_bridge

    c = advert_read.conn()
    p = _prefs()
    job = advert_read.candidates(c, p)[0]
    c.execute("UPDATE jobs SET url=? WHERE job_id=?", ("https://www.adzuna.co.uk/land/42", job["job_id"]))
    c.execute("INSERT OR REPLACE INTO adverts (job_id,text,origin,status,note,chars,fetched_at) VALUES (?,?,?,?,?,?,?)",
              (job["job_id"], "", "http:adzuna", "needs_browser", "", 0, automation.now()))
    c.commit()
    monkeypatch.setattr(browser_bridge, "status", lambda: {"connected": True, "paused": False})
    assert advert_read.coverage(p, c)["companion"] == 1
    monkeypatch.setattr(browser_bridge, "status", lambda: {"connected": False, "paused": False})
    coverage = advert_read.coverage(p, c)
    assert coverage["companion"] == 0 and coverage["still_needs_browser"] == 1


def test_failed_ai_read_stays_unread_and_never_becomes_a_score(demo):
    c = advert_read.conn()
    p = _prefs()
    before = advert_read.coverage(p)
    reviews_before = c.execute("SELECT count(*) FROM reviews").fetchone()[0]

    def boom(prompt):
        raise ai_runner.AIError("timed out")
    orig = advert_read.pick_provider
    advert_read.pick_provider = lambda name=None, rc=None: ("fake", ai_runner.FakeProvider(fn=boom))
    try:
        res = advert_read.run(limit=2, prefs=p, min_chars=1, log=lambda *_: None)
    finally:
        advert_read.pick_provider = orig
    assert res["ai_errors"] >= 1 and res["read"] == 0
    assert c.execute("SELECT count(*) FROM reviews").fetchone()[0] == reviews_before
    assert advert_read.coverage(p)["unread"] == before["unread"]


def test_cli_read_status_and_automations_row_show_coverage(demo, capsys):
    from legwork import cli
    rc = cli.main(["read", "--status", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and "fetch" in out and "linkedin_guest" in out and "companion" in out
    row = next(i for i in automation.snapshot(automation.conn())["items"] if i["key"] == "advert_read")
    assert "unread" in row["target"] and "read today" in row["target"]


def test_doctor_reports_advert_reads(demo):
    from legwork import ops
    rows = ops.doctor_checks(network=False, cli_connections=False)
    assert any(r["check"] == "advert reads" and "unread" in r["msg"] for r in rows)

def test_read_all_now_ignores_the_daily_sweep_limit_until_the_backlog_is_empty(demo, monkeypatch):
    calls = _fake_trigger(monkeypatch)
    monkeypatch.setattr(dispatch, "kick_async", lambda: None)
    monkeypatch.setattr(advert_read, "run", lambda **k: {"ok": True})
    monkeypatch.setattr(advert_read, "needs_browser_list", lambda limit=None, prefs=None: [{"job_id": "x"}] * 80)
    p = _prefs(browser_sweeps_per_day=1)
    assert advert_read.queue_browser_reads(80, p) is True       # the day's one automatic sweep
    _finish_sweep()
    assert advert_read.queue_browser_reads(80, p) is False      # limit reached
    out = advert_read.read_all_now()
    assert out["browser_queued"] is True and advert_read.draining()   # the person asked: limit lifted
    left = [80]
    monkeypatch.setattr(advert_read, "needs_browser_list", lambda limit=None, prefs=None: [{"job_id": "x"}] * left[0])
    for _ in range(3):                                          # sweeps that make progress chain back to back
        left[0] -= 20
        tid = automation.conn().execute("SELECT max(task_id) FROM agent_tasks").fetchone()[0]
        dispatch.finish(tid, "ok", "read 20")
    assert len(calls) == 5
    monkeypatch.setattr(advert_read, "needs_browser_list", lambda limit=None, prefs=None: [])
    tid = automation.conn().execute("SELECT max(task_id) FROM agent_tasks").fetchone()[0]
    dispatch.finish(tid, "ok", "read 5")
    assert not advert_read.draining() and len(calls) == 5      # backlog empty -> drain mode ends


def test_today_card_offers_read_all_only_when_something_is_unread(monkeypatch):
    from legwork import studio
    assert "data-read-all" in studio._read_all_btn({"unread": 12}) and "(12)" in studio._read_all_btn({"unread": 12})
    assert studio._read_all_btn({"unread": 0}) == ""


def test_a_sweep_that_read_nothing_is_not_relaunched(demo, monkeypatch):
    # 17 Dec 2026: every sweep hit Indeed's verification wall, finished "ok", and was relaunched ~110 times.
    calls = _fake_trigger(monkeypatch)
    monkeypatch.setattr(dispatch, "kick_async", lambda: None)
    monkeypatch.setattr(advert_read, "needs_browser_list", lambda limit=None, prefs=None: [{"job_id": "x"}] * 30)
    advert_read._drain_file().write_text('{"day": "%s"}' % advert_read.dt.date.today().isoformat(), encoding="utf-8")
    assert advert_read.queue_browser_reads(30) is True
    tid = automation.conn().execute("SELECT task_id FROM agent_tasks WHERE action='sweep:browser_read'").fetchone()[0]
    dispatch.finish(tid, "ok", "stopped: Indeed verification check")
    assert len(calls) == 1 and not advert_read.draining()
    note = automation.conn().execute("SELECT note FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    assert "read nothing" in note


def test_draining_still_has_a_hard_daily_ceiling(demo, monkeypatch):
    calls = _fake_trigger(monkeypatch)
    advert_read._drain_file().write_text('{"day": "%s"}' % advert_read.dt.date.today().isoformat(), encoding="utf-8")
    p = _prefs(browser_sweeps_per_day=1)
    for _ in range(advert_read.DRAIN_SWEEP_CEILING):
        assert advert_read.queue_browser_reads(40, p) is True
        _finish_sweep()
    assert advert_read.queue_browser_reads(40, p) is False
    assert len(calls) == advert_read.DRAIN_SWEEP_CEILING


def test_no_ai_browser_sweep_while_the_companion_is_connected(demo, monkeypatch):
    from legwork import browser_bridge
    calls = _fake_trigger(monkeypatch)
    monkeypatch.setattr(browser_bridge, "status", lambda *a, **k: {"connected": True})
    assert advert_read.queue_browser_reads(40, _prefs()) is False and not calls
