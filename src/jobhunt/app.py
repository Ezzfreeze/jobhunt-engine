#!/usr/bin/env python3
"""JobHunt local app — interactive dashboard with Draft CV / Apply buttons.

Draft CV builds instantly; Apply / AI sweeps are handed to the user's AI (jobhunt.dispatch). Once a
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
        apply_s = {"done": "done", "doing": "doing", "queued": "queued"}.get(t.get("apply"), "none")
        own = 1 if jid in apps else 0
        if own:
            apply_s = apps[jid]  # 'applied' / 'prepared' / later stages from the application log
        has_pdf = draft == "done" and os.path.exists(cv_pdf(j))
        try:
            from . import cover_letter
            cover = cover_letter.state(j, t.get("cover_letter"))
        except Exception:
            cover = {"state": "none"}
        state[jid] = {"draft": draft, "apply": apply_s, "cover": cover,
                      "cv_url": (f"/pdf/{jid}" if has_pdf else f"/cv/{jid}") if draft == "done" else None,
                      "cv_docx": f"/cv/{jid}" if draft == "done" else None,
                      "applied_here": cc.get((j.get("company") or "").strip().lower(), 0) - own}
    return state


def state_html(scored, state):
    from . import jobs_page
    return {j["job_id"]: {"cvslot": jobs_page.render_cvslot(j["job_id"], state.get(j["job_id"], {})),
                          "apply": jobs_page.render_apply(j["job_id"], state.get(j["job_id"], {})),
                          "cover": jobs_page.render_coverslot(j["job_id"], state.get(j["job_id"], {}))}
            for j in scored}


def trust_banner() -> str:
    """One-time Claude folder-trust banner (Jobs + Automations), or ''."""
    from . import ai_session, ui
    try:
        need = ai_session.needs_trust_step()
    except Exception:
        need = None
    if not need:
        return ""
    sig = f"{need['reason']}"
    return (f'<div class="trustbn" id="trustbanner" data-sig="{ui.e(sig)}" role="status"><div class="tx">'
            f'<b>One-time step: let Claude work in your JobHunt folder.</b> Claude Code asks you to trust a folder '
            f'before it can work there on its own - until then, Apply and AI sweeps wait in the queue '
            f'({ui.e(need["reason"])}).<ol class="steps"><li>Press <b>Open Claude here</b> - a window opens.</li>'
            f'<li>Answer <b>Yes</b> when it asks to trust this folder.</li>'
            f'<li><b>Close that window</b> (type <code>/exit</code>, or click its X).</li></ol></div>'
            f'<button class="btn sm" data-openai>Open Claude here</button>'
            f'<button class="btn xs icon ghost" data-dismiss title="Hide for now">&times;</button></div>')


def ai_button() -> str:
    """Top-bar button to start an interactive session with the user's AI any time."""
    from . import dispatch, ai_session
    try:
        key = dispatch.worker_key()
    except Exception:
        key = None
    if not key:
        return ""
    name = ai_session.CLI_NAMES.get(key, key)
    return (f'<button class="btn" data-openai title="Open a {name} session in your JobHunt folder - watch or steer '
            f'the work">Open {name} session</button>')


