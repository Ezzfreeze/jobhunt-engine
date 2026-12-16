#!/usr/bin/env python3
"""Application outcomes: evidence log + analytics.

Every decline / progression is logged as an event with its SOURCE (gmail message id,
Indeed/LinkedIn message, phone call...) so the stats are traceable, not remembered.

Tables (created on demand in ~/.jobhunt/data/jobs.db):
  app_events(event_id, app_id, at, kind, source, ref, note)
     kind: applied | ack | progress | screening | assessment | interview | offer | rejected | closed
  applications gains: role_family, track, workstyle, pay_min, channel, predicted_like

CLI
  python -m legwork.outcomes enrich                       # fill family/pay/workstyle/channel
  python -m legwork.outcomes log <app_id> <kind> <YYYY-MM-DD> <source> [ref] [note]
  python -m legwork.outcomes events [app_id]
  python -m legwork.outcomes stats                        # text summary
Logging an event also moves applications.stage forward (never backwards from a
decision, except an 'offer' / later stage which always wins).
"""
import datetime, json, os, re, sqlite3, sys
from collections import Counter, defaultdict

from . import paths
GHOST_DAYS = 14  # no response after this many days = ghosted

PROGRESS_KINDS = ("progress", "screening", "assessment", "interview", "offer")
STAGE_RANK = {"prepared": 0, "applied": 1, "ack": 1, "progress": 2, "screening": 2, "assessment": 3,
              "interview": 4, "offer": 5, "rejected": 6, "closed": 6}

FAMILIES = [  # first match wins - order matters
    ("Document control & quality", r"document control|quality|compliance|\bqa\b|health and safety|h&s"),
    ("Process & transformation", r"process|transformation|improvement|continuous|change manager"),
    ("Planning & scheduling", r"planner|scheduler|expeditor|production controller|pipeline"),
    ("PMO & project", r"pmo|project|programme|portfolio"),
    ("Analyst & systems", r"analyst|business partner|data|systems|erp|consultant|d365|dynamics"),
    ("Supervision & site", r"supervisor|team leader|field manager|head of department|site|area|manager"),
]

# Facts for applications with no board row (hand-entered, private): data/manual_facts.json
# maps "Title" or "Title|FirstWordOfCompany" -> {"workstyle": "...", "pay_min": 40000}
def _load_manual():
    p = paths.data_dir() / "manual_facts.json"
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}




def conn():
    from . import db as dbmod
    dbp = str(paths.db_path())
    c = sqlite3.connect(dbp, timeout=10)
    c.row_factory = sqlite3.Row
    if dbmod.schema_ready(c, "outcomes", dbp):
        return c
    c.execute("""CREATE TABLE IF NOT EXISTS app_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT, app_id INTEGER NOT NULL, at TEXT NOT NULL,
        kind TEXT NOT NULL, source TEXT, ref TEXT, note TEXT,
        UNIQUE(app_id, kind, at))""")
    c.execute("CREATE INDEX IF NOT EXISTS idx_app_events_app ON app_events(app_id)")
    have = {r[1] for r in c.execute("PRAGMA table_info(applications)")}
    for col, typ in (("role_family", "TEXT"), ("track", "TEXT"), ("workstyle", "TEXT"),
                     ("pay_min", "INTEGER"), ("channel", "TEXT"), ("predicted_like", "INTEGER")):
        if col not in have:
            c.execute(f"ALTER TABLE applications ADD COLUMN {col} {typ}")
    c.commit()
    dbmod.mark_schema_ready(c, "outcomes", dbp)
    return c


def family(title):
    t = (title or "").lower()
    for name, pat in FAMILIES:
        if re.search(pat, t):
            return name
    return "Other"


def channel(method):
    m = (method or "").lower()
    if "indeed" in m:
        return "Indeed"
    if "reed" in m:
        return "Reed"
    if "linkedin" in m:
        return "LinkedIn"
    return "Company site / ATS"


def enrich(c):
    apps = [dict(r) for r in c.execute("SELECT * FROM applications")]
    if not apps:
        return 0
    jobs = {r["job_id"]: dict(r) for r in c.execute(
        "SELECT * FROM jobs WHERE job_id IN (SELECT job_id FROM applications WHERE job_id IS NOT NULL)")}
    manual = _load_manual()
    n = 0
    changed = 0
    for a in apps:
        j = jobs.get(a["job_id"]) or {}
        bd = {}
        raw_bd = j.get("breakdown_json")
        if raw_bd:
            try:
                bd = json.loads(raw_bd) or {}
            except Exception:
                pass
        man = manual.get(a["title"]) or manual.get(f"{a['title']}|{(a['company'] or '').split()[0]}") or {}
        pay = j.get("salary_min") or man.get("pay_min")
        if not pay and j.get("salary_text"):
            from . import score
            pay = score.parse_salary(j["salary_text"])[0]
        fam = family(a["title"])
        vals = dict(role_family=fam,
                    track=j.get("track") or ("dream" if fam in (
                        "Process & transformation", "PMO & project", "Analyst & systems",
                        "Document control & quality") else "stopgap"),
                    workstyle={"field": "onsite"}.get(j.get("workstyle"), j.get("workstyle")) or man.get("workstyle") or "unknown",
                    pay_min=pay, channel=channel(a["method"]),
                    predicted_like=a.get("predicted_like") or bd.get("likelihood"))
        if any(a.get(k) != v for k, v in vals.items()):
            c.execute("UPDATE applications SET role_family=?, track=?, workstyle=?, pay_min=?, channel=?, "
                      "predicted_like=? WHERE app_id=?", (*vals.values(), a["app_id"]))
            changed += 1
        n += 1
    if changed:
        c.commit()
    return n


