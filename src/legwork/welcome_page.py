"""A resumable, local-first browser wizard for a new Legwork profile."""
from __future__ import annotations

import copy
import json
import re
import secrets
import shutil
import threading
from pathlib import Path
from typing import Any

from . import ai_detect, ai_routing, paths, profile, wizard
from .ui import e

DRAFT_NAME = "welcome_draft.json"
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_STEP_FIELDS = frozenset({
    "name", "email", "town", "radius", "remote_ok", "main_family", "stopgap_family", "main_titles",
    "stopgap_titles", "title_exclude", "employer_exclude", "sector_exclude", "ai_choice", "api_provider",
    "api_model", "api_base_url", "api_key_env", "alerts_email", "salary_floor", "provider", "browser_companion",
})


def draft_path() -> Path:
    return paths.data_dir() / DRAFT_NAME


def load_draft() -> dict[str, Any]:
    try:
        data = json.loads(draft_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"step": 1, "answers": {}}
    if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
        return {"step": 1, "answers": {}}
    try:
        step = int(data.get("step") or 1)
    except (TypeError, ValueError):
        step = 1
    return {"step": max(1, min(7, step)), "answers": _safe_answers(data["answers"])}


def _safe_answers(answers: dict[str, Any]) -> dict[str, Any]:
    """Keep only wizard settings; never persist transient credentials or arbitrary request data."""
    safe = {}
    for key in _STEP_FIELDS:
        if key in answers:
            value = answers[key]
            if key in {"title_exclude", "employer_exclude", "sector_exclude"}:
                safe[key] = value[:100] if isinstance(value, list) else str(value)[:4000]
            elif key in {"main_titles", "stopgap_titles"}:
                safe[key] = _list(value)[:40]
            elif key == "browser_companion":
                safe[key] = bool(value)
            elif isinstance(value, (str, int, float, bool)) or value is None:
                safe[key] = value
    return safe


def _list(value) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value or "").replace(";", ",").split(",") if item.strip()]


def _clean_blocklist(value, kind: str) -> list[str]:
    from . import profile as profile_mod
    items = _list(value)
    if kind == "title":
        return list(dict.fromkeys(profile_mod._clean_title_block(item) for item in items))
    if kind == "employer":
        return [item.lower() for item in profile_mod._clean_list(items, max_items=100, max_len=80)]
    return [item.lower() for item in profile_mod._clean_list(items, max_items=100, max_len=40)]


def _validate_api(answers: dict[str, Any], *, require_key: bool = True) -> list[str]:
    errors = []
    try:
        ai_routing.validate_spec({
            "provider": str(answers.get("api_provider") or "openai-compat"),
            "model": str(answers.get("api_model") or ""),
            "base_url": str(answers.get("api_base_url") or ""),
            "api_key_env": str(answers.get("api_key_env") or "OPENAI_API_KEY"),
        })
    except ValueError as exc:
        errors.append(str(exc))
    if require_key and not str(answers.get("api_key") or "").strip() and not ai_routing.env_key_status(
            str(answers.get("api_key_env") or "OPENAI_API_KEY"))['set']:
        errors.append("enter an API key or set the chosen environment variable first")
    return errors


