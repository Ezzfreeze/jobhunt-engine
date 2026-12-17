"""Hand-off of dashboard tasks to the user's AI, instant CV drafts, and the run log."""
import datetime as dt
import time
import types

import pytest

from legwork import automation, db, dispatch, paths


@pytest.fixture()
def demo(home):
    from legwork import demo as demo_mod
    demo_mod.build(home)
    dispatch._fail.update(msg=None, at=None)
    c = db.init_db()
    job = c.execute("SELECT job_id FROM jobs ORDER BY score DESC LIMIT 1").fetchone()["job_id"]
    c.execute("DELETE FROM agent_tasks")
    c.commit()
    return types.SimpleNamespace(home=home, job=job, c=c)


def _fake_claude(monkeypatch, rc=0, out="Started background session 1a2b3c4d"):
    calls = []
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "claude")
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/claude.exe")

    def runner(cmd, **kw):
        calls.append((cmd, kw))
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr="")
    return calls, runner


def _runs(key):
    return [dict(r) for r in automation.conn().execute(
        "SELECT * FROM runs WHERE automation=? ORDER BY run_id", (key,))]


def test_apply_is_handed_to_claude_in_background(demo, monkeypatch):
    calls, runner = _fake_claude(monkeypatch)
    tid = db.enqueue_task(demo.c, demo.job, "apply")
    res = dispatch.kick(runner=runner)
    assert res["state"] == "dispatched" and res["ref"] == "1a2b3c4d"
    cmd, kw = calls[0]
    assert cmd[:5] == ["C:/bin/claude.exe", "--bg", "--chrome", "--permission-mode", "auto"]
    assert cmd[cmd.index("-n") + 1].startswith("Legwork: apply")
    prompt = cmd[-1]
    assert "never click a final Submit" in prompt and demo.job in prompt
    assert f"legwork dispatch finish {tid}" in prompt
    assert dispatch.cli_hint() in prompt
    assert kw["cwd"] == str(paths.home())
    t = demo.c.execute("SELECT status, result FROM agent_tasks WHERE task_id=?", (tid,)).fetchone()
    assert t["status"] == "doing" and "claude attach 1a2b3c4d" in t["result"]
    assert _runs("apply_prep")[-1]["note"].startswith("Handed to claude (1a2b3c4d)")


def test_one_task_at_a_time_then_finish_chains(demo, monkeypatch):
    calls, runner = _fake_claude(monkeypatch)
    t1 = db.enqueue_task(demo.c, demo.job, "apply")
    automation.trigger  # sweeps go through the same queue
    demo.c.execute("INSERT INTO agent_tasks (job_id, action, status, created_at, updated_at) "
                   "VALUES (NULL,'sweep:gmail','queued',?,?)", (dispatch.now(), dispatch.now()))
    demo.c.commit()
    assert dispatch.kick(runner=runner)["task_id"] == t1          # apply first
    assert dispatch.kick(runner=runner)["state"] == "busy"        # sweep waits
    dispatch.finish(t1, "ok", "prepared at review page", chain=False)
    assert demo.c.execute("SELECT status FROM agent_tasks WHERE task_id=?", (t1,)).fetchone()[0] == "done"
    assert _runs("apply_prep")[-1]["note"] == f"Finished task #{t1}: prepared at review page"
    res = dispatch.kick(runner=runner)
    assert res["state"] == "dispatched" and calls[-1][0][calls[-1][0].index("-n") + 1] == "Legwork: gmail sweep"


def test_waiting_cap_blocks_fourth_apply_but_allows_sweep(demo, monkeypatch):
    calls, runner = _fake_claude(monkeypatch)
    cutoff = dispatch.now()
    for i in range(3):
        demo.c.execute("INSERT INTO applications (job_id,title,company,applied_at,method,stage,updated_at) "
                       "VALUES (?,?,?,?,?,'prepared',?)", (f"old-{i}", "Role", "Company", cutoff, "claude", cutoff))
    fourth = db.enqueue_task(demo.c, demo.job, "apply")
    blocked = dispatch.kick(runner=runner)
    assert blocked["state"] == "waiting_for_you" and "3 filled forms" in blocked["message"]
    assert demo.c.execute("SELECT status FROM agent_tasks WHERE task_id=?", (fourth,)).fetchone()[0] == "queued"
    demo.c.execute("INSERT INTO agent_tasks (job_id, action, status, created_at, updated_at) "
                   "VALUES (NULL,'sweep:gmail','queued',?,?)", (cutoff, cutoff))
    demo.c.commit()
    result = dispatch.kick(runner=runner)
    assert result["state"] == "dispatched"
    assert calls[-1][0][calls[-1][0].index("-n") + 1] == "Legwork: gmail sweep"


