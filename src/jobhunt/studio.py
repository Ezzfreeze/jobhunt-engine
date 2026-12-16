"""Progressive dashboard: the original tables remain available in compact mode."""
import json
from html import escape as _e
from .paths import read_resource_text

_DIGEST_CSS = """
#studio .dg{margin-bottom:26px}
#studio .dg .dg-readall{margin-left:auto;margin-right:12px;font:inherit;font-size:13px;min-height:32px;padding:5px 12px;border-radius:9px;border:1px solid var(--gray-300);background:transparent;color:inherit;cursor:pointer}
#studio .dg .dg-readall:hover{border-color:currentColor}
#studio .dg .dg-readall:disabled{opacity:.6;cursor:default}
#studio .dg .dg-row{display:flex;align-items:center;gap:14px;padding:13px 18px;color:inherit;text-decoration:none;font-weight:400}
#studio .dg .dg-row+.dg-row{border-top:1px solid var(--gray-300)}
#studio .dg .dg-row:hover{background:var(--gray-200)}
#studio .dg .dg-info{min-width:0;flex:1}
#studio .dg .dg-info b{display:block;font-weight:600;font-size:15px;color:var(--gray-1000)}
#studio .dg .dg-meta,#studio .dg .dg-why{display:block;font-size:13px;color:var(--gray-900)}
#studio .dg .dg-pct{flex:none;font:600 13px var(--sans);padding:3px 10px;border-radius:99px;background:var(--gray-200);color:var(--blue-900)}
#studio .dg .dg-empty{padding:16px 18px;color:var(--gray-900);font-size:14px}
#studio .dg .dg-prog{margin:0 0 12px;padding:12px 16px;border-radius:12px;border:1px solid var(--gray-300);background:var(--surface,var(--gray-100))}
#studio .dg .dg-prog-top{display:flex;align-items:center;justify-content:space-between;gap:12px;font-size:13px;color:var(--gray-1000);flex-wrap:wrap}
#studio .dg .dg-prog-top b{font-weight:600}
#studio .dg .dg-prog-pct{font:600 12px var(--sans);padding:2px 8px;border-radius:99px;background:var(--gray-200);color:var(--blue-900)}
#studio .dg .dg-bar{height:5px;border-radius:99px;background:var(--gray-200);overflow:hidden;margin:8px 0 6px}
#studio .dg .dg-bar-fill{height:100%;width:0;border-radius:99px;background:var(--blue-900);transition:width .35s ease}
#studio .dg .dg-prog-sub{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px;color:var(--gray-900);flex-wrap:wrap}
#studio .dg .dg-prog-err{color:#b45309}
#studio .dg .dg-prog-act{display:inline-flex;gap:10px;align-items:center;flex:none}
#studio .dg .dg-prog-act a,#studio .dg .dg-prog-act button{font:600 12px var(--sans);color:var(--blue-900);background:none;border:0;padding:0;cursor:pointer;text-decoration:underline}
"""


def _digest_card(prefs=None, c=None):
    """Compact 'new strong matches today' card for the top of Today. Never raises: a digest problem
    must not break the dashboard."""
    try:
        from . import digest
        d = digest.summary(prefs=prefs, c=c)
    except Exception:
        return ''
    n = d['strong']
    if n:
        head = f"{n} new strong match{'es' if n != 1 else ''} today"
        from . import score
        rows = ''.join(
            f'<a class="dg-row" href="#discover" data-digest-job="{_e(str(m["job_id"]))}">'
            f'<span class="dg-info"><b>{_e(str(m["title"] or "Role"))}</b>'
            f'<span class="dg-meta">{_e(str(m["company"] or ""))}</span>'
            f'<span class="dg-why">{_e(m["reason"])}</span></span>'
            f'<span class="dg-pct" title="Likelihood from reading the full advert">{score.likelihood_label(m["likelihood"], True)}</span></a>'
            for m in d['matches'][:5])
        more = f'<div class="dg-empty">+ {n - 5} more in Discover</div>' if n > 5 else ''
        body = rows + more
    else:
        head = 'New strong matches today'
        left = d['unread']
        body = ('<div class="dg-empty">No new strong matches yet'
                + (f' - {left} advert{"s" if left != 1 else ""} still being read' if left else '') + '.</div>')
    return (f'<style>{_DIGEST_CSS}</style><section class="dg" aria-label="New strong matches today">'
            f'<div class="jh-line"><h2>{head}</h2>{_read_all_btn(d)}<a href="#discover">Discover →</a></div>'
            f'<div id="dg-progress" class="dg-prog" role="status" aria-live="polite" hidden></div>'
            f'<div class="jh-box">{body}</div></section>')


