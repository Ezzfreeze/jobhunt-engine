#!/usr/bin/env python3
"""Build a fully fictional demo database so every page has something to show.

    legwork demo            # builds a separate demo home (~/.legwork-demo) and opens the dashboard
    legwork demo --no-serve # just build it

The demo never touches your real Legwork home.

Everything here is invented (Alex Morgan, Bristol, made-up companies). Dates are relative to
today so the demo never looks stale. Refuses to touch a DB that holds non-demo applications.
"""
import datetime as dt, json, os, random, shutil, sqlite3, sys
from pathlib import Path

from . import paths

DEFAULT_DEMO_HOME = Path.home() / ".legwork-demo"

TODAY = dt.date.today()


def day(n, hh=10):
    return (dt.datetime.combine(TODAY, dt.time(hh)) - dt.timedelta(days=n)).isoformat(timespec="seconds")


# (seed index, days ago applied, method, outcome kind or None, days after applying)
APPS = [
    (0, 13, "Indeed Easy Apply", "screening", 3), (1, 12, "company site", "rejected", 5),
    (2, 12, "Indeed Easy Apply", None, 0), (3, 11, "LinkedIn Easy Apply", "interview", 4),
    (4, 11, "company site", "rejected", 2), (5, 10, "Reed", None, 0),
    (8, 10, "company site", "assessment", 6), (9, 9, "Indeed Easy Apply", "rejected", 3),
    (10, 9, "LinkedIn Easy Apply", None, 0), (11, 9, "company site", "screening", 2),
    (13, 8, "Reed", None, 0), (14, 8, "company site", "rejected", 4),
    (16, 8, "Indeed Easy Apply", "rejected", 1), (17, 7, "Indeed Easy Apply", "rejected", 2),
    (18, 7, "company site", "interview", 3), (19, 6, "Reed", None, 0),
    (20, 6, "Indeed Easy Apply", "rejected", 1), (21, 6, "company site", None, 0),
    (23, 5, "Indeed Easy Apply", "closed", 3), (25, 5, "Indeed Easy Apply", "rejected", 2),
    (27, 4, "Reed", None, 0), (28, 4, "company site", "ack", 1),
    (12, 3, "LinkedIn Easy Apply", None, 0), (6, 3, "company site", "rejected", 1),
    (7, 2, "LinkedIn Easy Apply", None, 0),
]
# Fictional, deterministic advert reads: seed index -> (likelihood, CV-backed haves, gaps).
# Indices 31 and 33 stay unread to demonstrate the estimate state on Discover.
READS = {
    0: (86, ("process mapping", "SOPs", "BPMN", "Power BI"), ()),
    1: (83, ("process mapping", "SOPs", "Power BI", "BPMN"), ()),
    2: (80, ("Power BI", "SQL", "data reconciliation", "Excel"), ()),
    3: (78, ("Power BI", "reporting", "document control"), ()),
    4: (64, ("process mapping", "continuous improvement", "KPI reporting"), ("OEE experience",)),
    5: (75, ("Power BI", "SQL", "data reconciliation", "Excel"), ()),
    6: (18, ("requirements", "process mapping", "Excel"), ("degree", "5+ years of SaaS business-analysis experience")),
    7: (41, ("SQL", "Python", "Power BI"), ("Snowflake", "dbt", "quantitative degree")),
    8: (84, ("process mapping", "SOPs", "BPMN", "WMS"), ()),
    9: (64, ("document control", "ISO 9001", "change control"), ()),
    10: (75, ("Power BI", "reporting", "document control"), ()),
    11: (72, ("requirements", "SQL", "process mapping"), ("UAT experience",)),
    12: (72, ("Excel", "SQL", "Power BI", "reporting automation"), ()),
    13: (77, ("process mapping", "SOPs", "Power BI", "automation"), ()),
    14: (80, ("Power Automate", "Python", "process mapping"), ("Power Apps experience",)),
    15: (41, ("shift leadership", "process mapping", "SOPs"), ("10+ years of business-analysis experience",)),
    16: (83, ("shift leadership", "SOPs", "WMS", "health and safety"), ()),
    17: (81, ("shift leadership", "SOPs", "WMS", "health and safety"), ()),
    18: (65, ("shift leadership", "SOPs", "WMS", "health and safety"), ("night-shift availability",)),
    19: (64, ("WMS", "Excel", "KPI reporting"), ("route-planning experience",)),
    20: (74, ("shift leadership", "WMS", "SOPs", "health and safety"), ()),
    21: (68, ("shift leadership", "health and safety", "SOPs", "Lean Six Sigma Yellow Belt"), ("OEE experience",)),
    22: (41, ("shift leadership", "health and safety", "SOPs"), ("SMSTS", "CSCS")),
    23: (78, ("WMS", "Excel", "reporting"), ()),
    24: (41, ("shift leadership", "WMS", "process improvement"), ("Swindon commute", "400-person distribution-centre management")),
    25: (74, ("ISO 9001", "audits", "health and safety"), ()),
    26: (41, ("distribution operations", "WMS", "stock counts"), ("Class 1 HGV licence", "CPC")),
    27: (72, ("shift leadership", "KPI reporting", "process improvement", "health and safety"), ()),
    28: (80, ("Power BI", "SQL", "data reconciliation", "Excel"), ()),
    29: (48, ("continuous improvement", "Lean Six Sigma Yellow Belt", "process mapping"),
          ("Black Belt", "8+ years of experience", "degree")),
    30: (84, ("process mapping", "SOPs", "BPMN", "Power BI"), ()),
    34: (70, ("Power BI", "SQL", "data reconciliation", "reporting automation"), ("DAX", "data modelling")),
    35: (80, ("process mapping", "change control", "requirements", "SOPs"), ()),
    36: (80, ("Power BI", "SQL", "WMS", "stock counts"), ()),
    37: (64, ("process mapping", "BPMN", "SOPs", "Power BI"), ()),
    38: (77, ("requirements", "process mapping", "Excel"), ("UAT experience",)),
    39: (79, ("Power BI", "SQL", "data reconciliation", "Excel"), ()),
    40: (66, ("shift leadership", "SOPs", "WMS", "health and safety"), ("night-shift availability",)),
    41: (83, ("shift leadership", "health and safety", "WMS", "SOPs"), ()),
    42: (72, ("Excel", "KPI reporting", "WMS"), ("production-planning experience",)),
    43: (70, ("IOSH Managing Safely", "health and safety", "audits", "risk assessments"), ()),
    44: (75, ("WMS", "stock counts", "shift leadership", "SOPs"), ()),
    45: (41, ("process mapping", "SOPs", "BPMN"), ("regular on-site work in Manchester",)),
}
# Fictional run history. No jobspy row: the demo home has JobSpy switched off (it is opt-in).
RUNS = [("daily_scan", "schedule"), ("gmail", "claude session"),
        ("reed", "claude session"), ("indeed", "claude session"), ("alerts", "claude session")]


