"""Dashboard pieces for the apply queue and prepared applications awaiting the person's Submit click.

Nothing here submits anything. The browser AI fills the form up to Review; the person submits it.
"""
from __future__ import annotations

from . import apply_queue
from .ui import e

STAR = '<svg viewBox="0 0 16 16"><use href="#jh-i-star"/></svg>'

CSS = """
#aq-ready{margin-top:30px}
#aq-ready .aq-item{padding:14px 18px;border-top:1px solid var(--gray-300)}
#aq-ready .aq-item:first-child{border-top:0}
#aq-ready .aq-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
#aq-ready .aq-head b{font-size:15px}
#aq-ready .aq-meta{color:var(--gray-900);font-size:13px}
#aq-ready .aq-chip{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;padding:2px 10px;border-radius:999px;border:1px solid var(--gray-400,var(--gray-300));color:var(--gray-900)}
#aq-ready .aq-chip.ready{color:var(--green-700,#15803d);border-color:currentColor}
#aq-ready .aq-chip.failed{color:var(--red-700,#b91c1c);border-color:currentColor}
#aq-ready .aq-spin{width:10px;height:10px;border-radius:50%;border:2px solid currentColor;border-right-color:transparent;animation:aqspin .8s linear infinite}
@keyframes aqspin{to{transform:rotate(360deg)}}
#aq-ready .aq-links,#aq-ready .aq-btns{display:flex;flex-wrap:wrap;gap:8px 14px;margin-top:10px;align-items:center}
#aq-ready .aq-note{margin:8px 0 0;font-size:13px;color:var(--gray-900)}
#aq-ready details{margin-top:10px}
#aq-ready summary{cursor:pointer;font-size:13px;font-weight:600;color:var(--blue-900)}
#aq-ready .aq-ans{display:grid;grid-template-columns:1fr auto;gap:4px 12px;padding:8px 0;border-top:1px solid var(--gray-300);align-items:start}
#aq-ready .aq-ans:first-of-type{border-top:0}
#aq-ready .aq-q{font-size:12px;color:var(--gray-900);grid-column:1/-1}
#aq-ready .aq-a{font-size:14px;white-space:pre-wrap}
#aq-ready .aq-a.check{color:var(--amber-700,#b45309)}
#ready-submit{margin:0 0 22px}
#ready-submit .jh-line{align-items:baseline;justify-content:space-between;margin-bottom:10px}
#ready-submit .jh-box{border:1px solid var(--gray-300);border-radius:14px;overflow:hidden;background:var(--bg-200)}
#ready-submit .rs-pref{margin:0}
/* nothing waiting: no empty box, just the quiet notify toggle */
#ready-submit[data-prepared-count="0"]{margin-bottom:6px}
#ready-submit[data-prepared-count="0"] h2,#ready-submit[data-prepared-count="0"] .jh-box{display:none}
#ready-submit[data-prepared-count="0"] .jh-line{justify-content:flex-end;margin:0}
#ready-submit[data-prepared-count="0"] .rs-pref{color:var(--gray-900);font-size:12px}
#ready-submit .rs-item{padding:16px 18px;border-top:1px solid var(--gray-300)}
#ready-submit .rs-item:first-of-type{border-top:0}
#ready-submit .rs-head{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:baseline}
#ready-submit .rs-head strong{font-size:16px}
#ready-submit .rs-meta,#ready-submit .rs-wait{color:var(--gray-900);font-size:13px}
#ready-submit .rs-warn{color:var(--amber-700,#b45309);font-weight:600}
#ready-submit .rs-note{margin:7px 0;font-size:13px;color:var(--gray-900)}
#ready-submit .rs-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
#ready-submit .rs-pref{display:flex;align-items:center;gap:8px;font-size:13px;margin:8px 0 12px}
.btn.queuebtn.on{background:var(--gray-200);color:var(--blue-900)}
.btn.queuebtn.on svg{fill:currentColor}
"""

