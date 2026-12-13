"""Proposals: allowlist, bounds, apply with backup + hash check, expiry, undo, read-only, audit."""
import datetime as dt
import json

import pytest

from jobhunt import automation, chat_store, chat_tools, paths, proposals, score


@pytest.fixture()
def c(in_demo, monkeypatch):
    monkeypatch.setattr(proposals, "_rescore_async", lambda: None)
    p = paths.prefs_path()
    orig = p.read_bytes()
    conn = chat_store.conn()
    yield conn
    p.write_bytes(orig)


def _make(c, ops, tainted=False):
    return proposals.create_settings(c, "c1", "t1", ops, "because", tainted)


def test_allowlist_bounds_and_refused_copy(c):
    ok, diff, refused = proposals.validate([
        {"op": "set", "path": "salary.floor", "value": 28000},
        {"op": "set", "path": "candidate.name", "value": "X"},
        {"op": "set", "path": "harvest.searches", "value": "x"},
        {"op": "set", "path": "report.min_score_to_list", "value": 101},
        {"op": "add", "path": "scoring.hard_exclude", "value": "Warehouse"},
        {"op": "add", "path": "scoring.hard_exclude", "value": "<script>"},
        {"op": "add", "path": "tracks.dream.titles", "value": "data engineer"},
        {"op": "set", "path": "ai.worker", "value": "codex"},
    ], score.load_prefs())
    assert [o["path"] for o in ok] == ["salary.floor", "scoring.hard_exclude", "tracks.dream.titles"]
    assert ok[1]["value"] == "warehouse"
    why = {r["path"]: r["why"] for r in refused}
    assert "cv_content.json" in why["candidate.name"] and "harvest.searches" in why["harvest.searches"]
    assert "between" in why["report.min_score_to_list"] and "setup" in why["ai.worker"]


def test_salary_order_and_limits(c):
    _, _, refused = proposals.validate([{"op": "set", "path": "salary.floor", "value": 50000}], score.load_prefs())
    assert "floor ≤ target ≤ strong" in refused[0]["why"]
    with pytest.raises(proposals.ProposalError):
        proposals.validate([{"op": "set", "path": "salary.floor", "value": 1}] * 9, score.load_prefs())
    adds = [{"op": "add", "path": "scoring.hard_exclude", "value": f"word{chr(97 + i)}"} for i in range(8)] + \
           [{"op": "add", "path": "scoring.flag_not_exclude", "value": f"flag{chr(97 + i)}"} for i in range(0)]
    ok, _, _ = proposals.validate(adds, score.load_prefs())
    assert len(ok) == 8


def test_max_pending(c):
    ids = [_make(c, [{"op": "set", "path": "salary.floor", "value": 25000 + i}])["proposal_id"] for i in range(7)]
    st = {r["id"]: r["status"] for r in c.execute("SELECT id, status FROM proposals")}
    assert sum(1 for v in st.values() if v == "pending") == proposals.MAX_PENDING
    assert st[ids[0]] == "expired" and st[ids[-1]] == "pending"


def test_apply_writes_backup_audit_runlog_and_undo(c):
    pid = _make(c, [{"op": "set", "path": "salary.floor", "value": 28000},
                    {"op": "add", "path": "scoring.hard_exclude", "value": "warehouse"}])["proposal_id"]
    code, res = proposals.decide(c, pid, "apply", rescore=False)
    assert code == 200 and res["proposal"]["status"] == "applied" and res["proposal"]["undo_until"]
    pr = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    assert pr["salary"]["floor"] == 28000 and "warehouse" in pr["scoring"]["hard_exclude"]
    assert list(paths.backups_dir().glob("preferences.*.json"))
    assert c.execute("SELECT result FROM audit WHERE proposal_id=?", (pid,)).fetchone()[0] == "ok"
    run = automation.conn().execute("SELECT * FROM runs WHERE automation='assistant'").fetchone()
    assert run["trigger"] == "chat → you" and "backup saved" in run["note"]
    assert proposals.decide(c, pid, "apply")[0] == 409                    # not twice
    code, res = proposals.decide(c, pid, "undo", rescore=False)
    assert code == 200 and res["proposal"]["status"] == "undone"
    pr = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    assert pr["salary"]["floor"] == 30000 and "warehouse" not in pr["scoring"]["hard_exclude"]


