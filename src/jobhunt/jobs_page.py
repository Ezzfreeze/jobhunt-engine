"""Jobs page (/): open roles to act on + every application, in the shared shell (ui.py).

Keeps the live hooks the app relies on: .cvslot[data-job] / .applyslot[data-job] are re-rendered
from /state every 4s, and .draftcv / .applybtn post draft_cv / apply tasks to /action.
"""
import datetime as dt
import html
import re

from . import ui
from .ui import e
from . import report as rp

SRC = {"indeed-browser": "Indeed", "indeed": "Indeed", "reed": "Reed", "linkedin": "LinkedIn", "linkedin-alert": "LinkedIn alert",
       "email-alert": "Email alert", "adzuna": "Adzuna", "websearch": "Web search"}
FRESH = {"indeed-browser", "indeed", "reed", "linkedin", "linkedin-alert", "email-alert", "adzuna"}
DOC = '<svg viewBox="0 0 16 16"><path d="M4 2.5h5.5L12 5v8.5H4z"/><path d="M9.5 2.5V5H12"/></svg>'
SEND = '<svg viewBox="0 0 16 16"><path d="M2.5 8h9M8.5 4.5L12 8l-3.5 3.5"/></svg>'
ASK = ('<svg viewBox="0 0 16 16"><path d="M3 3.5h10a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H7.5L4.5 14v-2.5H3a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1z"/></svg>')
EXT = '<svg viewBox="0 0 16 16"><path d="M6 3.5H3.5v9h9V10M9 3.5h3.5V7M12.5 3.5L7 9"/></svg>'

STAGES = {  # label, kind: live (blue, in flight) / wait (quiet) / closed (dim)
    "offer": ("Offer", "live"), "interview": ("Interview", "live"), "assessment": ("Assessment", "live"),
    "screening": ("Screening", "live"), "prepared": ("Ready to submit", "wait"), "applied": ("Applied", "wait"),
    "rejected": ("Rejected", "closed"), "closed": ("Closed", "closed"), "skipped": ("Skipped", "closed"),
}
ORDER = {"offer": 0, "interview": 1, "assessment": 2, "screening": 3, "prepared": 4, "applied": 5,
         "rejected": 8, "closed": 9, "skipped": 9}


def render_cvslot(jid, st):
    st = st or {}
    if st.get("draft") == "done" and st.get("cv_url"):
        docx = f'<a class="lnk mono" href="{e(st["cv_docx"])}" title="Editable DOCX">docx</a>' if st.get("cv_docx") else ""
        return (f'<a class="btn xs icon ghost done" href="{e(st["cv_url"])}" target="_blank" rel="noopener" title="Tailored CV ready - open it">'
                f'{DOC}</a>')
    if st.get("draft") == "queued":
        return f'<span class="btn xs icon ghost busy" title="Building your CV - a few seconds">{DOC}</span>'
    return f'<button class="btn xs icon ghost draftcv" data-job="{e(jid)}" title="Draft a tailored CV (Claude does it next session)">{DOC}</button>'


def render_apply(jid, st):
    ap = (st or {}).get("apply", "none")
    label = {"applied": "Applied", "prepared": "Ready - you submit", "done": "Prepared", "queued": "Apply queued - your AI starts shortly", "doing": "With your AI - you submit"}.get(ap)
    if label:
        return f'<span class="btn xs icon ghost busy" title="{label}">{SEND}</span>'
    return f'<button class="btn xs icon ghost applybtn" data-job="{e(jid)}" title="Prepare the application - Claude fills it in, you press Submit">{SEND}</button>'


def short_why(reasons):
    """'has documentation, process maps · lacks formal UAT' from the scorer's long reason."""
    r0 = (reasons or [""])[0]
    m = re.search(r"have: (.*?); gaps: (.*?)(?: \(|$)", r0)
    if not m:
        return re.sub(r"^Likelihood \d+% [—-] ", "", r0)[:90]
    have = [x.strip() for x in m.group(1).split(",") if x.strip()][:2]
    gaps = [x.strip() for x in m.group(2).split(",") if x.strip() and x.strip() != "none obvious"][:1]
    out = "has " + ", ".join(have) if have else ""
    if gaps:
        out += (" · " if out else "") + "lacks " + gaps[0]
    return out


def compact_pay(j):
    """£28–35k / £16.15/h / £35k - one format so the column scans."""
    t = (j.get("salary_text") or "")
    m = re.search(r"£\s?(\d+(?:\.\d+)?)\s*(?:an|per|/)\s*h", t, re.I)
    if m:
        return f"£{m.group(1)}/h"
    lo, hi = j.get("salary_min"), j.get("salary_max")
    if not lo and not hi:
        try:
            from .score import parse_salary
            lo, hi = parse_salary(t)
        except Exception:
            lo = hi = None
    k = lambda v: f"{v / 1000:.0f}"
    if lo and hi and int(lo) != int(hi):
        return f"£{k(lo)}–{k(hi)}k"
    if lo or hi:
        return f"£{k(lo or hi)}k"
    return "—"


