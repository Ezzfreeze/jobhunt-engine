"""What's holding you back: the recurring reasons adverts mark you down.

Every time an advert is read in full the reader stores the gaps it found (``reviews.gaps_json``)
and the essentials / red flags (``advert_reads.essential_missing_json`` / ``red_flags_json``).
Read one advert and you learn about that advert; read fifty and the same few reasons keep coming
back - no PMO title, no degree, the office is too far. This module aggregates those stored reads
into themes and suggests one concrete next step per theme.

Facts only: the counts, the likelihoods and the example roles all come from stored reads. No AI
chooses a theme or a count. The only optional AI use is re-wording the suggestions, and only when
``insights.ai_wording`` is true (default false). ``ai_prompt`` builds the ready-made research prompt
the page's "Ask AI" button sends to the person's own AI - it is a template filled from the theme's
own facts, so the engine itself still calls no AI.

  jobhunt insights [--days N] [--json]     # the CLI
  insights(days=30)                        # the dashboard data
  themes(reads(days=30))                   # the ranked themes on their own
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import threading
import time

from . import paths

DEFAULT_DAYS = 30
MIN_READS = 10                       # below this the page shows an empty state, not thin themes
RULES_METHOD = "auto-read:rules"     # a keyword guess, never counted as a real read
HIDDEN_STATUS = ("applied", "rejected", "skipped", "closed", "dead", "nolink", "flagged", "removed")
MAX_THEMES = 5

# One rule per recurring reason. `match` finds the theme in a normalised gap, `cv` looks for the
# same thing in the person's CV facts, `course` is the deterministic suggestion when there is no
# CV evidence, and `type` forces a suggestion kind (hard requirements, search problems).
RULES = [
    {"key": "clearance", "label": "Security clearance",
     "match": r"\b(sc|dv|ctc|bpss|security check|developed vetting|security clearance|clearance|sc cleared|dv cleared)\b",
     "cv": None, "type": "Accept", "course": None},
    {"key": "degree", "label": "Degree",
     "match": r"\b(degree|bachelor|bachelors|master|masters|bsc|msc|beng|phd|university)\b",
     "cv": r"\b(bachelor|bsc|msc|beng|masters|phd|degree)\b", "type": "Accept", "course": None},
    {"key": "powerbi", "label": "Power BI development",
     "match": r"(power bi|powerbi|power query|\bdax\b|pl-?300)",
     "cv": r"(power bi|powerbi|power query|\bdax\b)", "type": None,
     "course": "Microsoft PL-300 (Power BI Data Analyst)"},
    {"key": "sql", "label": "SQL",
     "match": r"\bsql\b", "cv": r"\bsql\b", "type": None,
     "course": "a short SQL course (Mode SQL tutorial or Microsoft Learn)"},
    {"key": "excel", "label": "Advanced Excel",
     "match": r"\b(excel|pivot table|vlookup|xlookup|power query)\b", "cv": r"\bexcel\b", "type": None,
     "course": "Microsoft MO-201 (Excel Expert)"},
    {"key": "python", "label": "Python",
     "match": r"\bpython\b", "cv": r"\bpython\b", "type": None,
     "course": "a short Python course (Python Institute PCEP)"},
    {"key": "pmo", "label": "PMO / project experience",
     "match": r"\b(pmo|prince2|apm|project management|project office|programme|project coordinator|project analyst|project manager)\b",
     "cv": r"\b(pmo|prince2|apm|project|programme)\b", "type": None,
     "course": "APM PFQ / PRINCE2 Foundation"},
    {"key": "location", "label": "Office location / commute",
     "match": r"\b(commute|commuting|office days?|hybrid|on[ -]?site|onsite|office[ -]based|relocat|travel to|based in|location|remote)\b",
     "cv": None, "type": "Search change", "course": None},
    {"key": "years", "label": "Years of experience",
     "match": r"(\d+\+?\s*years?|years? of experience|years? experience|too senior|seniority)",
     "cv": None, "type": None, "course": None},
    {"key": "language", "label": "Second language",
     "match": r"\b(fluent|language|dutch|german|french|spanish|italian|polish|welsh)\b",
     "cv": r"\b(fluent|dutch|german|french|spanish|italian|polish|welsh)\b", "type": "Accept", "course": None},
    {"key": "qualification", "label": "Professional qualification",
     "match": r"\b(acca|cima|aca|chartered|nebosh|iosh|cscs|rics|ceng|nmc|hcpc|gmc|gphc|registration|certification|certified)\b",
     "cv": r"\b(acca|cima|aca|chartered|nebosh|iosh|cscs|rics|ceng|nmc|hcpc|gmc|gphc)\b", "type": None,
     "course": "the recognised entry qualification for this field"},
    {"key": "sector", "label": "Sector experience",
     "match": r"\bsector\b", "cv": None, "type": "Search change", "course": None},
]
RULE_BY_KEY = {r["key"]: r for r in RULES}
_COMPILED_RULES = [(r, re.compile(r["match"])) for r in RULES]
_CV_RE_CACHE: dict[str, re.Pattern] = {}
_INSIGHTS_LOCK = threading.Lock()
_INSIGHTS_CACHE: dict[tuple, tuple[float, dict]] = {}
_INSIGHTS_TTL_S = 300.0
_RACY_NS = 50_000_000


def invalidate_cache() -> None:
    """Clear the cached holdback insights results."""
    with _INSIGHTS_LOCK:
        _INSIGHTS_CACHE.clear()


def _cv_file_sig() -> tuple[tuple | None, bool]:
    p = paths.cv_content_path()
    try:
        st = os.stat(p)
    except OSError:
        return None, False
    racy = 0 <= (time.time_ns() - st.st_mtime_ns) < _RACY_NS
    return (os.path.abspath(str(p)), st.st_mtime_ns, st.st_size, st.st_ino), racy

_ACRONYMS = {"sql", "sas", "sc", "dv", "pmo", "bi", "pl", "apm", "prince2", "iosh", "nebosh", "acca",
             "cima", "aca", "rics", "ceng", "nmc", "hcpc", "gmc", "gphc", "cv", "kpi", "erp", "wms"}
_FILLER = re.compile(r"^(?:no|lack of|needs?|missing|without|not|do not have|does not have|experience of|"
                     r"knowledge of|proven|strong|some|a|an|the)\s+", re.I)

_ACCEPT_TEXT = {
    "clearance": ("Accept: security clearance is a hard requirement you cannot get yourself in time. "
                  "Skip SC/DV roles unless the advert says it will sponsor the clearance."),
    "degree": ("Accept: a degree is a fixed requirement you cannot change quickly. Filter out roles that "
               "demand one - apply where the advert says 'or equivalent'."),
    "language": ("Accept: a language requirement is a fixed bar. Skip roles that need it rather than "
                 "trying to talk around it."),
}


def _prefs(prefs=None):
    if prefs is not None:
        return prefs
    try:
        from . import score
        return score.load_prefs()
    except Exception:
        return {}


def _conn():
    from . import advert_read
    return advert_read.conn()


def _int(v):
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def _json_list(raw):
    try:
        v = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    if not isinstance(v, list):
        return []
    return [str(x).strip() for x in v if str(x).strip()]


# ------------------------------------------------------------------ source data
def reads(days=DEFAULT_DAYS, c=None) -> list[dict]:
    """Every real advert read in the last `days`, joined to its job.

    Real means the advert was actually read (an AI/browser read), never the no-AI keyword guess.
    Only open roles are counted: applied, skipped, closed and duplicate rows are left out.
    """
    own = c is None
    if c is None:
        c = _conn()
    else:
        from . import advert_read
        advert_read.ensure_tables(c)
    try:
        days = max(1, int(days or DEFAULT_DAYS))
        since = (dt.datetime.now() - dt.timedelta(days=days)).replace(microsecond=0).isoformat()
        placeholders = ",".join("?" * len(HIDDEN_STATUS))
        sql = ("SELECT a.job_id, a.likelihood, a.reason, a.essential_missing_json, a.red_flags_json, "
               "a.method, a.read_at, j.title, j.company, j.location, j.track, r.gaps_json "
               "FROM advert_reads a JOIN jobs j ON j.job_id=a.job_id "
               "LEFT JOIN reviews r ON r.job_id=a.job_id "
               "WHERE a.read_at>=? AND a.method!=? AND j.excluded=0 AND j.duplicate_of IS NULL "
               "AND coalesce(j.status,'new') NOT IN (" + placeholders + ") "
               "ORDER BY a.read_at DESC, a.job_id")
        rows = c.execute(sql, (since, RULES_METHOD, *HIDDEN_STATUS)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            ess = _json_list(d.get("essential_missing_json"))
            stored = _json_list(d.get("gaps_json"))
            gaps = list(stored) if stored else list(ess)
            for g in ess:
                if g not in gaps:
                    gaps.append(g)
            d["gaps"] = gaps
            d["red_flags"] = _json_list(d.get("red_flags_json"))
            d["likelihood"] = _int(d.get("likelihood"))
            out.append(d)
        return out
    finally:
        if own:
            c.close()


# ------------------------------------------------------------------ themes
def _norm(text) -> str:
    s = str(text or "").lower()
    s = re.sub(r"[^a-z0-9+#/\- ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _sector(s):
    """The sector named in a gap ('sector experience (logistics)' -> 'logistics'), or None."""
    m = re.search(r"sector experience\s*\(?([^)]{2,40})?\)?", s)
    if m:
        x = (m.group(1) or "").strip(" ()-")
        return x or None
    m = re.search(r"(?:experience|background|knowledge)\s+(?:in|within|of)\s+(?:the\s+)?([a-z0-9 &/+.-]{2,40}?)\s+sector", s)
    if m:
        return m.group(1).strip(" -")
    m = re.search(r"([a-z0-9 &/+.-]{2,40}?)\s+sector\s+experience", s)
    if m:
        return m.group(1).strip(" -")
    return None


def _display(s: str) -> str:
    words = [w.upper() if w in _ACRONYMS else w for w in s.split()]
    out = " ".join(words)[:70].strip()
    return out[:1].upper() + out[1:] if out else "Other"


def classify(text):
    """(key, label, rule|None) for one gap - deterministic, no AI."""
    s = _norm(text)
    s = _FILLER.sub("", s).strip() or s
    if not s:
        return None
    sec = _sector(s)
    if sec:
        return ("sector:" + sec, "Sector experience (" + sec + ")", RULE_BY_KEY["sector"])
    for rule, pat in _COMPILED_RULES:
        if pat.search(s):
            return (rule["key"], rule["label"], rule)
    return ("other:" + s, _display(s), None)


def _track_label(track) -> str:
    return "stop-gap" if str(track or "").lower() == "stopgap" else "main"


def _example(job) -> str:
    title, company = str(job.get("title") or "").strip(), str(job.get("company") or "").strip()
    if title and company:
        return title + " @ " + company
    return title or company


def themes(rows) -> list[dict]:
    """Group the gaps in `rows` into ranked themes.

    Each theme: count (roles, not mentions), avg likelihood of those roles, up to 3 example roles
    ('title @ company'), the track they mostly come from and a rank score of
    count x (100 - average likelihood). Deterministic: same rows in, same themes out.
    """
    groups = {}
    for row in rows or []:
        like = _int(row.get("likelihood"))
        jid = row.get("job_id")
        if like is None or jid is None:
            continue
        found = []
        for gap in row.get("gaps") or []:
            cl = classify(gap)
            if cl:
                found.append((cl[0], cl[1], cl[2], "gap"))
        for flag in row.get("red_flags") or []:
            cl = classify(flag)
            if cl:
                found.append((cl[0], cl[1], cl[2], "red_flag"))
        seen = set()
        for key, label, rule, kind in found:
            if key in seen:
                continue
            seen.add(key)
            g = groups.get(key)
            if g is None:
                g = groups[key] = {"key": key, "label": label, "rule": rule, "jobs": {}, "kinds": set()}
            g["jobs"].setdefault(jid, {"title": row.get("title"), "company": row.get("company"),
                                       "track": row.get("track"), "likelihood": like})
            g["kinds"].add(kind)
    out = []
    for g in groups.values():
        jobs = list(g["jobs"].values())
        n = len(jobs)
        avg = int(round(sum(j["likelihood"] for j in jobs) / n)) if n else 0
        tracks = {}
        for j in jobs:
            t = _track_label(j.get("track"))
            tracks[t] = tracks.get(t, 0) + 1
        order = sorted(tracks, key=lambda k: (tracks[k], k == "main"), reverse=True)
        rule = g["rule"] or {}
        out.append({"key": g["key"], "label": g["label"], "count": n,
                    "avg": avg, "avg_likelihood": avg, "score": n * (100 - avg),
                    "track": order[0] if order else "main", "tracks": tracks,
                    "examples": [_example(j) for j in jobs[:3]],
                    "kind": "red_flag" if g["kinds"] == {"red_flag"} else "gap",
                    "type": rule.get("type"), "course": rule.get("course"),
                    "cv": rule.get("cv")})
    out.sort(key=lambda t: (-t["score"], -t["count"], t["label"]))
    return out


# ------------------------------------------------------------------ next steps
COURSE_GENERIC = "a short, verifiable course in this area"


def cv_lines(content=None) -> list[str]:
    """The person's CV facts as quotable lines - bullets, skills, certificates, education, roles."""
    try:
        from . import profile
        f = profile.facts(profile.load_content() if content is None else content)
    except Exception:
        return []
    out = []
    for r in f.get("roles") or []:
        head = " - ".join(x for x in (r.get("title"), r.get("employer"), r.get("dates")) if x)
        if head:
            out.append(head)
        out += [str(b) for b in (r.get("bullets") or []) if str(b).strip()]
    out += ["Skill: " + s for s in (f.get("skills") or []) if str(s).strip()]
    out += ["Certification: " + c for c in (f.get("certs") or []) if str(c).strip()]
    out += ["Education: " + e for e in (f.get("education") or []) if str(e).strip()]
    return out


