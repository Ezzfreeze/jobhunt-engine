"""Chat history, proposals, consent and bug-report drafts: ``data/chat.db`` (SQLite, WAL).

Legwork owns the transcript for every provider (no provider-side sessions), so retention and the
Clear button mean what they say. Messages older than ``chat.retention_days`` (default 30) are
pruned at server start; bug-report drafts after 7 days.
"""
from __future__ import annotations

import datetime as dt
import json
import secrets
import sqlite3

from . import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(conv_id TEXT PRIMARY KEY, provider TEXT, title TEXT, summary TEXT,
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id TEXT, turn_id TEXT, role TEXT,
  text TEXT, meta_json TEXT, tainted INTEGER DEFAULT 0, created_at TEXT);
CREATE INDEX IF NOT EXISTS messages_conv ON messages(conv_id, id);
CREATE TABLE IF NOT EXISTS turns(turn_id TEXT PRIMARY KEY, conv_id TEXT, provider TEXT, state TEXT, tainted INTEGER DEFAULT 0,
  started_at TEXT, ended_at TEXT, error_id TEXT);
CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, conv_id TEXT, turn_id TEXT, kind TEXT, ops_json TEXT,
  inverse_json TEXT, preview_json TEXT, reason TEXT, tainted INTEGER DEFAULT 0, prefs_hash_before TEXT,
  prefs_hash_after TEXT, status TEXT, created_at TEXT, expires_at TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, action TEXT, proposal_id TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS consent(provider_key TEXT PRIMARY KEY, given_at TEXT, provider_version TEXT);
