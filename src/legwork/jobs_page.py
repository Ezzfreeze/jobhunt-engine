"""Jobs page (/): open roles to act on + every application, in the shared shell (ui.py).

Keeps the live hooks the app relies on: .cvslot[data-job] / .applyslot[data-job] are re-rendered
from /state every 4s, and .draftcv / .applybtn post draft_cv / apply tasks to /action.
"""
import datetime as dt
import html
import json
import re
from urllib.parse import urlsplit

from . import ui, profile, ui_actions
from .ui import e
from . import report as rp

SRC = {"indeed-browser": "Indeed", "indeed": "Indeed", "reed": "Reed", "linkedin": "LinkedIn", "linkedin-alert": "LinkedIn alert",
       "email-alert": "Email alert", "adzuna": "Adzuna", "websearch": "Web search",
       "civilservice-alert": "Civil Service Jobs alert", "totaljobs-alert": "Totaljobs alert",
       "cvlibrary-alert": "CV-Library alert", "charityjob-alert": "CharityJob alert",
       "jobsacuk-alert": "jobs.ac.uk alert", "indeed-alert": "Indeed alert", "reed-alert": "Reed alert"}
FRESH = {"indeed-browser", "indeed", "reed", "linkedin", "linkedin-alert", "email-alert", "adzuna",
         "civilservice-alert", "totaljobs-alert", "cvlibrary-alert", "charityjob-alert", "jobsacuk-alert", "indeed-alert", "reed-alert"}
DOC = '<svg viewBox="0 0 16 16"><use href="#jh-i-doc"/></svg>'
SEND = '<svg viewBox="0 0 16 16"><use href="#jh-i-send"/></svg>'
ASK = '<svg viewBox="0 0 16 16"><use href="#jh-i-ask"/></svg>'
EXT = '<svg viewBox="0 0 16 16"><use href="#jh-i-ext"/></svg>'
NOPE = '<svg viewBox="0 0 16 16"><use href="#jh-i-nope"/></svg>'
ICON_SPRITE = (
    '<svg hidden aria-hidden="true" style="position:absolute;width:0;height:0;overflow:hidden"><defs>'
    '<symbol id="jh-i-doc" viewBox="0 0 16 16"><path d="M4 2.5h5.5L12 5v8.5H4z"/><path d="M9.5 2.5V5H12"/></symbol>'
    '<symbol id="jh-i-send" viewBox="0 0 16 16"><path d="M2.5 8h9M8.5 4.5L12 8l-3.5 3.5"/></symbol>'
    '<symbol id="jh-i-ask" viewBox="0 0 16 16"><path d="M3 3.5h10a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H7.5L4.5 14v-2.5H3a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1z"/></symbol>'
    '<symbol id="jh-i-ext" viewBox="0 0 16 16"><path d="M6 3.5H3.5v9h9V10M9 3.5h3.5V7M12.5 3.5L7 9"/></symbol>'
    '<symbol id="jh-i-nope" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5"/><path d="M4.2 11.8l7.6-7.6"/></symbol>'
    '<symbol id="jh-i-letter" viewBox="0 0 16 16"><path d="M2.5 4h11v8h-11z"/><path d="M2.5 4.5L8 8.5l5.5-4"/></symbol>'
    '<symbol id="jh-i-star" viewBox="0 0 16 16"><path d="M8 2l1.8 3.7 4 .6-2.9 2.8.7 4L8 11.2 4.4 13.1l.7-4L2.2 6.3l4-.6z"/></symbol>'
    '</defs></svg>'
)
_WHY_RE = re.compile(r"have: (.*?); gaps: (.*?)(?: \(|$)")
_LIKE_PREFIX_RE = re.compile(r"^Likelihood \d+% [—-] ")
_HOURLY_RE = re.compile(r"£\s?(\d+(?:\.\d+)?)\s*(?:an|per|/)\s*h", re.I)
_ANNUAL_RE = re.compile(r"\s*(a year|per annum|p\.?a\.?|annually)\b.*$", re.I)
SKIP_CHIPS = ("wrong level", "people-manager role", "wrong sector", "too far", "pay too low", "not my skills")
READ_CHIP = {"pending": ("not read yet", "Estimate from search results - the full advert read status is unavailable"),
             "estimate": ("not read yet", "Estimated from advert keywords — the full advert hasn't been read yet"),
             "failed": ("not read yet", "Couldn't fetch the advert - open it, or run 'Read new adverts now' later"),
             "needs_browser": ("needs browser read", "This site needs a real browser - Apply hands it to your AI, or open it yourself")}

