#!/usr/bin/env python3
"""Legwork daily orchestrator.

  legwork run                         # harvest (JobSpy when opted in) + score + report
  legwork run --no-harvest            # re-score what is already there
  legwork run --seed my_jobs.json     # also ingest a hand/web-built seed
  legwork run --seed-only my_jobs.json  # score ONLY the seed file

Pulls from configured sources (Adzuna/Reed/GOV via sources.py when keys are set),
merges an optional seed file, dedupes, scores, upserts to the DB, and writes the
daily report (Markdown + HTML) to ~/.legwork/reports/.
"""
import os, sys, json, argparse, datetime, glob

from . import score as scoremod
from . import db as dbmod
from . import report as reportmod
from . import paths


def load_seed(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else data.get("jobs", [])


def pull_sources(prefs):
    jobs = []
    try:
        from . import sources  # optional; present once API adapters are added
    except Exception:
        return jobs
    for name, cfg in prefs.get("sources", {}).items():
        if not cfg.get("enabled"):
            continue
        fn = getattr(sources, f"fetch_{name}", None)
        if not fn:
            continue
        try:
            got = fn(prefs, cfg) or []
            print(f"  source {name}: {len(got)} jobs")
            jobs.extend(got)
        except Exception as e:
            print(f"  source {name}: ERROR {e}")
    return jobs


def dedupe(jobs):
    seen, out = set(), []
    for j in jobs:
        key = (j.get("url") or "").strip().lower() or (str(j.get("title", "")) + "|" + str(j.get("company", ""))).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(j)
    return out


def imap_alerts_inbox(prefs, trigger="schedule"):
    """Run the IMAP alert sweep when it is on and the password is set. Never raises.

    Returns its run summary (with the seed path) when roles were imported, else None. ``score`` is
    False here: the caller already has the run open, so the alert roles are scored by THIS run."""
    try:
        from . import imap_alerts
        cfg = imap_alerts.config(prefs)
        if not (cfg.get("enabled") and imap_alerts.password_from_env()):
            return None
        res = imap_alerts.run(prefs, trigger=trigger, score=False)
        print(f"  imap alerts: {res['jobs']} role(s) from {res['emails']} email(s)"
              + (f" - {res['note']}" if res.get("note") else ""))
        return res if res.get("seed") else None
    except Exception as e:
        print(f"  imap alerts: skipped ({e})")
        try:
            from . import automation
            c = automation.conn()
            automation.log_run(c, "imap_alerts", None, None, f"failed: {e}", status="warn", trigger=trigger)
            c.commit()
        except Exception:
            pass
        return None


def detect_application_confirmations(prefs, trigger="schedule"):
    """Run the read-only confirmation sweep when IMAP is configured. Never breaks the daily run."""
    try:
        from . import imap_alerts, confirmations
        cfg = imap_alerts.config(prefs)
        if not (cfg.get("enabled") and cfg.get("imap_user") and imap_alerts.password_from_env()):
            return None
        res = confirmations.scan_imap(days=14, prefs=prefs, trigger=trigger)
        print(f"  application confirmations: {res.get('found', 0)} found, {res.get('new', 0)} applied"
              + (f" - {res.get('note')}" if res.get("note") else ""))
        return res
    except Exception as exc:
        print(f"  application confirmations: skipped ({exc})")
        try:
            from . import automation
            automation.log_run(automation.conn(), "apply_detect", None, None,
                               f"failed: {exc}"[:160], status="warn", trigger=trigger)
        except Exception:
            pass
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="legwork run")
    ap.add_argument("--seed", help="extra jobs JSON to merge with source pulls")
    ap.add_argument("--seed-only", help="score ONLY this seed file (skip API sources)")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    args = ap.parse_args(argv)
    return run(seed=args.seed, seed_only=args.seed_only, date=args.date)


