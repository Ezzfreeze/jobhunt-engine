"""Read a CV with the person's own AI, then CHECK every fact against the CV text.

The AI is asked to copy, not write. Afterwards a grounding check traces each role title, employer,
date, bullet, certificate, education line and skill back to the CV text (token overlap). Anything
it cannot trace is dropped (bullets, skills) or marked "UNVERIFIED - check" (role fields) and listed
for the person. If there is no AI, or it fails, we fall back to the rule-based importer.
"""
from __future__ import annotations

import json
import re

from . import ai_runner, cvimport, paths, wizard

UNVERIFIED = "UNVERIFIED - check: "

PROMPT = """TASK: CV_EXTRACT
You are copying facts out of a CV into JSON. Use ONLY information written in the CV below.
Never invent, embellish, infer seniority, add numbers, or rewrite achievements. Copy bullet text as
written (you may trim leading symbols). If something is not in the CV, use "" or [].

Return ONLY this JSON object:
{
 "name": "", "email": "", "phone": "", "location": "", "linkedin": "",
 "summary": "the CV's own profile/summary paragraph, verbatim, or empty",
 "roles": [{"title": "", "employer": "", "dates": "as written, e.g. Mar 2019 - Present", "bullets": [""]}],
 "skills": ["skills/tools explicitly listed or named in the CV"],
 "certs": ["certifications/licences as written"],
 "education": ["education lines as written"],
 "role_families": ["pick 1-3 that fit the CV from: %FAMILIES%"],
 "likely_titles": ["up to 6 job titles this person could search for, based only on roles they have held"]
}

CV TEXT:
<<<
%CV%
>>>
"""

_STOP = set("a an and the of to in for on at by with from as or & - – — | / , . : ; ( ) its it is was were be "
            "this that these those our their my i we".split())


def _tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9£%+#.]+", (s or "").lower().replace("’", "'")) if t not in _STOP]