def test_old_prepared_does_not_block_waiting_cap(demo, monkeypatch):
    calls, runner = _fake_claude(monkeypatch)
    old = (dt.datetime.now() - dt.timedelta(hours=25)).isoformat(timespec="seconds")
    for i in range(3):
        demo.c.execute("INSERT INTO applications (job_id,title,company,applied_at,method,stage,updated_at) "
                       "VALUES (?,?,?,?,?,'prepared',?)", (f"old-{i}", "Role", "Company", old, "claude", old))
    db.enqueue_task(demo.c, demo.job, "apply")
    assert dispatch.kick(runner=runner)["state"] == "dispatched"


def test_failure_backs_off_and_logs_once(demo, monkeypatch):
    calls, runner = _fake_claude(monkeypatch, rc=1, out="Workspace not trusted. Run `claude` once and accept.")
    db.enqueue_task(demo.c, demo.job, "apply")
    r1 = dispatch.kick(runner=runner)
    assert r1["state"] == "failed" and "trust" in r1["error"] and str(paths.home()) in r1["error"]
    assert dispatch.kick(runner=runner)["state"] == "backoff"      # no retry storm
    dispatch._fail["at"] = dt.datetime.now() - dt.timedelta(minutes=dispatch.BACKOFF_MINUTES + 1)
    dispatch.kick(runner=runner)                                   # same failure again after backoff
    assert len([r for r in _runs("apply_prep") if r["status"] == "failed"]) == 1
    assert demo.c.execute("SELECT status FROM agent_tasks WHERE action='apply'").fetchone()[0] == "queued"


def test_no_ai_found_leaves_task_queued(demo, monkeypatch):
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: None)
    db.enqueue_task(demo.c, demo.job, "apply")
    res = dispatch.kick()
    assert res["state"] == "failed" and "No AI tool" in res["error"]


def test_cmd_wrapper_is_sanitised():
    cmd = dispatch.command_for("claude", "C:/npm/claude.cmd", "Legwork: x", 'say "hi" <a> | b & c ^ 50%')
    assert not any(ch in cmd[-1] for ch in '"<>|&^%')
    real = dispatch.command_for("claude", "C:/bin/claude.exe", "n", 'keep "quotes"')
    assert real[-1] == 'keep "quotes"'


def test_non_browser_worker_prepares_materials_only(demo, monkeypatch):
    t = db.enqueue_task(demo.c, demo.job, "apply")
    task = demo.c.execute("SELECT * FROM agent_tasks WHERE task_id=?", (t,)).fetchone()
    p = dispatch.prompt_for(demo.c, task, "codex")
    assert "materials only" in p and "Open the listing in Chrome" not in p
    assert "never click a final Submit" in p


def test_private_notes_are_in_the_prompt(demo):
    (paths.profile_dir() / "notes.md").write_text("Never apply to Acme.", encoding="utf-8")
    t = db.enqueue_task(demo.c, demo.job, "apply")
    task = demo.c.execute("SELECT * FROM agent_tasks WHERE task_id=?", (t,)).fetchone()
    assert str(paths.profile_dir() / "notes.md") in dispatch.prompt_for(demo.c, task, "claude")
    from legwork import tools
    assert tools.get_profile()["notes"] == "Never apply to Acme."


