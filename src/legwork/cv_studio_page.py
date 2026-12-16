"""/cv-studio: pick a layout, or design your own by prompting your AI, then save it as a template.

The page wraps the existing template picker (profile_page.build_studio) and adds:
  - "Design with your AI": request box, start-from template, prompt chips, versions, refine, save;
  - "Your designs": rename, duplicate, export, import, delete (with confirm), use.
Setting a design as the default still goes through the picker's Review changes -> confirm flow.
"""
from __future__ import annotations

import html
import json

from . import cv_designs, cv_render, profile, profile_page

e = html.escape
PREVIEW_CSP = ("default-src 'none'; style-src 'unsafe-inline' data:; img-src data: blob:; font-src data:; "
               "base-uri 'none'; form-action 'none'; sandbox")


def _gallery(mine: list[dict]) -> str:
    if not mine:
        return ('<div class="pf-empty" style="padding:16px">No saved designs yet. Describe one above and press '
                '<b>Design it</b>; save the version you like and it appears here and in the layout picker.</div>')
    rows = []
    for t in mine:
        n = e(t["name"])
        rows.append(
            f'<li class="cs-saved" data-name="{n}"><div class="cs-sv-main"><b>{e(t.get("title") or t["name"])}</b>'
            f'<span class="cs-badge {"ok" if t.get("ats_safe") else "warn"}">{"ATS-safe" if t.get("ats_safe") else "designed"}</span>'
            f'<span class="sub">{e(t.get("description") or "")}</span></div>'
            f'<div class="cs-sv-acts"><button class="btn xs" data-cs="use" data-name="{n}">Use</button>'
            f'<button class="btn xs" data-cs="rename" data-name="{n}">Rename</button>'
            f'<button class="btn xs" data-cs="duplicate" data-name="{n}">Duplicate</button>'
            f'<a class="btn xs" href="/cv-studio/export/{n}.json" download>Export</a>'
            f'<button class="btn xs danger" data-cs="delete" data-name="{n}">Delete</button></div></li>')
    return '<ul class="cs-list">' + "".join(rows) + "</ul>"


def build(prefs=None) -> tuple[str, str]:
    body, script = profile_page.build_studio(prefs)
    builtins = [t for t in cv_render.list_templates(include_mine=False)]
    mine = cv_designs.mine()
    starts = "".join(f'<option value="{e(t["name"])}">{e(t.get("title") or t["name"])}</option>' for t in builtins)
    chips = "".join(f'<button type="button" class="cs-chip" data-chip="{e(c)}">{e(c)}</button>' for c in cv_designs.CHIPS)
    try:
        key, _prov = cv_designs.pick_provider()
        who = f"your AI ({e(key)})"
    except Exception:
        who = "your AI"
    panel = (
        f'<section class="panel cs-design" id="design"><div class="ph"><h2>Design with your AI</h2>'
        f'<span class="sub">describe the look - {who} designs it, your CV facts stay exactly as they are</span></div>'
        f'<div class="cs-body"><label class="cs-lab" for="csprompt">What should your CV look like?</label>'
        f'<textarea id="csprompt" class="pf-in" rows="3" maxlength="{cv_designs.MAX_PROMPT}" '
        f'placeholder="e.g. two columns, navy sidebar with skills, compact, serif headings, no photo"></textarea>'
        f'<div class="cs-chips" aria-label="Ideas">{chips}</div>'
        f'<div class="cs-row"><label>Start from <select id="csbase" class="pf-in">{starts}</select></label>'
        f'<button class="btn primary" id="csgo">Design it</button><span class="note" id="csstatus" role="status" aria-live="polite"></span></div>'
        f'<div id="csdraft" hidden></div></div></section>')
    gallery = (f'<section class="panel" id="mine"><div class="ph"><h2>Your designs</h2>'
               f'<span class="sub">{len(mine)} saved</span>'
               f'<label class="btn sm cs-import">Import design<input type="file" id="csimport" accept=".json,application/json" hidden></label>'
               f'</div><div id="csgallery">{_gallery(mine)}</div><div class="pf-diff" id="csconfirm" hidden></div></section>')
    body = body.replace('<div id="cv-workspace">', '<div id="cv-workspace"><div class="cs-left">', 1)
    # AI designer & saved designs sit neatly in the left column alongside Layout & style so the A4 preview starts right at the top
    body = body.replace('<section class="panel canvas">', panel + gallery + '</div><section class="panel canvas">', 1)
    body = body.replace('<p class="lede">Choose a layout and colour scheme for your tailored CVs.</p>',
                        '<p class="lede">Design your CV with your own AI, or pick a ready-made layout. '
                        'Every word still comes from your CV facts.</p>', 1)
    body += f"<style>{CSS}</style>"
    return body, script + JS


