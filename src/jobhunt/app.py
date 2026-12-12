#!/usr/bin/env python3
"""JobHunt local app — interactive dashboard with Draft CV / Apply buttons.

Buttons enqueue tasks into agent_tasks; Claude drains them in-session. Once a
Draft CV is generated (file exists in ~/.jobhunt/cv/), the Draft button is replaced by
a thumbnail link that opens the CV (served from /cv/<job_id>). The page polls
/state every few seconds so this updates live.

  jobhunt serve                   # then open http://127.0.0.1:8765
"""
import os, sys, json, datetime, re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import db as dbmod
from . import report as reportmod
from . import score as scoremod

HOST, PORT = "127.0.0.1", int(os.environ.get("JOBHUNT_PORT", "8765"))
from . import paths
DOCX_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:40] or "role"


def _cv_stem():
    """File stem from the profile name, e.g. "Alex_Morgan_CV"."""
    try:
        name = scoremod.load_prefs().get("candidate", {}).get("name") or "Candidate"
    except Exception:
        name = "Candidate"
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") + "_CV"


def cv_path(job):
    return os.path.join(str(paths.cv_dir()), f"{_cv_stem()}_{_slug(job.get('company'))}_{_slug(job.get('title'))}.docx")


def cv_pdf(job):
    return cv_path(job)[:-5] + ".pdf"


def hydrate(row):
    j = dict(row)
    for k in ("breakdown", "reasons", "flags"):
        raw = j.get(k + "_json")
        try:
            j[k] = json.loads(raw) if raw else None
        except Exception:
            j[k] = None
        if j[k] is None:  # hand-logged rows store JSON 'null' -> keep the board rendering
            j[k] = {} if k == "breakdown" else []
    j["workstyle"] = j.get("workstyle") or "unknown"
    j["track"] = j.get("track") or "dream"
    j["excluded"] = bool(j.get("excluded"))
    return j


def load_scored(conn, prefs):
    rows = conn.execute(
        "SELECT * FROM jobs WHERE excluded=0 AND score>=? AND coalesce(status,'new') NOT IN "
        "('applied','rejected','skipped','closed','dead','nolink') ORDER BY score DESC",
        (prefs["report"]["min_score_to_list"],)).fetchall()
    return [hydrate(r) for r in rows]


def task_statuses(conn):
    out, rank = {}, {"queued": 1, "doing": 2, "failed": 1, "done": 3}
    for r in conn.execute("SELECT job_id, action, status FROM agent_tasks WHERE job_id IS NOT NULL ORDER BY task_id"):
        d = out.setdefault(r["job_id"], {})
        prev = d.get(r["action"])
        if not prev or rank.get(r["status"], 0) >= rank.get(prev, 0):
            d[r["action"]] = r["status"]
    return out


def build_state(conn, scored):
    ts = task_statuses(conn)
    cc = dbmod.applied_company_counts(conn)
    apps = {r["job_id"]: r["stage"] for r in conn.execute("SELECT job_id, stage FROM applications ORDER BY app_id")}
    state = {}
    for j in scored:
        jid = j["job_id"]; t = ts.get(jid, {})
        draft = "done" if os.path.exists(cv_path(j)) else ("queued" if t.get("draft_cv") in ("queued", "doing") else "none")
        apply_s = "done" if t.get("apply") == "done" else ("queued" if t.get("apply") in ("queued", "doing") else "none")
        own = 1 if jid in apps else 0
        if own:
            apply_s = apps[jid]  # 'applied' / 'prepared' / later stages from the application log
        has_pdf = draft == "done" and os.path.exists(cv_pdf(j))
        state[jid] = {"draft": draft, "apply": apply_s,
                      "cv_url": (f"/pdf/{jid}" if has_pdf else f"/cv/{jid}") if draft == "done" else None,
                      "cv_docx": f"/cv/{jid}" if draft == "done" else None,
                      "applied_here": cc.get((j.get("company") or "").strip().lower(), 0) - own}
    return state


