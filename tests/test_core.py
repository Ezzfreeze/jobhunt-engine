import json

from jobhunt import cli, db, paths, score, tools


def test_paths_follow_env(home):
    assert paths.home() == home
    assert paths.db_path() == home / "data" / "jobs.db"
    # no preferences yet -> the fictional example is used
    assert paths.prefs_file().name == "preferences.example.json"


def test_same_url_under_a_new_id_refreshes_the_existing_row(home):
    c = db.init_db()
    j = score.score_job({"title": "Data Analyst", "company": "Acme", "location": "Bristol",
                         "url": "https://example.com/same", "description": "sql"})
    assert db.upsert_job(c, j) is True
    c.execute("UPDATE jobs SET status='applied' WHERE job_id=?", (j["job_id"],))
    c.commit()
    other = dict(j, job_id="reed-123", description="sql power bi")   # an API ids the same advert differently
    assert db.upsert_job(c, other) is False                            # no UNIQUE(url) crash
    assert other["job_id"] == j["job_id"]                              # caller sees the stored id
    rows = c.execute("SELECT job_id, status, description FROM jobs").fetchall()
    assert len(rows) == 1 and rows[0]["status"] == "applied" and rows[0]["description"] == "sql power bi"


def test_db_roundtrip(home):
    c = db.init_db()
    j = score.score_job({"title": "Data Analyst", "company": "Acme", "location": "Bristol", "remote": "hybrid",
                         "url": "https://example.com/x", "description": "sql power bi"})
    assert db.upsert_job(c, j) is True
    assert db.upsert_job(c, j) is False  # second time = refresh, not new
    row = c.execute("SELECT * FROM jobs WHERE job_id=?", (j["job_id"],)).fetchone()
    assert row["title"] == "Data Analyst" and row["status"] == "new"
    app_id = db.log_application(c, dict(row), method="company site")
    assert c.execute("SELECT status FROM jobs WHERE job_id=?", (j["job_id"],)).fetchone()[0] == "applied"
    assert c.execute("SELECT stage FROM applications WHERE app_id=?", (app_id,)).fetchone()[0] == "applied"


def test_init_non_interactive(home):
    rc = cli.main(["init", "--yes", "--name", "Sam Example", "--town", "Leeds", "--nearby", "Bradford, Wakefield",
                   "--floor", "32000", "--main-family", "project", "--stopgap-family", "customer",
                   "--exclude", "Bad Corp"])
    assert rc == 0
    p = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    assert p["candidate"]["name"] == "Sam Example"
    assert p["location"]["commutable"] == ["leeds", "bradford", "wakefield"]
    assert p["salary"]["floor"] == 32000 and p["salary"]["target"] > 32000
    assert "project coordinator" in p["tracks"]["dream"]["titles"]
    assert p["scoring"]["employer_exclude"] == ["bad corp"]
    assert any(s[2] == "remote" for s in p["harvest"]["searches"])
    # refuses to overwrite without --force
    assert cli.main(["init", "--yes", "--name", "X"]) == 1
    assert cli.main(["init", "--yes", "--name", "X", "--force"]) == 0
    assert (paths.profile_dir() / "preferences.json.bak").exists()


def test_init_custom_titles_and_no_remote(home):
    cli.main(["init", "--yes", "--name", "A", "--town", "York", "--no-remote", "--main-family", "custom",
              "--main-titles", "barista, cafe manager"])
    p = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    assert p["tracks"]["dream"]["titles"] == ["barista", "cafe manager"]
    assert all(s[2] == "local" for s in p["harvest"]["searches"])


def test_cv_import_never_invents(home, tmp_path):
    cv = tmp_path / "cv.txt"
    cv.write_text("Jo Bloggs\njo@example.com\n\nWarehouse Supervisor - Acme Logistics  Jan 2020 - Present\n"
                  "- Led a shift of 12\n- Ran daily huddles\n\nSkills: Excel, SQL, health and safety\n", encoding="utf-8")
    from jobhunt import cvimport
    res = cvimport.import_cv(cv)
    content = json.loads(paths.cv_content_path().read_text(encoding="utf-8"))
    exp = content["variants"]["dream"]["experience"]
    assert exp[0][0] == "role" and "Warehouse Supervisor" in exp[0][1] and "Present" in exp[0][3]
    assert ["bullet", "Led a shift of 12"] in exp
    assert {"excel", "sql"} <= set(res["skills"])
    assert content["name"] == "Jo Bloggs"
    assert "TODO" in json.dumps(content)  # gaps left for the person, not filled in


def test_demo_builds(in_demo):
    board = tools.list_board(50)
    assert len(board) >= 10
    assert all(r["likelihood"] is not None and r["likelihood"] <= (92 if r["is_read"] else 65) for r in board)
    s = tools.get_insights()
    assert s["total"] >= 20 and s["insights"]


def test_cv_builds_docx_and_pdf(in_demo):
    jid = tools.list_board(1)[0]["job_id"]
    out = tools.draft_cv(jid)
    from pathlib import Path
    assert Path(out["docx"]).stat().st_size > 2000
    assert Path(out["pdf"]).read_bytes()[:4] == b"%PDF"
    gen = tools.draft_cv()
    assert Path(gen["pdf"]).exists()
