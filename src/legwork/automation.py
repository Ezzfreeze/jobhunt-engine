#!/usr/bin/env python3
"""Automation registry + run log for the Legwork control page (/automations).

Every sweep (scheduled scan, browser harvests, Gmail sweeps) writes a row to `runs`.
Two kinds of runner:
  local  - the app can run it itself (`legwork run`) -> Run button executes now
  claude - needs an AI assistant (browser / email access) -> Run button queues an
           agent_task 'sweep:<key>' and hands it straight to the user's AI (legwork.dispatch)
  action - on-demand work logged here too: apply_prep (AI hand-off) and cv_draft (instant)

  python -m legwork.automation backfill            # rebuild history from run.log / jobs / app_events
  legwork sweep-log <key> <found> <new> "<note>" [--status ok|failed|warn]
"""
import csv, datetime as dt, io, os, re, sqlite3, subprocess, sys, threading

from . import compat, paths

TASK_NAME = "Legwork Daily"  # the Windows Task `legwork schedule --install` creates; next release removes the prior name

# key, name, kind, method, target, cadence_hours, runner
AUTOMATIONS = [
    ("daily_scan", "Daily scan & score", "pipeline", "scheduler", "legwork run (scheduled)", 24, "local"),
    ("jobspy", "JobSpy harvest", "source", "scraper", "Indeed + LinkedIn (python-jobspy)", 24, "local"),
    ("gmail", "Gmail outcome sweep", "inbox", "gmail", "your inbox", 24, "claude"),
    ("apply_detect", "Application confirmation detection", "inbox", "imap", "INBOX · application confirmations", 24, "local"),
    ("reed", "Reed harvest", "source", "browser", "reed.co.uk", 24, "claude"),
    ("indeed", "Indeed harvest", "source", "browser", "uk.indeed.com", 24, "claude"),
    ("linkedin", "LinkedIn harvest", "source", "browser", "linkedin.com/jobs", 48, "claude"),
    ("alerts", "Job-alert emails", "source", "gmail", "Indeed · LinkedIn · Reed alerts", 24, "claude"),
    ("browser_read", "Browser advert reads", "source", "browser", "Claude in Chrome reads adverts that block plain fetches", 24, "claude"),
    ("apply_prep", "Apply prep (AI hand-off)", "action", "ai", "your AI assistant (background)", 24, "claude"),
    ("cv_draft", "CV drafts", "action", "builder", "CV builder (instant)", 24, "local"),
    ("advert_read", "Advert reading", "action", "ai", "your AI reads full adverts after each run", 24, "local"),
    ("fit_feedback", "Not-for-me feedback", "action", "builder", "your skips teach the advert reader", 24, "local"),
    ("cover_letter", "Cover letters", "action", "ai", "your AI drafts, a second pass reviews", 24, "local"),
    ("cv_design", "CV Studio designs", "action", "ai", "your AI designs CV layouts in CV Studio", 24, "local"),
    ("interview_prep", "Interview prep", "action", "ai", "your AI builds a prep pack when an interview is booked", 24, "local"),
]
BY_KEY = {a[0]: a for a in AUTOMATIONS}


def all_automations():
    """Built-in automations + one row per installed job-board portal (community-portals)."""
    try:
        from . import portals
        return AUTOMATIONS + portals.automation_rows()
    except Exception:
        return list(AUTOMATIONS)


def lookup(key):
    """The automation tuple for a key (built-in or portal:<board>), or None."""
    if key in BY_KEY:
        return BY_KEY[key]
    if isinstance(key, str) and key.startswith("portal:"):
        return next((a for a in all_automations() if a[0] == key), None)
    return None


def jobspy_disabled() -> bool:
    """True when JobSpy harvesting is switched off (see jobspy_harvest.enabled).

    A preferences.json from before the opt-in has no key and counts as ON. Anything unreadable
    counts as ON too: never hide a working automation because of a parse error."""
    try:
        from . import jobspy_harvest, score
        return not jobspy_harvest.enabled(score.load_prefs())
    except Exception:
        return False