def safe_href(value: str) -> str:
    """Escape only absolute HTTP(S) links; unsafe job links render as non-links."""
    raw = str(value or "").strip()
    try:
        parsed = urlsplit(raw)
        return e(raw) if parsed.scheme.lower() in ("http", "https") and parsed.netloc else ""
    except ValueError:
        return ""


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
        pdf_url = ui.safe_href(st.get("cv_url"), allow_relative=True)
        docx_url = ui.safe_href(st.get("cv_docx"), allow_relative=True)
        if pdf_url:
            return (f'<span class="cv-ready-state" role="status">CV ready - </span>'
                    f'<a class="cv-ready" aria-label="Open PDF" href="{pdf_url}" target="_blank" rel="noopener">Open PDF</a>'
                    + (f' / <a class="cv-ready-docx" aria-label="Open DOCX" href="{docx_url}">DOCX</a>'
                       if docx_url else ""))
    if st.get("draft") in ("queued", "doing"):
        created = st.get("draft_created_at")
        timed_out = ui_actions.is_timed_out(created)
        reason = f' <span class="cv-error" role="status">{e(st.get("draft_error"))}</span>' if st.get("draft_error") else ""
        if timed_out:
            return (f'<span class="cv-error" role="status">Taking longer than usual — Retry</span>{reason} '
                    f'<button class="btn xs draftcv" data-job="{e(jid)}">Retry</button>')
        return '<span class="btn xs icon ghost busy" title="Building your CV - a few seconds">Building CV…</span>'
    if st.get("draft") == "failed":
        reason = st.get("draft_error") or "The CV could not be built."
        return (f'<span class="cv-error" role="status">{e(reason)}</span> '
                f'<button class="btn xs draftcv" data-job="{e(jid)}">Retry CV</button>')
    return f'<button class="btn xs draftcv" data-job="{e(jid)}" title="Draft a tailored CV">Draft CV</button>'


LETTER = '<svg viewBox="0 0 16 16"><use href="#jh-i-letter"/></svg>'


def render_coverslot(jid, st):
    """Cover letter: write (your AI, in the background) -> 'writing...' -> open the preview page."""
    c = (st or {}).get("cover") or {}
    s = c.get("state")
    if s == "writing":
        if ui_actions.is_timed_out(c.get("created_at"), timeout=ui_actions.COVER_TIMEOUT_SECONDS):
            return (f'<span class="cv-error" role="status">Taking longer than usual — Retry</span> '
                    f'<button class="btn xs coverbtn" data-job="{e(jid)}">Retry letter</button>')
        return f'<span class="btn xs icon ghost busy" title="Writing your letter - your AI drafts it, then checks it">{LETTER}</span>'
    if s == "done":
        tip = "Cover letter ready - open it" + (f" ({c['flags']} sentence(s) to check)" if c.get("flags") else "")
        return f'<a class="btn xs icon ghost done" href="/cover/{e(jid)}" title="{e(tip)}">{LETTER}</a>'
    tip = "Write a cover letter (your AI drafts, a second pass checks every claim)" if s != "failed" else (
        "The last attempt failed - click to try again")
    error = f'<span class="cv-error" role="status">{e(c.get("error") or "The cover letter could not be written.")}</span> ' if s == "failed" else ""
    return error + f'<button class="btn xs coverbtn" data-job="{e(jid)}" title="{tip}">{"Retry letter" if s == "failed" else "Write letter"}</button>'


def render_queueslot(jid, state=None):
    from .apply_queue_page import render_queueslot as _r
    return _r(jid, state)


def render_apply(jid, st):
    st = st or {}
    ap = st.get("apply", "none")
    if ap == "failed":
        reason = e(st.get("apply_error") or "The application could not be prepared.")
        return (f'<span class="cv-error" role="status">{reason}</span> '
                f'<button class="btn xs applybtn" data-job="{e(jid)}">Retry</button>')
    if ap in ("queued", "doing") and ui_actions.is_timed_out(st.get("apply_created_at"), timeout=ui_actions.APPLY_TIMEOUT_SECONDS):
        reason = f' <span class="cv-error" role="status">{e(st.get("apply_error"))}</span>' if st.get("apply_error") else ""
        return (f'<span class="cv-error" role="status">Taking longer than usual — Retry</span>{reason} '
                f'<button class="btn xs applybtn" data-job="{e(jid)}">Retry</button>')
    label = {"applied": "Applied", "prepared": "Ready - you submit", "done": "Prepared", "queued": "Apply queued - your AI starts shortly", "doing": "With your AI - you submit"}.get(ap)
    if label:
        return f'<span class="btn xs icon ghost busy" title="{label}">{SEND}</span>'
    return f'<button class="btn xs icon ghost applybtn" data-job="{e(jid)}" title="Legwork prepares the form — you review and press Submit yourself">{SEND}</button>'


def short_why(reasons):
    """'has documentation, process maps · lacks formal UAT' from the scorer's long reason."""
    r0 = (reasons or [""])[0]
    m = _WHY_RE.search(r0)
    if not m:
        return _LIKE_PREFIX_RE.sub("", r0)[:90]
    have = [x.strip() for x in m.group(1).split(",") if x.strip()][:2]
    gaps = [x.strip() for x in m.group(2).split(",") if x.strip() and x.strip() != "none obvious"][:1]
    out = "has " + ", ".join(have) if have else ""
    if gaps:
        out += (" · " if out else "") + "lacks " + gaps[0]
    return out


