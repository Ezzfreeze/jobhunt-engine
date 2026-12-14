#!/usr/bin/env python3
"""JobHunt scoring engine (stdlib only).

Scores a *normalized* job dict against your preferences.json (see paths.py).

Normalized job schema (all keys optional except title/url):
  { source, title, company, location, remote("remote"|"hybrid"|"onsite"),
    salary_min, salary_max, salary_text, url, description, posted, track }

score_job() returns the job enriched with: job_id, track, workstyle, score(0-100),
breakdown, reasons[], flags[], excluded, exclude_reason.
"""
import json, os, re, hashlib, sys

from . import paths


def load_prefs(path=None):
    """Your ~/.jobhunt/profile/preferences.json if present, else the shipped fictional example."""
    path = path or paths.prefs_file()
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _txt(job):
    return " ".join(str(job.get(k) or "") for k in ("title", "company", "description", "location", "salary_text")).lower()


def _has(term, text):
    """Whole-word/phrase match (allows plural s/es). Stops 'excel' matching 'excellent',
    'gis' matching 'logistics', 'lean' matching 'clean', 'aws' matching 'laws'."""
    return re.search(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?:s|es)?(?![a-z0-9])", text) is not None


def job_id(job):
    key = (job.get("url") or (str(job.get("title", "")) + "|" + str(job.get("company", "")))).lower().strip()
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def parse_salary(text):
    """Return (min,max) in GBP from free text, or (None,None)."""
    if not text:
        return (None, None)
    t = str(text).lower().replace(",", "")
    # Hourly / day rates -> annualised (37.5h x 52 = 1950 h/yr; ~225 working days/yr)
    unit = re.search(r"(?:per|an|a|/)\s*(hour|hr|day)\b|day rate|\bp/?h\b", t)
    if unit:
        is_day = "day" in unit.group(0)
        rates = [float(x) for x in re.findall(r"£\s?(\d+(?:\.\d+)?)", t)]
        rates = [r for r in rates if (r < 1500 if is_day else r < 100)]
        if rates:
            mult = 225 if is_day else 1950
            return (int(min(rates) * mult), int(max(rates) * mult))
    nums = [int(x) * 1000 for x in re.findall(r"£?\s?(\d{2,3})\s?k\b", t)]
    nums += [int(x) for x in re.findall(r"£\s?(\d{4,6})", t)]
    nums += [int(x) for x in re.findall(r"\b(\d{5})\b", t)]  # bare 5-digit e.g. 38000
    vals = sorted({v for v in nums if 12000 <= v <= 250000})
    if not vals:
        return (None, None)
    return (vals[0], vals[-1])


def infer_workstyle(job):
    ws = str(job.get("remote") or "").lower()
    if ws in ("remote", "hybrid", "onsite"):
        return ws
    t = _txt(job)
    if "hybrid" in t:
        return "hybrid"
    if re.search(r"\bfully remote\b|\b100% remote\b|\bwork from home\b|\bremote\b", t):
        return "remote"
    return "onsite"


def is_commutable(job, prefs):
    loc = str(job.get("location") or "").lower()
    if any(c in loc for c in prefs["location"]["commutable"]):
        return True
    # A postcode location ("PL1 1AE") is commutable when its AREA is on location.commutable_postcodes
    # (see commute.py) - without this, a postcode-only role near home would be excluded as "outside commute".
    try:
        from . import commute
        return commute.known_place(job.get("location"), prefs)
    except Exception:
        return False


def classify_track(job, prefs):
    t = _txt(job)

    def hits(track):
        kws = prefs["tracks"][track]["titles"] + prefs["tracks"][track]["skills"]
        return sum(1 for k in kws if _has(k, t))

    return "dream" if hits("dream") >= hits("stopgap") else "stopgap"


def score_money(job, prefs):
    lo, hi = job.get("salary_min"), job.get("salary_max")
    if not (lo or hi):
        lo, hi = parse_salary(job.get("salary_text") or job.get("description"))
    sal = lo or hi  # judge on the BOTTOM of a range: £20k-£40k must not pass a £35k floor
    mp = prefs["scoring"]["money_points"]
    s = prefs["salary"]
    if not sal:
        return mp["unknown"], "salary not stated"
    if sal < s["floor"]:
        return mp["below_floor"], f"£{sal:,} below £{s['floor']:,} floor"
    if sal < s["target"]:
        return mp["floor_to_target"], f"£{sal:,} meets floor"
    if sal < s["strong"]:
        return mp["target_to_strong"], f"£{sal:,} on target"
    return mp["above_strong"], f"£{sal:,} strong pay"


