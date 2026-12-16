import datetime as dt
import html
import json
import sqlite3

from legwork import track_record


def _connection():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE applications (
        app_id INTEGER PRIMARY KEY, job_id TEXT, title TEXT, company TEXT, url TEXT,
        applied_at TEXT, method TEXT, stage TEXT, notes TEXT, updated_at TEXT)""")
    c.execute("""CREATE TABLE jobs (
        job_id TEXT PRIMARY KEY, source TEXT, title TEXT, company TEXT, location TEXT, workstyle TEXT,
        salary_min INTEGER, salary_max INTEGER, salary_text TEXT, url TEXT, description TEXT, track TEXT,
        score INTEGER, breakdown_json TEXT, reasons_json TEXT, flags_json TEXT)""")
    c.execute("""CREATE TABLE app_events (
        event_id INTEGER PRIMARY KEY, app_id INTEGER, at TEXT, kind TEXT, source TEXT, ref TEXT, note TEXT)""")
    c.execute("""CREATE TABLE reviews (
        job_id TEXT PRIMARY KEY, likelihood INTEGER, reason TEXT, haves_json TEXT, gaps_json TEXT, reviewed TEXT)""")
    c.execute("""CREATE TABLE advert_reads (
        job_id TEXT PRIMARY KEY, method TEXT, likelihood INTEGER, reason TEXT, essential_missing_json TEXT,
        red_flags_json TEXT, pre_score INTEGER, read_at TEXT)""")
    return c


def _add(c, app_id, *, company="DirectCo", stage="rejected", day="2025-01-01", event=None, read=50):
    jid = f"job-{app_id}"
    c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
        jid, "indeed-browser", "Operations Analyst", company, "Remote", "remote", 40000, 45000,
        "£40k-£45k", f"https://example.test/{app_id}", "Reporting and analysis", "dream", 70,
        json.dumps({"likelihood": read}), json.dumps([f"Likelihood {read}% (read full advert: human review)"]), "[]"))
    c.execute("INSERT INTO applications (app_id,job_id,title,company,url,applied_at,method,stage,updated_at) "
              "VALUES (?,?,?,?,?,?,?,?,?)", (app_id, jid, "Operations Analyst", company, f"https://example.test/{app_id}",
                                               day + "T09:00:00", "company site", stage, day + "T09:00:00"))
    if event:
        c.execute("INSERT INTO app_events VALUES (?,?,?,?,?,?,?)", (app_id, app_id, day, event, "synthetic", "ref", ""))
    if read is not None:
        c.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?)", (
            jid, read, "read full advert: synthetic", "[]", "[]", day))
    return jid


def test_agency_negative_factor_requires_enough_examples():
    rows = [
        {"label": 0, "employer_type": "agency", "read_likelihood": 50} for _ in range(14)
    ] + [
        {"label": 1, "employer_type": "direct", "read_likelihood": 50} for _ in range(10)
    ] + [
        {"label": 0, "employer_type": "direct", "read_likelihood": 50} for _ in range(4)
    ]
    learned = track_record.factors(rows)
    assert learned["source:agency"]["offset"] < 0
    small = track_record.factors(rows[:7] + [{"label": 1, "employer_type": "direct"}])
    assert small["source:agency"]["offset"] == 0
    assert small["source:agency"]["n"] == 7


def test_calibration_is_monotone_and_prior_stays_near_read_with_little_data():
    rows = [
        {"label": 1, "read_likelihood": 20},
        {"label": 0, "read_likelihood": 30},
        {"label": 1, "read_likelihood": 70},
    ]
    cal = track_record.calibrate(rows)
    values = [cal(p) for p in range(0, 101, 5)]
    assert values == sorted(values)
    assert abs(cal(20) - 20) < 15
    curve = track_record.calibration_curve(rows)
    assert curve["prior_strength"] == 8


def test_dataset_excludes_missing_outcome_open_and_obeys_21_day_window():
    c = _connection()
    today = dt.date(2025, 2, 1)
    _add(c, 1, stage="applied", day="2025-01-11")  # exactly 21 days, negative
    _add(c, 2, stage="applied", day="2025-01-12")  # 20 days, still open
    _add(c, 3, stage="interview", day="2025-01-31", event="interview")
    _add(c, 4, stage="rejected", day="2025-01-31")
    rows = track_record.dataset(c, today=today)
    assert [(r["app_id"], r["label"]) for r in rows] == [(1, 0), (3, 1), (4, 0)]
    summary = track_record.dataset_summary(c, today=today)
    assert summary["excluded_open"] == 1
    assert summary["no_reply_21d"] == 1
    assert summary["no_outcome_logged"] == 2


def test_dataset_excludes_pre_application_closure_from_calibration():
    c = _connection()
    _add(c, 1, stage="closed", day="2025-01-01")
    c.execute("INSERT INTO app_events VALUES (?,?,?,?,?,?,?)",
              (1, 1, "2025-01-02", "closed", "browser", "https://example.test/1", "This vacancy has now closed"))
    _add(c, 2, stage="rejected", day="2025-01-01")
    rows = track_record.dataset(c, today=dt.date(2025, 2, 1))
    assert [r["app_id"] for r in rows] == [2]
    assert track_record.dataset_summary(c, today=dt.date(2025, 2, 1))["declined"] == 1

    from legwork import outcomes
    c.execute("INSERT INTO app_events VALUES (?,?,?,?,?,?,?)",
              (2, 2, "2025-01-02", "rejected", "gmail", "ref", "not successful"))
    summary = outcomes.compute(c, today=dt.date(2025, 2, 1))
    assert summary["total"] == 1 and summary["counts"].get("declined") == 1


def test_dataset_requires_outcome_window_and_uses_application_snapshot():
    c = _connection()
    today = dt.date(2025, 3, 1)
    jid = _add(c, 1, stage="rejected", day="2025-01-01", read=62)
    track_record.ensure_tables(c)
    c.execute("UPDATE applications SET track_snapshot_json=? WHERE app_id=1", (json.dumps({
        "read_likelihood": 62, "pre_score": 55, "track": "main", "employer_type": "agency",
        "source_family": "agency", "board": "indeed", "salary_band": "40k_45k", "workstyle": "remote",
        "commute_verdict": None, "apply_method": "company_site", "gap_themes": ["degree"],
    }),))
    rows = track_record.dataset(c, today=today)
    assert len(rows) == 1 and rows[0]["read_likelihood"] == 62
    assert rows[0]["employer_type"] == "agency" and rows[0]["gap_themes"] == ["degree"]
    c.execute("UPDATE jobs SET company='Changed employer' WHERE job_id=?", (jid,))
    assert track_record.dataset(c, today=today)[0]["employer_type"] == "agency"


def test_unread_prediction_caps_display_and_estimate():
    model = {"n": 4, "confidence": "low", "calibration": track_record.calibration_curve([]), "factors": {}}
    pred = track_record.predict({"likelihood": 90, "is_read": False, "track": "main"}, model)
    assert pred["read"] == track_record.UNREAD_CAP
    assert pred["calibrated"] <= track_record.UNREAD_CAP
    assert pred["adjusted"] <= track_record.UNREAD_CAP
    assert "learning - 4 outcomes so far" in track_record.format_line(pred)


def test_track_record_page_escapes_user_content_and_includes_calibration_svg():
    model = {
        "n": 8, "positives": 2, "confidence": "low", "prior_strength": 8, "min_n": 8,
        "summary": {"total_applications": 9, "positives": 2, "declined": 3, "no_reply_21d": 3,
                    "notes": [{"text": '<script>alert("x")</script>', "href": "/#pipeline", "link_label": "Log outcomes"}]},
        "calibration": {"bins": [{"n": 2, "mean_predicted": 60, "actual_rate": 0, "label": "<img>"}]},
        "factors": {"source:agency": {"label": '<img src=x onerror=alert(1)>', "n": 8,
                                             "positives": 1, "rate": 0.125, "offset": -0.7, "active": True}},
    }
    from legwork import track_record_page
    body, _script = track_record_page.build(model, prefs={})
    assert "<svg" in body and "Calibration" in body and "Factors" in body
    assert "<script>alert" not in body and "&lt;script&gt;" in body
    assert "<img src=x" not in body and "&lt;img src=x" in body


def test_disabled_pref_omits_board_adjustment_and_old_display_works():
    prefs = {"scoring": {"track_record": False}}
    assert not track_record.enabled(prefs)
    from legwork import jobs_page
    scored = [{"job_id": "x", "title": "Analyst", "company": "Example", "url": "https://example.test",
               "score": 55, "track": "dream", "workstyle": "remote", "breakdown": {"likelihood": 62},
               "reasons": ["Likelihood 62%"], "excluded": False, "source": "indeed"}]
    old_prefs = {"report": {"min_score_to_list": 45}, "salary": {"floor": 30000},
                 "scoring": {"track_record": False}}
    body, _ = jobs_page.build(scored, old_prefs, {}, [], track_predictions=None)
    assert "Your track record" not in body
    prediction = track_record.predict(scored[0], {"n": 0, "confidence": "low", "calibration": track_record.calibration_curve([]), "factors": {}})
    body, _ = jobs_page.build(scored, old_prefs, {}, [], track_predictions={"x": prediction})
    assert "Your track record" not in body
    enabled_prefs = dict(old_prefs, scoring={"track_record": True})
    body, _ = jobs_page.build(scored, enabled_prefs, {}, [], track_predictions={"x": prediction})
    assert "Your track record" in body


def test_cache_signature_changes_with_features_and_pref_inputs():
    c = _connection()
    jid = _add(c, 1, stage="rejected")
    before = track_record._data_signature(c, prefs={"scoring": {}})
    c.execute("UPDATE jobs SET title='Changed title' WHERE job_id=?", (jid,))
    after = track_record._data_signature(c, prefs={"scoring": {}})
    assert before != after
    assert after != track_record._data_signature(c, prefs={"scoring": {"track_record": False}})
