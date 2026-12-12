#!/usr/bin/env python3
"""JobHunt daily orchestrator.

  python run_daily.py                       # pull enabled API sources, score, report
  python run_daily.py --seed data/seed_2026-12-02.json   # also ingest a hand/web-built seed
  python run_daily.py --seed-only data/seed_2026-12-02.json  # score ONLY the seed file

Pulls from configured sources (Adzuna/Reed/GOV via sources.py when keys are set),
merges an optional seed file, dedupes, scores, upserts to the DB, and writes the
daily report (Markdown + HTML) to reports/.
"""
import os, sys, json, argparse, datetime, glob

sys.path.insert(0, os.path.dirname(__file__))
import score as scoremod
import db as dbmod
import report as reportmod


def load_seed(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else data.get("jobs", [])


def pull_sources(prefs):
    jobs = []
    try:
        import sources  # optional; present once API adapters are added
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", help="extra jobs JSON to merge with source pulls")
    ap.add_argument("--seed-only", help="score ONLY this seed file (skip API sources)")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    args = ap.parse_args()

    prefs = scoremod.load_prefs()
    conn = dbmod.init_db()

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
    if not raw and not args.seed_only:
        # Daily/unattended fallback: no live sources yet -> rescore the newest seed
        seeds = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "..", "data", "seed_*.json")))
        if seeds:
            print(f"no live sources -> falling back to newest seed {os.path.basename(seeds[-1])}")
            raw = dedupe(load_seed(seeds[-1]))
    if not raw:
        print("No jobs gathered. Add Adzuna/Reed keys in preferences.json, harvest Indeed, or pass --seed.")
        return

    scored = scoremod.score_all(raw, prefs)
    new_count = 0
    for j in scored:
        if dbmod.upsert_job(conn, j):
            new_count += 1
    conn.commit()

    # The DB is the source of truth: tie applications to board rows, then rescore every row with
    # the stored advert reads (seed files lack them) and report from the DB, hiding
    # applied/dead/skipped jobs.
    import reconcile, rescore_db, json as _json
    reconcile.main()
    rescore_db.rescore(rescore_db.conn())
    rows = conn.execute("SELECT * FROM jobs WHERE excluded=0 AND coalesce(status,'new') NOT IN "
                        "('applied','rejected','skipped','closed','dead','nolink') ORDER BY score DESC").fetchall()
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

    md_path, html_path = reportmod.generate(scored, prefs, args.date)
    listed = [j for j in scored if not j["excluded"] and j["score"] >= prefs["report"]["min_score_to_list"]]
    print(f"\nScored {len(scored)} ({new_count} new) · {len(listed)} above bar")
    print(f"Report:  {os.path.abspath(html_path)}")
    print(f"         {os.path.abspath(md_path)}")
    print("\nTop picks:")
    for i, j in enumerate(listed[: prefs['report']['top_n']], 1):
        print(f"  {i:2}. [{j['score']}] {j['track'][:5]:5} {str(j.get('title'))[:44]:44} {j.get('salary_text') or ''}")


if __name__ == "__main__":
    main()