def test_closed_vacancy_updates_records_and_is_idempotent(demo):
    from legwork import apply_queue, outcomes, tools

    app_id = tools.log_application(demo.job, stage="prepared")["app_id"]
    apply_queue.queue(demo.job)
    applied_id = db.log_application(demo.c, dict(demo.c.execute("SELECT * FROM jobs WHERE job_id=?", (demo.job,)).fetchone()),
                                    method="company site")
    task_id = db.enqueue_task(demo.c, demo.job, "apply")
    evidence = "This vacancy has now been closed"
    url = "https://example.test/jobs/current"
    first = tools.mark_closed(demo.job, evidence, url=url, source="browser")
    assert first["ok"] and first["changed"]
    assert demo.c.execute("SELECT status FROM jobs WHERE job_id=?", (demo.job,)).fetchone()[0] == "closed"
    advert = demo.c.execute("SELECT status, note, fetched_at FROM adverts WHERE job_id=?", (demo.job,)).fetchone()
    assert advert["status"] == "closed" and advert["note"] == evidence and advert["fetched_at"]
    assert apply_queue.states(demo.c).get(demo.job) is None
    task = demo.c.execute("SELECT status, result FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
    assert task["status"] == "cancelled" and task["result"] == f"closed: {evidence}"
    app = demo.c.execute("SELECT stage FROM applications WHERE app_id=?", (app_id,)).fetchone()
    assert app["stage"] == "closed"
    event = demo.c.execute("SELECT kind, source, ref, note FROM app_events WHERE app_id=?", (app_id,)).fetchone()
    assert tuple(event) == ("closed", "browser", url, evidence)
    assert outcomes.outcome({"stage": "closed", "applied_at": "2025-01-01"}, [dict(event)], dt.date(2025, 1, 2)) == "closed"
    note_event = demo.c.execute("SELECT kind, source, ref, note FROM app_events WHERE app_id=? AND kind='note'",
                                (applied_id,)).fetchone()
    assert tuple(note_event) == ("note", "browser", url, "advert closed")
    assert demo.c.execute("SELECT stage FROM applications WHERE app_id=?", (applied_id,)).fetchone()[0] == "applied"
    assert demo.c.execute("SELECT count(*) FROM runs WHERE automation='advert_closed'").fetchone()[0] == 1

    second = tools.mark_closed(demo.job, evidence, url=url, source="browser")
    assert second["ok"] and not second["changed"]
    assert demo.c.execute("SELECT count(*) FROM app_events WHERE app_id=? AND kind='closed'", (app_id,)).fetchone()[0] == 1
    assert demo.c.execute("SELECT count(*) FROM app_events WHERE app_id=? AND kind='note'", (applied_id,)).fetchone()[0] == 1
    assert demo.c.execute("SELECT count(*) FROM runs WHERE automation='advert_closed'").fetchone()[0] == 1


def test_apply_prompt_teaches_closed_not_skip(demo):
    task_id = db.enqueue_task(demo.c, demo.job, "apply")
    task = demo.c.execute("SELECT * FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
    prompt = dispatch.prompt_for(demo.c, task, "claude")
    assert f"legwork closed {demo.job} --evidence" in prompt
    assert "Never use `legwork skip`" in prompt and "legwork dispatch finish" in prompt


def test_sweep_prompts_teach_closed_not_skip():
    for sweep in ("browser_read", "reed", "indeed", "linkedin", "alerts"):
        prompt = dispatch.SWEEP_PROMPTS[sweep]
        assert "legwork closed <job_id> --evidence" in prompt
        assert "Never use `legwork skip`" in prompt


def test_late_apply_finish_does_not_overwrite_cancelled_closed_task(demo):
    task_id = db.enqueue_task(demo.c, demo.job, "apply")
    demo.c.execute("UPDATE agent_tasks SET status='cancelled', result='closed: vacancy filled' WHERE task_id=?", (task_id,))
    demo.c.commit()
    res = dispatch.finish(task_id, "ok", "closed: vacancy filled", chain=False)
    task = demo.c.execute("SELECT status, result FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
    assert res["ok"] and tuple(task) == ("cancelled", "closed: vacancy filled")


def test_background_worker_closes_task_on_exit(demo, monkeypatch):
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "codex")
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/codex.exe")
    monkeypatch.setattr(dispatch, "kick_async", lambda: None)

    class P:
        pid = 4242

        def wait(self):
            return 0
    seen = {}

    def popen(cmd, **kw):
        seen["cmd"] = cmd
        return P()
    monkeypatch.setattr(dispatch.subprocess, "Popen", popen)
    t = db.enqueue_task(demo.c, demo.job, "apply")
    res = dispatch.kick()
    assert res["state"] == "dispatched" and seen["cmd"][:2] == ["C:/bin/codex.exe", "exec"]
    for _ in range(200):   # the closer thread can be slow on a loaded machine
        if demo.c.execute("SELECT status FROM agent_tasks WHERE task_id=?", (t,)).fetchone()[0] != "doing":
            break
        time.sleep(0.05)
    row = demo.c.execute("SELECT status, result FROM agent_tasks WHERE task_id=?", (t,)).fetchone()
    assert row["status"] == "done" and "without reporting" in row["result"]
    assert (paths.data_dir() / "worker_logs" / f"task_{t}_codex.log").exists()


def test_claude_sweep_run_button_hands_off(demo, monkeypatch):
    kicked = []
    monkeypatch.setattr(dispatch, "kick_async", lambda: kicked.append(1))
    assert automation.trigger("gmail")["state"] == "queued"
    assert kicked and demo.c.execute("SELECT count(*) FROM agent_tasks WHERE action='sweep:gmail' "
                                     "AND status='queued'").fetchone()[0] == 1


def test_instant_cv_draft_builds_and_logs(demo):
    from legwork import app
    tid = db.enqueue_task(demo.c, demo.job, "draft_cv")
    app.build_cv_now(tid, demo.job)
    row = demo.c.execute("SELECT status, result FROM agent_tasks WHERE task_id=?", (tid,)).fetchone()
    assert row["status"] == "done" and row["result"].endswith(".pdf")
    j = dict(demo.c.execute("SELECT * FROM jobs WHERE job_id=?", (demo.job,)).fetchone())
    assert __import__("os").path.exists(app.cv_pdf(j))
    assert _runs("cv_draft")[-1]["status"] == "ok"


def test_server_restart_recovers_queued_and_doing_local_drafts(demo, monkeypatch):
    from legwork import app, cover_page

    queued_cv = db.enqueue_task(demo.c, demo.job, "draft_cv")
    doing_cover = db.enqueue_task(demo.c, demo.job, "cover_letter")
    db.set_task(demo.c, doing_cover, "doing")
    apply_task = db.enqueue_task(demo.c, demo.job, "apply")
    started = []

    class FakeThread:
        def __init__(self, *, target, args=(), kwargs=None, daemon=None):
            self.target, self.args = target, args
            started.append((target, args))
        def start(self):
            pass

    monkeypatch.setattr(app.threading, "Thread", FakeThread)
    monkeypatch.setattr(app, "build_cv_now", lambda *args: None)
    monkeypatch.setattr(cover_page, "_write", lambda *args: None)
    assert app.recover_local_tasks() == 2
    assert {args[0] for _target, args in started} == {queued_cv, doing_cover}
    assert demo.c.execute("SELECT status FROM agent_tasks WHERE task_id=?", (apply_task,)).fetchone()[0] == "queued"

    assert {target for target, _args in started} == {app.build_cv_now, cover_page._write}


def test_action_automations_are_never_stale(demo):
    c = automation.conn()
    old = (dt.datetime.now() - dt.timedelta(days=30)).replace(microsecond=0).isoformat()
    automation.log_run(c, "cv_draft", 1, 1, "old draft", "ok", "dashboard", old, old)
    items = {i["key"]: i for i in automation.snapshot(c)["items"]}
    assert items["cv_draft"]["health"] == "healthy"
    assert items["apply_prep"]["health"] == "never"


def test_apply_log_prepared_is_not_counted_as_sent(demo, monkeypatch):
    from legwork import tools
    moved = []
    monkeypatch.setattr(dispatch, "on_application_moved", lambda app_id: moved.append(app_id))
    res = tools.log_application(demo.job, stage="prepared")
    assert res["stage"] == "prepared"
    assert not moved
    ev = demo.c.execute("SELECT count(*) FROM app_events WHERE app_id=?", (res["app_id"],)).fetchone()[0]
    assert ev == 0


def test_application_outcome_resumes_dispatch(demo, monkeypatch):
    from legwork import tools
    res = tools.log_application(demo.job, stage="prepared")
    kicked = []
    monkeypatch.setattr(dispatch, "kick_async", lambda: kicked.append(True))
    # a reply on a prepared application first marks it applied (a reply proves it was sent)
    assert tools._log_outcome(res["app_id"], "ack", source="dashboard", auto_prep=False)["stage"] in ("ack", "applied")
    assert kicked and all(kicked)


# ------------------------------------------------------------------ one-time trust + session launcher
import json as _json


def _claude_cfg(tmp_path, monkeypatch, projects):
    cfg = tmp_path / "claude.json"
    cfg.write_text(_json.dumps({"projects": projects}), encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_PATH", str(cfg))
    return cfg


def test_trust_state_reads_claude_record(demo, tmp_path, monkeypatch):
    from legwork import ai_session
    h = str(paths.home()).replace("\\", "/")
    _claude_cfg(tmp_path, monkeypatch, {h: {"hasTrustDialogAccepted": False}})
    assert ai_session.trust_state("claude") is False
    _claude_cfg(tmp_path, monkeypatch, {h.upper(): {"hasTrustDialogAccepted": True}})
    assert ai_session.trust_state("claude") is True
    _claude_cfg(tmp_path, monkeypatch, {"C:/elsewhere": {"hasTrustDialogAccepted": True}})
    assert ai_session.trust_state("claude") is False          # never opened there
    assert ai_session.trust_state("codex") is None


def test_launcher_builds_visible_terminal_per_os(tmp_path):
    from legwork import ai_session
    home = tmp_path / "h"
    w = ai_session.launch_command("claude", "C:/bin/claude.exe", home, platform="win32")
    # /c: the window closes itself when the person exits Claude
    assert w["new_console"] and w["argv"][:2] == ["cmd.exe", "/c"] and w["argv"][-1] == "C:/bin/claude.exe"
    t = ai_session.launch_command("claude", "C:/bin/claude.exe", home, platform="win32", needs_trust=True)
    shown = " ".join(t["argv"])
    assert "trust this folder" in shown and "CLOSE this window" in shown
    for ln in ai_session.intro_lines("claude", True) + ai_session.intro_lines("claude", False):
        assert not any(ch in ln for ch in "&|<>^%()")   # nothing cmd.exe would misread
    assert w["cwd"] == str(home)
    m = ai_session.launch_command("claude", "/usr/local/bin/claude", home, platform="darwin")
    assert m["argv"][0] == "osascript" and "Terminal" in m["argv"][2] and str(home) in m["argv"][2]
    lx = ai_session.launch_command("claude", "/usr/bin/claude", home, platform="linux",
                                   which=lambda n: "/usr/bin/gnome-terminal" if n == "gnome-terminal" else None)
    assert lx["argv"][:3] == ["gnome-terminal", "--working-directory", str(home)] and lx["argv"][-3:-1] == ["sh", "-c"]
    assert ai_session.launch_command("claude", "/usr/bin/claude", home, platform="linux", which=lambda n: None) is None
    for spec in (w, m, lx):   # never skips trust or permissions
        assert not any("dangerously" in x or "skip-permissions" in x or "bypass" in x for x in spec["argv"])


def test_open_session_launches_without_real_window(demo, monkeypatch):
    from legwork import ai_session
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "claude")
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/claude.exe")
    # CI runners have no terminal app; pretend one exists so the launch path is exercised everywhere.
    monkeypatch.setattr(ai_session, "launch_command",
                        lambda key, exe, home, **kw: {"argv": ["term", exe], "cwd": str(home), "new_console": False})
    seen = {}
    res = ai_session.open_session(popen=lambda argv, **kw: seen.update(argv=argv, kw=kw))
    assert res["ok"] and res["launched"] and seen["kw"]["cwd"] == str(paths.home())
    assert ai_session.open_session(dry_run=True)["launched"] is False


def test_banner_follows_trust_state_and_last_failure(demo, tmp_path, monkeypatch):
    from legwork import ai_session, app
    monkeypatch.setattr(dispatch, "worker_key", lambda *a, **k: "claude")
    h = str(paths.home())
    _claude_cfg(tmp_path, monkeypatch, {h: {"hasTrustDialogAccepted": False}})
    assert ai_session.needs_trust_step() and "Open Claude here" in app.trust_banner()
    _claude_cfg(tmp_path, monkeypatch, {h: {"hasTrustDialogAccepted": True}})
    assert ai_session.needs_trust_step() is None and app.trust_banner() == ""
    monkeypatch.setenv("CLAUDE_CONFIG_PATH", str(tmp_path / "missing.json"))   # unknown state...
    assert app.trust_banner() == ""
    automation.log_run(automation.conn(), "apply_prep", None, None,
                       "Hand-off to claude failed: One-time step: claude hasn't been allowed (trust)", "failed",
                       "dashboard -> ai")
    assert "Open Claude here" in app.trust_banner()                            # ...but last hand-off was refused


def test_backoff_clears_once_folder_is_trusted(demo, tmp_path, monkeypatch):
    calls, runner = _fake_claude(monkeypatch, rc=1, out="Workspace not trusted.")
    db.enqueue_task(demo.c, demo.job, "apply")
    h = str(paths.home())
    _claude_cfg(tmp_path, monkeypatch, {h: {"hasTrustDialogAccepted": False}})
    assert dispatch.kick(runner=runner)["state"] == "failed"
    assert dispatch.kick(runner=runner)["state"] == "backoff"
    _claude_cfg(tmp_path, monkeypatch, {h: {"hasTrustDialogAccepted": True}})   # person answered Yes
    ok = lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout="session 9f8e7d6c", stderr="")
    assert dispatch.kick(runner=ok)["state"] == "dispatched"


def test_open_ai_session_action_is_origin_checked(demo):
    import threading, urllib.request, urllib.error
    from http.server import ThreadingHTTPServer
    from legwork import app
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    port = srv.server_address[1]
    old = app.PORT
    app.PORT = port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/action", data=b'{"action":"open_ai_session"}',
                                     headers={"Content-Type": "application/json", "Origin": "http://evil.example"})
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(req, timeout=5)
        assert ei.value.code == 403
    finally:
        srv.shutdown(); app.PORT = old


