"""Cross-source duplicate folding (dupes.py). Fake home DB only."""
import json

import pytest


def add(c, jid, title, company, location, source="indeed", url=None, posted="2026-12-10", desc="", status="new", first="2026-12-10T08:00:00"):
    c.execute("INSERT INTO jobs (job_id, source, title, company, location, url, description, posted, score, excluded, first_seen, last_seen, status) "
              "VALUES (?,?,?,?,?,?,?,?,70,0,?,?,?)",
              (jid, source, title, company, location, url or f"https://{source}.example/{jid}", desc, posted, first, first, status))
    c.commit()


@pytest.fixture()
def conn(home):
    from legwork import advert_read
    return advert_read.conn()


def visible(c):
    return {r[0] for r in c.execute("SELECT job_id FROM jobs WHERE duplicate_of IS NULL")}


def test_same_role_three_sources_becomes_one_visible_with_three_sources(conn):
    from legwork import dupes
    add(conn, "a", "Section Supervisor (Hybrid)", "Fictional Rail Ltd", "Bristol, UK", "indeed")
    add(conn, "b", "Section Supervisor - 12 month FTC", "Fictional Rail Limited", "Bristol", "linkedin")
    add(conn, "c", "section supervisor", "Fictional Rail", "Bristol (hybrid)", "email-alert")
    rep = dupes.apply(conn)
    assert rep["hidden"] == 2 and len(visible(conn)) == 1
    canon = conn.execute("SELECT * FROM jobs WHERE duplicate_of IS NULL").fetchone()
    assert {a["source"] for a in json.loads(canon["also_json"])} == {"linkedin", "email-alert", "indeed"} - {canon["source"]}
    assert len(dupes.also_on(dict(canon), {})) == 2


def test_same_title_company_different_towns_stay_separate(conn):
    from legwork import dupes
    for i, town in enumerate(["Plymouth", "Exeter", "Truro", "Bristol", "Bath"]):
        add(conn, f"k{i}", "Team Leader", "Fictional Chicken", town)
    assert dupes.apply(conn)["hidden"] == 0 and len(visible(conn)) == 5


def test_agency_vs_employer_stay_separate(conn):
    from legwork import dupes
    add(conn, "a", "Data Analyst", "Fictional Council", "Bristol")
    add(conn, "b", "Data Analyst", "Example Recruit Ltd", "Bristol")
    assert dupes.apply(conn)["hidden"] == 0


def test_missing_location_needs_posted_within_14_days(conn):
    from legwork import dupes
    add(conn, "a", "Data Analyst", "Fictional Council", "Bristol", posted="2026-12-10")
    add(conn, "b", "Data Analyst", "Fictional Council", "", posted="2026-12-05")
    add(conn, "c", "Data Analyst", "Fictional Council", "", posted="2026-10-01")
    add(conn, "d", "Data Analyst", "Fictional Council", "", posted="")
    rep = dupes.apply(conn)
    assert rep["hidden"] == 1 and "b" not in visible(conn) and {"c", "d"} <= visible(conn)


def test_remote_is_its_own_location(conn):
    from legwork import dupes
    add(conn, "a", "Data Analyst", "Fictional Council", "Remote, UK")
    add(conn, "b", "Data Analyst", "Fictional Council", "Bristol")
    add(conn, "c", "Data Analyst (remote)", "Fictional Council", "Work from home")
    dupes.apply(conn)
    assert visible(conn) == {"a", "b"} or visible(conn) == {"b", "c"}


def test_read_and_status_carry_over_and_read_copy_wins(conn):
    from legwork import dupes
    add(conn, "a", "Records Officer", "Fictional Uni", "Leeds", "indeed", desc="long " * 50)
    add(conn, "b", "Records Officer", "Fictional Uni", "Leeds", "linkedin", status="shortlisted")
    conn.execute("INSERT INTO advert_reads (job_id, method, likelihood, read_at) VALUES ('b','ai','61','2026-12-11T00:00:00')")
    conn.commit()
    dupes.apply(conn)
    assert visible(conn) == {"b"}                      # the copy with a real read is canonical
    conn.execute("UPDATE jobs SET duplicate_of=NULL, also_json=NULL")
    conn.execute("DELETE FROM advert_reads"); conn.execute("UPDATE jobs SET status='new'")
    conn.execute("INSERT INTO advert_reads (job_id, method, likelihood, read_at) VALUES ('a','ai',55,'2026-12-11T00:00:00')")
    conn.execute("UPDATE jobs SET status='shortlisted' WHERE job_id='b'")
    conn.commit()
    dupes.apply(conn)
    assert visible(conn) == {"a"} and conn.execute("SELECT status FROM jobs WHERE job_id='a'").fetchone()[0] == "shortlisted"


