#!/usr/bin/env python3
"""Render the daily top-N report to Markdown + a polished, filterable HTML (stdlib only)."""
import os, html, datetime, re

from . import paths
from .ui import safe_href


def _money(j):
    if j.get("salary_text"):
        return j["salary_text"]
    lo, hi = j.get("salary_min"), j.get("salary_max")
    if lo and hi and lo != hi:
        return f"£{lo:,}–£{hi:,}"
    if lo or hi:
        return f"£{(hi or lo):,}"
    return "—"


def _pay_num(j):
    if j.get("salary_min"):
        return int(j["salary_min"])
    if j.get("salary_max"):
        return int(j["salary_max"])
    from .score import parse_salary  # same rules as the scorer (incl. hourly/day rates)
    lo, _ = parse_salary(j.get("salary_text"))
    if lo:
        return lo
    t = (j.get("salary_text") or "").lower().replace(",", "")
    nums = [int(x) * 1000 for x in re.findall(r"£?\s?(\d{2,3})\s?k\b", t)]
    nums += [int(x) for x in re.findall(r"£\s?(\d{4,6})", t)]
    nums = [n for n in nums if 12000 <= n <= 250000]
    return min(nums) if nums else 0  # bottom of range, consistent with the scorer


def _track_label(j):
    return "Dream" if j.get("track") == "dream" else "Stop-gap"


def _is_local(j, prefs):
    if j.get("workstyle") == "remote":
        return False
    loc = (j.get("location") or "").lower()
    return any(tok in loc for tok in prefs["location"]["commutable"])


def _is_contract(j):
    blob = " ".join(str(j.get(k) or "") for k in ("title", "salary_text", "description")).lower()
    return ("contract" in blob) or ("/day" in blob) or ("day rate" in blob) or ("per day" in blob)


def render_cvslot(jid, st):
    """CV action for a card: Draft button, 'queued', or a thumbnail link (PDF) once done."""
    st = st or {}
    draft = st.get("draft", "none")
    if draft == "done" and st.get("cv_url"):
        cv_url = safe_href(st.get("cv_url"), allow_relative=True)
        if not cv_url:
            return '<span class="cvthumb">CV ready</span>'
        docx_url = safe_href(st.get("cv_docx"), allow_relative=True)
        dl = (f'<a class="cvdocx" href="{docx_url}" title="Download the editable DOCX">DOCX</a>'
              if docx_url else '')
        return (f'<a class="cvthumb" href="{cv_url}" target="_blank" rel="noopener" '
                f'title="Open the tailored CV (PDF)"><span class="docicon">PDF</span>'
                f'<span class="cvmeta"><b>Tailored CV</b><small>open &amp; view &rarr;</small></span></a>{dl}')
    if draft == "queued":
        return '<button class="btn queued" disabled>✓ CV queued</button>'
    return f'<button class="btn draftcv" data-job="{jid}">\U0001F4C4 Draft CV</button>'


def render_apply(jid, st):
    st = st or {}
    ap = (st or {}).get("apply", "none")
    if ap == "applied":
        return '<button class="btn queued" disabled>✓ applied</button>'
    if ap == "prepared":
        return '<button class="btn queued" disabled>⏳ ready — you submit</button>'
    if ap == "done":
        return '<button class="btn queued" disabled>✓ prepared</button>'
    if ap == "queued":
        return '<button class="btn queued" disabled>✓ Apply queued</button>'
    return f'<button class="btn applybtn" data-job="{jid}">✉ Apply</button>'


