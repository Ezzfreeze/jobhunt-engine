"""Plain-Python operations shared by the CLI and the MCP server.

Every function returns JSON-friendly data. None of them submits an application, sends an
email or fills a form: the engine prepares, a person decides and presses Submit.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json

from . import db as dbmod
from . import paths
from . import score as scoremod

HIDDEN_STATUSES = ("applied", "rejected", "skipped", "closed", "dead", "nolink", "flagged", "removed")
STAGES = ("ack", "progress", "screening", "assessment", "interview", "offer", "rejected", "closed", "withdrawn")


def _quiet(fn, *a, **kw):
    """Run a chatty function without letting its prints corrupt an MCP stdio stream."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out = fn(*a, **kw)
    return out, buf.getvalue()


def _loads(s, default):
    try:
        v = json.loads(s) if s else None
    except (TypeError, ValueError):
        v = None
    return default if v is None else v


def _conn():
    return dbmod.init_db()


# ------------------------------------------------------------------ profile
def get_profile() -> dict:
    """The search settings the engine scores against (API keys stripped)."""
    p = scoremod.load_prefs()
    using_example = not paths.prefs_path().exists()
    tracks = {k: {"label": v.get("label"), "titles": v.get("titles", []), "workstyle_pref": v.get("workstyle_pref", [])}
              for k, v in p.get("tracks", {}).items()}
    return {
        "home": str(paths.home()),
        "using_fictional_example": using_example,
        "candidate": {k: v for k, v in p.get("candidate", {}).items() if k in ("name", "base_location", "available_from")},
        "salary": p.get("salary", {}),
        "location": {k: p.get("location", {}).get(k) for k in
                     ("search_town", "search_radius_miles", "commutable", "remote_ok", "hybrid_ok", "relocate")},
        "tracks": tracks,
        "have_skills": p.get("likelihood", {}).get("have_skills", []),
        "employer_exclude": p.get("scoring", {}).get("employer_exclude", []),
        "board_bar": p.get("report", {}).get("min_score_to_list", 45),
        "notes": _notes(),
    }


def _notes() -> str:
    """The person's private rules/context (profile/notes.md) - read it before acting for them."""
    n = paths.profile_dir() / "notes.md"
    return n.read_text(encoding="utf-8") if n.exists() else ""


# ------------------------------------------------------------------ board
def _row_summary(r, is_read=None, adjusted=None) -> dict:
    from . import advert_read
    bd = _loads(r["breakdown_json"], {})
    if is_read is None:
        try:
            is_read = advert_read.read_states(_conn(), [r["job_id"]]).get(r["job_id"]) == "read"
        except Exception:
            is_read = scoremod.advert_is_read(dict(r))
    is_read = bool(is_read and scoremod.advert_is_read({"reasons_json": r["reasons_json"]}))
    job = {"job_id": r["job_id"], "title": r["title"], "company": r["company"], "location": r["location"],
           "workstyle": r["workstyle"], "pay": r["salary_text"], "_ranking_score": r["score"],
           "likelihood": bd.get("likelihood"),
           "breakdown": bd, "reasons_json": r["reasons_json"], "track": r["track"],
           "status": r["status"] or "new",
           "posted": r["posted"], "url": r["url"]}
    if adjusted is None and is_read:
        try:
            from . import track_record
            prefs = scoremod.load_prefs()
            if track_record.enabled(prefs):
                pred = track_record.predict(job, track_record.load_model(_conn(), prefs=prefs), prefs=prefs)
                adjusted = pred.get("adjusted")
        except Exception:
            adjusted = None
    if adjusted is not None and is_read:
        job["display_likelihood"] = adjusted
    return scoremod.decorate_likelihood(job, is_read=is_read)


