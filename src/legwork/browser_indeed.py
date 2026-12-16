#!/usr/bin/env python3
"""Browser route for Indeed (and other bot-walled boards).

Indeed has no usable public API, so this uses your REAL logged-in Chrome (via the
claude-in-chrome extension, driven by Claude on demand) rather than a headless
scraper. It works where WebFetch/headless gets a 403/CAPTCHA, because it's your
own browser session.

Flow (Claude runs this on request):
  1. `python -m legwork.browser_indeed urls`   -> the Indeed search URLs to open
  2. Claude opens each URL in your Chrome and runs INDEED_EXTRACTOR_JS in the page.
     The extractor returns ONE LINE PER ROLE, pipe-delimited:
        jk :: title :: company :: location :: salary :: date
     (No URLs/query-strings are returned over the browser channel — the harness
      blocks those — so we return the job key `jk` and rebuild the URL here.)
     Claude saves that text to data/raw_indeed_<track>.txt
  3. `python -m legwork.browser_indeed ingest data/raw_indeed_dream.txt --track dream \
         --seed data/seed_<date>.json`
  4. `jobhunt run --seed-only data/seed_<date>.json`  -> rescored report

On-demand (not a cron): needs a live browser session, may hit a CAPTCHA, stays
within your own browsing — no headless evasion.
"""
import json, os, re, sys, argparse, urllib.parse

# In-page extractor. Returns pipe-delimited lines (filter-safe: no URLs).
INDEED_EXTRACTOR_JS = r"""
(() => {
  const out = [], seen = new Set();
  // 2026-12: Indeed moved titles h2 -> h3 and dropped job_seen_beacon; anchor on a[data-jk] instead.
  const pick = (el, sels) => { for (const s of sels){ const n = el.querySelector(s); if (n && n.textContent.trim()) return n.textContent.trim(); } return ''; };
  document.querySelectorAll('a[data-jk]').forEach(a => {
    const card = a.closest('div.job_seen_beacon, div.cardOutline, td.resultContent, li') || a.parentElement;
    const jk = a.getAttribute('data-jk');
    const title = (a.querySelector('span[title]') || a).textContent.trim();
    if (!title) return;
    const key = jk || title; if (seen.has(key)) return; seen.add(key);
    out.push([ jk||'', title,
      pick(card, ['[data-testid="company-name"]','span.companyName']),
      pick(card, ['[data-testid="text-location"]','div.companyLocation']),
      pick(card, ['[data-testid="attribute_snippet_testid"]','.salary-snippet-container','.metadata.salary-snippet-container']),
      pick(card, ['span.date','[data-testid="myJobsStateDate"]','.date']) ].join(' :: '));
  });
  return out.join('\n');
})()
"""

PLACEHOLDER_JK = {"abcdef0123456789"}  # Indeed demo/sponsored placeholder card


def build_url(q, l="", radius=25, fromage=7, sort="date", domain="uk.indeed.com"):
    params = {"q": q, "sort": sort, "fromage": str(fromage)}
    if l:
        params["l"] = l
        if l.lower() != "remote":
            params["radius"] = str(radius)
    return f"https://{domain}/jobs?" + urllib.parse.urlencode(params)


def search_urls(prefs=None):
    if prefs is None:
        from . import score
        prefs = score.load_prefs()
    town = prefs["location"].get("search_town", "London")
    searches = [(t, q, "Remote" if mode == "remote" else town)
                for t, q, mode in prefs.get("harvest", {}).get("searches", [])]
    return [{"track": t, "q": q, "l": l, "url": build_url(q, l)} for t, q, l in searches]


def parse_delimited(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line or " :: " not in line:
            continue
        parts = [p.strip() for p in line.split(" :: ")]
        parts += [""] * (6 - len(parts))
        jk, title, company, location, salary, date = parts[:6]
        rows.append({"jk": jk, "title": title, "company": company,
                     "location": location, "salary": salary, "date": date})
    return rows


def normalize(rows, track, source="indeed-browser"):
    out = []
    for it in rows:
        jk = (it.get("jk") or "").strip()
        title = it.get("title")
        if not jk or jk in PLACEHOLDER_JK or not title:
            continue
        loc = it.get("location") or ""
        low = (title + " " + loc).lower()
        ws = "remote" if "remote" in low else ("hybrid" if "hybrid" in low else None)
        sal = " ".join((it.get("salary") or "").replace("::", " ").split()).strip(" :") or None
        # Reed needs /jobs/<title-slug>/<id>; /jobs/<id> alone 404s even for live jobs.
        slug = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-") or "job"
        url = (f"https://www.reed.co.uk/jobs/{slug}/{jk}" if source == "reed"
               else f"https://uk.indeed.com/viewjob?jk={jk}")
        out.append({
            "source": source, "track": track, "title": title,
            "company": it.get("company") or "", "location": loc, "remote": ws,
            "salary_text": sal, "url": url,
            "description": "", "posted": it.get("date") or "",
        })
    return out


def merge_seed(path, new_items):
    existing = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    def ident(j):  # same title+company+location = same role (catches Indeed placeholder dup cards)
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
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("urls")
    sub.add_parser("js")
    pi = sub.add_parser("ingest")
    pi.add_argument("rawfile")
    pi.add_argument("--track", default="dream", choices=["dream", "stopgap"])
    pi.add_argument("--seed", required=True)
    pi.add_argument("--source", default="indeed-browser")
    args = ap.parse_args()

    if args.cmd == "urls":
        print(json.dumps(search_urls(), indent=2))
    elif args.cmd == "js":
        print(INDEED_EXTRACTOR_JS)
    elif args.cmd == "ingest":
        with open(args.rawfile, "r", encoding="utf-8") as f:
            rows = parse_delimited(f.read())
        norm = normalize(rows, args.track, args.source)
        added, total = merge_seed(args.seed, norm)
        print(f"ingested {len(norm)} Indeed roles ({added} new) -> {args.seed} (now {total})")


if __name__ == "__main__":
    main()
