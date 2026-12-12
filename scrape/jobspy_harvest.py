"""Harvest fresh jobs with JobSpy (Indeed + LinkedIn, no API keys) into a seed file.

    python scrape/jobspy_harvest.py               # last 48h -> data/seed_jobspy_<date>.json
    python scrape/jobspy_harvest.py --hours 72 --per 25

Output rows match the seed format run_daily.py expects (source, track, title, company,
location, remote, salary_min, salary_text, url, description, posted). Scoring/likelihood
is left to score.py; reading adverts properly is still Claude's job (enrich/rescore_db).
Pace is gentle on purpose (sequential searches, small result counts) to avoid blocks.
"""
import argparse, datetime as dt, json, os, re, sys, time

# scrape/queue.py shadows stdlib `queue` (urllib3 needs it) -> drop this dir from the path for the import
_here = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != _here]
from jobspy import scrape_jobs  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.append(_here)  # after the jobspy import: now safe to import our own modules
import score  # noqa: E402

EXCLUDE_TITLE = re.compile(
    r"\b(apprentice|apprenticeship|intern|internship|graduate scheme|trainee|nurse|"
    r"care assistant|carer|teacher|solicitor|paralegal|accountant|driver)\b", re.I)


def _plan(prefs):
    """Searches + local area come from preferences.json -> harvest / location."""
    loc = prefs["location"]
    town = loc.get("search_town", "London")
    local = f"{town}, {loc['search_county']}" if loc.get("search_county") else town
    radius = loc.get("search_radius_miles", 30)
    excl = [e.lower() for e in prefs["scoring"].get("employer_exclude", [])]
    return prefs.get("harvest", {}).get("searches", []), local, radius, excl


def _salary(row):
    lo, hi, iv = row.get("min_amount"), row.get("max_amount"), (row.get("interval") or "")
    if lo is None or lo != lo:  # None/NaN
        return None, ""
    mult = {"yearly": 1, "monthly": 12, "weekly": 52, "daily": 230, "hourly": 1950}.get(str(iv).lower(), 1)
    text = f"£{lo:,.0f}" + (f"-£{hi:,.0f}" if hi and hi == hi and hi != lo else "") + (f" {iv}" if iv else "")
    return int(lo * mult), text


def _clean(v):
    return "" if v is None or (isinstance(v, float) and v != v) else str(v)


def harvest(hours, per, sites, prefs=None):
    prefs = prefs or score.load_prefs()
    searches, LOCAL, RADIUS, excl = _plan(prefs)
    out, seen, log = [], set(), []
    for track, term, mode in searches:
        kw = dict(site_name=sites, search_term=term, results_wanted=per, hours_old=hours,
                  country_indeed="UK", description_format="markdown")
        if mode == "remote":
            kw.update(location="United Kingdom", is_remote=True)
        else:
            kw.update(location=LOCAL, distance=RADIUS)
        try:
            df = scrape_jobs(**kw)
        except Exception as e:
            log.append(f"{term}/{mode}: ERROR {e}")
            continue
        n = 0
        for row in df.to_dict("records"):
            url = _clean(row.get("job_url"))
            title, company = _clean(row.get("title")), _clean(row.get("company"))
            key = url.lower() or f"{title}|{company}".lower()
            if not url or key in seen or any(e in company.lower() for e in excl) or EXCLUDE_TITLE.search(title):
                continue
            seen.add(key)
            loc = _clean(row.get("location"))
            wfh = _clean(row.get("work_from_home_type")).lower()
            text = (wfh + " " + loc + " " + title).lower()
            # LinkedIn ignores is_remote and sends no description -> only trust its own words.
            trust_mode = mode == "remote" and row.get("site") != "linkedin"
            remote = "remote" if (row.get("is_remote") is True or trust_mode or "remote" in text) else (
                "hybrid" if "hybrid" in text else "onsite")
            smin, stext = _salary(row)
            posted = row.get("date_posted")
            out.append({
                "source": f"jobspy-{row.get('site')}",
                "track": track,
                "title": title,
                "company": company or "(unknown)",
                "location": loc,
                "remote": remote,
                "salary_min": smin,
                "salary_text": stext,
                "url": url,
                "description": _clean(row.get("description"))[:6000],
                "posted": str(posted) if posted is not None else "",
            })
            n += 1
        log.append(f"{term}/{mode}: {len(df)} raw, {n} new")
        time.sleep(3)
    return out, log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--per", type=int, default=20, help="results per site per search")
    ap.add_argument("--sites", default="indeed,linkedin")
    ap.add_argument("--out")
    a = ap.parse_args()
    jobs, log = harvest(a.hours, a.per, a.sites.split(","))
    out = a.out or os.path.join(ROOT, "data", f"seed_jobspy_{dt.date.today()}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(jobs, f, ensure_ascii=False, indent=1)
    print("\n".join(log))
    print(f"{len(jobs)} jobs -> {out}")


if __name__ == "__main__":
    sys.exit(main())
