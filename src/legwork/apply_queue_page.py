"""Dashboard pieces for the apply queue and prepared applications awaiting the person's Submit click.

Nothing here submits anything. Legwork prepares the form; the person reviews and presses Submit.
"""
from __future__ import annotations

from . import apply_queue, ui
from .ui import e

STAR = '<svg viewBox="0 0 16 16"><use href="#jh-i-star"/></svg>'

CSS = """
#aq-ready{margin-top:28px}
#aq-ready .jh-line{margin-bottom:10px}
#aq-ready .jh-line h2{display:flex;align-items:baseline;gap:10px}
#aq-ready .aq-count{font:600 13px var(--sans);color:var(--gray-900)}
#aq-ready .aq-item{padding:0 16px;border-top:1px solid var(--gray-300)}
#aq-ready .aq-item:first-child{border-top:0}
#aq-ready .aq-row{display:flex;align-items:center;gap:6px 12px;padding:9px 0;min-width:0}
#aq-ready .aq-title{font-size:14px;font-weight:600;min-width:0;flex:0 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:46%}
#aq-ready .aq-meta{color:var(--gray-900);font-size:13px;min-width:0;flex:1 1 0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#aq-ready .aq-chip{flex:none;display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;padding:2px 10px;border-radius:999px;border:1px solid var(--gray-400,var(--gray-300));color:var(--gray-900);white-space:nowrap}
#aq-ready .aq-chip.ready{color:var(--green-700,#15803d);border-color:currentColor}
#aq-ready .aq-chip.failed{color:var(--red-700,#b91c1c);border-color:currentColor}
#aq-ready .aq-chip.aq-pct{background:var(--gray-200);color:var(--blue-900);border-color:transparent}
#aq-ready .aq-spin{width:10px;height:10px;border-radius:50%;border:2px solid currentColor;border-right-color:transparent;animation:aqspin .8s linear infinite}
@keyframes aqspin{to{transform:rotate(360deg)}}
#aq-ready .aq-review{flex:none;min-height:30px;padding:3px 12px}
#aq-ready .aq-more{padding:2px 0 14px}
#aq-ready .aq-links,#aq-ready .aq-btns{display:flex;flex-wrap:wrap;gap:8px 14px;margin-top:8px;align-items:center}
#aq-ready .aq-note{margin:6px 0 0;font-size:13px;color:var(--gray-900)}
#aq-ready details{margin-top:8px}
#aq-ready summary{cursor:pointer;font-size:13px;font-weight:600;color:var(--blue-900)}
#aq-ready .aq-ans{display:grid;grid-template-columns:1fr auto;gap:4px 12px;padding:8px 0;border-top:1px solid var(--gray-300);align-items:start}
#aq-ready .aq-ans:first-of-type{border-top:0}
#aq-ready .aq-q{font-size:12px;color:var(--gray-900);grid-column:1/-1}
#aq-ready .aq-a{font-size:14px;white-space:pre-wrap}
#aq-ready .aq-a.check{color:var(--amber-700,#b45309)}
#aq-ready:not(.all) .aq-extra{display:none}
#aq-ready .aq-all{margin:0;width:100%;border:0;border-top:1px solid var(--gray-300);border-radius:0;background:none;min-height:36px}
#aq-ready .t-less,#aq-ready.all .t-all{display:none}
#aq-ready.all .t-less{display:inline}
@media (max-width:640px){#aq-ready .aq-row{flex-wrap:wrap}#aq-ready .aq-title{max-width:100%;flex-basis:100%}#aq-ready .aq-meta{flex-basis:100%}}
#ready-submit{margin:22px 0 0}
#ready-submit .jh-line{align-items:baseline;justify-content:space-between;margin-bottom:10px}
#ready-submit .jh-box{border:1px solid var(--gray-300);border-radius:14px;overflow:hidden;background:var(--bg-200)}
/* nothing waiting: the whole block disappears (the notify toggle then lives under the hero summary) */
#ready-submit[data-prepared-count="0"]{display:none}
#ready-submit .rs-item{display:flex;flex-wrap:wrap;align-items:center;gap:4px 14px;padding:10px 16px;border-top:1px solid var(--gray-300)}
#ready-submit .rs-item:first-of-type{border-top:0}
#ready-submit .rs-head{display:flex;flex-wrap:wrap;gap:2px 12px;align-items:baseline;flex:1 1 260px;min-width:0}
#ready-submit .rs-head strong{font-size:15px}
#ready-submit .rs-meta,#ready-submit .rs-wait{color:var(--gray-900);font-size:13px}
#ready-submit .rs-item p{margin:0;font-size:13px;line-height:1.4}
#ready-submit .rs-warn{color:var(--amber-700,#b45309);font-weight:600}
#ready-submit .rs-note{flex-basis:100%;color:var(--gray-900)}
#ready-submit .rs-actions{display:flex;flex-wrap:wrap;gap:8px;margin:0}
#ready-submit .rs-actions .btn{min-height:30px;padding:3px 12px}
#ready-submit .rs-pref{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--gray-900);margin:0}
.hero-notify{display:inline-flex;margin-top:10px}
.hero-notify .rs-pref{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--hero-muted,var(--gray-900));margin:0}
.aq-fill-out{margin-top:10px;font-size:13px;line-height:1.45}
.aq-fill-out:empty{display:none}
#ready-submit .rs-item .aq-fill-out{flex-basis:100%}
.aq-fill-out h4{margin:8px 0 4px;font-size:13px}
.aq-fill-out ul{margin:0;padding-left:18px}
.aq-fill-out .src{color:var(--gray-900);font-size:12px}
.aq-fill-out .remind{font-weight:600;color:var(--green-700,#15803d)}
.btn.queuebtn.on{background:var(--gray-200);color:var(--blue-900)}
.btn.queuebtn.on svg{fill:currentColor}
"""