def score_location(job, prefs, workstyle):
    lp = prefs["scoring"]["location_points"]
    commutable = is_commutable(job, prefs)
    if workstyle == "remote":
        return lp["remote"], "remote"
    if workstyle == "hybrid":
        return (lp["hybrid_local"], "hybrid (local)") if commutable else (lp["hybrid_far"], "hybrid (not local)")
    return (lp["onsite_commutable"], "on-site, commutable") if commutable else (lp["onsite_far"], "on-site, not local")


def score_fit(job, prefs, track):
    t = _txt(job)
    tr = prefs["tracks"][track]
    title_hits = sum(1 for k in tr["titles"] if k.lower() in t)
    skill_hits = sum(1 for k in tr["skills"] if k.lower() in t)
    sector_hits = sum(1 for k in tr["sectors_bonus"] if k.lower() in t)
    if title_hits >= 1:
        base = 22 + min(14, skill_hits * 2) + min(4, sector_hits * 2)
    elif skill_hits >= 3:
        base = 12 + min(16, skill_hits * 2) + min(4, sector_hits * 2)
    else:
        base = max(0, skill_hits * 3 + sector_hits * 2)
    pen = sum(6 for p in prefs["scoring"]["overqualified_titles_penalty"] if p.lower() in str(job.get("title") or "").lower())
    score = max(0, min(40, base - pen))
    reasons = [f"{title_hits} title / {skill_hits} skill / {sector_hits} sector keyword matches ({tr['label']})"]
    if pen:
        reasons.append("role may be above target seniority (−)")
    return score, reasons


def score_speed(job, prefs, track, workstyle):
    t = _txt(job)
    pts, r = 0, []
    if track == "stopgap":
        pts += 4; r.append("fast-start track")
    if is_commutable(job, prefs) and workstyle != "remote":
        pts += 3; r.append("local")
    if re.search(r"immediate|asap|urgent|temporary|\btemp\b|contract|start now|weekly pay|ongoing", t):
        pts += 3; r.append("quick start / contract")
    return min(10, pts), r


def check_exclude(job, prefs):
    t = _txt(job)
    for x in prefs["scoring"]["hard_exclude"]:
        if x.lower() in t:
            return True, f"excluded: {x}"
    for e in prefs["scoring"]["employer_exclude"]:
        if e.lower() in str(job.get("company") or "").lower():
            return True, f"excluded employer: {e}"
    # title-only: a word that would be too broad in the advert text ("accountant") is safe in the title
    title = str(job.get("title") or "").lower()
    for x in prefs["scoring"].get("title_exclude") or []:
        if x and x.lower() in title:
            return True, f"excluded title: {x}"
    return False, None


def collect_flags(job, prefs):
    t = _txt(job)
    return [f for f in prefs["scoring"]["flag_not_exclude"] if f.lower() in t]


# ---- likelihood to land: what the role REQUIRES vs what the candidate HAS ----
# The candidate's skills/sectors live in preferences.json -> "likelihood"; this vocabulary is
# everything an advert might ask for, so asked-but-missing skills show up as gaps.
_BASE_VOCAB = {
    "tableau", "qlik", "sas", "vba", "salesforce", "sap", "oracle", "azure", "aws", "snowflake",
    "databricks", "etl", "prince2", "agile", "scrum", "lean", "six sigma", "itil", "jira",
    "confluence", "smsts", "cscs", "nebosh", "hgv", "cpc", "power bi", "sql", "python", "excel",
    "power query", "power automate", "power platform", "dynamics 365", "dataverse", "sharepoint",
    "visio", "dax", "process mapping", "bpmn", "requirements", "stakeholder", "raci",
    "document control", "iso 9001", "continuous improvement", "process improvement",
    "data analysis", "dashboard", "reporting", "automation", "gis", "sssts", "ipaf",
}


def _lk(prefs):
    return prefs.get("likelihood", {})


def _have(prefs):
    return {h.lower() for h in _lk(prefs).get("have_skills", [])}


