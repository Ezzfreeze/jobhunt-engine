"""Interview prep pages: /prep/<app_id>, /prep/job/<job_id> and /stories (the story bank).

All writes go to POST /prep/action - same-origin AND the X-Legwork header (like /profile/action),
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
    return (route_view(path) or (None, None))[0]


def route_view(path: str):
    """'/prep/12' -> ('app-12', 'page'); '/prep/12/practice' -> (.., 'practice'); '/prep/job/x/day' -> ('job-x', 'day')."""
    m = re.fullmatch(r"/prep/(\d{1,9})(?:/(practice|day))?/?", path)
    if m:
        return f"app-{m.group(1)}", m.group(2) or "page"
    m = re.fullmatch(r"/prep/job/([A-Za-z0-9_-]{1,64})(?:/(practice|day))?/?", path)
    if m:
        return f"job-{m.group(1)}", m.group(2) or "page"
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
    cli = f"legwork mock {p['app_id']}" if p.get("app_id") else f"legwork mock --job {p.get('job_id')}"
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
                f'<div class="pp-acts"><span class="note">A draft - Legwork never sends email.</span>'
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


WS_CSS = r"""
.pw-head{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;margin-bottom:18px}
.pw-head h1{margin:0}.pw-head .lede{margin:6px 0 0;color:var(--gray-900);font:400 15px/1.5 var(--sans)}
.pw-acts{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.pw{display:grid;grid-template-columns:210px minmax(0,1fr) 300px;gap:20px;align-items:start}
.pw>*{min-width:0}
.pw-rail{position:sticky;top:16px;display:grid;gap:4px;font:500 13px var(--sans)}
.pw-rail a{display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:10px;color:var(--gray-1000);text-decoration:none}
.pw-rail a:hover{background:var(--gray-200)}
.pw-rail .tick{width:18px;height:18px;border-radius:50%;border:1.5px solid var(--gray-500);display:grid;place-items:center;flex:none;font-size:11px}
.pw-rail .tick.on{background:var(--green-700);border-color:var(--green-700);color:var(--bg-200)}
.pw-rail .sep{height:1px;background:var(--gray-300);margin:8px 4px}
.pw-side{display:grid;gap:14px}
.pw-card{background:var(--bg-200);border:1px solid var(--gray-300);border-radius:17px;padding:16px 18px;font:400 13px/1.55 var(--sans)}
.pw-card h3{margin:0 0 10px;font:400 19px/1.25 var(--jh-serif,Georgia,serif);letter-spacing:-.02em}
.pw-card dl{display:grid;grid-template-columns:80px minmax(0,1fr);gap:6px 10px;margin:0}
.pw-card dt{color:var(--gray-900)}.pw-card dd{margin:0;overflow-wrap:anywhere}
.pw-card ul{margin:0;padding-left:18px}.pw-card li{margin:4px 0}
.pw-card .links{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.meter{display:grid;gap:8px}.meter .bar{height:10px;border-radius:999px;background:var(--gray-200);overflow:hidden}
.meter .bar i{display:block;height:100%;border-radius:999px;background:var(--green-700)}
.meter .pct{font:600 28px/1 var(--sans);letter-spacing:-.02em}.meter .pct small{font:400 13px var(--sans);color:var(--gray-900);margin-left:6px}
.meter ul{list-style:none;padding:0;margin:4px 0 0;display:grid;gap:4px}
.meter li{display:flex;gap:8px;align-items:baseline}.meter li .t{flex:none;width:16px;color:var(--gray-500)}.meter li.on .t{color:var(--green-700)}
.meter li .d{color:var(--gray-900);font-size:12px}
.pw-main{display:grid;gap:16px}
.pw-main .panel{border-radius:17px;overflow:hidden}
.pp-sec .rv{display:inline-flex;align-items:center;gap:6px;font:500 12px var(--sans);color:var(--gray-900);cursor:pointer;user-select:none}
.pp-sec .rv input{accent-color:var(--green-700);width:15px;height:15px}
.pp-sec.done>summary h3:after{content:" ✓";color:var(--green-700)}
.qlist{display:flex;gap:6px;flex-wrap:wrap;padding:0 20px 16px}
.qlist a{font:500 12px var(--sans);padding:4px 10px;border-radius:999px;border:1px solid var(--gray-400);color:var(--gray-1000);text-decoration:none}
.qlist a:hover{border-color:var(--green-700);color:var(--green-700)}
.ask-pick label{display:flex;gap:8px;align-items:flex-start;margin:6px 0;cursor:pointer}.ask-pick input{margin-top:3px;accent-color:var(--green-700)}
/* hub */
.hub{display:grid;gap:14px}
.hub-row{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr) auto;gap:18px;align-items:center;background:var(--bg-200);
 border:1px solid var(--gray-300);border-radius:17px;padding:18px 20px}
.hub-row h3{margin:0;font:400 21px/1.2 var(--jh-serif,Georgia,serif);letter-spacing:-.02em}
.hub-row .meta{color:var(--gray-900);font:400 13px var(--sans);margin-top:4px}
.hub-row .when{font:600 14px var(--sans);color:var(--blue-900)}
.hub-row .soon{color:var(--amber-700)}
.chip{display:inline-block;font:500 11px var(--sans);padding:2px 8px;border-radius:999px;background:var(--gray-200);color:var(--gray-1000);text-transform:capitalize}
.hub-empty{padding:28px;border:1px dashed var(--gray-400);border-radius:17px;color:var(--gray-900);font:400 14px/1.6 var(--sans)}
/* practice */
.pr{display:grid;grid-template-columns:minmax(0,1fr) 280px;gap:20px;align-items:start}
.pr-q{background:var(--bg-200);border:1px solid var(--gray-300);border-radius:20px;padding:24px}
.pr-q .n{font:500 12px var(--sans);color:var(--gray-900);display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
.pr-q h2{font:400 clamp(22px,2.2vw,30px)/1.25 var(--jh-serif,Georgia,serif);letter-spacing:-.02em;margin:10px 0 16px}
.pr-q textarea{width:100%;min-height:220px;box-sizing:border-box;padding:14px;border-radius:14px;border:1px solid var(--gray-400);
 background:var(--bg-100);color:var(--gray-1000);font:400 16px/1.6 var(--sans);resize:vertical}
.pr-q textarea:focus-visible{outline:2px solid var(--blue-700);outline-offset:1px}
.pr-bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:12px}.pr-bar .sp{flex:1}
.timer{font:600 15px var(--mono,monospace);min-width:60px}
.fb{margin-top:18px;border-top:1px solid var(--gray-300);padding-top:16px;display:grid;gap:8px;font:400 14px/1.55 var(--sans)}
.fb .score{font:600 22px var(--sans)}.fb .score .stars{letter-spacing:2px;color:var(--amber-700);margin-left:8px}
.fb b{color:var(--gray-900);font-weight:600}
.pr-list{display:grid;gap:4px;font:400 13px/1.4 var(--sans)}
.pr-list a{display:flex;gap:8px;padding:8px 10px;border-radius:10px;color:var(--gray-1000);text-decoration:none;align-items:baseline}
.pr-list a.on{background:var(--gray-200)}.pr-list a:hover{background:var(--gray-100)}
.pr-list .sc{flex:none;width:26px;font:600 12px var(--mono,monospace);color:var(--gray-500)}.pr-list .sc.w{color:var(--red-700)}.pr-list .sc.g{color:var(--green-700)}
.hint{color:var(--gray-900);font:400 12px/1.5 var(--sans)}
/* day-of */
.day{max-width:780px;margin:0 auto;display:grid;gap:14px}
.day .pw-card{font-size:14px}.day h1{margin-bottom:4px}
.day .story b{display:block;margin-top:8px}.day .story ul{margin-top:4px}
@media (max-width:1100px){.pw{grid-template-columns:minmax(0,1fr) 280px}.pw-rail{display:none}}
@media (max-width:860px){.pw,.pr,.hub-row{grid-template-columns:minmax(0,1fr)}.pw-side{order:-1}}
@media print{.jh-bar,.top,#jhchat,.pw-acts,.trustbn,.crumbs,.pp-noprint{display:none!important}
 .day .pw-card{border:0;padding:6px 0;break-inside:avoid}body,.content{background:#fff!important;color:#000!important}}
"""

TICK = "✓"


def _job_row(job_id):
    if not job_id:
        return {}
    try:
        r = ip._db().execute("SELECT job_id, title, company, location, workstyle, salary_text, url FROM jobs WHERE job_id=?",
                             (job_id,)).fetchone()
        return dict(r) if r else {}
    except Exception:
        return {}


def _meter(rd: dict | None, compact=False) -> str:
    if not rd:
        return '<div class="meter"><div class="pct">—<small>no pack yet</small></div></div>'
    items = "" if compact else "<ul>" + "".join(
        f'<li class="{"on" if i["done"] else ""}"><span class="t">{TICK if i["done"] else "○"}</span>'
        f'<span>{e(i["label"])} <span class="d">· {e(i["detail"])}</span></span></li>' for i in rd["items"]) + "</ul>"
    return (f'<div class="meter" aria-label="Readiness {rd["pct"]} percent"><div class="pct">{rd["pct"]}%<small>ready</small></div>'
            f'<div class="bar"><i style="width:{rd["pct"]}%"></i></div>{items}</div>')


def _section2(k: str, label: str, s: dict, reviewed: bool, prac_links: str = "") -> str:
    edited = '<span class="pp-chip pp-dim" title="You edited this - Regenerate keeps it unless you ask for this section">edited</span>' if s.get("edited") else ""
    return (f'<details class="pp-sec{" done" if reviewed else ""}" open id="sec-{k}" data-sec="{k}"><summary>{CHEV}<h3>{e(label)}</h3>{edited}'
            f'<span class="pp-noprint" style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">'
            f'<label class="rv" title="Tick when you have read and are happy with it"><input type="checkbox" data-review-sec="{k}"'
            f'{" checked" if reviewed else ""}> Reviewed</label>'
            f'<button class="btn xs ghost" data-edit-sec="{k}">Edit</button>'
            f'<button class="btn xs ghost" data-regen-sec="{k}" title="Rewrite just this section">Regenerate</button></span></summary>'
            f'<div class="pp-body" data-view="{k}">{md(s.get("text", ""))}</div>'
            f'<div class="pp-body" data-editor="{k}" hidden><textarea class="pp-ta" aria-label="Edit {e(label)}">{e(s.get("text", ""))}</textarea>'
            f'<div style="display:flex;gap:8px;margin-top:6px"><button class="btn sm primary" data-save-sec="{k}">Save</button>'
            f'<button class="btn sm" data-cancel-sec="{k}">Cancel</button></div></div>{prac_links}</details>')


def _base(key: str) -> str:
    return f"/prep/{key[4:]}" if key.startswith("app-") else f"/prep/job/{key[4:]}"


def build(key: str) -> tuple[str, str]:
    from . import prep_workspace as pw, stories
    p = ip.load_pack(key)
    base = _base(key)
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
        body = (f'<style>{CSS}{WS_CSS}</style><div class="pw-head"><div><h1>Interview prep</h1><p class="lede">{e(title)} at {e(comp)}. '
                f'{"Your AI is writing the pack…" if building else "No prep pack yet - build one, then work through it here."}</p></div>'
                f'<div class="pw-acts"><a class="btn sm" href="/prep">All interviews</a>'
                f'<button class="btn primary" data-build {"disabled" if building else ""}>Build prep pack</button></div></div>'
                f'{_inputs_card(p or {})}<script type="application/json" id="ppdata">{_blob(key, building)}</script>')
        return body, JS + WS_JS
    bank = stories.load()
    rd = pw.readiness(p, bank)
    rv = p.get("reviewed") or {}
    secs_present = [(k, label) for k, label in ip.SECTIONS if (p.get("sections") or {}).get(k)]
    qs = pw.questions(p)
    last = pw.latest_by_question(p)

    def prac(k):
        if k == "tell_me":
            return f'<div class="qlist pp-noprint"><a href="{base}/practice?q=0">Practise this answer →</a></div>'
        if k == "questions" and len(qs) > 1:
            return ('<div class="qlist pp-noprint">' + "".join(
                f'<a href="{base}/practice?q={i}" title="{e(q)}">Practise Q{i}' + (f' · {last[i]["score"]}/5' if i in last else "") + "</a>"
                for i, q in enumerate(qs) if i > 0) + "</div>")
        return ""
    sections = "".join(_section2(k, label, (p.get("sections") or {}).get(k) or {}, k in rv, prac(k)) for k, label in secs_present)
    rail = "".join(f'<a href="#sec-{k}"><span class="tick{" on" if k in rv else ""}">{TICK if k in rv else ""}</span>{e(label)}</a>'
                   for k, label in secs_present)
    rail += (f'<div class="sep"></div><a href="{base}/practice"><span class="tick">▸</span>Practice</a>'
             f'<a href="{base}/day"><span class="tick">▸</span>Day-of page</a><a href="#after"><span class="tick">▸</span>After the interview</a>'
             f'<a href="/prep"><span class="tick">←</span>All interviews</a>')
    flags = p.get("flags") or []
    flag_html = ("" if not flags else
                 f'<section class="panel" id="flags"><div class="ph"><h2>Things to check</h2><span class="sub">{len(flags)} '
                 f'found by the checker - nothing here was invented on purpose, but check before you rely on it</span></div>'
                 f'<ul class="pp-flags">' + "".join(f"<li>{e(f)}</li>" for f in flags[:20]) + "</ul></section>")
    method = p.get("method") or ""
    mchip = ('<span class="pp-chip pp-warn">template - no AI</span>' if method.startswith("template")
             else f'<span class="pp-chip pp-ok">{e(method.replace("ai:", "written by "))}</span>')
    job = _job_row(p.get("job_id"))
    pk = e(key)
    when = pw._when(p)
    head = (f'<div class="pw-head"><div><h1>{e(p.get("title"))}</h1><p class="lede">{e(p.get("company"))}'
            f'{" · " + e(p.get("stage")) if p.get("stage") else ""} · {e(pw.countdown(when))} {mchip}</p></div>'
            f'<div class="pw-acts pp-noprint"><a class="btn sm primary" href="{base}/practice">Practise</a>'
            f'<a class="btn sm" href="{base}/day">Day-of page</a>'
            f'<a class="btn sm" href="/prep/file/{pk}.pdf">PDF</a><a class="btn sm" href="/prep/file/{pk}.docx">DOCX</a>'
            f'<a class="btn sm" href="/prep/file/{pk}.md">Markdown</a><button class="btn sm" data-build>Regenerate</button></div></div>')
    facts = [("Company", p.get("company")), ("Stage", p.get("stage")), ("Location", job.get("location")),
             ("Work style", job.get("workstyle")), ("Pay", job.get("salary_text"))]
    facts_html = "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in facts if v)
    adv = ui.safe_href(job.get("url") or p.get("url"))
    role_card = (f'<div class="pw-card"><h3>The role</h3><dl>{facts_html}</dl>'
                 + (f'<div class="links"><a class="btn sm" href="{adv}" target="_blank" rel="noopener">Open the advert</a></div>' if adv else "")
                 + "</div>")
    jid = p.get("job_id")
    docs = ""
    if jid:
        cover = ""
        try:
            from . import cover_letter
            if cover_letter.ready_files({"job_id": jid, **job}):
                cover = f'<a class="btn sm" href="/cover/{e(jid)}">Cover letter</a>'
        except Exception:
            cover = ""
        docs = (f'<div class="pw-card"><h3>What they have</h3><p class="hint" style="margin:0 0 8px">Your answers must match '
                f'the CV you sent.</p><div class="links"><a class="btn sm" href="/pdf/{e(jid)}">CV (PDF)</a>'
                f'<a class="btn sm" href="/cv/{e(jid)}">CV (Word)</a>{cover}</div></div>')
    ks = pw.key_stories(p, bank)
    story_card = ('<div class="pw-card"><h3>Your stories for this one</h3>' + (
        "<ul>" + "".join(f'<li>{e(s.get("title"))} <span class="pp-chip {"pp-ok" if s.get("status") == "approved" else "pp-dim"}">'
                         f'{e(s.get("status") or "draft")}</span></li>' for s in ks) + "</ul>"
        if ks else '<p class="hint" style="margin:0">No stories yet.</p>') + '<div class="links"><a class="btn sm" href="/stories">Story bank</a></div></div>')
    opts = pw.ask_options(p)
    chosen = set(p.get("ask_chosen") or [])
    ask_card = ""
    if opts:
        ask_card = ('<div class="pw-card ask-pick pp-noprint"><h3>Questions you\'ll ask</h3><p class="hint" style="margin:0 0 6px">Pick 2-3 - '
                    'they go on your day-of page.</p>' + "".join(
                        f'<label><input type="checkbox" data-ask value="{e(o)}"{" checked" if o in chosen else ""}><span>{e(o)}</span></label>'
                        for o in opts) + '<div class="links"><button class="btn sm" data-save-ask>Save choice</button></div></div>')
    side = (f'<aside class="pw-side"><div class="pw-card"><h3>Readiness</h3>{_meter(rd)}</div>{role_card}{docs}{ask_card}{story_card}'
            f'{_mock_card(p)}</aside>')
    main = (f'<div class="pw-main">{flag_html}{_inputs_card(p)}<section class="panel" id="pack">{sections}</section>'
            f'{_after_card(p)}</div>')
    body = (f'<style>{CSS}{WS_CSS}</style>{head}<div class="pw"><nav class="pw-rail pp-noprint" aria-label="Prep sections">{rail}</nav>'
            f'{main}{side}</div><script type="application/json" id="ppdata">{_blob(key, p.get("status") == "building")}</script>')
    return body, JS + WS_JS


# ------------------------------------------------------------------ hub
def hub_page() -> tuple[str, str]:
    from . import prep_workspace as pw
    rows = pw.hub_rows()
    cards = []
    for r in rows:
        base = f"/prep/{r['app_id']}"
        soon = r["when"] and r["countdown"].startswith(("today", "tomorrow", "in 1 ", "in 2 ", "in 3 "))
        if r["pack"] in ("none", "failed", "pending", "empty"):
            act = (f'<button class="btn sm primary" data-hub-build="{e(r["key"])}">Start prep</button>'
                   f'<a class="btn sm" href="{base}">Open</a>')
            meter = f'<span class="hint">{"Last build failed - try again" if r["pack"] == "failed" else "No prep pack yet"}</span>'
        elif r["pack"] == "building":
            act = f'<a class="btn sm" href="{base}">Open</a>'
            meter = '<span class="hint">Your AI is writing the pack…</span>'
        else:
            act = (f'<a class="btn sm primary" href="{base}">Open prep</a><a class="btn sm" href="{base}/practice">Practise</a>'
                   f'<a class="btn sm" href="{base}/day">Day-of</a>')
            meter = _meter(r["ready"], compact=True)
        cards.append(f'<div class="hub-row"><div><h3>{e(r["title"])}</h3><div class="meta">{e(r["company"])} · '
                     f'<span class="chip">{e(r["stage"])}</span>{" · " + e(r["format"]) if r["format"] else ""}</div>'
                     f'<div class="when{" soon" if soon else ""}" style="margin-top:8px">{e(r["countdown"])}</div></div>'
                     f'<div>{meter}</div><div class="pw-acts">{act}</div></div>')
    empty = ('<div class="hub-empty">No interviews or screenings yet. When an application moves to screening, assessment or '
             'interview (log it on the Pipeline board or with <code>legwork outcome</code>), it appears here and a prep pack '
             'is built for it.</div>')
    body = (f'<style>{CSS}{WS_CSS}</style><div class="pw-head"><div><h1>Interview prep</h1><p class="lede">Every screening and '
            f'interview in one place - how soon it is, how ready you are, and what to do next.</p></div>'
            f'<div class="pw-acts"><a class="btn sm" href="/stories">Story bank</a></div></div>'
            f'<div class="hub">{"".join(cards) or empty}</div>')
    return body, HUB_JS


# ------------------------------------------------------------------ practice
def practice_page(key: str, q: int = 0) -> tuple[str, str]:
    from . import prep_workspace as pw
    p = ip.load_pack(key)
    base = _base(key)
    if not p or not p.get("sections"):
        return (f'<style>{CSS}{WS_CSS}</style><div class="pw-head"><div><h1>Practice</h1><p class="lede">Build the prep pack first.</p>'
                f'</div><div class="pw-acts"><a class="btn primary" href="{base}">Go to the prep page</a></div></div>'), ""
    qs = pw.questions(p)
    last = pw.latest_by_question(p)
    data = {"key": key, "questions": qs, "q": max(0, min(int(q or 0), len(qs) - 1)),
            "attempts": {str(i): {k: a.get(k) for k in ("score", "structure", "specifics", "length", "improvement", "answer", "method")}
                         for i, a in last.items()}}
    pr = pw.progress(p)
    avg = f" · average {pr['avg']}/5" if pr["avg"] else ""
    weak = pw.weak_answers(p)
    weak_html = ("" if not weak else '<div class="pw-card"><h3>Revisit these</h3><ul>' + "".join(
        f'<li><a href="?q={a["qi"]}">{e(a["q"])}</a> · {a["score"]}/5</li>' for a in weak) + "</ul></div>")
    body = (f'<style>{CSS}{WS_CSS}</style><div class="pw-head"><div><h1>Practice</h1><p class="lede">{e(p.get("title"))} at '
            f'{e(p.get("company"))} · <span id="pr-prog">{pr["done"]} of {pr["total"]} answered{avg}</span></p></div>'
            f'<div class="pw-acts"><a class="btn sm" href="{base}">Back to prep</a><a class="btn sm" href="{base}/day">Day-of page</a></div></div>'
            f'<div class="pr"><section class="pr-q"><div class="n"><span id="pr-n"></span><span><label class="hint"><input type="checkbox" id="pr-usetimer"> '
            f'Timer</label> <span class="timer" id="pr-timer" hidden>0:00</span></span></div><h2 id="pr-q"></h2>'
            f'<label class="hint" for="pr-a">Answer out loud first, then type it - or use your device\'s dictation (Windows: Win+H, '
            f'Mac: press Fn twice, phones: the mic key).</label>'
            f'<textarea id="pr-a" spellcheck="true" placeholder="Situation, what you had to do, what YOU did, and what changed…"></textarea>'
            f'<div class="pr-bar"><button class="btn sm" data-prev>← Previous</button><button class="btn sm" data-next>Next →</button>'
            f'<span class="sp"></span><button class="btn sm" data-retry>Clear and retry</button>'
            f'<button class="btn sm primary" data-score>Get feedback</button></div><div class="fb" id="pr-fb" hidden></div>'
            f'<p class="hint" style="margin-top:14px">Feedback comes from your own AI (or simple rules if none is set up). Practice never changes '
            f'your settings, and nothing is sent anywhere.</p></section>'
            f'<aside class="pw-side"><div class="pw-card"><h3>Questions</h3><nav class="pr-list" id="pr-list"></nav></div>{weak_html}</aside></div>'
            f'<script type="application/json" id="prdata">{json.dumps(data, ensure_ascii=False).replace("</", "<" + chr(92) + "/")}</script>')
    return body, PRACTICE_JS


# ------------------------------------------------------------------ day-of
def day_page(key: str) -> tuple[str, str]:
    from . import prep_workspace as pw
    p = ip.load_pack(key)
    base = _base(key)
    if not p or not p.get("sections"):
        return (f'<style>{CSS}{WS_CSS}</style><div class="pw-head"><div><h1>Day-of page</h1><p class="lede">Build the prep pack first.</p>'
                f'</div><div class="pw-acts"><a class="btn primary" href="{base}">Go to the prep page</a></div></div>'), ""
    d = pw.day_of(p)
    stories_html = "".join(f'<div class="story"><b>{e(s["title"])}</b><ul>' + "".join(f"<li>{e(x)}</li>" for x in s["prompts"])
                           + "</ul></div>" for s in d["stories"]) or '<p class="hint">Approve some stories in your story bank.</p>'
    ask = "<ul>" + "".join(f"<li>{e(a)}</li>" for a in d["ask"]) + "</ul>" if d["ask"] else '<p class="hint">Pick 2-3 on the prep page.</p>'
    card = lambda title, inner: f'<section class="pw-card"><h3>{e(title)}</h3>{inner}</section>'
    body = (f'<style>{CSS}{WS_CSS}</style><div class="day"><div class="pw-head"><div><h1>{e(d["title"])}</h1>'
            f'<p class="lede">{e(d["company"])} · {e(pw.countdown(pw._when(p)))}</p></div>'
            f'<div class="pw-acts"><a class="btn sm" href="{base}">Back to prep</a><button class="btn sm primary" onclick="window.print()">Print</button></div></div>'
            + card("Logistics", md(d["logistics"])) + card("Your 60-second story", md(d["tell_me"]))
            + card("Three stories to have ready", stories_html) + card("Questions to ask them", ask)
            + card("Pay, notice and availability", md(d["pay"])) + card("Before you go in", md(d["calm"])) + "</div>")
    return body, ""


WS_JS = r"""
document.querySelectorAll('[data-review-sec]').forEach(c=>c.addEventListener('click',ev=>ev.stopPropagation()));
document.querySelectorAll('[data-review-sec]').forEach(c=>c.addEventListener('change',async()=>{
 const r=await pact('review',{section:c.dataset.reviewSec,on:c.checked});if(!r.ok){say(r.error||'Not saved');c.checked=!c.checked;return}
 location.reload()}));
document.querySelectorAll('[data-save-ask]').forEach(b=>b.addEventListener('click',async()=>{
 const chosen=[...document.querySelectorAll('[data-ask]:checked')].map(x=>x.value);const r=await pact('ask',{chosen});
 say(r.ok?'Saved - they are on your day-of page':(r.error||'Not saved'));if(r.ok)location.reload()}));
"""

HUB_JS = r"""
document.querySelectorAll('[data-hub-build]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;b.textContent='Starting…';
 const r=await fetch('/prep/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},
  body:JSON.stringify({action:'build',key:b.dataset.hubBuild})}).then(r=>r.json()).catch(()=>({ok:false}));
 if(!r.ok){b.disabled=false;b.textContent='Start prep';if(window.toast)toast(r.error||'Could not start');return}
 if(window.toast)toast('Your AI is writing the pack…');setTimeout(()=>location.reload(),1500)}));
