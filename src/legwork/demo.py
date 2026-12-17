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
# advert reads (likelihood overrides) for a few board rows: seed index -> (like, reason, haves, gaps)
READS = {
    0: (72, "Process mapping + SOPs + automation are the whole job; logistics domain matches", "process mapping;SOPs;automation;logistics", "OTC finance"),
    8: (70, "Supply-chain process analyst in a WMS-heavy site - years in exactly this", "WMS;process mapping;supply chain", "SAP"),
    14: (55, "Power Platform automation; has Power Automate, lighter on Power Apps", "power automate;sharepoint;requirements", "power apps depth"),
    6: (18, "Degree + 5 yrs SaaS BA asked; London on-site", "requirements", "degree;5+ yrs;on-site London"),
    7: (15, "Senior analytics engineering stack (Snowflake/dbt)", "sql", "snowflake;dbt;5+ yrs"),
}
# Fictional run history. No jobspy row: the demo home has JobSpy switched off (it is opt-in).
RUNS = [("daily_scan", "schedule"), ("gmail", "claude session"),
        ("reed", "claude session"), ("indeed", "claude session"), ("alerts", "claude session")]


def build(home=None, quiet=True):
    """Build the fictional demo into `home` (default ~/.legwork-demo) and point LEGWORK_HOME at it."""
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
    from . import score, outcomes, automation, rescore_db, run_daily
    hush = (lambda: contextlib.redirect_stdout(io.StringIO())) if quiet else contextlib.nullcontext
    with hush():
        run_daily.run(seed_only=tmp, auto_read=False)                          # creates DB + scores the board
    c = outcomes.conn()
    ids = {j["url"]: score.job_id(j) for j in seed}
    for idx, (like, reason, haves, gaps) in READS.items():
        jid = ids[seed[idx]["url"]]
        rescore_db.add(rescore_db.conn(), [jid, str(like), reason, f"--haves={haves}", f"--gaps={gaps}"])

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
        run_daily.run(seed_only=tmp, auto_read=False)                          # final rescore + report with reads/applications
    s = outcomes.compute(outcomes.conn())
    print(f"demo ready: {len(seed)} jobs, {s['total']} applications -> {DB}")
    return {"home": str(home), "jobs": len(seed), "applications": s["total"]}


if __name__ == "__main__":
    build(quiet=False)