CSS = r"""
.cs-design .cs-body{padding:16px;display:grid;gap:10px}.cs-lab{font-weight:600}
.cs-design textarea{width:100%;box-sizing:border-box;resize:vertical;min-height:72px}
.cs-chips{display:flex;flex-wrap:wrap;gap:6px}.cs-chip{font-size:12px;padding:4px 10px;min-height:24px;border-radius:999px;border:1px solid var(--gray-500,#666);background:none;color:inherit;cursor:pointer}
.cs-chip:hover,.cs-chip:focus-visible{border-color:var(--blue-700,#2563eb)}
.cs-row{display:flex;flex-wrap:wrap;align-items:center;gap:10px}.cs-row label{display:flex;align-items:center;gap:6px;white-space:nowrap}
.cs-versions{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.cs-versions button.on{background:var(--blue-700,#2563eb);color:var(--bg-200,#fff);border-color:transparent}
.cs-badge{display:inline-block;font-size:12px;padding:1px 8px;border-radius:999px;border:1px solid currentColor;margin-left:6px}
.cs-badge.ok{color:var(--green-700,#15803d)}.cs-badge.warn{color:var(--amber-700,#b45309)}
.cs-checks{display:flex;flex-wrap:wrap;gap:6px;font-size:12px}.cs-notes{font-size:12px;color:var(--gray-700,#888);margin:0;padding-left:18px}
.cs-list{list-style:none;margin:0;padding:8px 16px 16px;display:grid;gap:8px}
.cs-saved{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;padding:10px 12px;border:1px solid var(--gray-400,#444);border-radius:10px}
.cs-sv-main{display:grid;gap:2px;min-width:0}.cs-sv-main .cs-badge{justify-self:start;margin-left:0}.cs-sv-main .sub{font-size:12px;color:var(--gray-700,#888)}
.cs-sv-acts{display:flex;flex-wrap:wrap;gap:6px}.btn.danger{color:var(--red-700,#b91c1c)}
.cs-import{margin-left:auto;cursor:pointer}.cs-left{display:grid;gap:22px;min-width:0}
.cs-left .cs-saved{flex-direction:column;align-items:stretch}
"""