JS = r"""
(()=>{const host=document.getElementById('aq-ready');if(!host)return;
const post=(data)=>fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}).then(r=>r.json());
let timer=null;
function load(){if(!host)return;fetch('/apply-queue/section',{cache:'no-store'}).then(r=>r.text()).then(h=>{
 const t=document.createElement('template');t.innerHTML=h;const inner=t.content.querySelector('.aq-inner');
 const body=host.querySelector('.aq-inner');const next=inner?inner.innerHTML:'';
 if(body&&body.innerHTML!==next&&!host.querySelector('details[open]'))body.innerHTML=next;
 host.hidden=!next.trim();
 clearTimeout(timer);if(/data-busy="1"/.test(next))timer=setTimeout(load,3000)}).catch(()=>{})}
window.addEventListener('aq-changed',()=>setTimeout(load,300));
host.addEventListener('click',ev=>{
 const b=ev.target.closest('[data-aq]');if(!b)return;const job=b.dataset.job,a=b.dataset.aq;
 if(a==='copy'){const txt=b.dataset.text||'';(navigator.clipboard?navigator.clipboard.writeText(txt):Promise.reject()).then(()=>toast('Copied'),()=>toast('Could not copy - select the text instead'));return}
 if(a==='applied'&&!confirm('Confirm you have submitted this application yourself. This only updates your records.'))return;
 if(a==='remove'&&!confirm('Remove this from the queue?'))return;
 b.disabled=true;
 post({action:'apply_queue_'+a,job_id:job}).then(r=>{if(!r.ok)throw Error(r.error||'Could not update');
  toast(a==='applied'?'Recorded as applied':a==='remove'?'Removed from the queue':'Preparing');window.dispatchEvent(new Event('aq-changed'));
  if(a==='applied')setTimeout(()=>location.reload(),600)}).catch(x=>{toast(x.message||'Could not reach the app');b.disabled=false})});
if(host&&host.querySelector('[data-busy="1"]'))timer=setTimeout(load,3000)})();
(()=>{const root=document.getElementById('ready-submit');if(!root)return;
 root.addEventListener('click',async ev=>{const b=ev.target.closest('[data-ready-action]');if(!b)return;
  const action=b.dataset.readyAction;if(action==='applied'&&!confirm('Confirm you have submitted this application yourself. This only updates your records.'))return;
  if(action==='not_applying'&&!confirm('Mark this prepared application as withdrawn? This only updates your records.'))return;
  b.disabled=true;try{const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'apply_queue_'+action,job_id:b.dataset.job})}).then(x=>x.json());
   if(!r.ok)throw Error(r.error||'Could not update');toast(action==='applied'?'Recorded as applied':'Marked as not applying');location.reload();
  }catch(e){toast(e.message||'Could not reach the app');b.disabled=false}
 });
 const key='legwork-prepared-notifications';let notify=false;
 try{notify=localStorage.getItem(key)==='1'}catch(e){}
 const toggle=root.querySelector('[data-notify]');if(toggle)toggle.checked=notify;
 toggle?.addEventListener('change',async()=>{notify=toggle.checked;
  try{localStorage.setItem(key,notify?'1':'0')}catch(e){}
  if(notify&&'Notification'in window&&Notification.permission==='default'){
   try{const p=await Notification.requestPermission();if(p!=='granted'){notify=false;toggle.checked=false;try{localStorage.setItem(key,'0')}catch(e){}}}catch(e){}}
 });
 let previous=Number(root.dataset.preparedCount||0),knownIds=new Set([...root.querySelectorAll('[data-prepared-app]')].map(x=>x.dataset.preparedApp));
 function poll(){fetch('/state',{cache:'no-store'}).then(r=>r.json()).then(s=>{
  const count=Number(s.prepared_count||0),latest=s.latest_prepared;
  document.title=(count?'('+count+') ':'')+'Legwork';
  const nav=document.querySelector('.jh-tabs a[href="/#today"]');
  if(nav){let badge=nav.querySelector('.count');if(count&&!badge){badge=document.createElement('span');badge.className='count warn';badge.title='forms ready for you to submit';nav.append(badge)}if(badge){badge.textContent=count;if(!count)badge.remove()}}
  const freshIds=new Set((s.prepared_ids||[]).map(String));
  const arrived=[...freshIds].find(id=>!knownIds.has(id));
  if(arrived&&notify&&'Notification'in window&&Notification.permission==='granted')
   new Notification('Ready for you to submit',{body:(latest?.company||'')+' · '+(latest?.title||'Application')});
  previous=count;knownIds=freshIds;root.dataset.preparedCount=count;
  fetch('/prepared/section',{cache:'no-store'}).then(r=>r.text()).then(html=>{
   const t=document.createElement('template');t.innerHTML=html;const fresh=t.content.querySelector('#ready-submit');
   const old=root.querySelector('.jh-box'),next=fresh&&fresh.querySelector('.jh-box');if(old&&next)old.innerHTML=next.innerHTML;
   const oldMsg=root.querySelector('.rs-warn[role="status"]'),nextMsg=fresh&&fresh.querySelector('.rs-warn[role="status"]');
   if(nextMsg){if(oldMsg)oldMsg.replaceWith(nextMsg.cloneNode(true));else root.insertBefore(nextMsg.cloneNode(true),old)}else oldMsg?.remove();
  }).catch(()=>{});
 }).catch(()=>{})}
 poll();setInterval(poll,4000);
})();
"""