def list_board(limit: int = 20, track: str | None = None, min_score: int | None = None) -> list[dict]:
    """Open roles above the existing points eligibility bar, best likelihood first."""
    prefs = scoremod.load_prefs()
    bar = prefs["report"]["min_score_to_list"] if min_score is None else int(min_score)
    q = ("SELECT * FROM jobs WHERE excluded=0 AND duplicate_of IS NULL AND score>=? AND coalesce(status,'new') NOT IN (%s)"
         % ",".join("?" * len(HIDDEN_STATUSES)))
    args = [bar, *HIDDEN_STATUSES]
    if track:
        q += " AND track=?"
        args.append(track)
    q += " ORDER BY score DESC"
    c = _conn()
    rows = c.execute(q, args).fetchall()
    if limit <= 0:
        return []
    try:
        from . import track_record
        track_record.load_model(c, prefs=prefs)
    except Exception:
        pass
    decorated = scoremod.decorate_jobs([dict(r) for r in rows], prefs=prefs, conn=c)
    by_id = {j["job_id"]: j for j in decorated}
    out = [_row_summary(r, is_read=by_id[r["job_id"]]["is_read"],
                        adjusted=by_id[r["job_id"]].get("likelihood")) for r in rows]
    return scoremod.sort_by_likelihood(out)[:int(limit)]


def get_job(job_id: str) -> dict:
    """Everything known about one job: full advert text, score reasons, any advert read."""
    c = _conn()
    r = c.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not r:
        return {"error": f"no job {job_id!r} - use list_board to find ids"}
    out = _row_summary(r)
    desc = r["description"] or ""
    if not desc.strip() and str(r["source"] or "").startswith("portal:"):
        try:   # read the full advert with the job board's own `detail` command, once, and keep it
            from . import portals
            desc = portals.fill_description(dict(r)) or ""
            if desc:
                c.execute("UPDATE jobs SET description=? WHERE job_id=?", (desc, job_id))
                c.commit()
        except Exception:
            desc = ""
    out.update({"description": desc, "reasons": _loads(r["reasons_json"], []),
                "flags": _loads(r["flags_json"], []), "breakdown": _loads(r["breakdown_json"], {}),
                "ranking_factors": scoremod.ranking_factors({"breakdown_json": r["breakdown_json"]}),
                "excluded": bool(r["excluded"])})
    from . import rescore_db
    rv = rescore_db.conn().execute("SELECT * FROM reviews WHERE job_id=?", (job_id,)).fetchone()
    if rv:
        out["review"] = {"likelihood": rv["likelihood"], "reason": rv["reason"], "haves": _loads(rv["haves_json"], []),
                         "gaps": _loads(rv["gaps_json"], []), "reviewed": rv["reviewed"]}
    apps = [dict(a) for a in c.execute("SELECT app_id, stage, applied_at, method FROM applications WHERE job_id=?", (job_id,))]
    if apps:
        out["applications"] = apps
    return out


def record_review(job_id: str, likelihood: int, reason: str, haves: list[str] | None = None,
                  gaps: list[str] | None = None) -> dict:
    """Store a full-advert likelihood read and rescore the ranking factors."""
    likelihood = int(likelihood)
    if not 0 <= likelihood <= 100:
        return {"error": "likelihood must be 0-100"}
    c = _conn()
    if not c.execute("SELECT 1 FROM jobs WHERE job_id=?", (job_id,)).fetchone():
        return {"error": f"no job {job_id!r}"}
    from . import rescore_db
    rc = rescore_db.conn()
    rescore_db.add(rc, [job_id, str(likelihood), reason, "--haves=" + ";".join(haves or []),
                        "--gaps=" + ";".join(gaps or [])])
    _quiet(rescore_db.rescore, rc)
    r = _conn().execute("SELECT score, excluded FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    return {"job_id": job_id, "likelihood": likelihood, "likelihood_label": scoremod.likelihood_label(likelihood, True),
            "on_board": not r["excluded"]}


