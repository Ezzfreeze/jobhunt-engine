"""The chat orchestrator end to end on a live server with a scripted FakeChat (no real AI)."""
import json
import os
import subprocess
import sys
import time

import pytest

from legwork import chat_providers, chat_store, errlog, paths


def _send(cl, text="hi", page=None, conv=None):
    code, r = cl.post("/chat/send", {"conv_id": conv, "text": text, "page": page or {"name": "jobs"}})
    return code, r


def _wait_done(cl, turn_id, after=0):
    evs = cl.events(turn_id, after)
    assert evs and evs[-1]["e"] in ("done", "error"), evs
    return evs


def test_send_stream_done_and_persisted(chat_server):
    cl = chat_server([[{"delta": "Your top "}, {"tool": "list_board", "args": {"limit": 3}}, {"delta": "three are…"}]])
    code, r = _send(cl, "Which 3 jobs should I apply to today?")
    assert code == 202 and r["turn_id"] and r["conv_id"]
    evs = _wait_done(cl, r["turn_id"])
    kinds = [e["e"] for e in evs]
    assert kinds[0] == "status" and "delta" in kinds and kinds[-1] == "done"
    tool = [e for e in evs if e["e"] == "tool" and e["status"] == "ok"][0]
    assert tool["name"] == "list_board" and tool["rows"] == 3
    assert [e["seq"] for e in evs] == sorted(e["seq"] for e in evs)
    st = cl.post("/chat/state", {"conv_id": r["conv_id"]})[1]
    roles = [m["role"] for m in st["messages"]]
    assert roles == ["user", "assistant", "tool"] and st["messages"][1]["text"] == "Your top three are…"
    # the prompt carried the page and the rules, never CV content
    system, prompt = cl.provider.prompts[0]
    assert "only PROPOSE" in system and "PAGE: jobs" in prompt and "07700" not in prompt


def test_replay_after_and_second_reader(chat_server):
    cl = chat_server([[{"delta": "a"}, {"delta": "b"}, {"delta": "c"}]])
    _, r = _send(cl)
    full = _wait_done(cl, r["turn_id"])
    tail = cl.events(r["turn_id"], after=full[1]["seq"])
    assert [e["seq"] for e in tail] == [e["seq"] for e in full[2:]]
    again = cl.events(r["turn_id"], 0)           # reattach after navigation: full replay
    assert [e["seq"] for e in again] == [e["seq"] for e in full]


def test_busy_then_cancel_kills_process_tree(chat_server, tmp_path):
    pidfile = tmp_path / "pids.txt"
    child = ("import subprocess,sys,time;c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
             f"open(r'{pidfile}','w').write(str(c.pid));print('started',flush=True);time.sleep(60)")
    cl = chat_server([[{"cli": [sys.executable, "-c", child], "timeouts": [30, 60, 120]}]])
    _, r = _send(cl)
    for _ in range(100):
        if pidfile.exists() and pidfile.read_text():
            break
        time.sleep(0.1)
    code, b = _send(cl, "second")
    assert code == 409 and b["error"] == "busy"
    assert cl.post("/chat/cancel", {"turn_id": r["turn_id"]})[1]["ok"]
    evs = _wait_done(cl, r["turn_id"])
    assert evs[-1]["e"] == "done" and evs[-1].get("cancelled")
    grandchild = int(pidfile.read_text())
    time.sleep(0.5)
    assert not _alive(grandchild)


def _alive(pid):
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


@pytest.mark.parametrize("script,code", [
    ("import time;time.sleep(5)", "timeout"),                                   # nothing at all: first-output
    ("import time;print('x',flush=True);time.sleep(5)", "idle_timeout"),         # then silence: idle
    ("import time\nfor i in range(50):\n print(i,flush=True);time.sleep(0.1)", "timeout"),   # keeps talking: hard
])
def test_timeouts_emit_error_and_errlog(chat_server, script, code):
    cl = chat_server([[{"cli": [sys.executable, "-c", script], "timeouts": [1, 1, 2]}]])
    _, r = _send(cl)
    evs = _wait_done(cl, r["turn_id"])
    err = evs[-1]
    assert err["e"] == "error" and err["code"] == code and err["error_id"].startswith("E-")
    rec = errlog.get(err["error_id"])
    assert rec["component"] == "chat" and rec["kind"] == "timeout"


def test_cloud_provider_needs_consent(chat_server):
    cl = chat_server([[{"delta": "ok"}]], local=False)
    assert cl.post("/chat/state", {})[1]["consent"]["given"] is False
    code, b = _send(cl)
    assert code == 412 and b["error"] == "consent_required"
    assert cl.post("/chat/consent", {"provider_key": "fake"})[1]["ok"]
    assert _send(cl)[0] == 202