def validate_step(step: int, answers: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Return errors and the normalized data for one browser wizard step."""
    data = dict(answers or {})
    errors: list[str] = []
    if step == 1:
        data["name"] = str(data.get("name") or "").strip()[:120]
        data["email"] = str(data.get("email") or "").strip()[:254]
        data["town"] = str(data.get("town") or "").strip()[:120]
        if not data["name"]:
            errors.append("name is required")
        if not data["town"]:
            errors.append("town or postcode is required")
        if data["email"] and not EMAIL_RE.fullmatch(data["email"]):
            errors.append("enter a valid email address")
        try:
            radius = int(data.get("radius", 25))
            if not 5 <= radius <= 150:
                raise ValueError
            data["radius"] = radius
        except (TypeError, ValueError):
            errors.append("radius must be between 5 and 150 miles")
        data["remote_ok"] = data.get("remote_ok") is True or str(data.get("remote_ok", "")).lower() in ("true", "1", "yes", "on")
    elif step == 2:
        for key in ("main_family", "stopgap_family"):
            family = str(data.get(key) or "")
            if family not in wizard.FAMILIES and family != "custom":
                errors.append(f"choose a valid {key.replace('_', ' ')}")
        for key, family_key in (("main_titles", "main_family"), ("stopgap_titles", "stopgap_family")):
            titles = _list(data.get(key))
            if len(titles) > 40 or any(len(title) > 80 for title in titles):
                errors.append("job titles must be at most 40 items of 80 characters")
            if data.get(family_key) == "custom" and not titles:
                errors.append("add at least one title for a custom role family")
            data[key] = titles
    elif step == 3:
        for key, kind in (("title_exclude", "title"), ("employer_exclude", "employer"),
                          ("sector_exclude", "sector")):
            try:
                data[key] = _clean_blocklist(data.get(key), kind)
            except ValueError as exc:
                errors.append(str(exc))
    elif step == 5:
        choice = str(data.get("ai_choice") or "none")
        if choice not in {"none", "local", "api"}:
            errors.append("choose a supported AI option")
        if choice == "local":
            provider = str(data.get("provider") or "")
            if provider not in {"claude", "codex"}:
                errors.append("choose Claude Code or Codex CLI")
            elif not shutil.which(provider):
                errors.append(f"{provider} was not found on PATH")
        if choice == "api":
            errors.extend(_validate_api(data, require_key=False))
    elif step == 6:
        value = str(data.get("alerts_email") or "").strip()
        if value and not EMAIL_RE.fullmatch(value):
            errors.append("enter a valid email address or leave this blank")
        data["alerts_email"] = value
    elif step not in (4, 7):
        errors.append("unknown wizard step")
    return errors, data


def _family_options(selected: str) -> str:
    parts = []
    for key, family in wizard.FAMILIES.items():
        parts.append(f'<option value="{e(key)}"{" selected" if key == selected else ""}>{e(family["label"])}</option>')
    parts.append(f'<option value="custom"{" selected" if selected == "custom" else ""}>Custom titles</option>')
    return "".join(parts)


def _current_titles(family: str, value) -> list[str]:
    titles = _list(value)
    if not titles and family in wizard.FAMILIES:
        titles = list(wizard.FAMILIES[family]["titles"])
    return titles


def _ai_options() -> str:
    found = []
    for name, label in (("claude", "Claude Code"), ("codex", "Codex CLI")):
        if shutil.which(name):
            found.append(f'<option value="{name}">{label} found on this computer</option>')
    return "".join(found)


def _browser_companion_step() -> str:
    from . import extension_status
    availability = extension_status.extension_status()
    if not availability["available"]:
        return f'<p>{extension_status.COMING_SOON}</p>'
    stores = "".join(
        f'<a class="btn sm" href="{extension_status.safe_store_url(store["url"])}" target="_blank" rel="noopener">Add to {browser.title()}</a>'
        for browser, store in availability["stores"].items() if store.get("url")
    )
    return ('<p>Optionally add the browser companion to read adverts that block a direct read. '
            'Confirm the connection in your browser; Legwork never submits applications.</p>'
            '<div class="welcome-companion">' + stores +
            '<button type="button" class="btn" data-pair-browser>Connect browser companion</button>'
            '<span id="pair-status" role="status">Not connected</span></div>'
            '<p><a href="/automations#browser-companion">More connection options</a></p>')


def render(draft: dict | None = None) -> str:
    draft = draft if isinstance(draft, dict) else load_draft()
    answers = _safe_answers(draft.get("answers") or {})
    family_main = str(answers.get("main_family") or "analyst")
    family_stop = str(answers.get("stopgap_family") or "operations")
    from .profile_page import _chips_input
    chips = _chips_input
    steps = [
        ("You", f'<label>Your name<input name="name" autocomplete="name" value="{e(answers.get("name", ""))}" required></label>'
         f'<label>Email (optional)<input name="email" type="email" autocomplete="email" value="{e(answers.get("email", ""))}"></label>'
         f'<label>Town or postcode<input name="town" autocomplete="postal-code" value="{e(answers.get("town", ""))}" required></label>'
         f'<label>Search radius in miles<input name="radius" type="number" min="5" max="150" value="{e(answers.get("radius", 25))}"></label>'
         f'<label class="check"><input name="remote_ok" type="checkbox" {"checked" if answers.get("remote_ok", True) else ""}> Include remote roles</label>'),
        ("What you want", f'<label>Main track<select name="main_family">{_family_options(family_main)}</select></label>'
         f'<label>Main job titles<input name="main_titles" value="{e(", ".join(_current_titles(family_main, answers.get("main_titles"))))}" placeholder="Edit comma-separated titles"></label>'
         f'<label>Stop-gap track<select name="stopgap_family">{_family_options(family_stop)}</select></label>'
         f'<label>Stop-gap titles<input name="stopgap_titles" value="{e(", ".join(_current_titles(family_stop, answers.get("stopgap_titles"))))}" placeholder="Edit comma-separated titles"></label>'),
        ("Never show me", f'<label>Blocked job titles or phrases{chips("title_exclude", _list(answers.get("title_exclude")), "Add a title or phrase, press Enter")}</label>'
         f'<label>Employers to avoid{chips("employer_exclude", _list(answers.get("employer_exclude")), "Add an employer, press Enter")}</label>'
         f'<label>Sectors or words to avoid{chips("sector_exclude", _list(answers.get("sector_exclude")), "Add a sector, press Enter")}</label>'
         '<p class="hint">Plain phrases only. These filters are saved in your profile and can be changed later.</p>'),
        ("CV", '<p>Your CV is read using the existing grounded CV review. New facts are proposed for your approval; nothing is added without your confirmation.</p>'
         '<label>Choose a CV (.pdf, .docx or .txt)<input id="welcome-cv" type="file" accept=".pdf,.docx,.txt"></label>'
         '<div id="welcome-cv-status" role="status"></div><div id="welcome-cv-changes"></div><a href="/profile#cv">Review CV facts</a>'),
        ("AI", '<label>AI option<select name="ai_choice"><option value="none">No AI for now</option>'
         + _ai_options() + '<option value="api">API key</option></select></label>'
         '<div data-ai-local hidden><label>Local AI tool<select name="provider">' + _ai_options() + '</select></label></div>'
         '<div data-ai-api hidden><label>Provider<select name="api_provider"><option value="openai-compat">OpenAI-compatible API</option><option value="claude-gateway">Claude-compatible gateway</option></select></label>'
         '<label>Model id<input name="api_model" value="" autocomplete="off"></label>'
         '<label>API base URL<input name="api_base_url" type="url" value="https://api.openai.com/v1" autocomplete="off"></label>'
         '<label>Environment variable name<input name="api_key_env" value="OPENAI_API_KEY" autocomplete="off"></label>'
         '<label>API key<input name="api_key" type="password" autocomplete="new-password"></label>'
         '<button type="button" class="btn" data-test-ai>Test provider</button><span id="ai-test-result" role="status"></span>'
         '<p class="hint">The key is sent only to the selected provider test/save operation. It is never written to preferences or the saved draft.</p></div>'),
        ("Job alerts", '<label>Where should optional job-alert emails be addressed?<input name="alerts_email" type="email" autocomplete="email" value="'
         + e(answers.get("alerts_email", "")) + '" placeholder="Leave blank to skip"></label>'
         '<p class="hint">This only prepares links and your local Gmail filter settings. Legwork will not sign in to email or create alerts.</p>'
         '<a href="/alerts-setup">Preview alert searches</a>'),
        ("Browser companion", _browser_companion_step()),
    ]
    try:
        current = max(1, min(len(steps), int(draft.get("step") or 1)))
    except (TypeError, ValueError):
        current = 1
    last = current == len(steps)
    sections = "".join(
        f'<section class="welcome-step" data-step="{i}" aria-label="Step {i}: {e(title)}" {"hidden" if i != current else ""}>'
        f'<h2>{e(title)}</h2>{body}</section>' for i, (title, body) in enumerate(steps, 1))
    dots = "".join(f'<span class="welcome-dot{" active" if i == current else ""}" data-dot="{i}" aria-label="Step {i}">{i}</span>'
                   for i in range(1, 8))
    from . import extension_status
    browser_available = extension_status.extension_status()["available"]
    page_js = JS
    if not browser_available:
        pairing_start = page_js.index(" document.querySelector('[data-pair-browser]')")
        pairing_end = page_js.index("\n})();", pairing_start)
        page_js = page_js[:pairing_start] + page_js[pairing_end:]
    return ('<style>' + CSS + '</style><div class="welcome-wrap"><div class="welcome-head"><div><p class="eyebrow">A calmer start</p>'
            '<h1>Welcome to Legwork</h1><p class="lede">A few choices now; everything stays on this computer.</p></div>'
            '<div class="welcome-progress" aria-label="Setup progress">' + dots + '</div></div>'
            '<div id="welcome-error" class="welcome-error" role="alert" hidden></div><div class="panel welcome-card">'
            + sections + '<div class="welcome-actions"><button type="button" class="btn" id="welcome-back">Back</button>'
            '<a href="/welcome/later" id="welcome-later" class="quiet-link">Finish setup later</a>'
            '<button type="button" class="btn primary" id="welcome-next"' + (' hidden' if last else '') + '>' + ('Finish' if last else 'Next') + '</button>'
            '<button type="button" class="btn primary" id="welcome-finish"' + ('' if last else ' hidden') + '>Finish</button></div>'
            '</div><p class="welcome-privacy">Your profile and CV stay on this computer. Legwork never submits applications.</p>'
            '<script>window.LEGWORK_WELCOME_STEP=' + str(draft.get("step", 1)) + ';window.LEGWORK_WELCOME_ANSWERS='
            + json.dumps(answers, ensure_ascii=False).replace("</", "<\\/") + ';' + page_js + '</script></div>')


CSS = r"""
.welcome-wrap{max-width:900px;margin:30px auto;padding:0 20px}.welcome-head{display:flex;justify-content:space-between;align-items:center;gap:24px;margin-bottom:20px}.welcome-head .eyebrow{color:var(--green-700);text-transform:uppercase;letter-spacing:.13em;font-size:11px;font-weight:600;margin:0 0 8px}.welcome-head h1{font:500 34px/1.1 Georgia,serif;letter-spacing:-.04em}.welcome-card{padding:28px;min-height:370px}.welcome-step h2{font:500 23px Georgia,serif;margin:0 0 20px}.welcome-step{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.welcome-step[hidden]{display:none}.welcome-step label{display:flex;flex-direction:column;gap:6px;font-weight:500}.welcome-step input:not([type=checkbox]),.welcome-step select{height:38px;border:1px solid var(--gray-300);border-radius:6px;background:var(--bg-100);color:var(--gray-1000);padding:0 10px;font:400 14px var(--sans)}.welcome-step input:focus,.welcome-step select:focus{outline:2px solid var(--blue-700)}.welcome-step .check{flex-direction:row;align-items:center}.welcome-step p,.welcome-step a:not(.btn){grid-column:1/-1}.welcome-step .btn{justify-self:start;width:auto}.welcome-companion{grid-column:1/-1;display:flex;flex-wrap:wrap;align-items:center;gap:10px}.welcome-companion #pair-status{font-size:12px;color:var(--gray-700)}.welcome-step .hint,.welcome-privacy{font-size:12px;color:var(--gray-700)}.welcome-progress{display:flex;gap:6px}.welcome-dot{width:27px;height:27px;border:1px solid var(--gray-300);border-radius:50%;display:grid;place-items:center;font:12px var(--mono);color:var(--gray-700)}.welcome-dot.active{background:var(--green-700);border-color:var(--green-700);color:white}.welcome-actions{display:flex;justify-content:flex-end;gap:8px;border-top:1px solid var(--gray-300);padding-top:18px;margin-top:28px}.welcome-actions [hidden]{display:none!important}.welcome-actions #welcome-back{margin-right:auto}#welcome-later{align-self:center;margin-right:auto;color:var(--gray-700);font-size:12px;text-decoration:underline;text-underline-offset:3px}.welcome-error{color:var(--red-700);padding:12px 16px;margin:0 0 12px;border:1px solid var(--red-700);border-radius:6px}.welcome-privacy{text-align:center;margin:16px}.welcome-step [data-chips]{border:1px solid var(--gray-300);border-radius:6px;min-height:38px;padding:4px;display:flex;flex-wrap:wrap;gap:4px}.welcome-step [data-chips] input{border:0!important;min-width:140px;flex:1;background:transparent!important}.welcome-step .chip{background:var(--gray-200);height:auto;padding:4px 8px}.welcome-step .chip button{border:0;background:none;color:inherit;cursor:pointer}@media(max-width:680px){.welcome-wrap{margin:18px auto;padding:0 12px}.welcome-head{align-items:flex-start;flex-direction:column;gap:12px}.welcome-progress{gap:3px}.welcome-card{padding:18px}.welcome-step{grid-template-columns:1fr}.welcome-actions{flex-wrap:wrap}.welcome-actions #welcome-later{flex-basis:100%;order:5;text-align:center;margin:6px 0 0}}
"""


JS = r"""
(()=>{
 const steps=[...document.querySelectorAll('.welcome-step')], dots=[...document.querySelectorAll('[data-dot]')];let current=Math.max(1,Math.min(7,Number(window.LEGWORK_WELCOME_STEP)||1));
 const err=document.getElementById('welcome-error'), back=document.getElementById('welcome-back'), next=document.getElementById('welcome-next'), finish=document.getElementById('welcome-finish');
 const all=()=>{const a={};document.querySelectorAll('[name]').forEach(x=>{if(x.closest('.welcome-step')?.hidden)return;if(x.type==='checkbox')a[x.name]=x.checked;else if(x.closest('[data-chips]'))a[x.name]=[...x.closest('[data-chips]').querySelectorAll('.chip')].map(c=>c.dataset.v);else a[x.name]=x.value});
  document.querySelectorAll('[data-chips]').forEach(box=>a[box.dataset.chips]=[...box.querySelectorAll('.chip')].map(c=>c.dataset.v));return {...(window.LEGWORK_WELCOME_ANSWERS||{}),...a}}
 const safeText=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const show=()=>{steps.forEach((s,i)=>s.hidden=i!==current-1);dots.forEach((d,i)=>d.classList.toggle('active',i===current-1));back.disabled=current===1;next.hidden=current===7;finish.hidden=current!==7};
 const post=async(action,extra={})=>{const a=all();const apiKey=a.api_key;delete a.api_key;const r=await fetch('/welcome/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},body:JSON.stringify({action,step:current,answers:a,...(apiKey?{api_key:apiKey}:{}),...extra})});const j=await r.json().catch(()=>({ok:false,error:'No response'}));if(!r.ok||j.ok===false)throw Error((j.errors||[j.error||'Could not save']).join(' · '));window.LEGWORK_WELCOME_ANSWERS=j.answers||window.LEGWORK_WELCOME_ANSWERS;return j};
 const collectChips=()=>document.querySelectorAll('[data-chips]').forEach(box=>{const input=box.querySelector('input');const add=v=>{v=v.trim();if(!v||[...box.querySelectorAll('.chip')].some(c=>c.dataset.v.toLowerCase()===v.toLowerCase()))return;const c=document.createElement('span');c.className='chip';c.dataset.v=v;c.textContent=v;const b=document.createElement('button');b.type='button';b.setAttribute('aria-label','Remove '+v);b.textContent='×';c.appendChild(b);box.insertBefore(c,input)};input.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===','){e.preventDefault();add(input.value);input.value=''}else if(e.key==='Backspace'&&!input.value)box.querySelector('.chip:last-of-type')?.remove()});input.addEventListener('blur',()=>{add(input.value);input.value=''});box.addEventListener('click',e=>{if(e.target.closest('button'))e.target.closest('.chip').remove()})});
 const populate=()=>{const a=window.LEGWORK_WELCOME_ANSWERS||{};document.querySelectorAll('[name]').forEach(x=>{if(x.type==='password'){if(x.name==='api_key')x.value='';return}if(x.type==='checkbox')x.checked=a[x.name]===true;else if(a[x.name]!=null&&typeof a[x.name]!=='object')x.value=a[x.name]});for(const k of ['title_exclude','employer_exclude','sector_exclude']){const box=document.querySelector(`[data-chips="${k}"]`);if(box&&Array.isArray(a[k])){const inp=box.querySelector('input');a[k].forEach(v=>{const c=document.createElement('span');c.className='chip';c.dataset.v=v;c.textContent=v;const b=document.createElement('button');b.type='button';b.setAttribute('aria-label','Remove '+v);b.textContent='×';c.appendChild(b);box.insertBefore(c,inp)})}}};
 const choice=document.querySelector('[name=ai_choice]'),api=document.querySelector('[data-ai-api]'),local=document.querySelector('[data-ai-local]');if(choice)choice.addEventListener('change',()=>{api.hidden=choice.value!=='api';local.hidden=choice.value!=='local'});
 collectChips();populate();show();if(choice){choice.value=(window.LEGWORK_WELCOME_ANSWERS||{}).ai_choice||'none';api.hidden=choice.value!=='api';local.hidden=choice.value!=='local'}
 next.addEventListener('click',async()=>{err.hidden=true;try{await post('validate',current===5?{save_api_key:true}:{});current++;show()}catch(e){err.textContent=e.message;err.hidden=false}});
 document.getElementById('welcome-later')?.addEventListener('click',async ev=>{ev.preventDefault();const to=ev.currentTarget.href;try{await post('draft')}catch(_){}location.href=to});
 back.addEventListener('click',async()=>{if(current>1){try{await post('draft')}catch(_){}current--;show()}});
 finish.addEventListener('click',async()=>{err.hidden=true;finish.disabled=true;try{const j=await post('finish',{api_key:document.querySelector('[name=api_key]')?.value||''});if(j.ok)location.href='/'}catch(e){err.textContent=e.message;err.hidden=false;finish.disabled=false}});
 document.querySelector('[data-ai-api] [data-test-ai]')?.addEventListener('click',async()=>{const result=document.getElementById('ai-test-result');result.textContent='Testing…';try{const a=all();const j=await post('test_ai',{api_key:a.api_key});result.textContent=j.ok?'Provider test succeeded.':(j.error||'Test failed');}catch(e){result.textContent=e.message}});
 document.getElementById('welcome-cv')?.addEventListener('change',async ev=>{const f=ev.target.files[0],status=document.getElementById('welcome-cv-status');if(!f)return;if(f.size>5*1024*1024){status.textContent='File exceeds the 5 MB limit.';return}status.textContent='Uploading…';const fd=new FormData();fd.append('cv',f,f.name);try{const r=await fetch('/profile/upload',{method:'POST',headers:{'X-Legwork':'1'},body:fd}),j=await r.json();if(!j.ok)throw Error(j.error||'Upload failed');status.textContent='Reading your CV…';let result;for(let i=0;i<100;i++){await new Promise(resolve=>setTimeout(resolve,500));result=await fetch('/profile/job/'+encodeURIComponent(j.job),{cache:'no-store'}).then(r=>r.json());if(result.state!=='running')break}if(!result||result.state!=='done')throw Error(result?.error||'CV reading did not finish. Try again from Profile.');const changes=result.result.changes||[];if(!changes.length){status.textContent='No changes proposed. Open Profile → CV to review the file.';return}const box=document.getElementById('welcome-cv-changes');box.innerHTML='<h3>Grounded CV changes to approve</h3>'+changes.map(c=>'<label><input type="checkbox" value="'+safeText(c.id)+'" '+(c.default?'checked':'')+'> '+safeText(c.label)+'</label>').join('')+'<button type="button" class="btn primary" id="welcome-cv-approve">Approve selected changes</button><p>Additions are selected by default. Removals stay unselected unless you select them.</p>';document.getElementById('welcome-cv-approve').addEventListener('click',async()=>{const selected=[...box.querySelectorAll('input:checked')].map(x=>x.value);const approval=await post('approve_cv',{job:j.job,selected});status.textContent='Approved '+approval.applied+' grounded change(s).';box.textContent='Approved.'})}catch(error){status.textContent=error.message||'Upload failed.'}});
 document.querySelector('[data-pair-browser]')?.addEventListener('click',async ev=>{const b=ev.currentTarget,s=document.getElementById('pair-status');b.disabled=true;s.textContent='Waiting for the extension…';try{const j=await post('pair_code');if(!j.ok)throw Error(j.error||'Could not start pairing');window.postMessage({type:'legwork-pair-start',code:j.code,session:j.session,base:location.origin},location.origin);s.textContent='Confirm the connection in the extension.';let n=0;const t=setInterval(async()=>{n++;try{const token=document.querySelector('meta[name="jh-token"]')?.content||'';const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork-Token':token},body:JSON.stringify({action:'companion_status'})}).then(x=>x.json());if(r.connected){clearInterval(t);s.textContent='Connected';b.textContent='Connected';b.disabled=true}}catch(_){}if(n>60){clearInterval(t);if(!b.disabled){s.textContent='Not connected. Try again or use the manual fallback.';b.disabled=false}}},1000)}catch(e){s.textContent=e.message;b.disabled=false}});
})();
"""


def pairing_page(base: str) -> str:
    """Pairing page launched by CLI/MCP; the extension asks before code exchange."""
    from . import browser_bridge, extension_status
    if not extension_status.extension_status()["available"]:
        return f'<p>{extension_status.COMING_SOON}</p>'
    code, session = browser_bridge.create_pairing_code()
    code_json = json.dumps(code)
    session_json = json.dumps(session)
    base_json = json.dumps(base)
    body = ('<section class="panel" style="padding:24px"><h1>Connect browser companion</h1>'
            '<p>Confirm the request in your browser extension. Legwork does not expose or copy its bearer token.</p>'
            '<p id="pair-state" role="status">Looking for the Legwork browser companion…</p>'
            '<a href="/automations#browser-companion">Return to Automations</a></section>'
            '<script>(()=>{const session=' + session_json + ',code=' + code_json + ',base=' + base_json + ';'
            'try{if(window.chrome?.runtime?.sendMessage)chrome.runtime.sendMessage("gelaolbbjlbojnikfoakapmnddngfgif",{type:"legwork-pair-start",session,code,base},()=>{});}catch(e){}'
            'if(window.browser?.runtime?.id)window.postMessage({type:"legwork-pair-start",session,code,base},location.origin);let n=0;'
            'const timer=setInterval(async()=>{n++;const r=await fetch("/welcome/pair-status?session="+encodeURIComponent(session),{cache:"no-store"}).then(x=>x.json()).catch(()=>({}));'
            'if(r.paired){clearInterval(timer);document.getElementById("pair-state").textContent="Connected. You can return to your AI assistant."}'
            'else if(n>120){clearInterval(timer);document.getElementById("pair-state").textContent="No connection yet. Check that the browser companion is installed and try again."}},1000)})();</script>')
    from . import ui
    return ui.shell(None, "Connect browser", body, chat=None)


def _start_first_scan() -> None:
    """Start the first normal Legwork scan in the background (JobSpy remains opt-in)."""
    from . import tools
    threading.Thread(target=tools.run_pipeline, kwargs={"harvest": True}, daemon=True, name="legwork-first-scan").start()


def _build_prefs(answers: dict[str, Any]) -> dict:
    errors = []
    normalized = {}
    for step in (1, 2, 3, 5, 6):
        step_errors, normalized = validate_step(step, {**answers, **normalized})
        errors.extend(step_errors)
    if errors:
        raise ValueError("; ".join(dict.fromkeys(errors)))
    family_titles = {
        "main_titles": _current_titles(str(answers.get("main_family") or "analyst"), answers.get("main_titles")),
        "stopgap_titles": _current_titles(str(answers.get("stopgap_family") or "operations"), answers.get("stopgap_titles")),
    }
    prefs = wizard.build_prefs(
        name=normalized["name"], email=normalized.get("email", ""), town=normalized["town"],
        radius=normalized["radius"], remote_ok=normalized["remote_ok"],
        main_family=normalized["main_family"], stopgap_family=normalized["stopgap_family"],
        main_titles=family_titles["main_titles"], stopgap_titles=family_titles["stopgap_titles"],
        floor=int(normalized.get("salary_floor") or 30000), excludes=normalized.get("employer_exclude") or (),
    )
    scoring = prefs.setdefault("scoring", {})
    if normalized.get("title_exclude"):
        scoring["title_exclude"] = normalized["title_exclude"]
    if normalized.get("sector_exclude"):
        scoring["hard_exclude"] = normalized["sector_exclude"]
    if normalized.get("alerts_email"):
        prefs.setdefault("alerts", {})["plus_address"] = normalized["alerts_email"]
    choice = normalized.get("ai_choice", "none")
    prefs.setdefault("harvest", {})["jobspy_enabled"] = False
    if choice == "none":
        prefs.setdefault("ai", {})["default"] = "rules"
    elif choice == "local":
        prefs.setdefault("ai", {})["default"] = normalized["provider"]
    elif choice == "api":
        api_errors = _validate_api({**normalized, "api_key": answers.get("api_key")}, require_key=True)
        if api_errors:
            raise ValueError("; ".join(api_errors))
        spec = ai_routing.validate_spec({
            "provider": normalized.get("api_provider", "openai-compat"),
            "model": normalized.get("api_model"), "base_url": normalized.get("api_base_url"),
            "api_key_env": normalized.get("api_key_env") or "OPENAI_API_KEY",
        })
        prefs.setdefault("ai", {})["default"] = spec
    return prefs


def finish(answers: dict[str, Any]) -> tuple[int, dict]:
    try:
        prefs = _build_prefs(dict(answers or {}))
    except (ValueError, TypeError) as exc:
        return 400, {"ok": False, "error": str(exc)}
    profile.save_prefs(prefs, "browser first-run wizard completed")
    try:
        draft_path().unlink(missing_ok=True)
    except OSError:
        pass
    _start_first_scan()
    return 200, {"ok": True, "redirect": "/"}


def handle_action(data: dict) -> tuple[int, dict]:
    data = data if isinstance(data, dict) else {}
    action = str(data.get("action") or "")
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    step = data.get("step", 1)
    try:
        step = int(step)
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "invalid step"}
    if action == "validate":
        errors, normalized = validate_step(step, answers)
        if errors:
            return 400, {"ok": False, "errors": errors}
        safe = _safe_answers(normalized)
        path = draft_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"step": min(7, step + 1), "answers": safe}, ensure_ascii=False), encoding="utf-8")
        return 200, {"ok": True, "answers": safe}
    if action == "draft":
        if step not in range(1, 8):
            return 400, {"ok": False, "error": "invalid step"}
        path = draft_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"step": step, "answers": _safe_answers(answers)}, ensure_ascii=False), encoding="utf-8")
        return 200, {"ok": True}
    if action == "approve_cv":
        job_id = str(data.get("job") or "")
        job = profile.job_get(job_id)
        if not job or job.get("state") != "done" or job.get("kind") != "cv":
            return 400, {"ok": False, "error": "that CV read has expired; upload it again"}
        changes = job["result"].get("changes") or []
        allowed = {change["id"] for change in changes}
        selected = data.get("selected") if isinstance(data.get("selected"), list) else []
        if any(item not in allowed for item in selected):
            return 400, {"ok": False, "error": "selected changes must come from this CV read"}
        updated = profile.apply_changes(profile.load_content(), changes, selected)
        if selected:
            profile.save_content(updated, f"CV updated from onboarding upload ({len(selected)} grounded additions)")
        return 200, {"ok": True, "applied": len(selected)}
    if action == "finish":
        key = data.get("api_key")
        finish_answers = dict(answers)
        if key:
            finish_answers["api_key"] = key
            try:
                spec = ai_routing.validate_spec({
                    "provider": finish_answers.get("api_provider", "openai-compat"),
                    "model": finish_answers.get("api_model"), "base_url": finish_answers.get("api_base_url"),
                    "api_key_env": finish_answers.get("api_key_env") or "OPENAI_API_KEY",
                })
                ai_routing.save_env_key(spec["api_key_env"], str(key))
            except (ValueError, KeyError) as exc:
                return 400, {"ok": False, "error": str(exc)}
        return finish(finish_answers)
    if action == "test_ai":
        try:
            spec = ai_routing.validate_spec({
                "provider": answers.get("api_provider", "openai-compat"),
                "model": answers.get("api_model"), "base_url": answers.get("api_base_url"),
                "api_key_env": answers.get("api_key_env") or "OPENAI_API_KEY",
            })
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        result = ai_routing.test_provider(spec, api_key_override=data.get("api_key"))
        return 200, {key: value for key, value in result.items() if key not in {"reply"}}
    if action == "pair_code":
        from . import browser_bridge, extension_status
        if not extension_status.extension_status()["available"]:
            return 403, {"ok": False, "error": extension_status.COMING_SOON}
        code, session = browser_bridge.create_pairing_code()
        return 200, {"ok": True, "code": code, "session": session, "expires_in": 120}
    return 400, {"ok": False, "error": "unknown action"}