def cv_evidence(theme, lines=None):
    """The first CV line that backs this theme, or None. Quoted verbatim by the CV-wording step."""
    rx = (theme or {}).get("cv")
    if not rx:
        return None
    cre = _CV_RE_CACHE.get(rx)
    if cre is None:
        cre = _CV_RE_CACHE[rx] = re.compile(rx, re.I)
    for line in (cv_lines() if lines is None else lines):
        if cre.search(str(line)):
            return str(line)[:160]
    return None


def next_steps(theme, prefs=None, lines=None) -> dict:
    """The one deterministic suggestion for a theme: {'type': ..., 'text': ...}."""
    key = str(theme.get("key") or "")
    forced = theme.get("type")
    if theme.get("kind") == "red_flag":
        return {"type": "Accept",
                "text": ("Accept: this is a red flag in the adverts, not a gap in your CV - filter these "
                         "roles out (block the phrase or the employer) and stop spending reads on them.")}
    if key == "location":
        return {"type": "Search change",
                "text": ("Search change: tighten your location filters - set a maximum commute, mark "
                         "remote-only adverts and drop anything you would not travel to daily.")}
    if key.startswith("sector:") or key == "sector":
        return {"type": "Search change",
                "text": ("Search change: exclude this sector from your searches (or apply only where your "
                         "own sector experience matches) so these stop filling the board.")}
    if forced == "Accept":
        return {"type": "Accept", "text": _ACCEPT_TEXT.get(key, "Accept: this is a fixed requirement - "
                                                                    "filter these roles out rather than papering over it.")}
    ev = cv_evidence(theme, lines)
    if ev:
        return {"type": "CV wording",
                "text": ("CV wording: your CV already shows this - surface it near the top for these roles "
                         "and quote it as is: \"" + ev + "\".")}
    if key == "years":
        return {"type": "Accept",
                "text": ("Accept: years of experience is a fixed bar. Aim at roles that ask for less and lead "
                         "with your strongest relevant years instead.")}
    course = theme.get("course") or COURSE_GENERIC
    return {"type": "Short course",
            "text": ("Short course: " + course + ". It is not on your CV yet - finish it, then add the "
                     "certificate; do not claim it before then.")}