def ensure_tables(c, path=None):
    from . import db as dbmod
    if dbmod.schema_ready(c, "automation", path):
        return c
    c.execute("""CREATE TABLE IF NOT EXISTS runs (
        run_id INTEGER PRIMARY KEY AUTOINCREMENT, automation TEXT NOT NULL, started_at TEXT NOT NULL,
        finished_at TEXT, status TEXT NOT NULL, found INTEGER, new INTEGER, note TEXT, trigger TEXT,
        UNIQUE(automation, started_at))""")
    c.execute("CREATE INDEX IF NOT EXISTS idx_runs_auto_at ON runs(automation, started_at)")
    c.execute("CREATE TABLE IF NOT EXISTS automation_settings (key TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1, updated_at TEXT)")
    have = {r[1] for r in c.execute("PRAGMA table_info(automation_settings)")}
    if "cadence_h" not in have:
        c.execute("ALTER TABLE automation_settings ADD COLUMN cadence_h INTEGER")
    c.commit()
    dbmod.mark_schema_ready(c, "automation", path)
    return c


def conn():
    dbp = str(paths.db_path())
    c = sqlite3.connect(dbp, timeout=10)
    c.row_factory = sqlite3.Row
    return ensure_tables(c, dbp)


def set_cadence(key, hours):
    if not lookup(key) or key == "daily_scan" or int(hours) not in (12, 24, 48, 72, 168):
        return {"ok": False, "error": "bad cadence"}
    c = conn()
    c.execute("INSERT INTO automation_settings (key, enabled, updated_at, cadence_h) VALUES (?,1,?,?) "
              "ON CONFLICT(key) DO UPDATE SET cadence_h=excluded.cadence_h, updated_at=excluded.updated_at", (key, now(), int(hours)))
    c.commit()
    return {"ok": True}