# ------------------------------------------------------------------ harvest / pipeline
def run_pipeline(harvest: bool = True, hours: int = 48, per: int = 20, sites: str = "indeed,linkedin",
                 seed: str | None = None, auto_read: bool | None = None) -> dict:
    """Harvest fresh roles (optional), then score, store and report. Returns counts + log."""
    from . import run_daily
    log = []
    path = None
    if harvest:
        from . import jobspy_harvest, automation
        # JobSpy is opt-in (Indeed/LinkedIn terms): disabled -> one clear line, then carry on.
        if jobspy_harvest.enabled(scoremod.load_prefs()):
            try:
                (path, jobs, hlog), _ = _quiet(jobspy_harvest.run, hours, per, sites.split(","))
            except Exception as e:  # network / board blocking: keep going with what we have
                log.append(f"harvest failed: {e}")
                path, jobs = None, []
            else:
                log += hlog
                ac = automation.conn()
                automation.log_run(ac, "jobspy", len(jobs), len(jobs), f"{len(jobs)} roles from JobSpy", trigger="jobhunt run")
                ac.commit()
        else:
            log.append(jobspy_harvest.OFF_HINT)
        pjobs, plog = _portal_harvest(hours, log)
        if pjobs:   # merge community-portals boards into the same seed file
            path = _merge_seed(path, pjobs)
        seed = seed or path
    res, out = _quiet(run_daily.run, seed=seed, auto_read=auto_read, trigger="jobhunt run")
    res["log"] = log + [ln for ln in out.splitlines() if ln.strip()][-15:]
    return res


def _portal_harvest(hours, log):
    """Enabled community-portals job boards (see portals.py). Never breaks the main run."""
    try:
        from . import portals, score
        if not portals.enabled():
            return [], []
        pjobs, plog, stats = portals.harvest(score.load_prefs(), hours=hours)
        portals.log_runs(stats)
        log += plog
        return pjobs, plog
    except Exception as e:
        log.append(f"job-board portals failed: {e}")
        return [], []


def _merge_seed(path, extra):
    import datetime as _dt
    import json as _json
    rows = []
    if path:
        try:
            rows = _json.loads(open(path, encoding="utf-8").read())
        except (OSError, ValueError):
            rows = []
    out = path or str(paths.data_dir() / f"seed_portals_{_dt.date.today()}.json")
    with open(out, "w", encoding="utf-8") as f:
        _json.dump(rows + list(extra), f, ensure_ascii=False, indent=1)
    return out


def search_jobs(hours: int = 48, per: int = 15, sites: str = "indeed,linkedin") -> dict:
    """Harvest fresh roles (JobSpy when it is opted in, plus job boards and the seed), score them and
    return the new board top. (Advert reading is left to read_adverts so this call returns quickly.)"""
    res = run_pipeline(harvest=True, hours=hours, per=per, sites=sites, auto_read=False)
    res["board"] = list_board(15)
    return res


def read_adverts(limit: int = 10, job_id: str | None = None, provider: str | None = None) -> dict:
    """Read the FULL advert of board candidates (or one job) with the person's AI, record the reads and rescore.
    Filters run first; reads are budgeted per day. provider: claude|codex|gemini|antigravity|ollama|rules."""
    from . import advert_read
    res, _ = _quiet(advert_read.run, limit=limit, job_id=job_id, provider=provider, trigger="mcp", log=lambda *_: None)
    return res


def flag_job(job_id: str, evidence: str) -> dict:
    """Hide a suspicious advert from Discover and remove it from the apply queue with checkable evidence."""
    if not str(evidence or "").strip():
        return {"ok": False, "error": "evidence is required"}
    c = _conn()
    from . import suspicious
    try:
        return suspicious.flag_job(c, job_id, evidence)
    finally:
        c.close()


def restore_flag(job_id: str) -> dict:
    """Restore a flagged advert to its previous board status."""
    c = _conn()
    from . import suspicious
    try:
        return suspicious.restore_flag(c, job_id)
    finally:
        c.close()


