#!/usr/bin/env python3
"""Batch-build tailored CVs (docx + pdf) for board jobs, filtered by source.

  python -m legwork.cv_batch                         # Indeed jobs (indeed-browser + email-alert)
  python -m legwork.cv_batch --sources reed          # just Reed
  python -m legwork.cv_batch --all                   # every non-excluded board job
Each CV is tailored by track (headline / skills / experience) and lands in ~/.legwork/cv/.
Once the files exist, the dashboard shows the 'Tailored CV' thumbnail on those cards.
"""
import sys, os, argparse

from . import db as dbmod
from . import score as scoremod
from . import cvbuild as cvmod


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
    rows = conn.execute("SELECT * FROM jobs WHERE excluded=0 AND duplicate_of IS NULL AND score>=? ORDER BY score DESC", (bar,)).fetchall()
    from . import score
    from . import advert_read, track_record
    track_record.load_model(conn, prefs=prefs)
    reads = advert_read.read_states(conn, [r["job_id"] for r in rows])
    reads = {row["job_id"]: ("read" if reads.get(row["job_id"]) == "read" and score.advert_is_read(dict(row))
                              else reads.get(row["job_id"])) for row in rows}
    jobs = score.decorate_jobs([dict(r) for r in rows], prefs=prefs, conn=conn, reads=reads)

    built = skipped = 0
    for j in jobs:
        if srcs is not None and (j.get("source") or "") not in srcs:
            skipped += 1
            continue
        out = cvmod.build(j)
        built += 1
        print(f"  {j.get('likelihood_label', '—'):>12} {str(j.get('track'))[:5]:5} {str(j.get('title'))[:40]:40} @ {str(j.get('company'))[:18]:18} -> {os.path.basename(out['pdf'])}")
    print(f"\nBuilt {built} tailored CVs (docx + pdf) in ~/.legwork/cv/  (skipped {skipped} other-source jobs).")


if __name__ == "__main__":
    main()