_DAY_RE = re.compile(r"per\s+day|/\s*day|a\s+day|daily", re.I)


def compact_pay(j):
    """£28–35k / £16.15/h / £35k - one format so the column scans."""
    t = (j.get("salary_text") or "")
    m = _HOURLY_RE.search(t) if t else None
    if m:
        return f"£{m.group(1)}/h"
    lo, hi = j.get("salary_min"), j.get("salary_max")
    if not lo and not hi:
        try:
            from .score import parse_salary
            lo, hi = parse_salary(t)
        except Exception:
            lo = hi = None
    per_day = bool(t) and bool(_DAY_RE.search(t))
    nums = [float(v) for v in (lo, hi) if v]
    if per_day:   # the salary parser annualises day rates; show the rate the advert gave
        raw_nums = [float(x.replace(",", "")) for x in re.findall(r"£\s*([\d,]+(?:\.\d+)?)", t)]
        nums = [n for n in raw_nums if 0 < n < 5000] or nums
    if nums and (per_day or max(nums) < 2000):
        # day rates (£450-520) and hourly rates (£36-47) are not annual salaries in thousands
        unit = "/day" if per_day or max(nums) >= 100 else "/h"
        a_, b_ = int(round(min(nums))), int(round(max(nums)))
        return f"£{a_}{unit}" if a_ == b_ else f"£{a_}–{b_}{unit}"
    if lo and hi and int(lo) != int(hi):
        return f"£{lo / 1000:.0f}–{hi / 1000:.0f}k"
    if lo or hi:
        val = lo or hi
        return f"£{val / 1000:.0f}k"
    return "—"


def _days(iso):
    try:
        return (dt.date.today() - dt.date.fromisoformat(str(iso)[:10])).days
    except Exception:
        return None


READ_SEGMENT_MIN = 10   # open on "Read" only once at least this many roles have been read in full


def default_segment(read_n: int, total: int) -> str:
    """Which Discover segment opens first: Read once >= 10 adverts are read, otherwise All (a thin read
    list would hide most of the board)."""
    return "read" if read_n >= READ_SEGMENT_MIN else "all"


