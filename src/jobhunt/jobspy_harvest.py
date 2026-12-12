"""Harvest fresh jobs with JobSpy (Indeed + LinkedIn, no API keys) into a seed file.

    jobhunt harvest                  # last 48h -> ~/.jobhunt/data/seed_jobspy_<date>.json
    jobhunt harvest --hours 72 --per 25

Output rows match the seed format run_daily.py expects (source, track, title, company,
location, remote, salary_min, salary_text, url, description, posted). Scoring/likelihood
is left to score.py; reading adverts properly is still Claude's job (enrich/rescore_db).
Pace is gentle on purpose (sequential searches, small result counts) to avoid blocks.
"""
import argparse, datetime as dt, json, os, re, sys, time

from . import paths, score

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


def harvest(hours, per, sites, prefs=None, pause=3):
    from jobspy import scrape_jobs  # imported lazily: heavy, and only needed when harvesting
    prefs = prefs or score.load_prefs()
    country = prefs["location"].get("country_indeed", "UK")
    remote_location = prefs["location"].get("remote_search_location", "United Kingdom")
    searches, LOCAL, RADIUS, excl = _plan(prefs)
    out, seen, log = [], set(), []
    for track, term, mode in searches:
        kw = dict(site_name=sites, search_term=term, results_wanted=per, hours_old=hours,
                  country_indeed=country, description_format="markdown")
        if mode == "remote":
            kw.update(location=remote_location, is_remote=True)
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
        time.sleep(pause)
    return out, log


def run(hours=48, per=20, sites=("indeed", "linkedin"), out=None, prefs=None):
    """Harvest and write a seed file. Returns (path, jobs, log lines)."""
    jobs, log = harvest(hours, per, list(sites), prefs=prefs)
    out = out or str(paths.data_dir() / f"seed_jobspy_{dt.date.today()}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(jobs, f, ensure_ascii=False, indent=1)
    return out, jobs, log


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jobhunt harvest")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--per", type=int, default=20, help="results per site per search")
    ap.add_argument("--sites", default="indeed,linkedin")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    out, jobs, log = run(a.hours, a.per, a.sites.split(","), a.out)
    print("\n".join(log))
    print(f"{len(jobs)} jobs -> {out}")
    return 0
