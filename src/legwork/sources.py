#!/usr/bin/env python3
"""Live job-source adapters (stdlib only: urllib).

Each fetch_<name>(prefs, cfg) returns a list of *normalized* job dicts
(see score.py). Enable a source and add its key in ~/.legwork/profile/preferences.json.

  Adzuna  -> key: https://developer.adzuna.com/   (aggregates UK boards; limited free/trial tier, heavier use may need a paid plan)
  Reed    -> free key: https://www.reed.co.uk/developers
"""
import json, os, urllib.error, urllib.request, urllib.parse, base64, datetime

# API sources that need keys: {source: {pref field: environment variable}}.
# A key set in preferences.json wins; if that is empty the environment variable is used.
KEY_ENV = {
    "adzuna": {"app_id": "ADZUNA_APP_ID", "app_key": "ADZUNA_APP_KEY"},
    "reed": {"api_key": "REED_API_KEY"},
}


def resolve_keys(name, cfg):
    """({field: value}, origin) for an API source. origin is "preferences", "env", "mixed" or "" (a key missing).

    Values are returned for the adapters to use; never print or log them."""
    cfg = cfg or {}
    vals, origins = {}, set()
    for field, env in KEY_ENV.get(name, {}).items():
        v = str(cfg.get(field) or "").strip()
        if v:
            origins.add("preferences")
        else:
            v = (os.environ.get(env) or "").strip()
            if v:
                origins.add("env")
        vals[field] = v
    if not vals or not all(vals.values()):
        return vals, ""
    return vals, origins.pop() if len(origins) == 1 else "mixed"


def key_status(name, cfg):
    """One of: "on (key from env)", "on (key in preferences)", "enabled but no key", "off". Never the key."""
    cfg = cfg or {}
    if not cfg.get("enabled"):
        return "off"
    _, origin = resolve_keys(name, cfg)
    if not origin:
        return "enabled but no key"
    return {"env": "on (key from env)", "preferences": "on (key in preferences)"}.get(origin, "on (key from env and preferences)")


def _scrub(msg, *secrets):
    msg = str(msg)
    for sec in secrets:
        if sec:
            msg = msg.replace(str(sec), "<key>")
    return msg


def configured_key_values(prefs=None):
    """Every non-trivial key value currently configured (env + preferences), for redaction only."""
    out = set()
    for name, fields in KEY_ENV.items():
        cfg = ((prefs or {}).get("sources") or {}).get(name) or {}
        for field in fields:
            v = str(cfg.get(field) or "").strip()
            if len(v) >= 6:
                out.add(v)
    for env_map in KEY_ENV.values():
        for env in env_map.values():
            v = (os.environ.get(env) or "").strip()
            if len(v) >= 6:
                out.add(v)
    try:   # the IMAP app password lives only in the environment; hide it the same way as the API keys
        from . import imap_alerts
        pwd = imap_alerts.password_from_env()
        if len(pwd) >= 6:
            out.add(pwd)
    except Exception:
        pass
    return out


