#!/usr/bin/env python3
"""Batch-build tailored CVs (docx + pdf) for board jobs, filtered by source.

  python apply/build_all_cvs.py                         # Indeed jobs (indeed-browser + email-alert)
  python apply/build_all_cvs.py --sources reed          # just Reed
  python apply/build_all_cvs.py --all                   # every non-excluded board job
Each CV is tailored by track (headline / skills / experience) and lands in apply/cv/.
Once the files exist, the dashboard shows the 'Tailored CV' thumbnail on those cards.
"""
import sys, os, argparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrape"))
sys.path.insert(0, os.path.dirname(__file__))
import db as dbmod
import score as scoremod
import build_analyst_cv as cvmod


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default="indeed-browser,email-alert")
    ap.add_argument("--min-score", type=int, default=None)
    ap.add_argument("--all", action="store_true", help="every non-excluded job, any source/score")
    args = ap.parse_args()

    prefs = scoremod.load_prefs()
    bar = 0 if args.all else (args.min_score if args.min_score is not None else prefs["report"]["min_score_to_list"])
    srcs = None if args.all else {s.strip() for s in args.sources.split(",")}

    conn = dbmod.init_db()
    rows = conn.execute("SELECT * FROM jobs WHERE excluded=0 AND score>=? ORDER BY score DESC", (bar,)).fetchall()

    built = skipped = 0
    for r in rows:
        j = dict(r)
        if srcs is not None and (j.get("source") or "") not in srcs:
            skipped += 1
            continue
        out = cvmod.build(j)
        built += 1
        print(f"  [{j['score']:>3}] {str(j.get('track'))[:5]:5} {str(j.get('title'))[:40]:40} @ {str(j.get('company'))[:18]:18} -> {os.path.basename(out['pdf'])}")
    print(f"\nBuilt {built} tailored CVs (docx + pdf) in apply/cv/  (skipped {skipped} other-source jobs).")


if __name__ == "__main__":
    main()