"""

PRACTICE_JS = r"""
const PR=JSON.parse(document.getElementById('prdata').textContent);let qi=PR.q,t0=null,tick=null;
const $=id=>document.getElementById(id),say=t=>{if(window.toast)toast(t)};
function stars(n){return '★'.repeat(n)+'☆'.repeat(5-n)}
function fbHtml(a){const d=document.createElement('div');
 const row=(k,v)=>{const p=document.createElement('div');const b=document.createElement('b');b.textContent=k+': ';p.append(b,document.createTextNode(v||''));return p};
 const s=document.createElement('div');s.className='score';s.textContent=a.score+'/5';const st=document.createElement('span');st.className='stars';st.textContent=stars(a.score);s.append(st);
 d.append(s,row('Structure',a.structure),row('Specifics',a.specifics),row('Length',a.length),row('One improvement',a.improvement));
 if(a.method==='rules'){const h=document.createElement('div');h.className='hint';h.textContent='Scored by simple rules - set up an AI for richer feedback.';d.append(h)}
 return d}
function list(){const nav=$('pr-list');nav.replaceChildren();PR.questions.forEach((q,i)=>{const a=document.createElement('a');a.href='?q='+i;
 a.className=i===qi?'on':'';const sc=document.createElement('span');const at=PR.attempts[String(i)];
 sc.className='sc'+(at?(at.score<=2?' w':at.score>=4?' g':''):'');sc.textContent=at?at.score+'/5':'—';
 const tx=document.createElement('span');tx.textContent=q;a.append(sc,tx);
 a.addEventListener('click',ev=>{ev.preventDefault();show(i)});nav.append(a)})}