def run(seed=None, seed_only=None, date=None, auto_read=None, trigger="schedule"):
    """Score + store + report. Returns a summary dict (also printed)."""
    date = date or datetime.date.today().isoformat()

    class args:  # keep the original body readable
        pass
    args.seed, args.seed_only, args.date = seed, seed_only, date

    prefs = scoremod.load_prefs()
    conn = dbmod.init_db()
    detect_application_confirmations(prefs, trigger=trigger)

    raw = []
    if args.seed_only:
        raw = load_seed(args.seed_only)
        print(f"seed-only: {len(raw)} jobs from {args.seed_only}")
    else:
        raw = pull_sources(prefs)
        seed = load_seed(args.seed)
        if seed:
            print(f"seed: +{len(seed)} jobs from {args.seed}")
        raw += seed

    raw = dedupe(raw)
    used_seed_fallback = False
    if not raw and not args.seed_only:
        # Daily/unattended fallback: no live sources yet -> rescore the newest seed
        seeds = sorted(glob.glob(str(paths.data_dir() / "seed_*.json")), key=os.path.getmtime)
        if seeds:
            used_seed_fallback = True
            print(f"no live sources -> falling back to newest seed {os.path.basename(seeds[-1])}")
            raw = dedupe(load_seed(seeds[-1]))
    if not args.seed_only:
        # Job-alert emails over IMAP (one folder, read-only, no AI). Runs after harvest and never
        # raises: a mailbox problem is a warn note, not a broken daily run. Its seed is folded into
        # this run so the alert roles are scored together with everything else.
        alert_seed = imap_alerts_inbox(prefs, trigger=trigger)
        if alert_seed:
            raw += load_seed(alert_seed.get("seed"))
            raw = dedupe(raw)
    if not raw and not conn.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
        print("No jobs gathered yet. Turn JobSpy on (`legwork sources jobspy on`), add a job board "
              "(`legwork sources add-portal`), or pass --seed <file.json>.")
        return {"scored": 0, "new": 0, "listed": 0, "report": None}

    scored = scoremod.score_all(raw, prefs)
    new_count = 0
    for j in scored:
        if dbmod.upsert_job(conn, j):
            new_count += 1
    conn.commit()
    try:        # same role from several sources -> one visible row (nothing is deleted)
        from . import dupes
        rep = dupes.apply(conn)
        if rep["hidden"]:
            print(f"  duplicates: {rep['hidden']} extra listing(s) folded into {len(rep['groups'])} role(s)")
    except Exception as e:
        print(f"  duplicates: skipped ({e})")

    # The DB is the source of truth: tie applications to board rows, then rescore every row with
    # the stored advert reads (seed files lack them) and report from the DB, hiding
    # applied/dead/skipped jobs.
    import json as _json
    from . import reconcile, rescore_db
    reconcile.main()
    rescore_db.rescore(rescore_db.conn())
    # Read the full advert for every role that could reach the board (filters first, budgeted),
    # so the report and board rank on what the adverts actually ask for - not the titles.
    read = None
    if auto_read is not False:
        from . import advert_read
        if auto_read or advert_read.auto_enabled(prefs):
            read = advert_read.auto_after_run(prefs) if auto_read is None else advert_read.run(prefs=prefs, trigger="after run")
    rows = conn.execute("SELECT * FROM jobs WHERE excluded=0 AND duplicate_of IS NULL AND score>=? AND coalesce(status,'new') NOT IN "
                        "('applied','rejected','skipped','closed','dead','nolink','flagged','removed') ORDER BY score DESC",
                        (prefs["report"]["min_score_to_list"],)).fetchall()
    scored = []
    for r in rows:
        j = dict(r)
        for k in ("breakdown", "reasons", "flags"):
            try:
                j[k] = _json.loads(j.get(k + "_json") or "null")
            except Exception:
                j[k] = None
            if j[k] is None:
                j[k] = {} if k == "breakdown" else []
        j["excluded"] = False
        j["workstyle"] = j.get("workstyle") or "unknown"
        scored.append(j)

    try:
        from . import advert_read
        from . import score as _score
        from . import track_record
        track_record.load_model(conn, prefs=prefs)
        reads = advert_read.read_states(conn, [j["job_id"] for j in scored])
        for job in scored:
            job["is_read"] = reads.get(job["job_id"]) == "read" and _score.advert_is_read(job)
        scored = _score.decorate_jobs(scored, prefs=prefs, conn=conn, reads=reads)
    except Exception:
        from . import score as _score
        scored = _score.decorate_jobs(scored, prefs=prefs)
    md_path, html_path = reportmod.generate(scored, prefs, args.date)
    listed = [j for j in scored if not j["excluded"] and j["score"] >= prefs["report"]["min_score_to_list"]]
    listed = _score.sort_by_likelihood(listed)
    print(f"\nScored {len(scored)} ({new_count} new) · {len(listed)} above bar")
    print(f"Report:  {os.path.abspath(html_path)}")
    print(f"         {os.path.abspath(md_path)}")
    print("\nTop picks:")
    for i, j in enumerate(listed[: prefs['report']['top_n']], 1):
        factors = _score.ranking_factors(j)
        factor_text = (f"fit {factors['fit']} · pay {factors['money']} · loc {factors['location']} · "
                       f"speed {factors['speed']} · track {factors['track_bonus']}")
        print(f"  {i:2}. {j.get('likelihood_label') or '—':>12} {j['track'][:5]:5} {str(j.get('title'))[:44]:44} "
              f"{j.get('salary_text') or ''}  [ranking factors: {factor_text}]")
    try:
        from . import track_record
        track_record.load_model(conn, prefs=prefs)
    except Exception as e:
        print(f"Track-record refresh skipped: {e}")
    if not args.seed_only:
        try:
            from . import automation
            status = "warn" if used_seed_fallback else "ok"
            note = (f"No live sources - rescored old seed · {len(listed)} above bar"
                    if used_seed_fallback else f"{len(listed)} above bar")
            automation.log_run(automation.conn(), "daily_scan", len(scored), new_count, note,
                               status=status, trigger=trigger)
        except Exception:
            pass
    return {"scored": len(scored), "new": new_count, "listed": len(listed), "report": os.path.abspath(html_path),
            "advert_read": read}


if __name__ == "__main__":
    main()
