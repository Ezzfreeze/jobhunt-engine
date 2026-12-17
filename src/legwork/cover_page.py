"""Cover letter preview page (/cover/<job_id>) and its actions, kept out of app.py.

GET  /cover/<id>          preview: the letter in the CV's look, unverified sentences highlighted,
                          Regenerate (tone/length/angle), Edit inline, downloads, copy buttons
GET  /cover/<id>/status   {state: none|writing|done|failed, ...}  (polled while writing)
GET  /cover/<id>/docx|pdf|txt|short   the files
POST /action {action: cover_letter, job_id, tone, length, angle, force}   write in the background
POST /action {action: cover_save, job_id, text, confirmed: [...]}        keep the person's edits
"""
from __future__ import annotations

import json
import os
import re
import threading

from . import db as dbmod
from . import cover_letter as cl
from . import paths
from .ui import e

DOCX_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_running: set = set()


def _job(job_id):
    r = dbmod.init_db().execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    return dict(r) if r else None


def task_status(job_id) -> dict | None:
    r = dbmod.init_db().execute("SELECT status, created_at FROM agent_tasks WHERE job_id=? AND action='cover_letter' "
                                "ORDER BY task_id DESC LIMIT 1", (job_id,)).fetchone()
    return dict(r) if r else None


def status(job_id) -> dict:
    job = _job(job_id)
    if not job:
        return {"state": "none", "error": "no such job"}
    task = task_status(job_id)
    st = cl.state(job, task.get("status") if task else None)
    if st.get("state") == "writing" and task:
        st["created_at"] = task.get("created_at")
    if st["state"] == "failed":
        r = dbmod.init_db().execute("SELECT result FROM agent_tasks WHERE job_id=? AND action='cover_letter' "
                                    "ORDER BY task_id DESC LIMIT 1", (job_id,)).fetchone()
        st["error"] = (r["result"] if r else "") or "the letter could not be written"
    return st


# ------------------------------------------------------------------ actions
def _write(task_id, job_id, kw):
    conn = dbmod.init_db()
    try:
        dbmod.set_task(conn, task_id, "doing")
        res = cl.generate(job_id, trigger="dashboard", log=lambda *_: None, **kw)
        if not res.get("ok"):
            raise ValueError(res.get("error") or "failed")
        dbmod.set_task(conn, task_id, "done", f"{res['method']} via {res['provider']}, {len(res['flags'])} to check")
    except Exception as ex:
        dbmod.set_task(conn, task_id, "failed", f"cover letter failed: {ex}"[:200])
        try:
            from . import automation
            automation.log_run(automation.conn(), "cover_letter", None, None, f"failed for {job_id}: {ex}"[:160],
                               "failed", "dashboard")
        except Exception:
            pass
    finally:
        _running.discard(job_id)


def start(job_id, tone=None, length=None, angle="", force=False, sync=False) -> tuple[int, dict]:
    job = _job(job_id)
    if not job:
        return 404, {"ok": False, "error": "no such job"}
    rec = cl.load_record(job)
    if rec and rec.get("user_edited") and not force:
        return 409, {"ok": False, "needs_confirm": True,
                     "error": "You've edited this letter. Regenerating replaces your edits - confirm to go ahead."}
    if job_id in _running:
        return 200, {"ok": True, "state": "writing"}
    conn = dbmod.init_db()
    from . import ui_actions
    if ui_actions.task_in_flight(conn, job_id, "cover_letter", ui_actions.COVER_TIMEOUT_SECONDS):
        return 200, {"ok": True, "state": "writing"}
    tid = dbmod.enqueue_task(conn, job_id, "cover_letter")
    kw = {"tone": tone if tone in cl.TONES else None, "length": length if length in cl.LENGTHS else None,
          "angle": str(angle or "")[:300], "force": bool(force)}
    _running.add(job_id)
    if sync:
        _write(tid, job_id, kw)
    else:
        threading.Thread(target=_write, args=(tid, job_id, kw), daemon=True).start()
    return 200, {"ok": True, "task_id": tid, "state": "writing"}