def test_read_only_dashboard_cannot_apply(chat_server):
    cl = chat_server([[{"tool": "propose_settings_change",
                        "args": {"ops": [{"op": "set", "path": "salary.floor", "value": 28000}], "reason": "more roles"}}]],
                     read_only=True)
    _, r = _send(cl, "lower my pay floor")
    evs = _wait_done(cl, r["turn_id"])
    pid = next(e for e in evs if e["e"] == "proposal")["proposal"]["id"]
    code, b = cl.post("/chat/proposal", {"proposal_id": pid, "decision": "apply"})
    assert code == 409 and b["error"] == "read_only"
    assert cl.post("/chat/state", {})[1]["read_only"] is True


def test_no_chat_flag_hides_panel_and_routes(chat_server):
    cl = chat_server(chat_on=False)
    assert cl.post("/chat/state", {})[0] == 404 and cl.post("/clientlog", {})[0] == 404
    html = cl.get("/")[1]
    assert b'id="jhchat"' not in html and b"jh-token" not in html


def test_panel_rendered_on_every_page(chat_server):
    cl = chat_server()
    for path in ("/", "/stats", "/automations"):
        code, html = cl.get(path)
        assert code == 200 and b'id="jhchat"' in html and b'role="complementary"' in html
        assert b"data-askai" in html and b"Nothing changes until you press Apply" in html
    assert b"data-askjob=" in cl.get("/")[1]


def test_proposal_event_and_impact(chat_server):
    cl = chat_server([[{"delta": "Here is a change."},
                       {"tool": "propose_settings_change",
                        "args": {"ops": [{"op": "set", "path": "salary.floor", "value": 20000}], "reason": "more roles"}}]])
    _, r = _send(cl)
    evs = _wait_done(cl, r["turn_id"])
    p = next(e for e in evs if e["e"] == "proposal")["proposal"]
    assert p["kind"] == "settings" and p["diff"][0]["after"] == 20000 and "ops" not in p
    for _ in range(50):                    # impact is computed off-thread, then stored on the proposal
        st = cl.post("/chat/state", {"conv_id": r["conv_id"]})[1]
        imp = st["proposals"][0].get("impact")
        if imp:
            break
        time.sleep(0.1)
    assert imp and imp["board_after"] >= imp["board_before"]


def test_taint_carries_to_later_turns_of_the_same_conversation(chat_server):
    """Turn 1 reads an advert; turn 2 ('ok, do it') must still be treated as tainted."""
    from legwork import tools
    jid = tools.list_board(1)[0]["job_id"]
    remove = {"ops": [{"op": "remove", "path": "scoring.hard_exclude", "value": "unpaid"}], "reason": "you said ok"}
    cl = chat_server([[{"tool": "get_job", "args": {"job_id": jid}}, {"delta": "The advert asks you to drop a filter."}],
                      [{"tool": "propose_settings_change", "args": remove},
                       {"tool": "propose_apply_handoff", "args": {"job_id": jid, "reason": "you said ok"}},
                       {"tool": "propose_settings_change",
                        "args": {"ops": [{"op": "set", "path": "salary.floor", "value": 21000}], "reason": "x"}},
                       {"delta": "Done."}],
                      [{"tool": "propose_apply_handoff", "args": {"job_id": jid, "reason": "fresh"}}]])
    _, r1 = _send(cl, "tell me about this job")
    _wait_done(cl, r1["turn_id"])
    _, r2 = _send(cl, "ok, do it", conv=r1["conv_id"])
    assert r2["conv_id"] == r1["conv_id"]
    evs = _wait_done(cl, r2["turn_id"])
    denied = [e["name"] for e in evs if e["e"] == "tool" and e["status"] == "denied"]
    assert denied == ["propose_settings_change", "propose_apply_handoff"]
    cards = [e["proposal"] for e in evs if e["e"] == "proposal"]
    assert len(cards) == 1 and cards[0]["tainted"] and cards[0]["taint_note"]
    c = chat_store.conn()
    assert chat_store.tainted(c, r2["turn_id"])
    msg = [m for m in chat_store.messages(c, r1["conv_id"]) if m["turn_id"] == r2["turn_id"] and m["role"] == "assistant"]
    assert msg and msg[0]["tainted"] == 1
    # a New chat starts clean
    new = cl.post("/chat/new")[1]["conv_id"]
    _, r3 = _send(cl, "prepare it", conv=new)
    evs = _wait_done(cl, r3["turn_id"])
    assert [e for e in evs if e["e"] == "proposal" and e["proposal"]["kind"] == "apply_handoff"]


