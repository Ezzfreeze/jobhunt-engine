"""Interview prep pages: /prep/<app_id>, /prep/job/<job_id> and /stories (the story bank).

All writes go to POST /prep/action - same-origin AND the X-JobHunt header (like /profile/action),
so a cross-site form can't trigger them. Builds run in the background; the page polls
/prep/status/<key> and reloads when the pack is ready.
"""
from __future__ import annotations

import html as _html
import json
import re
import threading

from . import interview_prep as ip
from . import stories, ui
from .ui import e

CSS = r"""
.pp-g{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:16px;align-items:start}
.pp-sec{border-top:1px solid var(--gray-300)}
.pp-sec>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:10px;padding:12px 16px}
.pp-sec>summary::-webkit-details-marker{display:none}
.pp-sec>summary h3{font-size:14px;font-weight:600;margin:0;flex:1}
.pp-sec>summary .chev{transition:transform .15s;color:var(--gray-900)}
.pp-sec[open]>summary .chev{transform:rotate(90deg)}
.pp-body{padding:0 16px 14px;font-size:13px;line-height:20px;color:var(--gray-1000)}
.pp-body p{margin:0 0 8px}.pp-body ul{margin:0 0 8px;padding-left:18px}.pp-body li{margin:2px 0}
.pp-body .unv{background:color-mix(in srgb,var(--amber-700) 16%,transparent);border-radius:4px;padding:0 3px}
.pp-ta{width:100%;min-height:160px;font:400 12px/18px var(--mono);background:var(--bg-100,#0a0a0a);color:var(--gray-1000);
 border:1px solid var(--gray-400);border-radius:6px;padding:8px;box-sizing:border-box}
.pp-acts{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:10px 16px;border-top:1px solid var(--gray-300)}
.pp-acts .note{flex:1;font-size:12px;color:var(--gray-900)}
.pp-form{display:grid;grid-template-columns:110px 1fr;gap:8px 10px;padding:12px 16px;align-items:center;font-size:12px}
.pp-form label{color:var(--gray-900)}
.pp-form input,.pp-form select,.pp-form textarea{width:100%;box-sizing:border-box;height:30px;padding:0 8px;border-radius:6px;
 border:1px solid var(--gray-400);background:var(--bg-100,#0a0a0a);color:var(--gray-1000);font:inherit}
.pp-form textarea{height:72px;padding:6px 8px}
.pp-flags{margin:0;padding:10px 16px 12px 32px;font-size:12px;color:var(--gray-1000)}
.pp-flags li{margin:3px 0}
.pp-chip{font-size:11px;padding:1px 6px;border-radius:999px;border:1px solid currentColor}
.pp-ok{color:var(--green-700,#15803d)}.pp-warn{color:var(--amber-700,#b45309)}.pp-dim{color:var(--gray-900)}
.pp-tx{max-height:260px;overflow:auto;padding:8px 16px 12px;font-size:12px;line-height:18px}
.pp-tx .r{color:var(--gray-900);font-weight:600;margin-top:6px}
.pp-mail{white-space:pre-wrap;font:400 12px/18px var(--mono);padding:10px 16px;border-top:1px solid var(--gray-300)}
.st-card{border-top:1px solid var(--gray-300);padding:12px 16px;font-size:13px;line-height:19px}
.st-card .row{display:flex;gap:8px;align-items:center;margin-bottom:6px}
.st-card .row b{flex:1}
.st-card dl{display:grid;grid-template-columns:22px 1fr;gap:3px 8px;margin:0}
.st-card dt{color:var(--gray-900);font:600 11px var(--mono)}.st-card dd{margin:0}
.st-card .fl{margin:6px 0 0;padding-left:18px;font-size:12px;color:var(--amber-700,#b45309)}
.pp-g>*{min-width:0}.pp-g .panel,.pp-noprint.panel,#bank,#drafts{border-radius:17px}
.pp-noprint .ph h2,#pack h2,#bank h2,#drafts h2,#flags h2{font:400 23px/1.25 Georgia,serif;letter-spacing:-.035em}
.pp-noprint .ph .sub,#drafts .ph .sub,#flags .ph .sub{white-space:normal}
.pp-form{grid-template-columns:110px minmax(0,1fr);gap:12px;font-size:13px}
.pp-form :is(input,select,textarea),.pp-ta{min-width:0;min-height:36px;border-radius:9px;font:400 14px/1.5 var(--sans)}
.pp-form :focus-visible,.pp-ta:focus-visible{outline:2px solid var(--blue-700);outline-offset:1px}
.pp-sec>summary{padding:17px 20px}.pp-sec[open]>summary,.pp-sec>summary:hover{color:var(--blue-900);background:color-mix(in srgb,var(--green-700) 7%,transparent)}
.pp-body,.st-card,.pp-tx,.pp-mail{padding:16px 20px;overflow-wrap:anywhere;font:400 14px/1.65 var(--sans)}
.st-card .row{flex-wrap:wrap}.st-card .row b{flex:1 1 200px;font-size:16px}
.st-card dl{grid-template-columns:26px minmax(0,1fr);gap:10px;margin:16px 0}
.st-card dt{display:grid;place-items:center;width:25px;height:25px;border-radius:8px;font:600 12px var(--sans);background:color-mix(in srgb,var(--green-700) 11%,transparent);color:var(--green-700)}
.st-card input{accent-color:var(--blue-700)}.st-card .pp-ta{display:block;margin:4px 0 12px}
@media (max-width:900px){.pp-g{grid-template-columns:minmax(0,1fr)}}
@media (max-width:560px){.pp-form{grid-template-columns:minmax(0,1fr);gap:6px}.pp-form label{margin-top:6px}.pp-acts .note{flex-basis:100%}.st-card,.pp-body{padding:14px}}
@media print{.nav,.top,.side,#jhchat,.pp-acts,.pp-noprint,.trustbn{display:none!important}
 .pp-sec{break-inside:avoid}.pp-sec:not([open])>.pp-body{display:block}.pp-g{grid-template-columns:1fr}}
"""