def _item(it: dict) -> str:
    jid, st = it["job_id"], it["state"]
    title, company = it.get("title") or "Role", it.get("company") or ""
    from . import score
    role = score.decorate_likelihood(it, is_read=it.get("is_read"))
    likelihood = score.likelihood_label(role.get("likelihood"), role["is_read"])
    factors = score.ranking_factors(it)
    factor_text = (f"Ranking factors: fit {factors.get('fit', 0)} · pay {factors.get('money', 0)} · "
                   f"location {factors.get('location', 0)} · speed {factors.get('speed', 0)} · "
                   f"track {factors.get('track_bonus', 0)}")
    if not role["is_read"]:
        factor_text = "Estimated likelihood — advert not read yet. " + factor_text
    chip = {"queued": '<span class="aq-chip"><span class="aq-spin"></span>Waiting to prepare</span>',
            "preparing": '<span class="aq-chip"><span class="aq-spin"></span>Preparing your CV, letter and answers</span>',
            "ready": '<span class="aq-chip ready">Ready to check</span>',
            "failed": '<span class="aq-chip failed">Could not prepare</span>'}.get(st, "")
    busy = ' data-busy="1"' if st in ("queued", "preparing") else ""
    btn = lambda act, label, cls="btn": f'<button type="button" class="{cls}" data-aq="{act}" data-job="{e(jid)}">{label}</button>'
    out = [f'<div class="aq-item" data-job="{e(jid)}"{busy}><div class="aq-head"><b>{e(title)}</b>'
           f'<span class="aq-meta">{e(company)}</span><span class="aq-chip" title="{e(factor_text)}">{e(likelihood)}</span>{chip}</div>']
    if it.get("note"):
        out.append(f'<p class="aq-note">{e(it["note"])}</p>')
    links, btns = [], []
    if st == "ready":
        links.append(f'<a class="jh-link" href="/pdf/{e(jid)}" target="_blank" rel="noopener">CV (PDF)</a>')
        links.append(f'<a class="jh-link" href="/cv/{e(jid)}">CV (DOCX)</a>')
        links.append(f'<a class="jh-link" href="/cover/{e(jid)}">Cover letter</a>')
    if it.get("url"):
        links.append(f'<a class="jh-link" href="{e(it["url"])}" target="_blank" rel="noopener">Open advert</a>')
    if links:
        out.append('<div class="aq-links">' + "".join(links) + "</div>")
    if st == "ready" and it.get("answers"):
        rows = []
        for a in it["answers"]:
            cls = "aq-a check" if a.get("check") else "aq-a"
            rows.append(f'<div class="aq-ans"><div class="aq-q">{e(a.get("question"))}</div><div class="{cls}">{e(a.get("answer"))}</div>'
                        f'<button type="button" class="btn xs" data-aq="copy" data-text="{e(a.get("answer"))}">Copy</button></div>')
        out.append(f'<details><summary>Drafted answers ({len(it["answers"])})</summary>{"".join(rows)}</details>')
    if st == "ready":
        btns.append(f'<button type="button" class="btn applybtn" data-job="{e(jid)}" '
                    f'title="Your AI fills the form up to the Review page - you press Submit">Apply hand-off</button>')
    if st == "failed":
        btns.append(btn("retry", "Retry"))
    if st == "queued":
        btns.append(btn("prepare", "Prepare now"))
    btns.append(btn("remove", "Remove", "btn ghost"))
    out.append('<div class="aq-btns">' + "".join(btns) + "</div></div>")
    return "".join(out)


def fragment(c=None) -> str:
    """The apply queue's inner list."""
    try:
        items = apply_queue.list_queue(c=c)
    except Exception:
        items = []
    inner = "".join(_item(i) for i in items)
    return f'<div class="aq-inner">{inner}</div>'


def _waiting_text(c=None) -> str:
    try:
        from . import dispatch
        status = dispatch.waiting_status(c)
        return status["message"]
    except Exception:
        return ""


