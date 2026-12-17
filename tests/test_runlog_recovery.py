import datetime as dt
import types

import pytest

from legwork import automation, db, dispatch


@pytest.fixture
def demo(home):
    from legwork import demo as demo_mod

    demo_mod.build(home)
    c = db.init_db()
    row = c.execute("SELECT job_id FROM jobs ORDER BY score DESC LIMIT 1").fetchone()
    c.execute("DELETE FROM agent_tasks")
    c.commit()
    return types.SimpleNamespace(home=home, job=row["job_id"], c=c)


def _fake_claude(monkeypatch):
    calls = []
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "claude")
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/claude.exe")

    def runner(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return types.SimpleNamespace(returncode=0, stdout="Started background session 1a2b3c4d", stderr="")

    return calls, runner


def test_reap_stale_ai_task_older_than_configured_cap(demo, monkeypatch):
    now = dt.datetime(2026, 12, 17, 10, 0, 0)
    old = (now - dt.timedelta(minutes=46)).isoformat(timespec="seconds")
    tid = demo.c.execute(
        "INSERT INTO agent_tasks (job_id, action, status, result, created_at, updated_at) "
        "VALUES (NULL, 'sweep:browser_read', 'doing', 'with claude - claude attach deadbeef', ?, ?)",
        (old, old),
    ).lastrowid
    queued = db.enqueue_task(demo.c, None, "sweep:gmail")
    demo.c.commit()

    monkeypatch.setattr(dispatch, "STUCK_TASK_MINUTES", 45, raising=False)
    calls, runner = _fake_claude(monkeypatch)
    monkeypatch.setattr(dispatch, "conn", db.connect)
    result = dispatch.poll_once(now_dt=now, runner=runner)

    row = demo.c.execute("SELECT status, result FROM agent_tasks WHERE task_id=?", (tid,)).fetchone()
    log = demo.c.execute("SELECT status, note FROM runs WHERE automation='browser_read'").fetchone()
    assert result["state"] == "dispatched"
    assert demo.c.execute("SELECT status FROM agent_tasks WHERE task_id=?", (queued,)).fetchone()[0] == "doing"
    assert calls and calls[-1][0][calls[-1][0].index("-n") + 1] == "Legwork: gmail sweep"
    assert row["status"] == "failed"
    assert row["result"] == "Stuck task cleared: AI session ended without reporting back"
    assert tuple(log) == ("failed", "Stuck task cleared: AI session ended without reporting back")


def test_reap_stuck_task_detects_dead_worker_process(demo, monkeypatch):
    now = dt.datetime(2026, 12, 17, 10, 0, 0)
    tid = demo.c.execute(
        "INSERT INTO agent_tasks (job_id, action, status, result, created_at, updated_at) "
        "VALUES (NULL, 'sweep:reed', 'doing', 'with codex - pid 4242', ?, ?)",
        (now.isoformat(), now.isoformat()),
    ).lastrowid
    demo.c.commit()

    class DeadWorker:
        def poll(self):
            return 1

    monkeypatch.setitem(dispatch._popen, tid, DeadWorker())
    monkeypatch.setattr(dispatch, "conn", db.connect)
    dispatch.poll_once(now_dt=now, runner=lambda *args, **kwargs: types.SimpleNamespace(
        returncode=0, stdout="Started background session 1a2b3c4d", stderr=""))
    task = demo.c.execute("SELECT status, result FROM agent_tasks WHERE task_id=?", (tid,)).fetchone()
    assert task["status"] == "failed"
    assert "AI session ended without reporting back" in task["result"]
    assert tid not in dispatch._popen


def test_reap_does_not_clear_recent_task(demo, monkeypatch):
    now = dt.datetime(2026, 12, 17, 10, 0, 0)
    tid = demo.c.execute(
        "INSERT INTO agent_tasks (job_id, action, status, result, created_at, updated_at) "
        "VALUES (NULL, 'sweep:reed', 'doing', 'with claude - claude attach fresh123', ?, ?)",
        (now.isoformat(), now.isoformat()),
    ).lastrowid
    demo.c.commit()
    monkeypatch.setattr(dispatch, "STUCK_TASK_MINUTES", 45, raising=False)
    monkeypatch.setattr(dispatch, "conn", db.connect)
    dispatch.poll_once(now_dt=now, runner=lambda *args, **kwargs: types.SimpleNamespace(
        returncode=0, stdout="Started background session 1a2b3c4d", stderr=""))

    assert demo.c.execute("SELECT status FROM agent_tasks WHERE task_id=?", (tid,)).fetchone()[0] == "doing"


def test_backfill_recognizes_legacy_jobhunt_run_log(home, monkeypatch):
    from legwork import compat, outcomes, paths

    monkeypatch.setattr(compat, "LEGACY_RUN_PREFIX", "JobHunt")
    log_path = paths.run_log()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    db.init_db()
    outcomes.conn()
    c = db.connect()
    automation.ensure_tables(c)
    log_path.write_text(
        "[2026-12-16 07:30:00] JobHunt daily run start\n"
        "Scored 4 (1 new) · 2 above bar\n",
        encoding="utf-8",
    )
    c = automation.conn()
    automation.backfill(c)

    row = c.execute(
        "SELECT status, found, new, trigger FROM runs WHERE automation='daily_scan'"
    ).fetchone()
    assert tuple(row) == ("ok", 4, 1, "schedule")


def test_schedule_command_uses_venv_legwork_executable(monkeypatch, tmp_path):
    from legwork import ops

    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    python = scripts / "python.exe"
    legwork = scripts / "legwork.exe"
    legwork.write_text("", encoding="utf-8")
    monkeypatch.setattr(ops.sys, "executable", str(python))
    monkeypatch.setattr(ops.sys, "platform", "win32")
    monkeypatch.setattr(ops.shutil, "which", lambda name: "C:/other-python/Scripts/legwork.exe")
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(ops.subprocess, "run", run)
    assert ops.schedule(install=True) == 0

    create = next(args for args in calls if "/create" in args)
    task_command = create[create.index("/tr") + 1]
    assert str(legwork) in task_command


def test_automation_snapshot_keeps_run_log_newest_first(demo):
    old = "2099-12-15T09:00:00"
    new = "2099-12-17T09:00:00"
    automation.log_run(demo.c, "daily_scan", note="older", started=old)
    automation.log_run(demo.c, "daily_scan", note="newer", started=new)

    snap = automation.snapshot(demo.c, include_coverage=False)
    rows = [row for row in snap["runs"] if row["automation"] == "daily_scan"]
    assert rows[0]["note"] == "newer"
    assert rows[1]["note"] == "older"
