#!/usr/bin/env python3
"""Legwork local app — interactive dashboard with Draft CV / Apply buttons.

Draft CV builds instantly; Apply / AI sweeps are handed to the user's AI (legwork.dispatch). Once a
Draft CV is generated (file exists in ~/.legwork/cv/), the Draft button is replaced by
a thumbnail link that opens the CV (served from /cv/<job_id>). The page polls
/state every few seconds so this updates live.

  legwork serve                   # then open http://127.0.0.1:8765
"""
import os, sys, json, datetime, re, threading
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import compat, db as dbmod
from . import errlog, web_guard
from . import report as reportmod
from . import score as scoremod

HOST, PORT = "127.0.0.1", int(os.environ.get("LEGWORK_PORT", "8765"))
from . import paths
DOCX_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
CHAT = None          # chat.Chat when the Ask AI panel is on (serve --no-chat turns it off)
READ_ONLY = False    # serve --no-dispatch: a second, read-only dashboard
# /profile/action actions that store, send or redirect a secret (API keys, the mail app password)
SECRET_ACTIONS = frozenset({"ai_env_save", "ai_provider_save", "ai_provider_delete", "ai_provider_test",
                            "ai_provider_models", "ai_save", "imap_test", "imap_save",
                            "imap_scan_confirmations"})


def _mutation_header_ok(headers):
    """Accept the new mutation header and the previous name for this compatibility release."""
    return headers.get("X-Legwork") == "1" or headers.get(compat.LEGACY_MUTATION_HEADER) == "1"


def _token_header(headers):
    """Prefer the new token header, falling back to the previous name for this release."""
    return headers.get("X-Legwork-Token") or headers.get(compat.LEGACY_TOKEN_HEADER) or ""


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:40] or "role"


def _cv_stem(prefs=None):
    """File stem from the profile name, e.g. "Alex_Morgan_CV"."""
    try:
        p = prefs if prefs is not None else scoremod.load_prefs()
        name = p.get("candidate", {}).get("name") or "Candidate"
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
        if not raw or raw == "null":
            j[k] = {} if k == "breakdown" else []
        elif raw == "[]" and k != "breakdown":
            j[k] = []
        elif raw == "{}" and k == "breakdown":
            j[k] = {}
        else:
            try:
                val = json.loads(raw)
            except Exception:
                val = None
            j[k] = ({} if k == "breakdown" else []) if val is None else val
    j["workstyle"] = j.get("workstyle") or "unknown"
    j["track"] = j.get("track") or "dream"
    j["excluded"] = bool(j.get("excluded"))
    return j


def load_scored(conn, prefs):
    rows = conn.execute(
        "SELECT * FROM jobs WHERE excluded=0 AND duplicate_of IS NULL AND score>=? AND coalesce(status,'new') NOT IN "
        "('applied','rejected','skipped','closed','dead','nolink','flagged','removed') ORDER BY score DESC",
        (prefs["report"]["min_score_to_list"],)).fetchall()
    from . import score
    jobs = [hydrate(r) for r in rows]
    reads = None
    try:
        from . import advert_read
        reads = advert_read.read_states(conn, [j["job_id"] for j in jobs])
    except Exception:
        pass
    for job in jobs:
        state_read = reads.get(job["job_id"]) == "read" if reads is not None else True
        job["is_read"] = bool(state_read and score.advert_is_read(job))
    jobs = score.sort_by_likelihood(jobs)
    try:
        from . import track_record
        if track_record.enabled(prefs):
            model = track_record.load_model(conn, prefs=prefs)
            predictions = track_record.predict_many(jobs, model, prefs=prefs)
            jobs = [score.decorate_likelihood(
                dict(job, display_likelihood=(predictions.get(job["job_id"], {}).get("adjusted")
                                              if job["is_read"] else job.get("likelihood"))),
                is_read=job["is_read"])
                for job in jobs]
            jobs = score.sort_by_likelihood(jobs)
    except Exception:
        jobs = [score.decorate_likelihood(job) for job in jobs]
    return jobs


def load_scored_light(conn, prefs):
    """Minimal ordered roles for /state without parsing description or JSON blobs."""
    rows = conn.execute(
        "SELECT job_id, company, title, score, breakdown_json, reasons_json FROM jobs WHERE excluded=0 AND duplicate_of IS NULL AND score>=? "
        "AND coalesce(status,'new') NOT IN ('applied','rejected','skipped','closed','dead','nolink','flagged','removed')",
        (prefs["report"]["min_score_to_list"],)).fetchall()
    jobs = [{"job_id": r["job_id"], "company": r["company"], "title": r["title"], "_ranking_score": r["score"],
             "breakdown_json": r["breakdown_json"], "reasons_json": r["reasons_json"]} for r in rows]
    jobs = scoremod.sort_by_likelihood(jobs)
    try:
        from . import advert_read, track_record
        reads = advert_read.read_states(conn, [job["job_id"] for job in jobs])
        for job in jobs:
            job["is_read"] = reads.get(job["job_id"]) == "read" and scoremod.advert_is_read(job)
            if not job["is_read"]:
                job["likelihood"] = min(scoremod.UNREAD_CAP, scoremod.likelihood_of(job) or 0)
        if track_record.enabled(prefs):
            model = track_record.load_model(conn, prefs=prefs)
            preds = track_record.predict_many(jobs, model, prefs=prefs)
            for job in jobs:
                adjusted = preds.get(job["job_id"], {}).get("adjusted") if job["is_read"] else None
                job["likelihood"] = adjusted if adjusted is not None else scoremod.likelihood_of(job)
                job["_ranking_score"] = job.get("_ranking_score", job.get("score"))
                job.pop("score", None)
    except Exception:
        pass
    for job in jobs:
        job["_ranking_score"] = job.get("_ranking_score", job.get("score"))
        job.pop("score", None)
    return scoremod.sort_by_likelihood(jobs)


def task_statuses(conn):
    out = {}
    for r in conn.execute("SELECT job_id, action, status, result, created_at, task_id FROM agent_tasks "
                           "WHERE job_id IS NOT NULL ORDER BY task_id"):
        tasks = out.setdefault(r["job_id"], {})
        tasks[r["action"]] = r["status"]
        tasks[f"{r['action']}_result"] = r["result"]
        tasks[f"{r['action']}_created_at"] = r["created_at"]
    return out


def build_state(conn, scored, prefs=None):
    ts = task_statuses(conn)
    cc = dbmod.applied_company_counts(conn)
    apps = {r["job_id"]: r["stage"] for r in conn.execute("SELECT job_id, stage FROM applications ORDER BY app_id")}
    cv_dir = str(paths.cv_dir())
    stem = _cv_stem(prefs)
    case_fold = os.name == "nt"
    try:
        names = os.listdir(cv_dir)
    except OSError:
        names = []
    existing = {n.lower() for n in names} if case_fold else set(names)
    try:
        from . import cover_letter
        cover_stem = cover_letter._stem()
    except Exception:
        cover_letter = None
        cover_stem = ""
    state = {}
    for j in scored:
        jid = j["job_id"]; t = ts.get(jid, {})
        slug_c = _slug(j.get("company"))
        slug_t = _slug(j.get("title"))
        base = f"{stem}_{slug_c}_{slug_t}"
        docx_name = base + ".docx"
        pdf_name = base + ".pdf"
        has_docx = (docx_name.lower() if case_fold else docx_name) in existing
        draft_status = t.get("draft_cv")
        draft = "done" if has_docx else (
            draft_status if draft_status in ("queued", "doing", "failed") else "none")
        apply_s = {"done": "done", "doing": "doing", "queued": "queued", "failed": "failed"}.get(t.get("apply"), "none")
        own = 1 if jid in apps else 0
        if own:
            apply_s = apps[jid]  # 'applied' / 'prepared' / later stages from the application log
        has_pdf = draft == "done" and ((pdf_name.lower() if case_fold else pdf_name) in existing)
        if cover_letter is not None:
            try:
                cover = cover_letter.state_fast(
                    j, t.get("cover_letter"), cv_dir=cv_dir, stem=cover_stem,
                    existing=existing, case_fold=case_fold,
                )
            except Exception:
                cover = {"state": "none"}
        else:
            cover = {"state": "none"}
        if cover.get("state") == "failed":
            cover["error"] = t.get("cover_letter_result") or "The cover letter could not be written."
        if cover.get("state") == "writing":
            cover["created_at"] = t.get("cover_letter_created_at")
        state[jid] = {"draft": draft, "draft_error": t.get("draft_cv_result"),
                      "draft_created_at": t.get("draft_cv_created_at"), "apply": apply_s,
                      "apply_error": t.get("apply_result"), "apply_created_at": t.get("apply_created_at"), "cover": cover,
                      "cv_url": (f"/pdf/{jid}" if has_pdf else f"/cv/{jid}") if draft == "done" else None,
                      "cv_docx": f"/cv/{jid}" if draft == "done" else None,
                      "applied_here": cc.get((j.get("company") or "").strip().lower(), 0) - own}
    return state