JS = r"""
(function(){
const $=id=>document.getElementById(id);
async function csact(action,payload){const r=await fetch('/cv-studio/action',{method:'POST',
 headers:{'Content-Type':'application/json','X-JobHunt':'1'},body:JSON.stringify(Object.assign({action},payload||{}))});
 let j={};try{j=await r.json()}catch(e){j={ok:false,error:'no response'}}if(!r.ok&&j.ok!==false)j={ok:false,error:'HTTP '+r.status};return j}
let draft=null;
const status=t=>{$('csstatus').textContent=t||''};
function showPreview(id,n){const f=$('tplprev');if(!f)return;$('tplhint').hidden=true;f.style.opacity='.45';
 fetch('/cv-studio/draft-preview?d='+encodeURIComponent(id)+'&v='+n,{cache:'no-store'}).then(r=>r.ok?r.text():Promise.reject())
 .then(h=>{const tag='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\' data:; img-src data: blob:; font-src data:">';
  f.hidden=false;f.srcdoc=h.includes('<head>')?h.replace('<head>','<head>'+tag):tag+h;f.style.opacity='1';
  $('tplheading').textContent='your design (v'+(n+1)+')'}).catch(()=>{f.style.opacity='1';$('tplheading').textContent='Preview unavailable'})}
function render(d){draft=d;const box=$('csdraft');const now=d.now;if(!now){box.hidden=true;return}
 const vers=d.versions.map(v=>`<button class="btn xs ${v.n===d.current?'on':''}" data-csv="${v.n}" title="${esc(v.prompt)}">v${v.n+1}</button>`).join('');
 const checks=now.contrast.map(c=>`<span class="cs-badge ${c.ok?'ok':'warn'}" title="palette contrast ${c.ratio}:1 (AA needs 4.5)">${esc(c.label)} ${c.ok?'✓':'✗'} ${c.ratio}</span>`).join('');
 const notes=(now.notes||[]).length?'<details><summary>'+now.notes.length+' bit(s) of the AI\'s CSS were removed for safety</summary><ul class="cs-notes">'+now.notes.map(n=>'<li>'+esc(n)+'</li>').join('')+'</ul></details>':'';
 box.innerHTML=`<div class="cs-row"><b>${esc(now.name)}</b><span class="cs-badge ${now.ats_safe?'ok':'warn'}">${now.ats_safe?'ATS-safe':'not ATS-safe (multi-column)'}</span>
  <span class="sub">${esc(now.summary)}</span></div>
  <div class="cs-versions"><span class="sub">Versions</span>${vers}</div><div class="cs-checks">${checks}</div>${notes}
  <label class="cs-lab" for="csrefine">Refine it</label><textarea id="csrefine" class="pf-in" rows="2" maxlength="1500" placeholder="e.g. make the sidebar narrower and the headings teal"></textarea>
  <div class="cs-row"><button class="btn" id="csrefinego">Refine</button>
  <label>Name <input id="cstitle" class="pf-in" maxlength="40" value="${esc(now.name)}"></label><button class="btn primary" id="cssave">Save design</button></div>`;
 box.hidden=false;showPreview(d.id,d.current)}
async function runJob(action,payload){const go=$('csgo');go.disabled=true;status('Starting…');
 try{const r=await csact(action,payload);if(!r.ok){status('');toast((r.problems||[r.error]).join(' · '));return}
  for(;;){await new Promise(z=>setTimeout(z,1200));
   const j=await fetch('/profile/job/'+r.job,{cache:'no-store'}).then(x=>x.json()).catch(()=>({state:'failed',error:'lost connection'}));
   if(j.state==='running'){status(j.step||'Designing…');continue}
   if(j.state==='done'){status('');render(j.result)}else{status('');toast(j.error||'The design failed')}break}}
 finally{go.disabled=false}}
document.addEventListener('click',async ev=>{
 const chip=ev.target.closest('[data-chip]');if(chip){const t=$('csprompt');t.value=(t.value?t.value.trim()+', ':'')+chip.dataset.chip.toLowerCase();t.focus();return}
 if(ev.target.closest('#csgo')){const p=$('csprompt').value.trim();if(!p){toast('Describe the design you want first');return}
  return runJob('design',{prompt:p,base:$('csbase').value})}
 if(ev.target.closest('#csrefinego')&&draft){const p=$('csrefine').value.trim();if(!p){toast('Say what to change');return}return runJob('refine',{draft:draft.id,prompt:p})}
 const v=ev.target.closest('[data-csv]');if(v&&draft){const r=await csact('version',{draft:draft.id,n:+v.dataset.csv});if(r.ok)render(r.draft);else toast(r.error);return}
 if(ev.target.closest('#cssave')&&draft){const r=await csact('save',{draft:draft.id,title:$('cstitle').value});
  if(!r.ok){toast((r.problems||[r.error]).join(' · '));return}toast('Saved as a template - pick it below or under Layout');setTimeout(()=>location.reload(),600);return}
 const b=ev.target.closest('[data-cs]');if(!b)return;const name=b.dataset.name,act=b.dataset.cs;
 if(act==='use'){const t=document.querySelector('[data-tpl="'+CSS.escape(name)+'"]');if(t){t.click();t.scrollIntoView({block:'center'});toast('Selected - press Review changes to make it your default')}return}
 if(act==='rename'){const li=b.closest('li');const cur=li.querySelector('b').textContent;
  $('csconfirm').innerHTML=`<div class="pf-acts"><label>New name <input id="csnewname" class="pf-in" maxlength="40" value="${esc(cur)}"></label>
   <button class="btn sm" data-cancel="csconfirm">Cancel</button><button class="btn sm primary" id="csrenameok" data-name="${esc(name)}">Rename</button></div>`;$('csconfirm').hidden=false;$('csnewname').focus();return}
 if(act==='duplicate'){const r=await csact('duplicate',{name});if(!r.ok){toast(r.error);return}toast('Duplicated');setTimeout(()=>location.reload(),400);return}
 if(act==='delete'){$('csconfirm').innerHTML=`<div class="pf-acts"><span class="note">Delete this design? CVs already built keep their look; this can't be undone.</span>
   <button class="btn sm" data-cancel="csconfirm">Cancel</button><button class="btn sm danger" id="csdelok" data-name="${esc(name)}">Delete</button></div>`;$('csconfirm').hidden=false;return}
});
document.addEventListener('click',async ev=>{
 const rn=ev.target.closest('#csrenameok');if(rn){const r=await csact('rename',{name:rn.dataset.name,title:$('csnewname').value});if(!r.ok){toast(r.error);return}location.reload();return}
 const dl=ev.target.closest('#csdelok');if(dl){const r=await csact('delete',{name:dl.dataset.name,confirm:true});if(!r.ok){toast(r.error);return}toast('Deleted');setTimeout(()=>location.reload(),400)}});
const imp=$('csimport');if(imp)imp.addEventListener('change',async()=>{const f=imp.files[0];if(!f)return;if(f.size>65536){toast('That file is too big');return}
 const r=await csact('import',{bundle:await f.text()});if(!r.ok){toast((r.problems||[r.error]).join(' · '));return}toast('Imported');setTimeout(()=>location.reload(),400)});
})();
"""


