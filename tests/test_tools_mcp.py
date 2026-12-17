import asyncio
import inspect

import pytest

from legwork import tools


def test_get_profile_hides_keys(in_demo):
    p = tools.get_profile()
    assert p["candidate"]["name"] == "Alex Morgan"
    assert "sources" not in p and "app_key" not in str(p)


def test_get_job_and_review(in_demo):
    jid = tools.list_board(3)[-1]["job_id"]
    j = tools.get_job(jid)
    assert j["description"] and j["reasons"]
    r = tools.record_review(jid, 12, "needs a licence I do not have", ["excel"], ["licence"])
    assert r["likelihood_label"] == "12% likely"
    assert tools.get_job(jid)["review"]["gaps"] == ["licence"]
    assert "error" in tools.record_review(jid, 150, "x")
    assert "error" in tools.get_job("nope")


def test_application_and_outcome(in_demo):
    jid = tools.list_board(1)[0]["job_id"]
    a = tools.log_application(job_id=jid, method="company site")
    assert a["stage"] == "applied"
    o = tools.log_outcome(a["app_id"], "interview", source="gmail", ref="msg-1")
    assert o["stage"] == "interview"
    assert "error" in tools.log_outcome(a["app_id"], "hired?")
    assert "error" in tools.log_application()
    assert jid not in {r["job_id"] for r in tools.list_board(100)}  # applied -> off the board


def test_closed_job_disappears_from_board_and_prepared_pipeline_has_note(in_demo):
    from legwork import app, db, jobs_page, score
    jid = tools.list_board(1)[0]["job_id"]
    prepared = tools.log_application(job_id=jid, stage="prepared")
    res = tools.mark_closed(jid, "This vacancy has now been closed", url="https://example.test/closed", source="person")
    assert res["ok"] and jid not in {r["job_id"] for r in tools.list_board(100)}
    assert jid not in {row["job_id"] for row in app.load_scored(db.init_db(), score.load_prefs())}
    c = db.init_db()
    row = c.execute("SELECT e.note FROM app_events e WHERE e.app_id=? AND e.kind='closed'", (prepared["app_id"],)).fetchone()
    page, _ = jobs_page.build([], score.load_prefs(), {}, [{"app_id": prepared["app_id"], "job_id": jid,
        "title": prepared["title"], "company": prepared["company"], "stage": "closed", "applied_at": "2025-01-01",
        "closed_note": row[0]}])
    assert "Closed" in page and "This vacancy has now been closed" in page


def test_no_submit_tool_exists():
    names = [n for n, f in inspect.getmembers(tools, inspect.isfunction) if f.__module__ == tools.__name__]
    assert not [n for n in names if "submit" in n or "send" in n]


def test_mcp_server_registers_tools(in_demo):
    pytest.importorskip("mcp")
    from legwork import mcp_server
    srv = mcp_server.build_server()
    listed = asyncio.run(srv.list_tools())
    names = {t.name for t in listed}
    assert {"list_board", "get_job", "record_review", "draft_cv", "log_application", "log_outcome",
            "get_insights", "get_profile", "search_jobs", "rescore_board"} <= names
    res = asyncio.run(srv.call_tool("list_board", {"limit": 2}))
    assert "job_id" in str(res)