def state_html(scored, state, c=None):
    from . import apply_queue, apply_queue_page, jobs_page
    queued = apply_queue.states(c=c)
    return {j["job_id"]: {"cvslot": jobs_page.render_cvslot(j["job_id"], state.get(j["job_id"], {})),
                          "apply": jobs_page.render_apply(j["job_id"], state.get(j["job_id"], {})),
                          "cover": jobs_page.render_coverslot(j["job_id"], state.get(j["job_id"], {})),
                          "queue": apply_queue_page.render_queueslot(j["job_id"], queued.get(j["job_id"]))}
            for j in scored}


def trust_banner(conn=None) -> str:
    """One-time Claude folder-trust banner (Jobs + Automations), or ''."""
    from . import ai_session, ui
    try:
        need = ai_session.needs_trust_step(c=conn)
    except Exception:
        need = None
    if not need:
        return ""
    sig = f"{need['reason']}"
    return (f'<details class="trustbn" id="trustbanner" data-sig="{ui.e(sig)}" role="status">'
            f'<summary><b>One-time step: let Claude work in your Legwork folder.</b> <span>Why is this needed?</span>'
            f'<button class="btn xs icon ghost" data-dismiss title="Hide for now" aria-label="Hide for now">&times;</button></summary>'
            f'<div class="tx">Claude Code asks you to trust this folder before it can work there on its own. '
            f'Until then, Apply and AI sweeps wait in the queue ({ui.e(need["reason"])}).'
            f'<ol class="steps"><li>Press <b>Open Claude here</b> - a window opens.</li>'
            f'<li>Answer <b>Yes</b> when it asks to trust this folder.</li>'
            f'<li><b>Close that window</b> (type <code>/exit</code>, or click its X).</li></ol></div>'
            f'<button class="btn sm" data-openai>Open Claude here</button></details>')


def ai_button() -> str:
    """Top-bar button to start an interactive session with the user's AI any time."""
    from . import dispatch, ai_session, ui
    try:
        key = dispatch.worker_key()
        gw = dispatch.gateway_spec() if key == "claude" else None
    except Exception:
        key, gw = None, None
    if not key:
        return ""
    name = ai_session.CLI_NAMES.get(key, key)
    label = f"{name} ({gw['model']})" if gw else name
    return (f'<button class="btn" data-openai title="Open a {ui.e(label)} session in your Legwork folder - watch or steer '
            f'the work">Open {ui.e(label)} session</button>')


def chat_opts(page_ctx=None):
    """Context for the Ask AI side panel, or None when chat is off."""
    if CHAT is None:
        return None
    try:
        p, _, _ = CHAT.provider()
        from . import chat_providers
        name = chat_providers.NAMES.get(p.key, p.name) if p else "AI"
    except Exception:
        name = "AI"
    return {"token": web_guard.TOKEN, "read_only": READ_ONLY, "ai_name": name, **(page_ctx or {})}


def shell_ctx(conn, snap=None, hide_run=False, banner=False, page_ctx=None, prefs=None):
    """Sidebar counts + status footer + top-bar status shared by every page."""
    from . import automation, ui
    if snap is None:
        automation.ensure_tables(conn)
        snap = automation.snapshot(conn, include_coverage=False)
    bad = [i for i in snap["items"] if i["health"] == "failed"]
    warn = [i for i in snap["items"] if i["health"] in ("warn", "stale", "never")]
    sched = snap["sched"]
    n_issues = len(bad) + len(warn) + (1 if snap.get("late") and not snap["sched"].get("wake") else 0)
    label, dot = (("%d automation%s failing" % (len(bad), "s" if len(bad) > 1 else ""), "var(--red-700)") if bad else
                  ("%d issue%s need attention" % (n_issues, "s" if n_issues > 1 else ""), "var(--amber-700)") if warn else ("All automations healthy", "var(--green-700)"))
    if prefs is None:
        from . import score as _sc
        prefs = _sc.load_prefs()
    open_n = conn.execute("SELECT count(*) FROM jobs WHERE excluded=0 AND duplicate_of IS NULL AND score>=? AND coalesce(status,'new') NOT IN "
                          "('applied','rejected','skipped','closed','dead','nolink','flagged','removed')",
                          (prefs["report"]["min_score_to_list"],)).fetchone()[0]
    apps_n = conn.execute("SELECT count(*) FROM applications WHERE coalesce(stage,'') != 'skipped'").fetchone()[0]
    prepared_n = conn.execute("SELECT count(*) FROM applications WHERE stage='prepared'").fetchone()[0]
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
    return {"banner": trust_banner(conn) if banner else "", "status": {"label": label, "dot": dot, "rows": [("Next scan", (__import__("datetime").datetime.fromisoformat(sched["next"]).strftime("%a %H:%M") if sched.get("next") else "—")),
                                                             ("Open roles", open_n), ("Applications", apps_n)]},
            "counts": {"jobs": open_n, "automations": n_issues or None, "prepared": prepared_n}, "top_right": top,
            "chat": chat_opts(dict(page_ctx or {}, failed=[i["name"] for i in bad]))}