const drafts={};
function show(i){if($('pr-a')&&typeof qi==='number')drafts[String(qi)]=$('pr-a').value;
 qi=Math.max(0,Math.min(PR.questions.length-1,i));$('pr-q').textContent=PR.questions[qi];
 $('pr-n').textContent='Question '+(qi+1)+' of '+PR.questions.length;const at=PR.attempts[String(qi)];
 $('pr-a').value=Object.prototype.hasOwnProperty.call(drafts,String(qi))?drafts[String(qi)]:(at?at.answer:'');const fb=$('pr-fb');fb.replaceChildren();fb.hidden=!at;if(at)fb.append(fbHtml(at));
 history.replaceState(null,'','?q='+qi);resetTimer();list()}
function resetTimer(){clearInterval(tick);tick=null;t0=null;$('pr-timer').textContent='0:00'}
function startTimer(){if(!$('pr-usetimer').checked||tick)return;t0=Date.now();tick=setInterval(()=>{const s=Math.floor((Date.now()-t0)/1000);
 $('pr-timer').textContent=Math.floor(s/60)+':'+String(s%60).padStart(2,'0')},500)}
$('pr-usetimer').addEventListener('change',()=>{$('pr-timer').hidden=!$('pr-usetimer').checked;resetTimer()});
$('pr-a').addEventListener('input',startTimer);
document.querySelector('[data-prev]').addEventListener('click',()=>show(qi-1));
document.querySelector('[data-next]').addEventListener('click',()=>show(qi+1));
document.querySelector('[data-retry]').addEventListener('click',()=>{$('pr-a').value='';$('pr-fb').hidden=true;resetTimer();$('pr-a').focus()});
document.querySelector('[data-score]').addEventListener('click',async ev=>{const b=ev.currentTarget;const a=$('pr-a').value.trim();
 if(!a){say('Write (or dictate) your answer first');return}b.disabled=true;b.textContent='Scoring…';
 const secs=t0?Math.round((Date.now()-t0)/1000):null;
 const r=await fetch('/prep/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},
  body:JSON.stringify({action:'practice',key:PR.key,qi,answer:a,seconds:secs})}).then(r=>r.json()).catch(()=>({ok:false,error:'no response'}));
 b.disabled=false;b.textContent='Get feedback';clearInterval(tick);tick=null;
 if(!r.ok){say(r.error||'Could not score that');return}
 PR.attempts[String(qi)]=r.attempt;const fb=$('pr-fb');fb.replaceChildren(fbHtml(r.attempt));fb.hidden=false;list();
 const p=r.progress;$('pr-prog').textContent=p.done+' of '+p.total+' answered'+(p.avg?' · average '+p.avg+'/5':'')});