CHEV = '<svg class="chev" viewBox="0 0 16 16" width="14" height="14"><path d="M6 3.5L10.5 8 6 12.5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>'


# ------------------------------------------------------------------ tiny, safe markdown
def md(text: str) -> str:
    """Escape first, then a small markdown subset: paragraphs, '- ' lists, **bold**, _italic_."""
    out, items, para = [], [], []

    def inline(s):
        s = _html.escape(s, quote=False)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w])_(\S(?:.*?\S)?)_(?![\w])", r"<i>\1</i>", s)
        s = s.replace(_html.escape(ip.UNVERIFIED, quote=False), '<span class="unv">' + _html.escape(ip.UNVERIFIED, quote=False) + "</span>")
        return s

    def flush():
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>")
            items.clear()
        if para:
            out.append("<p>" + "<br>".join(inline(p) for p in para) + "</p>")
            para.clear()
    for line in (text or "").replace("\r", "").split("\n"):
        st = line.strip()
        hm = re.match(r"^(#{1,4})\s+(.*)$", st)
        if not st:
            flush()
        elif hm:
            flush()
            out.append(f"<h4 style=\"margin:10px 0 4px;font-size:13px\">{inline(hm.group(2))}</h4>")
        elif st.startswith("- ") or st.startswith("* "):
            if para:
                flush()
            items.append(st[2:])
        else:
            if items:
                flush()
            para.append(st.rstrip("  "))
    flush()
    return "".join(out)


def _key_for_path(path: str) -> str | None:
    m = re.fullmatch(r"/prep/(\d{1,9})/?", path)
    if m:
        return f"app-{m.group(1)}"
    m = re.fullmatch(r"/prep/job/([A-Za-z0-9_-]{1,64})/?", path)
    if m:
        return f"job-{m.group(1)}"
    return None


# ------------------------------------------------------------------ prep page
def _inputs_card(p: dict) -> str:
    i = p.get("inputs") or {}
    fmts = ["", "Phone", "Video (Teams)", "Video (Zoom)", "Video (other)", "In person"]
    opts = "".join(f'<option{" selected" if i.get("format") == f else ""}>{e(f)}</option>' for f in fmts)
    return (f'<section class="panel pp-noprint" id="inputs"><div class="ph"><h2>About this interview</h2>'
            f'<span class="sub">makes the checklist and answers specific</span></div>'
            f'<div class="pp-form"><label for="pi-when">When</label><input id="pi-when" type="datetime-local" value="{e(i.get("when", ""))}">'
            f'<label for="pi-fmt">Format</label><select id="pi-fmt">{opts}</select>'
            f'<label for="pi-who">With</label><input id="pi-who" maxlength="120" placeholder="Name and role, if you know" value="{e(i.get("interviewer", ""))}">'
            f'<label for="pi-notes">Your notes</label><textarea id="pi-notes" maxlength="3000" placeholder="Anything from the invite email, '
            f'the recruiter, or what you know about the team">{e(i.get("notes", ""))}</textarea></div>'
            f'<div class="pp-acts"><span class="note">Saved with the pack. No web browsing - the brief uses the advert and your notes only.</span>'
            f'<button class="btn sm" data-save-inputs>Save</button></div></section>')


