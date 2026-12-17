"""Progressive dashboard: the original tables remain available in compact mode."""
import json
import re
from html import escape as _e
from .paths import read_resource_text

_DIGEST_CSS = """
#studio .dg{margin-bottom:26px}
#studio .dg-readall{margin-left:auto;margin-right:12px;font:inherit;font-size:13px;min-height:32px;padding:5px 12px;border-radius:9px;border:1px solid var(--gray-300);background:transparent;color:inherit;cursor:pointer}
#studio .dg-readall:hover{border-color:currentColor}
#studio .dg-readall:disabled{opacity:.6;cursor:default}
#studio .dg .dg-row{display:flex;align-items:center;gap:14px;padding:13px 18px;color:inherit;text-decoration:none;font-weight:400}
#studio .dg .dg-row+.dg-row{border-top:1px solid var(--gray-300)}
#studio .dg .dg-row:hover{background:var(--gray-200)}
#studio .dg .dg-info{min-width:0;flex:1}
#studio .dg .dg-info b{display:block;font-weight:600;font-size:15px;color:var(--gray-1000)}
#studio .dg .dg-meta,#studio .dg .dg-why{display:block;font-size:13px;color:var(--gray-900)}
#studio .dg .dg-pct{flex:none;font:600 13px var(--sans);padding:3px 10px;border-radius:99px;background:var(--gray-200);color:var(--blue-900)}
#studio .dg .dg-empty{padding:16px 18px;color:var(--gray-900);font-size:14px}
#studio .dg-prog{margin:0 0 12px;padding:12px 16px;border-radius:12px;border:1px solid var(--gray-300);background:var(--surface,var(--gray-100))}
#studio .dg-prog-top{display:flex;align-items:center;justify-content:space-between;gap:12px;font-size:13px;color:var(--gray-1000);flex-wrap:wrap}
#studio .dg-prog-top b{font-weight:600}
#studio .dg-prog-pct{font:600 12px var(--sans);padding:2px 8px;border-radius:99px;background:var(--gray-200);color:var(--blue-900)}
#studio .dg .dg-bar{height:5px;border-radius:99px;background:var(--gray-200);overflow:hidden;margin:8px 0 6px}
#studio .dg .dg-bar-fill{height:100%;width:0;border-radius:99px;background:var(--blue-900);transition:width .35s ease}
#studio .dg-prog-sub{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px;color:var(--gray-900);flex-wrap:wrap}
#studio .dg-prog-err{color:#b45309}
#studio .dg-prog-act{display:inline-flex;gap:10px;align-items:center;flex:none}
#studio .dg-prog-act a,#studio .dg-prog-act button{font:600 12px var(--sans);color:var(--blue-900);background:none;border:0;padding:0;cursor:pointer;text-decoration:underline}
"""


def _digest_summary(prefs=None, c=None):
    """digest.summary() or {} - a digest problem must never break the dashboard."""
    try:
        from . import digest
        return digest.summary(prefs=prefs, c=c) or {}
    except Exception:
        return {}


def _digest_card(prefs=None, c=None, d=None):
    """Compact 'new strong matches today' list. Renders NOTHING when there are none (no empty box);
    the unread count and the Read-all button live in the hero instead. Never raises."""
    d = d if d is not None else _digest_summary(prefs=prefs, c=c)
    n = int(d.get('strong') or 0)
    if not n:
        return ''
    from . import score
    head = f"{n} new strong match{'es' if n != 1 else ''} today"
    rows = ''.join(
        f'<a class="dg-row" href="#discover" data-digest-job="{_e(str(m["job_id"]))}">'
        f'<span class="dg-info"><b>{_e(str(m["title"] or "Role"))}</b>'
        f'<span class="dg-meta">{_e(str(m["company"] or ""))}</span>'
        f'<span class="dg-why">{_e(m["reason"])}</span></span>'
        f'<span class="dg-pct" title="Likelihood from reading the full advert">{score.likelihood_label(m["likelihood"], True)}</span></a>'
        for m in d['matches'][:5])
    more = f'<div class="dg-empty">+ {n - 5} more in Discover</div>' if n > 5 else ''
    return (f'<section class="dg" aria-label="New strong matches today">'
            f'<div class="jh-line"><h2>{head}</h2><a href="#discover">Discover →</a></div>'
            f'<div class="jh-box">{rows}{more}</div></section>')


def _read_all_btn(d):
    """'Read all unread' - plain reads now, then Claude in Chrome sweeps back to back until none are left."""
    left = int(d.get('unread') or 0)
    if not left:
        return ''
    return (f'<button type="button" class="dg-readall" data-read-all title="Reads every unread advert now. Ones that '
            f'block a plain fetch go to Claude in Chrome in batches until none are left.">Read all unread ({left})</button>')