def _seed_read(c, jid, description, result, read_at):
    """Store one fictional advert read the way the reader does (advert cache + review + advert_reads row).
    Kept here so the demo never changes how real reads are saved."""
    import json as _json
    from . import advert_read, rescore_db
    advert_read._cache_put(c, jid, advert_read.Fetched(text=description, origin="harvested", status="ok"))
    pre = c.execute("SELECT score FROM jobs WHERE job_id=?", (jid,)).fetchone()[0]
    rescore_db.add(c, [jid, str(result["likelihood"]), f"auto-read (demo): {result['reason']}",
                       "--haves=" + ";".join(result["haves"]), "--gaps=" + ";".join(result["gaps"][:8])])
    c.execute("INSERT OR REPLACE INTO advert_reads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (jid, "auto-read:demo", "demo", result["likelihood"], result["reason"],
               _json.dumps(result["essential_missing"]), _json.dumps(result["red_flags"]),
               _json.dumps(result["dropped_haves"]), result["salary_found"], result["workstyle_found"],
               result["closing_date"], pre, None, read_at))
    c.commit()


def build(home=None, quiet=True, seed_reads=True):
    """Build the fictional demo into `home` (default ~/.legwork-demo) and point LEGWORK_HOME at it.

    ``seed_reads=False`` leaves a fresh board for tests and demo workflows that exercise unread roles.
    """
    home = Path(home or DEFAULT_DEMO_HOME).expanduser()
    os.environ["LEGWORK_HOME"] = str(home)
    for name in ("preferences", "cv_content"):
        dst = paths.profile_dir() / f"{name}.json"
        if not dst.exists():
            shutil.copyfile(paths.resource(f"{name}.example.json"), dst)
    # The demo is fully offline: JobSpy scraping is opt-in, so a demo home has it switched off.
    prefs_file = paths.prefs_path()
    p = json.loads(prefs_file.read_text(encoding="utf-8"))
    p.setdefault("harvest", {})["jobspy_enabled"] = False
    prefs_file.write_text(json.dumps(p, indent=1, ensure_ascii=False), encoding="utf-8")
    DATA, DB = str(paths.data_dir()), str(paths.db_path())
    SEED = paths.resource("seed_demo.json")
    if os.path.exists(DB):
        c = sqlite3.connect(DB)
        try:
            real = c.execute("SELECT count(*) FROM applications WHERE coalesce(notes,'') NOT LIKE 'demo%'").fetchone()[0]
        except sqlite3.Error:
            real = 0
        c.close()
        if real:
            raise SystemExit(f"refusing: {DB} holds {real} non-demo applications - pick another --home")
        os.remove(DB)

    seed = json.load(open(SEED, encoding="utf-8"))
    for j in seed:
        j["posted"] = (TODAY - dt.timedelta(days=j.pop("posted_days_ago", 0))).isoformat()
    tmp = os.path.join(DATA, "seed_demo.json")
    json.dump(seed, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)

    import contextlib, io
    from . import score, outcomes, automation, advert_read, rescore_db, run_daily
    hush = (lambda: contextlib.redirect_stdout(io.StringIO())) if quiet else contextlib.nullcontext
    with hush():
        run_daily.run(seed_only=tmp, auto_read=False)                          # creates DB + scores the board
    c = outcomes.conn()
    advert_read.ensure_tables(c)
    ids = {j["url"]: score.job_id(j) for j in seed}
    for idx, (like, haves, gaps) in (READS.items() if seed_reads else ()):
        job = seed[idx]
        jid = ids[job["url"]]
        description = job.get("description") or ""
        reason = f"The advert matches the CV's {', '.join(haves[:2])}"
        if gaps:
            reason += f"; {gaps[0]} is not evidenced"
        reason += "."
        result = {
            "likelihood": like, "haves": list(haves), "gaps": list(gaps),
            "essential_missing": [], "dropped_haves": [], "reason": reason,
            "red_flags": [], "salary_found": job.get("salary_text") or None,
            "workstyle_found": job.get("remote") or None, "closing_date": None,
        }
        _seed_read(c, jid, description, result, day(0))

    rnd = random.Random(7)
    for idx, ago, method, kind, after in APPS:
        j = seed[idx]
        jid = ids[j["url"]]
        cur = c.execute("INSERT INTO applications (job_id,title,company,url,applied_at,method,cv_variant,stage,notes,updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (jid, j["title"], j["company"], j["url"], day(ago), method,
                         f"CV_{j['company'].split()[0].lower()} (tailored)", "applied", "demo", day(ago)))
        app_id = cur.lastrowid
        c.execute("UPDATE jobs SET status='applied' WHERE job_id=?", (jid,))
        outcomes.log(c, app_id, "applied", day(ago)[:10], "applications log", method.split()[0])
        if kind:
            src = "gmail" if "LinkedIn" not in method else "linkedin message"
            outcomes.log(c, app_id, kind, day(max(ago - after, 0))[:10], src, f"demo-{rnd.randrange(16**8):08x}",
                         {"rejected": "standard decline", "screening": "recruiter call booked",
                          "interview": "first-stage interview", "assessment": "online assessment sent",
                          "closed": "advert withdrawn", "ack": "application received"}[kind])
    c.commit()
    outcomes.enrich(c)

    a = automation.conn()
    for n in range(10, -1, -1):
        for key, trig in RUNS:
            if key in ("reed", "indeed") and n % 2:
                continue
            found = rnd.randint(8, 60) if key != "gmail" else rnd.randint(0, 4)
            st = "ok" if not (key == "indeed" and n == 4) else "error"
            automation.log_run(a, key, found, rnd.randint(0, found), "demo run" if st == "ok" else "captcha wall - retry later",
                               status=st, trigger=trig, started=day(n, 7), finished=day(n, 7))
    a.commit()

    with hush():
        rescore_db.rescore(c)                                                  # recompute all role rankings from the reads
        c.execute("UPDATE advert_reads SET post_score=(SELECT score FROM jobs WHERE jobs.job_id=advert_reads.job_id)")
        c.commit()
        run_daily.run(seed_only=tmp, auto_read=False)                          # final report with reads/applications
    s = outcomes.compute(outcomes.conn())
    print(f"demo ready: {len(seed)} jobs, {s['total']} applications -> {DB}")
    return {"home": str(home), "jobs": len(seed), "applications": s["total"]}


if __name__ == "__main__":
    build(quiet=False)