def skip_job(job_id: str, reason: str = "", chips: list[str] | None = None) -> dict:
    """Mark a role 'not for me' ONLY when the person says so: takes it off the board and records why, so
    the advert reader calibrates similar roles. chips: wrong level | people-manager role | wrong sector |
    too far | pay too low | not my skills."""
    from . import fit_feedback
    return fit_feedback.skip_job(job_id, reason, chips, trigger="mcp")


def mark_closed(job_id: str, evidence: str, url: str | None = None, source: str = "browser") -> dict:
    """Record a vacancy closure with a short quote or HTTP status as evidence; never treat it as a rejection."""
    evidence = str(evidence or "").strip()
    source = str(source or "browser").strip().lower()
    if not evidence:
        return {"ok": False, "error": "evidence is required"}
    if len(evidence) > 500:
        return {"ok": False, "error": "evidence must be 500 characters or fewer"}
    if source not in ("browser", "fetch", "person"):
        return {"ok": False, "error": "source must be browser, fetch, or person"}

    c = _conn()
    job_row = c.execute("SELECT job_id, title, company, url, status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not job_row:
        return {"ok": False, "error": f"no job {job_id!r}"}
    job = dict(job_row)
    evidence_url = str(url or job.get("url") or "").strip()[:2000]

    from . import advert_read, apply_queue, automation, outcomes
    advert_read.ensure_tables(c)
    apply_queue.ensure_tables(c)
    automation.ensure_tables(c)
    # outcomes.conn() applies the app_events schema before we use this shared connection.
    oc = outcomes.conn()
    oc.close()

    advert = c.execute("SELECT status, note FROM adverts WHERE job_id=?", (job_id,)).fetchone()
    queue_row = c.execute("SELECT state FROM apply_queue WHERE job_id=?", (job_id,)).fetchone()
    active_tasks = c.execute("SELECT task_id FROM agent_tasks WHERE job_id=? AND action='apply' "
                             "AND status IN ('queued','doing')", (job_id,)).fetchall()
    apps = [dict(r) for r in c.execute("SELECT app_id, stage FROM applications WHERE job_id=? ORDER BY app_id", (job_id,))]

    event_ref = evidence_url or evidence
    changed = (job.get("status") != "closed" or not advert or advert["status"] != "closed"
               or advert["note"] != evidence or bool(queue_row and queue_row["state"] in apply_queue.ACTIVE)
               or bool(active_tasks))
    event_specs = []
    for app in apps:
        stage = str(app.get("stage") or "").lower()
        if stage == "prepared":
            kind, note = "closed", evidence
            if not any((r[0] or "") == source and (r[1] or "") == event_ref and (r[2] or "") == note
                       for r in c.execute("SELECT source, ref, note FROM app_events WHERE app_id=? AND kind='closed'",
                                           (app["app_id"],))):
                changed = True
            changed = True  # migrate the prepared record to a terminal, non-rejection state
            event_specs.append((app["app_id"], kind, note))
        elif stage in ("applied", "ack", "progress", "screening", "assessment", "interview", "offer"):
            kind, note = "note", "advert closed"
            if not any((r[0] or "") == source and (r[1] or "") == event_ref and (r[2] or "") == note
                       for r in c.execute("SELECT source, ref, note FROM app_events WHERE app_id=? AND kind='note'",
                                           (app["app_id"],))):
                changed = True
            event_specs.append((app["app_id"], kind, note))

    stamp = dbmod.now()
    c.execute("UPDATE jobs SET status='closed' WHERE job_id=? AND coalesce(status,'')!='closed'", (job_id,))
    if not advert or advert["status"] != "closed" or advert["note"] != evidence:
        c.execute("INSERT INTO adverts (job_id, status, note, fetched_at) VALUES (?, 'closed', ?, ?) "
                  "ON CONFLICT(job_id) DO UPDATE SET status='closed', note=excluded.note, fetched_at=excluded.fetched_at",
                  (job_id, evidence, stamp))
    if queue_row and queue_row["state"] in apply_queue.ACTIVE:
        c.execute("UPDATE apply_queue SET state='removed', note=?, updated_at=? WHERE job_id=?",
                  (f"closed: {evidence}"[:500], stamp, job_id))
    c.execute("UPDATE agent_tasks SET status='cancelled', result=?, updated_at=? WHERE job_id=? AND action='apply' "
              "AND status IN ('queued','doing')", (f"closed: {evidence}"[:500], stamp, job_id))

    for app_id, kind, note in event_specs:
        exists = c.execute("SELECT 1 FROM app_events WHERE app_id=? AND kind=? AND source=? AND coalesce(ref,'')=? "
                           "AND note=?", (app_id, kind, source, event_ref, note)).fetchone()
        if kind == "closed":
            c.execute("UPDATE applications SET stage='closed', updated_at=? WHERE app_id=? AND stage='prepared'",
                      (stamp, app_id))
        if not exists:
            c.execute("INSERT OR IGNORE INTO app_events (app_id, at, kind, source, ref, note) VALUES (?,?,?,?,?,?)",
                      (app_id, dt.datetime.now().isoformat(timespec="seconds"), kind, source, event_ref, note))
    c.commit()

    if changed:
        run_at = dt.datetime.now().isoformat(timespec="microseconds")
        automation.log_run(c, "advert_closed", 1, 1,
                           f"{job.get('company') or 'Unknown company'} - {job.get('title') or job_id} - {evidence}"[:300],
                           status="ok", trigger=source, started=run_at, finished=run_at)
    return {"ok": True, "job_id": job_id, "title": job.get("title"), "company": job.get("company"),
            "evidence": evidence, "changed": changed}


# ------------------------------------------------------------------ CVs
def draft_cv(job_id: str | None = None, variant: str | None = None) -> dict:
    """Build a factual CV (DOCX + PDF) - tailored to a job if job_id is given. Never invents experience."""
    from . import cvbuild
    job = None
    if job_id:
        r = _conn().execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not r:
            return {"error": f"no job {job_id!r}"}
        job = dict(r)
    out = cvbuild.build(job, variant=variant)
    return {"docx": out["docx"], "pdf": out["pdf"], "using_fictional_example": not paths.cv_content_path().exists()}


def draft_cover_letter(job_id: str, tone: str = "warm", length: str = "standard", angle: str = "",
                       force: bool = False) -> dict:
    """Write a cover letter for a job with the person's own AI: a drafter, then a reviewer that checks
    every claim against their CV facts and the advert. Sentences that can't be traced are returned in
    'flags' for the person to check - never present them as fact. tone: warm|direct|formal;
    length: short|standard|long. Returns the letter text, flags and file paths. Never sends anything.
    If the person has edited the letter, pass force=True only after they confirm replacing it."""
    from . import cover_letter
    r = cover_letter.generate(job_id, tone=tone, length=length, angle=angle, force=force, trigger="mcp",
                              log=lambda *_: None)
    if not r.get("ok"):
        return r
    return {"ok": True, "text": cover_letter.letter_text(r["letter"]), "short_version": r["letter"].get("short_version"),
            "flags": r["flags"], "issues": r["issues"], "method": r["method"], "provider": r["provider"],
            "files": r["files"], "note": r.get("note", "")}


def design_cv_template(request: str, start_from: str = "classic", draft_id: str = "") -> dict:
    """Design a CV LOOK with the person's AI from their description (e.g. 'two columns, teal sidebar, serif
    headings'). Only layout, colours, fonts and CSS are generated - CV content always comes from their facts.
    The CSS is safety-checked. Returns a draft id, the path of an HTML preview and ATS/contrast checks.
    Pass draft_id to refine an earlier draft. Saving a design needs the person's click in CV Studio
    (http://127.0.0.1:8765/cv-studio) - this tool never saves or changes their templates."""
    from . import cv_designs, paths
    try:
        d = cv_designs.design(request, start_from or "classic", draft_id=draft_id or None)
    except cv_designs.DesignError as e:
        return {"ok": False, "error": "; ".join(e.problems)}
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    prev = paths.tmp_dir() / f"cv-design-{d['id']}.html"
    prev.write_text(cv_designs.preview_draft(d["id"]), encoding="utf-8")
    now = d["now"]
    return {"ok": True, "draft_id": d["id"], "version": d["current"] + 1, "name": now["name"],
            "summary": now["summary"], "ats_safe": now["ats_safe"], "contrast": now["contrast"],
            "removed_for_safety": now["notes"], "preview_html": str(prev),
            "next": "Ask the person to open CV Studio to compare versions and press Save design if they like it."}


# ------------------------------------------------------------------ applications / outcomes
def log_application(job_id: str | None = None, title: str | None = None, company: str | None = None,
                    url: str | None = None, method: str = "", cv_variant: str = "", notes: str = "",
                    applied_on: str | None = None, stage: str = "applied") -> dict:
    """Record an application the PERSON has submitted (this tool never submits anything).
    stage='prepared' records one that is filled in and waiting at the review page for the person."""
    if stage not in ("applied", "prepared"):
        return {"error": "stage must be applied or prepared"}
    c = _conn()
    job = {}
    if job_id:
        r = c.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not r:
            return {"error": f"no job {job_id!r}"}
        job = dict(r)
    elif not (title and company):
        return {"error": "give a job_id from the board, or title + company"}
    job.update({"job_id": job.get("job_id"), "title": title or job.get("title"), "company": company or job.get("company"),
                "url": url or job.get("url")})
    when = applied_on or dt.date.today().isoformat()

    if stage == "applied":
        if job.get("job_id"):
            prepared = c.execute("SELECT app_id FROM applications WHERE job_id=? AND stage='prepared' ORDER BY app_id DESC",
                                 (job["job_id"],)).fetchall()
            existing = prepared[0] if prepared else None
        else:
            prepared = c.execute("SELECT app_id FROM applications WHERE stage='prepared' AND title=? AND company=? "
                                 "ORDER BY app_id DESC", (job["title"], job["company"])).fetchall()
            existing = prepared[0] if len(prepared) == 1 else None
        if existing:
            app_id = int(existing["app_id"])
            applied_at = (when + "T09:00:00") if applied_on else dbmod.now()
            c.execute("UPDATE applications SET stage='applied', applied_at=?, updated_at=? WHERE app_id=?",
                      (applied_at, dbmod.now(), app_id))
            if job.get("job_id"):
                c.execute("UPDATE jobs SET status='applied' WHERE job_id=?", (job["job_id"],))
            c.commit()
            from . import outcomes
            oc = outcomes.conn()
            outcomes.log(oc, app_id, "applied", when, "applications log", (method or "").split(" ")[0])
        else:
            app_id = dbmod.log_application(c, job, method=method, cv_variant=cv_variant, notes=notes)
            if applied_on:
                c.execute("UPDATE applications SET applied_at=? WHERE app_id=?", (applied_on + "T09:00:00", app_id))
                c.commit()
            try:
                from . import outcomes
                oc = outcomes.conn()
                outcomes.log(oc, app_id, "applied", when, "applications log", (method or "").split(" ")[0])
            except Exception:
                pass
    else:
        app_id = dbmod.log_application(c, job, method=method, cv_variant=cv_variant, notes=notes, stage="prepared")
        c.execute("UPDATE applications SET stage='prepared', applied_at=?, updated_at=? WHERE app_id=?",
                  (dbmod.now(), dbmod.now(), app_id))
        c.commit()
        return {"app_id": app_id, "title": job["title"], "company": job["company"], "stage": "prepared"}

    try:
        from . import track_record
        track_record.record_application_snapshot(c, app_id, job, method=method, prefs=scoremod.load_prefs())
        c.commit()
    except Exception:
        pass
    try:   # apply flow: a submitted application frees a waiting slot and leaves the apply queue
        from . import apply_queue, dispatch
        dispatch.on_application_moved(app_id)
        apply_queue.on_prepared_application(job.get("job_id"))
    except Exception:
        pass
    return {"app_id": app_id, "title": job["title"], "company": job["company"], "stage": "applied"}


def log_outcome(app_id: int, stage: str, date: str | None = None, source: str = "", ref: str = "",
                note: str = "") -> dict:
    """Log a reply with its evidence (e.g. source='gmail', ref=<message id>). Moves the stage forward."""
    return _log_outcome(app_id, stage, date, source, ref, note, auto_prep=True)


def confirm_applied(app_id: int, source: str, ref: str, date: str | None = None, note: str = "") -> dict:
    """Record an application confirmation email by message ID; this never submits anything."""
    source = str(source or "").strip().lower()
    ref = str(ref or "").strip()
    if source not in ("gmail", "imap"):
        return {"error": "source must be gmail or imap"}
    if not ref:
        return {"error": "message id is required as evidence"}
    if date:
        try:
            dt.date.fromisoformat(str(date))
        except ValueError:
            return {"error": "date must be YYYY-MM-DD"}
    from . import confirmations, outcomes
    oc = outcomes.conn()
    return confirmations.apply(oc, app_id, {"source": source, "message_id": ref, "received_at": date,
                                             "date": date, "note": note})


def _log_outcome(app_id, stage, date=None, source="", ref="", note="", auto_prep=True) -> dict:
    stage = stage.lower()
    if stage not in STAGES:
        return {"error": f"stage must be one of {', '.join(STAGES)}"}
    from . import outcomes
    oc = outcomes.conn()
    app = oc.execute("SELECT job_id, stage, title FROM applications WHERE app_id=?", (int(app_id),)).fetchone()
    if not app:
        return {"error": f"no application #{app_id}"}
    reply_kinds = ("ack", "screening", "assessment", "interview", "offer", "rejected")
    if stage in reply_kinds and str(app["stage"] or "").lower() == "prepared":
        reply_date = date or dt.date.today().isoformat()
        oc.execute("UPDATE applications SET stage='applied', applied_at=?, updated_at=? WHERE app_id=?",
                   (reply_date + "T09:00:00", dbmod.now(), int(app_id)))
        if app["job_id"]:
            oc.execute("UPDATE jobs SET status='applied' WHERE job_id=?", (app["job_id"],))
        outcomes.log(oc, app_id, "applied", reply_date, "inferred from " + stage + " reply", ref,
                     "Application inferred as submitted from " + stage + " reply" + (": " + note if note else ""))
        try:
            if app["job_id"]:
                from . import score, track_record
                job = oc.execute("SELECT * FROM jobs WHERE job_id=?", (app["job_id"],)).fetchone()
                if job:
                    track_record.record_application_snapshot(oc, int(app_id), dict(job), method="inferred from reply",
                                                             prefs=scoremod.load_prefs())
                    oc.commit()
        except Exception:
            pass
    if stage == "withdrawn":
        oc.execute("UPDATE applications SET stage='withdrawn', updated_at=? WHERE app_id=?", (dbmod.now(), int(app_id)))
        oc.commit()
    else:
        outcomes.log(oc, app_id, stage, date or dt.date.today().isoformat(), source, ref, note)
    r = oc.execute("SELECT app_id, job_id, title, company, stage FROM applications WHERE app_id=?", (int(app_id),)).fetchone()
    out = dict(r)
    from . import dispatch
    dispatch.on_application_moved(app_id)
    if stage in ("applied", "withdrawn", "rejected"):
        from . import apply_queue
        apply_queue.on_prepared_application(r["job_id"])
    if auto_prep and stage in ("screening", "assessment", "interview"):
        try:   # an interview is coming: build its prep pack in the background (once; daily cap; can be turned off)
            from . import interview_prep
            out["prep"] = interview_prep.auto_trigger(int(app_id), stage)["state"]
        except Exception as e:
            out["prep"] = f"not started ({e})"[:120]
    return out


def list_applications(limit: int = 50) -> list[dict]:
    """Applications, newest first, with their current stage."""
    rows = _conn().execute("SELECT app_id, job_id, title, company, applied_at, method, stage FROM applications "
                           "ORDER BY applied_at DESC LIMIT ?", (int(limit),))
    return [dict(r) for r in rows]


def get_insights() -> dict:
    """What is converting: reply/progress rates and plain-English findings from logged outcomes."""
    from . import outcomes
    oc = outcomes.conn()
    outcomes.enrich(oc)
    s = outcomes.compute(oc)
    dims = {k: [{kk: r[kk] for kk in ("cat", "n", "progressed", "declined", "awaiting", "ghosted")} for r in d["rows"]]
            for k, d in s["dims"].items()}
    return {"total": s["total"], "counts": s["counts"], "response_rate": s["response_rate"],
            "progress_rate": s["progress_rate"], "insights": outcomes.insights(s), "by": dims}


# ------------------------------------------------------------------ preferences writes
import threading as _threading

_prefs_tlock = _threading.RLock()


@contextlib.contextmanager
def prefs_lock(timeout: float = 10.0):
    """Serialise preferences writes across threads (RLock) and processes (an O_EXCL lock file)."""
    import os
    import time
    lock = paths.profile_dir() / ".preferences.lock"
    with _prefs_tlock:
        deadline = time.time() + timeout
        while True:
            try:
                fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                break
            except FileExistsError:
                try:   # a lock left by a crashed writer is stale after 60 s
                    if time.time() - lock.stat().st_mtime > 60:
                        lock.unlink()
                        continue
                except OSError:
                    pass
                if time.time() > deadline:
                    raise TimeoutError("preferences are locked by another Legwork process")
                time.sleep(0.05)
        try:
            yield
        finally:
            try:
                lock.unlink()
            except OSError:
                pass


def write_prefs_atomic(data: dict, backup: bool = True, keep: int = 20):
    """Back up profile/preferences.json to profile/backups/, then temp-file + os.replace. Call inside prefs_lock()."""
    import os
    p = paths.prefs_path()
    if backup and p.exists():
        bdir = paths.backups_dir()
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        (bdir / f"preferences.{stamp}.json").write_bytes(p.read_bytes())
        olds = sorted(bdir.glob("preferences.*.json"))
        for f in olds[:-keep]:
            try:
                f.unlink()
            except OSError:
                pass
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    paths.invalidate_file_cache(p)


def get_interview_prep(app_id: int | None = None, job_id: str | None = None) -> dict:
    """The interview prep pack for an application (or a job): logistics, brief, likely questions with
    story-linked answers, gaps, questions to ask. Read-only - build it on the dashboard (/prep/<app_id>)
    or with `jobhunt prep <id>`."""
    from . import interview_prep
    try:
        key = interview_prep.key_for(app_id, job_id)
    except ValueError as e:
        return {"error": str(e)}
    p = interview_prep.load_pack(key)
    if not p:
        return {"error": f"no prep pack yet for {key} - open /prep/{app_id or 'job/' + str(job_id)} or run `jobhunt prep`"}
    return {"key": key, "title": p.get("title"), "company": p.get("company"), "status": p.get("status"),
            "method": p.get("method"), "flags": p.get("flags", []),
            "sections": {k: (v or {}).get("text", "") for k, v in (p.get("sections") or {}).items()},
            "questions": p.get("questions", [])}


def build_story_bank() -> dict:
    """Draft STAR stories from the CV facts (grounded: invented facts are flagged UNVERIFIED). Drafts wait for
    the person's approval on the dashboard (/stories) - the approved story bank is never changed by this."""
    from . import stories, interview_prep
    _, prov = interview_prep.pick_provider()
    res = stories.build(provider=prov, log=lambda *a, **k: None)
    if res.get("stories"):
        stories.save_drafts(res["stories"])
    return {"drafted": len(res.get("stories", [])), "flagged": res.get("flagged", 0), "method": res.get("method"),
            "error": res.get("error"), "next": "Review and approve them on /stories (Profile > Story bank)."}