def _days(iso):
    try:
        return (dt.date.today() - dt.date.fromisoformat(str(iso)[:10])).days
    except Exception:
        return None


def build(scored, prefs, state, apps, today=None, ask_ai=False):
    skipped = [a for a in apps if (a.get("stage") or "").lower() == "skipped"]
    apps = [a for a in apps if (a.get("stage") or "").lower() != "skipped"]   # skipped = never sent
    apps_all = list(apps)
    bar = prefs["report"]["min_score_to_list"]
    listed = [j for j in scored if not j["excluded"] and j["score"] >= bar
              and (j.get("status") or "new") not in rp.HIDDEN_STATUS]
    dream = sum(1 for j in listed if j["track"] == "dream")
    remote = sum(1 for j in listed if j["workstyle"] == "remote")
    top_pay = max((rp._pay_num(j) for j in listed), default=0)

    # ---- open roles: two-line rows (title + company / top reason)
    rows = []
    for j in listed:
        jid = str(j.get("job_id") or "")
        st = state.get(jid, {})
        bd = j.get("breakdown") or {}
        like = bd.get("likelihood")
        src = (j.get("source") or "").lower()
        pay = re.sub(r"\s*(a year|per annum|p\.?a\.?|annually)\b.*$", "", rp._money(j), flags=re.I).strip() or rp._money(j)
        bdt = (f"score {j['score']}: fit {bd.get('fit', 0)}/60 · pay {bd.get('money', 0)}/15 · location {bd.get('location', 0)}/15"
               f" · speed {bd.get('speed', 0)}/5 · track +{bd.get('track_bonus', 0)}")
        full_why = "; ".join((j.get("reasons") or [])[:2])
        why = short_why(j.get("reasons"))
        dupe = st.get("applied_here")
        if dupe:
            why = f"{dupe} other application{'s' if dupe > 1 else ''} at this employer · " + why
        if rp._is_contract(j):
            why = "contract · " + why
        meta = " · ".join(x for x in [e(j.get("company") or "Company n/a"), e(j.get("location") or "—")] if x)
        fade = max(.45, 1 - len(rows) * .08)
        ask = (f'<button class="btn xs icon ghost askrow" data-askjob="{e(jid)}" '
               f'data-label="{e((j.get("title") or "Role") + " @ " + (j.get("company") or "?"))}" '
               f'title="Ask AI about this job" aria-label="Ask AI about this job">{ASK}</button>') if ask_ai else ""
        rows.append(f"""<tr style="--fade:{fade:.2f}" data-job="{e(jid)}" data-track="{j['track']}" data-work="{e(j['workstyle'])}" data-pay="{rp._pay_num(j)}"
 data-fresh="{1 if src in FRESH else 0}" data-q="{e(' '.join(str(j.get(k) or '') for k in ('title', 'company', 'location')).lower())}">
 <td class="r mono" title="{e(bdt)}">{j['score']}</td>
 <td class="role"><div class="trunc"><a class="tt" href="{e(j.get('url') or '#')}" target="_blank" rel="noopener">{e(j.get('title') or 'Role')}</a> <span class="dimmer">{meta}</span></div>
  <div class="sub2 trunc" title="{e(full_why)} (source: {e(SRC.get(src, src or 'seed'))})"><span class="tg">{e(j['workstyle'])}</span><span class="tg">{'Dream' if j['track'] == 'dream' else 'Stop-gap'}</span><span class="whyt">{e(why)}</span></div></td>
 <td class="mono r">{f'{like}%' if like is not None else '<span class="dimmer">—</span>'}</td>
 <td class="r mono" title="{e(pay)}">{e(compact_pay(j))}</td>
 <td class="r"><span class="acts">{ask}<span class="cvslot" data-job="{e(jid)}">{render_cvslot(jid, st)}</span>
  <span class="applyslot" data-job="{e(jid)}">{render_apply(jid, st)}</span>
  <a class="btn xs icon ghost" href="{e(j.get('url') or '#')}" target="_blank" rel="noopener" title="Open the advert">{EXT}</a></span></td></tr>""")

    filters = [("all", "All"), ("dream", "Dream"), ("stopgap", "Stop-gap"), ("remote", "Remote"), ("hybrid", "Hybrid"),
               ("pay", f"£{prefs['salary']['floor'] // 1000}k+"), ("fresh", "Fresh")]
    fhtml = "".join(f'<button class="fbtn{" on" if k == "all" else ""}" data-f="{k}">{l}</button>' for k, l in filters)
    acts_w = 144 if ask_ai else 104   # room for the extra "Ask AI about this job" button
    open_panel = f"""<section class="panel">
 <div class="ph"><h2>Open roles</h2><span class="sub" id="cnt">{len(listed)} above the bar ({bar}+)</span>
  <div class="tools"><input id="q" class="search" type="search" placeholder="Search" autocomplete="off"><span class="seg-group fg">{fhtml}</span></div></div>
 <table class="t fixed two jobs"><colgroup><col style="width:80px"><col><col style="width:80px"><col style="width:104px"><col style="width:{acts_w}px"></colgroup>
 <thead><tr><th class="r">Score</th><th>Role · company · why</th><th class="r" title="Chance of an interview, from reading the advert against your CV">Likely</th><th class="r">Pay</th><th class="r" title="draft CV · prepare application · open advert">Actions</th></tr></thead>
 <tbody>{''.join(rows) or '<tr><td colspan=5 class="empty">Nothing above the bar right now - run a harvest from Automations.</td></tr>'}</tbody></table>
 <div class="empty" id="none" hidden>No roles match these filters.</div></section>"""

    # ---- applications
    rank = lambda a: ORDER.get((a.get("stage") or "").lower(), 6)
    apps = (sorted([a for a in apps if rank(a) < 8], key=lambda a: (rank(a), str(a.get("applied_at") or "")[::1]), reverse=False))
    apps = [a for a in apps if rank(a) < 4] + sorted([a for a in apps if rank(a) >= 4], key=lambda a: str(a.get("applied_at") or ""), reverse=True)         + sorted([a for a in apps_all if rank(a) >= 8], key=lambda a: str(a.get("applied_at") or ""), reverse=True)
    live = [a for a in apps if ORDER.get((a.get("stage") or "").lower(), 6) < 4]
    waiting = [a for a in apps if ORDER.get((a.get("stage") or "").lower(), 6) in (4, 5)]
    closed = [a for a in apps if ORDER.get((a.get("stage") or "").lower(), 6) >= 8]
    arows = []
    for k, a in enumerate(apps):
        stg = (a.get("stage") or "").lower()
        lab, kind = STAGES.get(stg, (stg.title() or "?", "wait"))
        stage = (f'<span class="chip c-blue"><i></i>{lab}</span>' if kind == "live" else
                 f'<span class="quiet"><span class="dot" style="background:var(--gray-500)"></span>{lab}</span>')
        d = _days(a.get("applied_at"))
        url = a.get("url") or ""
        title = e(a.get("title") or "Role")
        cls = "tt" if kind == "live" else "tt quietlink"
        link = f'<a class="{cls}" href="{e(url)}" target="_blank" rel="noopener">{title}</a>' if url.startswith("http") else f'<span class="{cls}">{title}</span>'
        age_fade = f' style="opacity:{max(.5, 1 - max(0, k - len(live)) * .05):.2f}"' if kind == "wait" else ""
        quiet_row = (' class="closedrow" hidden' if kind == "closed" else
                     ' class="olderrow" hidden' if kind == "wait" and k >= len(live) + 8 else "")
        arows.append(f'<tr{quiet_row}{age_fade if not quiet_row else ""}><td>{stage}</td><td class="trunc">{link} <span class="dimmer">{e(a.get("company") or "")}</span></td>'
                     f'<td class="r mono dimmer">{e(str(a.get("applied_at") or "")[:10])}</td>'
                     f'<td class="r mono dimmer">{f"{d}d" if d is not None else "—"}</td></tr>')
    apps_panel = f"""<section class="panel">
 <div class="ph"><h2>Applications</h2><span class="sub">{len(apps)} sent{f" · {len(skipped)} skipped, not sent" if skipped else ""}</span>
  <div class="tools"><span class="seg-group"><span><span class="dot" style="background:var(--blue-700)"></span>In progress {len(live)}</span><span>Waiting {len(waiting)}</span><span>Closed {len(closed)}</span></span>
  <a class="lnk" style="font-size:12px" href="/stats">Outcome stats →</a></div></div>
 <table class="t fixed"><colgroup><col style="width:148px"><col><col style="width:112px"><col style="width:72px"></colgroup>
 <thead><tr><th>Stage</th><th>Role · company</th><th class="r">Applied</th><th class="r">Age</th></tr></thead>
 <tbody>{''.join(arows) or '<tr><td colspan=4 class="empty">No applications logged yet</td></tr>'}</tbody></table>
 <div class="pfoot"><button class="fbtn" id="showolder" style="border:0;padding:0">Show {max(0, len(waiting) - 8)} older waiting ▾</button><button class="fbtn" id="showclosed" style="border:0;padding:0">Show {len(closed)} closed ▾</button><span class="keys"><span>Waiting 14d+ with no reply counts as ghosted in Stats</span></span></div></section>"""

    stat = lambda l, v, s: f'<div class="st"><span class="l">{l}</span><span class="v">{v}</span><span class="s">{s}</span></div>'
    strip = ('<div class="strip">' + stat("Open roles", len(listed), f"{dream} dream · {len(listed) - dream} stop-gap")
             + stat("Remote", remote, f"of {len(listed)} open") + stat("Best pay", f"£{top_pay // 1000}k" if top_pay else "—", "low end of range")
             + stat("In progress", len(live), f"{len(waiting)} waiting · {len(closed)} closed") + '</div>')

    body = f"""<div class="head"><div><h1>Jobs</h1>
 <p class="lede">Roles worth applying to today, scored against your CV - and where every application stands.</p></div></div>
{strip}{open_panel}{apps_panel}"""
    script = r"""
(()=>{const rows=[...document.querySelectorAll('table.jobs tbody tr[data-track]')];let f='all';const q=document.getElementById('q');
const floor=""" + str(prefs["salary"]["floor"]) + r""";
function apply(){const s=(q.value||'').toLowerCase();let n=0;rows.forEach(r=>{const d=r.dataset;let ok=!s||d.q.includes(s);
 if(f==='dream')ok=ok&&d.track==='dream';if(f==='stopgap')ok=ok&&d.track!=='dream';if(f==='remote')ok=ok&&d.work==='remote';
 if(f==='hybrid')ok=ok&&d.work==='hybrid';if(f==='pay')ok=ok&&+d.pay>=floor;if(f==='fresh')ok=ok&&d.fresh==='1';
 r.hidden=!ok;if(ok)n++});document.getElementById('none').hidden=n>0||!rows.length;
 document.getElementById('cnt').textContent=n+' of '+rows.length+' shown'}
document.querySelectorAll('.fbtn').forEach(b=>b.addEventListener('click',()=>{document.querySelectorAll('.fbtn').forEach(x=>x.classList.remove('on'));b.classList.add('on');f=b.dataset.f;apply()}));
q.addEventListener('input',apply);
function post(job,action,btn){btn.disabled=true;fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({job_id:job,action})})
 .then(r=>r.json()).then(()=>{toast(action==='draft_cv'?'Building your CV - a few seconds':'Handed to your AI - it prepares the application and stops before Submit');setTimeout(refresh,500)})
 .catch(()=>{btn.disabled=false;toast('Could not queue - is the app running?')})}
document.addEventListener('click',ev=>{const b=ev.target.closest('.draftcv,.applybtn');if(b)post(b.dataset.job,b.classList.contains('draftcv')?'draft_cv':'apply',b)});
function refresh(){fetch('/state',{cache:'no-store'}).then(r=>r.json()).then(m=>{const on=[...document.querySelectorAll('.cvslot[data-job]')].map(x=>x.dataset.job);
 if(on.some(j=>!(j in m))){location.reload();return}
 for(const j in m){const c=document.querySelector('.cvslot[data-job="'+j+'"]');if(c&&c.innerHTML!==m[j].cvslot)c.innerHTML=m[j].cvslot;
 const a=document.querySelector('.applyslot[data-job="'+j+'"]');if(a&&a.innerHTML!==m[j].apply)a.innerHTML=m[j].apply}}).catch(()=>{})}
setInterval(refresh,4000);
(()=>{const jid=new URLSearchParams(location.search).get('job');if(!jid)return;const r=document.querySelector('table.jobs tr[data-job="'+CSS.escape(jid)+'"]');
 if(r){r.classList.add('jh-focus');r.scrollIntoView({block:'center'})}})();
const so=document.getElementById('showolder');if(so)so.addEventListener('click',()=>{const rs=[...document.querySelectorAll('.olderrow')];const show=rs[0]&&rs[0].hidden;rs.forEach(r=>r.hidden=!show);so.textContent=(show?'Hide ':'Show ')+rs.length+' older waiting '+(show?'▴':'▾')});
const sc=document.getElementById('showclosed');if(sc)sc.addEventListener('click',()=>{const rs=[...document.querySelectorAll('.closedrow')];const show=rs[0]&&rs[0].hidden;
 rs.forEach(r=>{r.hidden=!show;r.style.opacity=.5});sc.textContent=(show?'Hide ':'Show ')+rs.length+' closed '+(show?'▴':'▾')});})();"""
    return body, script
