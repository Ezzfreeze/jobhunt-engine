import json
import sqlite3
import urllib.request

from legwork import advert_read, cv_ai, demo, paths, score, tools


def test_demo_build_seeds_grounded_reads_and_leaves_unread_roles(home):
    demo.build(home)

    with sqlite3.connect(paths.db_path()) as conn:
        conn.row_factory = sqlite3.Row
        jobs = conn.execute("SELECT job_id, description FROM jobs").fetchall()
        reads = conn.execute("SELECT * FROM advert_reads").fetchall()
        job_ids = {row["job_id"] for row in jobs}
        reviews = {row["job_id"]: row for row in conn.execute("SELECT * FROM reviews")
                   if row["job_id"] in job_ids}
        adverts = {row["job_id"]: row for row in conn.execute("SELECT * FROM adverts")}

    assert len(reads) >= len(jobs) * 0.75
    assert 0 < len(jobs) - len(reads) <= 5
    assert len(reviews) >= len(reads)
    assert len({row["likelihood"] for row in reads}) > 1
    profile = advert_read.profile_text()
    profile_norm = cv_ai._norm_text(profile)
    profile_tokens = set(cv_ai._tokens(profile))
    profile_compact = cv_ai._compact(profile)
    for row in reads:
        haves = json.loads(reviews[row["job_id"]]["haves_json"])
        assert haves
        assert all(cv_ai.grounded(have, profile_norm, profile_tokens, 0.6, profile_compact)
                   for have in haves)
    assert all(row["method"] == "auto-read:demo" for row in reads)
    assert all(adverts[row["job_id"]]["status"] == "ok" for row in reads)
    assert all(adverts[row["job_id"]]["text"] == next(job["description"] for job in jobs
                                                       if job["job_id"] == row["job_id"])
               for row in reads)


def test_demo_read_scores_are_rescored_and_board_ranks_likelihood(home):
    demo.build(home)

    with sqlite3.connect(paths.db_path()) as conn:
        conn.row_factory = sqlite3.Row
        assert conn.execute("SELECT count(*) FROM advert_reads WHERE post_score IS NULL").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM reviews").fetchone()[0] > 0

    rows = tools.list_board(50)
    assert rows == score.sort_by_likelihood(rows)
    assert any(row["is_read"] for row in rows)
    assert any(not row["is_read"] for row in rows)


def test_demo_discover_page_shows_read_likelihood_and_strengths(home, dashboard_server):
    request = urllib.request.Request(dashboard_server + "/")
    with urllib.request.urlopen(request, timeout=10) as response:
        body = response.read().decode("utf-8")

    rows = tools.list_board(50)
    first = rows[0]
    detail = tools.get_job(first["job_id"])
    assert first["is_read"]
    assert detail["review"]["haves"]
    assert f'{first["likelihood"]}% likely' in body
    assert '"is_read":true' in body
    assert "No strengths listed" not in body
    assert f'"likelihood":{first["likelihood"]}' in body