def _active_model_label():
    try:
        from . import ai_routing, score
        spec, _reason = ai_routing.resolve("reads", score.load_prefs())
        return (spec or {}).get("model") or (spec or {}).get("provider")
    except Exception:
        return None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None, cache_control="no-store"):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", cache_control)
        for k, v in web_guard.SECURITY_HEADERS.items():
            self.send_header(k, v)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str), "application/json")

    def _fail(self, where, e):
        eid = errlog.record("app", "exception", str(e), e, where=f"http {self.command} {where}",
                            ctx={"route": where})
        try:
            if where.startswith(("/action", "/chat", "/clientlog", "/state", "/tasks", "/trust")) or where.endswith("/action"):
                self._json(500, {"ok": False, "error": "internal error", "error_id": eid})
            elif self.command == "GET" and (where.startswith(("/cover/", "/prep/")) or where in ("/cv-studio", "/profile")):
                from . import ui
                body = ('<section class="panel" style="padding:24px"><h1>Something went wrong</h1>'
                        f'<p>Legwork couldn’t open this page. Error reference: <code>{ui.e(eid)}</code></p>'
                        '<div class="acts"><a class="btn primary" href="/#today">Go to Today</a>'
                        '<a class="btn" href="/#discover">Browse roles</a></div></section>')
                self._send(500, ui.shell(None, "Error", body, chat=None, http_status=500))
            else:
                from . import ui
                body = ('<section class="panel" style="padding:24px"><h1>Something went wrong</h1>'
                        f'<p>Legwork couldn’t open this page. Error reference: <code>{ui.e(eid)}</code></p>'
                        '<div class="acts"><a class="btn primary" href="/#today">Go to Today</a>'
                        '<a class="btn" href="/#discover">Browse roles</a></div></section>')
                self._send(500, ui.shell(None, "Error", body, chat=None, http_status=500))
        except Exception:
            pass

    def do_GET(self):
        if not web_guard.host_ok(self, PORT):
            self._send(421, "misdirected request", "text/plain")
            return
        try:
            self._get()
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:
            self._fail(self.path.split("?")[0], e)

    def _welcome_get(self, route_only):
        from urllib.parse import parse_qs, urlsplit
        if route_only == "/welcome":
            from . import ui, welcome_page
            body = welcome_page.render(welcome_page.load_draft())
            body += '<p class="welcome-privacy">Finish the browser setup wizard here, or explore the fictional demo with <code>legwork demo</code> before creating a profile.</p>'
            return self._send(200, ui.shell(None, "Welcome", body, chat=None))
        if route_only == "/connect-browser":
            from . import extension_status, welcome_page
            if not paths.prefs_path().exists():
                return self._send(302, "", "text/plain", {"Location": "/welcome"})
            if not extension_status.extension_status()["available"]:
                from . import ui
                body = (f'<section class="panel" style="padding:24px"><h1>Browser companion</h1>'
                        f'<p>{extension_status.COMING_SOON}</p><a href="/">Back to Today</a></section>')
                return self._send(200, ui.shell(None, "Browser companion", body, chat=None))
            return self._send(200, welcome_page.pairing_page(f"http://{HOST}:{PORT}"))
        if route_only == "/welcome/later":
            if paths.prefs_path().exists():
                return self._send(302, "", "text/plain", {"Location": "/"})
            from . import ui
            body = ('<section class="panel" style="padding:24px;max-width:620px;margin:40px auto">'
                    '<h1>Setup saved for later</h1>'
                    '<p>Your answers so far are kept on this computer. Legwork won’t search for roles until '
                    'setup is finished.</p><div class="acts"><a class="btn primary" href="/welcome">Continue setup</a></div>'
                    '<p class="welcome-privacy">Want to look around first? Run <code>legwork demo</code> to open a '
                    'dashboard filled with made-up data.</p></section>')
            return self._send(200, ui.shell(None, "Setup saved", body, chat=None))
        if route_only == "/welcome/pair-status":
            from . import browser_bridge
            session = (parse_qs(urlsplit(self.path).query).get("session") or [""])[0]
            return self._json(200, {"ok": True, "paired": browser_bridge.pairing_status(session)})
        if route_only.startswith("/welcome/"):
            return self._send(404, "Not found", "text/plain")
        return None

    def _get(self):
        route_only = self.path.split("?")[0]
        if route_only.startswith("/ext/") and not web_guard.host_ok(self, PORT):
            return self._send(421, '{"ok":false,"error":"misdirected request"}', "application/json")
        if route_only in ("/welcome", "/welcome/pair-status", "/welcome/later", "/connect-browser"):
            return self._welcome_get(route_only)
        allowed_first_run = {"/welcome", "/welcome/action", "/welcome/pair", "/welcome/pair-status", "/profile/upload"}
        allowed_profile = route_only.startswith(("/profile/job/", "/profile/template-preview"))
        allowed_cv_studio_preview = route_only == "/cv-studio/draft-preview" or bool(re.fullmatch(r"/cv-studio/export/my-[a-z0-9_-]{1,60}\.json", route_only))
        if not paths.prefs_path().exists() and route_only not in allowed_first_run and route_only != "/trust" and not allowed_profile and not allowed_cv_studio_preview and not route_only.startswith("/assets/") and not route_only.startswith("/brand/") and route_only not in ("/favicon.svg", "/favicon.ico"):
            return self._send(302, "", "text/plain", {"Location": "/welcome"})
        if route_only.startswith("/ext/"):
            self._ext_dispatch()
            return
        if route_only in ("/favicon.svg", "/favicon.ico"):
            self._send(200, paths.read_resource_bytes("brand/favicon.svg"), "image/svg+xml",
                       cache_control="public, max-age=86400")
            return
        if route_only in ("/brand/logo-mark.svg", "/brand/logo-mark-light.svg",
                          "/brand/logo-mark-mono.svg", "/brand/logo-mark-mono-white.svg",
                          "/brand/logo-wordmark.svg", "/brand/logo-wordmark-light.svg",
                          "/brand/favicon.svg"):
            self._send(200, paths.read_resource_bytes(route_only.lstrip("/")), "image/svg+xml",
                       cache_control="public, max-age=86400")
            return
        if route_only.startswith("/assets/"):
            from . import ui
            cc = "public, max-age=31536000, immutable" if "?" in self.path else "public, max-age=300"
            if route_only.startswith("/assets/fonts/"):
                font_name = route_only.rsplit("/", 1)[-1]
                if font_name not in {"Geist-Variable.woff2", "GeistMono-Variable.woff2"}:
                    return self._send(404, "Not found", "text/plain")
                data = paths.read_resource_bytes(f"fonts/{font_name}")
                return self._send(200, data, "font/woff2", cache_control=cc)
            if route_only == "/assets/app.css":
                data, _ = ui.base_css_asset()
                self._send(200, data, "text/css; charset=utf-8", cache_control=cc)
                return
            if route_only == "/assets/chat.css":
                data, _, _, _ = ui.chat_assets()
                self._send(200, data, "text/css; charset=utf-8", cache_control=cc)
                return
            if route_only == "/assets/chat.js":
                _, _, data, _ = ui.chat_assets()
                self._send(200, data, "application/javascript; charset=utf-8", cache_control=cc)
                return
            if route_only == "/assets/studio.css":
                data, _, _, _ = ui.studio_assets()
                self._send(200, data, "text/css; charset=utf-8", cache_control=cc)
                return
            if route_only == "/assets/studio.js":
                _, _, data, _ = ui.studio_assets()
                self._send(200, data, "application/javascript; charset=utf-8", cache_control=cc)
                return
            self._send(404, "Not found", "text/plain")
            return
        route_only = self.path.split("?", 1)[0]
        conn = dbmod.init_db()
        try:
            self._get_with_db(conn)
        finally:
            conn.close()

    def _not_found(self, message="We couldn’t find that page"):
        from . import ui
        body = (f'<section class="panel" style="padding:24px"><h1>{ui.e(message)}</h1>'
                '<p>The link may be old or mistyped. Your information is still here.</p>'
                '<div class="acts"><a class="btn primary" href="/#today">Go to Today</a>'
                '<a class="btn" href="/#discover">Browse roles</a></div></section>')
        return self._send(404, ui.shell(None, "Page not found", body, chat=None, http_status=404))

    def _get_with_db(self, conn):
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
            from . import ui
            body = '<section class="panel" style="padding:24px"><h1>We couldn’t find that CV</h1><p>The link may be old or the CV may not have been built yet.</p><a class="btn primary" href="/#discover">Back to Discover</a></section>'
            self._send(404, ui.shell(None, "Not found", body, chat=None, http_status=404))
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
            from . import ui
            body = '<section class="panel" style="padding:24px"><h1>We couldn’t find that PDF</h1><p>The link may be old or the CV may not have been built yet.</p><a class="btn primary" href="/#discover">Back to Discover</a></section>'
            self._send(404, ui.shell(None, "Not found", body, chat=None, http_status=404))
            return
        if self.path.startswith("/cover/"):
            from . import cover_page
            return cover_page.handle_get(self)
        if self.path.split("?")[0] == "/apply-queue/section":
            from . import apply_queue_page
            return self._send(200, apply_queue_page.live_fragment(c=conn))
        if self.path.split("?")[0] == "/prepared/section":
            from . import apply_queue_page
            return self._send(200, apply_queue_page.prepared_section(c=conn))
        if self.path.startswith("/prep/") or self.path.split("?")[0] in ("/stories", "/prep"):
            return self._prep_get(conn)
        if self.path.startswith("/job-desc/"):
            jid = self.path[len("/job-desc/"):].split("?")[0]
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", jid):
                self._json(400, {"error": "bad job_id"})
                return
            row = conn.execute("SELECT description FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if not row:
                self._json(404, {"error": "not found"})
                return
            self._json(200, {"description": str(row["description"] or "")[:12000]})
            return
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
        if self.path.startswith("/cv-studio/draft-preview"):
            from urllib.parse import urlparse, parse_qs
            from . import cv_studio_page
            code, html_ = cv_studio_page.preview_response(parse_qs(urlparse(self.path).query))
            if code != 200:
                return self._send(code, html_, "text/plain")
            return self._send(200, html_, extra={"Content-Security-Policy": cv_studio_page.PREVIEW_CSP})
        m_exp = re.fullmatch(r"/cv-studio/export/(my-[a-z0-9_-]{1,60})\.json", self.path.split("?")[0])
        if m_exp:
            from . import cv_studio_page
            code, txt = cv_studio_page.export_response(m_exp.group(1))
            return self._send(code, txt, "application/json" if code == 200 else "text/plain",
                              {"Content-Disposition": f'attachment; filename="{m_exp.group(1)}.json"'} if code == 200 else None)
        if self.path.split('?')[0].rstrip('/') == '/cv-studio':
            from . import cv_studio_page, ui
            body, script = cv_studio_page.build(prefs)
            self._send(200, ui.shell('studio', 'CV Studio', body, **shell_ctx(conn, prefs=prefs), script=script))
            return
        if self.path.startswith("/profile"):
            from . import profile_page, ui
            body, script = profile_page.build(prefs)
            self._send(200, ui.shell("profile", "Profile", body, **shell_ctx(conn, prefs=prefs), script=script))
            return
        if self.path.split("?")[0].rstrip("/") == "/track-record":
            from . import track_record, track_record_page, ui
            model = track_record.load_model(conn, prefs=prefs)
            body, script = track_record_page.build(model, prefs=prefs)
            self._send(200, ui.shell("track-record", "Track record", body, **shell_ctx(conn, prefs=prefs), script=script))
            return
        if self.path.startswith("/commute"):
            from . import commute_page, ui
            self._send(200, ui.shell("commute", "Commute", commute_page.build(conn, prefs), **shell_ctx(conn)))
            return
        if self.path.startswith("/stats"):
            from . import outcomes, stats_page
            oc = outcomes.conn()
            try:
                outcomes.enrich(oc)
                st = outcomes.compute(oc)
            finally:
                oc.close()
            from . import ui
            body, script = stats_page.build_shell(st, outcomes.insights(st))
            self._send(200, ui.shell("stats", "Stats", body, **shell_ctx(conn, prefs=prefs), script=script))
            return
        if self.path.startswith("/insights"):
            from . import insights_page, ui
            body, script = insights_page.build(prefs=prefs, c=conn)
            self._send(200, ui.shell("insights", "What's holding you back", body, **shell_ctx(conn, prefs=prefs), script=script))
            return
        if self.path.startswith("/design"):
            from . import progress_page, ui
            self._send(200, ui.shell(None, "Design loop", progress_page.build(), **shell_ctx(conn),
                                     script="setTimeout(()=>location.reload(),15000);"))
            return
        if self.path.split("?")[0] == "/alerts-setup/filters.xml":
            from . import alert_setup
            xml = alert_setup.gmail_filters_xml(prefs)
            self._send(200, xml, "application/xml; charset=utf-8",
                       {"Content-Disposition": 'attachment; filename="legwork-gmail-filters.xml"'})
            return
        if self.path.split("?")[0].rstrip("/") == "/alerts-setup":
            from . import alert_setup_page, ui
            body, script = alert_setup_page.build(prefs)
            self._send(200, ui.shell("automations", "Email alerts", body,
                                     crumbs=["Automations", "Email alerts"], **shell_ctx(conn, prefs=prefs), script=script))
            return
        if self.path.startswith("/automations"):
            from . import automation, automations_page, ui
            automation.ensure_tables(conn)
            snap = automation.snapshot(conn)
            body, script = automations_page.build(snap, prefs=prefs)
            token_head = f'<meta name="jh-token" content="{web_guard.TOKEN}">' if CHAT is None else ""
            self._send(200, ui.shell("automations", "Automations", body,
                                     **shell_ctx(conn, snap, hide_run=True, banner=True, prefs=prefs),
                                     script=script, extra_head=token_head))
            return
        if self.path.startswith("/state"):
            scored = load_scored_light(conn, prefs)
            from . import apply_queue
            payload = state_html(scored, build_state(conn, scored, prefs=prefs), c=conn)
            prepared = apply_queue.prepared_applications(c=conn)
            payload["prepared_count"] = len(prepared)
            payload["latest_prepared"] = ({"app_id": prepared[0]["app_id"], "company": prepared[0]["company"],
                                           "title": prepared[0]["title"]} if prepared else None)
            payload["prepared_ids"] = [row["app_id"] for row in prepared]
            from . import dispatch
            waiting = dispatch.waiting_status(conn, prefs)
            payload["waiting_for_you"] = waiting["message"]
            self._send(200, json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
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
        if self.path.startswith("/read-progress"):
            from . import advert_read, automation
            st = advert_read.progress()
            st["running"] = bool(st.get("running") or ("advert_read" in automation._running))
            self._send(200, json.dumps(st, ensure_ascii=False), "application/json")
            return
        if self.path.startswith("/tasks"):
            rows = dbmod.list_tasks(conn, "all")
            self._send(200, json.dumps([dict(r) for r in rows], ensure_ascii=False), "application/json")
            return
        if self.path.split("?", 1)[0] not in ("/", "/index.html"):
            return self._not_found()   # unknown route: styled page with a way back, not the board
        scored = load_scored(conn, prefs)
        state = build_state(conn, scored, prefs=prefs)
        from . import outcomes
        outcomes.conn().close()  # ensure app_events exists before querying confirmation evidence
        apps = [dict(r) for r in conn.execute(
            "SELECT a.app_id, a.job_id, a.title, a.company, a.url, a.stage, a.applied_at, "
            "(SELECT e.at FROM app_events e WHERE e.app_id=a.app_id AND e.kind='ack' "
            "AND lower(coalesce(e.source,'')) IN ('gmail','imap') ORDER BY e.at DESC LIMIT 1) confirmation_at, "
            "(SELECT e.source FROM app_events e WHERE e.app_id=a.app_id AND e.kind='ack' "
            "AND lower(coalesce(e.source,'')) IN ('gmail','imap') ORDER BY e.at DESC LIMIT 1) confirmation_source, "
            "(SELECT e.ref FROM app_events e WHERE e.app_id=a.app_id AND e.kind='ack' "
            "AND lower(coalesce(e.source,'')) IN ('gmail','imap') ORDER BY e.at DESC LIMIT 1) confirmation_ref, "
            "(SELECT e.note FROM app_events e WHERE e.app_id=a.app_id AND "
            "(e.kind='closed' OR (e.kind='note' AND e.note LIKE 'advert closed%')) "
            "ORDER BY e.at DESC LIMIT 1) closed_note, "
            "j.source, j.location, j.workstyle, j.salary_min, j.salary_max, j.salary_text, j.description, "
            "j.track, j.score as _ranking_score, j.breakdown_json, j.reasons_json "
            "FROM applications a LEFT JOIN jobs j ON j.job_id=a.job_id")]
        if apps:
            from . import score
            role_rows = [{k: a.get(k) for k in (
                "job_id", "source", "title", "company", "location", "workstyle", "salary_min", "salary_max",
                "salary_text", "description", "track", "_ranking_score", "breakdown_json", "reasons_json")}
                for a in apps if a.get("job_id")]
            role_data = {j["job_id"]: j for j in score.decorate_jobs(role_rows, prefs=prefs, conn=conn)}
            for app_row in apps:
                role = role_data.get(app_row.get("job_id"))
                if role:
                    app_row["likelihood_label"] = role["likelihood_label"]
                    app_row["likelihood"] = role["likelihood"]
                    app_row["is_read"] = role["is_read"]
                    app_row["pay"] = app_row.get("salary_text") or ""
                    app_row["_ranking_score"] = role.get("_ranking_score")
        try:   # interview prep: 'Prep' link + follow-up reminders on the applications table
            from . import interview_prep
            pst = interview_prep.status_for_apps([a["app_id"] for a in apps])
            for a in apps:
                a["prep"] = pst.get(a["app_id"])
        except Exception:
            pass
        from . import jobs_page, ui
        try:
            from . import advert_read
            advert_read.ensure_tables(conn)
            reads = advert_read.read_states(conn, [j["job_id"] for j in scored])
        except Exception:
            reads = None
        track_predictions = None
        try:
            from . import track_record
            if track_record.enabled(prefs):
                model = track_record.load_model(conn, prefs=prefs)
                track_predictions = track_record.predict_many(scored, model, prefs=prefs)
        except Exception:
            track_predictions = None
        from . import pipeline
        body, script = jobs_page.build(scored, prefs, state, apps, reads=reads, ask_ai=CHAT is not None,
                                       saved=pipeline.saved_ids(conn), track_predictions=track_predictions, conn=conn)
        top = {"title": scored[0].get("title"), "likelihood_label": scored[0].get("likelihood_label")} if scored else None
        ctx = shell_ctx(conn, banner=True, page_ctx={"top": top}, prefs=prefs)
        ctx["extra_head"] = f'<meta name="pipeline-token" content="{pipeline.TOKEN}">' + (
            f'<meta name="jh-token" content="{web_guard.TOKEN}">' if CHAT is None and _companion_on() else "")
        if not paths.prefs_path().exists():
            body = ('<section class="panel" aria-label="First steps"><div class="ph"><h2>Welcome to Legwork</h2></div>'
                    '<div style="padding:16px">Try the dashboard with fictional data using <code>legwork demo</code>. '
                    'When you are ready to create your own profile, run <code>legwork setup</code>. '
                    'Your profile and CV stay on this computer.</div></section>' + body)
        self._send(200, ui.shell("jobs", "Jobs", body, **ctx, script=script))

    def _cli_fill(self):
        """`legwork fill` from a terminal on this machine: the bridge lives in this process, so the CLI asks the
        running dashboard. Loopback client + known Host + no browser Origin + the companion bearer token."""
        from . import browser_bridge
        ln = self._content_length(16 * 1024)
        if ln is None:
            return
        raw = self.rfile.read(ln) if ln else b""
        if not web_guard.host_ok(self, PORT, chat=True):
            return self._json(421, {"ok": False, "error": "misdirected request"})
        if self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return self._json(403, {"ok": False, "error": "loopback client required"})
        if self.headers.get("Origin") or self.headers.get("Sec-Fetch-Site"):
            return self._json(403, {"ok": False, "error": "browser requests are not allowed here"})
        auth = self.headers.get("Authorization") or ""
        if not auth.lower().startswith("bearer ") or not browser_bridge.verify_token(auth[7:].strip()):
            return self._json(401, {"ok": False, "error": "unauthorized"})
        if READ_ONLY:
            return self._json(403, {"ok": False, "error": "Read-only dashboard"})
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            return self._json(400, {"ok": False, "error": "bad JSON"})
        if not isinstance(data, dict):
            return self._json(400, {"ok": False, "error": "bad JSON"})
        return self._json(*companion_fill(data))
    def _cli_guard(self) -> bool:
        """Local-terminal-only routes: known Host, loopback client, no browser Origin, companion bearer token."""
        from . import browser_bridge
        ln = self._content_length(16 * 1024)
        if ln is None:
            return False
        if ln:
            self.rfile.read(ln)
        if not web_guard.host_ok(self, PORT):
            self._json(421, {"ok": False, "error": "misdirected request"})
            return False
        if self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            self._json(403, {"ok": False, "error": "loopback client required"})
            return False
        if self.headers.get("Origin") or self.headers.get("Sec-Fetch-Site"):
            self._json(403, {"ok": False, "error": "browser requests are not allowed here"})
            return False
        auth = self.headers.get("Authorization") or ""
        if not auth.lower().startswith("bearer ") or not browser_bridge.verify_token(auth[7:].strip()):
            self._json(401, {"ok": False, "error": "unauthorized"})
            return False
        if READ_ONLY:
            self._json(403, {"ok": False, "error": "Read-only dashboard"})
            return False
        return True

    def _cli_advert_read(self):
        """The scheduled run hands advert reading to the dashboard, where the browser companion is connected."""
        if not self._cli_guard():
            return
        from . import advert_read, automation, browser_bridge
        st = browser_bridge.status()
        if not st.get("connected") or st.get("paused"):
            return self._json(200, {"ok": False, "reason": "browser companion not connected to the dashboard"})
        if "advert_read" in automation._running:
            return self._json(200, {"ok": False, "busy": True})
        automation._running.add("advert_read")
        lines = []
        try:
            result = advert_read.run(trigger="after run (dashboard)", log=lambda *a, **k: lines.append(" ".join(map(str, a))))
        finally:
            automation._running.discard("advert_read")
        body = json.dumps({"ok": True, "result": result, "log": lines[-200:]}, default=str)
        return self._send(200, body, "application/json; charset=utf-8")

    def _ext_dispatch(self):
        """Route dashboard-hosted extension API calls through the bridge's security checks."""
        from . import browser_bridge
        length = self._content_length(browser_bridge.MAX_BODY_BYTES)
        if length is None:
            return
        body = self.rfile.read(length) if length else b""
        code, payload = browser_bridge.handle_http(self.command, self.path, self.headers, body,
                                                   active_model=_active_model_label(),
                                                   client_address=self.client_address[0])
        origin = self.headers.get("Origin", "")
        extra = {}
        if origin and browser_bridge._allowed_extension_origin(origin):
            extra = {"Access-Control-Allow-Origin": origin, "Vary": "Origin",
                     "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                     "Access-Control-Allow-Headers": ", ".join(
                         ("Authorization", "Content-Type", "X-Legwork-Token", compat.LEGACY_TOKEN_HEADER)),
                     "Access-Control-Max-Age": "600"}
        body = "" if code == 204 else json.dumps(payload, ensure_ascii=False)
        self._send(code, body, "application/json; charset=utf-8", extra)

    def _origin_ok(self) -> bool:
        """Only accept clicks from this dashboard itself (blocks cross-site POSTs)."""
        origin = self.headers.get("Origin")
        return not origin or origin in web_guard.origins(PORT)

    def _content_length(self, cap: int) -> int | None:
        """Return a valid bounded request length, sending a JSON error otherwise."""
        try:
            raw_length = self.headers.get("Content-Length", "0") or 0
            length = int(raw_length)
        except (TypeError, ValueError):
            length = -1
        if length < 0:
            self._drain_before_reject(4 * 1024 * 1024)
            self._json(400, {"ok": False, "error": "bad Content-Length"})
            return None
        if length > cap:
            self._drain_before_reject(4 * 1024 * 1024)
            self._json(413, {"ok": False, "error": "request too large"})
            return None
        return length

    def _drain_before_reject(self, ceiling: int):
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if 0 < length <= ceiling:
                remaining = length
                while remaining:
                    chunk = self.rfile.read(min(remaining, 64 * 1024))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            else:
                self.close_connection = True
        except (OSError, TypeError, ValueError):
            self.close_connection = True

    def _drain(self, ceiling=4 * 1024 * 1024):
        """Read and discard a bounded request body before refusing it."""
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except (TypeError, ValueError):
            self.close_connection = True
            return
        if length < 0 or length > ceiling:
            self.close_connection = True
            return
        try:
            while length > 0:
                chunk = self.rfile.read(min(length, 64 * 1024))
                if not chunk:
                    break
                length -= len(chunk)
        except OSError:
            self.close_connection = True

    def _prep_get(self, conn):
        """/prep/<app_id>, /prep/job/<job_id>, /prep/status/<key>, /prep/file/<key>.<md|docx|pdf>, /stories."""
        from . import interview_prep, prep_page, ui
        route = self.path.split("?")[0]
        if route == "/stories":
            body, script = prep_page.stories_page()
            return self._send(200, ui.shell("profile", "Story bank", body, **shell_ctx(conn), script=script))
        m = re.fullmatch(r"/prep/status/((?:app-\d{1,9})|(?:job-[A-Za-z0-9_-]{1,64}))", route)
        if m:
            p = interview_prep.load_pack(m.group(1)) or {}
            return self._send(200, json.dumps({"status": p.get("status") or "none"}), "application/json")
        m = re.fullmatch(r"/prep/file/((?:app-\d{1,9})|(?:job-[A-Za-z0-9_-]{1,64}))\.(md|docx|pdf)", route)
        if m:
            try:
                path = interview_prep.export(m.group(1), m.group(2))
            except ValueError:
                return self._send(404, "No prep pack yet", "text/plain")
            ct = {"md": "text/markdown; charset=utf-8", "pdf": "application/pdf", "docx": DOCX_CT}[m.group(2)]
            with open(path, "rb") as f:
                return self._send(200, f.read(), ct, {"Content-Disposition": f'attachment; filename="interview-prep-{m.group(1)}.{m.group(2)}"'})
        if route.rstrip("/") == "/prep":
            body, script = prep_page.hub_page()
            return self._send(200, ui.shell("prep", "Interview prep", body, **shell_ctx(conn), script=script))
        rv = prep_page.route_view(route)
        if not rv:
            return self._send(404, "Not found", "text/plain")
        key, view = rv
        if view == "practice":
            qm = re.search(r"[?&]q=(\d{1,2})(?:&|$)", self.path)
            body, script = prep_page.practice_page(key, int(qm.group(1)) if qm else 0)
            return self._send(200, ui.shell("prep", "Practice", body, crumbs=["Interview prep", "Practice"], **shell_ctx(conn), script=script))
        if view == "day":
            body, script = prep_page.day_page(key)
            return self._send(200, ui.shell("prep", "Day-of page", body, crumbs=["Interview prep", "Day-of"], **shell_ctx(conn), script=script))
        body, script = prep_page.build(key)
        return self._send(200, ui.shell("prep", "Interview prep", body, **shell_ctx(conn), script=script))

    def _prep_post(self):
        """POST /prep/action - same-origin AND the X-Legwork header, like /profile/action."""
        from . import prep_page
        ln = self._content_length(64 * 1024)
        if ln is None:
            return
        if not self._origin_ok() or not _mutation_header_ok(self.headers):
            self._drain(64 * 1024)
            return self._json(403, {"ok": False, "error": "forbidden"})
        try:
            data = json.loads(self.rfile.read(ln) or b"{}")
        except ValueError:
            return self._json(400, {"ok": False, "error": "bad JSON"})
        if not isinstance(data, dict):
            return self._json(400, {"ok": False, "error": "bad JSON"})
        if READ_ONLY:
            return self._json(403, {"ok": False, "error": "this dashboard is read-only"})
        return self._json(*prep_page.handle_action(data))

    def _studio_post(self):
        """POST /cv-studio/action - same-origin AND the X-Legwork header, like /profile/action."""
        from . import cv_studio_page
        ln = self._content_length(128 * 1024)
        if ln is None:
            return
        if not self._origin_ok() or not _mutation_header_ok(self.headers):
            self._drain(128 * 1024)
            return self._json(403, {"ok": False, "error": "forbidden"})
        try:
            data = json.loads(self.rfile.read(ln) or b"{}")
        except ValueError:
            return self._json(400, {"ok": False, "error": "bad JSON"})
        if not isinstance(data, dict):
            return self._json(400, {"ok": False, "error": "bad JSON"})
        if READ_ONLY:
            return self._json(403, {"ok": False, "error": "this dashboard is read-only"})
        return self._json(*cv_studio_page.handle_action(data))

    def _profile_post(self):
        """/profile/action (JSON) and /profile/upload (multipart). Same-origin AND the X-Legwork header -
        a plain cross-site form can't set custom headers, so these can't be forged from another site."""
        from . import profile, profile_page
        ln = self._content_length(profile.UPLOAD_MAX_BYTES + 64 * 1024 if self.path == "/profile/upload" else 256 * 1024)
        if ln is None:
            return
        if not self._origin_ok() or not _mutation_header_ok(self.headers):
            self._drain(ln)
            return self._json(403, {"ok": False, "error": "forbidden"})
        if self.path == "/profile/upload":
            ctype = self.headers.get("Content-Type", "")
            if not ctype.startswith("multipart/form-data"):
                return self._json(400, {"ok": False, "error": "expected a file upload"})
            fname, data = parse_multipart(ctype, self.rfile.read(ln), "cv")
            if data is None:
                return self._json(400, {"ok": False, "error": "no file in the upload"})
            return self._json(*profile_page.handle_upload(fname, data))
        try:
            data = json.loads(self.rfile.read(ln) or b"{}")
            if not isinstance(data, dict):
                return self._json(400, {"ok": False, "error": "bad JSON"})
            read_only_previews = {"settings_preview", "ai_preview", "nudge_preview", "restore_preview", "title_block_preview",
                                  "ai_provider_test", "ai_provider_models", "imap_test"}
            if READ_ONLY and data.get("action") not in read_only_previews:
                return self._json(403, {"ok": False, "error": "this dashboard is read-only"})
            if str(data.get("action") or "") in SECRET_ACTIONS and self.client_address[0] not in (
                    "127.0.0.1", "::1", "::ffff:127.0.0.1"):
                # API keys and the mail password are only managed from this machine: a LAN client
                # can forge Origin, so on a LAN-bound dashboard these would otherwise be open
                return self._json(403, {"ok": False, "error": "keys and email can only be changed on the "
                                                               "computer Legwork runs on"})
        except ValueError:
            return self._json(400, {"ok": False, "error": "bad JSON"})
        code, res = profile_page.handle_action(data)
        if code == 200 and CHAT is not None and data.get("action") in (
                "ai_save", "ai_provider_save", "ai_provider_delete", "ai_env_save", "restore"):
            CHAT._provider_cache = None
        return self._json(code, res)

    def do_OPTIONS(self):
        route = self.path.split("?")[0]
        if route.startswith("/ext/"):
            try:
                if not web_guard.host_ok(self, PORT):
                    return self._json(421, {"ok": False, "error": "misdirected request"})
                return self._ext_dispatch()
            except Exception as exc:
                return self._fail(route, exc)
        return self._json(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        route = self.path.split("?")[0]
        if route.startswith("/ext/"):
            try:
                if not web_guard.host_ok(self, PORT):
                    self._drain(1024 * 1024)
                    return self._json(421, {"ok": False, "error": "misdirected request"})
                return self._ext_dispatch()
            except Exception as exc:
                return self._fail(route, exc)
        if route == "/cli/fill":
            try:
                return self._cli_fill()
            except Exception as exc:
                return self._fail(route, exc)
        if route == "/cli/advert-read":
            try:
                return self._cli_advert_read()
            except Exception as exc:
                return self._fail(route, exc)
        if route == "/welcome/action":
            ln = self._content_length(64 * 1024)
            if ln is None:
                return
            if not self._origin_ok() or not _mutation_header_ok(self.headers):
                self._drain(64 * 1024)
                return self._json(403, {"ok": False, "error": "forbidden"})
            try:
                data = json.loads(self.rfile.read(ln) or b"{}")
            except ValueError:
                return self._json(400, {"ok": False, "error": "bad JSON"})
            if not isinstance(data, dict):
                return self._json(400, {"ok": False, "error": "bad JSON"})
            from . import welcome_page
            return self._json(*welcome_page.handle_action(data))
        is_chat = route.startswith("/chat/") or route == "/clientlog"
        ok, code, msg = web_guard.check(self, PORT, chat=is_chat)
        if is_chat and CHAT is None:
            ok, code, msg = False, 404, "not found"
        if not ok:
            # Drain the request first: closing with unread bytes resets the connection on Windows, and the
            # client then sees "connection aborted" instead of our status (that made a test flaky).
            # Oversized bodies are read and thrown away in chunks, up to a hard ceiling.
            try:
                n = int(self.headers.get("Content-Length", "0") or 0)
                if 0 < n <= 4 * 1024 * 1024:
                    while n > 0:
                        chunk = self.rfile.read(min(n, 64 * 1024))
                        if not chunk:
                            break
                        n -= len(chunk)
                else:
                    self.close_connection = True
            except (ValueError, OSError):
                self.close_connection = True
            self._json(code, {"ok": False, "error": msg} if code != 404 else {})
            return
        try:
            if route in ("/profile/action", "/profile/upload"):
                self._profile_post()      # own origin + X-Legwork header check inside
            elif route == "/prep/action":
                self._prep_post()         # same checks as /profile/action
            elif route == "/cv-studio/action":
                self._studio_post()       # same checks as /profile/action
            elif is_chat:
                self._chat(route)
            else:
                self._post()
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:
            self._fail(route, e)

    def _body(self, cap=web_guard.BODY_MAX):
        length = self._content_length(cap)
        if length is None:
            return None
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except (TypeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _chat(self, route):
        """POST /chat/* and /clientlog (already through web_guard.check)."""
        from . import bugreport, chat_store, chat_tools, proposals
        d = self._body(web_guard.CLIENTLOG_MAX if route == "/clientlog" else web_guard.BODY_MAX)
        if d is None:
            if not self.close_connection:
                self._json(400, {"ok": False, "error": "bad JSON"})
            return
        allowed, retry_at = web_guard.rate(route)
        if not allowed:
            self._json(429, {"ok": False, "error": "rate_limited", "retry_at": retry_at})
            return
        c = chat_store.conn()
        if route == "/clientlog":
            eid = errlog.record("client", "client_error", str(d.get("message") or "")[:500],
                                where=f"client:{str(d.get('page') or '')[:60]}",
                                ctx={"source": os.path.basename(str(d.get("source") or ""))[:80], "line": d.get("line"),
                                     "col": d.get("col"), "stack_tail": str(d.get("stack") or "")[:4000]})
            self._json(200, {"error_id": eid})
        elif route == "/chat/state":
            self._json(200, CHAT.state(d.get("conv_id")))
        elif route == "/chat/send":
            page = d.get("page") if isinstance(d.get("page"), dict) else {}
            jid = page.get("job_id")
            if jid is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(jid)):
                self._json(400, {"ok": False, "error": "bad job_id"})
                return
            page = {"name": page.get("name") if page.get("name") in ("jobs", "stats", "automations") else "jobs",
                    **({"job_id": jid} if jid else {})}
            code, res = CHAT.send(d.get("conv_id"), str(d.get("text") or ""), page)
            self._json(code, res)
        elif route == "/chat/stream":
            # validate before the 200 headers go out: an error after them would corrupt the stream
            try:
                after = int(d.get("after") or 0)
            except (TypeError, ValueError):
                self._json(400, {"ok": False, "error": "bad after"})
                return
            turn_id = str(d.get("turn_id") or "")
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            for k, v in web_guard.SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            self.close_connection = True

            def write(b):
                self.wfile.write(b)
                self.wfile.flush()
            try:
                CHAT.stream(turn_id, after, write)
            except Exception as exc:   # headers already sent: report in-band, never a second HTTP response
                eid = errlog.record("app", "exception", str(exc), exc, where="http POST /chat/stream")
                try:
                    write((json.dumps({"e": "error", "error": "internal error", "error_id": eid}) + "\n").encode())
                except OSError:
                    pass
        elif route == "/chat/cancel":
            self._json(200, {"ok": CHAT.cancel(str(d.get("turn_id") or ""))})
        elif route == "/chat/consent":
            chat_store.give_consent(c, str(d.get("provider_key") or "")[:80])
            self._json(200, {"ok": True})
        elif route == "/chat/provider":
            key = str(d.get("provider_key") or "")
            from . import chat_providers
            if key not in chat_providers.valid_choice_keys():
                self._json(400, {"ok": False, "error": "unknown provider"})
                return
            chat_store.viewer_set(c, "provider", "" if key == "default" else key)
            CHAT._provider_cache = None
            if "agy_unisolated_ok" in d:       # older pages
                d.setdefault("optin", d.get("agy_unisolated_ok"))
            if "optin" in d and key in chat_providers.OPTIN:
                chat_store.viewer_set(c, chat_providers.OPTIN[key][0], "1" if d.get("optin") else "0")
            CHAT.provider(refresh=True)
            self._json(200, {"ok": True})
        elif route == "/chat/proposal":
            code, res = proposals.decide(c, str(d.get("proposal_id") or ""), d.get("decision"), READ_ONLY)
            self._json(code, res)
        elif route == "/chat/new":
            p, _, _ = CHAT.provider()
            self._json(200, {"conv_id": chat_store.new_conv(c, p.key if p else None)})
        elif route == "/chat/clear":
            chat_store.clear(c, d.get("conv_id"), everything=bool(d.get("all")))
            self._json(200, {"ok": True})
        elif route == "/chat/doctor":
            chrome = chat_tools.chrome_doctor()
            self._json(200, {"checks": [] if d.get("chrome_only") else chat_tools.doctor_checks(), "chrome": chrome})
        elif route == "/chat/help":
            try:
                self._json(200, {"markdown": chat_tools.help_text(str(d.get("topic") or ""))})
            except chat_tools.ToolError as e:
                self._json(400, {"ok": False, "error": str(e)})
        elif route == "/chat/report/draft":
            inc = d.get("include") if isinstance(d.get("include"), dict) else {}
            asum = None
            if inc.get("assistant_summary") and d.get("conv_id"):
                msgs = [m for m in chat_store.messages(c, d["conv_id"], 10) if m["role"] == "assistant"]
                if msgs:
                    asum = {"text": msgs[-1]["text"][:600], "suspected_cause": "see text", "confidence": "low"}
            p, _, _ = CHAT.provider()
            rep = bugreport.draft(str(d.get("user_text") or "")[:4000], expected=str(d.get("expected") or "")[:2000],
                                  steps=[str(x)[:300] for x in (d.get("steps") or [])][:10] if isinstance(d.get("steps"), list) else [],
                                  error_id=d.get("error_id"), include=inc, page=str(d.get("page") or "")[:60],
                                  read_only=READ_ONLY, assistant_summary=asum,
                                  ai={"provider": p.key if p else None, "version": None,
                                      "mode": (p.tools if p else "help")})
            chat_store.save_report(c, rep)
            self._json(200, rep)
        elif route == "/chat/report/recheck":
            rep = chat_store.get_report(c, str(d.get("report_id") or ""))
            if not rep:
                self._json(404, {"ok": False, "error": "no such report"})
                return
            extra = d.get("extra_redactions") if isinstance(d.get("extra_redactions"), list) else []
            rep = bugreport.recheck(rep, d.get("edited") if isinstance(d.get("edited"), dict) else {}, extra)
            chat_store.save_report(c, rep)
            self._json(200, rep)
        elif route == "/chat/report/url":
            rep = chat_store.get_report(c, str(d.get("report_id") or ""))
            if not rep:
                self._json(404, {"ok": False, "error": "no such report"})
                return
            if not rep.get("leak_ok"):
                self._json(409, {"ok": False, "error": "Hide the highlighted personal text first."})
                return
            url, fits = bugreport.issue_url(rep)
            saved = bugreport.save(rep)
            self._json(200, {"url": url, "fits": fits, "markdown": rep["markdown"], "file_path": saved["markdown"]})
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def _post(self):
        if self.path != "/action":
            self._send(404, "{}", "application/json")
            return
        ln = self._content_length(256 * 1024)
        if ln is None:
            return
        raw = self.rfile.read(ln) if ln else b""
        if not self._origin_ok():
            self._send(403, json.dumps({"ok": False, "error": "forbidden origin"}), "application/json")
            return
        try:
            data = json.loads(raw or b"{}")
        except (TypeError, ValueError):
            return self._json(400, {"ok": False, "error": "bad JSON"})
        if not isinstance(data, dict) or not isinstance(data.get("action"), str):
            return self._json(400, {"ok": False, "error": "action is required"})
        action = data["action"]
        if action == "companion_status":
            if not hmac.compare_digest(_token_header(self.headers), web_guard.TOKEN):
                return self._json(403, {"ok": False, "error": "bad token"})
            from . import browser_bridge
            return self._json(200, browser_bridge.status())
        if action in ("companion_pause", "companion_token"):
            if READ_ONLY:
                return self._json(403, {"ok": False, "error": "Read-only dashboard"})
            if not hmac.compare_digest(_token_header(self.headers), web_guard.TOKEN):
                return self._json(403, {"ok": False, "error": "bad token"})
            ok, code, msg = web_guard.check(self, PORT, chat=True, expected_token=_token_header(self.headers))
            if not ok:
                return self._json(code, {"ok": False, "error": msg})
            if READ_ONLY:
                return self._json(403, {"ok": False, "error": "Read-only dashboard"})
            if action == "companion_pause":
                from . import browser_bridge
                paused = data.get("paused")
                if not isinstance(paused, bool):
                    return self._json(400, {"ok": False, "error": "paused must be a boolean"})
                browser_bridge.set_paused(paused)
                return self._json(200, {"ok": True, "paused": paused})
            from . import browser_bridge
            return self._json(200, {"ok": True, "token": browser_bridge.get_token()})
        if action == "companion_fill":
            # Fill the employer's form in the person's browser via the companion. Same guard as the other
            # companion actions: page token + same-origin JSON + not read-only. Never clicks, never submits.
            if READ_ONLY:
                return self._json(403, {"ok": False, "error": "Read-only dashboard"})
            if not hmac.compare_digest(_token_header(self.headers), web_guard.TOKEN):
                return self._json(403, {"ok": False, "error": "bad token"})
            ok, code, msg = web_guard.check(self, PORT, chat=True, expected_token=_token_header(self.headers))
            if not ok:
                return self._json(code, {"ok": False, "error": msg})
            return self._json(*companion_fill(data))
        if READ_ONLY and action not in {"save_job", "pipeline_stage", "refresh"}:
            return self._json(403, {"ok": False, "error": "Read-only dashboard"})
        if action in ("save_job", "pipeline_stage"):
            from . import pipeline
            ok, code, msg = web_guard.check(self, PORT, chat=True, expected_token=pipeline.TOKEN)
            if not ok or READ_ONLY:
                return self._json(code if not ok else 403, {"ok": False, "error": msg if not ok else "Read-only dashboard"})
            from . import outcomes
            conn = outcomes.conn()
            try:
                response = pipeline.apply(conn, data)
                if action == "pipeline_stage" and response[0] == 200:
                    stage = str(data.get("stage") or "").lower()
                    if stage in ("applied", "withdrawn", "rejected"):
                        from . import apply_queue
                        app = conn.execute("SELECT job_id FROM applications WHERE app_id=?", (data.get("app_id"),)).fetchone()
                        apply_queue.on_prepared_application(app["job_id"] if app else data.get("job_id"))
                return self._json(*response)
            finally:
                conn.close()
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
        if action == "read_all":   # 'Read all unread': plain reads now, then Claude in Chrome sweeps until none left
            from . import automation
            if "advert_read" in automation._running:
                return self._json(200, {"ok": True, "state": "running"})
            automation._running.add("advert_read")

            def _go():
                try:
                    from . import advert_read
                    advert_read.read_all_now()
                except Exception as e:
                    automation.log_run(automation.conn(), "advert_read", None, None, f"error: {e}"[:160], "failed",
                                       "dashboard")
                finally:
                    automation._running.discard("advert_read")
            threading.Thread(target=_go, daemon=True).start()
            return self._json(200, {"ok": True, "state": "running"})
        if action == "run":
            from . import automation
            self._send(200, json.dumps(automation.trigger(data.get("automation"))), "application/json")
            return
        if action == "restore_triage":
            from . import fit_feedback
            return self._json(200, fit_feedback.restore_triage(str(data.get("job_id") or "")))
        if action in ("restore_flag", "remove_flag"):
            from . import suspicious
            c = dbmod.init_db()
            try:
                result = (suspicious.restore_flag(c, str(data.get("job_id") or "")) if action == "restore_flag"
                          else suspicious.remove_flag(c, str(data.get("job_id") or "")))
            finally:
                c.close()
            return self._json(200 if result.get("ok") else 400, result)
        if action == "skip_job":
            from . import fit_feedback
            chips = data.get("chips") if isinstance(data.get("chips"), list) else []
            self._send(200, json.dumps(fit_feedback.skip_job(str(data.get("job_id") or ""), str(data.get("reason") or ""),
                                                             chips, trigger="dashboard")), "application/json")
            return
        if str(action).startswith("apply_queue"):
            from . import apply_queue
            return self._json(*apply_queue.handle_action(data, READ_ONLY))
        if action in ("cover_letter", "cover_save", "cover_confirm"):
            from . import cover_page
            return self._json(*cover_page.handle_action(data))
        if action not in ("draft_cv", "apply", "refresh"):
            self._send(400, json.dumps({"ok": False, "error": "bad action"}), "application/json")
            return
        conn = dbmod.init_db()
        if action == "apply":
            from . import ui_actions
            if ui_actions.task_in_flight(conn, data.get("job_id"), "apply", ui_actions.APPLY_TIMEOUT_SECONDS):
                return self._json(200, {"ok": True, "state": "already_running"})
        tid = dbmod.enqueue_task(conn, data.get("job_id"), action)
        if action == "draft_cv" and data.get("job_id"):
            # Drafting needs no AI - build it now so the button responds in seconds.
            threading.Thread(target=build_cv_now, args=(tid, data.get("job_id")), daemon=True).start()
        elif action == "apply":
            from . import dispatch
            dispatch.kick_async()   # hand it straight to the user's AI (Apply needs a browser + a human Submit)
        self._send(200, json.dumps({"ok": True, "task_id": tid, "instant": action == "draft_cv"}), "application/json")


_FILL_LOCK = threading.Lock()


def _companion_on() -> bool:
    """The Today page carries the page token for the fill button only while the companion is connected."""
    from . import apply_queue_page
    return apply_queue_page.companion_connected()


def companion_fill(data: dict) -> tuple[int, dict]:
    """Shared by the dashboard button and `legwork fill`: one fill at a time, an explicit id kind, validated ids."""
    kind = data.get("kind")
    ref = str(data.get("id") or "").strip()
    if kind == "app":
        if not re.fullmatch(r"\d{1,12}", ref):
            return 400, {"ok": False, "error": "bad application id"}
    elif kind == "job":
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", ref):
            return 400, {"ok": False, "error": "bad job id"}
    else:
        return 400, {"ok": False, "error": "kind must be 'app' or 'job'"}
    tab_id = data.get("tab_id")
    if tab_id in (None, ""):
        tab_id = None
    elif isinstance(tab_id, bool) or not isinstance(tab_id, int) or tab_id < 0:
        return 400, {"ok": False, "error": "bad tab id"}
    from . import form_fill
    problem = form_fill.precheck(ref, kind, tab_id)   # name lookups happen before the one-at-a-time lock
    if problem:
        return 400, {"ok": False, "error": problem}
    if not _FILL_LOCK.acquire(blocking=False):
        return 409, {"ok": False, "error": "A form fill is already running - wait for it to finish."}
    try:
        from . import form_fill
        res = form_fill.fill_application(ref, kind=kind, tab_id=tab_id)
    finally:
        _FILL_LOCK.release()
    return (200 if res.get("ok") else 400), res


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


def recover_local_tasks(conn=None):
    """Resume local CV and cover-letter builds left queued or interrupted by a restart."""
    own_conn = conn is None
    conn = conn or dbmod.init_db()
    try:
        rows = conn.execute(
            "SELECT task_id, job_id, action FROM agent_tasks "
            "WHERE action IN ('draft_cv','cover_letter') AND status IN ('queued','doing') "
            "ORDER BY task_id").fetchall()
    finally:
        if own_conn:
            conn.close()
    from . import cover_page
    started = 0
    for row in rows:
        task_id, job_id, action = row["task_id"], row["job_id"], row["action"]
        if not job_id:
            continue
        if action == "draft_cv":
            target, args = build_cv_now, (task_id, job_id)
        else:
            cover_page._running.add(job_id)
            target, args = cover_page._write, (task_id, job_id, {})
        threading.Thread(target=target, args=args, daemon=True).start()
        started += 1
    return started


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
        errlog.record("cv", "exception", f"CV build failed: {e}", e, where="cv:draft_cv")
        dbmod.set_task(conn, task_id, "failed", f"build failed: {e}"[:200])
        automation.log_run(automation.conn(), "cv_draft", None, None, f"build failed for {job_id}: {e}"[:160],
                           "failed", "dashboard")


def main(port=None, host=None, open_browser=False, dispatch_poller=True, chat_on=True, allow_remote_chat=False):
    """Serve the dashboard until Ctrl+C."""
    global HOST, PORT, CHAT, READ_ONLY
    HOST = host or HOST
    PORT = int(port or PORT)
    READ_ONLY = not dispatch_poller
    from . import ai_routing
    ai_routing.hydrate_user_env()
    errlog.install(rotate=True)
    dbmod.init_db()
    web_guard.set_bind(HOST)
    if HOST not in ("127.0.0.1", "localhost"):
        if allow_remote_chat:
            web_guard.allow_bind_hosts(HOST, PORT)
        else:
            chat_on = False
            print("Ask AI panel is off: the dashboard is not on 127.0.0.1 (use --allow-remote-chat to override).")
    if chat_on:
        from . import chat
        CHAT = chat.Chat(read_only=READ_ONLY)
    if dispatch_poller:
        from . import dispatch
        dispatch.poller(60)   # hands queued tasks to the user's AI, one at a time
        from . import imap_alerts
        imap_alerts.poller()   # job-alert emails: a quiet read-only check every alerts.poll_minutes (15)
    url = f"http://{HOST}:{PORT}"
    if HOST == "127.0.0.1":
        try:
            from . import native_messaging
            native_messaging.set_bridge_url(url)
        except (OSError, ValueError):
            pass
    if dispatch_poller:
        try:   # local artifact builds are quick; resume ones interrupted by a dashboard restart
            recover_local_tasks()
        except Exception as e:
            errlog.record("tasks", "exception", f"could not recover local draft tasks: {e}", e, where="serve:recover")
        try:   # jobs queued for the apply queue before the dashboard last closed
            from . import apply_queue
            threading.Thread(target=apply_queue.resume, daemon=True).start()
        except Exception:
            pass
        try:   # interview prep packs queued while the dashboard was closed (e.g. `legwork outcome ... interview`)
            from . import interview_prep
            interview_prep.SERVER = True
            threading.Thread(target=interview_prep.kick_pending, daemon=True).start()
        except Exception:
            pass
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    print(f"Legwork dashboard -> {url}  (Ctrl+C to stop)")
    if open_browser:
        import webbrowser
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        if CHAT is not None:
            CHAT.shutdown()
        srv.server_close()


if __name__ == "__main__":
    main()