def state_html(scored, state):
    from . import jobs_page
    return {j["job_id"]: {"cvslot": jobs_page.render_cvslot(j["job_id"], state.get(j["job_id"], {})),
                          "apply": jobs_page.render_apply(j["job_id"], state.get(j["job_id"], {}))}
            for j in scored}


def shell_ctx(conn, snap=None, hide_run=False):
    """Sidebar counts + status footer + top-bar status shared by every page."""
    from . import automation, ui
    snap = snap or automation.snapshot(automation.conn())
    bad = [i for i in snap["items"] if i["health"] == "failed"]
    warn = [i for i in snap["items"] if i["health"] in ("warn", "stale", "never")]
    sched = snap["sched"]
    n_issues = len(bad) + len(warn) + (1 if snap.get("late") and not snap["sched"].get("wake") else 0)
    label, dot = (("%d automation%s failing" % (len(bad), "s" if len(bad) > 1 else ""), "var(--red-700)") if bad else
                  ("%d issue%s need attention" % (n_issues, "s" if n_issues > 1 else ""), "var(--amber-700)") if warn else ("All automations healthy", "var(--green-700)"))
    from . import score as _sc
    open_n = conn.execute("SELECT count(*) FROM jobs WHERE excluded=0 AND score>=? AND coalesce(status,'new') NOT IN "
                          "('applied','rejected','skipped','closed','dead','nolink')",
                          (_sc.load_prefs()["report"]["min_score_to_list"],)).fetchone()[0]
    apps_n = conn.execute("SELECT count(*) FROM applications WHERE coalesce(stage,'') != 'skipped'").fetchone()[0]
    lh = snap["last_harvest"]
    names = {i["key"]: i["name"] for i in snap["items"]}
    n_att = len(bad) + len(warn)
    top = ('<a href="/automations" class="dim" style="display:flex;align-items:center;gap:8px">%s'
           'Last harvest <span style="color:var(--gray-1000)">%s</span></a>') % (
        ('<span style="color:var(--gray-1000)">%s</span><span style="color:var(--gray-500)">·</span>' % label) if n_att else "",
        ui.ago(lh["started_at"]) if lh else "never")
    if not hide_run:
        top += ('<button class="btn" data-run="daily_scan" title="Re-score the board now">%sRun daily scan</button>' % ui.ICONS["refresh"])
    return {"status": {"label": label, "dot": dot, "rows": [("Next scan", (__import__("datetime").datetime.fromisoformat(sched["next"]).strftime("%a %H:%M") if sched.get("next") else "—")),
                                                             ("Open roles", open_n), ("Applications", apps_n)]},
            "counts": {"jobs": open_n, "automations": n_issues or None}, "top_right": top}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")  # never show a stale board
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        conn = dbmod.init_db()
        prefs = scoremod.load_prefs()
        if self.path.startswith("/cv/"):
            jid = self.path[4:].split("?")[0]
            row = conn.execute("SELECT * FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if row:
                p = cv_path(dict(row))
                if os.path.exists(p) and os.path.abspath(p).startswith(os.path.abspath(str(paths.cv_dir()))):
                    with open(p, "rb") as f:
                        self._send(200, f.read(), DOCX_CT,
                                   {"Content-Disposition": f'inline; filename="{os.path.basename(p)}"'})
                    return
            self._send(404, "CV not found", "text/plain")
            return
        if self.path.startswith("/pdf/"):
            jid = self.path[5:].split("?")[0]
            row = conn.execute("SELECT * FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if row:
                p = cv_pdf(dict(row))
                if os.path.exists(p) and os.path.abspath(p).startswith(os.path.abspath(str(paths.cv_dir()))):
                    with open(p, "rb") as f:
                        self._send(200, f.read(), "application/pdf",
                                   {"Content-Disposition": f'inline; filename="{os.path.basename(p)}"'})
                    return
            self._send(404, "PDF not found", "text/plain")
            return
        if self.path.startswith("/stats"):
            from . import outcomes, stats_page
            oc = outcomes.conn()
            outcomes.enrich(oc)
            st = outcomes.compute(oc)
            from . import ui
            body, script = stats_page.build_shell(st, outcomes.insights(st))
            self._send(200, ui.shell("stats", "Stats", body, **shell_ctx(conn), script=script))
            return
        if self.path.startswith("/design"):
            from . import progress_page, ui
            self._send(200, ui.shell(None, "Design loop", progress_page.build(), **shell_ctx(conn),
                                     script="setTimeout(()=>location.reload(),15000);"))
            return
        if self.path.startswith("/automations"):
            from . import automation, automations_page, ui
            ac = automation.conn()
            snap = automation.snapshot(ac)
            body, script = automations_page.build(snap)
            self._send(200, ui.shell("automations", "Automations", body, **shell_ctx(conn, snap, hide_run=True), script=script))
            return
        if self.path.startswith("/state"):
            scored = load_scored(conn, prefs)
            self._send(200, json.dumps(state_html(scored, build_state(conn, scored)), ensure_ascii=False),
                       "application/json")
            return
        if self.path.startswith("/tasks"):
            rows = dbmod.list_tasks(conn, "all")
            self._send(200, json.dumps([dict(r) for r in rows], ensure_ascii=False), "application/json")
            return
        scored = load_scored(conn, prefs)
        state = build_state(conn, scored)
        apps = [dict(r) for r in conn.execute("SELECT title, company, url, stage, applied_at FROM applications")]
        from . import jobs_page, ui
        body, script = jobs_page.build(scored, prefs, state, apps)
        self._send(200, ui.shell("jobs", "Jobs", body, **shell_ctx(conn), script=script))

    def do_POST(self):
        if self.path != "/action":
            self._send(404, "{}", "application/json")
            return
        # Only accept button clicks from this dashboard itself (blocks cross-site POSTs).
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"):
            self._send(403, json.dumps({"ok": False, "error": "forbidden origin"}), "application/json")
            return
        ln = int(self.headers.get("Content-Length", "0") or 0)
        try:
            data = json.loads(self.rfile.read(ln) or b"{}")
        except Exception:
            data = {}
        action = data.get("action", "draft_cv")
        if action == "wake":
            from . import automation
            self._send(200, json.dumps(automation.set_wake(True)), "application/json")
            return
        if action in ("cadence", "time"):
            from . import automation
            res = (automation.set_cadence(data.get("automation"), data.get("hours") or 0) if action == "cadence"
                   else automation.set_time(data.get("time")))
            self._send(200, json.dumps(res), "application/json")
            return
        if action == "cancel":
            from . import automation
            self._send(200, json.dumps(automation.cancel(data.get("automation"))), "application/json")
            return
        if action in ("pause", "resume"):
            from . import automation
            self._send(200, json.dumps(automation.set_enabled(data.get("automation"), action == "resume")), "application/json")
            return
        if action == "run":
            from . import automation
            self._send(200, json.dumps(automation.trigger(data.get("automation"))), "application/json")
            return
        if action not in ("draft_cv", "apply", "refresh"):
            self._send(400, json.dumps({"ok": False, "error": "bad action"}), "application/json")
            return
        conn = dbmod.init_db()
        tid = dbmod.enqueue_task(conn, data.get("job_id"), action)
        self._send(200, json.dumps({"ok": True, "task_id": tid}), "application/json")


def main(port=None, host=None, open_browser=False):
    """Serve the dashboard until Ctrl+C."""
    global HOST, PORT
    HOST = host or HOST
    PORT = int(port or PORT)
    dbmod.init_db()
    url = f"http://{HOST}:{PORT}"
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"JobHunt dashboard -> {url}  (Ctrl+C to stop)")
    if open_browser:
        import webbrowser
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