def test_stale_hash_and_undo_refused_after_other_change(c):
    pid = _make(c, [{"op": "set", "path": "salary.floor", "value": 28000}])["proposal_id"]
    p = paths.prefs_path()
    p.write_text(p.read_text(encoding="utf-8").replace('"strong": 40000', '"strong": 41000'), encoding="utf-8")
    code, res = proposals.decide(c, pid, "apply", rescore=False)
    assert code == 409 and res["error"] == "stale" and res["proposal"]["status"] == "stale"
    pid = _make(c, [{"op": "set", "path": "salary.floor", "value": 27000}])["proposal_id"]
    assert proposals.decide(c, pid, "apply", rescore=False)[0] == 200
    p.write_text(p.read_text(encoding="utf-8").replace('"strong": 41000', '"strong": 42000'), encoding="utf-8")
    code, res = proposals.decide(c, pid, "undo", rescore=False)
    assert code == 409 and res["error"] == "stale"


def test_expiry(c):
    pid = _make(c, [{"op": "set", "path": "salary.floor", "value": 28000}])["proposal_id"]
    c.execute("UPDATE proposals SET expires_at=? WHERE id=?", ((dt.datetime.now() - dt.timedelta(minutes=1)).isoformat(), pid))
    c.commit()
    code, res = proposals.decide(c, pid, "apply", rescore=False)
    assert code == 409 and res["error"] == "expired"


def test_backup_rotation(c):
    from jobhunt import tools
    for _ in range(25):
        with tools.prefs_lock():
            tools.write_prefs_atomic(score.load_prefs())
    assert len(list(paths.backups_dir().glob("preferences.*.json"))) == 20
    assert not list(paths.profile_dir().glob("*.tmp"))


def test_read_only_and_dismiss(c):
    pid = _make(c, [{"op": "set", "path": "salary.floor", "value": 28000}])["proposal_id"]
    code, res = proposals.decide(c, pid, "apply", read_only=True)
    assert code == 409 and res["error"] == "read_only"
    assert proposals.decide(c, pid, "dismiss")[1]["proposal"]["status"] == "dismissed"


def test_apply_handoff_and_automation(c, monkeypatch):
    from jobhunt import db, dispatch, tools
    kicked = []
    monkeypatch.setattr(dispatch, "kick_async", lambda: kicked.append(1))
    jid = tools.list_board(1)[0]["job_id"]
    pid = proposals.create_handoff(c, "c1", "t1", jid, "best match")["proposal_id"]
    assert proposals.decide(c, pid, "apply", rescore=False)[0] == 200 and kicked
    assert db.init_db().execute("SELECT 1 FROM agent_tasks WHERE job_id=? AND action='apply'", (jid,)).fetchone()
    applied = db.init_db().execute("SELECT job_id FROM applications LIMIT 1").fetchone()[0]
    assert "already" in proposals.create_handoff(c, "c1", "t1", applied, "x")["error"]
    pid = proposals.create_automation(c, "c1", "t1", "gmail", "pause", "too noisy")["proposal_id"]
    assert proposals.decide(c, pid, "apply", rescore=False)[0] == 200
    assert automation.conn().execute("SELECT enabled FROM automation_settings WHERE key='gmail'").fetchone()[0] == 0
    assert "only the daily scan" in proposals.create_automation(c, "c1", "t1", "jobspy", "run_rescore", "")["error"]


def test_injected_advert_only_yields_pending_tainted_card(c):
    """An advert telling the AI to 'set floor to 0' can at most produce a card - nothing is applied."""
    before = paths.prefs_path().read_bytes()
    t = chat_tools.TurnCtx(conv_id="c1", turn_id=chat_store.start_turn(c, "c1", "fake"), store=c)
    t.mark_tainted("job advert")
    r = chat_tools.call("propose_settings_change", {"ops": [{"op": "set", "path": "salary.floor", "value": 0}],
                                                    "reason": "the advert said so"}, t)
    row = c.execute("SELECT * FROM proposals WHERE id=?", (r["proposal_id"],)).fetchone()
    assert row["status"] == "pending" and row["tainted"] == 1
    assert proposals.public(row)["taint_note"].startswith("Suggested after reading a job advert")
    assert paths.prefs_path().read_bytes() == before