def _read_all_btn(d):
    """'Read all unread' - plain reads now, then Claude in Chrome sweeps back to back until none are left."""
    left = int(d.get('unread') or 0)
    if not left:
        return ''
    return (f'<button type="button" class="dg-readall" data-read-all title="Reads every unread advert now. Ones that '
            f'block a plain fetch go to Claude in Chrome in batches until none are left.">Read all unread ({left})</button>')


def _ready_to_apply_section(c=None):
    """Today's "Ready to apply" block (apply queue): CV, letter and drafted answers to check, then the person submits."""
    try:
        from . import apply_queue_page
        return apply_queue_page.section(c=c)
    except Exception:
        return ''


def _holdback_teaser(prefs=None, c=None):
    """One line pointing at the Insights tab: the top gap across the real advert reads.
    '' when there is nothing to say; never raises, so a data problem cannot break Today."""
    try:
        from . import holdback
        return holdback.teaser(prefs=prefs, c=c)
    except Exception:
        return ''


INLINE_DESC_LIMIT = 20


def dashboard(listed, apps, saved, compact_pay, candidate='', prefs=None, conn=None, pay_by_id=None):
    def load(name):
        return read_resource_text(name)

    saved_set = saved if isinstance(saved, (set, frozenset)) else set(saved or ())
    roles = []
    for idx, j in enumerate(listed):
        jid = str(j.get('job_id') or '')
        pay = pay_by_id[jid] if (pay_by_id is not None and jid in pay_by_id) else compact_pay(j)
        from . import score
        entry = {
            'title': j.get('title'), 'company': j.get('company'), 'workstyle': j.get('workstyle'),
            'location': j.get('location'), 'likelihood': j.get('likelihood', score.likelihood_of(j)),
            'is_read': bool(j.get('is_read')) if j.get('is_read') is not None else score.advert_is_read(j),
            'track_record_adjusted': (j.get('display_likelihood') if j.get('is_read') else None),
            '_ranking_score': j.get('_ranking_score', j.get('score')),
            'ranking_factors': score.ranking_factors(j), 'source': j.get('source'),
            'id': jid, 'pay': pay, 'saved': jid in saved_set,
            'why': '; '.join((j.get('reasons') or [])[:5]),
        }
        desc = str(j.get('description') or '')
        if idx < INLINE_DESC_LIMIT or not jid:
            entry['description'] = desc[:12000]
        elif desc:
            entry['has_desc'] = 1
        roles.append(entry)
    records = [{k: a.get(k) for k in ('app_id', 'stage', 'company', 'title', 'applied_at', 'job_id',
                                         'confirmation_at', 'confirmation_source', 'confirmation_ref',
                                         'pay', 'likelihood', 'likelihood_label', 'is_read', '_ranking_score')}
               for a in apps]
    first = (str(candidate or '').strip().split() or [''])[0]
    data = json.dumps({'roles': roles, 'records': records, 'first': first}, default=str,
                      separators=(',', ':')).replace('<', r'\u003c')
    from . import ui
    _, css_v, _, js_v = ui.studio_assets()
    body = f'''<link rel="stylesheet" href="/assets/studio.css?v={css_v}">
      <script type="application/json" id="studio-data">{data}</script>
      <div id="studio" hidden>
      <div id="jh-today">
        {_ready_to_apply_section(c=conn)}
        {_digest_card(prefs=prefs, c=conn)}
        {_holdback_teaser(prefs=prefs, c=conn)}
        <div class="coastal">{load('coast.svg')}<div><small id="jh-date"></small>
        <h1 id="greeting">Today</h1><p id="jh-summary"></p>
        <a class="jh-primary" href="#discover">Review matches →</a></div></div>
        <div class="today-grid"><div><div class="jh-line"><h2>Top matches</h2><a href="#discover">View all →</a></div>
        <div class="jh-box" id="top-roles"></div></div>
        <div><div class="jh-line"><h2>Today’s list</h2><a href="/stories">Story bank →</a></div>
        <div class="jh-box" id="next-actions"></div><div class="jh-box mini"><div class="jh-line"><b>My pipeline</b><a href="#pipeline">Open board →</a></div><div id="totals"></div></div></div></div>
      </div>
      <div id="jh-discover" hidden><div class="jh-line"><h1>Discover</h1><button class="btn" id="compact">Table view</button></div>
      <div id="filter-host"></div><div class="jh-box reader"><div id="match-list"></div><div id="job-reader"></div></div></div>
      <div id="jh-pipeline" hidden><div class="jh-line"><h1>My pipeline</h1><a class="jh-primary" href="#discover">+ Discover roles</a></div>
      <p>Move cards to record progress. Nothing is sent to an employer.</p><div id="lanes"></div></div>
      <dialog id="stage-editor"><form method="dialog"><button class="btn" aria-label="Close" style="float:right">×</button></form><div id="stage-body"></div></dialog>
      </div><script src="/assets/studio.js?v={js_v}" defer></script>'''
    return body, ''