# ----------------------------------------------------------------- Markdown
def build_markdown(scored, prefs, date_str):
    from . import score as scoremod
    scored = scoremod.decorate_jobs(scored, prefs=prefs)
    listed = [j for j in scored if not j["excluded"] and j["score"] >= prefs["report"]["min_score_to_list"]]
    try:
        from . import db as dbmod, track_record
        conn = dbmod.init_db()
        track_record.load_model(conn, prefs=prefs)
        reads = None
        try:
            from . import advert_read
            states = advert_read.read_states(conn, [j.get("job_id") for j in listed])
            reads = {j.get("job_id"): (state if state != "read" or scoremod.advert_is_read(j) else "pending")
                     for j in listed for state in [states.get(j.get("job_id"), "pending")]}
        except Exception:
            pass
        listed = scoremod.decorate_jobs(listed, prefs=prefs, conn=conn, reads=reads)
    except Exception:
        pass
    listed = scoremod.sort_by_likelihood(listed)
    top = listed[: prefs["report"]["top_n"]]
    rest = listed[prefs["report"]["top_n"]:]
    lines = [f"# Legwork — Top {len(top)} for {date_str}", ""]
    lines.append(f"_Mission: £{prefs['salary']['target']:,}+ target, £{prefs['salary']['floor']:,} floor · "
                 f"remote/hybrid preferred · {len(listed)} roles cleared the bar today._")
    lines.append("")
    for i, j in enumerate(top, 1):
        bd = j["breakdown"]
        factors = scoremod.ranking_factors(j)
        is_read = bool(j.get("is_read")) if j.get("is_read") is not None else scoremod.advert_is_read(j)
        label = scoremod.likelihood_label(scoremod.likelihood_of(j), is_read)
        flags = (" · ⚑ " + ", ".join(j["flags"])) if j["flags"] else ""
        lines.append(f"### {i}. {label} — {j.get('title')} — {j.get('company') or 'company n/a'}")
        lines.append(f"- **Track:** {_track_label(j)} · **Work:** {j['workstyle']} · "
                     f"**Pay:** {_money(j)} · **Location:** {j.get('location') or '—'}{flags}")
        lines.append(f"- **Why:** {'; '.join(j['reasons'][:3])}")
        lines.append(f"- **Ranking factors:** fit {factors['fit']}/60 · money {factors['money']}/15 · location {factors['location']}/15 · "
                     f"speed {factors['speed']}/5 · track +{factors['track_bonus']} · freshness {factors['fresh']}")
        if j.get("url"):
            lines.append(f"- **Apply:** {j['url']}")
        lines.append("")
    if rest:
        lines.append(f"## Watchlist ({len(rest)} more)")
        for j in rest:
            is_read = bool(j.get("is_read")) if j.get("is_read") is not None else scoremod.advert_is_read(j)
            label = scoremod.likelihood_label(scoremod.likelihood_of(j), is_read)
            lines.append(f"- {label} — {j.get('title')} — {j.get('company') or 'n/a'} · "
                         f"{j['workstyle']} · {_money(j)} · {j.get('location') or '—'}"
                         + (f" · {j['url']}" if j.get('url') else ""))
    return "\n".join(lines)