def _age(iso: str) -> tuple[str, bool]:
    import datetime as dt
    try:
        started = dt.datetime.fromisoformat(str(iso)[:19])
        minutes = max(0, int((dt.datetime.now() - started).total_seconds() // 60))
    except (TypeError, ValueError):
        minutes = 0
    text = f"{minutes} min" if minutes < 60 else f"{minutes // 60}h {minutes % 60}m"
    return text, minutes >= 15


def _result_note(result: str) -> str:
    text = str(result or "").strip()
    if not text:
        return ""
    text = text.removeprefix("with claude - ").strip()
    if text.startswith("claude attach ") or text.startswith("pid ") or text.startswith("log:"):
        return ""
    return text[:300]


def prepared_section(c=None) -> str:
    """Top-of-Today cards for filled forms awaiting the person's own final click."""
    try:
        apps = apply_queue.prepared_applications(c=c)
    except Exception:
        apps = []
    waiting = _waiting_text(c)
    cards = []
    for app in apps:
        age, warn = _age(app.get("applied_at"))
        site = app.get("method") or "site not recorded"
        note = _result_note(app.get("task_result"))
        warn_html = (' <span class="rs-warn">Some sites log you out - submit soon or refill.</span>' if warn else "")
        parts = [f'<article class="rs-item" data-prepared-app="{int(app["app_id"])}">'
                 f'<div class="rs-head"><strong>{e(app.get("company") or "Company")}</strong>'
                 f'<span class="rs-meta">{e(app.get("title") or "Role")} · {e(site)}</span></div>'
                 f'<p class="rs-wait">Waiting {e(age)}.{warn_html}</p>']
        if note:
            parts.append(f'<p class="rs-note">{e(note)}</p>')
        parts.append('<div class="rs-actions">')
        if str(app.get("url") or "").startswith(("http://", "https://")):
            parts.append(f'<a class="btn" href="{e(app["url"])}" target="_blank" rel="noopener">Open</a>')
        jid = str(app.get("job_id") or "")
        if jid:
            parts.append(f'<button type="button" class="btn primary" data-ready-action="applied" data-job="{e(jid)}">I submitted it</button>')
            parts.append(f'<button type="button" class="btn ghost" data-ready-action="not_applying" data-job="{e(jid)}">Not applying</button>')
        parts.append('</div></article>')
        cards.append("".join(parts))
    count = len(apps)
    msg = f'<p class="rs-warn" role="status">{e(waiting)}</p>' if waiting else ""
    items = "".join(cards) or '<div class="aq-empty">No filled forms waiting for you.</div>'
    return (f'<section id="ready-submit" aria-labelledby="ready-submit-title" data-prepared-count="{count}">'
            '<div class="jh-line"><h2 id="ready-submit-title">Ready for you to submit</h2>'
            '<label class="rs-pref"><input type="checkbox" data-notify> Notify me when a form is ready</label></div>'
            f'{msg}<div class="jh-box">{items}</div></section>')


def live_fragment(c=None) -> str:
    """Live portion of the apply-queue section (without Today cards)."""
    frag = fragment(c=c)
    empty = '<div class="aq-inner"></div>' == frag
    return (f'<style>{CSS}</style><div id="aq-ready"{" hidden" if empty else ""}>'
            f'<div class="jh-line"><h2>Ready to apply</h2><span class="aq-meta">Check materials; the browser fills the form for you to submit</span></div>'
            f'<div class="jh-box">{frag}</div></div>')


def section(c=None) -> str:
    """The apply queue and prepared-forms blocks for Today."""
    return f'<style>{CSS}</style>{prepared_section(c=c)}{live_fragment(c=c)}<script>{JS}</script>'


def render_queueslot(jid: str, state: str | None) -> str:
    """The star button on a job row / Discover card."""
    on = state in apply_queue.ACTIVE
    from . import dispatch
    materials = "fills the form for you to submit" if dispatch.browser_worker_available() else "prepares materials only"
    tip = {"queued": "Queued - click to remove", "preparing": "Preparing your CV, letter and answers - click to remove",
           "ready": "Ready to apply (see Today) - click to remove", "failed": "Preparation failed - see Today"}.get(
        state, f"Queue to apply - prepares CV, cover letter and answers, then {materials}")
    return (f'<button class="btn xs icon ghost queuebtn{" on" if on else ""}" data-job="{e(jid)}" '
            f'data-queued="{1 if on else 0}" title="{e(tip)}" aria-pressed="{"true" if on else "false"}">{STAR}</button>')
