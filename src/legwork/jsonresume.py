"""Export cv_content to the JSON Resume schema (https://jsonresume.org/schema), so people can use any
community theme with resume-cli without JobHunt bundling third-party themes.

    jobhunt cv --export-jsonresume resume.json
    npx resume-cli export resume.html --theme even   # community theme, run by the user

Mapping is factual only: it re-shapes what is in cv_content.json and adds nothing.
"""
from __future__ import annotations

import re

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _date(s: str) -> str | None:
    """'Mar 2023' -> '2023-03'; '2019' -> '2019'; 'Present'/'' -> None."""
    s = (s or "").strip()
    m = re.match(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", s)
    if m and m.group(1).lower() in _MONTHS:
        return f"{m.group(2)}-{_MONTHS[m.group(1).lower()]:02d}"
    m = re.match(r"(\d{4})", s)
    return m.group(1) if m else None


def _range(dates: str) -> tuple[str | None, str | None]:
    parts = re.split(r"\s+[-–—]\s+|\s+to\s+", dates or "", maxsplit=1)
    start = _date(parts[0]) if parts else None
    end = _date(parts[1]) if len(parts) > 1 else None
    return start, end


def _basics(name: str, headline: str, contact: str, summary: str) -> dict:
    items = [c.strip() for c in re.split(r"\s+\|\s+", contact or "") if c.strip()]
    b = {"name": name, "label": headline, "summary": summary, "profiles": []}
    for c in items:
        if "@" in c and " " not in c:
            b["email"] = c
        elif re.fullmatch(r"[+\d][\d\s()-]{7,}", c):
            b["phone"] = c
        elif "linkedin.com" in c.lower():
            b["profiles"].append({"network": "LinkedIn", "url": c if c.startswith("http") else "https://" + c})
        elif "github.com" in c.lower():
            b["profiles"].append({"network": "GitHub", "url": c if c.startswith("http") else "https://" + c})
        elif re.search(r"https?://|www\.", c):
            b["url"] = c
        elif "location" not in b and not re.search(r"licen[cs]e", c, re.I):
            b["location"] = {"address": c, "countryCode": "GB"}
    return b


def export(content: dict | None = None, variant: str = "dream") -> dict:
    """Return a JSON Resume dict for one variant (dream | stopgap | allrounder)."""
    from .cv_render import model_for, structure
    model = model_for(content, None, "allrounder" if variant == "allrounder" else None)
    if variant == "stopgap":
        model = model_for(content, {"track": "stopgap", "title": ""}, None)
    s = structure(model)
    summary = next((it["text"] for sec in s["sections"] if sec["key"] == "profile"
                    for it in sec["items"] if it["type"] == "p"), "")
    out = {"$schema": "https://raw.githubusercontent.com/jsonresume/resume-schema/v1.0.0/schema.json",
           "basics": _basics(s["name"], s["headline"], model.get("contact", ""), summary),
           "work": [], "skills": [], "certificates": [], "education": [],
           "meta": {"canonical": "", "version": "v1.0.0", "generator": "jobhunt-engine"}}
    for sec in s["sections"]:
        for it in sec["items"]:
            if sec["key"] == "experience" and it["type"] == "role":
                start, end = _range(it["dates"])
                w = {"name": it["org"], "position": it["title"], "highlights": it["bullets"]}
                if start:
                    w["startDate"] = start
                if end:
                    w["endDate"] = end
                out["work"].append(w)
            elif sec["key"] == "skills" and it["type"] == "kv":
                out["skills"].append({"name": it["k"], "keywords": it["tokens"]})
            elif sec["key"] == "certifications" and it["type"] == "list":
                out["certificates"] += [{"name": x} for x in it["items"]]
            elif sec["key"] == "education" and it["type"] == "list":
                out["education"] += [{"institution": x} for x in it["items"]]
    return out