# ----------------------------------------------------------------- HTML
_CSS = r"""
*{box-sizing:border-box}
:root{
  --bg:#f4f6f8; --card:#ffffff; --ink:#111722; --mut:#5d6775; --faint:#8a94a3;
  --line:#e6e9ee; --acc:#2f6f4f; --acc-ink:#ffffff;
  --dream:#2f6f4f; --dream-bg:#e7f3ec; --stop:#9a5b14; --stop-bg:#f6ecdd;
  --ring-track:#e6e9ee; --shadow:0 1px 2px rgba(16,24,40,.06),0 1px 3px rgba(16,24,40,.08);
}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]){
  --bg:#0d1014; --card:#161b22; --ink:#e8ecf1; --mut:#9aa4b2; --faint:#6b7480;
  --line:#242b35; --acc:#5fd39b; --acc-ink:#0b0f14;
  --dream:#5fd39b; --dream-bg:#133024; --stop:#e3ab63; --stop-bg:#352611;
  --ring-track:#242b35; --shadow:0 1px 2px rgba(0,0,0,.4);
}}
:root[data-theme=dark]{
  --bg:#0d1014; --card:#161b22; --ink:#e8ecf1; --mut:#9aa4b2; --faint:#6b7480;
  --line:#242b35; --acc:#5fd39b; --acc-ink:#0b0f14;
  --dream:#5fd39b; --dream-bg:#133024; --stop:#e3ab63; --stop-bg:#352611;
  --ring-track:#242b35; --shadow:0 1px 2px rgba(0,0,0,.4);
}
body{margin:0;background:var(--bg);color:var(--ink);
  font:15px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  -webkit-font-smoothing:antialiased}
.wrap{max-width:900px;margin:0 auto;padding:22px 16px 72px}
header{margin-bottom:16px}
.eyebrow{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--faint);font-weight:700}
h1{margin:2px 0 4px;font-size:25px;letter-spacing:-.02em}
.lead{color:var(--mut);margin:0 0 14px;font-size:14px}
.stats{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:6px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:7px 11px;font-size:12px;color:var(--mut);box-shadow:var(--shadow)}
.stat b{color:var(--ink);font-size:15px;margin-right:4px}
.toolbar{position:sticky;top:0;z-index:5;background:var(--bg);padding:12px 0 10px;margin-bottom:6px;border-bottom:1px solid var(--line)}
.search{width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);
  color:var(--ink);font-size:14px;margin-bottom:9px;box-shadow:var(--shadow)}
.search::placeholder{color:var(--faint)}
.chips{display:flex;gap:7px;flex-wrap:wrap}
.chip{cursor:pointer;user-select:none;font-size:12.5px;padding:5px 11px;border-radius:999px;
  border:1px solid var(--line);background:var(--card);color:var(--mut);transition:.12s}
.chip:hover{border-color:var(--acc);color:var(--ink)}
.chip.active{background:var(--acc);border-color:var(--acc);color:var(--acc-ink);font-weight:600}
.count{color:var(--faint);font-size:12px;margin:10px 2px 2px}
h2.sec{font-size:16px;margin:18px 0 10px}
.tabs{display:flex;gap:6px;margin:0 0 18px}
.tabs a{padding:7px 14px;border-radius:999px;border:1px solid var(--line);color:var(--mut);text-decoration:none;font-weight:600;font-size:14px;background:var(--card)}
.tabs a.on{background:var(--ink);color:var(--bg);border-color:var(--ink)}
.apps{margin-top:34px}.apps h2{font-size:18px;margin:0 0 10px}.apps h2 small{font-weight:400;color:var(--muted,#888);font-size:13px;margin-left:8px}
.apps table{width:100%;border-collapse:collapse;font-size:14px}.apps th,.apps td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}
.apps td.when{white-space:nowrap;color:var(--muted,#888)}.apps a{color:inherit}
.stage{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}
.s-good{background:var(--dream-bg);color:var(--dream)}.s-wait{background:var(--stop-bg);color:var(--stop)}.s-bad{background:rgba(127,127,127,.15);color:var(--muted,#888)}
@media (max-width:640px){.apps th:nth-child(3),.apps td:nth-child(3){display:none}}
.card{display:flex;gap:14px;background:var(--card);border:1px solid var(--line);border-radius:14px;
  padding:15px 16px;margin:0 0 11px;box-shadow:var(--shadow)}
.ring{flex:none;width:52px;height:52px;border-radius:50%;display:grid;place-items:center;
  background:var(--ring-track)}
.ring span{width:42px;height:42px;border-radius:50%;background:var(--card);display:grid;place-items:center;
  font-weight:700;font-size:16px;color:var(--ink)}
.body{flex:1;min-width:0}
.rowtop{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.rank{color:var(--faint);font-size:12px;font-weight:700}
h3{margin:0;font-size:16.5px;letter-spacing:-.01em}
.co{color:var(--mut);font-size:13px;margin:3px 0 8px}
.tags{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px}
.tag{font-size:12px;padding:2px 9px;border-radius:999px;border:1px solid var(--line);color:var(--mut)}
.tag.dream{color:var(--dream);background:var(--dream-bg);border-color:transparent;font-weight:600}
.tag.stopgap{color:var(--stop);background:var(--stop-bg);border-color:transparent;font-weight:600}
.tag.pay{color:var(--ink);font-weight:600}
.tag.flag{color:var(--stop)}
.tag.like{color:var(--acc);border-color:var(--acc);font-weight:600}
.tag.dupe{color:var(--stop);border-color:var(--stop);background:var(--stop-bg);font-weight:600}
.why{margin:0 0 8px;font-size:13px;color:var(--ink)}
.bars{display:flex;gap:10px;flex-wrap:wrap;font-size:11px;color:var(--faint);margin-bottom:11px}
.bars b{color:var(--mut);font-weight:600}
.apply{display:inline-block;color:var(--acc-ink);background:var(--acc);text-decoration:none;
  padding:8px 15px;border-radius:9px;font-size:13px;font-weight:600}
.apply:hover{filter:brightness(1.05)}
h2{font-size:15px;margin:26px 0 10px;color:var(--mut)}
details summary{cursor:pointer;color:var(--mut);font-size:14px;margin:4px 0}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px}
th,td{text-align:left;padding:8px;border-bottom:1px solid var(--line)}
th{color:var(--faint);font-weight:600}
td a{color:var(--acc)}
.empty{display:none;color:var(--mut);text-align:center;padding:30px;font-size:14px}
.actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:2px}
.btn{cursor:pointer;border:1px solid var(--line);background:var(--card);color:var(--ink);padding:7px 12px;border-radius:9px;font-size:13px;font-weight:600}
.btn:hover{border-color:var(--acc);color:var(--acc)}
.btn.queued{background:var(--dream-bg);color:var(--dream);border-color:transparent}
.btn:disabled{opacity:.7;cursor:default}
#refresh{margin:4px 0 0}
.cvthumb{display:inline-flex;align-items:center;gap:8px;text-decoration:none;border:1px solid var(--line);border-radius:9px;padding:4px 10px 4px 5px;background:var(--card)}
.cvthumb:hover{border-color:var(--acc)}
.docicon{display:grid;place-items:center;width:28px;height:36px;border-radius:4px;background:linear-gradient(145deg,var(--acc),#1f5338);color:#fff;font-size:8.5px;font-weight:700;letter-spacing:.04em}
.cvmeta{display:flex;flex-direction:column;line-height:1.15}
.cvmeta b{font-size:12.5px;color:var(--ink)}
.cvmeta small{font-size:11px;color:var(--mut)}
.cvdocx{margin-left:6px;font-size:11px;font-weight:600;color:var(--mut);text-decoration:none;border:1px solid var(--line);border-radius:7px;padding:4px 7px}
.cvdocx:hover{border-color:var(--acc);color:var(--acc)}
.tag.src.fresh{color:var(--dream);border-color:var(--dream)}
.tag.src.verify{color:var(--stop);border-color:var(--stop)}
footer{margin-top:30px;color:var(--faint);font-size:12px;line-height:1.6}
"""

