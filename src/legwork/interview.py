"""Optional 10-question interview that fills in what a CV can't tell us.

With an AI: it writes up to 10 questions tailored to the CV and its gaps, the person answers (or
skips), then the AI turns the answers into preference changes. Without an AI: a fixed set of 10
questions and simple rules. Either way the person sees a diff before anything is saved, and the
raw questions and answers are kept in profile/interview.json.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import re

from . import ai_runner, paths

FIXED = [
    ("dream", "What is your dream job - the role you would most like to be doing in two years?"),
    ("next", "Realistically, what job titles could you start in next month?"),
    ("cant", "Is there work you can't or won't do (e.g. heavy lifting, driving, phones all day, sales targets)?"),
    ("dealbreakers", "Any deal-breakers - employers, sectors or conditions you would never accept?"),
    ("pay", "Lowest salary you would accept, and the salary you are aiming for (e.g. 32000 / 38000)?"),
    ("where", "Remote, hybrid or on-site? Which towns could you commute to, and how far (miles)?"),
    ("shifts", "Are shifts, nights, weekends or travel OK for you?"),
    ("certs", "Any certificates or licences you hold or are renewing that are not on your CV?"),
    ("strengths", "What are you better at than your CV makes it look?"),
    ("when", "How soon can you start, and is there anything about timing we should know?"),
]

Q_PROMPT = """TASK: INTERVIEW_QUESTIONS
You are helping a job seeker set up a job-search tool. From the CV facts below, write up to 10 short,
plain-English questions that fill the gaps a CV cannot answer. Cover: what they can't or won't do,
deal-breakers, their dream job, a realistic next role, pay floor and target, commute/remote, shifts and
travel, certificates to renew, sectors to avoid, how soon they can start. Make questions specific to
this person (mention their actual roles/skills where helpful). One question per item.

Return ONLY: {"questions": ["...", "..."]}

CV FACTS:
%FACTS%
"""

M_PROMPT = """TASK: INTERVIEW_MAPPING
Turn a job seeker's interview answers into settings for a job-search tool. Use ONLY what the answers
say; if an answer does not cover a field, leave it empty/null. Do not invent preferences.

Return ONLY this JSON:
{
 "dream_titles": [], "stopgap_titles": [], "skills_add": [], "employer_exclude": [], "sector_exclude": [],
 "salary_floor": null, "salary_target": null, "remote_ok": null, "hybrid_ok": null, "onsite_ok": null,
 "commute_towns": [], "radius_miles": null, "shifts_ok": null, "travel_ok": null,
 "available_from": "", "certs": [], "notes": ""
}

CURRENT SETTINGS (for context):
%PREFS%