def _norm_text(t: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9£%+#.]+", (t or "").lower())) + " "


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def grounded(value: str, cv_norm: str, cv_tokens: set, threshold=0.8, cv_compact: str | None = None) -> bool:
    """True if `value` can be traced to the CV: exact phrase (spacing-insensitive, since PDF text often
    glues lines together), or enough of its words appear in it."""
    v = (value or "").strip()
    if not v:
        return True
    toks = _tokens(v)
    if not toks:
        return True
    if (" " + " ".join(toks) + " ") in cv_norm:
        return True
    c = _compact(v)
    if cv_compact is not None and len(c) >= 4 and c in cv_compact:
        return True
    hit = sum(1 for t in toks if t in cv_tokens)
    return hit / len(toks) >= threshold


def _years_ok(dates: str, cv_norm: str) -> bool:
    years = re.findall(r"(?:19|20)\d\d", dates or "")
    return all(f" {y} " in cv_norm for y in years)


def ground(parsed: dict, cv_text: str) -> tuple[dict, list[str]]:
    """Return (cleaned parse, report lines). Bullets/skills/certs not traceable are dropped;
    role titles/employers/dates not traceable are kept but prefixed UNVERIFIED."""
    cv_norm = _norm_text(cv_text)
    cv_tokens = set(_tokens(cv_text))
    cvc = _compact(cv_text)

    def gr(v, thr):
        return grounded(v, cv_norm, cv_tokens, thr, cvc)
    report = []
    out = {}
    for k in ("name", "email", "phone", "location", "linkedin"):
        v = str(parsed.get(k) or "").strip()
        ok = (v.lower() in cv_text.lower()) if k in ("email", "phone", "linkedin") else gr(v, 1.0)
        if v and not ok:
            report.append(f"dropped {k} {v!r} - not in the CV")
            v = ""
        out[k] = v
    s = str(parsed.get("summary") or "").strip()
    if s and not gr(s, 0.85):
        report.append("dropped the summary - it was not copied from the CV")
        s = ""
    out["summary"] = s
    roles = []
    for r in parsed.get("roles") or []:
        if not isinstance(r, dict):
            continue
        role = {}
        for f, thr in (("title", 0.8), ("employer", 0.8)):
            v = str(r.get(f) or "").strip()
            if v and not gr(v, thr):
                report.append(f"role {f} {v!r} not found in the CV - marked UNVERIFIED")
                v = UNVERIFIED + v
            role[f] = v
        d = str(r.get("dates") or "").strip()
        if d and not _years_ok(d, cv_norm):
            report.append(f"dates {d!r} for {role.get('title')!r} don't match the CV - marked UNVERIFIED")
            d = UNVERIFIED + d
        role["dates"] = d
        bullets = []
        for b in r.get("bullets") or []:
            b = str(b).strip().lstrip("•●▪-*– ").strip()
            if not b:
                continue
            if gr(b, 0.75):
                bullets.append(b)
            else:
                report.append(f"dropped bullet (not in the CV): {b[:90]!r}")
        role["bullets"] = bullets
        if role["title"] or role["employer"]:
            roles.append(role)
    out["roles"] = roles
    for k, thr in (("skills", 1.0), ("certs", 0.75), ("education", 0.75)):
        keep = []
        for v in parsed.get(k) or []:
            v = str(v).strip()
            if not v:
                continue
            if gr(v, thr):
                keep.append(v)
            else:
                report.append(f"dropped {k[:-1] if k.endswith('s') else k} {v!r} - not in the CV")
        out[k] = keep
    out["role_families"] = [f for f in (parsed.get("role_families") or []) if f in wizard.FAMILIES][:3]
    out["likely_titles"] = [str(t).strip() for t in (parsed.get("likely_titles") or []) if str(t).strip()][:6]
    return out, report


def to_cv_content(g: dict, town="") -> dict:
    """Grounded parse -> the cv_content.json structure the CV builder reads."""
    exp = []
    for r in g["roles"]:
        exp.append(["role", r["title"] or "TODO job title", r["employer"] or "TODO organisation", r["dates"] or "TODO dates"])
        exp += [["bullet", b] for b in r["bullets"]] or [["bullet", "TODO what you did - copy from your CV"]]
    if not exp:
        exp = [["role", "TODO job title", "TODO organisation", "TODO dates"],
               ["bullet", "TODO what you did - copy from your CV, keep it factual"]]
    skill_line = ", ".join(g["skills"]) or "TODO your skills"
    contact = "  |  ".join(x for x in (g.get("location") or town, g.get("phone"), g.get("email"), g.get("linkedin")) if x)
    summary = g.get("summary") or "TODO two or three sentences in your own words: who you are and what you are aiming for."
    rules = json.loads(paths.resource("cv_content.example.json").read_text(encoding="utf-8"))["rules"]
    return {
        "_note": "Generated by `jobhunt setup` from your CV and checked line by line against it. "
                 "Replace every TODO, and confirm anything marked UNVERIFIED. Facts only.",
        "name": g.get("name") or "TODO your name",
        "contact": contact or "TODO contact line",
        "rules": rules,
        "headlines": {"default": "TODO headline for your main track", "stopgap_fallback": "TODO headline for stop-gap roles",
                      "rules": []},
        "skill_groups": {"process": ["Core skills", skill_line], "data": ["Tools", "TODO"],
                         "automation": ["Methods", "TODO"], "domain": ["Domain", "TODO"], "ops": ["Operations", "TODO"]},
        "variants": {
            "dream": {"summary": summary, "experience": exp},
            "stopgap": {"summary": summary, "skills": [["kv", "Core skills", skill_line]], "experience": exp},
            "allrounder": {"headline": "TODO balanced headline", "summary": summary,
                           "skills": [["kv", "Core skills", skill_line]], "experience": exp},
        },
        "certs": " | ".join(g["certs"]) or "TODO certifications (or leave empty)",
        "education": " | ".join(g["education"]) or "TODO education",
    }


def parse(cv_path, provider=None) -> dict:
    """Read the CV. Returns {"text", "grounded", "report", "content", "method", "error"}."""
    text = cvimport.extract_text(cv_path)
    if provider is not None:
        try:
            prompt = PROMPT.replace("%FAMILIES%", ", ".join(wizard.FAMILIES)).replace("%CV%", text[:40000])
            raw = provider.json(prompt)
            if not isinstance(raw, dict) or not (raw.get("roles") or raw.get("skills") or raw.get("name")):
                raise ai_runner.AIError("the reply had no CV fields")
            g, report = ground(raw, text)
            return {"text": text, "grounded": g, "report": report, "content": to_cv_content(g), "method": provider.name,
                    "error": ""}
        except ai_runner.AIError as e:
            err = str(e)
    else:
        err = ""
    # rule-based fallback - only copies lines it can see
    roles = cvimport.find_roles(text)
    g = {"name": "", "email": "", "phone": "", "location": "", "linkedin": "", "summary": "", "roles": [],
         "skills": cvimport.find_skills(text), "certs": [], "education": [], "role_families": [], "likely_titles": []}
    m = cvimport.EMAIL.search(text)
    g["email"] = m.group(0) if m else ""
    m = cvimport.PHONE.search(text)
    g["phone"] = m.group(0) if m else ""
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    g["name"] = first if 2 <= len(first.split()) <= 4 and not cvimport.EMAIL.search(first) else ""
    cur = None
    for row in roles:
        if row[0] == "role":
            cur = {"title": row[1], "employer": row[2], "dates": row[3], "bullets": []}
            g["roles"].append(cur)
        elif cur:
            cur["bullets"].append(row[1])
    return {"text": text, "grounded": g, "report": [], "content": to_cv_content(g), "method": "rule-based importer",
            "error": err}