def log(c, app_id, kind, at, source, ref="", note=""):
    kind = kind.lower()
    c.execute("INSERT OR IGNORE INTO app_events (app_id, at, kind, source, ref, note) VALUES (?,?,?,?,?,?)",
              (int(app_id), at, kind, source, ref, note))
    a = c.execute("SELECT stage FROM applications WHERE app_id=?", (int(app_id),)).fetchone()
    if a and (kind not in ("applied", "ack") or (kind == "ack" and (a["stage"] or "").lower() == "prepared")):
        cur = (a["stage"] or "applied").lower()
        if cur in ("skipped",):
            pass
        elif kind == "offer" or STAGE_RANK.get(kind, 0) >= STAGE_RANK.get(cur, 0) or cur in ("applied", "prepared"):
            new = "screening" if kind == "progress" else kind
            c.execute("UPDATE applications SET stage=?, updated_at=? WHERE app_id=?",
                      (new, datetime.datetime.now().isoformat(timespec="seconds"), int(app_id)))
    c.commit()


# ------------------------------------------------------------------ analytics
def outcome(a, events, today):
    """progressed | declined | ghosted | awaiting | skipped | closed (pre-apply closure)."""
    st = (a["stage"] or "").lower()
    kinds = {str(e.get("kind") or "").lower() for e in events}
    advert_closed = any(str(e.get("kind") or "").lower() == "closed"
                        and str(e.get("source") or "").lower() in ("browser", "fetch", "person")
                        for e in events)
    if st == "skipped":
        return "skipped"
    if st == "closed" and advert_closed:
        return "closed"
    if st in ("screening", "assessment", "interview", "offer") or kinds & set(PROGRESS_KINDS):
        return "progressed"
    if st in ("rejected", "closed"):
        return "declined"
    d = _date(a["applied_at"])
    if d and (today - d).days >= GHOST_DAYS:
        return "ghosted"
    return "awaiting"


def _date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except Exception:
        return None


def pay_band(p):
    if not p:
        return "Not stated"
    if p < 35000:
        return "Under £35k"
    if p < 40000:
        return "£35–40k"
    if p < 45000:
        return "£40–45k"
    return "£45k+"


def like_band(l):
    if l is None:
        return "Not scored"
    return "Under 40%" if l < 40 else ("40–59%" if l < 60 else "60%+")