class _NoCrossHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if old.scheme.lower() != new.scheme.lower() or old.hostname != new.hostname or old.port != new.port:
            raise urllib.error.HTTPError(req.full_url, code, "cross-origin redirect refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get_json(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "Legwork/1.0"})
    has_auth = bool(headers and any(key.lower() == "authorization" for key in headers))
    opener = urllib.request.build_opener(_NoCrossHostRedirect()) if has_auth else urllib.request.build_opener()
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _dream_terms(prefs):
    return ["business analyst", "process analyst", "process improvement", "pmo analyst",
            "data analyst", "operations analyst", "reporting analyst", "business process"]


def _stopgap_terms(prefs):
    return ["operations supervisor", "team leader", "production supervisor", "fibre supervisor",
            "build supervisor", "telecoms engineer", "logistics supervisor", "site supervisor"]


# ---------------------------------------------------------------- Adzuna
def adzuna_queries(prefs):
    """Priority-ordered exact title phrases, one request per configured title and area."""
    searches = (prefs.get("harvest") or {}).get("searches") or []
    queries, seen = [], set()
    for item in searches:
        try:
            track, kw, mode = item[0], str(item[1]).strip(), item[2]
        except (IndexError, TypeError):
            continue
        if not kw:
            continue
        # Adzuna's what_phrase searches an exact title phrase; remote searches are nationwide.
        key = kw.casefold()
        if key in seen:
            if mode == "remote":
                for index, (old_track, old_kw, old_remote) in enumerate(queries):
                    if old_kw.casefold() == key:
                        queries[index] = (old_track, old_kw, True)
                        break
            continue
        seen.add(key)
        queries.append((track, kw, mode == "remote"))
    if not queries:
        queries = [("dream", kw, False) for kw in _dream_terms(prefs)]
        queries += [("stopgap", kw, False) for kw in _stopgap_terms(prefs)]
    rank = lambda row: (0 if row[0] == "dream" else 1 if row[0] != "stopgap" else 2, 0 if row[2] else 1)
    ordered = sorted(queries, key=rank)
    # Preserve separate exact-phrase queries and place remote searches before local variants.
    return [(kw, not remote) for _track, kw, remote in ordered]


def _adzuna_max_days(today=None):
    """3 days when it ran yesterday (or today); a little wider after a gap; 14 on a first run."""
    from . import apibudget
    last = apibudget.last_day("adzuna")
    if not last:
        return 14
    gap = max(0, ((today or apibudget.today()) - last).days)
    return 3 if gap <= 1 else min(14, gap + 2)


def fetch_adzuna(prefs, cfg):
    keys, _ = resolve_keys("adzuna", cfg)
    app_id, app_key = keys.get("app_id"), keys.get("app_key")
    if not (app_id and app_key):
        return []
    country = cfg.get("country", "gb")
    floor = (prefs.get("salary") or {}).get("floor", 0)
    out, seen = [], set()
    from . import apibudget
    budget = apibudget.Budget("adzuna", cfg)
    max_days = _adzuna_max_days()

    _, daily = apibudget.limits("adzuna", cfg)
    big_budget = daily is not None and daily >= 100      # only then is paging worth its calls

    def query(what, where=None, remote_hint=False, top=False):
        # One counted call per page. Page 1 only, unless the daily limit is large: then the top-priority
        # queries may take pages 2-3 while the previous page came back full.
        for page in range(1, (3 if (big_budget and top) else 1) + 1):
            if not budget.take():
                return
            if _adzuna_page(what, where, remote_hint, page) < 50:
                return

    def _adzuna_page(what, where, remote_hint, page):
        params = {
            "app_id": app_id, "app_key": app_key, "results_per_page": "50",
            "what_phrase": what, "max_days_old": str(max_days), "salary_min": str(floor),
            "content-type": "application/json", "sort_by": "date",
        }
        if where:
            params["where"] = where
            params["distance"] = str(prefs["location"].get("search_radius_miles", 25))
        # No what_exclude: Adzuna drops ANY advert containing ANY single word of it, anywhere in the text
        # ("support worker" would hide every role mentioning "support"). Title blocks run locally instead.
        url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}?" + urllib.parse.urlencode(params)
        try:
            data = _get_json(url)
        except Exception as e:
            print(f"    adzuna query '{what[:20]}' failed: {_scrub(e, app_id, app_key)}")
            return 0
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
        return len(data.get("results", []))

    for n, (what, local) in enumerate(adzuna_queries(prefs)):
        # Exact-phrase queries can be numerous; keep the original top-two paging budget.
        if local:
            query(what, where=prefs["location"].get("search_town"), top=n < 2)
        else:
            query(what, top=n < 2)
    return out


# ---------------------------------------------------------------- Reed
def fetch_reed(prefs, cfg):
    api_key = resolve_keys("reed", cfg)[0].get("api_key")
    if not api_key:
        return []
    floor = prefs["salary"]["floor"]
    auth = base64.b64encode(f"{api_key}:".encode()).decode()
    headers = {"Authorization": f"Basic {auth}", "User-Agent": "Legwork/1.0"}
    out, seen = [], set()

    from . import apibudget
    budget = apibudget.Budget("reed", cfg)

    def query(keywords, location=None, distance=None):
        if not budget.take():
            return
        params = {"keywords": keywords, "resultsToTake": "50", "minimumSalary": str(floor)}
        if location:
            params["locationName"] = location
            params["distanceFromLocation"] = str(distance or 15)
        url = "https://www.reed.co.uk/api/1.0/search?" + urllib.parse.urlencode(params)
        try:
            data = _get_json(url, headers=headers)
        except Exception as e:
            print(f"    reed query '{keywords[:20]}' failed: {_scrub(e, api_key, auth)}")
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
    """Find a Job has no supported API adapter; keep it visibly disabled until implemented."""
    if cfg.get("enabled"):
        print("    DWP Find a Job source is not implemented; disable it until a supported adapter exists")
    return []
