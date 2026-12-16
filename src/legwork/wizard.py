"""`jobhunt init` - write preferences.json (and optionally a cv_content.json skeleton).

Interactive by default; every question also has a flag, and `--yes` accepts defaults so the
wizard can run unattended (tests, scripts, an AI assistant driving the CLI).
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from . import paths

# Preset role families: titles to search/score, skills that count as evidence, and the
# search terms the harvester uses. Pick one for the main track and one for the stop-gap.
FAMILIES = {
    "analyst": {
        "label": "Business / process / data analyst",
        "titles": ["business analyst", "process analyst", "process improvement", "data analyst", "reporting analyst",
                   "operations analyst", "mi analyst", "systems analyst", "continuous improvement", "business change",
                   "pmo analyst", "project analyst", "automation analyst"],
        "skills": ["excel", "sql", "power bi", "python", "process mapping", "bpmn", "visio", "requirements",
                   "stakeholder", "reporting", "dashboard", "data analysis", "process improvement", "automation"],
        "searches": ["business analyst", "process analyst", "data analyst", "continuous improvement analyst"],
        "workstyle": ["remote", "hybrid"],
    },
    "project": {
        "label": "Project / PMO / coordination",
        "titles": ["project coordinator", "project manager", "pmo analyst", "pmo officer", "programme coordinator",
                   "project support", "planner", "project controls", "delivery manager"],
        "skills": ["pmo", "raid", "risk", "stakeholder", "reporting", "planning", "ms project", "prince2", "agile",
                   "excel", "governance", "budget"],
        "searches": ["project coordinator", "PMO analyst", "project manager", "project support officer"],
        "workstyle": ["remote", "hybrid"],
    },
    "operations": {
        "label": "Operations / supervision / logistics",
        "titles": ["operations supervisor", "team leader", "shift supervisor", "shift manager", "warehouse supervisor",
                   "production supervisor", "operations coordinator", "logistics coordinator", "site supervisor",
                   "team manager", "supervisor"],
        "skills": ["supervisor", "team leading", "health and safety", "shift", "production", "logistics",
                   "warehouse", "quality control", "auditing", "kpi", "rota", "iosh"],
        "searches": ["operations supervisor", "team leader", "shift manager", "warehouse supervisor"],
        "workstyle": ["onsite", "hybrid"],
    },
    "engineering": {
        "label": "Engineering / technical / field",
        "titles": ["field engineer", "maintenance engineer", "service engineer", "technician", "engineer",
                   "commissioning engineer", "quality engineer", "installation engineer"],
        "skills": ["fault finding", "maintenance", "electrical", "mechanical", "plc", "health and safety",
                   "installation", "testing", "commissioning", "cad"],
        "searches": ["field engineer", "maintenance engineer", "service engineer", "technician"],
        "workstyle": ["onsite", "hybrid"],
    },
    "it": {
        "label": "IT support / systems",
        "titles": ["it support", "service desk", "systems administrator", "support analyst", "application support",
                   "technical support", "desktop support", "infrastructure engineer"],
        "skills": ["windows", "microsoft 365", "active directory", "networking", "itil", "ticketing", "sql",
                   "powershell", "azure", "troubleshooting"],
        "searches": ["IT support analyst", "service desk analyst", "application support analyst"],
        "workstyle": ["remote", "hybrid", "onsite"],
    },
    "customer": {
        "label": "Customer service / admin",
        "titles": ["customer service", "customer support", "administrator", "office manager", "coordinator",
                   "account manager", "complaints handler"],
        "skills": ["customer service", "crm", "excel", "communication", "complaints", "scheduling", "data entry",
                   "microsoft office"],
        "searches": ["customer service advisor", "administrator", "customer support coordinator"],
        "workstyle": ["remote", "hybrid", "onsite"],
    },
}


def _split(v):
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def _ask(prompt, default=None, interactive=True, cast=str):
    if not interactive:
        return default
    suffix = f" [{default}]" if default not in (None, "") else ""
    while True:
        raw = input(f"{prompt}{suffix}: ").strip()
        if not raw:
            return default
        try:
            return cast(raw)
        except ValueError:
            print("  please enter a valid value")


def _ask_bool(prompt, default=True, interactive=True):
    if not interactive:
        return default
    raw = input(f"{prompt} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    return default if not raw else raw.startswith("y")


def _ask_family(prompt, default, interactive=True):
    if not interactive:
        return default
    print(prompt)
    for k, f in FAMILIES.items():
        print(f"  {k:<12} {f['label']}")
    print(f"  {'custom':<12} type your own job titles")
    while True:
        raw = (input(f"choose [{default}]: ").strip() or default).lower()
        if raw in FAMILIES or raw == "custom":
            return raw
        print("  pick one of the names above")


def build_prefs(*, name, email="", monitored_email="", phone="", town, nearby=(), radius=25, remote_ok=True,
                hybrid_ok=True, floor=30000, target=None, strong=None, main_family="analyst",
                stopgap_family="operations", main_titles=(), stopgap_titles=(), skills=(), excludes=(),
                country_indeed="UK", remote_search_location="United Kingdom"):
    """Pure function: answers -> a complete preferences dict (based on the shipped template)."""
    base = json.loads(paths.resource("preferences.example.json").read_text(encoding="utf-8"))
    p = copy.deepcopy(base)
    target = int(target or round(int(floor) * 1.1 / 1000) * 1000)
    strong = int(strong or round(int(floor) * 1.3 / 1000) * 1000)
    p["_note"] = "Your Legwork preferences. Edit freely; see docs/CONFIG.md for every field."
    p["candidate"] = {"name": name, "apply_email": email, "monitored_email": monitored_email or email, "phone": phone,
                      "linkedin": "", "base_location": town, "available_from": "", "last_salary": None,
                      "has_vehicle": None, "driving_licence": ""}
    p["mission"] = {"statement": "", "runway_weeks_from": "", "runway_weeks": None}
    p["salary"] = {"floor": int(floor), "target": target, "strong": strong}
    commutable = [t.lower() for t in [town, *_split(nearby)]]
    p["location"].update({"commutable": commutable, "search_town": town, "search_county": "",
                          "search_radius_miles": int(radius), "remote_ok": bool(remote_ok), "hybrid_ok": bool(hybrid_ok),
                          "relocate": False, "country_indeed": country_indeed,
                          "remote_search_location": remote_search_location})

    def track(key, fam, custom_titles, label, bonus):
        f = FAMILIES.get(fam, {"titles": [], "skills": [], "searches": [], "workstyle": ["remote", "hybrid", "onsite"],
                               "label": "Custom"})
        titles = _split(custom_titles) or f["titles"]
        return {"label": f"{label} ({f['label'].lower()})", "weight_bonus": bonus, "titles": titles,
                "skills": f["skills"], "sectors_bonus": [], "workstyle_pref": f["workstyle"]}, \
            (_split(custom_titles)[:4] or f["searches"])

    main, main_s = track("dream", main_family, main_titles, "Main", 6)
    stop, stop_s = track("stopgap", stopgap_family, stopgap_titles, "Stop-gap", 0)
    p["tracks"] = {"dream": main, "stopgap": stop}
    have = _split(skills) or sorted(set(main["skills"]) | set(stop["skills"]))
    p["likelihood"]["have_skills"] = [s.lower() for s in have]
    p["likelihood"]["sectors_with_years"] = []
    searches = []
    for t in main_s:
        if remote_ok:
            searches.append(["dream", t, "remote"])
        searches.append(["dream", t, "local"])
    searches += [["stopgap", t, "local"] for t in stop_s]
    p["harvest"]["searches"] = searches
    p["scoring"]["employer_exclude"] = [e.lower() for e in _split(excludes)]
    return p


def run(args) -> int:
    """Entry for `jobhunt init`. `args` is the argparse namespace from cli.py."""
    interactive = not args.yes
    dest = paths.prefs_path()
    if dest.exists() and not args.force:
        print(f"{dest} already exists - use --force to overwrite (your old file is backed up).")
        return 1
    if interactive:
        print("Legwork setup - press Enter to accept a [default]. Everything stays on this computer.\n")
    name = _ask("Your name", args.name or "", interactive) or "Your Name"
    email = _ask("Email for applications (optional)", args.email or "", interactive)
    monitored = _ask("Inbox your AI assistant should watch for replies (optional)", args.monitored_email or email,
                     interactive)
    phone = _ask("Phone for applications (optional)", args.phone or "", interactive)
    town = _ask("Home town or city (used for local searches)", args.town or "London", interactive)
    nearby = _ask("Nearby towns you would commute to (comma separated)", ", ".join(_split(args.nearby)), interactive)
    radius = _ask("Local search radius in miles", args.radius, interactive, int)
    remote_ok = _ask_bool("Open to remote roles?", not args.no_remote, interactive)
    hybrid_ok = _ask_bool("Open to hybrid roles?", not getattr(args, "no_hybrid", False), interactive)
    floor = _ask("Lowest salary you would accept (GBP/year)", args.floor, interactive, int)
    target = _ask("Target salary", args.target or round(floor * 1.1 / 1000) * 1000, interactive, int)
    main_family = _ask_family("\nMain track - the kind of role you most want:", args.main_family, interactive)
    main_titles = args.main_titles or ""
    if main_family == "custom":
        main_titles = _ask("Job titles for your main track (comma separated)", main_titles, interactive)
    stop_family = _ask_family("\nStop-gap track - roles you would take to keep income coming in:", args.stopgap_family,
                              interactive)
    stop_titles = args.stopgap_titles or ""
    if stop_family == "custom":
        stop_titles = _ask("Job titles for your stop-gap track (comma separated)", stop_titles, interactive)
    excludes = _ask("Employers to never show (comma separated, optional)", ", ".join(_split(args.exclude)), interactive)

    imported_skills = []
    if args.from_cv:
        from . import cvimport
        res = cvimport.import_cv(args.from_cv, name=name, email=email, phone=phone, town=town,
                                 force=args.force)
        imported_skills = res["skills"]
        print(f"\nRead {res['chars']} characters from {args.from_cv}")
        print(f"  skills found: {', '.join(imported_skills) or 'none recognised'}")
        print(f"  roles found:  {res['roles']}  -> {res['path']}")
        print("  Open that file and replace every TODO with your real wording. Nothing was invented.")

    prefs = build_prefs(name=name, email=email, monitored_email=monitored, phone=phone, town=town, nearby=nearby,
                        radius=radius, remote_ok=remote_ok, hybrid_ok=hybrid_ok, floor=floor, target=target,
                        main_family=main_family, stopgap_family=stop_family, main_titles=main_titles,
                        stopgap_titles=stop_titles, skills=args.skills or imported_skills or (), excludes=excludes)
    if dest.exists():
        dest.replace(dest.with_suffix(".json.bak"))
    dest.write_text(json.dumps(prefs, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {dest}")
    if not paths.cv_content_path().exists():
        print("Next: create your CV facts - `jobhunt init --from-cv my_cv.pdf --force`, or copy the example:\n"
              f"      {paths.resource('cv_content.example.json')}\n   -> {paths.cv_content_path()}")
    print("Then: `jobhunt run` to harvest and score, `jobhunt serve` to open the dashboard.")
    return 0
