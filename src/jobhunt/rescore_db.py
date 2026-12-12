#!/usr/bin/env python3
"""Rescore every job already in ~/.jobhunt/data/jobs.db with the current score.py.

Seed files hold the human/Claude advert reads, so changing the formula never reached rows
already on the board. This rebuilds each job from its DB row and re-applies reads from:
  1. the `reviews` table (job_id, likelihood, reason, haves, gaps) - written by `add`
  2. otherwise an earlier "read full advert" likelihood found in the row's reasons.
Status (applied/dead/...) is never touched here.

  python -m jobhunt.rescore_db                 # rescore all
  jobhunt review <job_id> <likelihood> "<reason>" [--gaps a;b] [--haves a;b]
"""
import json, os, re, sqlite3, sys, datetime

from . import score as scoremod

from . import paths


def conn():
    c = sqlite3.connect(str(paths.db_path()), timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS reviews (
        job_id TEXT PRIMARY KEY, likelihood INTEGER, reason TEXT,
        haves_json TEXT, gaps_json TEXT, reviewed TEXT)""")
    return c


def prior_read(row):
    """Likelihood from an earlier full-advert read, kept in reasons_json."""
    try:
        reasons = json.loads(row["reasons_json"] or "[]") or []
        bd = json.loads(row["breakdown_json"] or "{}") or {}
    except Exception:
        return None
    r0 = reasons[0] if reasons else ""
    if "auto-read (rules)" in r0 or "rules read of the full advert" in r0:
        return None   # a keyword guess is not a read - never let it survive as one (it once kept 90% scores alive)
    if "read full advert" in r0 and bd.get("likelihood") is not None:
        m = re.search(r"have: (.*?); gaps: (.*?) \(read full advert: (.*)\)$", r0)
        haves = [x.strip() for x in m.group(1).split(",")] if m else []
        gaps = [x.strip() for x in m.group(2).split(",")] if m and m.group(2) != "none obvious" else []
        return {"likelihood": bd["likelihood"], "reason": m.group(3) if m else "", "haves": haves, "gaps": gaps}
    return None


def rescore(c):
    prefs = scoremod.load_prefs()
    reviews = {r["job_id"]: r for r in c.execute("SELECT * FROM reviews")}
    n = 0
    for row in c.execute("SELECT * FROM jobs").fetchall():
        job = {k: row[k] for k in ("source", "title", "company", "location", "salary_min", "salary_max",
                                   "salary_text", "url", "description", "posted", "track")}
        job["remote"] = row["workstyle"]
        rv = reviews.get(row["job_id"])
        read = ({"likelihood": rv["likelihood"], "reason": rv["reason"],
                 "haves": json.loads(rv["haves_json"] or "[]"), "gaps": json.loads(rv["gaps_json"] or "[]")}
                if rv else prior_read(row))
        if read:
            job.update(likelihood_override=read["likelihood"], likelihood_reason=read["reason"],
                       likelihood_haves=read["haves"], likelihood_gaps=read["gaps"])
        s = scoremod.score_job(job, prefs)
        excluded = 1 if (row["excluded"] or s["excluded"]) else 0
        c.execute("UPDATE jobs SET score=?, breakdown_json=?, reasons_json=?, flags_json=?, excluded=? WHERE job_id=?",
                  (0 if excluded else s["score"], json.dumps(s["breakdown"]), json.dumps(s["reasons"]),
                   json.dumps(s["flags"]), excluded, row["job_id"]))
        n += 1
    c.commit()
    print(f"rescored {n} jobs")


def add(c, args):
    jid, like, reason = args[0], int(args[1]), args[2]
    opt = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in args[3:] if "=" in a}
    split = lambda v: [x.strip() for x in (v or "").split(";") if x.strip()]
    c.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)",
              (jid, like, reason, json.dumps(split(opt.get("--haves"))), json.dumps(split(opt.get("--gaps"))),
               datetime.date.today().isoformat()))
    c.commit()


if __name__ == "__main__":
    c = conn()
    if len(sys.argv) > 1 and sys.argv[1] == "add":
        add(c, sys.argv[2:])
    else:
        rescore(c)
