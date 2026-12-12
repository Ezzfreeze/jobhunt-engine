#!/usr/bin/env python3
"""Merge full-advert reviews into the seed: liveness + real likelihood.

Claude opens each job page (browser), reads the full description, checks whether
the advert is still live, and judges likelihood vs the profile. It writes a review
file (JSON list), one entry per job:

  {"job_id": "...", "expired": false, "likelihood": 74,
   "reason": "SSSTS + site audits + contractor mgmt match; no social-housing yet",
   "haves": ["SSSTS", "site audits"], "gaps": ["social housing"],
   "requirements": "short summary of what the advert asks for"}

  python scrape/enrich.py data/review_<date>.json --seed data/seed_<date>.json
then rescore:  python scrape/run_daily.py --seed-only data/seed_<date>.json

The requirements summary is stored as the job's description so future keyword
scoring also has real text to work with.
"""
import json, os, sys, argparse, datetime

sys.path.insert(0, os.path.dirname(__file__))
import db as dbmod


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("review")
    ap.add_argument("--seed", required=True)
    args = ap.parse_args()

    with open(args.review, encoding="utf-8") as f:
        reviews = {(r.get("job_id") or r.get("url")): r for r in json.load(f)}
    with open(args.seed, encoding="utf-8") as f:
        seed = json.load(f)

    conn = dbmod.init_db()
    url_by_id = {r["job_id"]: r["url"] for r in conn.execute("SELECT job_id, url FROM jobs")}
    by_url = {(j.get("url") or "").strip().lower(): j for j in seed}

    today = datetime.date.today().isoformat()
    hit = dead = 0
    for jid, r in reviews.items():
        u = r.get("url") or url_by_id.get(jid) or ""
        j = by_url.get(u.strip().lower())
        if j is None:
            print("  ! not in seed:", jid); continue
        hit += 1
        j["expired"] = bool(r.get("expired"))
        dead += j["expired"]
        if r.get("skip_reason"):
            j["skip_reason"] = r["skip_reason"]
        if r.get("likelihood") is not None:
            j["likelihood_override"] = int(r["likelihood"])
            j["likelihood_reason"] = r.get("reason", "")
            j["likelihood_haves"] = r.get("haves") or []
            j["likelihood_gaps"] = r.get("gaps") or []
        if r.get("requirements"):
            j["description"] = r["requirements"]
        j["reviewed"] = today

    with open(args.seed, "w", encoding="utf-8") as f:
        json.dump(seed, f, indent=2, ensure_ascii=False)
    print(f"enriched {hit} jobs ({dead} expired) -> {args.seed}")


if __name__ == "__main__":
    main()