def _section(k: str, label: str, s: dict) -> str:
    edited = '<span class="pp-chip pp-dim" title="You edited this - Regenerate keeps it unless you ask for this section">edited</span>' if s.get("edited") else ""
    return (f'<details class="pp-sec" open data-sec="{k}"><summary>{CHEV}<h3>{e(label)}</h3>{edited}'
            f'<span class="pp-noprint"><button class="btn xs ghost" data-edit-sec="{k}">Edit</button>'
            f'<button class="btn xs ghost" data-regen-sec="{k}" title="Rewrite just this section">Regenerate</button></span></summary>'
            f'<div class="pp-body" data-view="{k}">{md(s.get("text", ""))}</div>'
            f'<div class="pp-body" data-editor="{k}" hidden><textarea class="pp-ta" aria-label="Edit {e(label)}">{e(s.get("text", ""))}</textarea>'
            f'<div style="display:flex;gap:8px;margin-top:6px"><button class="btn sm primary" data-save-sec="{k}">Save</button>'
            f'<button class="btn sm" data-cancel-sec="{k}">Cancel</button></div></div></details>')


def _mock_card(p: dict) -> str:
    tx = ip.mock_transcripts(p)
    body = ""
    for t in tx[-2:]:
        body += '<div class="pp-tx">' + "".join(
            f'<div class="r">{"Interviewer" if m["role"] == "assistant" else "You"}</div><div>{e(m["text"][:1200])}</div>'
            for m in t["messages"][:40]) + "</div>"
    cli = f"jobhunt mock {p['app_id']}" if p.get("app_id") else f"jobhunt mock --job {p.get('job_id')}"
    return (f'<section class="panel pp-noprint" id="mock"><div class="ph"><h2>Mock interview</h2>'
            f'<span class="sub">your AI asks the questions and gives feedback</span></div>'
            f'<div class="pp-acts" style="border-top:0"><span class="note">Runs in the Ask AI panel. Nothing can be changed '
            f'in mock mode. Prefer the terminal? <code>{e(cli)}</code></span><button class="btn sm" data-mock>Start mock interview</button></div>'
            f'{body or "<div class=pp-tx><span class=pp-dim>No practice runs yet.</span></div>"}</section>')


def _after_card(p: dict) -> str:
    a = p.get("after") or {}
    ty = a.get("thank_you") or {}
    done = ""
    if a:
        done = (f'<div class="pp-acts"><span class="note">Logged {e(a.get("date", ""))} ({e(a.get("how", ""))}). '
                f'Follow up by <b>{e(a.get("follow_up", ""))}</b> if you haven\'t heard back.</span></div>')
    mail = ""
    if ty.get("body"):
        mail = (f'<div class="pp-mail" id="ty-body">Subject: {e(ty.get("subject", ""))}\n\n{e(ty["body"])}</div>'
                f'<div class="pp-acts"><span class="note">A draft - JobHunt never sends email.</span>'
                f'<button class="btn sm" data-copy-ty>Copy</button>'
                f'<a class="btn sm" href="{e(ty.get("mailto", "#"))}" data-mailto>Open in my mail app</a></div>')
    return (f'<section class="panel pp-noprint" id="after"><div class="ph"><h2>How did it go?</h2>'
            f'<span class="sub">logs it and drafts a thank-you</span></div>'
            f'<div class="pp-form"><label>How</label><select id="pa-how"><option value="great">Went well</option>'
            f'<option value="ok" selected>OK</option><option value="tough">Tough</option></select>'
            f'<label>Date</label><input id="pa-date" type="date" value="{e(a.get("date", ""))}">'
            f'<label>Next step</label><select id="pa-next"><option value="">Waiting to hear</option>'
            f'<option value="assessment">Invited to an assessment</option><option value="interview">Another interview</option>'
            f'<option value="offer">Offer</option><option value="rejected">Rejected</option></select>'
            f'<label>Interviewer</label><input id="pa-who" maxlength="120" value="{e(a.get("interviewer", ""))}">'
            f'<label>Their email</label><input id="pa-email" maxlength="200" placeholder="optional - only used in the draft link" value="{e(a.get("email", ""))}">'
            f'<label>Notes</label><textarea id="pa-notes" maxlength="3000" placeholder="What they asked, what landed, anything to follow up">{e(a.get("notes", ""))}</textarea></div>'
            f'<div class="pp-acts"><span class="note">Saved as a self-reported outcome on the application.</span>'
            f'<button class="btn sm primary" data-after>Save and draft thank-you</button></div>{done}{mail}</section>')