# ------------------------------------------------------------------ the ready-made Ask AI prompt
# One deterministic template per suggestion type. The person's own AI does the research (courses,
# prices, funding) in the chat panel; the engine itself still calls no AI.
_CV_QUOTE = re.compile(r'"([^"\n]{2,200})"')

# Gaps that the card answers with "Accept" (a degree is not a quick fix) but that are still worth
# researching - part-time study, degree apprenticeships, funding - so they keep the course prompt
# instead of the hard-bar one. Clearance, languages and years stay hard bars.
RESEARCH_GAPS = ("degree",)


def _prompt_roles(n) -> str:
    return str(n) + " role" + ("" if n == 1 else "s")


def _prompt_examples(theme, limit=2) -> str:
    """' (e.g. A @ B, C @ D)' from the same example roles the card shows, or ''."""
    items = []
    for x in (theme or {}).get("examples") or []:
        s = re.sub(r"\s+", " ", str(x or "")).strip()
        if s and s not in items:
            items.append(s)
        if len(items) >= limit:
            break
    return " (e.g. " + ", ".join(items) + ")" if items else ""


def _prompt_town(prefs) -> str:
    """search_town from preferences, or '' when it is not set."""
    p = prefs if isinstance(prefs, dict) else {}
    loc = p.get("location")
    loc = loc if isinstance(loc, dict) else {}
    return str(loc.get("search_town") or "").strip()