def _vocab(prefs):
    return sorted(_BASE_VOCAB | _have(prefs), key=len, reverse=True)


_DEGREE = re.compile(r"\b(degree|bachelor|bsc|b\.?eng|msc|m\.?eng|honours|2:1|2\.1)\b", re.I)
_YEARS = re.compile(r"(\d{1,2})\s*\+?\s*years", re.I)
_CLEAR = re.compile(r"security clearance|sc clear|dv clear|bpss|nppv", re.I)


def compute_likelihood(job, track, prefs):
    """Return (0-100, have[], gaps[], rationale) comparing role requirements to the candidate profile."""
    lk = _lk(prefs)
    HAVE = _have(prefs)
    text = _txt(job)
    title = (job.get("title") or "").lower()
    req = [t for t in _vocab(prefs) if _has(t, text)]
    # de-dupe overlapping tokens (keep the longer phrase)
    req = [t for t in req if not any(t != o and t in o for o in req)]
    have_hits = [t for t in req if t in HAVE]
    gap_hits = [t for t in req if t not in HAVE]
    # Calibrate per candidate (preferences.json -> likelihood): a track where the candidate is
    # early-career gets a lower base than the track where their years actually are. Tune it
    # against real outcomes (see outcomes.py / the Stats page).
    base = float(lk.get("base", {}).get(track, 50 if track == "dream" else 56))
    title_match = any(_has(k, title) for k in prefs["tracks"][track]["titles"])
    if title_match:
        base += 12 if track == "dream" else 14
    if any(_has(k, text) for k in lk.get("sectors_with_years", [])):
        base += 6  # sectors/systems the candidate has real years in
    if req:
        cov = len(have_hits) / len(req)
        base += (cov - 0.5) * 40  # -20 .. +20
        rationale = f"matches {len(have_hits)}/{len(req)} listed skills"
    else:
        rationale = "thin advert — judged on title fit; open the listing for a firmer read"
    if not title_match and not have_hits:
        base -= 22  # clearly off-target: neither a matching title nor any matching skill
        rationale = "off-target — no matching title or skills"
    if _DEGREE.search(text):
        base -= 14; gap_hits.append("degree asked")
    if any(w in title for w in ("principal",)):
        base -= 14; gap_hits.append("principal-level")
    elif any(w in title for w in ("senior", "lead")):
        base -= 8; gap_hits.append("senior-level")
    elif "manager" in title:
        base -= 10; gap_hits.append("manages a team")
    elif any(w in title for w in ("head of", "director", "chief")):
        base -= 28; gap_hits.append("exec-level")
    if _CLEAR.search(text):
        base -= 8; gap_hits.append("security clearance")
    m = _YEARS.search(text)
    if m:
        yrs = int(m.group(1))
        if track == "dream" and yrs >= lk.get("dream_years_ok", 3):  # early-career on this track
            base -= 14 if yrs >= 5 else 8; gap_hits.append(f"{yrs}+ yrs asked")
        elif track == "stopgap" and yrs >= 10:
            base -= 6; gap_hits.append(f"{yrs}+ yrs asked")
    like = int(max(15, min(92, round(base))))
    # tidy displays
    seen, gaps = set(), []
    for g in gap_hits:
        if g not in seen:
            seen.add(g); gaps.append(g)
    return like, have_hits[:6], gaps[:5], rationale


UNREAD_CAP = 65          # max likelihood for a role whose advert hasn't been read
UNREAD_MIN_CHARS = 600   # below this the "description" is a search-card snippet, not the advert