def handle_action(data: dict) -> tuple[int, dict]:
    action = data.get("action")
    jid = str(data.get("job_id") or "")
    if action == "cover_letter":
        return start(jid, data.get("tone"), data.get("length"), data.get("angle") or "", bool(data.get("force")))
    if action == "cover_save":
        conf = data.get("confirmed") if isinstance(data.get("confirmed"), list) else []
        res = cl.save_edit(jid, str(data.get("text") or ""), [str(x)[:600] for x in conf][:20])
        return (200 if res.get("ok") else 400), {k: v for k, v in res.items() if k in ("ok", "error", "flags", "words")}
    if action == "cover_confirm":
        conf = data.get("sentences") if isinstance(data.get("sentences"), list) else []
        res = cl.confirm_sentences(jid, [str(x)[:600] for x in conf][:20])
        return (200 if res.get("ok") else 400), {k: v for k, v in res.items() if k in ("ok", "error", "flags")}
    return 400, {"ok": False, "error": "bad action"}


# ------------------------------------------------------------------ GET
def handle_get(handler) -> None:
    path = handler.path.split("?")[0]
    parts = [p for p in path.split("/") if p]          # ["cover", id, (kind)]
    if len(parts) < 2:
        from . import ui
        body = '<section class="panel" style="padding:24px"><h1>We couldn’t find that letter</h1><p>The link may be old or mistyped.</p><a class="btn primary" href="/#discover">Back to Discover</a></section>'
        return handler._send(404, ui.shell(None, "Not found", body, chat=None, http_status=404))
    jid, kind = parts[1], (parts[2] if len(parts) > 2 else "")
    if kind == "status":
        return handler._send(200, json.dumps(status(jid)), "application/json")
    job = _job(jid)
    if not job:
        from . import ui
        body = '<section class="panel" style="padding:24px"><h1>We couldn’t find that letter</h1><p>The link may be old or mistyped.</p><a class="btn primary" href="/#discover">Back to Discover</a></section>'
        return handler._send(404, ui.shell(None, "Not found", body, chat=None, http_status=404))
    if kind in ("docx", "pdf", "txt", "short"):
        f = cl.files_for(job)[kind]
        root = os.path.abspath(str(paths.cv_dir()))
        if not os.path.exists(f) or not os.path.abspath(f).startswith(root):
            return handler._send(404, "not written yet", "text/plain")
        ct = {"docx": DOCX_CT, "pdf": "application/pdf"}.get(kind, "text/plain; charset=utf-8")
        with open(f, "rb") as fh:
            return handler._send(200, fh.read(), ct, {"Content-Disposition": f'inline; filename="{os.path.basename(f)}"'})
    from . import ui
    body, script = page(job)
    from .app import shell_ctx
    handler._send(200, ui.shell("jobs", "Cover letter", body, crumbs=["Jobs", "Cover letter"],
                                **shell_ctx(dbmod.init_db()), script=script))


