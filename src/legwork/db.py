#!/usr/bin/env python3
"""Legwork SQLite store (stdlib only). Tables: jobs, applications, email_events."""
import sqlite3, os, json, datetime, threading, time

from . import paths

_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY: dict[tuple[str, str], tuple[int, int, int]] = {}
_RACY_NS = 50_000_000


def _conn_file(c, path=None) -> str:
    if path:
        return os.path.abspath(str(path))
    try:
        for row in c.execute("PRAGMA database_list"):
            if row[1] == "main":
                return os.path.abspath(row[2]) if row[2] else ""
    except Exception:
        return ""
    return ""


def schema_ready(c, tag: str, path=None) -> bool:
    """True when DDL for ``tag`` has already been applied to this file-backed DB at its current schema_version."""
    abs_path = _conn_file(c, path)
    if not abs_path:
        return False
    try:
        st = os.stat(abs_path)
        sv = c.execute("PRAGMA schema_version").fetchone()[0]
    except Exception:
        return False
    sig = (st.st_ino, st.st_ctime_ns, sv)
    with _SCHEMA_LOCK:
        return _SCHEMA_READY.get((tag, abs_path)) == sig


def mark_schema_ready(c, tag: str, path=None) -> None:
    """Record that DDL for ``tag`` has completed on this file-backed DB."""
    abs_path = _conn_file(c, path)
    if not abs_path:
        return
    try:
        st = os.stat(abs_path)
        sv = c.execute("PRAGMA schema_version").fetchone()[0]
    except Exception:
        return
    with _SCHEMA_LOCK:
        _SCHEMA_READY[(tag, abs_path)] = (st.st_ino, st.st_ctime_ns, sv)


def invalidate_schema_cache() -> None:
    with _SCHEMA_LOCK:
        _SCHEMA_READY.clear()


