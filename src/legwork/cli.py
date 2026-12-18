"""Legwork command line (`legwork`).

    legwork setup                first-run wizard: finds your AI tools, reads your CV, connects MCP
    legwork init                 plain setup with flags (no AI)
    legwork demo                 explore with fictional data
    legwork run                  harvest + score + report (the daily job)
    legwork serve                open the dashboard
    legwork mcp                  let your AI assistant drive it (MCP server)

Legwork does the legwork. You make the call.
Run `legwork <command> -h` for details. Your data lives in ~/.legwork (or $LEGWORK_HOME).
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__, paths


def _print_json(obj):
    print(json.dumps(obj, indent=1, ensure_ascii=False, default=str))


def _err(msg) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return 2


# ------------------------------------------------------------------ commands
def cmd_init(a):
    from . import paths, wizard
    fresh = not paths.prefs_path().exists()   # a NEW home: JobSpy is opt-in, so record the off default
    rc = wizard.run(a)
    if rc == 0 and fresh:
        _jobspy_default_off()
    return rc


def _jobspy_default_off():
    """`legwork init` has no JobSpy question, so a NEW home records the safe default: off.

    Without this its fresh preferences.json would have no key and look like a home from before the
    opt-in, which jobspy_harvest.enabled() counts as ON on purpose."""
    from . import jobspy_harvest, paths, profile, score
    if not paths.prefs_path().exists():
        return
    prefs = score.load_prefs()
    if jobspy_harvest.PREF_KEY in (prefs.get("harvest") or {}):
        return
    prefs.setdefault("harvest", {})[jobspy_harvest.PREF_KEY] = False
    profile.save_prefs(prefs, "`legwork init`: JobSpy off by default")
    print("JobSpy harvesting: off by default - `legwork sources jobspy on` switches it on "
          "(read the terms warning).")


def cmd_setup(a):
    if getattr(a, "update", False):
        from . import profile_cli
        return profile_cli.update_cv(a)
    from . import setup
    return setup.run(a)


def cmd_connect_browser(a):
    import webbrowser
    from . import extension_status, native_messaging
    if not extension_status.extension_status()["available"]:
        print(extension_status.COMING_SOON)
        return 0
    base = native_messaging.bridge_url()
    if not base:
        return _err("No active Legwork dashboard found. Start `legwork serve` first, then retry.")
    url = base + "/connect-browser"
    webbrowser.open(url)
    print("Browser pairing page opened. Confirm the request in the extension; no bearer token was displayed.")
    return 0


def cmd_native_host(a):
    from . import native_host
    return native_host.run()


def cmd_profile(a):
    from . import profile_cli
    return profile_cli.run(a)


def cmd_ai(a):
    from . import ai_detect, ai_routing
    if getattr(a, "aiact", None) == "set":
        from . import profile_cli
        return profile_cli.set_ai(a)
    prefs = __import__("legwork.score", fromlist=["load_prefs"]).load_prefs()
    rows = ai_routing.routing_table(prefs)
    if getattr(a, "json", False):
        _print_json(rows)
        return 0
    print("AI routing (task | model | why)")
    for row in rows:
        print(f"{row['task']:<18} {row['model']:<34} {row['why']}")
    return 0


def cmd_demo(a):
    from . import demo
    real = paths.home()
    res = demo.build(a.home)
    print(f"Demo home: {res['home']}  (your own Legwork home, {real}, is untouched)")
    if a.no_serve:
        print(f"Open it later with:  LEGWORK_HOME={res['home']} legwork serve")
        return 0
    from . import app
    app.main(port=a.port, open_browser=not a.no_browser)
    return 0


def cmd_harvest(a):
    from . import jobspy_harvest, score
    if not jobspy_harvest.enabled(score.load_prefs()):
        print(jobspy_harvest.OFF_HINT)
        return 0
    out, jobs, log = jobspy_harvest.run(a.hours, a.per, a.sites.split(","), a.out)
    print("\n".join(log))
    print(f"{len(jobs)} jobs -> {out}")
    print("Next: `legwork run --no-harvest --seed " + out + "` to score them (or just `legwork run`).")
    return 0


def cmd_run(a):
    from . import tools
    log_f = None
    if a.log:
        log_f = open(paths.run_log(), "a", encoding="utf-8")
        log_f.write(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] Legwork daily run start\n")
    try:
        if a.seed_only:
            from . import run_daily
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res = run_daily.run(seed_only=a.seed_only)
            text = buf.getvalue()
        else:
            res = tools.run_pipeline(harvest=not a.no_harvest, hours=a.hours, per=a.per, sites=a.sites, seed=a.seed)
            text = "\n".join(res.pop("log", []))
        print(text)
        if log_f:
            log_f.write(text + "\n")
    finally:
        if log_f:
            log_f.write(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] done\n")
            log_f.close()
    if not a.log:
        print("\nOpen the board: `legwork serve`" if res.get("scored") else "")
    return 0


def cmd_serve(a):
    from . import app
    if not paths.prefs_path().exists():
        print("First time here? The dashboard will open the browser setup wizard. Run `legwork demo` to explore fictional data.")
    app.main(port=a.port, host=a.host, open_browser=not a.no_browser, dispatch_poller=not a.no_dispatch,
             chat_on=not a.no_chat, allow_remote_chat=a.allow_remote_chat)
    return 0


def cmd_board(a):
    from . import tools
    rows = tools.list_board(a.limit, a.track, a.min_score)
    if a.json:
        _print_json(rows)
        return 0
    if not rows:
        print("Board is empty - run `legwork run` (or `legwork demo` to look around).")
    for r in rows:
        factors = r.get("ranking_factors") or {}
        factor_text = (f"fit {factors.get('fit', 0)} · pay {factors.get('money', 0)} · loc {factors.get('location', 0)} · "
                       f"speed {factors.get('speed', 0)} · track {factors.get('track_bonus', 0)}")
        print(f"{r['likelihood_label']:>12} {r['job_id']}  {str(r['title'])[:42]:42} {str(r['company'])[:22]:22} "
              f"{str(r['workstyle'] or ''):7}  {r['pay'] or ''}  [{factor_text}]")
    return 0


def cmd_job(a):
    from . import tools
    from .score import ranking_factors
    job = tools.get_job(a.job_id)
    if "error" not in job:
        job["ranking_factors"] = ranking_factors(job)
    _print_json(job)
    return 0


def cmd_cv(a):
    from . import tools
    if a.export_jsonresume:
        from . import cvbuild, jsonresume
        cvbuild.reload_content()
        data = jsonresume.export(cvbuild.C, "allrounder" if a.allrounder else "dream")
        Path(a.export_jsonresume).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"JSON Resume written: {a.export_jsonresume}")
        print("Use any community theme yourself, e.g.: npx resume-cli export cv.html --theme even")
        return 0
    if a.template or a.palette or a.photo or a.no_photo:
        from . import cvbuild, db as dbmod
        job = None
        if a.job_id:
            r = dbmod.init_db().execute("SELECT * FROM jobs WHERE job_id=?", (a.job_id,)).fetchone()
            if not r:
                return _err(f"no job {a.job_id!r}")
            job = dict(r)
        try:
            res = cvbuild.build(job, variant="allrounder" if a.allrounder else None, template=a.template or "classic",
                                palette=a.palette, photo="" if a.no_photo else a.photo)
        except ValueError as ex:
            return _err(str(ex))
        res["using_fictional_example"] = not paths.cv_content_path().exists()
    else:
        res = tools.draft_cv(a.job_id, "allrounder" if a.allrounder else None)
    if "error" in res:
        return _err(res["error"])
    print(f"docx: {res['docx']}\npdf : {res['pdf']}")
    if res.get("template"):
        print(f"template: {res['template']} / {res['palette']}")
    for n in res.get("notes", []):
        print("note:", n)
    if res["using_fictional_example"]:
        print("note: no cv_content.json yet, so this used the fictional example. Run `legwork init --from-cv`.")
    return 0


def cmd_cover(a):
    from . import cover_letter
    if a.template or a.palette:
        from . import cv_render
        try:
            cv_render.resolve(a.template, a.palette)
        except ValueError as ex:
            return _err(str(ex))
    res = cover_letter.generate(a.job_id, tone=a.tone, length=a.length, angle=a.angle or "", provider=a.provider,
                                template=a.template, palette=a.palette, force=a.force, trigger="cli")
    if not res.get("ok"):
        if res.get("needs_confirm"):
            return _err(res["error"] + " - add --force to replace your edited version")
        return _err(res["error"])
    if a.json:
        _print_json({k: res[k] for k in ("letter", "flags", "issues", "method", "provider", "files", "note", "words")})
        return 0
    print(cover_letter.letter_text(res["letter"], ""))
    print()
    how = "your AI" if res["method"] == "ai" else "TEMPLATE - edit before sending"
    print(f"-- {how} ({res['provider']}), {res['words']} words, {len(res['rounds'])} review round(s)")
    if res.get("note"):
        print("note:", res["note"])
    for f in res["flags"]:
        print(f"CHECK: \"{f['sentence']}\" - {f['why']}")
    for i in res["issues"][:6]:
        print(f"review: [{i['type']}] {i['quote']} - {i['fix']}")
    fs = res["files"]
    for k, label in (("docx", "docx "), ("pdf", "pdf  "), ("txt", "text "), ("short", "short")):
        print(f"{label}: {fs[k]}")
    return 0


def cmd_style(a):
    from . import cover_letter
    if a.sact == "add":
        res = cover_letter.add_style_sample(src=a.file, name=a.name)
        if not res.get("ok"):
            return _err(res["error"])
        print(f"Saved writing sample '{res['name']}' ({res['samples']} kept, max 3). Cover letters will match your voice.")
        return 0
    if a.sact == "remove":
        res = cover_letter.remove_style_sample(a.name)
        if not res.get("ok"):
            return _err(res["error"])
        print(f"Removed '{a.name}'.")
        return 0
    rows = cover_letter.list_style_samples()
    if not rows:
        print("No writing samples yet. Add a past cover letter or a paragraph you wrote: legwork style add <file>")
    for r in rows:
        print(f"  {r['name']:30s} {r['chars']:>6} chars")
    return 0


def cmd_templates(a):
    from . import cv_render
    ts = cv_render.list_templates()
    if getattr(a, "mine", False):
        ts = [t for t in ts if t.get("mine")]
        if not ts and not a.json:
            print('No saved designs yet. Make one: legwork cv-design "two columns, navy sidebar" --save "My design"')
            return 0
    if a.json:
        _print_json([{k: v for k, v in t.items() if k != "palette_colours"} for t in ts])
        return 0
    print(f"{len(ts)} templates, {sum(len(t['palettes']) for t in ts)} template/palette combinations\n")
    for t in ts:
        flag = "ATS-safe" if t["ats_safe"] else "visual  "
        print(f"  {t['name']:10s} {flag}  {(t.get('title') + ' - ') if t.get('mine') else ''}{t['description']}")
        print(f"  {'':10s}           palettes: {', '.join(t['palettes'])}")
    print("\nUse: legwork cv [job_id] --template <name> --palette <name> [--photo me.jpg]")
    print('Default: set "cv": {"template": ..., "palette": ...} in preferences.json')
    return 0


def cmd_cv_design(a):
    """Design a CV look with your AI in the terminal; previews go to an HTML file you open in a browser."""
    from . import cv_designs, paths
    try:
        d = cv_designs.design(a.prompt, a.base, draft_id=a.draft, provider=a.provider,
                              progress=lambda s: print(f"  ... {s}"))
        for extra in a.refine or []:
            d = cv_designs.design(extra, draft_id=d["id"], provider=a.provider, progress=lambda s: print(f"  ... {s}"))
    except cv_designs.DesignError as e:
        print("Design rejected: " + "; ".join(e.problems))
        return 1
    now = d["now"]
    prev = paths.tmp_dir() / f"cv-design-{d['id']}.html"
    prev.write_text(cv_designs.preview_draft(d["id"]), encoding="utf-8")
    print()
    print(f"{now['name']} (draft {d['id']}, version {d['current'] + 1}) - {now['summary']}")
    print(f"  {'ATS-safe' if now['ats_safe'] else 'NOT ATS-safe (multi-column layout)'}")
    for c in now["contrast"]:
        print(f"  {'ok ' if c['ok'] else 'LOW'} contrast {c['ratio']}:1  {c['label']}")
    for n in now["notes"]:
        print(f"  removed for safety: {n}")
    print(f"  preview: {prev}")
    if a.save:
        try:
            name = cv_designs.save(d["id"], a.save)
        except cv_designs.DesignError as e:
            print("Not saved: " + "; ".join(e.problems))
            return 1
        print(f"Saved as template '{name}'. Use it: legwork cv <job_id> --template {name} --palette custom")
    else:
        print(f'Refine: legwork cv-design "<change>" --draft {d["id"]}   Save: add --save "<name>" (or use CV Studio)')
    return 0


def cmd_read(a):
    from . import advert_read
    if getattr(a, "status", False):
        cov = advert_read.coverage()
        if a.json:
            print(json.dumps(cov, indent=1))
        else:
            print("Advert reads: " + advert_read.coverage_line(cov))
        return 0
    if getattr(a, "needs_browser", False):
        rows = advert_read.needs_browser_list(limit=a.limit)
        if a.json:
            print(json.dumps(rows, indent=1, ensure_ascii=False))
        else:
            for r in rows:
                print(f"  {r['job_id']}  est. {r.get('likelihood', '—')}%  {str(r['title'])[:50]}  ({r['company']})  {r['url']}")
            print(f"{len(rows)} role(s) need a browser read.")
        return 0
    res = advert_read.run(limit=a.limit, job_id=a.job, provider=a.provider, trigger="cli", min_chars=a.min_chars,
                          log=lambda *_: None)
    if a.json:
        print(json.dumps(res, indent=1, ensure_ascii=False))
        return 0
    print(f"Read {res['read']} advert(s) with {res['provider']} - {res['note']}")
    for j in res["jobs"]:
        print(f"  {j['job_id']}  {j['likelihood']:>3}% likely  {str(j['title'])[:50]}  ({j['method']})")
    if res["needs_browser"]:
        print(f"  {res['needs_browser']} need a browser read (LinkedIn/Indeed/bot checks) - use Apply/your AI, or open them yourself.")
    if not res["read"] and not res["candidates"]:
        print("Nothing to read: every role that could reach the board has already been read.")
    return 0


def cmd_commute(a):
    """Show what the commute check makes of the open roles (or one job with --job)."""
    from . import commute, db, score
    prefs = score.load_prefs()
    jid = getattr(a, "job", None)
    c = db.init_db()
    if jid:
        rows = commute.classify_board(c, prefs, job_id=jid)
        if not rows:
            return _err(f"no job {jid!r}")
    else:
        rows = commute.classify_board(c, prefs)
    if a.json:
        _print_json(rows)
        return 0
    if not commute.enabled(prefs):
        print("Commute check: OFF (location.commute_check = false in preferences.json).")
    counts = commute.counts(rows, prefs)
    if not rows:
        print("No open roles to classify - run `legwork run` first.")
        return 0
    for r in rows:
        v = commute.verdict_key(r.get("verdict"))
        days = r.get("days_text") or "-"
        place = r.get("place") or "-"
        print(f"[{v:>10}] {r['job_id']}  {str(r.get('title'))[:40]:40} {str(r.get('company'))[:20]:20} "
              f"{days:>12}  {place[:22]:22}  {r.get('reason')}")
    order = ("too_far", "occasional", "local", "remote", "reachable", "unknown")
    summary = ", ".join(f"{counts.get(k, 0)} {k}" for k in order if counts.get(k, 0))
    print(f"\n{len(rows)} open role(s): {summary or 'nothing classified'}")
    skipped = counts.get("too_far", 0)
    if skipped:
        print(f"{skipped} role(s) are skipped before the AI read (office days too far). "
              f"Switch off with location.commute_check = false in preferences.json.")
    return 0


def cmd_skip(a):
    from . import fit_feedback
    res = fit_feedback.skip_job(a.job_id, a.reason or "", a.chip or [], trigger="cli")
    if not res.get("ok"):
        return _err(res["error"])
    print(f"Skipped '{res['title']}' (feedback #{res['id']}). The advert reader will calibrate similar roles."
          f"  Undo: legwork feedback remove {res['id']}")
    return 0


def cmd_flag(a):
    from . import tools
    res = tools.flag_job(a.job_id, a.evidence)
    if not res.get("ok"):
        return _err(res.get("error") or "could not flag job")
    print(f"Flagged '{a.job_id}' from the board: {a.evidence}")
    return 0


def cmd_closed(a):
    from . import tools
    res = tools.mark_closed(a.job_id, a.evidence, url=a.url, source=a.source)
    if not res.get("ok"):
        return _err(res["error"])
    print(f"Closed '{res['title']}' at {res['company']}: {res['evidence']}")
    return 0


def cmd_feedback(a):
    from . import fit_feedback
    if a.fact == "remove":
        res = fit_feedback.delete_fit_feedback(a.id)
        if not res.get("ok"):
            return _err(res["error"])
        print(f"Removed feedback #{a.id}" + (" - the job is back on the board." if res["restored"] else "."))
        return 0
    rows = fit_feedback.list_fit_feedback(a.limit)
    if not rows:
        print("No 'not for me' feedback yet. Use the board's 'Not for me' button or `legwork skip <job_id>`.")
    for f in rows:
        why = " / ".join([*f["chips"], f["reason"]] if f["reason"] else f["chips"]) or "no reason"
        print(f"#{f['id']:<4} {f['created_at'][:10]}  {str(f['title'])[:44]:44} {str(f['company'] or '')[:24]:24} {why}")
    return 0


def cmd_review(a):
    from . import tools
    res = tools.record_review(a.job_id, a.likelihood, a.reason, _semi(a.haves), _semi(a.gaps))
    if "error" in res:
        return _err(res["error"])
    print(f"{a.job_id}: {res['likelihood']}% likely"
          + ("" if res["on_board"] else " (off the board)"))
    return 0


def cmd_apply_log(a):
    from . import tools
    res = tools.log_application(a.job_id, a.title, a.company, a.url, a.method, a.cv, a.notes, a.date, a.stage)
    if "error" in res:
        return _err(res["error"])
    print(f"logged application #{res['app_id']} ({res['stage']}): {res['title']} @ {res['company']}")
    return 0


def cmd_fill(a):
    """Ask the running dashboard (which hosts the browser companion bridge) to fill the form. Never submits."""
    import json as _json
    import urllib.error
    import urllib.request
    from . import browser_bridge
    port = int(a.port or os.environ.get("LEGWORK_PORT", "8765"))
    body = {"kind": "job" if a.job else "app", "id": str(a.app_id)}
    if a.tab is not None:
        body["tab_id"] = int(a.tab)
    req = urllib.request.Request(f"http://127.0.0.1:{port}/cli/fill", data=_json.dumps(body).encode("utf-8"),
                                 method="POST", headers={"Content-Type": "application/json",
                                                         "Authorization": "Bearer " + browser_bridge.get_token()})
    try:
        with urllib.request.urlopen(req, timeout=400) as r:
            res = _json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            res = _json.loads(exc.read() or b"{}")
        except ValueError:
            res = {"ok": False, "error": f"HTTP {exc.code}"}
    except (urllib.error.URLError, OSError):
        return _err(f"The Legwork dashboard isn't running on port {port} - start it (`legwork serve`) with the "
                    "browser companion connected, then try again.")
    if a.json:
        _print_json(res)
        return 0 if res.get("ok") else 1
    if not res.get("ok"):
        return _err(res.get("error") or "could not fill the form")
    print(f"filling on {res.get('host') or '?'} (tab {res.get('tab_id')}): {res.get('page_url') or ''}")
    if res.get("no_form"):
        print(res.get("message"))
        return 0
    for f in res.get("filled") or []:
        print(f"  filled  {f['label']}: {f['value']}  ({f['source']})")
    for f in res.get("attached") or []:
        print(f"  upload  {f['label']}: {f['filename']}")
    for f in res.get("attach") or []:
        print(f"  attach yourself  {f['label']}: {f['path']}  ({f['reason']})")
    for f in res.get("left_for_you") or []:
        print(f"  for you {f['label']} - {f['reason']}")
    if res.get("note"):
        print(res["note"])
    print(f"Next page? Click Next in the form, then run: legwork fill {a.app_id}{' --job' if a.job else ''} "
          f"--tab {res.get('tab_id')}")
    print("Review every field and press Submit yourself - Legwork never submits.")
    return 0


def cmd_outcome(a):
    from . import tools
    res = tools.log_outcome(a.app_id, a.stage, a.date, a.source, a.ref, a.note)
    if "error" in res:
        return _err(res["error"])
    print(f"#{res['app_id']} {res['title']} @ {res['company']} -> {res['stage']}")
    if res.get("prep") == "building":
        print(f"  building an interview prep pack in the background - `legwork prep {res['app_id']}` or /prep/{res['app_id']}")
    return 0


def cmd_confirm_applied(a):
    from . import tools
    res = tools.confirm_applied(a.app_id, a.source, a.ref, a.date, a.note)
    if "error" in res:
        return _err(res["error"])
    if res.get("duplicate"):
        print(f"#{res['app_id']} already recorded from that message ({res.get('stage')}) - nothing changed")
        return 0
    print(f"#{res['app_id']} recorded as {res['stage']} from {res.get('source', a.source)} evidence {res.get('ref', a.ref)}")
    return 0


def cmd_detect_applied(a):
    from . import confirmations
    res = confirmations.scan_imap(days=a.days, dry_run=a.dry_run, trigger="cli")
    print(res.get("note", ""))
    if res.get("moved"):
        print("Moved: " + "; ".join(f"#{r['app_id']} {r['title']} @ {r['company']}" for r in res["moved"]))
    return 0 if res.get("status") == "ok" else 1


def cmd_applications(a):
    from . import tools
    rows = tools.list_applications(a.limit)
    if a.json:
        _print_json(rows)
        return 0
    for r in rows:
        print(f"#{r['app_id']:<4} {str(r['applied_at'])[:10]}  {str(r['stage']):<11} {str(r['title'])[:40]:40} {r['company']}")
    return 0


def cmd_dedupe(a):
    from . import dupes, db
    rep = dupes.apply(db.init_db(), dry_run=a.dry_run)
    if a.json:
        _print_json(rep)
    else:
        print(("DRY RUN - nothing changed.\n" if a.dry_run else "") + dupes.describe(rep))
    return 0


def cmd_stats(a):
    from . import tools
    s = tools.get_insights()
    if a.json:
        _print_json(s)
        return 0
    print(f"{s['total']} applications · reply rate {s['response_rate']}% · progressed {s['progress_rate']}%")
    for line in s["insights"]:
        print(f"- {line}")
    return 0


def cmd_insights(a):
    from . import holdback
    res = holdback.insights(days=a.days)
    if a.json:
        _print_json(res)
        return 0
    if res["empty"]:
        print(f"Not enough real advert reads yet - {res['reads']} in the last {res['days']} days "
              f"(need {res['min_reads']}).")
        return 0
    print(f"What's holding you back - based on {res['reads']} reads in the last {res['days']} days:")
    for i, t in enumerate(res["themes"], 1):
        print(f"{i}. {t['label']} - {t['count']} role(s), average likelihood {t['avg']}%, mostly {t['track']}")
        if t["examples"]:
            print("   examples: " + "; ".join(t["examples"]))
        print(f"   [{t['next_step']['type']}] {t['next_step']['text']}")
    return 0


def cmd_track_record(a):
    from . import score, track_record
    prefs = score.load_prefs()
    c = track_record.conn()
    try:
        model = track_record.load_model(c, force=bool(a.recompute), prefs=prefs)
    finally:
        c.close()
    if a.json:
        _print_json(model)
    else:
        print(track_record.report_text(model, prefs=prefs))
    return 0


def cmd_tasks(a):
    from . import db
    c = db.init_db()
    if a.done or a.fail:
        db.set_task(c, a.done or a.fail, "done" if a.done else "failed", a.result or None)
        print("updated")
        return 0
    _print_json([dict(r) for r in db.list_tasks(c, a.status)])
    return 0


def cmd_sweep_log(a):
    from . import automation
    c = automation.conn()
    automation.log_run(c, a.key, a.found, a.new, a.note, a.status, "claude session")
    c.execute("UPDATE agent_tasks SET status='done', updated_at=? WHERE action=? AND status IN ('queued','doing')",
              (automation.now(), "sweep:" + a.key))
    c.commit()
    print(f"logged {a.key}: found {a.found}, new {a.new}")
    return 0


def cmd_alerts(a):
    """`legwork alerts setup` prints pre-filled search links; `legwork alerts filters` writes the XML."""
    from . import alert_setup, score
    prefs = score.load_prefs()
    act = getattr(a, "aact", None) or "setup"
    if act == "imap":
        from . import alerts_cli
        return alerts_cli._imap(a)
    if act == "filters":
        xml = alert_setup.gmail_filters_xml(prefs, getattr(a, "label", None) or alert_setup.DEFAULT_LABEL)
        out = getattr(a, "out", None)
        if out:
            p = Path(out).expanduser()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(xml, encoding="utf-8")
            print(f"Wrote {p}")
            print("Import it in Gmail: Settings > Filters and Blocked Addresses > Import filters.")
        else:
            print(xml, end="")
        return 0
    groups = alert_setup.links_by_site(prefs)
    if not groups:
        print("No main-track titles in your preferences yet - add some on the Profile page, then try again.")
        return 0
    for g in groups:
        s = g["site"]
        print(f"\n{s['name']}  -  {s['url']}")
        print(f"  {s['howto']}")
        if s.get("max_alerts"):
            print(f"  Max {s['max_alerts']} alerts.")
        for l in g["links"]:
            tag = "remote" if l["remote"] else "local "
            print(f"  [{tag}] {l['query']}: {l['url']}")
    print("\nThen run `legwork alerts filters --out gmail-filters.xml` and import it in Gmail "
          "(Settings > Filters and Blocked Addresses > Import filters).")
    return 0


def cmd_dispatch(a):
    from . import dispatch
    if a.action == "status":
        rows = dispatch.status()
        _print_json(rows) if rows else print("nothing queued or with your AI")
        print(f"worker: {dispatch.worker_key() or 'none found'}")
        return 0
    if a.action == "kick":
        res = dispatch.kick(dry_run=a.dry_run, force=True)
        _print_json(res)
        return 0 if res.get("ok") else 1
    if a.action == "finish":
        if a.task_id is None or not a.status:
            return _err("usage: legwork dispatch finish <task_id> ok|warn|failed \"result\" [found] [new]")
        res = dispatch.finish(a.task_id, a.status, a.result or "", a.found, a.new, chain=not a.no_chain)
        if not res.get("ok"):
            return _err(res["error"])
        print(f"task {a.task_id} -> {res['status']}")
        if not a.no_chain:   # give the next hand-off a moment before this process exits
            import time
            time.sleep(2)
        return 0
    return _err("dispatch status|kick|finish")


def cmd_open_ai(a):
    from . import ai_session
    res = ai_session.open_session(a.ai, dry_run=a.dry_run)
    if a.dry_run:
        _print_json(res)
        return 0
    if not res.get("ok"):
        return _err(res.get("error") or res.get("message"))
    print(res.get("message") or "opened")
    if not res.get("launched"):
        print(res.get("manual", ""))
    return 0


def _update_target(metadata, in_venv=None, editable=None):
    """Return the safe package spec for an installed Legwork, or a refusal reason."""
    metadata = metadata if isinstance(metadata, dict) else {}
    if in_venv is None:
        in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    if editable is None:
        editable = _is_editable_install()
    if editable:
        return None, "This is an editable/development checkout; update it with your development workflow."
    if not in_venv:
        return None, "Legwork update only runs inside its virtual environment."
    if metadata.get("kind") in ("editable", "local"):
        return None, "This install came from a local/editable source; update it with your development workflow."
    if metadata.get("kind") != "git":
        return None, "This install has no recorded Git branch to update. Re-run the installer to repair it."
    from . import compat
    repo = compat.canonical_repo(metadata.get("repo"))
    branch = metadata.get("branch")
    if not isinstance(repo, str) or not isinstance(branch, str):
        return None, "The recorded install source is invalid; re-run the installer to repair it."
    parsed = urlsplit(repo)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com" or parsed.query or parsed.fragment:
        return None, "The recorded GitHub repository is invalid; re-run the installer to repair it."
    repo_path = parsed.path.strip("/")
    if len(repo_path.split("/")) != 2 or repo_path.endswith(".git") or "@" in repo_path or "\\" in repo_path:
        return None, "The recorded GitHub repository is invalid; re-run the installer to repair it."
    if (not branch or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-" for ch in branch)
            or ".." in branch or "//" in branch or branch.startswith("/") or branch.endswith("/")):
        return None, "The recorded branch name is invalid; re-run the installer to repair it."
    return f"legwork-app[mcp,import] @ git+{repo}@{branch}", None


def _is_editable_install():
    """Detect PEP 610 editable installs without relying on a particular pip version."""
    import importlib.metadata

    try:
        dist = importlib.metadata.distribution("legwork-app")
        direct_url = dist.read_text("direct_url.json")
        return bool(direct_url and json.loads(direct_url).get("dir_info", {}).get("editable"))
    except (importlib.metadata.PackageNotFoundError, ValueError, OSError):
        return False


def _installed_version():
    """Read package metadata in a fresh interpreter to avoid stale importlib caches."""
    result = subprocess.run(
        [sys.executable, "-c", "from importlib.metadata import version; print(version('legwork-app'))"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else __version__


def cmd_update(a):
    from . import ops

    metadata_path = Path(sys.prefix).parent / "install.json"
    try:
        install_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        install_metadata = {}
    install_metadata.setdefault("kind", "editable" if _is_editable_install() else None)
    target, reason = _update_target(install_metadata)
    if reason:
        print(reason)
        return 1

    old_version = _installed_version()
    command = [sys.executable, "-m", "pip", "install", "--upgrade", target]
    print("Updating Legwork from branch " + install_metadata["branch"] + "...")
    result = subprocess.run(command, check=False)
    if result.returncode:
        return _err("pip install failed; Legwork was not updated successfully.")
    new_version = _installed_version()
    print(f"Legwork updated: {old_version} -> {new_version}")
    print("\nInstall check:")
    return ops.doctor(network=False)


def cmd_doctor(a):
    from . import ops
    print(f"Legwork {__version__}  home: {paths.home()}\n")
    rc = ops.doctor(network=not a.offline)
    if not getattr(a, "offline", False):
        from . import native_messaging
        host = native_messaging.status()
        print("Browser native messaging: " + ("registered" if host["registered"] else "not registered"))
    return rc


def cmd_migrate_home(a):
    from . import compat
    ok, message = compat.migrate_home(dry_run=a.dry_run)
    print(message)
    return 0 if ok else 1


def cmd_schedule(a):
    from . import ops
    return ops.schedule(a.time, a.install, a.remove)


def cmd_mcp(a):
    from . import mcp_server
    mcp_server.main(a.profile)
    return 0


def cmd_chat(a):
    """Ask your AI from the terminal - the same orchestrator as the dashboard panel."""
    from . import chat, chat_store
    if a.clear_history:
        chat_store.clear(chat_store.conn(), everything=True)
        print("Chat history cleared (applied changes and their undo records are kept).")
        return 0
    if not a.question:
        return _err('give a question, e.g. legwork chat "which three jobs should I apply to today?"')
    c = chat_store.conn()
    if a.provider:
        chat_store.viewer_set(c, "provider", a.provider)
    ch = chat.Chat(consent_required=False)   # typing the command is the consent
    p, reason, _ = ch.provider()
    if not p:
        return _err(reason)
    code, res = ch.send(None, a.question, {"name": "cli"})
    if code != 202:
        return _err(res.get("message") or res.get("error"))
    out = sys.stdout

    def write(b):
        ev = json.loads(b)
        e = ev.get("e")
        if e == "delta":
            out.write(ev["text"]); out.flush()
        elif e == "tool" and ev.get("status") != "run":
            print(f"\n  ↳ {ev['name']} · {ev['status']}")
        elif e == "notice":
            print(f"\n  ! {ev['text']}")
        elif e == "proposal":
            pr = ev["proposal"]
            print(f"\n  [proposal {pr['id']}] {pr['title']} - apply it from the dashboard's Ask AI panel")
        elif e == "error":
            print(f"\n  error: {ev['text']} ({ev.get('error_id')}) {ev.get('hint') or ''}")
        elif e == "done":
            print()
    ch.stream(res["turn_id"], 0, write)
    return 0


def cmd_bug_report(a):
    """Draft a redacted bug report you can read, edit and submit on GitHub yourself."""
    from . import bugreport
    text = a.summary or "(describe what went wrong)"
    rep = bugreport.draft(text, expected=a.expected or "", steps=a.steps or [], component=a.component,
                          error_id=a.error_id)
    if a.errors is not None:
        rep["errors"] = rep["errors"][:a.errors]
        rep = bugreport.recheck(rep)
    saved = bugreport.save(rep)
    if a.out:
        Path(a.out).write_text(rep["markdown"], encoding="utf-8")
    print(rep["markdown"])
    if not rep["leak_ok"]:
        print("WARNING: personal text may still be in this report: "
              + ", ".join(sorted({h['text'] for h in rep['leaks']}))[:300] + " - edit it before sharing.")
    url, fits = bugreport.issue_url(rep)
    print(f"\nSaved: {saved['markdown']}")
    print("Nothing has been sent. To file it, open:" + ("" if fits else " (too long for a link - paste the saved file into the form)"))
    print(url)
    if a.open and rep["leak_ok"]:
        import webbrowser
        webbrowser.open(url)
    return 0


def cmd_where(a):
    for k, v in (("home", paths.home()), ("preferences", paths.prefs_path()), ("cv content", paths.cv_content_path()),
                 ("database", paths.db_path()), ("CVs", paths.cv_dir()), ("reports", paths.reports_dir())):
        print(f"{k:<12} {v}{'' if os.path.exists(v) else '  (not created yet)'}")
    return 0


def _semi(v):
    return [x.strip() for x in (v or "").replace(",", ";").split(";") if x.strip()]


# ------------------------------------------------------------------ parser
def build_parser():
    prog = "legwork" if (sys.argv and Path(sys.argv[0]).stem.lower() == "legwork") else "legwork"
    ap = argparse.ArgumentParser(prog=prog, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"Legwork {__version__}")
    sub = ap.add_subparsers(dest="cmd", metavar="<command>")

    def add(name, fn, help_, **kw):
        p = sub.add_parser(name, help=help_, description=help_, **kw)
        p.set_defaults(fn=fn)
        return p

    p = add("init", cmd_init, "Set up your preferences (interactive wizard; every answer also has a flag)")
    p.add_argument("--yes", "-y", action="store_true", help="don't ask - use flags/defaults")
    p.add_argument("--force", action="store_true", help="overwrite existing files (a .bak copy is kept)")
    p.add_argument("--from-cv", metavar="FILE", help="pre-fill cv_content.json from your CV (.pdf/.docx/.txt)")
    p.add_argument("--name"); p.add_argument("--email"); p.add_argument("--monitored-email"); p.add_argument("--phone")
    p.add_argument("--town", help="home town/city for local searches")
    p.add_argument("--nearby", default="", help="comma-separated towns you'd commute to")
    p.add_argument("--radius", type=int, default=25, help="local search radius, miles (default 25)")
    p.add_argument("--no-remote", action="store_true", help="don't search remote roles")
    p.add_argument("--floor", type=int, default=30000, help="lowest acceptable salary (default 30000)")
    p.add_argument("--target", type=int)
    p.add_argument("--main-family", default="analyst", help="analyst|project|operations|engineering|it|customer|custom")
    p.add_argument("--stopgap-family", default="operations", help="same choices as --main-family")
    p.add_argument("--main-titles", help="comma-separated titles (with --main-family custom)")
    p.add_argument("--stopgap-titles", help="comma-separated titles (with --stopgap-family custom)")
    p.add_argument("--skills", help="comma-separated skills you can evidence (default: from your CV or the family)")
    p.add_argument("--exclude", default="", help="comma-separated employers to hide")

    p = add("setup", cmd_setup, "First-run wizard: detect AI tools, read your CV, optional interview, connect MCP")
    p.add_argument("--cv", metavar="FILE", help="your CV (.pdf/.docx/.txt)")
    p.add_argument("--provider", help="AI to read the CV and set as default: claude|codex|gemini|antigravity|ollama|none (default: best found)")
    p.add_argument("--model", help="model name for the chosen AI (e.g. an Ollama model)")
    p.add_argument("--interview", action="store_true", default=None, help="run the optional interview")
    p.add_argument("--no-interview", dest="interview", action="store_false")
    p.add_argument("--answers", metavar="FILE", help="JSON list of interview answers (unattended)")
    p.add_argument("--connect", default="", help="comma-separated tools to connect via MCP (claude,codex,gemini,"
                                                "antigravity,claude-desktop,cursor or all)")
    p.add_argument("--dry-run", action="store_true", help="show what would happen; write nothing")
    p.add_argument("--yes", "-y", action="store_true", help="unattended: use flags/defaults")
    p.add_argument("--force", action="store_true", help="replace existing preferences (backup kept)")
    p.add_argument("--name"); p.add_argument("--town"); p.add_argument("--nearby", default="")
    p.add_argument("--radius", type=int); p.add_argument("--floor", type=int)
    p.add_argument("--no-remote", action="store_true")
    p.add_argument("--main-family"); p.add_argument("--stopgap-family"); p.add_argument("--exclude", default="")
    p.add_argument("--update", action="store_true",
                   help="with --cv: re-read a new CV and merge the changes you pick into your existing profile")
    p.add_argument("--remove-native", action="store_true", help="remove the browser native-messaging host registration")

    p = add("native-host", cmd_native_host, "Run the restricted browser companion native-messaging host")
    from . import extension_status
    add("connect-browser", cmd_connect_browser,
        "Open the dashboard browser pairing page" if extension_status.extension_status()["available"]
        else extension_status.COMING_SOON)

    p = add("profile", cmd_profile, "Show or change your profile (settings, CV facts, history) - same as the Profile page")
    ps = p.add_subparsers(dest="pact", metavar="<action>")
    ps.add_parser("show", help="show your profile (default)")
    q = ps.add_parser("set", help="change one setting, e.g. `legwork profile set floor 32000`")
    q.add_argument("key"); q.add_argument("value"); q.add_argument("--yes", "-y", action="store_true")
    ps.add_parser("history", help="list saved versions")
    q = ps.add_parser("restore", help="put a saved version back (current state is saved first)")
    q.add_argument("ts"); q.add_argument("--yes", "-y", action="store_true")

    p = add("ai", cmd_ai, "Show or configure AI routing for every task")
    p.add_argument("--json", action="store_true", help="print the routing table as JSON")
    p.add_argument("--show", action="store_true", help="show routing table (same as bare `legwork ai`)")
    ais = p.add_subparsers(dest="aiact", metavar="<action>")
    ais.add_parser("show", help="print the routing table")
    q = ais.add_parser("set", help="set the default or one task override")
    q.add_argument("task", help="default or one of the routing task keys")
    q.add_argument("spec", help="provider key, ollama:model, rules/template, or openai-compat JSON")
    q.add_argument("--yes", "-y", action="store_true", help="skip the confirmation prompt")
    q.set_defaults(fn=cmd_ai)
    p.set_defaults(aiact="show", fn=cmd_ai)

    p = add("demo", cmd_demo, "Build a fictional demo in its own home and open the dashboard")
    p.add_argument("--home", help="demo folder (default ~/.legwork-demo)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-serve", action="store_true", help="just build it")
    p.add_argument("--no-browser", action="store_true")

    def harvest_args(p):
        p.add_argument("--hours", type=int, default=48, help="only adverts newer than this (default 48)")
        p.add_argument("--per", type=int, default=20, help="results per site per search (default 20)")
        p.add_argument("--sites", default="indeed,linkedin", help="JobSpy sites (default indeed,linkedin)")

    p = add("harvest", cmd_harvest, "Fetch fresh roles with JobSpy (opt-in) using your saved searches")
    harvest_args(p)
    p.add_argument("--out", help="seed file path (default ~/.legwork/data/seed_jobspy_<date>.json)")

    p = add("run", cmd_run, "The daily job: harvest, score, store, report")
    harvest_args(p)
    p.add_argument("--no-harvest", action="store_true", help="just re-score what is already there")
    p.add_argument("--seed", help="extra jobs JSON to include")
    p.add_argument("--seed-only", help="score only this jobs JSON")
    p.add_argument("--log", action="store_true", help="append output to ~/.legwork/data/run.log (used by schedule)")
    p = add("score", lambda a: cmd_run(a), "Re-score the board without harvesting (same as run --no-harvest)")
    harvest_args(p)
    p.set_defaults(no_harvest=True, seed=None, seed_only=None, log=False)

    p = add("serve", cmd_serve, "Open the dashboard (jobs board, stats, automations)")
    p.add_argument("--port", type=int, default=int(os.environ.get("LEGWORK_PORT", "8765")))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--no-dispatch", action="store_true",
                   help="don't hand queued tasks to your AI (e.g. a second, read-only dashboard; chat is read-only too)")
    p.add_argument("--no-chat", action="store_true", help="hide the Ask AI side panel")
    p.add_argument("--allow-remote-chat", action="store_true",
                   help="allow the chat panel when --host is not 127.0.0.1 (not recommended)")

    p = add("board", cmd_board, "List open roles by likelihood above the existing eligibility bar")
    p.add_argument("--limit", type=int, default=20); p.add_argument("--track", choices=("dream", "stopgap"))
    p.add_argument("--min-score", type=int); p.add_argument("--json", action="store_true")

    p = add("job", cmd_job, "Show one job in full (advert, likelihood, ranking factors and reviews)")
    p.add_argument("job_id")

    p = add("cv", cmd_cv, "Build a CV (DOCX + PDF), tailored to a job if you give its id")
    p.add_argument("job_id", nargs="?"); p.add_argument("--allrounder", action="store_true")
    p.add_argument("--template", help="CV design (see `legwork templates`)")
    p.add_argument("--palette", help="colour palette for the template")
    p.add_argument("--photo", metavar="IMAGE", help="add a headshot (.jpg/.png/.webp); off by default")
    p.add_argument("--no-photo", action="store_true", help="ignore a photo set in preferences")
    p.add_argument("--export-jsonresume", metavar="FILE", help="write your CV as JSON Resume (for community themes)")

    p = add("cover", cmd_cover, "Write a cover letter for a job with your AI (drafted, then checked against your CV)")
    p.add_argument("job_id")
    p.add_argument("--tone", choices=("warm", "direct", "formal"))
    p.add_argument("--length", choices=("short", "standard", "long"))
    p.add_argument("--angle", help='what to lead with, e.g. "the reporting automation" (only if your facts back it)')
    p.add_argument("--provider", help="claude|codex|gemini|antigravity|ollama|template (default: AI routing for cover_letters)")
    p.add_argument("--template", help="match this CV design (see `legwork templates`)")
    p.add_argument("--palette", help="colour palette for the template")
    p.add_argument("--force", action="store_true", help="replace a letter you edited by hand")
    p.add_argument("--json", action="store_true")

    p = add("style", cmd_style, "Writing samples so cover letters sound like you (add <file> | list | remove <name>)")
    ss = p.add_subparsers(dest="sact", metavar="<action>")
    q = ss.add_parser("add", help="add a past letter or paragraph (.txt/.md/.docx/.pdf)")
    q.add_argument("file"); q.add_argument("--name")
    ss.add_parser("list", help="list your samples (default)")
    q = ss.add_parser("remove", help="remove a sample"); q.add_argument("name")
    p.set_defaults(sact="list")

    p = add("templates", cmd_templates, "List CV designs and colour palettes")
    p.add_argument("--json", action="store_true")
    p.add_argument("--mine", action="store_true", help="only the designs you saved in CV Studio")

    p = add("cv-design", cmd_cv_design, "Design a CV look by describing it to your AI (content always stays your facts)")
    p.add_argument("prompt", help='e.g. "two columns, navy sidebar with skills, serif headings, no photo"')
    p.add_argument("--from", dest="base", default="classic", help="template to start from (default classic)")
    p.add_argument("--draft", help="refine an earlier draft id instead of starting a new one")
    p.add_argument("--refine", action="append", help="follow-up change (repeatable)")
    p.add_argument("--save", metavar="NAME", help="save the result as a template with this name")
    p.add_argument("--provider", help="claude|codex|gemini|antigravity|ollama (default: your AI)")

    p = add("read", cmd_read, "Read full adverts with your AI and rescore (runs automatically after every run)")
    p.add_argument("--limit", type=int, help="read at most N adverts this time")
    p.add_argument("--job", metavar="JOB_ID", help="read just this job (even if already read)")
    p.add_argument("--provider", help="claude|codex|gemini|antigravity|ollama|rules (default: AI routing for reads)")
    p.add_argument("--min-chars", type=int, help="treat a harvested description at least this long as the full advert")
    p.add_argument("--needs-browser", action="store_true",
                   help="list roles whose adverts block plain fetches (for a browser read by your AI)")
    p.add_argument("--status", action="store_true",
                   help="show read coverage: unread / need the browser / read today / failed")
    p.add_argument("--json", action="store_true")

    p = add("commute", cmd_commute, "Check office days against your commute (what the board skips and why)")
    p.add_argument("--job", metavar="JOB_ID", help="classify just this job")
    p.add_argument("--json", action="store_true")

    p = add("skip", cmd_skip, "'Not for me': take a role off the board and say why (teaches the advert reader)")
    p.add_argument("job_id"); p.add_argument("--reason", help="one line, e.g. 'people-manager role'")
    p.add_argument("--chip", action="append", help="wrong level | people-manager role | wrong sector | too far | "
                                                  "pay too low | not my skills (repeatable)")

    p = add("flag", cmd_flag, "Hide a suspicious advert from Discover and the apply queue")
    p.add_argument("job_id"); p.add_argument("--evidence", required=True, help="short quote or URL that justifies the flag")

    p = add("closed", cmd_closed, "Record a filled, expired or closed advert with evidence")
    p.add_argument("job_id"); p.add_argument("--evidence", required=True, help="short exact quote from the page")
    p.add_argument("--url", help="page that showed the closure")
    p.add_argument("--source", choices=("browser", "fetch", "person"), default="browser")

    p = add("feedback", cmd_feedback, "List or remove your 'not for me' feedback (removing puts the job back)")
    fs = p.add_subparsers(dest="fact", metavar="<action>")
    q = fs.add_parser("list", help="show your feedback (default)"); q.add_argument("--limit", type=int, default=50)
    q = fs.add_parser("remove", help="forget one entry and restore its job"); q.add_argument("id", type=int)
    p.set_defaults(fact="list", limit=50)

    p = add("review", cmd_review, "Record your read of a full advert: likelihood 0-100 + reason")
    p.add_argument("job_id"); p.add_argument("likelihood", type=int); p.add_argument("reason")
    p.add_argument("--haves", help="what you have, ';'-separated"); p.add_argument("--gaps", help="what you lack")

    p = add("fill", cmd_fill, "Fill an application form in your browser via the companion (stops before Submit)")
    p.add_argument("app_id", help="application id (from `legwork applications`); with --job, a board job id")
    p.add_argument("--job", action="store_true", help="the id is a board job id (a Ready to apply role)")
    p.add_argument("--tab", type=int, help="fill the current page of a tab Legwork opened (after you click Next)")
    p.add_argument("--port", type=int, help="dashboard port (default $LEGWORK_PORT or 8765)")
    p.add_argument("--json", action="store_true", help="print the raw result")
    p = add("apply-log", cmd_apply_log, "Record an application YOU submitted")
    p.add_argument("job_id", nargs="?", help="board job id (or use --title/--company)")
    p.add_argument("--title"); p.add_argument("--company"); p.add_argument("--url")
    p.add_argument("--method", default="", help='e.g. "company site", "Indeed Easy Apply"')
    p.add_argument("--cv", default="", help="which CV you sent"); p.add_argument("--notes", default="")
    p.add_argument("--date", help="YYYY-MM-DD if not today")
    p.add_argument("--stage", default="applied", choices=("applied", "prepared"),
                   help="prepared = filled in, waiting for you to press Submit")

    p = add("outcome", cmd_outcome, "Log a reply: ack|screening|assessment|interview|offer|rejected|closed|withdrawn")
    p.add_argument("app_id", type=int); p.add_argument("stage")
    p.add_argument("--date"); p.add_argument("--source", default="", help='where it came from, e.g. "gmail"')
    p.add_argument("--ref", default="", help="message id or other evidence"); p.add_argument("--note", default="")

    p = add("confirm-applied", cmd_confirm_applied, "Record evidence that a prepared application was submitted")
    p.add_argument("app_id", type=int); p.add_argument("--source", required=True, choices=("gmail", "imap"))
    p.add_argument("--ref", required=True, help="confirmation email message ID")
    p.add_argument("--date", help="email date (YYYY-MM-DD)"); p.add_argument("--note", default="")

    p = add("detect-applied", cmd_detect_applied, "Detect application confirmations from your inbox over IMAP")
    p.add_argument("--days", type=int, default=14); p.add_argument("--dry-run", action="store_true")

    p = add("applications", cmd_applications, "List your applications and their stage")
    p.add_argument("--limit", type=int, default=50); p.add_argument("--json", action="store_true")

    p = add("dedupe", cmd_dedupe, "Fold the same role listed by several sources into one row (nothing is deleted)")
    p.add_argument("--dry-run", action="store_true", help="print the groups and counts, change nothing")
    p.add_argument("--json", action="store_true")

    p = add("stats", cmd_stats, "What is converting (from logged outcomes)")
    p.add_argument("--json", action="store_true")

    p = add("insights", cmd_insights, "What's holding you back: the top gaps across every advert read")
    p.add_argument("--days", type=int, default=30, help="look back this many days (default 30)")
    p.add_argument("--json", action="store_true")

    p = add("track-record", cmd_track_record, "Calibrated interview likelihood from your own outcomes")
    p.add_argument("--json", action="store_true")
    p.add_argument("--recompute", action="store_true", help="rebuild the cached model now")

    p = add("tasks", cmd_tasks, "Dashboard button queue (for your AI assistant to drain)")
    p.add_argument("--status", default="queued"); p.add_argument("--done", type=int, metavar="TASK_ID")
    p.add_argument("--fail", type=int, metavar="TASK_ID"); p.add_argument("--result", default="")

    p = add("sweep-log", cmd_sweep_log, "Record a manual/assistant sweep on the Automations page")
    p.add_argument("key", help="gmail|reed|indeed|linkedin|alerts|jobspy"); p.add_argument("found", type=int)
    p.add_argument("new", type=int); p.add_argument("note", nargs="?", default="")
    p.add_argument("--status", default="ok", choices=("ok", "warn", "failed"))

    p = add("alerts", cmd_alerts, "Set up free job-board email alerts and the Gmail filters file")
    asub = p.add_subparsers(dest="aact", metavar="<action>")
    asub.add_parser("setup", help="print pre-filled alert search links, grouped by site (default)")
    q = asub.add_parser("filters", help="write a Gmail filters export to import in Gmail")
    q.add_argument("--out", metavar="FILE", help="where to write the XML (default: print it)")
    q.add_argument("--label", help="Gmail label to file alerts under (default Legwork/Alerts)")
    q = asub.add_parser("imap", help="read the alert folder over IMAP now and import the roles it links to")
    q.add_argument("--dry-run", action="store_true", help="show what would be imported; write nothing")
    q = asub.add_parser("relink", help="repair Indeed alert search URLs from the configured alert folder")
    q.add_argument("--dry-run", action="store_true", default=True, help="preview repaired links (default)")
    q.add_argument("--write", dest="dry_run", action="store_false", help="write the repaired URLs to the local database")
    p.set_defaults(aact="setup", out=None, label=None, dry_run=False)

    p = add("dispatch", cmd_dispatch, "Hand queued dashboard tasks to your AI (status | kick [--dry-run] | finish)")
    p.add_argument("action", choices=("status", "kick", "finish"))
    p.add_argument("task_id", nargs="?", type=int); p.add_argument("status", nargs="?")
    p.add_argument("result", nargs="?", default=""); p.add_argument("found", nargs="?", type=int)
    p.add_argument("new", nargs="?", type=int)
    p.add_argument("--dry-run", action="store_true", help="kick: show the command, start nothing")
    p.add_argument("--no-chain", action="store_true", help="finish: don't start the next task")

    p = add("open-ai", cmd_open_ai, "Open a session with your AI (e.g. Claude) in your Legwork folder - "
                                     "also the one-time 'trust this folder' step")
    p.add_argument("--ai", help="claude|codex|gemini|antigravity (default: your hand-off AI)")
    p.add_argument("--dry-run", action="store_true", help="show what would open; open nothing")

    p = add("doctor", cmd_doctor, "Check your install, profile, database and connectivity")
    p.add_argument("--offline", action="store_true", help="skip the network check")

    p = add("migrate-home", cmd_migrate_home, "Copy and verify your previous default home, then keep it as a backup")
    p.add_argument("--dry-run", action="store_true", help="show what would be copied without changing anything")

    add("update", cmd_update, "Update this installed Legwork branch and show the old and new versions")

    p = add("schedule", cmd_schedule, "Show (or --install) a daily automatic run")
    p.add_argument("--time", default="07:30", help="HH:MM (default 07:30)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--install", action="store_true"); g.add_argument("--remove", action="store_true")

    p = add("mcp", cmd_mcp, "Run the MCP server so an AI assistant (Claude etc.) can use Legwork")
    p.add_argument("--profile", default="full", choices=("full", "chat"),
                   help="chat = the restricted read/propose set used by the dashboard's Ask AI panel")

    p = add("chat", cmd_chat, "Ask your AI about your search (it can only suggest changes)")
    p.add_argument("question", nargs="?")
    p.add_argument("--provider", choices=("claude", "codex", "gemini", "antigravity", "ollama"))
    p.add_argument("--clear-history", action="store_true", help="delete chat history")

    p = add("bug-report", cmd_bug_report, "Draft a redacted bug report to review and submit on GitHub yourself")
    p.add_argument("summary", nargs="?", help="what went wrong, in a sentence")
    p.add_argument("--expected", default=""); p.add_argument("--steps", nargs="*")
    p.add_argument("--component", default="dashboard",
                   choices=("dashboard", "chat", "dispatch", "harvest", "scoring", "cv", "mcp", "automations", "setup"))
    p.add_argument("--error-id", help="an E-xxxxxx id from the error log")
    p.add_argument("--errors", type=int, metavar="N", help="include at most N recent errors")
    p.add_argument("--out", metavar="FILE.md", help="also write the report here")
    p.add_argument("--open", action="store_true", help="open the prefilled GitHub form in your browser")
    add("where", cmd_where, "Show where your files live")
    from . import portals_cli
    portals_cli.add_parser(add)   # `alerts imap` is registered with `alerts setup|filters` above
    from . import prep_cli
    prep_cli.add_parser(add)
    return ap


def main(argv=None) -> int:
    try:
        from . import ai_routing
        ai_routing.hydrate_user_env()
    except Exception:
        pass
    if hasattr(sys.stdout, "reconfigure"):
        try:  # £ signs and arrows on Windows consoles
            sys.stdout.reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            pass
    ap = build_parser()
    a = ap.parse_args(argv)
    if not getattr(a, "fn", None):
        ap.print_help()
        if not paths.prefs_path().exists():
            print("\nFirst time here? Open the dashboard to finish the browser setup wizard, or run `legwork demo` to explore fictional data.")
        return 0
    if a.fn is not cmd_mcp:   # the MCP server installs its own hooks
        from . import errlog
        errlog.install(rotate=a.fn is cmd_serve)
    try:
        return a.fn(a) or 0
    except KeyboardInterrupt:
        return 130
    except ImportError as e:
        return _err(f"{e}. Try: pip install --upgrade legwork-app")


if __name__ == "__main__":
    raise SystemExit(main())
