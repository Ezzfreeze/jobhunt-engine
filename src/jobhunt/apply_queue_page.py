"""Dashboard pieces for the apply queue: the "Ready to apply" block on Today and the star on job rows.

Nothing here submits anything. "Apply hand-off" is the existing Apply button (your AI fills the form up to
Review); "Mark applied" only records that the person pressed Submit themselves.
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
.btn.queuebtn.on{background:var(--gray-200);color:var(--blue-900)}
.btn.queuebtn.on svg{fill:currentColor}
"""

JS = r"""
(()=>{const host=document.getElementById('aq-ready');if(!host)return;
const post=(data)=>fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}).then(r=>r.json());
let timer=null;
function load(){fetch('/apply-queue/section',{cache:'no-store'}).then(r=>r.text()).then(h=>{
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
if(host.querySelector('[data-busy="1"]'))timer=setTimeout(load,3000)})();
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
        btns.append(btn("applied", "Mark applied"))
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
    """The inner list (also served at /apply-queue/section for live updates)."""
    try:
        items = apply_queue.list_queue(c=c)
    except Exception:
        items = []
    inner = "".join(_item(i) for i in items)
    return f'<div class="aq-inner">{inner}</div>'


def section(c=None) -> str:
    """The whole 'Ready to apply' block for the Today page, with its own style and script."""
    frag = fragment(c=c)
    empty = "<div class=\"aq-inner\"></div>" == frag
    return (f'<style>{CSS}</style><div id="aq-ready"{" hidden" if empty else ""}>'
            f'<div class="jh-line"><h2>Ready to apply</h2><span class="aq-meta">Check it, then press Submit yourself</span></div>'
            f'<div class="jh-box">{frag}</div></div><script>{JS}</script>')


def render_queueslot(jid: str, state: str | None) -> str:
    """The star button on a job row / Discover card."""
    on = state in apply_queue.ACTIVE
    tip = {"queued": "Queued - click to remove", "preparing": "Preparing your CV, letter and answers - click to remove",
           "ready": "Ready to apply (see Today) - click to remove", "failed": "Preparation failed - see Today"}.get(
        state, "Queue: prepare the CV, cover letter and answers in the background")
    return (f'<button class="btn xs icon ghost queuebtn{" on" if on else ""}" data-job="{e(jid)}" '
            f'data-queued="{1 if on else 0}" title="{e(tip)}" aria-pressed="{"true" if on else "false"}">{STAR}</button>')