INTERVIEW_STAGES = ('interview', 'screening', 'assessment')


def hero_counts(apps, d=None, c=None):
    """The numbers behind the Today summary line: forms waiting for the person's Submit click, queue items
    ready to check, interviews in play and adverts still unread."""
    ready_submit = ready_apply = 0
    try:
        from . import apply_queue
        ready_submit = len(apply_queue.prepared_applications(c=c))
        ready_apply = sum(1 for i in apply_queue.list_queue(c=c) if i.get('state') == 'ready')
    except Exception:
        pass
    interviews = sum(1 for a in (apps or []) if str(a.get('stage') or '').lower() in INTERVIEW_STAGES)
    return {'ready_submit': ready_submit, 'ready_apply': ready_apply, 'interviews': interviews,
            'unread': int((d or {}).get('unread') or 0)}


def hero_summary_html(n):
    """'3 ready to apply · 2 interviews · 32 unread' - every part a link to its section or page."""
    def plural(k, one, many):
        return f"{k} {one if k == 1 else many}"
    parts = []
    if n['ready_submit']:
        parts.append(f'<a href="#ready-submit" data-hero="ready-submit">{plural(n["ready_submit"], "form ready to submit", "forms ready to submit")}</a>')
    if n['ready_apply']:
        parts.append(f'<a href="#aq-ready" data-hero="ready-apply">{n["ready_apply"]} ready to apply</a>')
    if n['interviews']:
        parts.append(f'<a href="#pipeline" data-hero="interviews">{plural(n["interviews"], "interview", "interviews")}</a>')
    if n['unread']:
        parts.append(f'<a href="#discover" data-seg="unread" data-hero="unread">{n["unread"]} unread</a>')
    return ' · '.join(parts)


def _ready_to_apply_section(c=None):
    """Today's "Ready to apply" block (apply queue): CV, letter and drafted answers to check, then the person submits."""
    try:
        from . import apply_queue_page
        return apply_queue_page.queue_section(c=c)
    except Exception:
        return ''


def _ready_submit_section(c=None):
    """Filled forms waiting for the person's own Submit click (hidden by CSS when there are none)."""
    try:
        from . import apply_queue_page
        return apply_queue_page.prepared_section(c=c)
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



# ---- Discover reason panel: one headline number, the rest structured --------------------------------------
_REASON0_RE = re.compile(r"^Likelihood\s+(\d+)%\s*[\u2014-]\s*have:\s*(.*?);\s*gaps:\s*(.*)$", re.S)
_PLACEHOLDERS = {'core transferable skills', 'none obvious'}
_READ_PREFIX_RE = re.compile(r"^\s*read full advert:\s*(?:auto-read\s*\([^)]*\):\s*)?", re.I)
_FLAGS_RE = re.compile(r"\s*\[red flags?:\s*(.*?)\]\s*$", re.I | re.S)


def _split_list(text):
    """Split stored semicolon/comma-separated reasons, preserving parenthesized clauses."""
    out, current, depth = [], [], 0
    for char in str(text or ''):
        if char == '(':
            depth += 1
        elif char == ')':
            depth = max(0, depth - 1)
        if char in ';,' and depth == 0:
            part = ''.join(current).strip(' .')
            if part and part.lower() not in _PLACEHOLDERS:
                out.append(part)
            current = []
        else:
            current.append(char)
    part = ''.join(current).strip(' .')
    if part and part.lower() not in _PLACEHOLDERS:
        out.append(part)
    return out


def _clean_chip(item, limit=90):
    """Remove trailing evidence, extract a desirable marker, and wrap at a word boundary."""
    item = str(item or '').strip()
    tag = ""
    desirable = re.search(r"\s+\(desirable(?:,[^()]*)?\)\s*$", item, re.I)
    if desirable:
        tag = "desirable"
        item = item[:desirable.start()].rstrip()
    # Parenthetical examples are useful evidence, but they belong in the title/details.
    item = re.sub(r"\s+\([^()]*\)\s*$", "", item).rstrip(" ,;.")
    if re.match(r"(?i)^none obvious$", item):
        item = "No specific gaps identified"
    if len(item) > limit:
        shortened = item[:limit - 1]
        boundary = shortened.rfind(" ")
        if boundary >= limit // 2:
            shortened = shortened[:boundary]
        item = shortened.rstrip(" ,;:-") + "…"
    return item, tag