def db_stat_sig(c, path=None):
    """Return (abs_path, (mtime_ns, size, ino, wal_sig, data_version), is_racy) for file-backed DBs, else None."""
    abs_path = _conn_file(c, path)
    if not abs_path:
        return None
    try:
        st = os.stat(abs_path)
        now_ns = time.time_ns()
        racy = 0 <= (now_ns - st.st_mtime_ns) < _RACY_NS
        wal_sig = None
        try:
            wst = os.stat(abs_path + "-wal")
            wal_sig = (wst.st_mtime_ns, wst.st_size)
            if 0 <= (now_ns - wst.st_mtime_ns) < _RACY_NS:
                racy = True
        except OSError:
            pass
        dv = c.execute("PRAGMA data_version").fetchone()[0]
        return abs_path, (st.st_mtime_ns, st.st_size, st.st_ino, wal_sig, dv), racy
    except Exception:
        return None

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY,
  source TEXT, title TEXT, company TEXT, location TEXT, workstyle TEXT,
  salary_min INTEGER, salary_max INTEGER, salary_text TEXT,
  url TEXT UNIQUE, description TEXT, posted TEXT, track TEXT,
  score INTEGER, breakdown_json TEXT, reasons_json TEXT, flags_json TEXT,
  excluded INTEGER DEFAULT 0,
  first_seen TEXT, last_seen TEXT,
  status TEXT DEFAULT 'new'              -- new | shortlisted | applied | skipped | closed
);
CREATE TABLE IF NOT EXISTS applications (
  app_id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT, title TEXT, company TEXT, url TEXT,
  applied_at TEXT, method TEXT, cv_variant TEXT, cover_letter_path TEXT,
  stage TEXT DEFAULT 'applied',          -- saved|applied|acknowledged|interview|offer|rejected|withdrawn
  notes TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS email_events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  thread_id TEXT, message_id TEXT UNIQUE, from_addr TEXT, subject TEXT, snippet TEXT,
  received_at TEXT, job_id TEXT, app_id INTEGER,
  classification TEXT,                    -- ack|interview|rejection|recruiter|assessment|other
  handled INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS agent_tasks (
  task_id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT, action TEXT,              -- draft_cv | apply | refresh
  status TEXT DEFAULT 'queued',          -- queued | doing | done | failed
  result TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS api_calls (
  source TEXT, day TEXT, calls INTEGER DEFAULT 0,   -- one row per source per calendar day (month = day prefix)
  PRIMARY KEY (source, day)
);
CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score DESC);
CREATE INDEX IF NOT EXISTS idx_app_stage ON applications(stage);
CREATE INDEX IF NOT EXISTS idx_task_status ON agent_tasks(status);
"""


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def connect(path=None):
    path = str(path or paths.db_path())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def add_column(c, table, col, typ):
    """ALTER TABLE ... ADD COLUMN that is safe when another process migrates at the same moment.

    Two processes (say the dashboard and the 07:30 run) can both read PRAGMA table_info, both see the
    column missing and both try to add it; the loser gets "duplicate column name", which just means the
    migration it wanted is already done.
    """
    try:
        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    except sqlite3.OperationalError as e:
        if "duplicate column name" not in str(e).lower():
            raise


def ensure_columns(c):
    """Add columns and indexes introduced after the first release (existing databases migrate in place)."""
    have = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
    for col, typ in (("duplicate_of", "TEXT"), ("also_json", "TEXT")):
        if col not in have:
            add_column(c, "jobs", col, typ)
    c.execute("CREATE INDEX IF NOT EXISTS idx_jobs_board ON jobs(status, excluded, duplicate_of, score)")


def init_db(conn=None):
    known_path = str(paths.db_path()) if conn is None else None
    c = conn or connect(known_path)
    if schema_ready(c, "db", known_path):
        return c
    c.executescript(SCHEMA)
    ensure_columns(c)
    c.commit()
    mark_schema_ready(c, "db", known_path)
    return c


def http_url(value) -> str:
    """``value`` when it is an absolute http(s) URL with a host, else "" (javascript:, data:, vbscript: ...)."""
    from urllib.parse import urlsplit
    raw = str(value or "").strip()
    if not raw or any(ord(ch) < 32 for ch in raw):
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return ""
    return raw if parts.scheme.lower() in ("http", "https") and parts.hostname else ""


def upsert_job(conn, j):
    """Insert or refresh a scored job. Preserves status/first_seen on existing rows.
    Every ingest path ends here, so a non-http(s) job URL is dropped (stored as no link) at import."""
    ts = now()
    j["url"] = http_url(j.get("url")) or None
    incoming_url = j.get("url")
    if incoming_url:
        row = conn.execute("SELECT job_id, first_seen, status FROM jobs WHERE job_id=? OR url=? "
                           "ORDER BY job_id=? DESC LIMIT 1", (j["job_id"], incoming_url, j["job_id"])).fetchone()
    else:
        row = conn.execute("SELECT job_id, first_seen, status FROM jobs WHERE job_id=?", (j["job_id"],)).fetchone()
    if row and row["job_id"] != j["job_id"]:
        # same advert URL already stored under another id (e.g. a board's API and its alert emails id the same
        # job differently): refresh that row instead of tripping the UNIQUE(url) constraint
        j["job_id"] = row["job_id"]
    first_seen = row["first_seen"] if row else ts
    status = row["status"] if row else "new"
    conn.execute("""
        INSERT INTO jobs (job_id, source, title, company, location, workstyle,
            salary_min, salary_max, salary_text, url, description, posted, track,
            score, breakdown_json, reasons_json, flags_json, excluded,
            first_seen, last_seen, status)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(job_id) DO UPDATE SET
            score=excluded.score, breakdown_json=excluded.breakdown_json,
            reasons_json=excluded.reasons_json, flags_json=excluded.flags_json,
            last_seen=excluded.last_seen, salary_text=COALESCE(excluded.salary_text, jobs.salary_text),
            salary_min=COALESCE(excluded.salary_min, jobs.salary_min),
            salary_max=COALESCE(excluded.salary_max, jobs.salary_max),
            description=COALESCE(NULLIF(TRIM(excluded.description), ''), jobs.description), excluded=excluded.excluded,
            track=excluded.track, workstyle=excluded.workstyle, posted=excluded.posted
    """, (
        j["job_id"], j.get("source"), j.get("title"), j.get("company"), j.get("location"),
        j.get("workstyle"), j.get("salary_min"), j.get("salary_max"), j.get("salary_text"),
        j.get("url") or None, j.get("description"), j.get("posted"), j.get("track"),
        j.get("score"), json.dumps(j.get("breakdown")), json.dumps(j.get("reasons")),
        json.dumps(j.get("flags")), 1 if j.get("excluded") else 0,
        first_seen, ts, status,
    ))
    conn.commit()
    return row is None  # True if newly inserted


def set_status(conn, job_id, status):
    conn.execute("UPDATE jobs SET status=? WHERE job_id=?", (status, job_id))
    conn.commit()


def log_application(conn, job, method="", cv_variant="", cover_letter_path="", notes="", stage="applied"):
    ts = now()
    cur = conn.execute("""
        INSERT INTO applications (job_id, title, company, url, applied_at, method,
            cv_variant, cover_letter_path, stage, notes, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, (job.get("job_id"), job.get("title"), job.get("company"), job.get("url"),
          ts, method, cv_variant, cover_letter_path, stage, notes, ts))
    if stage == "applied":
        conn.execute("UPDATE jobs SET status='applied' WHERE job_id=?", (job.get("job_id"),))
    conn.commit()
    if stage == "applied":
        try:
            from . import track_record
            from . import score
            track_record.record_application_snapshot(conn, cur.lastrowid, job, method=method, prefs=score.load_prefs())
            conn.commit()
        except Exception:
            pass  # historical snapshot is best-effort; logging an application must never fail
    return cur.lastrowid


def update_stage(conn, app_id, stage, notes=None):
    ts = now()
    if notes:
        conn.execute("UPDATE applications SET stage=?, notes=COALESCE(notes,'')||? , updated_at=? WHERE app_id=?",
                     (stage, "\n" + notes, ts, app_id))
    else:
        conn.execute("UPDATE applications SET stage=?, updated_at=? WHERE app_id=?", (stage, ts, app_id))
    conn.commit()


def record_email_event(conn, thread_id, message_id, from_addr, subject, snippet,
                       received_at, job_id=None, app_id=None, classification="other"):
    try:
        conn.execute("""
            INSERT INTO email_events (thread_id, message_id, from_addr, subject, snippet,
                received_at, job_id, app_id, classification, handled, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,0,?)
        """, (thread_id, message_id, from_addr, subject, snippet, received_at,
              job_id, app_id, classification, now()))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False  # already recorded (message_id UNIQUE)


def open_applications(conn):
    return conn.execute("""SELECT * FROM applications
        WHERE stage NOT IN ('rejected','withdrawn','offer') ORDER BY applied_at DESC""").fetchall()


# ----------------------------------------------------------- agent task queue
def enqueue_task(conn, job_id, action):
    """Queue a draft_cv / apply / refresh task from the dashboard. Dedupes an
    already-queued identical task."""
    ts = now()
    existing = conn.execute(
        "SELECT task_id FROM agent_tasks WHERE job_id IS ? AND action=? AND status IN ('queued','doing')",
        (job_id, action)).fetchone()
    if existing:
        return existing["task_id"]
    cur = conn.execute("""INSERT INTO agent_tasks (job_id, action, status, created_at, updated_at)
                          VALUES (?,?, 'queued', ?, ?)""", (job_id, action, ts, ts))
    conn.commit()
    return cur.lastrowid


def list_tasks(conn, status="queued"):
    if status == "all":
        return conn.execute("SELECT * FROM agent_tasks ORDER BY task_id DESC").fetchall()
    return conn.execute("SELECT * FROM agent_tasks WHERE status=? ORDER BY task_id", (status,)).fetchall()


def set_task(conn, task_id, status, result=None):
    conn.execute("UPDATE agent_tasks SET status=?, result=COALESCE(?,result), updated_at=? WHERE task_id=?",
                 (status, result, now(), task_id))
    conn.commit()


def task_job(conn, job_id):
    return conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()


def applied_company_counts(conn):
    """How many applications we've logged per employer (lower-cased) — for dup awareness."""
    out = {}
    for r in conn.execute("SELECT company FROM applications"):
        k = (r["company"] or "").strip().lower()
        if k:
            out[k] = out.get(k, 0) + 1
    return out


if __name__ == "__main__":
    init_db()
    print(f"DB ready at {paths.db_path()}")