# ------------------------------------------------------------------ actions
def handle_action(data: dict) -> tuple[int, dict]:
    """POST /cv-studio/action. Returns (status, json). Same-origin + X-JobHunt are checked by the caller."""
    act = data.get("action")
    try:
        if act in ("design", "refine"):
            prompt = str(data.get("prompt") or "")
            if not prompt.strip():
                return 400, {"ok": False, "error": "describe the design you want first"}
            if len(prompt) > cv_designs.MAX_PROMPT:
                return 400, {"ok": False, "error": f"keep it under {cv_designs.MAX_PROMPT} characters"}
            if act == "design":
                base = str(data.get("base") or "classic")
                cv_render.get_template(base)   # validates the name
                job = profile.start_job("cv_design", lambda progress: cv_designs.design(prompt, base, progress=progress))
            else:
                did = str(data.get("draft") or "")
                cv_designs.load_draft(did)
                job = profile.start_job("cv_design", lambda progress: cv_designs.design(prompt, draft_id=did,
                                                                                        progress=progress))
            _log("design started")
            return 200, {"ok": True, "job": job}
        if act == "version":
            return 200, {"ok": True, "draft": cv_designs.set_version(str(data.get("draft") or ""), data.get("n"))}
        if act == "save":
            name = cv_designs.save(str(data.get("draft") or ""), str(data.get("title") or ""))
            _log(f"saved design {name}")
            return 200, {"ok": True, "name": name}
        if act == "rename":
            return 200, {"ok": True, **cv_designs.rename(str(data.get("name") or ""), str(data.get("title") or ""))}
        if act == "duplicate":
            return 200, {"ok": True, "name": cv_designs.duplicate(str(data.get("name") or ""))}
        if act == "delete":
            return 200, {"ok": True, **cv_designs.delete(str(data.get("name") or ""), data.get("confirm") is True)}
        if act == "import":
            bundle = data.get("bundle")
            if not isinstance(bundle, str):
                return 400, {"ok": False, "error": "expected the design file's text"}
            name = cv_designs.import_design(bundle)
            _log(f"imported design {name}")
            return 200, {"ok": True, "name": name}
    except cv_designs.DesignError as ex:
        return 400, {"ok": False, "error": "; ".join(ex.problems), "problems": ex.problems}
    except ValueError as ex:
        return 400, {"ok": False, "error": str(ex)}
    return 400, {"ok": False, "error": "unknown action"}


def _log(note: str):
    try:
        from . import automation
        automation.log_run(automation.conn(), "cv_design", 1, None, note[:160], "ok", "dashboard")
    except Exception:
        pass


def preview_response(query: dict) -> tuple[int, str]:
    did = (query.get("d") or [""])[0]
    try:
        n = int((query.get("v") or ["-1"])[0])
        d = cv_designs.load_draft(did)
        n = d["current"] if n < 0 else n
        return 200, cv_designs.preview_draft(did, n)
    except (ValueError, IndexError):
        return 404, "No such design draft"


def export_response(name: str) -> tuple[int, str]:
    try:
        return 200, json.dumps(cv_designs.export(name), indent=1, ensure_ascii=False)
    except ValueError as ex:
        return 404, str(ex)
