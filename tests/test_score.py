from jobhunt import score


def prefs():
    return score.load_prefs()  # the shipped fictional example (Bristol, floor 30k)


def job(**kw):
    base = {"title": "Process Analyst", "company": "Acme Ltd", "location": "Bristol",
            "remote": "hybrid", "url": "https://example.com/1", "description": "process mapping, power bi, sql"}
    base.update(kw)
    return base


def test_far_onsite_is_excluded():
    s = score.score_job(job(location="Glasgow", remote="onsite"), prefs())
    assert s["excluded"] and "commute" in s["exclude_reason"]
    assert s["score"] == 0


def test_far_hybrid_is_capped_below_bar():
    s = score.score_job(job(location="Glasgow", remote="hybrid"), prefs())
    assert not s["excluded"]
    assert s["score"] <= 44


def test_remote_anywhere_is_fine():
    s = score.score_job(job(location="Glasgow", remote="remote"), prefs())
    assert not s["excluded"] and s["score"] > 44


def test_low_likelihood_caps():
    p = prefs()
    long_shot = score.score_job(job(likelihood_override=30, likelihood_reason="needs a degree"), p)
    non_starter = score.score_job(job(likelihood_override=10, likelihood_reason="needs SC clearance"), p)
    assert long_shot["score"] <= 44
    assert non_starter["score"] <= 30


def test_advert_read_overrides_keywords():
    p = prefs()
    s = score.score_job(job(likelihood_override=77, likelihood_reason="read it"), p)
    assert s["likelihood"] == 77
    assert "read full advert" in s["reasons"][0]


def test_pay_judged_on_bottom_of_range():
    lo, hi = score.parse_salary("£20,000 - £40,000 a year")
    assert lo == 20000 and hi == 40000
    p = prefs()
    below = score.score_job(job(salary_min=20000, salary_max=40000, salary_text="£20,000 - £40,000"), p)
    above = score.score_job(job(salary_min=36000, salary_max=40000, salary_text="£36,000 - £40,000"), p)
    assert below["breakdown"]["money"] < above["breakdown"]["money"]


def test_employer_exclude():
    p = prefs()
    p["scoring"]["employer_exclude"] = ["acme"]
    s = score.score_job(job(), p)
    assert s["excluded"]


def test_job_id_stable():
    assert score.job_id(job()) == score.job_id(job())


def test_likelihood_ranking_uses_points_only_for_ties():
    rows = [
        {"likelihood": 62, "score": 99},
        {"likelihood": 80, "score": 40},
        {"likelihood": 80, "score": 70},
    ]
    assert score.sort_by_likelihood(rows) == [rows[2], rows[1], rows[0]]


def test_strong_reads_outrank_capped_estimates_and_weak_reads_sink():
    """Live data 14 Dec: every unread estimate capped at 65% tied at the top above real 60% reads."""
    rows = [
        {"likelihood": 65, "score": 80, "is_read": False},   # keyword guess, capped
        {"likelihood": 60, "score": 50, "is_read": True},    # real read, decent
        {"likelihood": 65, "score": 40, "is_read": False},
        {"likelihood": 25, "score": 90, "is_read": True},    # real read, weak
        {"likelihood": 70, "score": 30, "is_read": True},
    ]
    assert score.sort_by_likelihood(rows) == [rows[4], rows[1], rows[0], rows[2], rows[3]]

def test_title_exclude_matches_title_only():
    from jobhunt import score
    prefs = {"scoring": {"hard_exclude": [], "employer_exclude": [], "title_exclude": ["accountant", "fp&a"]}}
    assert score.check_exclude({"title": "Management Accountant", "description": ""}, prefs)[0] is True
    assert score.check_exclude({"title": "FP&A Analyst", "description": ""}, prefs)[0] is True
    # the same word in the advert text must not exclude a genuine role
    ok = score.check_exclude({"title": "Business Analyst", "description": "work closely with accountants"}, prefs)
    assert ok == (False, None)
    assert score.check_exclude({"title": "Business Analyst"}, {"scoring": {"hard_exclude": [], "employer_exclude": []}}) == (False, None)


def test_compact_pay_day_and_hourly_rates_are_not_thousands():
    """Live board 14 Dec showed '£0–1k' for day rates and hourly rates."""
    from legwork.jobs_page import compact_pay as c
    assert c({"salary_text": "£500 - £600 per day"}) == "£500–600/day"
    assert c({"salary_min": 450, "salary_max": 520}) == "£450–520/day"
    assert c({"salary_min": 36, "salary_max": 47}) == "£36–47/h"
    assert c({"salary_text": "£17.11 per hour"}) == "£17.11/h"
    assert c({"salary_min": 35000, "salary_max": 45000}) == "£35–45k"
    assert c({"salary_min": 38000}) == "£38k"


def test_review_office_days_triggers_commute_cap_on_thin_advert():
    """LinkedIn alerts often have empty descriptions; office days found during the review still cap at 25."""
    p = prefs()
    s = score.score_job(
        job(location="London (Hybrid)", remote="hybrid", description="",
            likelihood_override=86,
            likelihood_reason="Strong PMO match, but London hybrid requires two office days weekly."),
        p,
    )
    assert s["score"] <= 25
    assert any("London" in f for f in s["flags"])