CREATE TABLE IF NOT EXISTS viewer(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS bugreports(id TEXT PRIMARY KEY, created_at TEXT, report_json TEXT, markdown TEXT,
  counts_json TEXT, leak_ok INTEGER);
"""


def now() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat()


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(paths.chat_db()), timeout=5, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    c.executescript(SCHEMA)
    return c


# ------------------------------------------------------------------ conversations / messages
def new_conv(c, provider: str | None = None) -> str:
    cid = "c_" + secrets.token_hex(8)
    c.execute("INSERT INTO conversations VALUES (?,?,?,?,?,?)", (cid, provider, "", "", now(), now()))
    c.commit()
    return cid


def conv_exists(c, cid) -> bool:
    return bool(cid) and c.execute("SELECT 1 FROM conversations WHERE conv_id=?", (cid,)).fetchone() is not None


def add_message(c, cid, role, text, turn_id=None, meta=None, tainted=False) -> int:
    cur = c.execute("INSERT INTO messages (conv_id, turn_id, role, text, meta_json, tainted, created_at) VALUES (?,?,?,?,?,?,?)",
                    (cid, turn_id, role, text, json.dumps(meta or {}), 1 if tainted else 0, now()))
    title = (text or "")[:60] if role == "user" else None
    c.execute("UPDATE conversations SET updated_at=?, title=CASE WHEN coalesce(title,'')='' AND ? IS NOT NULL THEN ? ELSE title END "
              "WHERE conv_id=?", (now(), title, title, cid))
    c.commit()
    return cur.lastrowid


def messages(c, cid, limit=50) -> list[dict]:
    rows = c.execute("SELECT * FROM messages WHERE conv_id=? ORDER BY id DESC LIMIT ?", (cid, limit)).fetchall()
    out = []
    for r in reversed(rows):
        d = dict(r)
        d["meta"] = json.loads(d.pop("meta_json") or "{}")
        out.append(d)
    return out


def set_summary(c, cid, summary):
    c.execute("UPDATE conversations SET summary=? WHERE conv_id=?", (summary, cid))
    c.commit()


def summary(c, cid) -> str:
    r = c.execute("SELECT summary FROM conversations WHERE conv_id=?", (cid,)).fetchone()
    return (r["summary"] if r else "") or ""


def clear(c, cid=None, everything=False):
    if everything:
        for t in ("messages", "conversations", "turns", "proposals"):
            c.execute(f"DELETE FROM {t} WHERE {'1=1' if t != 'proposals' else 'status!=?'}",
                      () if t != "proposals" else ("applied",))
    elif cid:
        c.execute("DELETE FROM messages WHERE conv_id=?", (cid,))
        c.execute("DELETE FROM conversations WHERE conv_id=?", (cid,))
        c.execute("DELETE FROM proposals WHERE conv_id=? AND status!='applied'", (cid,))
    c.commit()


def prune(c, retention_days: int = 30):
    cut = (dt.datetime.now() - dt.timedelta(days=retention_days)).replace(microsecond=0).isoformat()
    old = [r[0] for r in c.execute("SELECT conv_id FROM conversations WHERE updated_at<?", (cut,))]
    for cid in old:
        clear(c, cid)
    c.execute("DELETE FROM messages WHERE created_at<?", (cut,))
    c.execute("DELETE FROM turns WHERE started_at<?", (cut,))
    bcut = (dt.datetime.now() - dt.timedelta(days=7)).replace(microsecond=0).isoformat()
    c.execute("DELETE FROM bugreports WHERE created_at<?", (bcut,))
    c.commit()
    return len(old)


# ------------------------------------------------------------------ turns
def start_turn(c, cid, provider) -> str:
    tid = secrets.token_hex(16)
    c.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?)", (tid, cid, provider, "running", 0, now(), None, None))
    c.commit()
    return tid


def end_turn(c, tid, state, error_id=None):
    c.execute("UPDATE turns SET state=?, ended_at=?, error_id=? WHERE turn_id=?", (state, now(), error_id, tid))
    c.commit()


def taint(c, tid):
    if tid:
        c.execute("UPDATE turns SET tainted=1 WHERE turn_id=?", (tid,))
        c.commit()


def tainted(c, tid) -> bool:
    r = c.execute("SELECT tainted FROM turns WHERE turn_id=?", (tid,)).fetchone() if tid else None
    return bool(r and r["tainted"])


def conv_tainted(c, cid) -> bool:
    """True once any turn or message in this conversation read untrusted text. It stays set until the
    person starts a new conversation: the history fed back to the AI still carries that text."""
    if not cid:
        return False
    return c.execute("SELECT 1 FROM turns WHERE conv_id=? AND tainted=1 UNION ALL "
                     "SELECT 1 FROM messages WHERE conv_id=? AND tainted=1 LIMIT 1", (cid, cid)).fetchone() is not None


# ------------------------------------------------------------------ consent / viewer
def consent_given(c, key) -> bool:
    return c.execute("SELECT 1 FROM consent WHERE provider_key=?", (key,)).fetchone() is not None


def give_consent(c, key, version=""):
    c.execute("INSERT OR REPLACE INTO consent VALUES (?,?,?)", (key, now(), version))
    c.commit()


def viewer_get(c, key, default=None):
    r = c.execute("SELECT value FROM viewer WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def viewer_set(c, key, value):
    c.execute("INSERT OR REPLACE INTO viewer VALUES (?,?)", (key, value))
    c.commit()


def set_conv_mode(c, cid, mode):
    """Per-conversation mode, e.g. "mock:app-12" (a mock interview: the chat refuses every change)."""
    viewer_set(c, f"convmode:{cid}", mode)


def conv_mode(c, cid) -> str:
    return viewer_get(c, f"convmode:{cid}", "") or "" if cid else ""


def audit(c, action, proposal_id, result):
    c.execute("INSERT INTO audit (at, action, proposal_id, result) VALUES (?,?,?,?)", (now(), action, proposal_id, result))
    c.commit()


# ------------------------------------------------------------------ bug reports
def save_report(c, rep: dict):
    c.execute("INSERT OR REPLACE INTO bugreports VALUES (?,?,?,?,?,?)",
              (rep["id"], now(), json.dumps(rep, ensure_ascii=False), rep.get("markdown", ""),
               json.dumps(rep.get("redactions") or {}), 1 if rep.get("leak_ok") else 0))
    c.commit()


def get_report(c, rid) -> dict | None:
    r = c.execute("SELECT report_json FROM bugreports WHERE id=?", (rid,)).fetchone()
    return json.loads(r["report_json"]) if r else None