FILL_JS = r"""
(()=>{if(window.__lwFill)return;window.__lwFill=1;
const tok=()=>(document.querySelector('meta[name="jh-token"]')||{}).content||'';
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
function render(out,r,btn){out.replaceChildren();
 if(!r.ok){out.append(el('p',r.error||'Could not fill the form'));return}
 if(r.host)out.append(el('p','Filling on '+r.host,'host'));
 if(r.no_form){out.append(el('p',r.message||'No form on this page yet'))}
 if((r.filled||[]).length){out.append(el('h4','Filled ('+r.filled.length+')'));const ul=el('ul');
  r.filled.forEach(f=>{const li=el('li');li.append(el('b',f.label+': '),document.createTextNode(f.value+' '),el('span','('+f.source+')','src'));ul.append(li)});out.append(ul)}
 if((r.attached||[]).length){out.append(el('h4','Uploaded'));const ul=el('ul');r.attached.forEach(a=>ul.append(el('li',a.label+': '+a.filename)));out.append(ul)}
 if((r.attach||[]).length){out.append(el('h4','Attach yourself'));const ul=el('ul');r.attach.forEach(a=>ul.append(el('li',a.label+': '+a.path+' ('+a.reason+')')));out.append(ul)}
 if((r.left_for_you||[]).length){out.append(el('h4','Left for you ('+r.left_for_you.length+')'));const ul=el('ul');r.left_for_you.forEach(a=>ul.append(el('li',a.label+' - '+a.reason)));out.append(ul)}
 if(r.note)out.append(el('p',r.note));
 out.append(el('p','Check every field, then press Submit yourself - Legwork never submits.','remind'));
 if(r.tab_id!=null&&btn){btn.dataset.tab=r.tab_id;btn.textContent='Fill this page'}}
document.addEventListener('click',async ev=>{const b=ev.target.closest('[data-fill]');if(!b)return;
 const box=b.closest('.aq-item,.rs-item')||b.parentElement;let out=box.querySelector('.aq-fill-out');
 if(!out){out=el('div',null,'aq-fill-out');box.append(out)}
 b.disabled=true;const old=b.textContent;b.textContent='Filling…';
 try{const body={action:'companion_fill',kind:b.dataset.fillKind,id:b.dataset.fill};if(b.dataset.tab)body.tab_id=Number(b.dataset.tab);
  const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork-Token':tok()},body:JSON.stringify(body)}).then(x=>x.json());
  b.textContent=old;render(out,r,b);if(r.ok&&!r.no_form)toast('Filled - check it and press Submit yourself')}
 catch(e){b.textContent=old;toast('Could not reach the app')}finally{b.disabled=false}})})();
"""

