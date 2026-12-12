#!/usr/bin/env python3
"""Tie the applications log to board rows, and set jobs.status from it.

Applications are often logged by hand with their own id (e.g. 'reed-12345678',
'acme-0001') while the same advert sits on the board under a hashed job_id, so the
card showed as un-applied. Match on job_id -> url / Reed id / Indeed jk -> title+company,
then repoint the application at the board row.

jobs.status values used by the board:
  new | applied (any live application stage) | rejected | skipped | closed | dead | nolink
Usage: python scrape/reconcile.py [--dry]
"""
import re, sqlite3, sys, os

DB = os.path.join(os.path.dirname(__file__), "..", "data", "jobs.db")
LIVE_STAGES = {"applied", "prepared", "screening", "assessment", "interview", "offer"}
STAGE_TO_STATUS = {**{s: "applied" for s in LIVE_STAGES}, "rejected": "rejected",
                   "skipped": "skipped", "closed": "closed", "withdrawn": "skipped"}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def key_ids(url):
    """Stable advert ids pulled from a URL: Reed numeric id, Indeed jk, LinkedIn view id."""
    u = url or ""
    out = set()
    for pat, tag in ((r"reed\.co\.uk/jobs/[^/]+/(\d{6,})", "reed"), (r"[?&]jk=([0-9a-f]{16})", "jk"),
                     (r"linkedin\.com/jobs/view/(\d+)", "li")):
        m = re.search(pat, u)
        if m:
            out.add(f"{tag}:{m.group(1)}")
    return out


def id_from_appid(app_job_id):
    s = app_job_id or ""
    m = re.match(r"(reed|indeed|li)-([0-9a-f]+)$", s)
    if not m:
        return set()
    tag = {"indeed": "jk"}.get(m.group(1), m.group(1))
    return {f"{tag}:{m.group(2)}"}


def main(dry=False):
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    jobs = [dict(r) for r in c.execute("SELECT job_id, title, company, url, status FROM jobs")]
    by_id = {j["job_id"]: j for j in jobs}
    by_key, by_tc, by_t = {}, {}, {}
    for j in jobs:
        for k in key_ids(j["url"]):
            by_key.setdefault(k, j)
        by_tc.setdefault(norm(j["title"]) + "|" + norm(j["company"])[:8], j)
        by_t.setdefault(norm(j["title"]), []).append(j)

    changes = []
    apps = [dict(r) for r in c.execute("SELECT * FROM applications ORDER BY app_id")]
    for a in apps:
        hit = by_id.get(a["job_id"])
        if not hit:
            for k in key_ids(a["url"]) | id_from_appid(a["job_id"]):
                if k in by_key:
                    hit = by_key[k]; break
        if not hit:
            hit = by_tc.get(norm(a["title"]) + "|" + norm(a["company"])[:8])
        if not hit:
            cands = [j for j in by_t.get(norm(a["title"]), [])
                     if norm(a["company"])[:5] and norm(a["company"])[:5] in norm(j["company"])]
            hit = cands[0] if len(cands) == 1 else None
        if not hit:
            continue
        if a["job_id"] != hit["job_id"]:
            changes.append(f"app {a['app_id']} {a['title'][:40]!r}: {a['job_id']} -> {hit['job_id']}")
            if not dry:
                c.execute("UPDATE applications SET job_id=? WHERE app_id=?", (hit["job_id"], a["app_id"]))
        a["job_id"] = hit["job_id"]

    # latest application per job decides the status (a later 'rejected' beats 'applied')
    latest = {}
    for a in apps:
        if a["job_id"] in by_id:
            latest[a["job_id"]] = a["stage"]
    for jid, stage in latest.items():
        st = STAGE_TO_STATUS.get((stage or "").lower(), "applied")
        if by_id[jid]["status"] != st:
            changes.append(f"job {jid} {by_id[jid]['title'][:40]!r}: status {by_id[jid]['status']} -> {st}")
            if not dry:
                c.execute("UPDATE jobs SET status=? WHERE job_id=?", (st, jid))
    if not dry:
        c.commit()
    print("\n".join(changes) or "nothing to change")
    unmatched = [a for a in apps if a["job_id"] not in by_id]
    print(f"\n{len(apps)} applications, {len(unmatched)} not on the board:",
          ", ".join(f"{a['title'][:30]} ({a['stage']})" for a in unmatched))


if __name__ == "__main__":
    main(dry="--dry" in sys.argv)