def build(key: str) -> tuple[str, str]:
    p = ip.load_pack(key)
    if not p or not p.get("sections"):
        title = (p or {}).get("title")
        if not title:
            try:
                ctx = ip.gather(key, read_advert=False)
                title, comp = ctx["job"].get("title"), ctx["job"].get("company")
            except ValueError as ex:
                return f'<div class="head"><div><h1>Interview prep</h1><p class="lede">{e(str(ex))}</p></div></div>', ""
        else:
            comp = p.get("company")
        building = (p or {}).get("status") == "building"
        body = (f'<style>{CSS}</style><div class="head"><div><h1>Interview prep</h1><p class="lede">{e(title)} at {e(comp)}. '
                f'{"Your AI is writing the pack…" if building else "No prep pack yet."}</p></div>'
                f'<div><button class="btn primary" data-build {"disabled" if building else ""}>Build prep pack</button></div></div>'
                f'{_inputs_card(p or {})}<script type="application/json" id="ppdata">{_blob(key, building)}</script>')
        return body, JS
    flags = p.get("flags") or []
    flag_html = ("" if not flags else
                 f'<section class="panel" id="flags"><div class="ph"><h2>Things to check</h2><span class="sub">{len(flags)} '
                 f'found by the checker - nothing here was invented on purpose, but check before you rely on it</span></div>'
                 f'<ul class="pp-flags">' + "".join(f"<li>{e(f)}</li>" for f in flags[:20]) + "</ul></section>")
    method = p.get("method") or ""
    mchip = ('<span class="pp-chip pp-warn">template - no AI</span>' if method.startswith("template")
             else f'<span class="pp-chip pp-ok">{e(method.replace("ai:", "written by "))}</span>')
    secs = "".join(_section(k, label, (p.get("sections") or {}).get(k) or {}) for k, label in ip.SECTIONS
                   if (p.get("sections") or {}).get(k))
    pk = e(key)
    head = (f'<div class="head"><div><h1>Interview prep</h1><p class="lede">{e(p.get("title"))} at {e(p.get("company"))}'
            f'{" · " + e(p.get("stage")) if p.get("stage") else ""} {mchip}</p></div>'
            f'<div class="pp-noprint" style="display:flex;gap:8px;flex-wrap:wrap">'
            f'<a class="btn sm" href="/prep/file/{pk}.pdf">PDF</a><a class="btn sm" href="/prep/file/{pk}.docx">DOCX</a>'
            f'<a class="btn sm" href="/prep/file/{pk}.md">Markdown</a><button class="btn sm" onclick="window.print()">Print</button>'
            f'<button class="btn sm primary" data-build>Regenerate</button></div></div>')
    body = (f'<style>{CSS}</style>{head}{flag_html}'
            f'<div class="pp-g"><section class="panel" id="pack">{secs}</section>'
            f'<div>{_inputs_card(p)}{_mock_card(p)}{_after_card(p)}'
            f'<section class="panel pp-noprint"><div class="pp-acts" style="border-top:0"><span class="note">Answers point at your '
            f'story bank.</span><a class="btn sm" href="/stories">Story bank</a></div></section></div></div>'
            f'<script type="application/json" id="ppdata">{_blob(key, p.get("status") == "building")}</script>')
    return body, JS


def _blob(key, building):
    return json.dumps({"key": key, "building": bool(building)}).replace("</", "<\\/")