def _short_reason(text, limit=118):
    """Keep the leading strength, then the most informative gap in one short line."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = _READ_PREFIX_RE.sub("", text)
    if not text:
        return ""
    # Raw likelihood reasons often concatenate 'have' and 'gaps'; use the left-most strength
    # and the first actual gap only, never the gap dump or trailing advert explanation.
    have_match = re.search(r"\bhave:\s*(.*?)(?:;\s*gaps:|\bgaps:)\s*(.*)$", text, re.I)
    if have_match:
        strength = _split_list(have_match.group(1))
        gap = _split_list(have_match.group(2))
        candidates = [_clean_chip(items[0])[0] if items else "" for items in (strength, gap)]
        text = candidates[0] or "relevant experience"
        if candidates[1]:
            text += " · " + candidates[1]
    else:
        text = _first_sentence(text, limit=limit)
    if len(text) <= limit:
        return text
    short = text[:limit - 1]
    boundary = short.rfind(" ")
    if boundary >= limit // 2:
        short = short[:boundary]
    return short.rstrip(" ,;:-") + "…"


def _json_list(raw):
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    return [str(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else []


def _first_sentence(text, limit=220):
    text = re.sub(r"\s+", ' ', str(text or '')).strip()
    m = re.search(r"(?<=[.!?])\s", text)
    if m and m.start() >= 20:
        text = text[:m.start()]
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '\u2026'


def reason_panel(j, review=None, flags=None):
    """Structure one role's reason text for the Discover reader. Pure: nothing is rescored.

    ``shown`` is the headline likelihood (Track-record adjusted for read roles); ``raw`` is the AI's own read.
    The page shows ONE number; when the two differ it adds a small 'AI read 75% · adjusted to 64%' line.
    ``review`` is the stored read (haves_json/gaps_json) and ``flags`` the stored red flags, when known."""
    reasons = [str(r) for r in (j.get('reasons') or []) if r]
    first = reasons[0] if reasons else ''
    parsed = _REASON0_RE.match(first)
    parsed_details = parsed is not None
    haves, gaps, verdict_src, raw = [], [], '', None
    parsed_red = []
    if parsed:
        raw = int(parsed.group(1))
        haves = _split_list(parsed.group(2))
        rest = parsed.group(3)
        red_match = _FLAGS_RE.search(first)
        if red_match:
            parsed_red = _split_list(red_match.group(1))
        read_note = re.search(r"\s+\(read full advert:\s*(?:auto-read\s*\([^)]*\):\s*)?(.*)$", rest, re.I | re.S)
        if read_note:
            verdict_src = re.sub(r"\s+\[red flags?:.*\]\s*$", "", read_note.group(1), flags=re.I | re.S)
            verdict_src = verdict_src.removesuffix(")").strip()
            rest = rest[:read_note.start()]
        else:
            verdict_src = ""
        red_note = _FLAGS_RE.search(rest)
        if red_note:
            parsed_red = _split_list(red_note.group(1))
            rest = rest[:red_note.start()]
        gaps = _split_list(rest)
        if not re.search(r"[.!?]", verdict_src):
            verdict_src = f"have: {', '.join(haves)}; gaps: {', '.join(gaps)}"
    else:
        verdict_src = first
    if review:
        haves = _json_list(review.get('haves_json')) or haves
        gaps = _json_list(review.get('gaps_json')) or gaps
    if not bool(j.get('is_read')):
        haves, gaps = [], []
    red = list(flags or []) or parsed_red
    fm = _FLAGS_RE.search(verdict_src)
    if fm:
        if not red:
            red = _split_list(fm.group(1))
        verdict_src = verdict_src[:fm.start()]
    verdict = _short_reason(verdict_src or first)
    raw_haves, raw_gaps = haves, gaps
    have_chips = [_clean_chip(item) for item in raw_haves]
    gap_chips = [_clean_chip(item) for item in raw_gaps]
    gap_tags = [tag for _, tag in gap_chips]
    bd = j.get('breakdown') if isinstance(j.get('breakdown'), dict) else {}
    if raw is None and bd.get('likelihood') is not None:
        try:
            raw = int(bd['likelihood'])
        except (TypeError, ValueError):
            pass
    shown = j.get('likelihood')
    is_read = bool(j.get('is_read'))
    adjusted = bool(is_read and raw is not None and shown is not None and int(raw) != int(shown))
    haves = [dict(text=item, title=original) for (item, _), original in zip(have_chips, raw_haves) if item]
    gaps = [dict(text=item, title=original) for (item, _), original in zip(gap_chips, raw_gaps) if item]
    reason_source = (f"have: {', '.join(item['text'] for item in haves)}; gaps: "
                     f"{', '.join(item['text'] for item in gaps)}") if parsed_details else first
    return {'raw': raw if is_read else None, 'shown': shown, 'adjusted': adjusted, 'verdict': verdict,
            'reason_line': _short_reason(reason_source, limit=118),
            'haves': haves, 'gaps': gaps, 'gap_tags': gap_tags,
            'more_haves': max(0, len(haves) - 4), 'more_gaps': max(0, len(gaps) - 4),
            'red_flags': red[:5], 'details': '; '.join(reasons[:5])}


def _reviews_for(conn, ids):
    """({job_id: stored review row}, {job_id: [red flags]}) for the roles shown - empty on any problem."""
    reviews, flags = {}, {}
    if conn is None or not ids:
        return reviews, flags
    try:
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            q = ','.join('?' * len(chunk))
            for r in conn.execute(f"SELECT job_id, haves_json, gaps_json FROM reviews WHERE job_id IN ({q})", chunk):
                reviews[r[0]] = {'haves_json': r[1], 'gaps_json': r[2]}
            for r in conn.execute(f"SELECT job_id, red_flags_json FROM advert_reads WHERE job_id IN ({q})", chunk):
                flags[r[0]] = _json_list(r[1])
    except Exception:
        pass
    return reviews, flags


INLINE_DESC_LIMIT = 20


def dashboard(listed, apps, saved, compact_pay, candidate='', prefs=None, conn=None, pay_by_id=None):
    def load(name):
        return read_resource_text(name)

    saved_set = saved if isinstance(saved, (set, frozenset)) else set(saved or ())
    roles = []
    reviews, red_flags = _reviews_for(conn, [str(j.get('job_id') or '') for j in listed])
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
        entry['rp'] = reason_panel(dict(j, likelihood=entry['likelihood'], is_read=entry['is_read']),
                                   review=reviews.get(jid), flags=red_flags.get(jid))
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
    d = _digest_summary(prefs=prefs, c=conn)
    counts = hero_counts(apps, d, c=conn)
    summary_html = hero_summary_html(counts)
    from . import ui
    _, css_v, _, js_v = ui.studio_assets()
    body = f'''<link rel="stylesheet" href="/assets/studio.css?v={css_v}"><style>{_DIGEST_CSS}</style>
      <script type="application/json" id="studio-data">{data}</script>
      <div id="studio" hidden>
      <div id="jh-today">
        <div class="coastal" data-time-period="morning">{load('coast.svg')}<div><small id="jh-date"></small>
        <h1 id="greeting">Today</h1><p id="jh-welcome" class="jh-welcome"></p><p id="jh-summary" class="jh-summary" data-has-parts="{1 if summary_html else 0}">{summary_html}<span id="jh-open"></span></p>
        <div class="hero-actions"><a class="jh-primary" href="#discover">Review matches →</a>{_read_all_btn(d)}</div>
        <div id="dg-progress" class="dg-prog" role="status" aria-live="polite" hidden></div>
        <div id="hero-notify" class="hero-notify"{' hidden' if counts['ready_submit'] else ''}><label class="rs-pref"><input type="checkbox" data-notify> Notify me when a form is ready</label></div></div></div>
        {_ready_submit_section(c=conn)}
        <div class="today-grid"><div><div class="jh-line"><h2>Top matches</h2><a href="#discover">View all →</a></div>
        <div class="jh-box" id="top-roles"></div></div>
        <div><div class="jh-line"><h2>Today’s list</h2><a href="/stories">Story bank →</a></div>
        <div class="jh-box" id="next-actions"></div></div></div>
        <div class="jh-box mini pipe-strip"><div class="jh-line"><b>My pipeline</b><a href="#pipeline">Open board →</a></div><div id="totals"></div></div>
        {_ready_to_apply_section(c=conn)}
        {_digest_card(prefs=prefs, c=conn, d=d)}
        {_holdback_teaser(prefs=prefs, c=conn)}
      </div>
      <div id="jh-discover" hidden><div class="jh-line"><h1>Discover</h1><button class="btn" id="compact">Table view</button></div>
      <div id="filter-host"></div><div class="jh-box reader"><div id="match-list"></div><div id="job-reader"></div></div></div>
      <div id="jh-pipeline" hidden><div class="jh-line"><h1>My pipeline</h1><a class="jh-primary" href="#discover">+ Discover roles</a></div>
      <p>Move cards to record progress. Nothing is sent to an employer.</p><div id="lanes"></div></div>
      <dialog id="stage-editor"><form method="dialog"><button class="btn" aria-label="Close" style="float:right">×</button></form><div id="stage-body"></div></dialog>
      </div><script src="/assets/studio.js?v={js_v}" defer></script>'''
    return body, ''