_JS = r"""
(function(){
  var search=document.getElementById('q');
  var chips=[].slice.call(document.querySelectorAll('.chip'));
  var cards=[].slice.call(document.querySelectorAll('.card[data-track]'));
  var count=document.getElementById('count');
  var empty=document.getElementById('empty');
  function active(){var g={};chips.forEach(function(c){if(c.classList.contains('active')){(g[c.dataset.group]=g[c.dataset.group]||[]).push(c.dataset.val);}});return g;}
  function cardPass(card,g){
    for(var grp in g){var vals=g[grp],ok=false;
      for(var i=0;i<vals.length;i++){var v=vals[i];
        if(grp==='track'){ok=card.dataset.track===v;}
        else if(grp==='work'){ ok=(v==='local')?card.dataset.local==='1':card.dataset.workstyle===v;}
        else if(grp==='money'){ok=Number(card.dataset.pay)>=38000;}
        else if(grp==='type'){ok=card.dataset.contract==='1';}
        else if(grp==='fresh'){ok=card.dataset.fresh==='1';}
        if(ok)break;}
      if(!ok)return false;}
    return true;
  }
  function apply(){
    var g=active();var q=(search.value||'').toLowerCase().trim();var shown=0;
    cards.forEach(function(card){
      var vis=cardPass(card,g)&&(!q||card.dataset.search.indexOf(q)>-1);
      card.style.display=vis?'':'none'; if(vis)shown++;
    });
    count.textContent=shown+' shown';
    empty.style.display=shown?'none':'block';
  }
  chips.forEach(function(c){c.addEventListener('click',function(){c.classList.toggle('active');apply();});});
  search.addEventListener('input',apply);
  apply();
})();
"""