def set_time(hhmm):
    """Change the daily scan's start time on the Windows Task itself."""
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hhmm or ""):
        return {"ok": False, "error": "bad time"}
    r = subprocess.run(["schtasks", "/change", "/tn", TASK_NAME, "/st", hhmm], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _sched["at"] = None
    return {"ok": not r.returncode, "error": (r.stderr or r.stdout).strip()[:160]}


def set_enabled(key, on):
    """Pause/resume. The daily scan also flips the Windows Task itself."""
    if not lookup(key):
        return {"ok": False, "error": "unknown automation"}
    if key == "daily_scan":
        r = subprocess.run(["schtasks", "/change", "/tn", TASK_NAME, "/enable" if on else "/disable"],
                           capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode:
            return {"ok": False, "error": (r.stderr or r.stdout).strip()[:160]}
        _sched["at"] = None
    c = conn()
    # named columns: the table gained cadence_h later, and a positional 3-value insert broke Pause/Resume
    c.execute("INSERT INTO automation_settings (key, enabled, updated_at) VALUES (?,?,?) "
              "ON CONFLICT(key) DO UPDATE SET enabled=excluded.enabled, updated_at=excluded.updated_at",
              (key, 1 if on else 0, now()))
    c.commit()
    return {"ok": True, "state": "resumed" if on else "paused"}


def now():
    return dt.datetime.now().replace(microsecond=0).isoformat()


def log_run(c, key, found=None, new=None, note="", status="ok", trigger="manual", started=None, finished=None):
    started = started or now()
    c.execute("INSERT OR REPLACE INTO runs (automation, started_at, finished_at, status, found, new, note, trigger) "
              "VALUES (?,?,?,?,?,?,?,?)", (key, started, finished or started, status, found, new, note, trigger))
    c.commit()
    if status in ("failed", "error"):   # also into the structured error log (data/logs/errors.jsonl)
        try:
            from . import errlog
            comp = "dispatch" if (trigger or "") in ("dashboard -> ai", "ai") or key == "apply_prep" else "automation"
            errlog.record(comp, "failed_run", note or "run failed", where=f"{comp}:{key}",
                          ctx={"automation": key, "trigger": trigger})
        except Exception:
            pass


# ---------- history backfill (sources we can re-read) ----------
def backfill(c):
    # 1. scheduled scans from run.log
    log_path = paths.run_log()
    if log_path.exists():
        with open(log_path, encoding="utf-8", errors="ignore") as f:
            text = f.read()
        prefix = rf"(?:Legwork|{re.escape(compat.LEGACY_RUN_PREFIX)})"
        marker = rf"\[(\d{{4}}-\d\d-\d\d \d\d:\d\d:\d\d)\] {prefix} daily run start"
        for m in re.finditer(marker + rf"(.*?)(?={marker}|\Z)", text, re.S):
            started = m.group(1).replace(" ", "T"); body = m.group(2)
            sc = re.search(r"Scored (\d+) \((\d+) new\) · (\d+) above bar", body)
            stale = re.search(r"falling back to newest seed (seed_[\d-]+\.json)", body)
            status = "failed" if "ERROR" in body or not sc else ("warn" if stale else "ok")
            note = (f"No live sources - rescored {stale.group(1)}" if stale else "") + \
                   (f" · {sc.group(3)} above bar" if sc else " · no score output")
            trig = "schedule" if started[11:16] == "07:30" else "schedule (late)"
            c.execute("INSERT OR IGNORE INTO runs (automation, started_at, finished_at, status, found, new, note, trigger) "
                      "VALUES ('daily_scan',?,?,?,?,?,?,?)",
                      (started, started, status, int(sc.group(1)) if sc else None, int(sc.group(2)) if sc else None,
                       note.strip(" ·"), trig))
    # 2. harvests: jobs first seen per source per day
    src_map = {"reed": "reed", "indeed": "indeed", "indeed-browser": "indeed", "linkedin": "linkedin",
               "email-alert": "alerts", "linkedin-alert": "alerts"}
    for r in c.execute("SELECT source, substr(first_seen,1,10) d, min(first_seen) t, count(*) n FROM jobs "
                       "WHERE first_seen IS NOT NULL GROUP BY source, d"):
        key = src_map.get(r["source"])
        if key:
            c.execute("INSERT OR IGNORE INTO runs (automation, started_at, finished_at, status, found, new, note, trigger) "
                      "VALUES (?,?,?,?,?,?,?,?)", (key, r["t"][:19], r["t"][:19], "ok", r["n"], r["n"],
                                                   f"{r['n']} roles kept after filters", "claude session"))
    # 3. Gmail sweeps: days we logged outcome evidence from Gmail
    for r in c.execute("SELECT substr(at,1,10) d, count(*) n FROM app_events WHERE source LIKE 'gmail%' "
                       "OR source LIKE 'Indeed messages%' GROUP BY d"):
        c.execute("INSERT OR IGNORE INTO runs (automation, started_at, finished_at, status, found, new, note, trigger) "
                  "VALUES ('gmail',?,?,?,?,?,?,?)", (r["d"] + "T09:00:00", r["d"] + "T09:00:00", "ok", r["n"], r["n"],
                                                   f"{r['n']} outcome event(s) logged", "claude session"))
    c.commit()


# ---------- scheduler ----------
_sched = {"at": None, "val": {}}
_sched_lock = threading.Lock()
_sched_refreshing = False
_SCHED_TTL_S = 300


def _query_scheduler() -> dict:
    if sys.platform != "win32":
        return {"error": "scheduler status is only read on Windows - use `legwork schedule`"}
    val = {}
    try:
        out = subprocess.run(["schtasks", "/query", "/tn", TASK_NAME, "/fo", "csv", "/v"], capture_output=True,
                             text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        rows = list(csv.reader(io.StringIO(out)))
        h, v = rows[0], rows[1]
        g = lambda k: v[h.index(k)].strip() if k in h else ""
        val = {"next": _parse_uk(g("Next Run Time")), "last": _parse_uk(g("Last Run Time")),
               "result": g("Last Result"), "state": g("Status"), "time": g("Start Time")[:5]}
    except Exception as e:
        val = {"error": str(e)}
    try:
        w = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-ScheduledTask -TaskName '" + TASK_NAME + "').Settings.WakeToRun"],
                           capture_output=True, text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        val["wake"] = w == "True"
    except Exception:
        val["wake"] = None
    return val


def _refresh_scheduler_bg():
    global _sched_refreshing
    try:
        val = _query_scheduler()
        with _sched_lock:
            _sched.update(at=dt.datetime.now(), val=val)
    finally:
        with _sched_lock:
            _sched_refreshing = False


def scheduler():
    """Windows Task TASK_NAME (cached 5m; stale-while-revalidate in background). Other platforms: see `legwork schedule`."""
    global _sched_refreshing
    t = dt.datetime.now()
    with _sched_lock:
        at = _sched["at"]
        val = _sched["val"]
        if at is not None:
            age = (t - at).total_seconds()
            if age < _SCHED_TTL_S:
                return val
            if not _sched_refreshing:
                _sched_refreshing = True
                threading.Thread(target=_refresh_scheduler_bg, daemon=True).start()
            return val
    fresh = _query_scheduler()
    with _sched_lock:
        _sched.update(at=dt.datetime.now(), val=fresh)
    return fresh


def set_wake(on=True):
    """Tick 'Wake the computer to run this task' on the scheduled task."""
    ps = ("$t=Get-ScheduledTask -TaskName '" + TASK_NAME + "'; $t.Settings.WakeToRun=$%s; "
          "Set-ScheduledTask -InputObject $t | Out-Null" % ("true" if on else "false"))
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _sched["at"] = None
    return {"ok": not r.returncode, "error": r.stderr.strip()[:160]}


def _parse_uk(s):
    try:
        return dt.datetime.strptime(s, "%d/%m/%Y %H:%M:%S").isoformat()
    except Exception:
        return None


# ---------- triggers ----------
_running = set()


def trigger(key):
    """Run Now. Local -> run in a thread and log; claude -> queue an agent task."""
    a = lookup(key)
    if not a:
        return {"ok": False, "error": "unknown automation"}
    if key == "jobspy" and jobspy_disabled():
        from . import jobspy_harvest
        return {"ok": False, "error": jobspy_harvest.OFF_HINT, "state": "off"}
    c = conn()
    if key in ("cv_draft", "fit_feedback", "cover_letter", "interview_prep", "cv_design"):
        return {"ok": True, "state": "idle"}
    if key == "apply_prep":
        from . import dispatch
        return dispatch.kick(force=True)
    if key == "advert_read":
        if key in _running:
            return {"ok": True, "state": "running"}
        _running.add(key)
        threading.Thread(target=_run_reads, daemon=True).start()
        return {"ok": True, "state": "running"}
    if a[6] == "local":
        if key in _running:
            return {"ok": True, "state": "running"}
        _running.add(key)
        threading.Thread(target=_run_local, args=(key,), daemon=True).start()
        return {"ok": True, "state": "running"}
    action = f"sweep:{key}"
    ex = c.execute("SELECT task_id FROM agent_tasks WHERE action=? AND status IN ('queued','doing')", (action,)).fetchone()
    if not ex:
        c.execute("INSERT INTO agent_tasks (job_id, action, status, created_at, updated_at) VALUES (NULL,?, 'queued',?,?)",
                  (action, now(), now()))
        c.commit()
    try:
        from . import dispatch
        dispatch.kick_async()   # hand it straight to the user's AI (one task at a time)
    except Exception:
        pass
    return {"ok": True, "state": "queued"}


def cancel(key):
    c = conn()
    c.execute("UPDATE agent_tasks SET status='cancelled', updated_at=? WHERE action=? AND status='queued'", (now(), f"sweep:{key}"))
    c.commit()
    return {"ok": True, "state": "cancelled"}


def _run_local(key):
    started = now()
    try:
        if key == "apply_detect":
            from . import confirmations
            confirmations.scan_imap(days=14, trigger="dashboard")
            return
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        # jobspy = fresh harvest + score; daily_scan = the scheduled job (also harvests unless told not to)
        cmd = [sys.executable, "-m", "legwork", "run"]
        if key.startswith("portal:"):   # Run on one job board: harvest just that portal, then score
            cmd = [sys.executable, "-m", "legwork", "sources", "run", key.split(":", 1)[1]]
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore",
                           timeout=1800, cwd=str(paths.home()), env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = p.stdout + p.stderr
        if key.startswith("portal:"):
            if p.returncode:   # `legwork sources run` logs its own per-portal row; only log a crash here
                log_run(conn(), key, None, None, (out.strip().splitlines() or ["failed"])[-1][:160], "failed",
                        "manual", started, now())
            return
        sc = re.search(r"Scored (\d+) \((\d+) new\) · (\d+) above bar", out)
        stale = re.search(r"falling back to newest seed (seed_[\d-]+\.json)", out)
        status = "failed" if p.returncode or not sc else ("warn" if stale else "ok")
        note = (f"No live sources - rescored {stale.group(1)} · " if stale else "") + \
               (f"{sc.group(3)} above bar" if sc else (out.strip().splitlines() or ["no output"])[-1][:160])
        log_run(conn(), key, int(sc.group(1)) if sc else None, int(sc.group(2)) if sc else None, note, status,
                "manual", started, now())
    except Exception as e:
        log_run(conn(), key, None, None, f"error: {e}"[:160], "failed", "manual", started, now())
    finally:
        _running.discard(key)


def _run_reads():
    """Dashboard 'Read new adverts now' - in-process, logs its own run row."""
    try:
        from . import advert_read
        advert_read.run(trigger="dashboard", log=lambda *_: None)
    except Exception as e:
        log_run(conn(), "advert_read", None, None, f"error: {e}"[:160], "failed", "dashboard")
    finally:
        _running.discard("advert_read")


# ---------- read model for the page ----------
def snapshot(c, include_coverage=True):
    t = dt.datetime.now()
    runs = [dict(r) for r in c.execute("SELECT * FROM runs ORDER BY started_at DESC")]
    runs_by_key = {}
    for r in runs:
        runs_by_key.setdefault(r["automation"], []).append(r)
    queued = {r["action"][6:]: r["status"] for r in c.execute(
        "SELECT action, status FROM agent_tasks WHERE action LIKE 'sweep:%' AND status IN ('queued','doing')")}
    days = [(t.date() - dt.timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    off = {r["key"] for r in c.execute("SELECT key FROM automation_settings WHERE enabled=0")}
    cad_over = {r["key"]: r["cadence_h"] for r in c.execute("SELECT key, cadence_h FROM automation_settings WHERE cadence_h IS NOT NULL")}
    sch = scheduler()
    items = []
    for key, name, kind, method, target, cad, runner in all_automations():
        cad = cad_over.get(key, cad)
        mine = runs_by_key.get(key, ())
        last = mine[0] if mine else None
        age_h = (t - dt.datetime.fromisoformat(last["started_at"])).total_seconds() / 3600 if last else None
        if key == "daily_scan":
            due = sch.get("next")
        else:
            due = (dt.datetime.fromisoformat(last["started_at"]) + dt.timedelta(hours=cad)).isoformat() if last else None
        if key in off:
            health = "paused"
        elif key == "jobspy" and jobspy_disabled():
            health = "off"   # not failing: JobSpy is opt-in and this person has not opted in
        elif key in _running:
            health = "running"
        elif key in queued:
            health = "queued"
        elif not last:
            health = "never"
        elif last["status"] == "failed":
            health = "failed"
        elif kind != "action" and age_h > cad * 1.5:  # on-demand actions are never 'stale'
            health = "stale"
        elif last["status"] == "warn":
            health = "warn"
        else:
            health = "healthy"
        reason = (last or {}).get("note") or ""
        why = None
        if key == "daily_scan" and health == "warn":
            from . import score, sources
            src_cfg = score.load_prefs().get("sources", {})
            any_key = any(sources.key_status(n, src_cfg.get(n) or {}).startswith("on") for n in sources.KEY_ENV)
            if not any_key:
                why = ("No job-board API keys (Adzuna / Reed): the 07:30 scan only re-scores the last seed and adds 0 new roles.",
                       "Add the Adzuna and Reed keys - links in Connections")
            else:
                why = (reason or "Last daily scan finished with a warning.", "Run now or check the run log")
        elif health == "stale":
            why = (f"No run for {int(age_h // 24)} days (expected every {cad}h).", "Run now" if runner == "local" else "Queue a run")
        elif health == "failed":
            why = (reason or "Last run failed.", "Run again; check the run log")
        if health == "off":
            from . import jobspy_harvest
            reason = jobspy_harvest.OFF_HINT
        elif health == "stale":
            reason = f"No run for {int(age_h // 24)}d (expected every {cad}h)"
        elif health == "never":
            reason = "Has never run"
        elif health == "paused":
            reason = "Paused - will not run until resumed"
        per_day = {d: None for d in days}   # None = no run; else (found, worst status)
        rank = {"ok": 0, "warn": 1, "failed": 2}
        for r in mine:
            d = r["started_at"][:10]
            if d in per_day:
                f0, s0 = per_day[d] or (0, "ok")
                per_day[d] = (f0 + (r["new"] or 0), max(s0, r["status"], key=lambda x: rank.get(x, 0)))
        if key == "advert_read" and include_coverage:
            try:
                from . import advert_read
                target = advert_read.coverage_line()
            except Exception:
                pass
        items.append(dict(key=key, name=name, kind=kind, method=method, target=target, cadence=cad, runner=runner,
                          last=last, age_h=age_h, health=health, spark=[per_day[d] for d in days], due=due, reason=reason, why=why,
                          runs_14d=sum(1 for r in mine if r["started_at"][:10] >= days[0]),
                          found_14d=sum(r["found"] or 0 for r in mine if r["started_at"][:10] >= days[0] and key != "daily_scan")))
    t30 = days
    harvest = {d: 0 for d in t30}
    by_src = {}
    for r in runs:
        if (lookup(r["automation"]) or ("",) * 3)[2] == "source" and r["started_at"][:10] in harvest:
            harvest[r["started_at"][:10]] += r["found"] or 0
            if r["started_at"][:10] >= days[-7]:
                by_src[r["automation"]] = by_src.get(r["automation"], 0) + (r["found"] or 0)
    # 07:30 scans that actually started late (PC asleep/off -> Task Scheduler catches up on wake)
    st_time = sch.get("time") or "07:30"
    scans = [r for r in runs_by_key.get("daily_scan", ()) if r["trigger"].startswith("schedule")][:7]
    late = [r for r in scans if r["started_at"][11:16] > (dt.datetime.strptime(st_time, "%H:%M") + dt.timedelta(minutes=20)).strftime("%H:%M")]
    last_run = runs[0] if runs else None
    last_harvest = next((r for r in runs if (lookup(r["automation"]) or ("",) * 3)[2] in ("source", "inbox")), None)
    last_scan = next((r for r in runs_by_key.get("daily_scan", ())), None)
    return {"items": items, "runs": runs[:40], "days": days, "sched": sch, "harvest": [(d, harvest[d]) for d in t30],
            "by_src": by_src, "late": late, "scans": scans, "last_run": last_run, "last_harvest": last_harvest, "last_scan": last_scan,
            "queue": c.execute("SELECT count(*) FROM agent_tasks WHERE status IN ('queued','doing')").fetchone()[0],
            "last_sweep": max((r["started_at"] for r in runs), default=None)}


if __name__ == "__main__":
    c = conn()
    if len(sys.argv) > 1 and sys.argv[1] == "backfill":
        backfill(c)
        print(c.execute("SELECT automation, count(*), max(started_at) FROM runs GROUP BY automation").fetchall())
    elif len(sys.argv) > 1 and sys.argv[1] == "log":
        a = sys.argv[2:]
        st = next((x.split("=", 1)[1] for x in a if x.startswith("--status=")), "ok")
        log_run(c, a[0], int(a[1]), int(a[2]), a[3] if len(a) > 3 else "", st, "claude session")
        c.execute("UPDATE agent_tasks SET status='done', updated_at=? WHERE action=? AND status IN ('queued','doing')",
                  (now(), "sweep:" + a[0]))
        c.commit()