def shell_ctx(conn, snap=None, hide_run=False, banner=False):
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
    top = ai_button() + top
    return {"banner": trust_banner() if banner else "", "status": {"label": label, "dot": dot, "rows": [("Next scan", (__import__("datetime").datetime.fromisoformat(sched["next"]).strftime("%a %H:%M") if sched.get("next") else "—")),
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
        if self.path.startswith("/cover/"):
            from . import cover_page
            return cover_page.handle_get(self)
        if self.path.startswith("/profile/job/"):
            from . import profile, profile_page
            jid = self.path[len("/profile/job/"):].split("?")[0]
            self._send(200, json.dumps(profile_page.public_job(profile.job_get(jid)), ensure_ascii=False), "application/json")
            return
        if self.path.startswith("/profile/template-preview"):
            from urllib.parse import urlparse, parse_qs
            from . import profile
            q = parse_qs(urlparse(self.path).query)
            html_ = profile.template_preview((q.get("t") or [""])[0], (q.get("p") or [""])[0])
            if html_ is None:
                self._send(404, "templates not installed", "text/plain")
            else:   # shown in a sandboxed iframe; no scripts
                self._send(200, html_, extra={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline' data:; "
                                                                        "img-src data: blob:; font-src data:; sandbox"})
            return
        if self.path.startswith("/profile"):
            from . import profile_page, ui
            body, script = profile_page.build(prefs)
            self._send(200, ui.shell("profile", "Profile", body, **shell_ctx(conn), script=script))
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
            self._send(200, ui.shell("automations", "Automations", body, **shell_ctx(conn, snap, hide_run=True, banner=True), script=script))
            return
        if self.path.startswith("/state"):
            scored = load_scored(conn, prefs)
            self._send(200, json.dumps(state_html(scored, build_state(conn, scored)), ensure_ascii=False),
                       "application/json")
            return
        if self.path.startswith("/trust"):
            # Polled by the banner after "Open Claude here": flips it to the green confirmation.
            from . import ai_session
            try:
                st = ai_session.trust_state("claude")
            except Exception:
                st = None
            self._send(200, json.dumps({"trusted": st}), "application/json")
            return
        if self.path.startswith("/tasks"):
            rows = dbmod.list_tasks(conn, "all")
            self._send(200, json.dumps([dict(r) for r in rows], ensure_ascii=False), "application/json")
            return
        scored = load_scored(conn, prefs)
        state = build_state(conn, scored)
        apps = [dict(r) for r in conn.execute("SELECT title, company, url, stage, applied_at FROM applications")]
        from . import jobs_page, ui
        try:
            from . import advert_read
            reads = advert_read.read_states(advert_read.conn(), [j["job_id"] for j in scored])
        except Exception:
            reads = None
        body, script = jobs_page.build(scored, prefs, state, apps, reads=reads)
        self._send(200, ui.shell("jobs", "Jobs", body, **shell_ctx(conn, banner=True), script=script))

    def _origin_ok(self) -> bool:
        """Only accept clicks from this dashboard itself (blocks cross-site POSTs)."""
        origin = self.headers.get("Origin")
        return not origin or origin in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}")

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json")

    def _profile_post(self):
        """/profile/action (JSON) and /profile/upload (multipart). Same-origin AND the X-JobHunt header -
        a plain cross-site form can't set custom headers, so these can't be forged from another site."""
        from . import profile, profile_page
        ln = int(self.headers.get("Content-Length", "0") or 0)
        if not self._origin_ok() or self.headers.get("X-JobHunt") != "1":
            if 0 < ln <= 256 * 1024:
                self.rfile.read(ln)   # drain first: answering early resets the socket on Windows
            return self._json(403, {"ok": False, "error": "forbidden"})
        if self.path == "/profile/upload":
            if ln > profile.UPLOAD_MAX_BYTES + 64 * 1024:
                return self._json(413, {"ok": False, "error": "file is too big (max 5 MB)"})
            ctype = self.headers.get("Content-Type", "")
            if not ctype.startswith("multipart/form-data"):
                return self._json(400, {"ok": False, "error": "expected a file upload"})
            fname, data = parse_multipart(ctype, self.rfile.read(ln), "cv")
            if data is None:
                return self._json(400, {"ok": False, "error": "no file in the upload"})
            return self._json(*profile_page.handle_upload(fname, data))
        if ln > 256 * 1024:
            return self._json(413, {"ok": False, "error": "request too large"})
        try:
            data = json.loads(self.rfile.read(ln) or b"{}")
        except ValueError:
            return self._json(400, {"ok": False, "error": "bad JSON"})
        return self._json(*profile_page.handle_action(data))

    def do_POST(self):
        if self.path in ("/profile/action", "/profile/upload"):
            return self._profile_post()
        if self.path != "/action":
            self._send(404, "{}", "application/json")
            return
        ln = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(min(ln, 256 * 1024)) if ln else b""   # read first: answering early resets the socket on Windows
        if not self._origin_ok():
            self._send(403, json.dumps({"ok": False, "error": "forbidden origin"}), "application/json")
            return
        try:
            data = json.loads(raw or b"{}")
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
        if action == "open_ai_session":
            from . import ai_session
            self._send(200, json.dumps(ai_session.open_session(data.get("ai"))), "application/json")
            return
        if action == "kick":
            # Trust just confirmed: start queued hand-offs now instead of waiting for the next poll.
            from . import dispatch
            dispatch.kick_async()
            self._send(200, json.dumps({"ok": True}), "application/json")
            return
        if action == "run":
            from . import automation
            self._send(200, json.dumps(automation.trigger(data.get("automation"))), "application/json")
            return
        if action == "skip_job":
            from . import fit_feedback
            chips = data.get("chips") if isinstance(data.get("chips"), list) else []
            self._send(200, json.dumps(fit_feedback.skip_job(str(data.get("job_id") or ""), str(data.get("reason") or ""),
                                                             chips, trigger="dashboard")), "application/json")
            return
        if action in ("cover_letter", "cover_save", "cover_confirm"):
            from . import cover_page
            return self._json(*cover_page.handle_action(data))
        if action not in ("draft_cv", "apply", "refresh"):
            self._send(400, json.dumps({"ok": False, "error": "bad action"}), "application/json")
            return
        conn = dbmod.init_db()
        tid = dbmod.enqueue_task(conn, data.get("job_id"), action)
        if action == "draft_cv" and data.get("job_id"):
            # Drafting needs no AI - build it now so the button responds in seconds.
            threading.Thread(target=build_cv_now, args=(tid, data.get("job_id")), daemon=True).start()
        elif action == "apply":
            from . import dispatch
            dispatch.kick_async()   # hand it straight to the user's AI (Apply needs a browser + a human Submit)
        self._send(200, json.dumps({"ok": True, "task_id": tid, "instant": action == "draft_cv"}), "application/json")


def parse_multipart(ctype: str, body: bytes, field: str):
    """(filename, bytes) of one file field from a multipart/form-data body, or (None, None)."""
    from email.parser import BytesParser
    from email.policy import HTTP
    msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + ctype.encode("latin-1") + b"\r\n\r\n" + body)
    if not msg.is_multipart():
        return None, None
    for part in msg.iter_parts():
        if part.get_param("name", header="content-disposition") == field:
            return part.get_filename() or "", part.get_payload(decode=True)
    return None, None


def build_cv_now(task_id, job_id):
    """Build the tailored DOCX + PDF straight away, mark the task, and log it on the Automations page."""
    from . import automation, tools
    conn = dbmod.init_db()
    try:
        dbmod.set_task(conn, task_id, "doing")
        out = tools.draft_cv(job_id)
        if "error" in out:
            raise ValueError(out["error"])
        dbmod.set_task(conn, task_id, "done", "built: " + os.path.basename(out["pdf"]))
        row = conn.execute("SELECT title, company FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        what = f"{row['title']} @ {row['company']}" if row else job_id
        automation.log_run(automation.conn(), "cv_draft", 1, 1, f"{what} - DOCX + PDF", "ok", "dashboard")
    except Exception as e:  # visible reason instead of a silently stuck task
        dbmod.set_task(conn, task_id, "failed", f"build failed: {e}"[:200])
        automation.log_run(automation.conn(), "cv_draft", None, None, f"build failed for {job_id}: {e}"[:160],
                           "failed", "dashboard")


def main(port=None, host=None, open_browser=False, dispatch_poller=True):
    """Serve the dashboard until Ctrl+C."""
    global HOST, PORT
    HOST = host or HOST
    PORT = int(port or PORT)
    dbmod.init_db()
    if dispatch_poller:
        from . import dispatch
        dispatch.poller(60)   # hands queued tasks to the user's AI, one at a time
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
