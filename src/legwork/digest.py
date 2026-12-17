"""Morning digest: the strong matches that were genuinely READ today.

A "real read" is a stored review (the advert was read in full, by the API/AI reader or by the browser
sweep) - a title-only score never counts, and a keyword-rules read is left out too. Roles you applied
to, skipped or marked not-for-me are never shown.

  new_matches(since=None, prefs=None) -> [job dict with likelihood/reason], best first
  summary(since=None, prefs=None)     -> {"matches": [...], "new_harvested", "newly_read", "strong", "unread", "since"}
"""
from __future__ import annotations

import datetime as dt

DEFAULTS = {"min_likelihood": 65}
HIDDEN = ("applied", "rejected", "skipped", "closed", "dead", "nolink", "flagged", "removed")


def min_likelihood(prefs=None) -> int:
    if prefs is None:
        try:
            from . import score
            prefs = score.load_prefs()
        except Exception:
            prefs = {}
    try:
        return int(((prefs or {}).get("digest") or {}).get("min_likelihood", DEFAULTS["min_likelihood"]))
    except (TypeError, ValueError):
        return DEFAULTS["min_likelihood"]


def start_of_today() -> dt.datetime:
    return dt.datetime.combine(dt.date.today(), dt.time.min)


def _conn():
    from . import advert_read
    return advert_read.conn()


def _read_rows(c, since: dt.datetime) -> list[dict]:
    """Every real read since `since`, with the job. API reads carry a timestamp (advert_reads.read_at);
    browser reads are plain reviews that only carry a date, so those compare by day."""
    day, stamp = since.date().isoformat(), since.isoformat()
    rows = c.execute(
        "SELECT j.job_id, j.title, j.company, j.location, j.url, j.score, j.status, j.excluded, "
        "r.likelihood, r.reason, a.method, a.read_at, r.reviewed "
        "FROM reviews r JOIN jobs j ON j.job_id=r.job_id LEFT JOIN advert_reads a ON a.job_id=r.job_id "
        "WHERE j.duplicate_of IS NULL AND "
        "((a.read_at IS NOT NULL AND a.read_at>=?) OR "
        "(r.reviewed>=? AND (a.read_at IS NULL OR a.read_at < ?)))",
        (stamp, day, stamp)).fetchall()
    out = []
    for row in rows:
        manual_is_newer = row["reviewed"] >= day and (row["read_at"] is None or row["read_at"] < stamp)
        if row["method"] != "auto-read:rules" or manual_is_newer:
            out.append(dict(row))
    return out


def _applied_ids(c) -> set:
    try:
        return {r[0] for r in c.execute("SELECT job_id FROM applications WHERE job_id IS NOT NULL")}
    except Exception:
        return set()


def _short(reason: str, n: int = 140) -> str:
    r = (reason or "").strip()
    if r.lower().startswith("auto-read"):          # strip the "auto-read (claude): " label
        r = r.split(":", 1)[1].strip() if ":" in r else r
    r = r.split(" [red flags")[0].strip()
    return r if len(r) <= n else r[:n - 1].rstrip() + "…"


def _calibrated(c, job_ids, prefs) -> dict:
    """{job_id: likelihood shown on the board} - the Track-record-adjusted read when available,
    so the digest/Today card and the board never show two different numbers for one role."""
    if c is None or not job_ids:
        return {}
    try:
        from . import score
        q = "SELECT * FROM jobs WHERE job_id IN (%s)" % ",".join("?" * len(job_ids))
        rows = [dict(r) for r in c.execute(q, list(job_ids)).fetchall()]
        out = {}
        for j in score.decorate_jobs(rows, prefs=prefs, conn=c, sort=False):
            adj = j.get("display_likelihood")   # set only for real reads that Track record adjusted
            if j.get("is_read") and adj is not None:
                out[j["job_id"]] = int(adj)
        return out
    except Exception:
        return {}


def _filter_matches(rows: list[dict], applied: set, bar: int, c=None, prefs=None) -> list[dict]:
    if prefs is None:
        try:
            from . import score
            prefs = score.load_prefs()
        except Exception:
            prefs = {}
    try:
        min_score = int(((prefs or {}).get("report") or {}).get("min_score_to_list", 45))
    except (TypeError, ValueError):
        min_score = 45
    shown = _calibrated(c, [r["job_id"] for r in rows if r.get("likelihood") is not None], prefs)
    out = []
    for r in rows:
        if r["excluded"] or (r["status"] or "new") in HIDDEN or r["job_id"] in applied:
            continue
        if r.get("score") is not None and int(r["score"]) < min_score:
            continue
        if r["likelihood"] is None:
            continue
        lk = int(shown.get(r["job_id"], r["likelihood"]))
        if lk < bar:
            continue
        out.append({"job_id": r["job_id"], "title": r["title"], "company": r["company"], "location": r["location"],
                    "url": r["url"], "likelihood": lk, "reason": _short(r["reason"]),
                    "read_at": r["read_at"] or r["reviewed"]})
    from . import score
    for match in out:
        match["likelihood_label"] = score.likelihood_label(match["likelihood"], True)
    out.sort(key=lambda m: (-m["likelihood"], m["title"] or ""))
    return out


def new_matches(since: dt.datetime | None = None, prefs=None, c=None) -> list[dict]:
    since = since or start_of_today()
    bar = min_likelihood(prefs)
    own = c is None
    if c is None:
        c = _conn()
    else:
        from . import advert_read
        advert_read.ensure_tables(c)
    try:
        applied = _applied_ids(c)
        return _filter_matches(_read_rows(c, since), applied, bar, c=c, prefs=prefs)
    finally:
        if own:
            c.close()


def summary(since: dt.datetime | None = None, prefs=None, c=None) -> dict:
    since = since or start_of_today()
    bar = min_likelihood(prefs)
    own = c is None
    if c is None:
        c = _conn()
    else:
        from . import advert_read
        advert_read.ensure_tables(c)
    try:
        rows = _read_rows(c, since)
        applied = _applied_ids(c)
        matches = _filter_matches(rows, applied, bar, c=c, prefs=prefs)
        harvested = c.execute("SELECT count(*) FROM jobs WHERE duplicate_of IS NULL AND substr(coalesce(first_seen,''),1,10)>=?",
                              (since.date().isoformat(),)).fetchone()[0]
        try:
            from . import advert_read
            unread = advert_read.coverage(prefs, c=c)["unread"]
        except Exception:
            unread = 0
        return {"matches": matches, "new_harvested": harvested, "newly_read": len(rows),
                "strong": len(matches), "unread": unread, "since": since.isoformat()}
    finally:
        if own:
            c.close()
