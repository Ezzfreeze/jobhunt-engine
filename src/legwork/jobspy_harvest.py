"""Harvest fresh jobs with JobSpy (Indeed + LinkedIn, no API keys) into a seed file.

    legwork harvest                  # last 48h -> ~/.legwork/data/seed_jobspy_<date>.json
    legwork harvest --hours 72 --per 25

JobSpy is OPT-IN. Indeed and LinkedIn forbid automated scraping in their terms, so nothing is
scraped until the person switches it on (`legwork sources jobspy on`, or the setup wizard).
Homes created before the opt-in existed - a preferences.json with no `harvest.jobspy_enabled`
key - keep harvesting as they always did (see enabled()).

Output rows match the seed format run_daily.py expects (source, track, title, company,
location, remote, salary_min, salary_text, url, description, posted). Scoring/likelihood
is left to score.py; reading adverts properly is still Claude's job (enrich/rescore_db).
Pace is gentle on purpose (sequential searches, small result counts) to avoid blocks.
"""
import argparse, datetime as dt, json, os, re, sys, time

from . import db, paths, score

# Opt-in plumbing: one place decides whether JobSpy runs, one hint tells people how to change it.
PREF_KEY = "jobspy_enabled"
OFF_HINT = "JobSpy harvest is off - enable with `legwork sources jobspy on` (read the terms warning)"
TERMS_WARNING = (
    "JobSpy scrapes Indeed and LinkedIn with python-jobspy, without API keys.",
    "Those sites' terms of service prohibit automated scraping, and using it can get",
    "your account or IP address rate-limited or blocked. Whether to use it is your",
    "choice and your responsibility - Legwork only scrapes if you switch it on.",
)

EXCLUDE_TITLE = re.compile(
    r"\b(apprentice|apprenticeship|intern|internship|graduate scheme|trainee|nurse|"
    r"care assistant|carer|teacher|solicitor|paralegal|accountant|driver)\b", re.I)


def enabled(prefs=None) -> bool:
    """Is JobSpy harvesting opted in? The single rule, used everywhere JobSpy would run.

    * a `harvest.jobspy_enabled` key in preferences.json wins (True or False);
    * a preferences.json WITHOUT the key is a home from before the opt-in: that person already
      chose to harvest, so it counts as True and their file is never rewritten to add the key;
    * no preferences.json at all (a new home, running on the shipped example) is False.
    """
    if prefs is None:
        prefs = score.load_prefs()
    cfg = (prefs or {}).get("harvest") or {}
    if PREF_KEY in cfg:
        return bool(cfg[PREF_KEY])
    return paths.prefs_path().exists()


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
    prefs = prefs or score.load_prefs()
    if not enabled(prefs):
        return [], [OFF_HINT]
    from jobspy import scrape_jobs  # imported lazily: heavy, and only needed when harvesting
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
            time.sleep(pause)
            continue
        n = 0
        for row in df.to_dict("records"):
            url = _clean(row.get("job_url"))
            if not db.http_url(url):
                continue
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
    """Harvest and write a seed file. Returns (path, jobs, log lines). Off unless opted in."""
    prefs = prefs or score.load_prefs()
    if not enabled(prefs):
        return None, [], [OFF_HINT]
    jobs, log = harvest(hours, per, list(sites), prefs=prefs)
    out = out or str(paths.data_dir() / f"seed_jobspy_{dt.date.today()}.json")
    if not jobs and out and os.path.exists(out):
        try:
            with open(out, "r", encoding="utf-8") as existing:
                saved = json.load(existing)
            if saved:
                log.append("empty harvest kept existing seed file intact")
                return out, jobs, log
        except (OSError, ValueError):
            pass
    with open(out, "w", encoding="utf-8") as f:
        json.dump(jobs, f, ensure_ascii=False, indent=1)
    return out, jobs, log


def main(argv=None):
    ap = argparse.ArgumentParser(prog="legwork harvest")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--per", type=int, default=20, help="results per site per search")
    ap.add_argument("--sites", default="indeed,linkedin")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    out, jobs, log = run(a.hours, a.per, a.sites.split(","), a.out)
    print("\n".join(log))
    print(f"{len(jobs)} jobs -> {out}" if out else "nothing harvested")
    return 0
