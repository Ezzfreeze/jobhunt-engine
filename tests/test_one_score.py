from legwork import score as scoremod
from legwork import jobs_page, score, tools


def _role(jid, likelihood, points, read, reason=None):
    reason = reason or ("Likelihood %s%% — have: sql; gaps: none obvious (read full advert: human)" % likelihood)
    return {
        "job_id": jid, "title": "Business Analyst %s" % jid, "company": "Example",
        "url": "https://example.test/%s" % jid, "location": "Remote", "workstyle": "remote",
        "track": "dream", "status": "new", "score": points, "likelihood": likelihood,
        "is_read": read, "reasons": [reason], "breakdown": {
            "fit": 35, "likelihood": likelihood, "money": 12, "location": 15, "speed": 3,
            "track_bonus": 1, "fresh": 0,
        }, "flags": [], "excluded": False,
    }


def test_read_unread_headline_and_estimate_cap():
    read = score.decorate_likelihood(_role("read", 78, 81, True), is_read=True)
    unread = score.decorate_likelihood(_role("unread", 90, 99, False, "keyword estimate"), is_read=False)
    assert read["likelihood_label"] == "78% likely"
    assert unread["likelihood"] == score.UNREAD_CAP == 65
    assert unread["likelihood_label"] == "est. 65%"


def test_ranking_factors_stay_available_as_explanation():
    role = _role("factor", 70, 75, True)
    assert score.ranking_factors(role) == {
        "fit": 35, "money": 12, "location": 15, "speed": 3, "track_bonus": 1, "fresh": 0,
    }


def test_jobs_page_has_likelihood_and_factors_without_points_headline():
    prefs = {"report": {"min_score_to_list": 0, "top_n": 10}, "salary": {"floor": 0},
             "scoring": {"track_record": False}, "location": {"commutable": []}}
    read = _role("read", 78, 81, True)
    unread = _role("unread", 60, 74, False, "keyword estimate")
    body, _ = jobs_page.build([read, unread], prefs, {}, [], reads={"read": "read", "unread": "pending"})
    assert "78% likely" in body
    assert "est. 60%" in body and "not read yet" in body
    assert "Ranking factors" in body
    assert "> pts<" not in body and " pts" not in body


def test_state_list_sorts_by_likelihood_and_respects_tie_break():
    from legwork import app
    jobs = [
        {"job_id": "a", "company": "A", "title": "Role A", "score": 91,
         "breakdown_json": '{"likelihood":60}', "reasons_json": "[]"},
        {"job_id": "b", "company": "B", "title": "Role B", "score": 77,
         "breakdown_json": '{"likelihood":80}', "reasons_json": "[]"},
        {"job_id": "c", "company": "C", "title": "Role C", "score": 88,
         "breakdown_json": '{"likelihood":80}', "reasons_json": "[]"},
    ]
    class Rows:
        def fetchall(self):
            return jobs
    class Conn:
        def execute(self, *args):
            return Rows()
    prefs = {"report": {"min_score_to_list": 0}}
    ordered = app.load_scored_light(Conn(), prefs)
    assert [job["job_id"] for job in ordered] == ["c", "b", "a"]


def test_unread_estimates_do_not_get_track_record_adjustment():
    unread = {"job_id": "u", "likelihood": 65, "is_read": False}
    assert score.decorate_jobs([unread], prefs={"scoring": {"track_record": True}},
                               conn=None)[0]["likelihood"] == 65


def test_jobs_page_orders_likelihood_then_points():
    high_like_low_points = _role("a", 80, 55, True)
    low_like_high_points = _role("b", 60, 95, True)
    tie_low_points = _role("c", 80, 60, True)
    prefs = {"report": {"min_score_to_list": 0, "top_n": 10}, "salary": {"floor": 0},
             "scoring": {"track_record": False}, "location": {"commutable": []}}
    body, _ = jobs_page.build([low_like_high_points, high_like_low_points, tie_low_points], prefs, {}, [])
    order = [part.split('data-job="', 1)[1].split('"', 1)[0]
             for part in body.split('class="cvslot"')[1:]]
    assert order[:3] == ["c", "a", "b"]


def test_mcp_and_cli_board_summaries_headline_likelihood(in_demo):
    rows = tools.list_board(50)
    assert rows
    assert all("likelihood_label" in row and "ranking_factors" in row for row in rows)
    # Banded ranking (read-strong, then unread estimates, then read-weak), not a plain sort on the number.
    assert rows == scoremod.sort_by_likelihood(rows)