show(qi);
"""


def _blob(key, building):
    return json.dumps({"key": key, "building": bool(building)}).replace("</", "<\\/")


JS = r"""
const PP=JSON.parse(document.getElementById('ppdata').textContent);
async function pact(action,payload){const r=await fetch('/prep/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},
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
 else say('Ask AI is off here - use: legwork mock in a terminal')}));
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
async function sact(action,payload){try{const r=await fetch('/prep/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},
 body:JSON.stringify(Object.assign({action},payload||{}))});let j={};try{j=await r.json()}catch(e){j={ok:false,error:'HTTP '+r.status}}
 if(!r.ok&&j.ok!==false)j={ok:false,error:'HTTP '+r.status};return j}catch(e){return {ok:false,error:'Connection lost — refresh to check if drafts finished'}}}
const say=t=>{if(window.toast)toast(t);else alert(t)};
document.querySelectorAll('[data-st-build]').forEach(b=>b.addEventListener('click',async()=>{
 const orig=b.textContent;b.disabled=true;const t0=Date.now();
 let tick=setInterval(()=>{b.textContent=`Drafting… (${Math.max(1,Math.round((Date.now()-t0)/1000))}s)`},1000);
 b.textContent='Drafting…';
 const done=(ok,msg)=>{clearInterval(tick);if(ok){if(msg)say(msg);setTimeout(()=>location.reload(),350)}else{say(msg||'Could not draft');b.disabled=false;b.textContent=orig}};
 const r=await sact('stories_build',{background:true});
 if(!r.ok){done(false,r.error);return}
 if(!r.job){done(true,r.drafted?`Drafted ${r.drafted} stories`:'');return}
 for(;;){await new Promise(z=>setTimeout(z,1000));
  let j;try{j=await fetch('/profile/job/'+encodeURIComponent(r.job),{cache:'no-store'}).then(x=>x.json())}catch(e){done(false,'Lost connection while drafting — refresh to check drafts');return}
  if(j.state==='running'){const s=Math.max(1,Math.round((Date.now()-t0)/1000));b.textContent=(j.step||'Drafting…')+` (${s}s)`;continue}
  if(j.state==='done'){const res=j.result||{};done(true,`Drafted ${res.drafted||0} stories (${res.method||'ready'})`);return}
  done(false,j.error||'Could not draft stories');return}
}));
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
        if act == "review":
            from . import prep_workspace as pw
            pw.review_section(key, str(data.get("section") or ""), bool(data.get("on", True)))
            return 200, {"ok": True}
        if act == "ask":
            from . import prep_workspace as pw
            chosen = data.get("chosen") if isinstance(data.get("chosen"), list) else []
            p = pw.choose_ask(key, chosen)
            return 200, {"ok": True, "chosen": p.get("ask_chosen")}
        if act == "practice":
            from . import prep_workspace as pw
            _, prov = ip.pick_provider()
            secs = data.get("seconds")
            att = pw.practise(key, int(data.get("qi") or 0), str(data.get("answer") or ""), provider=prov,
                              seconds=secs if isinstance(secs, (int, float)) else None)
            return 200, {"ok": True, "attempt": {k: att.get(k) for k in ("score", "structure", "specifics", "length",
                                                                          "improvement", "answer", "method")},
                         "progress": pw.progress(ip.load_pack(key))}
        if act == "mock_start":
            return 200, {"ok": True, "conv_id": ip.start_mock_conv(key)}
        if act == "after":
            _, prov = ip.pick_provider()
            res = ip.after_interview(key, str(data.get("how") or "ok"), data.get("notes") or "", data.get("date") or None,
                                     data.get("next_stage") or None, data.get("interviewer") or "", data.get("email") or "",
                                     provider=prov)
            return 200, {"ok": True, "follow_up": res["after"]["follow_up"]}
    except (ValueError, TypeError) as ex:
        return 400, {"ok": False, "error": str(ex)}
    return 400, {"ok": False, "error": "unknown action"}


def _stories_action(act, data) -> tuple[int, dict]:
    if act == "stories_build":
        if data.get("background"):
            from . import profile
            who, prov = ip.pick_provider()

            def work(step):
                step(f"Drafting with {who}…" if prov is not None else "Drafting from CV facts…")
                res = stories.build(provider=prov, log=lambda *a, **k: None)
                if res.get("error"):
                    raise ValueError(res["error"])
                step("Saving grounded drafts…")
                stories.save_drafts(res["stories"])
                return {"drafted": len(res["stories"]), "flagged": res["flagged"], "method": res.get("method", "rules")}

            return 200, {"ok": True, "job": profile.job_start("stories_build", work)}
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