JS = r"""
(()=>{const host=document.getElementById('aq-ready');if(!host)return;
const post=(data)=>fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}).then(r=>r.json());
let timer=null;
function load(){if(!host)return;fetch('/apply-queue/section',{cache:'no-store'}).then(r=>r.text()).then(h=>{
 const t=document.createElement('template');t.innerHTML=h;const inner=t.content.querySelector('.aq-inner');
 const body=host.querySelector('.aq-inner');const next=inner?inner.innerHTML:'';
 if(body&&body.innerHTML!==next&&!host.querySelector('details[open],.aq-item.open'))body.innerHTML=next;
 host.hidden=!next.trim();
 clearTimeout(timer);if(/data-busy="1"/.test(next))timer=setTimeout(load,3000)}).catch(()=>{})}
window.addEventListener('aq-changed',()=>setTimeout(load,300));
host.addEventListener('click',ev=>{
 const tg=ev.target.closest('[data-aq-toggle]');
 if(tg){const item=tg.closest('.aq-item'),more=item&&item.querySelector('.aq-more');if(!more)return;
  const open=more.hidden;more.hidden=!open;item.classList.toggle('open',open);tg.setAttribute('aria-expanded',open);tg.textContent=open?'Hide':'Review';return}
 if(ev.target.closest('[data-aq-all]')){const on=host.classList.toggle('all');ev.target.closest('[data-aq-all]').setAttribute('aria-expanded',on);return}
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
 const toggles=[...document.querySelectorAll('[data-notify]')];toggles.forEach(t=>t.checked=notify);
 const syncHero=n=>{const h=document.getElementById('hero-notify');if(h)h.hidden=Number(n)>0};syncHero(root.dataset.preparedCount);
 toggles.forEach(toggle=>toggle.addEventListener('change',async()=>{notify=toggle.checked;toggles.forEach(t=>t.checked=notify);
  try{localStorage.setItem(key,notify?'1':'0')}catch(e){}
  if(notify&&'Notification'in window&&Notification.permission==='default'){
   try{const p=await Notification.requestPermission();if(p!=='granted'){notify=false;toggles.forEach(t=>t.checked=false);try{localStorage.setItem(key,'0')}catch(e){}}}catch(e){}}
 }));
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
  previous=count;knownIds=freshIds;root.dataset.preparedCount=count;syncHero(count);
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


COMPACT_ROWS = 3


def _item(it: dict, extra: bool = False) -> str:
    jid, st = it["job_id"], it["state"]
    title, company = it.get("title") or "Role", it.get("company") or ""
    from . import score
    role = score.decorate_likelihood(it, is_read=it.get("is_read"))
    likelihood = score.likelihood_label(role.get("likelihood"), role["is_read"], compact=True)
    factors = score.ranking_factors(it)
    factor_text = (f"Ranking factors: fit {factors.get('fit', 0)} · pay {factors.get('money', 0)} · "
                   f"location {factors.get('location', 0)} · speed {factors.get('speed', 0)} · "
                   f"track {factors.get('track_bonus', 0)}")
    if not role["is_read"]:
        factor_text = "Estimated likelihood — advert not read yet. " + factor_text
    chip = {"queued": '<span class="aq-chip" title="Waiting its turn to be prepared"><span class="aq-spin"></span>Waiting to prepare</span>',
            "preparing": '<span class="aq-chip" title="Preparing your CV, letter and answers"><span class="aq-spin"></span>Preparing</span>',
            "ready": '<span class="aq-chip ready" title="Your CV, letter and answers are ready to check">Ready to check</span>',
            "failed": '<span class="aq-chip failed">Could not prepare</span>'}.get(st, "")
    busy = ' data-busy="1"' if st in ("queued", "preparing") else ""
    btn = lambda act, label, cls="btn": f'<button type="button" class="{cls}" data-aq="{act}" data-job="{e(jid)}">{label}</button>'
    out = [f'<div class="aq-item{" aq-extra" if extra else ""}" data-job="{e(jid)}" data-state="{e(st)}"{busy}>'
           f'<div class="aq-row"><b class="aq-title" title="{e(title)}">{e(title)}</b>'
           f'<span class="aq-meta">{e(company)}</span>'
           f'<span class="aq-chip aq-pct" title="{e(factor_text)}">{e(likelihood)}</span>{chip}'
           f'<button type="button" class="btn xs aq-review" data-aq-toggle aria-expanded="false">Review</button></div>'
           f'<div class="aq-more" hidden>']
    if it.get("note"):
        out.append(f'<p class="aq-note">{e(it["note"])}</p>')
    links, btns = [], []
    if st == "ready":
        links.append(f'<a class="jh-link" href="/pdf/{e(jid)}" target="_blank" rel="noopener">CV (PDF)</a>')
        links.append(f'<a class="jh-link" href="/cv/{e(jid)}">CV (DOCX)</a>')
        links.append(f'<a class="jh-link" href="/cover/{e(jid)}">Cover letter</a>')
    advert_url = ui.safe_href(it.get("url"))
    if advert_url:
        links.append(f'<a class="jh-link" href="{advert_url}" target="_blank" rel="noopener">Open advert</a>')
    if links:
        out.append('<div class="aq-links">' + "".join(links) + "</div>")
    if st == "ready" and it.get("answers"):
        rows = []
        for a in it["answers"]:
            cls = "aq-a check" if a.get("check") else "aq-a"
            rows.append(f'<div class="aq-ans"><div class="aq-q">{e(a.get("question"))}</div><div class="{cls}">{e(a.get("answer"))}</div>'
                        f'<button type="button" class="btn xs" data-aq="copy" data-text="{e(a.get("answer"))}">Copy</button></div>')
        out.append(f'<details><summary>Drafted answers ({len(it["answers"])})</summary>{"".join(rows)}</details>')
    last = _last_fill(jid) if st == "ready" else None
    if st == "ready" and companion_connected():
        tab = last.get("tab_id") if last else None
        tab_attr = f' data-tab="{int(tab)}"' if isinstance(tab, int) and not isinstance(tab, bool) else ""
        btns.append(f'<button type="button" class="btn primary" data-fill="{e(jid)}" data-fill-kind="job"{tab_attr} '
                    'title="Legwork fills the form in your browser with your facts and uploads your tailored CV. '
                    'It stops before Submit.">' + ("Fill this page" if tab_attr else "Fill the form in my browser")
                    + '</button>')
    if st == "ready":
        btns.append(f'<button type="button" class="btn applybtn" data-job="{e(jid)}" '
                    f'title="Legwork prepares the form — you review and press Submit yourself">Apply hand-off</button>')
    if st == "failed":
        btns.append(btn("retry", "Retry"))
    if st == "queued":
        btns.append(btn("prepare", "Prepare now"))
    btns.append(btn("remove", "Remove", "btn ghost"))
    out.append('<div class="aq-btns">' + "".join(btns) + "</div>" + fill_result_html(last) + "</div></div>")
    return "".join(out)


def companion_connected() -> bool:
    try:
        from . import browser_bridge
        st = browser_bridge.status()
        return bool(st.get("connected") and not st.get("paused"))
    except Exception:
        return False


def _last_fill(job_id: str) -> dict | None:
    try:
        from . import form_fill
        return form_fill.last_result(job_id)
    except Exception:
        return None


def fill_result_html(res: dict | None) -> str:
    """The last browser fill for a role: what was filled (with sources), uploads, and what is left."""
    if not res or not res.get("ok"):
        return '<div class="aq-fill-out"></div>'
    out = []
    if res.get("host"):
        out.append(f'<p class="host">Filling on {e(res["host"])}</p>')
    if res.get("no_form"):
        out.append(f'<p>{e(res.get("message") or "")}</p>')
    filled = res.get("filled") or []
    if filled:
        out.append(f'<h4>Filled ({len(filled)})</h4><ul>' + "".join(
            f'<li><b>{e(f.get("label"))}:</b> {e(f.get("value"))} <span class="src">({e(f.get("source"))})</span></li>'
            for f in filled) + "</ul>")
    if res.get("attached"):
        out.append("<h4>Uploaded</h4><ul>" + "".join(f'<li>{e(a.get("label"))}: {e(a.get("filename"))}</li>'
                                                    for a in res["attached"]) + "</ul>")
    if res.get("attach"):
        out.append("<h4>Attach yourself</h4><ul>" + "".join(f'<li>{e(a.get("label"))}: {e(a.get("path"))}</li>'
                                                         for a in res["attach"]) + "</ul>")
    left = res.get("left_for_you") or []
    if left:
        out.append(f"<h4>Left for you ({len(left)})</h4><ul>" + "".join(
            f'<li>{e(a.get("label"))} - {e(a.get("reason"))}</li>' for a in left) + "</ul>")
    if out and not res.get("no_form"):
        out.append('<p class="remind">Check every field, then press Submit yourself - Legwork never submits.</p>')
    return '<div class="aq-fill-out">' + "".join(out) + "</div>"


def fragment(c=None) -> str:
    """The apply queue's inner list."""
    try:
        items = apply_queue.list_queue(c=c)
    except Exception:
        items = []
    inner = "".join(_item(i, extra=n >= COMPACT_ROWS) for n, i in enumerate(items))
    if len(items) > COMPACT_ROWS:
        inner += ('<button type="button" class="btn aq-all" data-aq-all aria-expanded="false">'
                  f'<span class="t-all">Show all ({len(items)})</span><span class="t-less">Show fewer</span></button>')
    return f'<div class="aq-inner" data-count="{len(items)}">{inner}</div>'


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
        advert_url = ui.safe_href(app.get("url"))
        if advert_url:
            parts.append(f'<a class="btn" href="{advert_url}" target="_blank" rel="noopener">Open</a>')
        jid = str(app.get("job_id") or "")
        if jid:
            if companion_connected():
                last = _last_fill(jid) or {}
                tab = last.get("tab_id")
                tab_attr = f' data-tab="{int(tab)}"' if isinstance(tab, int) and not isinstance(tab, bool) else ""
                parts.append(f'<button type="button" class="btn" data-fill="{int(app["app_id"])}" data-fill-kind="app"{tab_attr} title="After you click '
                             'Next on the form, fill the new page. Legwork stops before Submit.">'
                             + ("Fill this page" if tab_attr else "Fill the form in my browser") + '</button>')
            parts.append(f'<button type="button" class="btn primary" data-ready-action="applied" data-job="{e(jid)}">I submitted it</button>')
            parts.append(f'<button type="button" class="btn ghost" data-ready-action="not_applying" data-job="{e(jid)}">Not applying</button>')
        parts.append('</div>' + (fill_result_html(_last_fill(jid)) if jid else '') + '</article>')
        cards.append("".join(parts))
    count = len(apps)
    msg = f'<p class="rs-warn" role="status">{e(waiting)}</p>' if waiting else ""
    items = "".join(cards) or '<div class="aq-empty">No filled forms waiting for you.</div>'
    return (f'<section id="ready-submit" aria-labelledby="ready-submit-title" data-prepared-count="{count}">'
            '<div class="jh-line"><h2 id="ready-submit-title">Ready for you to submit</h2>'
            f'<label class="rs-pref"><input type="checkbox" data-notify> Notify me when a form is ready</label></div>'
            f'{msg}<div class="jh-box">{items}</div></section>')