JS = r"""
const PP=JSON.parse(document.getElementById('ppdata').textContent);
async function pact(action,payload){const r=await fetch('/prep/action',{method:'POST',headers:{'Content-Type':'application/json','X-JobHunt':'1'},
 body:JSON.stringify(Object.assign({action,key:PP.key},payload||{}))});let j={};try{j=await r.json()}catch(e){j={ok:false,error:'no response'}}
 if(!r.ok&&j.ok!==false)j={ok:false,error:'HTTP '+r.status};return j}
const say=t=>{if(window.toast)toast(t);else console.log(t)};
function poll(){fetch('/prep/status/'+encodeURIComponent(PP.key),{cache:'no-store'}).then(r=>r.json()).then(s=>{
 if(s.status==='building')setTimeout(poll,2500);else location.reload()}).catch(()=>setTimeout(poll,4000))}
if(PP.building)poll();
document.querySelectorAll('[data-build]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;
 const r=await pact('build');if(!r.ok){say(r.error||'Could not start');b.disabled=false;return}say('Writing your prep pack…');poll()}));
document.querySelectorAll('[data-regen-sec]').forEach(b=>b.addEventListener('click',async ev=>{ev.preventDefault();b.disabled=true;
 const r=await pact('build',{sections:[b.dataset.regenSec],force:true});if(!r.ok){say(r.error||'Could not start');b.disabled=false;return}say('Rewriting that section…');poll()}));
document.querySelectorAll('[data-edit-sec]').forEach(b=>b.addEventListener('click',ev=>{ev.preventDefault();const k=b.dataset.editSec;
 document.querySelector(`[data-view="${k}"]`).hidden=true;const ed=document.querySelector(`[data-editor="${k}"]`);ed.hidden=false;ed.querySelector('textarea').focus()}));
document.querySelectorAll('[data-cancel-sec]').forEach(b=>b.addEventListener('click',()=>{const k=b.dataset.cancelSec;
 document.querySelector(`[data-view="${k}"]`).hidden=false;document.querySelector(`[data-editor="${k}"]`).hidden=true}));
document.querySelectorAll('[data-save-sec]').forEach(b=>b.addEventListener('click',async()=>{const k=b.dataset.saveSec;
 const t=document.querySelector(`[data-editor="${k}"] textarea`).value;const r=await pact('edit',{section:k,text:t});
 if(r.ok)location.reload();else say(r.error||'Not saved')}));
const v=id=>(document.getElementById(id)||{}).value||'';
document.querySelectorAll('[data-save-inputs]').forEach(b=>b.addEventListener('click',async()=>{
 const r=await pact('inputs',{when:v('pi-when'),format:v('pi-fmt'),interviewer:v('pi-who'),notes:v('pi-notes')});
 say(r.ok?'Saved':(r.error||'Not saved'));if(r.ok)location.reload()}));
document.querySelectorAll('[data-mock]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;const r=await pact('mock_start');
 b.disabled=false;if(!r.ok){say(r.error||'Could not start');return}
 if(window.jhChat&&window.jhChat.useConv){await window.jhChat.useConv(r.conv_id);window.jhChat.send('Please start the mock interview.')}
 else say('Ask AI is off here - use: jobhunt mock in a terminal')}));
document.querySelectorAll('[data-after]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;
 const r=await pact('after',{how:v('pa-how'),date:v('pa-date'),next_stage:v('pa-next'),interviewer:v('pa-who'),email:v('pa-email'),notes:v('pa-notes')});
 b.disabled=false;if(r.ok)location.reload();else say(r.error||'Not saved')}));
document.querySelectorAll('[data-copy-ty]').forEach(b=>b.addEventListener('click',()=>{const t=document.getElementById('ty-body').textContent;
 (navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).then(()=>say('Copied'),()=>say('Select the text and copy it'))}));
"""