def build(scored, prefs, state, apps, today=None, reads=None, ask_ai=False, saved=None, track_predictions=None, conn=None):
    """reads: {job_id: 'read'|'pending'|'needs_browser'|'failed'} from advert_read.read_states (None = don't show)."""
    if track_predictions is not None:
        from . import track_record
        if not track_record.enabled(prefs):
            track_predictions = None
    skipped = [a for a in apps if (a.get("stage") or "").lower() == "skipped"]
    apps = [a for a in apps if (a.get("stage") or "").lower() != "skipped"]   # skipped = never sent
    apps_all = list(apps)
    from . import score as scoremod
    bar = prefs["report"]["min_score_to_list"]
    listed = [j for j in scored if not j["excluded"] and j["score"] >= bar
              and (j.get("status") or "new") not in rp.HIDDEN_STATUS]
    is_read = lambda j: bool(j.get("is_read")) if j.get("is_read") is not None else (
        reads.get(str(j.get("job_id") or ""), "pending") == "read" and scoremod.advert_is_read(j)
        if reads is not None else scoremod.advert_is_read(j))
    listed = scoremod.sort_by_likelihood(listed)
    unread = sum(1 for j in listed if not is_read(j))
    dream = sum(1 for j in listed if j["track"] == "dream")
    remote = sum(1 for j in listed if j["workstyle"] == "remote")
    # ---- open roles: title + company / top reason / optional personal track-record line
    from . import dupes as _dupes
    from .apply_queue_page import render_queueslot as _render_queueslot
    _tr_format = None
    if track_predictions is not None:
        from . import track_record
        _tr_format = track_record.format_html
    from . import suspicious as suspicious_mod
    flagged_rows = []
    hidden_feedback = []
    suspicious_rows = {}
    if conn is not None:
        try:
            suspicious_mod.ensure_table(conn)
            suspicious_rows = {r["job_id"]: dict(r) for r in conn.execute(
                "SELECT job_id,legitimacy,reason,evidence_json FROM suspicious_flags WHERE legitimacy IN ('check','suspicious')")}
            flagged_rows = [dict(r) for r in conn.execute(
                "SELECT j.job_id,j.title,j.company,j.url,f.reason,f.evidence_json FROM jobs j "
                "JOIN suspicious_flags f ON f.job_id=j.job_id WHERE j.status='flagged' ORDER BY f.flagged_at DESC")]
            try:
                hidden_feedback = [dict(r) for r in conn.execute(
                    "SELECT DISTINCT j.job_id,j.title,j.company FROM jobs j JOIN fit_feedback f ON f.job_id=j.job_id "
                    "WHERE j.status='skipped' AND coalesce(f.reason,'') LIKE 'off-target title (triage): %' "
                    "ORDER BY f.created_at DESC")]
            except Exception:
                hidden_feedback = []
        except Exception:
            flagged_rows, suspicious_rows = [], {}
    rows = []
    pay_by_id = {}
    top_pay = 0
    try:
        from . import apply_queue
        qstates = apply_queue.states(c=conn)
    except Exception:
        qstates = {}
    for idx, j in enumerate(listed):
        jid = str(j.get("job_id") or "")
        st = state.get(jid, {})
        bd = j.get("breakdown") or {}
        is_role_read = is_read(j)
        like = j.get("likelihood", bd.get("likelihood"))
        if like is not None and not is_role_read:
            like = min(int(like), scoremod.UNREAD_CAP)
        src = (j.get("source") or "").lower()
        pay_num = rp._pay_num(j)
        if pay_num > top_pay:
            top_pay = pay_num
        cpay = compact_pay(j)
        pay_by_id[jid] = cpay
        raw_money = rp._money(j)
        pay = _ANNUAL_RE.sub("", raw_money).strip() or raw_money
        factors = scoremod.ranking_factors(j)
        bdt = (f"Ranking factors: fit {factors.get('fit', 0)}/60 · pay {factors.get('money', 0)}/15 · location {factors.get('location', 0)}/15"
               f" · speed {factors.get('speed', 0)}/5 · track +{factors.get('track_bonus', 0)} · freshness {factors.get('fresh', 0)}")
        factors_display = (f"fit {factors.get('fit', 0)} · pay {factors.get('money', 0)} · loc {factors.get('location', 0)} · "
                           f"speed {factors.get('speed', 0)} · track {factors.get('track_bonus', 0)}")
        if is_role_read and track_predictions is not None and jid in track_predictions:
            calibrated = track_predictions[jid].get("adjusted")
            if calibrated is not None:
                like = calibrated
        elif is_role_read and j.get("display_likelihood") is not None:
            like = j["display_likelihood"]
        label = scoremod.likelihood_label(like, is_role_read)
        likelihood_tip = "Likelihood estimate — advert not read yet" if not is_role_read else "Likelihood from the full advert read"
        full_why = "; ".join((j.get("reasons") or [])[:2])
        why = short_why(j.get("reasons"))
        dupe = st.get("applied_here")
        if dupe:
            why = f"{dupe} other application{'s' if dupe > 1 else ''} at this employer · " + why
        if rp._is_contract(j):
            why = "contract · " + why
        meta = " · ".join(x for x in [e(j.get("company") or "Company n/a"), e(j.get("location") or "—")] if x)
        fade = max(.7, 1 - idx * .08)   # floor .7 keeps primary text >= 4.5:1 (design/AUDIT-2026-12.md)
        ejid = e(jid)
        legitimacy = suspicious_rows.get(jid)
        block_phrase = profile.title_block_candidate(j.get("title") or "")
        block_button = (f'<button class="btn xs ghost" data-block-title="{e(block_phrase)}" title="Block titles like this">Block title</button>'
                        if block_phrase else "")
        legitimacy_chip = (f'<span class="tg c-amber" title="{e(legitimacy["reason"])}">Check employer</span>'
                           if legitimacy and legitimacy.get("legitimacy") == "check" else "")
        ask = (f'<button class="btn xs icon ghost askrow" data-askjob="{ejid}" '
               f'data-label="{e((j.get("title") or "Role") + " @ " + (j.get("company") or "?"))}" '
               f'title="Ask AI about this job" aria-label="Ask AI about this job">{ASK}</button>') if ask_ai else ""
        read_state = reads.get(jid, "pending") if reads is not None else "pending"
        rstate = "read" if is_read(j) else read_state
        if rstate == "pending" and not is_role_read:
            rstate = "estimate"
        track_html = ""
        if _tr_format is not None and jid in track_predictions:
            track_html = _tr_format(track_predictions[jid])
        rchip = ""
        if rstate != "read":
            lab, tip = READ_CHIP.get(rstate, READ_CHIP["pending"])
            rchip = f'<span class="tg unread" title="{e(tip)}">{e(lab)}</span>'
        also = _dupes.also_on(j, SRC)
        alsochip = (f'<span class="tg" title="Also listed on {e(", ".join(also))}">also on: {e(", ".join(also[:3]))}</span>'
                    if also else "")
        etitle = e(j.get("title") or "Role")
        eurl = ui.safe_href(j.get("url"))
        job_link = f'<a class="tt" href="{eurl}" target="_blank" rel="noopener">{etitle}</a>' if eurl else f'<span class="tt">{etitle}</span>'
        open_link = f'<a class="btn xs icon ghost" href="{eurl}" target="_blank" rel="noopener" title="Open the advert">{EXT}</a>' if eurl else ''
        ework = e(j["workstyle"])
        qstr = e((str(j.get("title") or "") + " " + str(j.get("company") or "") + " " + str(j.get("location") or "")).lower())
        rows.append(f"""<tr style="--fade:{fade:.2f}" data-job="{ejid}" data-read="{1 if rstate == 'read' else 0}" data-rank="{j.get('_ranking_score', j.get('score', 0))}" data-track="{j['track']}" data-work="{ework}" data-pay="{pay_num}"
 data-fresh="{1 if src in FRESH else 0}" data-q="{qstr}">
 <td class="r mono" title="{e(bdt)}"><span class="role-likelihood" title="{e(likelihood_tip)}">{e(label)}</span></td>
 <td class="role"><div class="trunc">{job_link} <span class="dimmer">{meta}</span></div>
  <div class="sub2 trunc" title="{e(full_why)} (source: {e(SRC.get(src, src or 'seed'))})">{rchip}{alsochip}{legitimacy_chip}<span class="tg">{ework}</span><span class="tg">{'Dream' if j['track'] == 'dream' else 'Stop-gap'}</span><span class="whyt">{e(why)}</span></div>{track_html}</td>
 <td class="mono r factors-col" title="{e(bdt)}">{e(factors_display)}</td>
 <td class="r mono" title="{e(pay)}">{e(cpay)}</td>
 <td class="r"><span class="acts">{ask}<span class="cvslot" data-job="{ejid}">{render_cvslot(jid, st)}</span>
  <span class="coverslot" data-job="{ejid}">{render_coverslot(jid, st)}</span>
  <span class="qslot" data-job="{ejid}">{_render_queueslot(jid, qstates.get(jid))}</span>
  <span class="applyslot" data-job="{ejid}">{render_apply(jid, st)}</span>
  {open_link}
  <button class="btn xs icon ghost nfm" data-job="{ejid}" data-title="{e(j.get('title') or '')}" title="Not for me - take it off the board and say why">{NOPE}</button>
  {block_button}</span></td></tr>""")

    filters = [("all", "All"), ("dream", "Dream"), ("stopgap", "Stop-gap"), ("remote", "Remote"), ("hybrid", "Hybrid"),
               ("pay", f"£{prefs['salary']['floor'] // 1000}k+"), ("fresh", "Fresh"),
               ("flagged", f"Flagged ({len(flagged_rows) + len(hidden_feedback)})")]
    ronly = ""
    if reads is not None:
        read_n = sum(1 for j in listed if is_read(j))
        seg = default_segment(read_n, len(listed))
        tip = ("Only roles whose full advert has been read" if read_n else
               "Nothing read yet - press 'Read new adverts now' and read roles will show first")
        # The checkbox stays (hidden) as the hook the page script and tests use; the segments drive it.
        ronly = (f'<input type="checkbox" class="ronly-cb" tabindex="-1" aria-hidden="true" id="ronly"{" checked" if seg == "read" else ""}>'
                 f'<span class="rseg" role="group" aria-label="Which roles to show" title="{tip}" data-default="{seg}">'
                 + "".join(f'<button type="button" data-rs="{k}" aria-pressed="{"true" if k == seg else "false"}">{lab} ({n})</button>'
                           for k, lab, n in (("read", "Read", read_n), ("all", "All", len(listed)),
                                             ("unread", "Unread", len(listed) - read_n)))
                 + '</span>')
    fhtml = "".join(f'<button class="fbtn{" on" if k == "all" else ""}" data-f="{k}">{l}</button>' for k, l in filters)
    acts_w = 240 if ask_ai else 200   # CV + cover + apply + "Not for me" (+ "Ask AI about this job")
    open_panel = f"""<section class="panel">
 <div class="ph"><h2>Open roles</h2><span class="sub" id="cnt">{len(listed)} above the bar ({bar}+)</span>
  <div class="tools">{ronly}<input id="q" class="search" type="search" placeholder="Search roles" autocomplete="off"><span class="seg-group fg">{fhtml}</span></div></div>
 <table class="t fixed two jobs"><colgroup><col style="width:112px"><col><col style="width:210px"><col style="width:104px"><col style="width:{acts_w}px"></colgroup>
 <thead><tr><th class="r" title="Likelihood of getting an interview">Likely</th><th>Role · company · why</th><th class="r" title="The factors used to rank roles; not a separate score">Ranking factors</th><th class="r">Pay</th><th class="r" title="draft CV · prepare application · open advert">Actions</th></tr></thead>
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
        safe_url = ui.safe_href(url)
        link = f'<a class="{cls}" href="{safe_url}" target="_blank" rel="noopener">{title}</a>' if safe_url else f'<span class="{cls}">{title}</span>'
        age_fade = f' style="opacity:{max(.5, 1 - max(0, k - len(live)) * .05):.2f}"' if kind == "wait" else ""
        quiet_row = (' class="closedrow" hidden' if kind == "closed" else
                     ' class="olderrow" hidden' if kind == "wait" and k >= len(live) + 8 else "")
        pr = a.get("prep") or {}
        prep = ""
        if a.get("app_id") and (kind == "live" or pr):
            lbl = {"ready": "Prep ✓", "building": "Prep…", "failed": "Prep !"}.get(pr.get("status"), "Prep")
            prep = (f' <a class="lnk" style="font-size:12px" href="/prep/{int(a["app_id"])}" '
                    f'title="Interview prep pack: likely questions, your stories, questions to ask">{lbl}</a>')
        if pr.get("follow_up") and kind != "closed":
            prep += f' <span class="dimmer" style="font-size:12px" title="From your post-interview notes">follow up {e(pr["follow_up"][5:])}</span>'
        detail = ""
        if stg == "prepared":
            detail = '<div class="dimmer" style="font-size:12px">Waiting for you to submit - Legwork marks it applied when the confirmation email arrives</div>'
        elif stg == "closed" and a.get("closed_note"):
            detail = f'<div class="dimmer" style="font-size:12px">{e(a["closed_note"])}</div>'
        elif stg == "applied" and a.get("confirmation_at"):
            proof = (str(a.get("confirmation_source") or "email") + " message " + str(a.get("confirmation_ref") or ""))
            detail = (f'<div class="dimmer" style="font-size:12px" title="{e(proof)}">'
                      f'Applied · confirmed by email {e(str(a["confirmation_at"])[:10])}</div>')
        arows.append(f'<tr{quiet_row}{age_fade if not quiet_row else ""}><td>{stage}</td><td class="trunc">{link} <span class="dimmer">{e(a.get("company") or "")}</span>{prep}{detail}</td>'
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

    flagged_html = ""
    if flagged_rows or hidden_feedback:
        flagged_items = []
        for item in flagged_rows:
            try:
                evidence = json.loads(item.get("evidence_json") or "[]")
            except ValueError:
                evidence = []
            evidence_text = "; ".join(str(row.get("evidence") or "") for row in evidence if isinstance(row, dict))
            flagged_items.append(
                f'<li><b>{e(item.get("title") or "Role")}</b> · {e(item.get("company") or "Company n/a")} '
                f'<span class="dimmer">{e(item.get("reason") or "suspicious listing")} {e(evidence_text)}</span> '
                f'<button class="btn xs" data-restore-flag="{e(item["job_id"])}">It\'s fine, restore</button>'
                f'<button class="btn xs ghost" data-remove-flag="{e(item["job_id"])}">Remove</button></li>')
        for item in hidden_feedback:
            flagged_items.append(
                f'<li><b>{e(item.get("title") or "Role")}</b> · {e(item.get("company") or "Company n/a")} '
                f'<span class="dimmer">off-target title (triage)</span> '
                f'<button class="btn xs" data-undo-triage="{e(item["job_id"])}">Restore to board</button></li>')
        flagged_html = ('<section class="panel" id="hidden-roles" hidden><div class="ph"><h2>Flagged</h2>'
                        f'<span class="sub">{len(flagged_rows)} suspicious · {len(hidden_feedback)} off-target title(s)</span></div>'
                        f'<ul class="flagged-list">{"".join(flagged_items)}</ul></section>')
    body = f"""{ICON_SPRITE}<div class="head"><div><h1>Jobs</h1>
 <p class="lede">Roles worth applying to today, scored against your CV - and where every application stands.</p></div>
 <div><button class="btn sm" data-run="advert_read" title="Your AI reads the full advert of new roles and rescores them (also runs after every harvest)">Read new adverts now</button></div></div>