def test_setup_trust_step_never_opens_windows_unattended(demo, monkeypatch, capsys):
    from legwork import setup as setup_mod
    a = types.SimpleNamespace(yes=True, dry_run=False, provider=None)
    w = setup_mod.Wizard(a, input_fn=lambda q: "", out=print)
    w.tools = [types.SimpleNamespace(key="claude", found=True)]
    w.launch = lambda *x, **k: (_ for _ in ()).throw(AssertionError("opened a window"))
    monkeypatch.setenv("CLAUDE_CONFIG_PATH", str(paths.home() / "none.json"))
    w.trust_step()
    assert "legwork open-ai" in capsys.readouterr().out


def test_cv_extra_sections_and_skills(home):
    import importlib, json as j
    from legwork import paths as p
    ex = j.loads(p.resource("cv_content.example.json").read_text(encoding="utf-8"))
    ex["extra_skills"] = [["kv", "AI & automation", "AI coding agents, MCP"]]
    ex["extra_sections"] = [{"title": "AI & automation", "items": [["bullet", "Built tool A."], ["bullet", "Uses B."]],
                             "stopgap_max": 1}]
    p.cv_content_path().write_text(j.dumps(ex), encoding="utf-8")
    from legwork import cvbuild
    importlib.reload(cvbuild)
    m = dict(cvbuild.build_model({"title": "Process Analyst", "track": "dream"}) ["sections"])
    assert m["AI & automation"] == [("bullet", "Built tool A."), ("bullet", "Uses B.")]
    assert ("kv", "AI & automation", "AI coding agents, MCP") in m["Core skills"]
    s = dict(cvbuild.build_model({"title": "Warehouse Supervisor", "track": "stopgap"})["sections"])
    assert s["AI & automation"] == [("bullet", "Built tool A.")]
    a = [t for t, _ in cvbuild.build_model(None, variant="allrounder")["sections"]]
    assert a.index("AI & automation") < a.index("Professional experience")
    p.cv_content_path().unlink()
    importlib.reload(cvbuild)


