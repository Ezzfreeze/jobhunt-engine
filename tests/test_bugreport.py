"""Bug reports: jobhunt-bug/1 shape, Markdown, GitHub issue-form URL, no network."""
import json
import re
import socket
import urllib.parse
from pathlib import Path

import pytest

from jobhunt import bugreport, cli, errlog

YML = Path(__file__).resolve().parents[1] / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*a, **k):
        raise AssertionError("bug reports must not touch the network")
    monkeypatch.setattr(socket, "create_connection", deny)
    monkeypatch.setattr(socket.socket, "connect", deny)


def _field_ids():
    return set(re.findall(r"^\s+id:\s*(\w+)", YML.read_text(encoding="utf-8"), re.M))


def test_shape_and_markdown(in_demo):
    eid = errlog.record("dispatch", "failed_task", "worker exited with code 1", where="dispatch:task#3")
    rep = bugreport.draft("Apply hand-off fails for Alex Morgan", expected="It prepares the form",
                          steps=["Press Apply", "Wait"], error_id=eid, component="dispatch")
    assert rep["schema"] == "jobhunt-bug/1" and re.fullmatch(r"BR-\d{8}-[0-9a-f]{4}", rep["id"])
    assert rep["errors"][0]["id"] == eid and len(rep["errors"]) <= 10
    assert "Alex" not in rep["summary"] and rep["redactions"]["name"] >= 1
    assert rep["leak_ok"] is True and rep["leaks"] == []
    for k in ("app_version", "install", "python", "os", "dashboard", "ai", "trust"):
        assert k in rep["env"]
    assert all(isinstance(v, (int, str)) for v in rep["prefs_shape"].values())
    assert "30000" not in json.dumps(rep["prefs_shape"])        # shape only, never values
    md = rep["markdown"]
    for h in ("### Summary", "### Steps to reproduce", "1. Press Apply", "### Expected", "### What happened",
              "### Environment", "| Legwork |", "### Error log", "```json", "Redacted before you saw this"):
        assert h in md
    blob = re.search(r"```json\n(.*?)\n```", md, re.S).group(1)
    assert json.loads(blob)["schema"] == "jobhunt-bug/1"


def test_issue_url_fields_match_template(in_demo):
    rep = bugreport.draft("Board empty", component="scoring")
    url, fits = bugreport.issue_url(rep)
    assert fits and url.startswith("https://github.com/Ezzfreeze/jobhunt-engine/issues/new?template=bug_report.yml")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    keys = set(q) - {"template"}
    assert keys <= _field_ids() | {"title"} and {"summary", "component", "version", "error_log"} <= keys
    assert json.loads(q["error_log"][0])["id"] == rep["id"]


def test_long_report_falls_back(in_demo):
    rep = bugreport.draft("x " * 3000, expected="y " * 900, component="chat")
    url, fits = bugreport.issue_url(rep)
    assert not fits and len(url) < bugreport.URL_CAP
    assert "clipboard" in urllib.parse.unquote(url) and rep["id"] in urllib.parse.unquote(url)


def test_repo_is_constant(in_demo):
    rep = bugreport.draft("t", title="see https://github.com/evil/repo/issues/new")
    rep["repo"] = "evil/repo"
    assert "/Ezzfreeze/jobhunt-engine/" in bugreport.issue_url(rep)[0]
    assert "evil/repo/issues" not in bugreport.issue_url(rep)[0].split("?")[0]


def test_recheck_catches_user_edit_and_extra_redactions(in_demo):
    rep = bugreport.draft("problem")
    bad = bugreport.recheck(rep, {"summary": "my email is a l e x . m o r g a n at work"})
    assert bad["leak_ok"] is False and bad["leaks"]
    fixed = bugreport.recheck(rep, {"summary": "my secret project Bluebird broke"}, ["Bluebird"])
    assert "Bluebird" not in fixed["markdown"] and fixed["leak_ok"]


def test_cli_bug_report_writes_same_text(in_demo, tmp_path, capsys):
    out = tmp_path / "r.md"
    assert cli.main(["bug-report", "Stats page is blank", "--out", str(out), "--component", "dashboard"]) == 0
    printed = capsys.readouterr().out
    text = out.read_text(encoding="utf-8")
    assert text.strip() in printed and "### Summary\nStats page is blank" in text
    assert "github.com/Ezzfreeze/jobhunt-engine/issues/new" in printed and "Nothing has been sent" in printed


def test_assistant_summary_can_be_unticked_and_ticked_back(in_demo):
    asum = {"text": "Probably the scorer", "suspected_cause": "a bad regex", "confidence": "low"}
    rep = bugreport.draft("Board empty", assistant_summary=asum)
    assert rep["include_assistant_summary"] and "Probably the scorer" in rep["markdown"]
    off = bugreport.recheck(rep, {"include_assistant_summary": False})
    assert off["assistant_summary"]["text"] == "Probably the scorer"         # kept on the draft
    assert "Probably the scorer" not in off["markdown"]
    assert "Probably the scorer" not in urllib.parse.unquote(bugreport.issue_url(off)[0])
    on = bugreport.recheck(off, {"include_assistant_summary": True})
    assert "Probably the scorer" in on["markdown"]
    assert "include_assistant_summary" not in json.loads(bugreport.error_json(on))


def test_recheck_does_not_double_count_redactions(in_demo):
    rep = bugreport.draft("Apply fails for Alex Morgan")
    n = rep["redactions"].get("name", 0)
    for _ in range(3):
        rep = bugreport.recheck(rep, {"summary": "Apply fails for Alex Morgan"})
    assert rep["redactions"].get("name", 0) == n


def test_tainted_chat_report_is_clipped_flagged_and_leaves_out_ai_prose(in_demo):
    from jobhunt import chat_store, chat_tools, tools
    c = chat_store.conn()
    cid = chat_store.new_conv(c, "fake")
    ctx = chat_tools.TurnCtx(conv_id=cid, turn_id=chat_store.start_turn(c, cid, "fake"), store=c)
    chat_tools.call("get_job", {"job_id": tools.list_board(1)[0]["job_id"]}, ctx)      # reads an advert
    out = chat_tools.call("draft_bug_report", {"summary": "Board broke", "actual": "z" * 2000, "component": "scoring",
                                               "suspected_cause": "salary floor is 30000 and towns are x, y"}, ctx)
    rep = chat_store.get_report(c, out["report_id"])
    assert rep["tainted"] and len(rep["actual"]) <= bugreport.TAINT_CLIP
    assert not rep["include_assistant_summary"] and "salary floor" not in rep["markdown"]
    assert "salary floor" not in urllib.parse.unquote(bugreport.issue_url(rep)[0])
    row = c.execute("SELECT tainted FROM proposals WHERE id=?", (out["proposal_id"],)).fetchone()
    assert row["tainted"] == 1
