"""Two processes migrating the same database at once must not crash (CI flake on test_sources_budget)."""
import sqlite3
import threading

import pytest

from legwork import db


def test_add_column_twice_is_harmless(tmp_path):
    c = sqlite3.connect(str(tmp_path / "x.db"))
    c.execute("CREATE TABLE jobs (id INTEGER)")
    db.add_column(c, "jobs", "also_json", "TEXT")
    db.add_column(c, "jobs", "also_json", "TEXT")   # the loser of a race lands here
    assert "also_json" in {r[1] for r in c.execute("PRAGMA table_info(jobs)")}


def test_add_column_still_raises_real_errors(tmp_path):
    c = sqlite3.connect(str(tmp_path / "x.db"))
    with pytest.raises(sqlite3.OperationalError):
        db.add_column(c, "no_such_table", "x", "TEXT")


def test_ensure_columns_survives_a_concurrent_migration(tmp_path):
    """Connection A reads the old schema, B migrates, then A tries the same ALTER."""
    path = str(tmp_path / "jobs.db")
    a, b = sqlite3.connect(path), sqlite3.connect(path)
    a.execute("CREATE TABLE jobs (id INTEGER, status TEXT, excluded INTEGER, score INTEGER)")
    a.commit()

    real_execute = a.execute

    class StaleSchema:
        """Wraps A so its PRAGMA answer predates B's migration."""
        def execute(self, sql, *args):
            if sql.startswith("PRAGMA table_info"):
                rows = list(real_execute(sql, *args))
                db.ensure_columns(b)
                b.commit()
                return rows
            return real_execute(sql, *args)

    db.ensure_columns(StaleSchema())
    cols = {r[1] for r in a.execute("PRAGMA table_info(jobs)")}
    assert {"duplicate_of", "also_json"} <= cols


def test_parallel_first_opens_do_not_crash(tmp_path, monkeypatch):
    monkeypatch.setenv("LEGWORK_HOME", str(tmp_path))
    errors = []

    def open_db():
        try:
            db.init_db().close()
        except Exception as e:   # pragma: no cover - the failure we are guarding against
            errors.append(e)

    threads = [threading.Thread(target=open_db) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