_APP_JS = r"""
(function(){
  function post(job,action,btn){
    btn.disabled=true;var old=btn.textContent;btn.textContent='…';
    fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({job_id:job,action:action})})
    .then(function(r){return r.json();})
    .then(function(d){btn.textContent='✓ queued';btn.classList.add('queued');setTimeout(refreshState,600);})
    .catch(function(){btn.textContent=old;btn.disabled=false;
      alert('Could not queue — is the Legwork app running? (legwork serve)');});
  }
  document.addEventListener('click',function(e){
    var b=e.target.closest('.draftcv,.applybtn');if(!b)return;
    post(b.dataset.job, b.classList.contains('draftcv')?'draft_cv':'apply', b);
  });
  var rb=document.getElementById('refresh');
  if(rb)rb.addEventListener('click',function(){post(null,'refresh',rb);});
  function refreshState(){
    fetch('/state',{cache:'no-store'}).then(function(r){return r.json();}).then(function(m){
      // board changed (jobs expired/removed or newly added) -> reload so dead cards disappear
      var onPage=[].map.call(document.querySelectorAll('.cvslot[data-job]'),function(e){return e.getAttribute('data-job');});
      var live=Object.keys(m).filter(function(j){return m[j]&&m[j].cvslot;});
      if(onPage.length!==live.length||onPage.some(function(j){return live.indexOf(j)<0;})){location.reload();return;}
      live.forEach(function(jid){
        var s=document.querySelector('.cvslot[data-job="'+jid+'"]'); if(s)s.innerHTML=m[jid].cvslot;
        var a=document.querySelector('.applyslot[data-job="'+jid+'"]'); if(a)a.innerHTML=m[jid].apply;
      });
    }).catch(function(){});
  }
  setInterval(refreshState,4000); setTimeout(refreshState,800);
})();
"""


HIDDEN_STATUS = {"applied", "rejected", "skipped", "closed", "dead", "nolink", "flagged", "removed"}
STAGE_LABEL = {"applied": ("Applied", "s-wait"), "prepared": ("Ready, you submit", "s-wait"),
               "screening": ("Screening call", "s-good"), "assessment": ("Assessment", "s-good"),
               "interview": ("Interview", "s-good"), "offer": ("Offer", "s-good"),
               "rejected": ("Rejected", "s-bad"), "closed": ("Closed", "s-bad"), "skipped": ("Skipped", "s-bad")}


def render_applications(apps):
    """Your applications, live ones first. apps = dicts with title, company, url, stage, applied_at."""
    if not apps:
        return ""
    order = {"offer": 0, "interview": 1, "assessment": 2, "screening": 3, "prepared": 4, "applied": 5,
             "rejected": 8, "closed": 9, "skipped": 9}
    apps = sorted(apps, key=lambda a: (order.get((a.get("stage") or "").lower(), 6), str(a.get("applied_at") or "")), reverse=False)
    live = sum(1 for a in apps if order.get((a.get("stage") or "").lower(), 6) < 8)
    rows = []
    for a in apps:
        lab, cls = STAGE_LABEL.get((a.get("stage") or "").lower(), ((a.get("stage") or "?").title(), "s-wait"))
        when = str(a.get("applied_at") or "")[:10]
        title = html.escape(str(a.get("title") or "Role"))
        safe_url = safe_href(a.get("url"))
        link = f'<a href="{safe_url}" target="_blank" rel="noopener">{title}</a>' if safe_url else title
        rows.append(f'<tr><td><span class="stage {cls}">{lab}</span></td><td>{link}</td>'
                    f'<td>{html.escape(str(a.get("company") or ""))}</td><td class="when">{when}</td></tr>')
    return (f'<section class="apps"><h2>My applications <small>{live} live · {len(apps)} total</small></h2>'
            f'<table><thead><tr><th>Stage</th><th>Role</th><th>Company</th><th>Applied</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></section>')