QUESTIONS AND ANSWERS:
%QA%
"""


def facts_for_prompt(grounded: dict | None) -> str:
    g = grounded or {}
    lines = []
    for r in (g.get("roles") or [])[:8]:
        lines.append(f"- {r.get('title')} at {r.get('employer')} ({r.get('dates')})")
    if g.get("skills"):
        lines.append("Skills: " + ", ".join(g["skills"][:30]))
    if g.get("certs"):
        lines.append("Certs: " + ", ".join(g["certs"]))
    if g.get("location"):
        lines.append("Location: " + g["location"])
    return "\n".join(lines) or "(no CV facts available)"


def questions(provider=None, grounded=None) -> list[str]:
    if provider is not None:
        try:
            d = provider.json(Q_PROMPT.replace("%FACTS%", facts_for_prompt(grounded)))
            qs = [str(q).strip() for q in (d.get("questions") if isinstance(d, dict) else d) or [] if str(q).strip()]
            if qs:
                return qs[:10]
        except (ai_runner.AIError, AttributeError, TypeError):
            pass
    return [q for _, q in FIXED]


def ask_all(qs, input_fn=input, out=print) -> list[dict]:
    out("\nAnswer as much or as little as you like - press Enter to skip a question.\n")
    qa = []
    for i, q in enumerate(qs, 1):
        a = input_fn(f"{i}. {q}\n   > ").strip()
        qa.append({"q": q, "a": a})
    return qa


# ------------------------------------------------------------------ mapping
def _list(v):
    if isinstance(v, str):
        v = re.split(r"[,;/]| and ", v)
    return [str(x).strip() for x in (v or []) if str(x).strip()]


_QUALIFIER = re.compile(r"^(ideally|preferably|maybe|possibly|if possible|ideal|pref|ideally a|something)\b|"
                        r"^(remote|hybrid|on-?site|in office|office based|full[- ]time|part[- ]time|permanent|contract)$", re.I)


def _titles(v):
    """Job titles from a free-text answer: split like _list, then drop qualifiers such as
    "ideally hybrid" or "remote" that are about HOW, not WHAT ("Process improvement lead, ideally hybrid")."""
    return [t for t in _list(v) if not _QUALIFIER.search(t.strip())]


def _int(v):
    try:
        n = int(float(str(v).replace(",", "").replace("£", "").replace("k", "000").strip()))
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def map_answers(qa, provider=None, prefs=None) -> dict:
    """Answers -> a patch dict (same shape as M_PROMPT). AI if given, else fixed-question rules."""
    answered = [x for x in qa if x.get("a")]
    if not answered:
        return {}
    if provider is not None:
        try:
            ctx = json.dumps({"salary": (prefs or {}).get("salary"), "location": (prefs or {}).get("location"),
                              "tracks": {k: v.get("titles") for k, v in ((prefs or {}).get("tracks") or {}).items()}},
                             ensure_ascii=False)
            qa_txt = "\n".join(f"Q: {x['q']}\nA: {x['a'] or '(skipped)'}" for x in qa)
            d = provider.json(M_PROMPT.replace("%PREFS%", ctx).replace("%QA%", qa_txt))
            if isinstance(d, dict):
                return d
        except ai_runner.AIError:
            pass
    return rule_map(qa)


def rule_map(qa) -> dict:
    """No-AI fallback: understands answers to the FIXED questions by position."""
    by = {}
    for (key, q), x in zip(FIXED, qa):
        if x.get("q") == q and x.get("a"):
            by[key] = x["a"]
    p = {}
    if "dream" in by:
        p["dream_titles"] = _titles(by["dream"])
    if "next" in by:
        p["stopgap_titles"] = _titles(by["next"])
    if "dealbreakers" in by:
        emp, sec = [], []
        for item in _list(by["dealbreakers"]):
            low = item.lower()
            if re.search(r"\b(companies|company|firms|sector|industry|industries|jobs|work|roles)\b", low):
                core = re.sub(r"\b(companies|company|firms|sector|industry|industries|jobs|work|roles|any)\b", "", low).strip()
                if core:
                    sec.append(core)
            else:
                emp.append(item)
        if emp:
            p["employer_exclude"] = emp
        if sec:
            p["sector_exclude"] = sec
    if "pay" in by:
        nums = [n for n in (_int(t) for t in re.findall(r"£?\d[\d,.]*k?", by["pay"].lower())) if n and n >= 1000]
        if nums:
            p["salary_floor"] = min(nums)
            if len(nums) > 1:
                p["salary_target"] = max(nums)
    if "where" in by:
        w = by["where"].lower()
        if re.search(r"no remote|not remote|on-?site only|office only|in person only", w):
            p["remote_ok"] = False
        elif "remote" in w:
            p["remote_ok"] = True
        if "hybrid" in w and not re.search(r"no hybrid|not hybrid", w):
            p["hybrid_ok"] = True
        m = re.search(r"(\d+)\s*(?:miles|mi)", w)
        if m:
            p["radius_miles"] = int(m.group(1))
    if "shifts" in by:
        p["shifts_ok"] = not re.search(r"\b(no|not|never|can't|cannot)\b", by["shifts"].lower())
    if "certs" in by:
        p["certs"] = _list(by["certs"])
    if "when" in by:
        p["available_from"] = by["when"]
    notes = [f"{k}: {v}" for k, v in by.items() if k in ("cant", "strengths")]
    if notes:
        p["notes"] = " | ".join(notes)
    return p


def apply_patch(prefs: dict, patch: dict) -> dict:
    """Pure: return a new preferences dict with the interview patch applied."""
    p = copy.deepcopy(prefs)
    if not patch:
        return p
    tr = p.setdefault("tracks", {})

    def add_titles(track, titles):
        t = tr.setdefault(track, {"titles": []})
        cur = [x.lower() for x in t.get("titles", [])]
        for x in _list(titles):
            if x.lower() not in cur:
                t.setdefault("titles", []).insert(0, x.lower())
                cur.insert(0, x.lower())
    if patch.get("dream_titles"):
        add_titles("dream", patch["dream_titles"])
        searches = p.setdefault("harvest", {}).setdefault("searches", [])
        have = {(s[0], s[1].lower(), s[2]) for s in searches}
        for t in _list(patch["dream_titles"])[:3]:
            for mode in (["remote"] if p.get("location", {}).get("remote_ok", True) else []) + ["local"]:
                if ("dream", t.lower(), mode) not in have:
                    searches.append(["dream", t, mode])
    if patch.get("stopgap_titles"):
        add_titles("stopgap", patch["stopgap_titles"])
        searches = p.setdefault("harvest", {}).setdefault("searches", [])
        have = {(s[0], s[1].lower(), s[2]) for s in searches}
        for t in _list(patch["stopgap_titles"])[:3]:
            if ("stopgap", t.lower(), "local") not in have:
                searches.append(["stopgap", t, "local"])
    lk = p.setdefault("likelihood", {})
    skills = lk.setdefault("have_skills", [])
    for s in _list(patch.get("skills_add")) + _list(patch.get("certs")):
        if s.lower() not in skills:
            skills.append(s.lower())
    sc = p.setdefault("scoring", {})
    for k, dest in (("employer_exclude", "employer_exclude"), ("sector_exclude", "hard_exclude")):
        cur = sc.setdefault(dest, [])
        for x in _list(patch.get(k)):
            if x.lower() not in cur:
                cur.append(x.lower())
    sal = p.setdefault("salary", {})
    if _int(patch.get("salary_floor")):
        sal["floor"] = _int(patch["salary_floor"])
    if _int(patch.get("salary_target")):
        sal["target"] = max(_int(patch["salary_target"]), sal.get("floor") or 0)
    loc = p.setdefault("location", {})
    for k in ("remote_ok", "hybrid_ok"):
        if isinstance(patch.get(k), bool):
            loc[k] = patch[k]
    if _int(patch.get("radius_miles")):
        loc["search_radius_miles"] = _int(patch["radius_miles"])
    for t in _list(patch.get("commute_towns")):
        if t.lower() not in loc.setdefault("commutable", []):
            loc["commutable"].append(t.lower())
    if isinstance(patch.get("shifts_ok"), bool) and not patch["shifts_ok"]:
        flags = sc.setdefault("flag_not_exclude", [])
        for w in ("night shift", "nights", "rotating shifts"):
            if w not in flags:
                flags.append(w)
    cand = p.setdefault("candidate", {})
    if patch.get("available_from"):
        cand["available_from"] = str(patch["available_from"])[:80]
    if patch.get("notes"):
        p.setdefault("mission", {})["statement"] = str(patch["notes"])[:400]
    return p


def diff(old: dict, new: dict, prefix="") -> list[str]:
    out = []
    keys = sorted(set(old) | set(new)) if isinstance(old, dict) and isinstance(new, dict) else []
    if not keys and old != new:
        return [f"  {prefix}: {json.dumps(old, ensure_ascii=False)[:80]} -> {json.dumps(new, ensure_ascii=False)[:120]}"]
    for k in keys:
        a, b = old.get(k), new.get(k)
        if a == b:
            continue
        name = f"{prefix}.{k}" if prefix else k
        if isinstance(a, dict) and isinstance(b, dict):
            out += diff(a, b, name)
        elif isinstance(a, list) and isinstance(b, list):
            added = [x for x in b if x not in a]
            removed = [x for x in a if x not in b]
            if added:
                out.append(f"  + {name}: {json.dumps(added, ensure_ascii=False)[:160]}")
            if removed:
                out.append(f"  - {name}: {json.dumps(removed, ensure_ascii=False)[:160]}")
        else:
            out.append(f"  {name}: {json.dumps(a, ensure_ascii=False)} -> {json.dumps(b, ensure_ascii=False)}")
    return out


def save(qa, patch, method) -> str:
    path = paths.profile_dir() / "interview.json"
    path.write_text(json.dumps({"saved": dt.datetime.now().isoformat(timespec="seconds"), "method": method,
                                "answers": qa, "mapped": patch}, indent=1, ensure_ascii=False), encoding="utf-8")
    return str(path)