def live_fragment(c=None) -> str:
    """Live portion of the apply-queue section (without Today cards)."""
    frag = fragment(c=c)
    empty = ' data-count="0"' in frag[:40]
    n = 0 if empty else int(frag.split('data-count="', 1)[1].split('"', 1)[0])
    return (f'<style>{CSS}</style><div id="aq-ready"{" hidden" if empty else ""}>'
            f'<div class="jh-line"><h2>Ready to apply <span class="aq-count">{n}</span></h2>'
            f'<span class="aq-meta">Legwork prepares the form — you review and press Submit yourself.</span></div>'
            f'<div class="jh-box">{frag}</div></div>')


def _fill_script() -> str:
    """The fill button's script reads the page token, so it ships only while the companion is connected."""
    return f"<script>{FILL_JS}</script>" if companion_connected() else ""


def queue_section(c=None) -> str:
    """Just the apply queue (compact rows) plus the page script; Today shows it below Top matches."""
    return f'{live_fragment(c=c)}<script>{JS}</script>{_fill_script()}'


def section(c=None) -> str:
    """The apply queue and prepared-forms blocks for Today."""
    return f'<style>{CSS}</style>{prepared_section(c=c)}{live_fragment(c=c)}<script>{JS}</script>{_fill_script()}'


def render_queueslot(jid: str, state: str | None) -> str:
    """The star button on a job row / Discover card."""
    on = state in apply_queue.ACTIVE
    from . import dispatch
    materials = "prepares a form for you to review and submit" if dispatch.browser_worker_available() else "prepares materials only"
    tip = {"queued": "Queued - click to remove", "preparing": "Preparing your CV, letter and answers - click to remove",
           "ready": "Ready to apply (see Today) - click to remove", "failed": "Preparation failed - see Today"}.get(
        state, f"Queue to apply - prepares CV, cover letter and answers, then {materials}")
    return (f'<button class="btn xs icon ghost queuebtn{" on" if on else ""}" data-job="{e(jid)}" '
            f'data-queued="{1 if on else 0}" title="{e(tip)}" aria-pressed="{"true" if on else "false"}">{STAR}</button>')