def build_html(scored, prefs, date_str, app_mode=False, state=None, applications=None):
    from . import score as scoremod
    scored = scoremod.decorate_jobs(scored, prefs=prefs)
    listed = [j for j in scored if not j["excluded"] and j["score"] >= prefs["report"]["min_score_to_list"]
              and (j.get("status") or "new") not in HIDDEN_STATUS]
    try:
        from . import db as dbmod, track_record
        conn = dbmod.init_db()
        track_record.load_model(conn, prefs=prefs)
        reads = None
        try:
            from . import advert_read
            reads = advert_read.read_states(conn, [j.get("job_id") for j in listed])
        except Exception:
            pass
        listed = scoremod.decorate_jobs(listed, prefs=prefs, conn=conn, reads=reads)
    except Exception:
        pass
    listed = scoremod.sort_by_likelihood(listed)
    dream = sum(1 for j in listed if j["track"] == "dream")
    stop = len(listed) - dream
    topn = prefs["report"]["top_n"]

    def ring_color(track):
        return "var(--dream)" if track == "dream" else "var(--stop)"

    def card(i, j):
        factors = scoremod.ranking_factors(j)
        bd = {k: factors.get(k, 0) for k in ("fit", "money", "location", "speed", "track_bonus")} | {"likelihood": scoremod.likelihood_of(j)}
        track = j["track"]
        like = scoremod.likelihood_of(j)
        is_read = bool(j.get("is_read")) if j.get("is_read") is not None else scoremod.advert_is_read(j)
        like_label = scoremod.likelihood_label(like, is_read)
        tags = []
        if like is not None:
            tip = "Likelihood estimate — advert not read yet" if not is_read else "Likelihood from the full advert read"
            tags.append(f'<span class="tag like" title="{html.escape(tip)}">\U0001F3AF {html.escape(like_label)}</span>')
        tags += [f'<span class="tag {track}">{_track_label(j)}</span>',
                 f'<span class="tag">{html.escape(j["workstyle"])}</span>',
                 f'<span class="tag pay">{html.escape(_money(j))}</span>']
        _src = (j.get('source') or '').lower()
        _sm = {'indeed-browser': ('Indeed · 7d', 'fresh'), 'email-alert': ('alert · fresh', 'fresh'),
               'adzuna': ('Adzuna · fresh', 'fresh'), 'reed': ('Reed · fresh', 'fresh'),
               'linkedin-alert': ('LinkedIn · alert', 'fresh'), 'websearch': ('search · verify', 'verify')}
        _sl, _sc = _sm.get(_src, (_src or 'seed', 'verify'))
        tags.append(f'<span class="tag src {_sc}">{html.escape(_sl)}</span>')
        if _is_local(j, prefs):
            tags.append('<span class="tag">local</span>')
        if _is_contract(j):
            tags.append('<span class="tag flag">contract</span>')
        for f in j["flags"]:
            tags.append(f'<span class="tag flag">⚡ {html.escape(f)}</span>')
        search_blob = html.escape(" ".join(str(j.get(k) or "") for k in ("title", "company", "location")).lower())
        safe_url = safe_href(j.get("url"))
        apply_link = (f'<a class="apply" href="{safe_url}" target="_blank" rel="noopener">View &amp; apply &rarr;</a>'
                      if safe_url else '<span class="apply">No advert link</span>')
        jid = html.escape(str(j.get('job_id') or ''))
        is_fresh = 1 if (j.get('source') or '').lower() in ('indeed-browser', 'email-alert', 'adzuna', 'reed', 'linkedin-alert') else 0
        st = (state or {}).get(j.get('job_id') or '', {})
        if app_mode and st.get('applied_here'):
            n = st["applied_here"]
            tags.append(f'<span class="tag dupe">⚠ {n} other application{"s" if n > 1 else ""} at this employer</span>')
        actions = (f'<span class="cvslot" data-job="{jid}">{render_cvslot(jid, st)}</span>'
                   f'<span class="applyslot" data-job="{jid}">{render_apply(jid, st)}</span>') if app_mode else ''
        return f"""
      <article class="card" data-job="{jid}" data-track="{track}" data-workstyle="{html.escape(j['workstyle'])}"
        data-local="{1 if _is_local(j, prefs) else 0}" data-pay="{_pay_num(j)}"
        data-contract="{1 if _is_contract(j) else 0}" data-fresh="{is_fresh}" data-search="{search_blob}">
        <div class="ring" style="--rc:{ring_color(track)}"><span title="{html.escape('Likelihood based on the read advert' if is_read else 'Estimated likelihood — advert not read yet')}">{html.escape(scoremod.likelihood_label(like, is_read, compact=True))}</span></div>
        <div class="body">
          <div class="rowtop"><span class="rank">#{i}</span><h3>{html.escape(str(j.get('title') or 'Role'))}</h3></div>
          <div class="co">{html.escape(str(j.get('company') or 'Company n/a'))} &middot; {html.escape(str(j.get('location') or '—'))}</div>
          <div class="tags">{''.join(tags)}</div>
          <p class="why">{html.escape('; '.join(j['reasons'][:3]))}</p>
          <div class="bars" title="Ranking factors, not a separate score"><b>Ranking factors:</b> <span><b>fit</b> {bd['fit']}/60</span><span><b>pay</b> {bd['money']}/15</span>
            <span><b>loc</b> {bd['location']}/15</span><span><b>speed</b> {bd['speed']}/5</span><span><b>track</b> +{bd['track_bonus']}</span></div>
          <div class="actions">
            {apply_link}
            {actions}
          </div>
        </div>
      </article>"""

    cards_html = "\n".join(card(i, j) for i, j in enumerate(listed, 1))
    gen = datetime.datetime.now().strftime("%a %d %b %Y, %H:%M")
    refresh_html = '<button class="btn" id="refresh">↻ Refresh jobs (Indeed + alerts)</button>' if app_mode else ''
    app_script = f'<script>{_APP_JS}</script>' if app_mode else ''

    chips = [("fresh", "fresh", "\U0001F7E2 Fresh only"),
             ("track", "dream", "Dream"), ("track", "stopgap", "Stop-gap"),
             ("work", "remote", "Remote"), ("work", "hybrid", "Hybrid"), ("work", "local", "Local"),
             ("money", "pay38", "£38k+"), ("type", "contract", "Contract")]
    chips_html = "".join(f'<span class="chip" data-group="{g}" data-val="{v}">{html.escape(l)}</span>' for g, v, l in chips)

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Legwork {html.escape(date_str)}</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>{_CSS}</style></head>
<body><div class="wrap">
{'<nav class="tabs"><a class="on" href="/">Jobs board</a><a href="/stats">Stats</a></nav>' if app_mode else ''}
<header>
  <div class="eyebrow">Legwork · daily shortlist</div>
  <h1>Top roles for {html.escape(date_str)}</h1>
  <p class="lead">Mission: £{prefs['salary']['target']:,}+ target · £{prefs['salary']['floor']:,} floor · remote/hybrid preferred · dream track weighted.</p>
  <div class="stats">
    <div class="stat"><b>{len(listed)}</b> cleared the bar</div>
    <div class="stat"><b>{dream}</b> Dream</div>
    <div class="stat"><b>{stop}</b> Stop-gap</div>
    <div class="stat"><b>{len(scored)}</b> scanned</div>
  </div>