def score_job(job, prefs=None):
    prefs = prefs or load_prefs()
    excluded, exreason = check_exclude(job, prefs)
    track = job.get("track") or classify_track(job, prefs)
    workstyle = infer_workstyle(job)
    like, have, gaps, like_r = compute_likelihood(job, track, prefs)
    if job.get("likelihood_override") is not None:
        # A human/Claude read of the FULL advert vs the profile beats keyword counting.
        like = int(job["likelihood_override"])
        have = job.get("likelihood_haves") or have
        gaps = job.get("likelihood_gaps") or gaps
        like_r = "read full advert: " + (job.get("likelihood_reason") or "")
    else:
        # No read of the advert by the person or their AI: keyword matching (title or full text) is a guess,
        # so it can't look like a sure thing. Only a real read can go above UNREAD_CAP.
        if like > UNREAD_CAP:
            like_r += f" (keyword estimate - capped at {UNREAD_CAP}% until the advert is read)"
        like = min(like, UNREAD_CAP)
    if job.get("expired"):
        excluded, exreason = True, "advert expired / taken down"
    if job.get("skip_reason"):  # the candidate's own knowledge, e.g. employer already said no
        excluded, exreason = True, "skipped: " + job["skip_reason"]
    # Not relocating (2026-12-12): far on-site roles are non-starters however good the title.
    # Without this, a title-only likelihood of 80+ kept London/Birmingham on-site jobs at ~62.
    far = workstyle != "remote" and not is_commutable(job, prefs)
    if far and workstyle == "onsite" and not excluded:
        excluded, exreason = True, "on-site outside commute (not relocating)"
    money, money_r = score_money(job, prefs)
    loc, loc_r = score_location(job, prefs, workstyle)
    speed, speed_r = score_speed(job, prefs, track, workstyle)
    tb = prefs["tracks"][track]["weight_bonus"]
    _src = (job.get("source") or "").lower()
    fresh_bonus = 3 if _src in ("indeed-browser", "indeed", "email-alert", "adzuna", "reed", "linkedin", "linkedin-alert") else (-6 if _src == "websearch" else 0)
    # Re-weighted 2026-12-11: chance of landing it dominates (60). Pay + location were 50/100
    # before, so remote/high-pay long shots scored in the 90s (a 96 was rejected).
    fit = round(like * 0.60)
    money_w = round(money / 25 * 15)
    loc_w = round(loc / 25 * 15)
    speed_w = round(speed / 10 * 5)
    total = min(100, max(0, round(fit + money_w + loc_w + speed_w + tb + fresh_bonus)))
    if like < 20:
        total = min(total, 30)  # non-starter (essential criteria missing) -> drops off the board
    elif like < 40:
        total = min(total, 44)  # gate: below the board bar (45) - pay/location can't rescue a long shot
    if far:
        total = min(total, 44)  # hybrid but not local: below the bar unless someone reads it and overrides
    # Commute check (commute.py): "2 days a week in Birmingham" is a non-starter for someone who
    # lives far from Birmingham, however good the title. Cap the pre-score low and flag why - never exclude, so a
    # deliberate search still finds it under the filter. Off with location.commute_check = false.
    commute_flags, commute_note = [], ""
    try:
        from . import commute as commutemod
        if commutemod.enabled(prefs):
            cv = commutemod.classify(job, prefs)
            if cv["verdict"] == "too_far":
                commute_note = commutemod.flag_text(cv)
                commute_flags.append(commute_note)
                total = min(total, 25)
    except Exception:   # the check must never break scoring
        commute_flags, commute_note = [], ""
    reason0 = (f"Likelihood {like}% — have: {', '.join(have[:4]) if have else 'core transferable skills'}; "
               f"gaps: {', '.join(gaps[:3]) if gaps else 'none obvious'} ({like_r})"
               + (f" - {commute_note}" if commute_note else ""))
    out = dict(job)
    out.update({
        "job_id": job_id(job), "track": track, "workstyle": workstyle,
        "score": 0 if excluded else total,
        "likelihood": like, "have": have, "gaps": gaps,
        "breakdown": {"fit": fit, "likelihood": like, "money": money_w,
                      "location": loc_w, "speed": speed_w, "track_bonus": tb, "fresh": fresh_bonus},
        "reasons": [reason0, money_r, loc_r] + speed_r,
        "flags": collect_flags(job, prefs) + commute_flags,
        "excluded": excluded, "exclude_reason": exreason,
    })
    return out


def score_all(jobs, prefs=None):
    prefs = prefs or load_prefs()
    return sorted((score_job(j, prefs) for j in jobs), key=lambda j: j["score"], reverse=True)


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else None
    if not path:
        print("usage: score.py <jobs.json>"); sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        jobs = json.load(f)
    for j in score_all(jobs):
        tag = "EXCL" if j["excluded"] else f"{j['score']:3d}"
        print(f"[{tag}] {j['track'][:4]:4} {j['workstyle'][:6]:6} {str(j.get('title'))[:48]:48} @ {str(j.get('company'))[:22]:22} {j.get('salary_text') or ''}")