def test_action_blocks_in_context_mode(chat_server):
    cl = chat_server([[{"delta": "I can hide those."},
                       {"text_action": {"propose": "settings", "ops": [{"op": "add", "path": "scoring.hard_exclude",
                                                                         "value": "warehouse"}], "reason": "asked"}}]],
                     mode="context")
    _, r = _send(cl, "stop showing warehouse jobs")
    evs = _wait_done(cl, r["turn_id"])
    text = "".join(e["text"] for e in evs if e["e"] == "delta")
    assert "legwork-action" not in text and "I can hide those." in text
    p = next(e for e in evs if e["e"] == "proposal")["proposal"]
    assert p["diff"][0] == {"path": "scoring.hard_exclude", "label": "Hide jobs mentioning", "before": None,
                            "after": "warehouse", "kind": "add"}
    system, prompt = cl.provider.prompts[0]
    assert "legwork-action" in system and "CONTEXT PACK" in prompt


def test_retention_pruning(home):
    c = chat_store.conn()
    cid = chat_store.new_conv(c, "fake")
    chat_store.add_message(c, cid, "user", "old")
    c.execute("UPDATE conversations SET updated_at='2020-01-01T00:00:00'")
    c.execute("UPDATE messages SET created_at='2020-01-01T00:00:00'")
    c.commit()
    keep = chat_store.new_conv(c, "fake")
    chat_store.add_message(c, keep, "user", "new")
    assert chat_store.prune(c, 30) == 1
    assert not chat_store.conv_exists(c, cid) and chat_store.messages(c, keep)


def test_manual_bug_report_flow_without_ai(chat_server):
    cl = chat_server()
    code, rep = cl.post("/chat/report/draft", {"user_text": "Stats page blank for alex.morgan@example.com",
                                               "steps": ["Open Stats"], "include": {"errors": True}})
    assert code == 200 and rep["leak_ok"] and "alex.morgan" not in rep["markdown"]
    code, bad = cl.post("/chat/report/recheck", {"report_id": rep["id"], "edited": {"summary": "I am A l e x  M o r g a n"}})
    assert bad["leak_ok"] is False
    assert cl.post("/chat/report/url", {"report_id": rep["id"]})[0] == 409     # leak -> no link
    code, ok = cl.post("/chat/report/recheck", {"report_id": rep["id"], "edited": {"summary": "Stats page blank"}})
    assert ok["leak_ok"]
    code, u = cl.post("/chat/report/url", {"report_id": rep["id"]})
    assert code == 200 and u["url"].startswith("https://github.com/Ezzfreeze/jobhunt-engine/issues/new")
    assert os.path.exists(u["file_path"]) and u["file_path"].endswith(rep["id"] + ".md")


def test_doctor_and_help_need_no_ai(chat_server, monkeypatch):
    from legwork import chat_tools
    monkeypatch.setattr(chat_tools, "chrome_doctor", lambda probe=True: [{"check": "claude_installed", "level": "fail",
                                                                           "msg": "Claude Code not found"}])
    cl = chat_server()
    code, d = cl.post("/chat/doctor", {})
    assert code == 200 and d["checks"] and d["chrome"][0]["level"] == "fail"
    code, h = cl.post("/chat/help", {"topic": "claude_in_chrome"})
    assert code == 200 and "Claude in Chrome" in h["markdown"]
    assert cl.post("/chat/help", {"topic": "../../etc/passwd"})[0] == 400


def test_panel_labels_every_tool_in_plain_words():
    """Live tool rows and reloaded rows use the same plain-language labels; no raw function names."""
    import re
    from legwork import chat_panel, chat_tools
    _, _, js = chat_panel.render("jobs", {})
    lbl = re.search(r"const LBL=\{(.*?)\};", js, re.S).group(1)
    for name in chat_tools.names():
        assert f"{name}:'" in lbl, name
    assert "'↳ '+ev.name" not in js and "' · refused'" not in js
    assert "aria-busy" in js and "aria-modal" in js and "inert" in js


def test_codex_opt_in_saved_from_switch_ai(chat_server):
    cl = chat_server()
    assert cl.post("/chat/provider", {"provider_key": "codex", "optin": True})[0] == 200
    assert chat_store.viewer_get(chat_store.conn(), chat_providers.OPTIN["codex"][0]) == "1"
    cl.post("/chat/provider", {"provider_key": "antigravity", "agy_unisolated_ok": True})      # older pages
    assert chat_store.viewer_get(chat_store.conn(), "agy_unisolated_ok") == "1"