CSS = """
.cl-wrap{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:20px;align-items:start}
@media (max-width:980px){.cl-wrap{grid-template-columns:1fr}}
.cl-head h1{font:400 clamp(32px,4vw,44px)/1.15 Georgia,serif;letter-spacing:-.04em;margin:0}
.cl-head{margin:0 0 24px}.cl-head p{font:400 15px/1.5 var(--sans);overflow-wrap:anywhere}
.cl-wrap>*{min-width:0;overflow-wrap:anywhere}
.cl-paper{background:#fff;color:#1a1d23;color-scheme:light;border-radius:16px;padding:clamp(20px,4vw,50px);box-shadow:0 5px 20px #1837280a;max-width:800px;border:1px solid var(--gray-300);margin:auto}
html[data-theme=dark] .cl-paper{background:#f6f4ec;box-shadow:0 6px 22px #0002}
.cl-paper .cl-name{font:700 20px/1.2 var(--sans);color:#1a1d23}
.cl-paper .cl-contact{font-size:12px;color:#4a5260;margin-top:4px;padding-bottom:10px;border-bottom:1px solid var(--cl-accent,#2f6f4f)}
.cl-paper .letter{font-size:14px;line-height:1.6;margin-top:14px}.cl-paper .letter p{margin:0 0 11px}
.cl-paper .letter .re{color:var(--cl-accent,#2f6f4f);font-weight:700}.cl-paper .letter .signname{font-weight:700;margin-top:28px}
.cl-paper mark.flag{background:#fff2a8;color:inherit;border-bottom:2px solid #d4a000;padding:0 1px}
.cl-side .panel{margin-bottom:16px;border-radius:16px}.cl-side h3{font:400 21px/1.25 Georgia,serif;letter-spacing:-.03em;margin:0 0 12px}
.cl-side .cl-row .btn{min-height:34px}.cl-wrap .cl-writing{background:color-mix(in srgb,var(--green-700) 6%,var(--bg-200));border-radius:16px;font:400 14px/1.6 var(--sans)}
.cl-wrap .cl-side :is(input,select),.cl-wrap .cl-edit textarea{border-radius:10px;background:var(--bg-100);min-width:0;padding:9px 10px;box-sizing:border-box}
.cl-wrap .cl-note,.cl-wrap .cl-side label{color:var(--gray-900);line-height:1.55}
@media(max-width:980px){.cl-wrap{grid-template-columns:minmax(0,1fr)}.cl-side{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(275px,100%),1fr));gap:14px;align-items:start}.cl-side .panel{margin:0}}
.cl-side label{display:block;font-size:12px;color:var(--gray-700);margin:8px 0 4px}
.cl-side select,.cl-side input,.cl-edit textarea{width:100%;background:var(--gray-100);border:1px solid var(--gray-300);border-radius:6px;color:var(--gray-1000);font:13px var(--sans);padding:6px 8px}
.cl-edit textarea{min-height:420px;line-height:1.55;font-size:14px;resize:vertical}
.cl-row{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.cl-flags li{font-size:12.5px;margin:6px 0;color:var(--gray-900)}.cl-flags li b{color:var(--amber-700);font-weight:600}
.cl-note{font-size:12px;color:var(--gray-700);margin:6px 0 0}
.cl-badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:999px;border:1px solid var(--gray-300);color:var(--gray-900);margin-left:6px}
.cl-badge.warn{border-color:var(--amber-700);color:var(--amber-700)}
.cl-writing{display:flex;align-items:center;gap:10px;padding:28px;border:1px dashed var(--gray-300);border-radius:8px;color:var(--gray-900)}
.cl-dot{width:8px;height:8px;border-radius:50%;background:var(--blue-700);animation:clp 1.2s ease-in-out infinite}
@keyframes clp{0%,100%{opacity:.25}50%{opacity:1}}
"""


def page(job: dict) -> tuple[str, str]:
    jid = job["job_id"]
    rec = cl.load_record(job)
    st = status(jid)
    title = f'{e(job.get("title") or "Role")} <span class="dimmer">at {e(job.get("company") or "")}</span>'
    head = (f'<div class="cl-head"><h1>Cover letter</h1>'
            f'<p class="dimmer" style="margin:4px 0 0">{title}</p></div>')
    controls = _controls(rec)
    if st["state"] == "writing":
        main = ('<div class="cl-writing" id="clwriting"><span class="cl-dot"></span>Writing your letter&hellip; '
                '(your AI drafts it, then a second pass checks every claim against your CV and the advert)</div>')
    elif not rec:
        err = f'<p class="cl-note" style="color:var(--red-700)">{e(st.get("error"))}</p>' if st.get("error") else ""
        main = ('<div class="cl-writing"><span>No letter yet. Pick a tone and length, then <b>Write letter</b>.</span></div>' + err)
    else:
        main = _paper(job, rec) + _edit_box(rec)
    side = controls + (_flags_panel(rec) + _downloads(jid, rec) + _issues(rec) if rec else "")
    body = f'<style>{CSS}</style>{head}<div class="cl-wrap"><div>{main}</div><aside class="cl-side">{side}</aside></div>'
    return body, _script(jid, st["state"], rec)