def compute(c, today=None):
    today = today or datetime.date.today()
    apps = [dict(r) for r in c.execute("SELECT * FROM applications ORDER BY app_id")]
    ev = defaultdict(list)
    for e in c.execute("SELECT * FROM app_events ORDER BY at"):
        ev[e["app_id"]].append(dict(e))
    rows = []
    for a in apps:
        o = outcome(a, ev[a["app_id"]], today)
        if o in ("skipped", "closed"):
            continue
        decided = [e for e in ev[a["app_id"]] if e["kind"] not in ("applied", "ack", "note", "closed")]
        d0, d1 = _date(a["applied_at"]), (_date(decided[0]["at"]) if decided else None)
        rows.append({**a, "outcome": o, "events": ev[a["app_id"]],
                     "days_to_reply": (d1 - d0).days if (d0 and d1) else None,
                     "pay_band": pay_band(a.get("pay_min")), "like_band": like_band(a.get("predicted_like"))})

    tot = Counter(r["outcome"] for r in rows)
    replied = tot["progressed"] + tot["declined"]
    dims = {}
    for key, label, order in (
            ("role_family", "Role type", [f for f, _ in FAMILIES] + ["Other"]),
            ("track", "Track", ["dream", "stopgap"]),
            ("workstyle", "Work style", ["remote", "hybrid", "onsite", "unknown"]),
            ("pay_band", "Pay (bottom of range)", ["£45k+", "£40–45k", "£35–40k", "Under £35k", "Not stated"]),
            ("channel", "Applied via", ["Indeed", "Reed", "LinkedIn", "Company site / ATS"]),
            ("like_band", "Our predicted chance (current model)", ["60%+", "40–59%", "Under 40%", "Not scored"])):
        g = defaultdict(Counter)
        for r in rows:
            g[r.get(key) or "unknown"][r["outcome"]] += 1
        cats = [k for k in order if k in g] + sorted(k for k in g if k not in order)
        dims[key] = {"label": label, "rows": [{"cat": k, **{o: g[k][o] for o in
                     ("progressed", "declined", "ghosted", "awaiting")}, "n": sum(g[k].values())} for k in cats]}

    days = [r["days_to_reply"] for r in rows if r["days_to_reply"] is not None]
    by_day = Counter(str(r["applied_at"] or "")[:10] for r in rows if r["applied_at"])
    remote_prog = sorted((r for r in rows if r["outcome"] == "progressed"),
                         key=lambda r: -(r.get("pay_min") or 0))
    return {
        "today": today.isoformat(), "rows": rows, "total": len(rows), "counts": dict(tot),
        "replied": replied,
        "response_rate": round(100 * replied / len(rows)) if rows else 0,
        "progress_rate": round(100 * tot["progressed"] / len(rows)) if rows else 0,
        "progress_of_replies": round(100 * tot["progressed"] / replied) if replied else 0,
        "median_days_to_reply": sorted(days)[len(days) // 2] if days else None,
        "dims": dims, "by_day": dict(sorted(by_day.items())), "best_progressed": remote_prog[:5],
    }


def insights(s):
    """Plain-English reads. Small numbers are flagged, not hidden."""
    out = []
    n = s["total"]
    if n < 50 or s["replied"] < 15:
        out.append(f"Early data: {n} applications, {s['replied']} replies. Treat patterns as hints, "
                   f"not proof - they firm up after ~50 applications / ~15 replies.")
    # the goal first: best-paid remote role
    ws = {r["cat"]: r for r in s["dims"]["workstyle"]["rows"]}
    pb = {r["cat"]: r for r in s["dims"]["pay_band"]["rows"]}
    rem = ws.get("remote")
    if rem:
        out.append(f"Goal check - remote: {rem['progressed']} of {rem['n']} progressed, {rem['declined']} declined, "
                   f"{rem['awaiting'] + rem['ghosted']} still silent. Remote roles have not converted yet.")
    hi = [pb[k] for k in ("£45k+", "£40–45k") if k in pb]
    if hi:
        n_, p_, d_ = sum(r["n"] for r in hi), sum(r["progressed"] for r in hi), sum(r["declined"] for r in hi)
        out.append(f"Goal check - £40k+: {p_} of {n_} progressed, {d_} declined. The pay ceiling that gets a reply "
                   f"is not proven above £40k yet.")
    for key in ("role_family", "workstyle", "pay_band"):
        d = s["dims"][key]
        rows = [r for r in d["rows"] if r["n"] >= 3]
        best = max(rows, key=lambda r: (r["progressed"] / r["n"], r["n"]), default=None)
        worst = max(rows, key=lambda r: (r["declined"] / r["n"], r["n"]), default=None)
        if best and best["progressed"] >= 2:
            out.append(f"{d['label']}: '{best['cat']}' converts best - {best['progressed']} of {best['n']}.")
        elif best and best["progressed"] == 1:
            best = None   # one result is not a pattern - say nothing rather than mislead
        if worst and worst["declined"] >= 2 and worst is not best:
            out.append(f"{d['label']}: '{worst['cat']}' is declined most - {worst['declined']} of {worst['n']}.")
    lb = {r["cat"]: r for r in s["dims"]["like_band"]["rows"]}
    top = lb.get("60%+")
    if top and top["declined"] > top["progressed"]:
        out.append(f"Calibration: of {top['n']} roles we rated 60%+, {top['declined']} were declined and only "
                   f"{top['progressed']} progressed - predictions run optimistic; recalibrate likelihood.base in preferences.json.")
    if s["median_days_to_reply"] is not None:
        out.append(f"Typical time to a reply: {s['median_days_to_reply']} days. "
                   f"No reply after {GHOST_DAYS} days counts as ghosted.")
    return out


def main():
    c = conn()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    if cmd == "enrich":
        print("enriched", enrich(c))
    elif cmd == "log":
        a = sys.argv[2:] + ["", ""]
        log(c, a[0], a[1], a[2], a[3], a[4], a[5])
        print("logged")
    elif cmd == "events":
        q = "SELECT e.*, a.title, a.company FROM app_events e JOIN applications a USING(app_id)"
        args = ()
        if len(sys.argv) > 2:
            q += " WHERE app_id=?"; args = (int(sys.argv[2]),)
        for r in c.execute(q + " ORDER BY at", args):
            print(f"{r['at'][:10]} #{r['app_id']:<3} {r['kind']:<10} {r['title'][:38]:<38} {r['source']} {r['ref'] or ''}")
    else:
        enrich(c)
        s = compute(c)
        print(f"{s['total']} applications · {s['counts']} · response {s['response_rate']}% · "
              f"progress {s['progress_rate']}%")
        for k, d in s["dims"].items():
            print(f"\n{d['label']}")
            for r in d["rows"]:
                print(f"  {r['cat']:<28} n={r['n']:<3} prog={r['progressed']} decl={r['declined']} "
                      f"await={r['awaiting']} ghost={r['ghosted']}")
        print("\n" + "\n".join("- " + i for i in insights(s)))


if __name__ == "__main__":
    main()