def test_read_on_hidden_copy_is_copied_to_canonical(conn):
    from legwork import dupes
    add(conn, "a", "Records Officer", "Fictional Uni", "Leeds", "indeed")
    add(conn, "b", "Records Officer", "Fictional Uni", "Leeds", "linkedin")
    conn.execute("INSERT INTO applications (job_id, title, company, stage) VALUES ('a','Records Officer','Fictional Uni','applied')")
    conn.execute("INSERT INTO advert_reads (job_id, method, likelihood, read_at) VALUES ('b','ai',70,'2026-12-11T00:00:00')")
    conn.commit()
    dupes.apply(conn)
    assert visible(conn) == {"a"}                      # the applied copy stays canonical
    assert conn.execute("SELECT likelihood FROM advert_reads WHERE job_id='a'").fetchone()[0] == 70
    assert conn.execute("SELECT count(*) FROM applications WHERE job_id='a'").fetchone()[0] == 1


def test_two_copies_with_applications_are_left_alone(conn):
    from legwork import dupes
    add(conn, "a", "Records Officer", "Fictional Uni", "Leeds", "indeed")
    add(conn, "b", "Records Officer", "Fictional Uni", "Leeds", "linkedin")
    for j in "ab":
        conn.execute("INSERT INTO applications (job_id, title, company, stage) VALUES (?,?,?,?)", (j, "x", "y", "applied"))
    conn.commit()
    rep = dupes.apply(conn)
    assert rep["hidden"] == 0 and len(rep["blocked"]) == 1 and visible(conn) == {"a", "b"}


def test_adzuna_redirect_loses_to_direct_url(conn):
    from legwork import dupes
    add(conn, "z", "Records Officer", "Fictional Uni", "Leeds", "adzuna", url="https://www.adzuna.co.uk/land/ad/1",
        desc="much longer description " * 40, first="2026-12-01T00:00:00")
    add(conn, "d", "Records Officer", "Fictional Uni", "Leeds", "indeed", url="https://uk.indeed.com/viewjob?jk=1")
    dupes.apply(conn)
    assert visible(conn) == {"d"}


def test_dry_run_changes_nothing_and_rerun_is_idempotent(conn):
    from legwork import dupes
    add(conn, "a", "Records Officer", "Fictional Uni", "Leeds", "indeed")
    add(conn, "b", "Records Officer", "Fictional Uni", "Leeds", "linkedin")
    rep = dupes.apply(conn, dry_run=True)
    assert rep["hidden"] == 1 and visible(conn) == {"a", "b"}
    assert conn.execute("SELECT count(*) FROM jobs WHERE also_json IS NOT NULL").fetchone()[0] == 0
    dupes.apply(conn)
    snap = [tuple(r) for r in conn.execute("SELECT job_id, duplicate_of, also_json FROM jobs ORDER BY job_id")]
    assert dupes.apply(conn)["hidden"] == 0
    assert snap == [tuple(r) for r in conn.execute("SELECT job_id, duplicate_of, also_json FROM jobs ORDER BY job_id")]


def test_hidden_rows_leave_board_but_are_not_deleted(conn):
    from legwork import dupes, tools
    add(conn, "a", "Records Officer", "Fictional Uni", "Leeds", "indeed")
    add(conn, "b", "Records Officer", "Fictional Uni", "Leeds", "linkedin")
    dupes.apply(conn)
    assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 2
    assert len(tools.list_board(limit=50, min_score=0)) == 1


def test_cli_dedupe_dry_run(conn, capsys):
    from legwork import cli
    add(conn, "a", "Records Officer", "Fictional Uni", "Leeds", "indeed")
    add(conn, "b", "Records Officer", "Fictional Uni", "Leeds", "linkedin")
    conn.close()
    assert cli.main(["dedupe", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "1 duplicate group" in out


def test_old_database_is_migrated(home):
    from legwork import db
    c = db.init_db()
    c.execute("DROP INDEX IF EXISTS idx_jobs_board")
    c.execute("ALTER TABLE jobs DROP COLUMN duplicate_of"); c.execute("ALTER TABLE jobs DROP COLUMN also_json")
    c.commit(); c.close()
    c2 = db.init_db()
    cols = {r[1] for r in c2.execute("PRAGMA table_info(jobs)")}
    idxs = {r[1] for r in c2.execute("PRAGMA index_list(jobs)")}
    assert {"duplicate_of", "also_json"} <= cols
    assert "idx_jobs_board" in idxs
