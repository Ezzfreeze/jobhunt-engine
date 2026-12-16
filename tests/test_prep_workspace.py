"""Interview prep workspace: hub + readiness, section review, practice scoring, day-of page, CLI parity."""
import json

import pytest

from legwork import ai_runner

from test_interview_prep import GOOD_DRAFT, _app, _get, _post, prep_home, server  # noqa: F401  (fixtures)


def _fake_ai():
    return ai_runner.FakeProvider(fn=lambda p: {"issues": []} if "REVIEW" in p[:200] else dict(GOOD_DRAFT))


def _pack(stage="interview", when=None):
    from legwork import interview_prep as ip
    app_id, job_id = _app(stage)
    key = ip.key_for(app_id=app_id)
    ip.build(key, provider=_fake_ai(), read_advert=False)
    if when:
        ip.set_inputs(key, {"when": when, "format": "Video (Teams)"})
    return app_id, key


def test_hub_lists_prep_stage_applications_with_readiness(prep_home):
    import datetime as dt
    from legwork import outcomes, prep_workspace as pw
    soon = (dt.datetime.now() + dt.timedelta(days=3)).replace(microsecond=0).isoformat()
    app_id, key = _pack("interview", when=soon)
    rows = pw.hub_rows()
    stages = {r["stage"] for r in rows}
    assert stages <= {"screening", "assessment", "interview"} and rows
    me = next(r for r in rows if r["app_id"] == app_id)
    assert me["countdown"] == "in 3 days" and me["pack"] == "ready"
    assert me["ready"]["pct"] < 100 and [i["key"] for i in me["ready"]["items"]] == ["sections", "stories", "practice", "ask"]
    assert rows[0]["app_id"] == app_id                       # the dated, upcoming one sorts first
    # an application that's only 'applied' never shows up
    c = outcomes.conn()
    applied = c.execute("SELECT app_id FROM applications WHERE stage='applied' LIMIT 1").fetchone()
    if applied:
        assert applied["app_id"] not in {r["app_id"] for r in rows}


def test_readiness_moves_with_review_practice_and_questions(prep_home):
    from legwork import interview_prep as ip, prep_workspace as pw
    _, key = _pack()
    p0 = pw.readiness(ip.load_pack(key))["pct"]
    for k in ip.SECTION_KEYS:
        if (ip.load_pack(key)["sections"] or {}).get(k):
            pw.review_section(key, k, True)
    pw.choose_ask(key, pw.ask_options(ip.load_pack(key))[:2])
    pw.practise(key, 0, "I mapped the inbound process end to end with every shift, which meant the site now runs on one SOP.")
    rd = pw.readiness(ip.load_pack(key))
    on = {i["key"]: i["done"] for i in rd["items"]}
    assert on["sections"] and on["practice"] and on["ask"] and rd["pct"] > p0
    pw.review_section(key, "why", False)
    assert pw.readiness(ip.load_pack(key))["items"][0]["done"] is False
    with pytest.raises(ValueError):
        pw.review_section(key, "nope", True)


def test_review_and_regenerate_keep_user_edits(prep_home):
    from legwork import interview_prep as ip, prep_workspace as pw
    _, key = _pack()
    ip.edit_section(key, "why", "My own words about why.")
    pw.review_section(key, "why", True)
    ip.build(key, provider=_fake_ai(), read_advert=False)              # whole-pack regenerate
    p = ip.load_pack(key)
    assert p["sections"]["why"]["text"] == "My own words about why." and "why" in p["reviewed"]
    ip.build(key, provider=_fake_ai(), sections=["why"], force=True, read_advert=False)   # asked for this one
    assert ip.load_pack(key)["sections"]["why"]["text"] != "My own words about why."


def test_practice_scores_are_stored_and_weak_answers_listed(prep_home):
    from legwork import interview_prep as ip, prep_workspace as pw
    _, key = _pack()
    ai = ai_runner.FakeProvider(fn=lambda p: {"score": 2, "structure": "No result.", "specifics": "Vague.",
                                              "length": "Too short.", "improvement": "Say what changed."})
    a1 = pw.practise(key, 1, "I did some stuff.", provider=ai, seconds=42)
    assert a1["score"] == 2 and a1["method"] == "ai" and a1["seconds"] == 42
    a2 = pw.practise(key, 0, "I mapped the inbound process end to end with every shift and published swimlane maps, "
                             "which meant the site cut mispicks by 20 percent and now runs on one SOP that I wrote.")
    assert a2["method"] == "rules" and 1 <= a2["score"] <= 5
    p = ip.load_pack(key)
    assert len(p["practice"]) == 2
    assert [w["qi"] for w in pw.weak_answers(p)] == [1]
    pr = pw.progress(p)
    assert pr["done"] == 2 and pr["weak"] == 1
    bad = ai_runner.FakeProvider(fn=lambda p: {"score": "lots"})          # junk AI reply -> rules, never a crash
    assert pw.practise(key, 2, "short", provider=bad)["method"] == "rules"
    with pytest.raises(ValueError):
        pw.practise(key, 99, "answer")
    with pytest.raises(ValueError):
        pw.practise(key, 0, "   ")