def _cv_quote(theme, step=None) -> str:
    """The CV line the CV-wording step quotes, verbatim. Re-derived from the CV if the step has been
    re-worded and lost the quote; '' when there is no line to quote."""
    m = _CV_QUOTE.search(str((step or {}).get("text") or ""))
    if m:
        return m.group(1).strip()
    try:
        return str(cv_evidence(theme) or "").strip()
    except Exception:
        return ""


def ai_prompt(theme, prefs=None) -> str:
    """A ready-made prompt for the person's own AI, one template per suggestion type.

    Course gaps, CV wording, search changes and hard bars each get their own wording. Everything
    comes from the theme (label, count, example roles, the same next step the card shows) and the
    person's saved preferences - deterministic, and no AI is called here. It never claims the person
    holds a qualification: the course prompt asks the AI to leave out what is already on the CV, and
    the CV-wording prompt forbids new facts.
    """
    theme = theme if isinstance(theme, dict) else {}
    prefs = _prefs(prefs)
    label = str(theme.get("label") or "this gap").strip() or "this gap"
    n = _int(theme.get("count")) or 0
    step = theme.get("next_step") or next_steps(theme, prefs=prefs)
    kind = str((step or {}).get("type") or "").strip()
    if kind == "CV wording":
        line = _cv_quote(theme, step)
        if line:
            return ("Several adverts mark me down for " + label + ". My CV already shows: \""
                    + line + "\". Suggest 2-3 honest rewordings of that line that surface it for these "
                    "roles (no new facts or numbers).")
    elif kind == "Search change":
        return (_prompt_roles(n) + (" is" if n == 1 else " are") + " marked down for " + label
                + ". Suggest specific changes to my saved searches and filters to stop these "
                  "appearing, and show me exactly which preference to change.")
    elif kind == "Accept" and str(theme.get("key") or "") not in RESEARCH_GAPS:
        return ("Roles needing " + label + " keep appearing. Is there any realistic route for someone "
                "like me (e.g. roles that sponsor it)? If not, help me filter them out.")
    town = _prompt_town(prefs)
    where = "I'm near " + town if town else "I'm in the UK"
    return ("Adverts mark me down for missing: " + label + " - " + _prompt_roles(n) + " I'm targeting"
            + _prompt_examples(theme)
            + ". Find me UK courses or certifications that would close this gap: for each give provider, "
              "exact course name, cost (GBP), length, online or in-person (" + where + "), whether "
              "employers in these adverts actually ask for it, and any funding (free Skills Bootcamps, "
              "Advanced Learner Loan, employer-funded routes). Put the best value option first and link "
              "the official course pages. Don't recommend anything I already have on my CV.")


