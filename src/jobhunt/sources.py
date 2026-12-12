#!/usr/bin/env python3
"""Live job-source adapters (stdlib only: urllib).

Each fetch_<name>(prefs, cfg) returns a list of *normalized* job dicts
(see score.py). Enable a source and add its key in ~/.jobhunt/profile/preferences.json.

  Adzuna  -> free key: https://developer.adzuna.com/   (aggregates UK boards)
  Reed    -> free key: https://www.reed.co.uk/developers
"""
import json, urllib.request, urllib.parse, base64, datetime


def _get_json(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "JobHunt/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _dream_terms(prefs):
    return ["business analyst", "process analyst", "process improvement", "pmo analyst",
            "data analyst", "operations analyst", "reporting analyst", "business process"]


def _stopgap_terms(prefs):
    return ["operations supervisor", "team leader", "production supervisor", "fibre supervisor",
            "build supervisor", "telecoms engineer", "logistics supervisor", "site supervisor"]


# ---------------------------------------------------------------- Adzuna
def fetch_adzuna(prefs, cfg):
    app_id, app_key = cfg.get("app_id"), cfg.get("app_key")
    if not (app_id and app_key):
        return []
    country = cfg.get("country", "gb")
    floor = prefs["salary"]["floor"]
    out, seen = [], set()

    def query(what, where=None, remote_hint=False):
        params = {
            "app_id": app_id, "app_key": app_key, "results_per_page": "50",
            "what_or": what, "max_days_old": "14", "salary_min": str(floor),
            "content-type": "application/json", "sort_by": "date",
        }
        if where:
            params["where"] = where
            params["distance"] = str(prefs["location"].get("commute_minutes_max", 40))
        url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/1?" + urllib.parse.urlencode(params)
        try:
            data = _get_json(url)
        except Exception as e:
            print(f"    adzuna query '{what[:20]}' failed: {e}")
            return
        for r in data.get("results", []):
            ru = r.get("redirect_url")
            if not ru or ru in seen:
                continue
            seen.add(ru)
            cat = (r.get("category") or {}).get("label", "")
            loc = (r.get("location") or {}).get("display_name", "")
            desc = r.get("description", "")
            ws = "remote" if (remote_hint or "remote" in (r.get("title", "") + desc).lower()) else None
            out.append({
                "source": "adzuna", "title": r.get("title"),
                "company": (r.get("company") or {}).get("display_name", ""),
                "location": loc, "remote": ws,
                "salary_min": int(r["salary_min"]) if r.get("salary_min") else None,
                "salary_max": int(r["salary_max"]) if r.get("salary_max") else None,
                "salary_text": None, "url": ru, "description": desc,
                "posted": (r.get("created") or "")[:10],
            })

    # Dream track: national (catches remote) using OR of analyst terms
    query(" ".join(_dream_terms(prefs)), remote_hint=False)
    # Stop-gap track: local to the candidate's search town
    query(" ".join(_stopgap_terms(prefs)), where=prefs["location"].get("search_town"))
    return out


# ---------------------------------------------------------------- Reed
def fetch_reed(prefs, cfg):
    api_key = cfg.get("api_key")
    if not api_key:
        return []
    floor = prefs["salary"]["floor"]
    auth = base64.b64encode(f"{api_key}:".encode()).decode()
    headers = {"Authorization": f"Basic {auth}", "User-Agent": "JobHunt/1.0"}
    out, seen = [], set()

    def query(keywords, location=None, distance=None):
        params = {"keywords": keywords, "resultsToTake": "50", "minimumSalary": str(floor)}
        if location:
            params["locationName"] = location
            params["distanceFromLocation"] = str(distance or 15)
        url = "https://www.reed.co.uk/api/1.0/search?" + urllib.parse.urlencode(params)
        try:
            data = _get_json(url, headers=headers)
        except Exception as e:
            print(f"    reed query '{keywords[:20]}' failed: {e}")
            return
        for r in data.get("results", []):
            jid = r.get("jobId")
            if not jid or jid in seen:
                continue
            seen.add(jid)
            out.append({
                "source": "reed", "title": r.get("jobTitle"),
                "company": r.get("employerName", ""),
                "location": r.get("locationName", ""),
                "remote": None,
                "salary_min": int(r["minimumSalary"]) if r.get("minimumSalary") else None,
                "salary_max": int(r["maximumSalary"]) if r.get("maximumSalary") else None,
                "salary_text": None,
                "url": r.get("jobUrl") or f"https://www.reed.co.uk/jobs/{jid}",
                "description": r.get("jobDescription", ""),
                "posted": r.get("date", ""),
            })

    town = prefs["location"].get("search_town")
    radius = prefs["location"].get("search_radius_miles", 25)
    for track, kw, mode in prefs.get("harvest", {}).get("searches", []):
        if mode == "remote":
            query(kw)  # national (remote/hybrid)
        else:
            query(kw, location=town, distance=radius)
    return out


# ---------------------------------------------------------------- GOV Find a Job (stub)
def fetch_govuk_findajob(prefs, cfg):
    """No public JSON API; scrape via a real browser (claude-in-chrome) if wanted.
    Left as a stub so run_daily stays happy when it's enabled without an adapter."""
    return []