<style>.tg.unread{{color:var(--amber-700,#b45309);border-color:currentColor}}.ronly{{display:inline-flex;align-items:center;gap:6px;font-size:12px;margin-right:8px;white-space:nowrap}}
.nfmpop{{position:absolute;z-index:30;width:300px;padding:12px;border:1px solid var(--gray-400,#444);border-radius:8px;background:var(--bg-100,#111);box-shadow:0 8px 24px rgba(0,0,0,.35);font-size:12px}}
.nfmpop .chips{{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}}.nfmpop .chips button{{font-size:11px;padding:2px 8px;border-radius:999px;border:1px solid var(--gray-500,#666);background:none;color:inherit;cursor:pointer}}
.nfmpop .chips button.on{{background:var(--blue-700,#2563eb);border-color:var(--blue-700,#2563eb);color:var(--bg-200,#fff)}}.nfmpop input{{width:100%;box-sizing:border-box;margin-bottom:8px}}.nfmpop .row{{display:flex;gap:8px;justify-content:flex-end}}</style>
{strip}{open_panel}{flagged_html}{apps_panel}"""
    script = r"""
(()=>{const rows=[...document.querySelectorAll('table.jobs tbody tr[data-track]')];let f='all';const q=document.getElementById('q');
const ro=document.getElementById('ronly');const segs=[...document.querySelectorAll('.rseg [data-rs]')];
let seg=(document.querySelector('.rseg')||{dataset:{}}).dataset.default||'all';
try{const sv=localStorage.getItem('legwork-discover-seg');if(sv&&segs.some(b=>b.dataset.rs===sv)&&!(sv==='read'&&!rows.some(r=>r.dataset.read==='1')))seg=sv}catch(e){}
function setSeg(k,keep){seg=k;segs.forEach(b=>b.setAttribute('aria-pressed',b.dataset.rs===k?'true':'false'));if(ro)ro.checked=k==='read';
 if(!keep){try{localStorage.setItem('legwork-discover-seg',k)}catch(e){}}}
const floor=""" + str(prefs["salary"]["floor"]) + r""";
function apply(){const s=(q.value||'').toLowerCase();let n=0;rows.forEach(r=>{const d=r.dataset;let ok=f!=='flagged'&&r.isConnected&&(!s||d.q.includes(s));
 if(f==='dream')ok=ok&&d.track==='dream';if(f==='stopgap')ok=ok&&d.track!=='dream';if(f==='remote')ok=ok&&d.work==='remote';
 if(f==='hybrid')ok=ok&&d.work==='hybrid';if(f==='pay')ok=ok&&+d.pay>=floor;if(f==='fresh')ok=ok&&d.fresh==='1';
 if(segs.length&&seg==='read'&&d.read==='0')ok=false;if(segs.length&&seg==='unread'&&d.read!=='0')ok=false;
 r.hidden=!ok;if(ok)n++});document.getElementById('none').hidden=n>0||!rows.length;
 document.getElementById('cnt').textContent=segs.length?n+' shown':n+' of '+rows.length+' shown'}
document.querySelectorAll('.fg [data-f]').forEach(b=>b.addEventListener('click',()=>{document.querySelectorAll('.fg [data-f]').forEach(x=>x.classList.remove('on'));b.classList.add('on');f=b.dataset.f;apply();const hidden=document.getElementById('hidden-roles');if(hidden)hidden.hidden=f!=='flagged'}));
q.addEventListener('input',apply);
if(ro){segs.forEach(b=>b.addEventListener('click',ev=>{setSeg(b.dataset.rs,!ev.isTrusted);apply()}));
 ro.addEventListener('change',()=>{setSeg(ro.checked?'read':'all');apply()});setSeg(seg,true);apply()}
const CHIPS=""" + json.dumps(list(SKIP_CHIPS)) + r""";let pop=null;
document.addEventListener('click',async ev=>{const undo=ev.target.closest('[data-undo-triage]');if(undo){undo.disabled=true;const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'restore_triage',job_id:undo.dataset.undoTriage})}).then(x=>x.json()).catch(()=>({ok:false}));if(!r.ok){undo.disabled=false;toast(r.error||'Could not restore');return}toast('Role restored');location.reload();return}
 const restore=ev.target.closest('[data-restore-flag]'),remove=ev.target.closest('[data-remove-flag]');const b=restore||remove;if(!b)return;
 b.disabled=true;const action=restore?'restore_flag':'remove_flag';const jid=b.dataset.restoreFlag||b.dataset.removeFlag;
 const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,job_id:jid})}).then(x=>x.json()).catch(()=>({ok:false}));
 if(!r.ok){b.disabled=false;toast(r.error||'Could not update flag');return}toast(restore?'Restored to Discover':'Removed');location.reload()});
document.addEventListener('click',async ev=>{const b=ev.target.closest('[data-block-title]');if(!b)return;const phrase=b.dataset.blockTitle;
 const p=await fetch('/profile/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},body:JSON.stringify({action:'title_block_preview',phrase})}).then(x=>x.json()).catch(()=>({ok:false}));
 if(!p.ok){toast(p.error||'Could not preview title block');return}if(!confirm(`Block \"${phrase}\"? This would hide ${p.would_hide} role(s) on your board.`))return;
 const s=await fetch('/profile/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},body:JSON.stringify({action:'title_block_save',phrase})}).then(x=>x.json()).catch(()=>({ok:false}));
 if(!s.ok){toast(s.error||'Could not save title block');return}toast('Title block saved; board rescored');location.reload()});
function closePop(){if(pop){pop.remove();pop=null}}
document.addEventListener('click',ev=>{const b=ev.target.closest('.nfm');if(!b){if(pop&&!ev.target.closest('.nfmpop'))closePop();return}
 ev.stopPropagation();closePop();const sel=new Set();pop=document.createElement('div');pop.className='nfmpop';pop.setAttribute('role','dialog');
 const t=document.createElement('b');t.textContent='Not for me: '+(b.dataset.title||'this role');pop.appendChild(t);
 const hint=document.createElement('div');hint.className='dimmer';hint.textContent='Why? (optional) - your AI uses this to judge similar roles.';pop.appendChild(hint);
 const cw=document.createElement('div');cw.className='chips';CHIPS.forEach(c=>{const x=document.createElement('button');x.type='button';x.textContent=c;
  x.addEventListener('click',()=>{sel.has(c)?sel.delete(c):sel.add(c);x.classList.toggle('on')});cw.appendChild(x)});pop.appendChild(cw);
 const inp=document.createElement('input');inp.className='search';inp.maxLength=200;inp.placeholder='One line, e.g. "I want analyst roles, not managing a team"';pop.appendChild(inp);
 const row=document.createElement('div');row.className='row';const cancel=document.createElement('button');cancel.className='btn sm';cancel.textContent='Cancel';
 const ok=document.createElement('button');ok.className='btn sm primary';ok.textContent='Remove from board';row.append(cancel,ok);pop.appendChild(row);
 cancel.addEventListener('click',closePop);
 ok.addEventListener('click',()=>{ok.disabled=true;fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({action:'skip_job',job_id:b.dataset.job,reason:inp.value,chips:[...sel]})}).then(r=>r.json()).then(r=>{
  if(!r.ok){toast(r.error||'Could not skip');ok.disabled=false;return}
  const tr=b.closest('tr')||rows.find(x=>x.dataset.job===b.dataset.job);if(tr)tr.remove();apply();closePop();toast('Off the board - thanks, your AI will judge similar roles with this in mind')})
  .catch(()=>{ok.disabled=false;toast('Could not reach the app')})});
 document.body.appendChild(pop);const rc=b.getBoundingClientRect();pop.style.top=(window.scrollY+rc.bottom+6)+'px';
 pop.style.left=Math.max(8,window.scrollX+rc.right-300)+'px';inp.focus();
 pop.addEventListener('keydown',k=>{if(k.key==='Escape')closePop();if(k.key==='Enter')ok.click()})});
function post(job,action,btn){btn.disabled=true;
 actionRequest('/action',{job_id:job,action},{'Content-Type':'application/json'},btn).then(data=>{
  if(!data.ok){btn.disabled=false;toast(data.error||'Could not queue');return}
  toast(action==='draft_cv'?'Building your CV - a few seconds':action==='cover_letter'?'Writing your letter - your AI drafts it, then checks every claim':'Handed to your AI - it prepares the application and stops before Submit');setTimeout(refresh,500)})}
document.addEventListener('click',ev=>{const b=ev.target.closest('.draftcv,.applybtn');if(b)post(b.dataset.job,b.classList.contains('draftcv')?'draft_cv':'apply',b)});
document.addEventListener('click',ev=>{const b=ev.target.closest('.queuebtn');if(!b)return;b.disabled=true;const on=b.dataset.queued!=='1';
 fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({job_id:b.dataset.job,action:'apply_queue',on})})
 .then(r=>r.json()).then(d=>{b.disabled=false;if(!d.ok){toast(d.error||'Could not queue');return}
 toast(on?'Queued - Legwork prepares the form; you review and press Submit yourself.':'Removed from the queue');
 window.dispatchEvent(new Event('aq-changed'));setTimeout(refresh,300)})
 .catch(()=>{b.disabled=false;toast('Could not reach the app')})});
document.addEventListener('click',ev=>{const b=ev.target.closest('.coverbtn');if(b)post(b.dataset.job,'cover_letter',b)});
function refresh(){fetch('/state',{cache:'no-store'}).then(r=>r.json()).then(m=>{const on=[...document.querySelectorAll('.cvslot[data-job]')].map(x=>x.dataset.job);
 const live=Object.keys(m).filter(j=>m[j]&&m[j].cvslot);
 if(on.length!==live.length||on.some(j=>!live.includes(j))){location.reload();return}
 // Compare server strings; the browser expands self-closing SVG tags during serialization.
 for(const row of rows){const state=m[row.dataset.job];if(!row.isConnected||!state)continue;
  for(const [slot,key] of [['cvslot','cvslot'],['applyslot','apply'],['coverslot','cover'],['qslot','queue']]){
   const node=row.querySelector('.'+slot),html=state[key];if(!node||!html||node._rendered===html)continue;
   node._rendered=html;const next=document.createElement('template');next.innerHTML=html;
   if(node.innerHTML!==next.innerHTML)node.replaceChildren(next.content)
  }}}).catch(()=>{})}
setInterval(refresh,4000);
(()=>{const jid=new URLSearchParams(location.search).get('job');if(!jid)return;const r=document.querySelector('table.jobs tr[data-job="'+CSS.escape(jid)+'"]');
 if(r){r.classList.add('jh-focus');r.scrollIntoView({block:'center'})}})();
const so=document.getElementById('showolder');if(so)so.addEventListener('click',()=>{const rs=[...document.querySelectorAll('.olderrow')];const show=rs[0]&&rs[0].hidden;rs.forEach(r=>r.hidden=!show);so.textContent=(show?'Hide ':'Show ')+rs.length+' older waiting '+(show?'▴':'▾')});
const sc=document.getElementById('showclosed');if(sc)sc.addEventListener('click',()=>{const rs=[...document.querySelectorAll('.closedrow')];const show=rs[0]&&rs[0].hidden;
 rs.forEach(r=>{r.hidden=!show;r.style.opacity=.5});sc.textContent=(show?'Hide ':'Show ')+rs.length+' closed '+(show?'▴':'▾')});})();"""
    from .studio import dashboard
    studio, client = dashboard(listed, apps, saved, compact_pay, (prefs.get('candidate') or {}).get('name'),
                               prefs=prefs, conn=conn, pay_by_id=pay_by_id)
    return studio + '<div id="classic">' + body + '</div>', script + '\n' + client