def test_trust_endpoint_and_kick_action(tmp_path, monkeypatch):
    """Banner polls /trust after 'Open Claude here'; 'kick' starts queued hand-offs right away."""
    import json, threading, urllib.request
    from http.server import ThreadingHTTPServer
    monkeypatch.setenv("LEGWORK_HOME", str(tmp_path / "home"))
    from legwork import app, ai_session, dispatch
    monkeypatch.setattr(ai_session, "trust_state", lambda *a, **k: True)
    kicked = []
    monkeypatch.setattr(dispatch, "kick_async", lambda: kicked.append(1))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(app, "PORT", port, raising=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        got = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/trust").read())
        assert got == {"trusted": True}
        req = urllib.request.Request(f"http://127.0.0.1:{port}/action", data=b'{"action":"kick"}',
                                     headers={"Content-Type": "application/json"}, method="POST")
        assert json.loads(urllib.request.urlopen(req).read())["ok"] is True and kicked
    finally:
        srv.shutdown()


def test_prompt_names_the_cli_path_and_env_puts_it_on_path(demo):
    """Hand-off sessions used to search the disk for `legwork`; the prompt now names it and PATH has it."""
    import os
    import sys
    from pathlib import Path
    hint = dispatch.cli_hint()
    assert "do not search the disk" in hint
    assert Path(sys.executable).parent.as_posix() in hint
    env = dispatch.child_env()
    assert env["PATH"].split(os.pathsep)[0] == str(Path(sys.executable).parent)