# ------------------------------------------------------------------ optional AI wording polish
POLISH_PROMPT = """TASK: INSIGHTS_WORDING
Rewrite each numbered next-step below so it reads plainly and briefly. Keep every fact, number,
qualification and quoted CV line exactly as it is. Never add a qualification or a fact the person
has not shown. Never claim they already hold something. Reply with JSON only:
{"steps": ["rewritten 1", "rewritten 2"]} in the same order and count.
"""


def ai_wording_enabled(prefs=None) -> bool:
    """insights.ai_wording - off unless the person turns it on."""
    return bool(((prefs if prefs is not None else _prefs()).get("insights") or {}).get("ai_wording"))


def pick_provider(name=None, prefs=None):
    """(key, provider|None) for insights wording; only explicit routing applies."""
    from . import ai_routing
    prefs = _prefs(prefs)
    if name == "fake":
        from . import ai_runner
        return "fake", ai_runner.get("fake")
    if name:
        spec = ai_routing.validate_spec(name)
    else:
        spec = ai_routing.resolve("insights_wording", prefs)[0]
    try:
        prov = ai_routing.provider_from_spec(spec)
        return (ai_routing.spec_provider(spec) if prov is not None else "rules"), prov
    except Exception:
        return ai_routing.spec_provider(spec), None


def _new_numbers(new: str, orig: str) -> bool:
    return bool(set(re.findall(r"\d+", new)) - set(re.findall(r"\d+", orig)))