</header>
<div class="toolbar">
  <input id="q" class="search" type="search" placeholder="Search title, company or location…" autocomplete="off">
  <div class="chips">{chips_html}</div>
  {refresh_html}
  <div class="count" id="count"></div>
</div>
<h2 class="sec">Open roles to apply for</h2>
{cards_html}
<div class="empty" id="empty">No roles match these filters.</div>
{render_applications(applications)}
<footer>Generated {gen} · scored on fit · pay · location · speed, dream track weighted higher.<br>
Some listings come from a search index — verify pay, location and that the role is still open before applying.</footer>
</div>
<script>{_JS}</script>
{app_script}
</body></html>"""


def generate(scored, prefs, date_str=None, out_dir=None):
    out_dir = str(out_dir or paths.reports_dir())
    date_str = date_str or datetime.date.today().isoformat()
    os.makedirs(out_dir, exist_ok=True)
    md = build_markdown(scored, prefs, date_str)
    htm = build_html(scored, prefs, date_str)
    md_path = os.path.join(out_dir, f"{date_str}.md")
    html_path = os.path.join(out_dir, f"{date_str}.html")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(htm)
    with open(os.path.join(out_dir, "latest.html"), "w", encoding="utf-8") as f:
        f.write(htm)
    return md_path, html_path