# ------------------------------------------------------------------ stories page
def _story_card(s: dict, draft=False) -> str:
    st = s.get("status") or "draft"
    chip = {"approved": '<span class="pp-chip pp-ok">approved</span>', "unverified": '<span class="pp-chip pp-warn">unverified</span>'}.get(
        st, '<span class="pp-chip pp-dim">draft</span>')
    flags = ("<ul class='fl'>" + "".join(f"<li>{e(f)}</li>" for f in s.get("flags") or []) + "</ul>") if s.get("flags") else ""
    dl = "".join(f"<dt>{k[0].upper()}</dt><dd>{e(s.get(k) or '—')}</dd>" for k in stories.FIELDS)
    acts = (f'<label class="pp-dim" style="font-size:12px"><input type="checkbox" data-draft-pick="{e(s["id"])}" checked> add</label>' if draft else
            f'<button class="btn xs ghost" data-st-edit="{e(s["id"])}">Edit</button>'
            f'<button class="btn xs ghost" data-st-approve="{e(s["id"])}" {"disabled" if s.get("flags") or st == "approved" else ""}>Approve</button>'
            f'<button class="btn xs ghost" data-st-remove="{e(s["id"])}">Remove</button>')
    src = ""
    if s.get("sources"):
        src = '<div class="pp-dim" style="font-size:12px;margin-top:6px">From your CV: ' + " · ".join(e(x) for x in s["sources"]) + "</div>"
    edit = "" if draft else (
        f'<div data-st-editor="{e(s["id"])}" hidden style="margin-top:8px">' +
        "".join(f'<label class="pp-dim" style="font-size:11px">{k}</label><textarea class="pp-ta" style="min-height:48px" data-f="{k}">{e(s.get(k) or "")}</textarea>'
                for k in ("title",) + stories.FIELDS) +
        f'<div style="display:flex;gap:8px;margin-top:6px"><button class="btn sm primary" data-st-save="{e(s["id"])}">Save</button></div></div>')
    return (f'<div class="st-card"><div class="row"><b>{e(s.get("title", ""))}</b>{chip}{acts}</div>'
            f'<div class="pp-dim" style="font-size:12px;margin-bottom:6px">{e(s.get("role", ""))} · {e(s.get("employer", ""))}'
            f'{" · " + ", ".join(e(t) for t in s.get("tags") or []) if s.get("tags") else ""}</div><dl>{dl}</dl>{src}{flags}{edit}</div>')


def stories_page() -> tuple[str, str]:
    bank, drafts = stories.load(), stories.load_drafts()
    n_ok = sum(1 for s in bank if s.get("status") == "approved")
    drafts_html = ""
    if drafts:
        drafts_html = (f'<section class="panel" id="drafts"><div class="ph"><h2>Drafted stories</h2><span class="sub">{len(drafts)} waiting for you · '
                       f'{sum(1 for s in drafts if s.get("flags"))} have things to check</span><div class="tools">'
                       f'<button class="btn sm primary" data-accept>Add ticked to my bank</button></div></div>'
                       + "".join(_story_card(s, draft=True) for s in drafts) + "</section>")
    body = (f'<style>{CSS}</style><div class="head"><div><h1>Story bank</h1><p class="lede">Real examples for interview answers, '
            f'built from your CV facts. Anything that can\'t be traced back to your CV is flagged - edit it until the flags clear, '
            f'then approve it. {len(bank)} stories, {n_ok} approved.</p></div>'
            f'<div><button class="btn primary" data-st-build>Draft stories with my AI</button></div></div>{drafts_html}'
            f'<section class="panel" id="bank"><div class="ph"><h2>Your stories</h2></div>'
            + ("".join(_story_card(s) for s in bank) or '<div class="st-card pp-dim">No stories yet - press "Draft stories with my AI".</div>')
            + "</section>")
    return body, STORIES_JS