def polish_next_steps(themes_, prefs=None, provider=None):
    """Re-word the suggestions with the person's AI. Themes, counts and facts are never touched;
    a reply that invents a number or fails to answer is thrown away step by step."""
    if not themes_ or not ai_wording_enabled(prefs):
        return themes_
    if provider is None:
        _, provider = pick_provider(prefs=prefs)
    if provider is None:
        return themes_
    lines = [str(i + 1) + ". " + str((t.get("next_step") or {}).get("text") or "")
             for i, t in enumerate(themes_)]
    try:
        raw = provider.json(POLISH_PROMPT + "\n" + "\n".join(lines), timeout=60)
    except Exception:
        return themes_
    texts = raw.get("steps") if isinstance(raw, dict) else raw
    if not isinstance(texts, list):
        return themes_
    for i, t in enumerate(themes_):
        if i >= len(texts) or not isinstance(texts[i], str):
            continue
        new = re.sub(r"\s+", " ", texts[i]).strip()
        step = t.get("next_step") or {}
        orig = str(step.get("text") or "")
        if not new or len(new) > 400 or _new_numbers(new, orig):
            continue
        step["text"] = new
        step["ai_wording"] = True
        t["next_step"] = step
    return themes_


# ------------------------------------------------------------------ the answer
def insights(days=DEFAULT_DAYS, prefs=None, provider=None, c=None) -> dict:
    """The whole page/CLI answer: reads, ranked themes and one next step each.

    Below MIN_READS real reads it returns an empty result - better to say "not yet" than to build
    confident themes out of three adverts.
    """
    prefs = _prefs(prefs)
    days = max(1, int(days or DEFAULT_DAYS))
    use_cache = provider is None and not ai_wording_enabled(prefs)
    own = c is None
    if c is None:
        c = _conn()
    else:
        from . import advert_read
        advert_read.ensure_tables(c)
    try:
        cache_key = None
        if use_cache and not c.total_changes:
            from . import db as dbmod
            db_sig = dbmod.db_stat_sig(c)
            cv_sig, cv_racy = _cv_file_sig()
            if db_sig is not None and not db_sig[2] and not cv_racy:
                prefs_sig = hashlib.sha256(
                    json.dumps(prefs or {}, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
                ).hexdigest()
                cache_key = (db_sig[0], db_sig[1], cv_sig, prefs_sig, days, dt.date.today().isoformat())
                with _INSIGHTS_LOCK:
                    hit = _INSIGHTS_CACHE.get(cache_key)
                if hit is not None and (time.monotonic() - hit[0]) < _INSIGHTS_TTL_S:
                    return paths._clone_json(hit[1])

        rows = reads(days, c=c)
        out = {"days": days, "reads": len(rows),
               "min_reads": MIN_READS, "empty": False, "themes": [],
               "generated_at": dt.datetime.now().replace(microsecond=0).isoformat()}
        if len(rows) < MIN_READS:
            out["empty"] = True
            out["note"] = ("Only " + str(len(rows)) + " real advert read(s) in the last " + str(days)
                           + " days. Read " + str(MIN_READS) + " full adverts and this fills in.")
        else:
            ranked = themes(rows)
            lines = cv_lines()
            for t in ranked:
                t["next_step"] = next_steps(t, prefs=prefs, lines=lines)
            polish_next_steps(ranked[:MAX_THEMES], prefs=prefs, provider=provider)
            out["themes"] = ranked
        if cache_key is not None:
            with _INSIGHTS_LOCK:
                if len(_INSIGHTS_CACHE) > 32:
                    _INSIGHTS_CACHE.clear()
                _INSIGHTS_CACHE[cache_key] = (time.monotonic(), paths._clone_json(out))
        return out
    finally:
        if own:
            c.close()


def teaser(days=DEFAULT_DAYS, prefs=None, c=None) -> str:
    """One line for the Today page: the top theme + a link to Insights. '' when there is nothing
    worth saying (too few reads, or no theme yet). Never raises."""
    try:
        res = insights(days=days, prefs=prefs, c=c)
        if res.get("empty") or not res.get("themes"):
            return ""
        top = res["themes"][0]
        from .ui import e
        return ('<div class="hb-teaser"><a href="/insights">Top thing holding you back: '
                + e(top["label"]) + '</a> - see Insights</div>')
    except Exception:
        return ""