def _paper(job, rec) -> str:
    m = cl._model(job, rec)
    accent = (rec.get("style") or {}).get("accent") or "#2f6f4f"
    return (f'<div class="cl-paper" id="clpaper" style="--cl-accent:{e(accent)}"><div class="cl-name">{e(m["name"])}</div>'
            f'<div class="cl-contact">{e(m["contact"])}</div>{cl.letter_body_html(m)}</div>')


def _edit_box(rec) -> str:
    return (f'<div class="cl-edit" id="cledit" hidden><textarea id="cltext" aria-label="Edit your letter">'
            f'{e(cl.letter_text(rec["letter"]))}</textarea><div class="cl-row">'
            f'<button class="btn sm primary" id="clsave">Save my edits</button><button class="btn sm" id="clcancel">Cancel</button>'
            f'</div><p class="cl-note">Separate paragraphs with a blank line. Your edits are kept: regenerating asks first.</p></div>')


def _controls(rec) -> str:
    tone = (rec or {}).get("tone") or cl.cfg()["tone"]
    length = (rec or {}).get("length") or cl.cfg()["length"]
    opt = lambda vals, cur: "".join(f'<option value="{v}"{" selected" if v == cur else ""}>{v.capitalize()}</option>' for v in vals)
    badge = ""
    if rec:
        how = "your AI" if rec.get("method") == "ai" else "template - edit before sending"
        badge = f'<span class="cl-badge{" warn" if rec.get("method") != "ai" else ""}">{e(how)}</span>'
        if rec.get("user_edited"):
            badge += '<span class="cl-badge">edited by you</span>'
    return (f'<div class="panel" style="padding:14px"><h3>{"Rewrite" if rec else "Write"}{badge}</h3>'
            f'<label for="cltone">Tone</label><select id="cltone">{opt(cl.TONES, tone)}</select>'
            f'<label for="cllen">Length</label><select id="cllen">{opt(cl.LENGTHS, length)}</select>'
            f'<label for="clangle">Angle (optional)</label><input id="clangle" maxlength="300" '
            f'placeholder="e.g. lead with the reporting automation" value="{e((rec or {}).get("angle") or "")}">'
            f'<div class="cl-row"><button class="btn sm primary" id="clgo">{"Regenerate" if rec else "Write letter"}</button>'
            + ('<button class="btn sm" id="cleditbtn">Edit</button>' if rec else "")
            + '</div></div>')


def _flags_panel(rec) -> str:
    fl = rec.get("flags") or []
    if not fl:
        return ('<div class="panel" style="padding:14px"><h3>Checked</h3><p class="cl-note">Every sentence was traced to '
                'your CV facts or the advert.</p></div>')
    items = "".join(f'<li><b>Check:</b> &ldquo;{e(f["sentence"][:160])}&rdquo; <span class="dimmer">&mdash; {e(f["why"])}</span>'
                    f'<div class="cl-row" style="margin-top:4px"><button class="btn xs clconfirm" data-s="{e(f["sentence"])}">'
                    f'It&rsquo;s true</button></div></li>' for f in fl)
    return (f'<div class="panel" style="padding:14px"><h3>{len(fl)} sentence{"s" if len(fl) != 1 else ""} to check</h3>'
            f'<p class="cl-note">Highlighted in the letter. Edit them, or confirm they are true. In the downloads they are '
            f'highlighted (and marked [CHECK] in the text copy) until you do.</p><ul class="cl-flags">{items}</ul></div>')


def _downloads(jid, rec) -> str:
    return (f'<div class="panel" style="padding:14px"><h3>Use it</h3><div class="cl-row">'
            f'<a class="btn sm" href="/cover/{e(jid)}/pdf" target="_blank" rel="noopener">PDF</a>'
            f'<a class="btn sm" href="/cover/{e(jid)}/docx">Word</a>'
            f'<button class="btn sm" id="clcopy">Copy text</button><button class="btn sm" id="clcopyshort">Copy short version</button>'
            f'</div><p class="cl-note">The short version (~150 words) suits LinkedIn Easy Apply and email bodies. '
            f'Nothing is sent anywhere &mdash; you paste or attach it yourself.</p>'
            f'<textarea id="clshort" hidden>{e((rec.get("letter") or {}).get("short_version") or "")}</textarea></div>')