STORIES_JS = r"""
async function sact(action,payload){const r=await fetch('/prep/action',{method:'POST',headers:{'Content-Type':'application/json','X-JobHunt':'1'},
 body:JSON.stringify(Object.assign({action},payload||{}))});let j={};try{j=await r.json()}catch(e){j={ok:false,error:'no response'}}return j}
const say=t=>{if(window.toast)toast(t);else alert(t)};
document.querySelectorAll('[data-st-build]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;b.textContent='Drafting…';
 const r=await sact('stories_build');if(r.ok)location.reload();else{say(r.error||'Could not draft');b.disabled=false;b.textContent='Draft stories with my AI'}}));
document.querySelectorAll('[data-accept]').forEach(b=>b.addEventListener('click',async()=>{
 const ids=[...document.querySelectorAll('[data-draft-pick]:checked')].map(x=>x.dataset.draftPick);
 const r=await sact('stories_accept',{ids});if(r.ok)location.reload();else say(r.error||'Not added')}));
document.querySelectorAll('[data-st-approve]').forEach(b=>b.addEventListener('click',async()=>{const r=await sact('story_approve',{id:b.dataset.stApprove});
 if(r.ok)location.reload();else say(r.error||'Not approved')}));
document.querySelectorAll('[data-st-remove]').forEach(b=>b.addEventListener('click',async()=>{const r=await sact('story_remove',{id:b.dataset.stRemove});
 if(r.ok)location.reload();else say(r.error||'Not removed')}));
document.querySelectorAll('[data-st-edit]').forEach(b=>b.addEventListener('click',()=>{const ed=document.querySelector(`[data-st-editor="${b.dataset.stEdit}"]`);ed.hidden=!ed.hidden}));
document.querySelectorAll('[data-st-save]').forEach(b=>b.addEventListener('click',async()=>{const id=b.dataset.stSave;const f={};
 document.querySelectorAll(`[data-st-editor="${id}"] [data-f]`).forEach(t=>f[t.dataset.f]=t.value);
 const r=await sact('story_edit',{id,fields:f});if(r.ok)location.reload();else say(r.error||'Not saved')}));
"""


# ------------------------------------------------------------------ actions
_lock = threading.Lock()
_building: set = set()


def _bg_build(key, sections, force):
    try:
        ip.build(key, sections=sections, force=force, trigger="dashboard", log=lambda *a, **k: None)
    except Exception as ex:
        p = ip.load_pack(key) or {"key": key}
        p.update(status="failed" if not p.get("sections") else "ready", error=str(ex)[:200])
        ip.save_pack(p)
    finally:
        with _lock:
            _building.discard(key)


def handle_action(data: dict) -> tuple[int, dict]:
    act = str(data.get("action") or "")
    try:
        if act.startswith("stor"):
            return _stories_action(act, data)
        key = ip._check_key(str(data.get("key") or ""))
        if act == "build":
            secs = [s for s in (data.get("sections") or []) if s in ip.SECTION_KEYS] or None
            with _lock:
                if key in _building:
                    return 200, {"ok": True, "state": "building"}
                _building.add(key)
            p = ip.load_pack(key) or {"key": key, "sections": {}, "created_at": ip.now()}
            p["status"] = "building"
            ip.save_pack(p)
            threading.Thread(target=_bg_build, args=(key, secs, bool(data.get("force"))), daemon=True).start()
            return 200, {"ok": True, "state": "building"}
        if act == "inputs":
            ip.set_inputs(key, {k: data.get(k) for k in ("when", "format", "interviewer", "notes") if k in data})
            return 200, {"ok": True}
        if act == "edit":
            ip.edit_section(key, str(data.get("section") or ""), data.get("text") or "")
            return 200, {"ok": True}
        if act == "mock_start":
            return 200, {"ok": True, "conv_id": ip.start_mock_conv(key)}
        if act == "after":
            _, prov = ip.pick_provider()
            res = ip.after_interview(key, str(data.get("how") or "ok"), data.get("notes") or "", data.get("date") or None,
                                     data.get("next_stage") or None, data.get("interviewer") or "", data.get("email") or "",
                                     provider=prov)
            return 200, {"ok": True, "follow_up": res["after"]["follow_up"]}
    except ValueError as ex:
        return 400, {"ok": False, "error": str(ex)}
    return 400, {"ok": False, "error": "unknown action"}


def _stories_action(act, data) -> tuple[int, dict]:
    if act == "stories_build":
        _, prov = ip.pick_provider()
        res = stories.build(provider=prov, log=lambda *a, **k: None)
        if res.get("error"):
            return 400, {"ok": False, "error": res["error"]}
        stories.save_drafts(res["stories"])
        return 200, {"ok": True, "drafted": len(res["stories"]), "flagged": res["flagged"]}
    if act == "stories_accept":
        ids = [str(x) for x in (data.get("ids") or [])][:50]
        r = stories.accept_drafts(ids or None)
        return (200 if r.get("ok") else 400), r
    sid = str(data.get("id") or "")
    if act == "story_approve":
        r = stories.approve(sid)
    elif act == "story_remove":
        r = stories.remove(sid)
    elif act == "story_edit":
        r = stories.edit(sid, data.get("fields") if isinstance(data.get("fields"), dict) else {})
    else:
        return 400, {"ok": False, "error": "unknown action"}
    return (200 if r.get("ok") else 400), r
