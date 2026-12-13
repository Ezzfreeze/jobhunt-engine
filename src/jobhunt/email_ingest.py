#!/usr/bin/env python3
"""Ingest roles from the job-ALERT emails already arriving in the inbox (FREE).

Indeed / LinkedIn / Reed / CV-Library all email job alerts the user set up. Those
are a free, curated, daily feed — no API, no scraping. Claude reads them via the
Gmail connector (in-session), extracts the roles, and this module normalises +
merges them into the day's seed for scoring.

Flow:
  1. Claude searches Gmail for recent alert emails and extracts their roles into a
     raw file, one role per line:   title :: company :: location :: salary :: url
  2. `python -m jobhunt.email_ingest ingest data/raw_email.txt --source indeed-alert \
         --seed data/seed_<date>.json`
  3. `jobhunt run --seed-only data/seed_<date>.json`

Track is left blank so the scorer auto-classifies (dream vs stop-gap).
"""
import json, os, sys, argparse, re


# sender domain -> source label (the label drives the Jobs page "source" column)
ALERT_SENDERS = (
    ("civilservicejobs.service.gov.uk", "civilservice-alert"), ("civilservice.gov.uk", "civilservice-alert"),
    ("totaljobs.com", "totaljobs-alert"),
    ("cv-library.co.uk", "cvlibrary-alert"), ("cvlibrary.co.uk", "cvlibrary-alert"),
    ("charityjob.co.uk", "charityjob-alert"),
    ("jobs.ac.uk", "jobsacuk-alert"),
    ("linkedin.com", "linkedin-alert"), ("indeed.com", "indeed-alert"), ("indeed.co.uk", "indeed-alert"),
    ("reed.co.uk", "reed-alert"),
)
ALERT_LABELS = {lab for _, lab in ALERT_SENDERS} | {"email-alert"}


def source_for_sender(sender):
    """'Jobs Alert <alerts@mail.totaljobs.com>' -> 'totaljobs-alert'; unknown senders -> 'email-alert'."""
    m = re.search(r"@([A-Za-z0-9.\-]+)", sender or "")
    host = (m.group(1) if m else (sender or "")).lower().strip(" <>")
    for dom, label in ALERT_SENDERS:
        if host == dom or host.endswith("." + dom):
            return label
    return "email-alert"


def parse_lines(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line or "::" not in line:
            continue
        parts = [p.strip() for p in re.split(r"\s*::\s*", line)]
        parts += [""] * (5 - len(parts))
        title, company, location, salary, url = parts[:5]
        rows.append({"title": title, "company": company, "location": location,
                     "salary": salary, "url": url})
    return rows


def normalize(rows, source="email-alert"):
    out = []
    for it in rows:
        url = (it.get("url") or "").strip()
        title = (it.get("title") or "").strip()
        if not title or not url:
            continue
        loc = it.get("location") or ""
        low = (title + " " + loc).lower()
        ws = "remote" if "remote" in low else ("hybrid" if "hybrid" in low else None)
        sal = " ".join((it.get("salary") or "").replace("::", " ").split()).strip(" :") or None
        out.append({
            "source": source, "title": title, "company": it.get("company") or "",
            "location": loc, "remote": ws, "salary_text": sal, "url": url,
            "description": "", "posted": "",
        })
    return out


def merge_seed(path, new_items):
    existing = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    def ident(j):  # same title+company+location = same role
        return tuple((j.get(f) or "").strip().lower() for f in ("title", "company", "location"))
    seen = {(j.get("url") or "").strip().lower() for j in existing}
    seen_id = {ident(j) for j in existing}
    added = 0
    for j in new_items:
        k = (j.get("url") or "").strip().lower()
        if k and k not in seen and ident(j) not in seen_id:
            existing.append(j); seen.add(k); seen_id.add(ident(j)); added += 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2, ensure_ascii=False)
    return added, len(existing)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["ingest"])
    ap.add_argument("rawfile")
    ap.add_argument("--source", default="email-alert")
    ap.add_argument("--from", dest="sender", help="the alert's sender address; picks the source label")
    ap.add_argument("--seed", required=True)
    args = ap.parse_args()
    if args.sender and args.source == "email-alert":
        args.source = source_for_sender(args.sender)
    with open(args.rawfile, "r", encoding="utf-8") as f:
        rows = parse_lines(f.read())
    norm = normalize(rows, args.source)
    added, total = merge_seed(args.seed, norm)
    print(f"ingested {len(norm)} alert roles ({added} new) -> {args.seed} (now {total})")


if __name__ == "__main__":
    main()
