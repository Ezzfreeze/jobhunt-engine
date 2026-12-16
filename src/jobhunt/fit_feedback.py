"""The "Not for me" feedback loop: the person skips a role and says why; the advert reader learns from it.

  jobhunt skip <job_id> [--reason "..."] [--chip "wrong level"]...
  jobhunt feedback list | remove <id>

Skipping marks the job `skipped` (off the board) and stores the reason. The AI advert reader is
shown the last ~20 reasons and told to calibrate similar roles; the rules-based reader gives a
modest penalty to titles similar to roles skipped as the wrong level / a people-manager role /
not the person's skills. Removing a feedback entry puts the job back on the board.
"""
from __future__ import annotations

import datetime as dt
import json
import re

CHIPS = ("wrong level", "people-manager role", "wrong sector", "too far", "pay too low", "not my skills")
# chips that describe the ROLE (so similar titles should score lower); "too far"/"pay too low" are
# already hard filters and say nothing about similar roles elsewhere.
TITLE_CHIPS = {"wrong level": 12, "people-manager role": 12, "not my skills": 12, "wrong sector": 6}
_STOP = set("the a an of and & for to in at with - – — / ( ) uk remote hybrid".split())


def now():
    return dt.datetime.now().replace(microsecond=0).isoformat()


def conn():
    from . import db
    c = db.init_db()
    c.execute("""CREATE TABLE IF NOT EXISTS fit_feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, title TEXT, company TEXT,
        reason TEXT, chips_json TEXT, created_at TEXT)""")
    c.commit()
    return c


def _clean_chips(chips) -> list[str]:
    out = []
    for ch in chips or []:
        ch = str(ch).strip().lower()
        if ch in CHIPS and ch not in out:
            out.append(ch)
    return out


def skip_job(job_id: str, reason: str = "", chips=None, trigger: str = "dashboard") -> dict:
    c = conn()
    j = c.execute("SELECT job_id, title, company, status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not j:
        return {"ok": False, "error": f"no job {job_id!r}"}
    reason = re.sub(r"\s+", " ", str(reason or "")).strip()[:200]
    chips = _clean_chips(chips)
    c.execute("UPDATE jobs SET status='skipped' WHERE job_id=?", (job_id,))
    cur = c.execute("INSERT INTO fit_feedback (job_id, title, company, reason, chips_json, created_at) VALUES (?,?,?,?,?,?)",
                    (job_id, j["title"], j["company"], reason, json.dumps(chips), now()))
    c.commit()
    try:
        from . import automation
        what = ", ".join(chips + ([reason] if reason else [])) or "no reason given"
        automation.log_run(automation.conn(), "fit_feedback", 1, None,
                           f"Not for me: {j['title']} @ {j['company']} - {what}"[:300], "ok", trigger)
    except Exception:
        pass
    return {"ok": True, "id": cur.lastrowid, "job_id": job_id, "title": j["title"], "chips": chips, "reason": reason}


def list_fit_feedback(limit: int = 50) -> list[dict]:
    c = conn()
    out = []
    for r in c.execute("SELECT * FROM fit_feedback ORDER BY id DESC LIMIT ?", (int(limit),)):
        d = dict(r)
        d["chips"] = json.loads(d.pop("chips_json") or "[]")
        out.append(d)
    return out


def restore_triage(job_id: str) -> dict:
    """Restore a title-triaged role without learning its off-target feedback again."""
    c = conn()
    rows = c.execute("SELECT id FROM fit_feedback WHERE job_id=? AND reason LIKE 'off-target title (triage): %'", (job_id,)).fetchall()
    if not rows:
        return {"ok": False, "error": f"no title-triage record for {job_id!r}"}
    c.execute("DELETE FROM fit_feedback WHERE job_id=? AND reason LIKE 'off-target title (triage): %'", (job_id,))
    c.execute("UPDATE jobs SET status='new' WHERE job_id=? AND status='skipped'", (job_id,))
    c.execute("DELETE FROM title_triage WHERE job_id=?", (job_id,))
    c.commit()
    return {"ok": True, "job_id": job_id, "restored": True}


def delete_fit_feedback(fid: int) -> dict:
    """Undo: forget the feedback and put the job back on the board (if it is still just 'skipped')."""
    c = conn()
    r = c.execute("SELECT job_id FROM fit_feedback WHERE id=?", (int(fid),)).fetchone()
    if not r:
        return {"ok": False, "error": f"no feedback #{fid}"}
    c.execute("DELETE FROM fit_feedback WHERE id=?", (int(fid),))
    still = c.execute("SELECT count(*) FROM fit_feedback WHERE job_id=?", (r["job_id"],)).fetchone()[0]
    if not still:
        c.execute("UPDATE jobs SET status='new' WHERE job_id=? AND status='skipped'", (r["job_id"],))
    c.commit()
    return {"ok": True, "id": int(fid), "job_id": r["job_id"], "restored": not still}


def summary_for_prompt(n: int = 20) -> str:
    """Compact lines for the AI reader: what the person said 'not for me' to, newest first."""
    lines = []
    for f in list_fit_feedback(n):
        why = " / ".join([x for x in [*f["chips"], f["reason"]] if x]) or "no reason given"
        lines.append(f"- User skipped: '{f['title']}' ({f['company'] or 'n/a'}) - {why}")
    return "\n".join(lines)


def _tokens(title: str) -> set:
    return {t for t in re.findall(r"[a-z0-9]+", (title or "").lower()) if t not in _STOP and len(t) > 1}


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def penalty(title: str, feedback=None) -> tuple[int, str]:
    """Rules-reader penalty for titles like ones skipped for a ROLE reason. (points, why)."""
    feedback = feedback if feedback is not None else list_fit_feedback(50)
    best, why = 0, ""
    for f in feedback:
        pts = max((TITLE_CHIPS.get(ch, 0) for ch in f["chips"]), default=0)
        if not pts or similarity(title, f["title"]) < 0.5:
            continue
        if pts > best:
            best = pts
            why = f"similar to '{f['title']}' you skipped ({', '.join(c for c in f['chips'] if c in TITLE_CHIPS)})"
    return min(best, 15), why