def _issues(rec) -> str:
    rounds = rec.get("rounds") or []
    left = rec.get("issues") or []
    if not rounds and not left:
        return ""
    lines = "".join(f'<li>Round {r["round"]}: reviewer raised {len(r.get("reviewer_issues") or [])}, '
                    f'built-in checks {len(r.get("check_issues") or [])}</li>' for r in rounds)
    lines += "".join(f'<li><b>{e(i.get("type"))}:</b> {e(str(i.get("quote"))[:80])} &mdash; {e(i.get("fix"))}</li>' for i in left[:8])
    return (f'<details class="panel" style="padding:14px"><summary style="cursor:pointer;font:600 13px var(--sans)">'
            f'Review notes</summary><ul class="cl-flags">{lines}</ul></details>')


def _script(jid, state, rec) -> str:
    j = json.dumps(jid)
    script = """(function(){const JID=%s;
function post(body,button=null){return actionRequest('/action',Object.assign({job_id:JID},body),{'Content-Type':'application/json'},button)}
function poll(){fetch('/cover/'+encodeURIComponent(JID)+'/status',{cache:'no-store'}).then(r=>r.json()).then(s=>{if(s.state==='writing'){setTimeout(poll,2500)}else{location.reload()}}).catch(()=>setTimeout(poll,4000))}
if(%s===\"writing\")setTimeout(poll,2500);
const go=document.getElementById('clgo');if(go&&%s===\"writing\"){go.disabled=true;go.textContent='Writing…'}
if(go)go.addEventListener('click',async()=>{const body={action:'cover_letter',tone:document.getElementById('cltone').value,length:document.getElementById('cllen').value,angle:document.getElementById('clangle').value};
 go.disabled=true;let r=await post(body,go);
 if(r.needs_confirm){if(!confirm(r.error)){go.disabled=false;return}body.force=true;r=await post(body,go)}
 if(!r.ok){toast(r.error||'Could not start');go.disabled=false;return}toast('Writing your letter - your AI drafts, then checks it');setTimeout(()=>location.reload(),400)});
const eb=document.getElementById('cleditbtn'),box=document.getElementById('cledit'),pap=document.getElementById('clpaper');
if(eb&&box)eb.addEventListener('click',()=>{box.hidden=false;if(pap)pap.hidden=true;document.getElementById('cltext').focus()});
const cc=document.getElementById('clcancel');if(cc)cc.addEventListener('click',()=>{box.hidden=true;if(pap)pap.hidden=false});
const sv=document.getElementById('clsave');if(sv)sv.addEventListener('click',async()=>{sv.disabled=true;const r=await post({action:'cover_save',text:document.getElementById('cltext').value},sv);
 if(!r.ok){toast(r.error||'Could not save');sv.disabled=false;return}toast('Saved - your edits are kept');setTimeout(()=>location.reload(),300)});
document.querySelectorAll('.clconfirm').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;const r=await post({action:'cover_confirm',sentences:[b.dataset.s]},b);
 if(!r.ok){toast(r.error||'Could not save');b.disabled=false;return}location.reload()}));
function copy(t,m){navigator.clipboard.writeText(t).then(()=>toast(m)).catch(()=>toast('Copy failed - select and copy by hand'))}
const ct=document.getElementById('clcopy');if(ct)ct.addEventListener('click',()=>{const t=document.getElementById('cltext');copy(t?t.value:'','Letter copied')});
const cs=document.getElementById('clcopyshort');if(cs)cs.addEventListener('click',()=>copy(document.getElementById('clshort').value,'Short version copied'));
})();""" % (j, json.dumps(state), json.dumps(state))
    return script