def test_practice_feedback_never_shows_banned_phrases(prep_home):
    from legwork import prep_workspace as pw
    _, key = _pack()
    ai = ai_runner.FakeProvider(fn=lambda p: {"score": 3, "structure": "Fine.", "specifics": "Good.",
                                              "length": "OK.", "improvement": "Say you were made redundant. Add a number."})
    a = pw.practise(key, 0, "I mapped the process and the site now runs on it.", provider=ai)
    assert "made redundant" not in a["improvement"].lower() and "Add a number" in a["improvement"]


def test_day_of_page_renders_and_has_no_banned_phrases(server):
    from legwork import interview_prep as ip, prep_workspace as pw
    app_id, key = _pack(when="2030-01-08T10:00")
    ip.edit_section(key, "calm", "You were made redundant but that's fine. You've done this work for real.")
    d = pw.day_of(ip.load_pack(key))
    flat = json.dumps(d).lower().replace(json.dumps(d["banned"]).lower(), "")
    assert "made redundant" not in flat and "done this work for real" in flat
    code, html = _get(server, f"/prep/{app_id}/day")
    body = html.decode("utf-8").lower()
    assert code == 200 and "made redundant" not in body and "your 60-second story" in body and "questions to ask them" in body


def test_hub_practice_and_prep_pages_render(server):
    app_id, key = _pack()
    for path, needle in ((f"/prep", b"Interview prep"), (f"/prep/{app_id}", b"Readiness"),
                         (f"/prep/{app_id}/practice?q=1", b"Get feedback"), (f"/prep/{app_id}", b'data-review-sec="why"')):
        code, html = _get(server, path)
        assert code == 200 and needle in html, path
    assert _get(server, "/prep/")[0] == 200


def test_workspace_actions_are_origin_checked(server, monkeypatch):
    _, key = _pack()
    ok_origin = f"http://127.0.0.1:{server}"
    from legwork import interview_prep as ip
    monkeypatch.setattr(ip, "pick_provider", lambda *args, **kwargs: ("rules", None))
    for body in ({"action": "review", "key": key, "section": "why", "on": True},
                 {"action": "ask", "key": key, "chosen": ["What does good look like?"]},
                 {"action": "practice", "key": key, "qi": 0, "answer": "I mapped it."}):
        assert _post(server, body, origin="http://evil.example")[0] == 403
        assert _post(server, body, header=False)[0] == 403
        code, out = _post(server, body, origin=ok_origin)
        assert code == 200 and out["ok"], body
    code, out = _post(server, {"action": "practice", "key": key, "qi": 0, "answer": "I mapped it."}, origin=ok_origin)
    assert set(out["attempt"]) >= {"score", "improvement"} and out["progress"]["done"] >= 1
    assert _post(server, {"action": "practice", "key": key, "qi": "x", "answer": "a"}, origin=ok_origin)[0] == 400


def test_mock_mode_still_refuses_changes(prep_home):
    """The chat's mock-mode guard is unchanged: a mock conversation can't propose changes, even for one question."""
    from legwork import interview_prep as ip, chat_tools
    _, key = _pack()
    cid = ip.start_mock_conv(key)
    res = chat_tools.call("propose_automation", {"automation": "daily_scan", "action": "pause", "reason": "x"},
                          chat_tools.TurnCtx(conv_id=cid, turn_id=None))
    assert "mock interview" in res.get("error", "")


def test_cli_prep_list_and_practice(prep_home, capsys):
    from legwork import cli, interview_prep as ip, prep_workspace as pw
    app_id, key = _pack()
    assert cli.main(["prep", "list"]) == 0
    out = capsys.readouterr().out
    assert f"#{app_id}" in out and "ready" in out
    answers = iter(["I mapped the inbound process end to end, which meant the site now runs on one SOP.", "q"])
    res = pw.cli_practice(key, provider=None, input_fn=lambda _: next(answers), out=lambda *a: None)
    assert res["answered"] == 1 and len(ip.load_pack(key)["practice"]) == 1
