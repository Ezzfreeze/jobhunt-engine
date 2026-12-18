"""Automations control page (/automations): every sweep, its health, history, re-trigger and pause."""
import datetime as dt
import sys

from . import extension_status, ui
from .ui import e
from .automation import TASK_NAME

HEALTH = {  # label, chip class
    "healthy": ("Healthy", "c-green"), "warn": ("Degraded", "c-amber"), "stale": ("Overdue", "c-amber"),
    "failed": ("Failed", "c-red"), "never": ("Never run", "c-gray"), "queued": ("Queued", "c-blue"),
    "running": ("Running", "c-blue"), "paused": ("Paused", "c-gray"), "off": ("Off", "c-gray"),
}
RUN_STATUS = {"ok": ("Success", "c-green"), "warn": ("Degraded", "c-amber"), "failed": ("Failed", "c-red")}
RUN_FILL = {"ok": "var(--green-700)", "warn": "var(--amber-700)", "failed": "var(--red-700)"}
METHOD = {"scheduler": "scheduler", "browser": "chrome", "gmail": "gmail", "scraper": "jobspy", "ai": "claude", "builder": "local", "portal": "bun", "imap": "imap"}
SHORT = {"reed": "Reed", "indeed": "Indeed", "linkedin": "LI", "alerts": "Alerts"}
ATTN = ("warn", "stale", "failed", "never")

CSS = r"""
.auto-soon{margin:4px 2px 16px;color:var(--gray-700);font-size:12px}
.auto-view details.keyrow summary{cursor:pointer}.auto-view details.keyrow p{margin:6px 0 0}
.auto-view .panel{border-radius:17px;min-width:0;overflow-x:auto}
.auto-view .ph h2{font:400 23px/1.25 Georgia,serif;letter-spacing:-.035em}
.auto-view .ph .sub,.auto-view .alert .aw{white-space:normal;overflow-wrap:anywhere}
.auto-view .alert{height:auto;min-height:52px;flex-wrap:wrap;padding-block:10px}
.auto-view .t.auto{min-width:1030px}.auto-view .t.dense{min-width:768px}.auto-view .t.two{min-width:360px}
.auto-view .t tbody tr:hover{background:color-mix(in srgb,var(--green-700) 6%,transparent)}
.auto-view .t :is(select,input){background:var(--bg-100);color:var(--gray-1000);border:1px solid var(--ctl);border-radius:8px;min-height:30px}
.auto-view .keyrow{flex-wrap:wrap;height:auto;gap:10px}
.auto-view .chart svg{min-width:560px}.auto-view .ax text{fill:var(--gray-900)}
.auto-tabs{display:flex;gap:4px;border-bottom:1px solid var(--gray-300);margin:-4px 0 20px;overflow-x:auto;scrollbar-width:none}
.auto-tabs::-webkit-scrollbar{display:none}
.auto-tab{position:relative;display:inline-flex;align-items:center;gap:7px;min-height:42px;padding:0 14px;border:0;border-bottom:2.5px solid transparent;margin-bottom:-1px;background:transparent;color:var(--gray-700);font:500 14px var(--sans);cursor:pointer;white-space:nowrap;transition:color .12s,border-color .12s}
.auto-tab:hover{color:var(--gray-1000)}
.auto-tab[aria-selected="true"]{color:var(--blue-900);border-bottom-color:var(--blue-900)}
.auto-tab .tb-dot{width:7px;height:7px;border-radius:50%;flex:none}
.auto-tab .tb-dot.warn{background:var(--amber-700)}.auto-tab .tb-dot.ok{background:var(--green-700)}
.auto-tab .tb-cnt{padding:1px 6px;border-radius:9px;font:500 12px var(--mono);background:var(--gray-200);color:var(--gray-900)}
.auto-tab .tb-cnt.warn{background:color-mix(in srgb,var(--amber-700) 14%,var(--bg-200));color:var(--amber-700)}
.auto-pane[hidden]{display:none}
.auto-pane{display:flex;flex-direction:column;gap:18px}
.auto-legend{display:flex;flex-wrap:wrap;gap:14px;align-items:center;font-size:12px;color:var(--gray-700)}
.auto-legend>span{display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
.auto-legend svg{width:13px;height:13px;stroke:currentColor;fill:none;stroke-width:1.6}
.auto-legend .sw{width:8px;height:8px;border-radius:2px;display:inline-block}
.auto-session-bar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:14px 16px}
.auto-session-bar .tx{font-size:13px;color:var(--gray-900)}
#gmail-imap{border-radius:17px;scroll-margin-top:92px}
#gmail-imap .ph{gap:10px}
#gmail-imap .ph h2{font:400 23px/1.25 Georgia,serif;letter-spacing:-.035em;margin:0}
#gmail-imap .ph .sub{white-space:normal}
#gmail-imap .ph .tools{margin-left:auto;display:flex;gap:8px;align-items:center}
.im-provs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;padding:14px 16px;border-top:1px solid var(--gray-300);background:var(--bg-100)}
.im-pcard{text-align:left;display:flex;flex-direction:column;gap:4px;padding:12px 14px;border:1px solid var(--gray-300);border-radius:12px;background:var(--bg-200);color:var(--gray-1000);cursor:pointer;font:400 12px var(--sans);transition:border-color .12s,background .12s}
.im-pcard:hover:not(:disabled){border-color:var(--gray-400);background:color-mix(in srgb,var(--green-700) 4%,var(--bg-200))}
.im-pcard.on{border-color:var(--blue-700);box-shadow:inset 0 0 0 1px var(--blue-700);background:color-mix(in srgb,var(--blue-700) 7%,var(--bg-200))}
.im-pcard:disabled{background:var(--bg-100);border-style:dashed;cursor:not-allowed}
.im-pcard:disabled .nm{color:var(--gray-900)}
.im-pcard .top-r{display:flex;align-items:center;justify-content:space-between;gap:6px}
.im-pcard .nm{font-weight:600;font-size:13px;color:var(--gray-1000)}
.im-pcard .ds{font-size:12px;color:var(--gray-700);line-height:1.4}
.im-guide{padding:12px 16px;border-top:1px solid var(--gray-300);background:var(--bg-100);font-size:12px;color:var(--gray-900);line-height:1.55}
.im-guide a{color:var(--blue-900);text-decoration:underline;text-underline-offset:2px}
.im-guide-wrap{border-top:1px solid var(--gray-300)}
.im-guide-wrap>summary{padding:10px 16px;cursor:pointer;font-size:12px;font-weight:500;color:var(--gray-700);list-style:none}
.im-guide-wrap>summary::-webkit-details-marker{display:none}
.im-guide-wrap>summary::before{content:"▸ ";margin-right:2px}.im-guide-wrap[open]>summary::before{content:"▾ "}
.im-form{padding:16px;border-top:1px solid var(--gray-300);display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px 16px}
.im-form .full{grid-column:1/-1}
.im-form label{display:flex;flex-direction:column;gap:5px;font-size:12px;font-weight:500;color:var(--gray-900)}
.im-form .hint{font-size:12px;font-weight:400;color:var(--gray-700);line-height:1.45}
.im-form .pf-in{width:100%;box-sizing:border-box;background:var(--bg-200);border:1px solid var(--ctl);border-radius:9px;color:var(--gray-1000);font:400 13px var(--sans);height:36px;padding:0 10px;min-width:0}
.im-form .pf-in:focus{outline:2px solid var(--blue-700);outline-offset:1px;border-color:var(--blue-700)}
.im-form .pf-tog{flex-direction:row !important;align-items:center;gap:8px !important;color:var(--gray-1000) !important;font-size:13px !important;min-height:32px;cursor:pointer}
.im-form .pf-tog input{accent-color:var(--blue-700);width:16px;height:16px}
.im-acts{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:12px 16px;border-top:1px solid var(--gray-300)}
@media(max-width:760px){.im-provs{grid-template-columns:minmax(0,1fr)}}
@media(max-width:640px){.auto-view .alert .aw{flex-basis:100%;padding:6px 0}.im-form{grid-template-columns:minmax(0,1fr)}#gmail-imap .btn,.auto-session-bar .btn,.auto-tab{min-height:40px}.auto-tabs{gap:0}.auto-tab{padding:0 8px;font-size:13px;gap:5px}}
@media(max-width:440px){.auto-tab .tb-cnt{display:none}}
"""

PAUSE = '<svg viewBox="0 0 16 16"><path d="M5.5 3.5v9M10.5 3.5v9"/></svg>'



def _worker_label():
    """Which AI takes hand-offs, and whether Claude's one-time folder trust is done."""
    try:
        from . import dispatch, ai_session
        k = dispatch.worker_key()
        if not k:
            return "none found"
        if k == "claude":
            gw = dispatch.gateway_spec()
            st = ai_session.trust_state("claude")
            prefix = f"claude ({gw['model']})" if gw else "claude"
            return prefix + " · " + {True: "folder trusted", False: "needs one-time trust", None: "trust unknown"}[st]
        return k
    except Exception:
        return "unknown"


def _api_connection():
    """Connections row for the keyed job-board APIs (Adzuna, Reed): real state, call budget, never the key."""
    try:
        from . import score, sources, apibudget
        src = score.load_prefs().get("sources", {})
        states = {n: sources.key_status(n, src.get(n) or {}) for n in sources.KEY_ENV}
        on = [n for n, s in states.items() if s.startswith("on")]
        nokey = [n for n, s in states.items() if s == "enabled but no key"]
        usage = " · ".join(apibudget.summary(n, src.get(n) or {}) for n in on)
        detail = usage or "Keys: set ADZUNA_APP_ID / ADZUNA_APP_KEY / REED_API_KEY, or put them in preferences.json (sources)"
        if nokey:
            return ("Job-board APIs", "Adzuna · Reed", f"{', '.join(nokey)} enabled but no key" + (" · " + usage if usage else ""),
                    ("No key", "c-amber"))
        if on:
            return ("Job-board APIs", "Adzuna · Reed", detail, (f"{len(on)} on", "c-green"))
    except Exception:
        pass
    return ("Job-board APIs", "Adzuna · Reed", "Keys: environment variables or preferences.json (sources)", ("Not set", "c-amber"))


def _boards_connection():
    """Connections row for community-portals job boards (ai-job-search's community collection)."""
    try:
        from . import portals
        reg = portals.load()
    except Exception:
        reg = {}
    if not reg:
        return ("Job boards", "community-portals", "None installed - see the hint below", ("None", "c-gray"))
    on = [p for p in reg.values() if p.enabled]
    names = " · ".join(sorted(p.label for p in reg.values()))[:60]
    return ("Job boards", names, f"{len(on)} of {len(reg)} enabled · from ai-job-search's community-portals",
            (f"{len(on)} on", "c-green" if on else "c-gray"))


def _missing_api_keys(prefs=None) -> bool:
    """True only when no keyed job-board API (Adzuna or Reed) is configured."""
    try:
        from . import score, sources
        src = (prefs if prefs is not None else score.load_prefs()).get("sources", {})
        return not any(sources.key_status(n, src.get(n) or {}).startswith("on") for n in sources.KEY_ENV)
    except Exception:
        return False


def _gmail_connection(prefs=None):
    """Connections row for Gmail IMAP: reflects real config + env password state."""
    try:
        from . import imap_alerts
        st = imap_alerts.ui_state(prefs)
        if st["ready"]:
            return ("Gmail IMAP", st["imap_user"], f"Read-only · INBOX confirmations + {st['folder']}", ("Connected", "c-green"))
        if st["enabled"] and not st["password_set"]:
            return ("Gmail IMAP", st["imap_user"] or _monitored_email(), "App password missing — set it in Gmail IMAP above",
                    ("No password", "c-amber"))
        return ("Gmail IMAP", st["default_email"] or _monitored_email(),
                "Not set up — add a read-only Gmail App Password in Gmail IMAP above", ("Not set", "c-amber"))
    except Exception:
        return ("Gmail IMAP", _monitored_email(), "Outcome evidence + job-alert emails", ("Check", "c-amber"))


def _imap_card(prefs=None) -> str:
    """In-app Email / IMAP read-only configuration panel with provider cards."""
    from . import imap_alerts
    st = imap_alerts.ui_state(prefs)
    is_gmail = (st["imap_host"] or "").lower() in ("", "imap.gmail.com", "imap.googlemail.com")
    if st["ready"]:
        badge = '<span class="quiet"><span class="dot" style="background:var(--green-700)"></span>Connected · read-only</span>'
    elif st["enabled"] and not st["password_set"]:
        badge = '<span class="chip c-amber"><i></i>Password missing</span>'
    else:
        badge = '<span class="chip c-amber"><i></i>Not configured</span>'
    pwd_badge = ('<span class="quiet"><span class="dot" style="background:var(--green-700)"></span>LEGWORK_IMAP_PASSWORD set</span>'
                 if st["password_set"] else '<span class="chip c-amber"><i></i>LEGWORK_IMAP_PASSWORD not set</span>')
    pwd_ph = "Leave blank to keep existing password" if st["password_set"] else "xxxx xxxx xxxx xxxx (16-char Google App Password)"
    scan_btn = ('<button type="button" class="btn sm" id="im-scan">Scan confirmations now</button>'
                if st["ready"] else "")
    guide_body = (
        '<div class="im-guide" id="im-guide-gmail">'
        '1. Make sure <b>2-Step Verification</b> is on in your Google Account. '
        '2. Create a 16-character App Password named <code>Legwork</code> at '
        '<a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">myaccount.google.com/apppasswords ↗</a>. '
        '3. Paste it below, test the connection, and save. Legwork opens your mailbox <b>read-only</b> (never marks read, deletes, or sends).'
        '</div>'
    )
    guide_html = (f'<details class="im-guide-wrap"><summary>Setup guide (Google App Password &amp; read-only scope)</summary>{guide_body}</details>'
                  if st["ready"] else guide_body)
    gmail_status = ('<span class="quiet"><span class="dot" style="background:var(--green-700)"></span>Connected</span>'
                    if st["ready"] and is_gmail else '<span class="quiet">Supported</span>')
    custom_status = ('<span class="quiet"><span class="dot" style="background:var(--green-700)"></span>Connected</span>'
                     if st["ready"] and not is_gmail else '<span class="quiet">IMAP</span>')
    provider_cards = (
        '<div class="im-provs" role="group" aria-label="Email providers">'
        f'<button type="button" class="im-pcard{" on" if is_gmail else ""}" data-improv="gmail">'
        f'<span class="top-r"><span class="nm">Gmail</span>{gmail_status}</span>'
        '<span class="ds">Read-only IMAP via Google App Password (imap.gmail.com)</span></button>'
        f'<button type="button" class="im-pcard{"" if is_gmail else " on"}" data-improv="custom">'
        f'<span class="top-r"><span class="nm">Custom IMAP</span>{custom_status}</span>'
        '<span class="ds">Fastmail, iCloud Mail, Proton Bridge, or any IMAP server</span></button>'
        '<button type="button" class="im-pcard" disabled aria-disabled="true">'
        '<span class="top-r"><span class="nm">Outlook / Microsoft 365</span><span class="chip c-gray">Coming soon</span></span>'
        '<span class="ds">OAuth2 read-only inbox connector planned next</span></button>'
        '</div>'
    )
    return (
        f'<section class="panel" id="gmail-imap"><div class="ph"><h2>Email inbox</h2>'
        f'<span class="sub">read-only inbox check for application confirmations &amp; job-alert emails</span>'
        f'<div class="tools">{badge}</div></div>'
        f'{provider_cards}{guide_html}'
        '<div class="im-form">'
        f'<label>Email address<input class="pf-in" id="im-user" type="email" value="{e(st["default_email"])}" placeholder="you@gmail.com"></label>'
        f'<label>IMAP server<input class="pf-in" id="im-host" value="{e(st["imap_host"])}" placeholder="imap.gmail.com"></label>'
        f'<label>Job-alerts folder / label<input class="pf-in" id="im-folder" value="{e(st["folder"])}" placeholder="Legwork/Alerts">'
        '<span class="hint">Used for job-alert emails (<a href="/alerts-setup">set up Gmail filters</a>). Application confirmations always read INBOX.</span></label>'
        f'<label>Lookback days (job alerts)<input class="pf-in" id="im-days" type="number" min="1" max="30" value="{st["since_days"]}"></label>'
        f'<label class="full"><span style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">App Password {pwd_badge}</span>'
        f'<input class="pf-in" id="im-pass" type="password" autocomplete="new-password" placeholder="{e(pwd_ph)}">'
        '<span class="hint">Spaces are stripped automatically. Saved as <code>LEGWORK_IMAP_PASSWORD</code> in your private local credential store — never written to preferences.json.</span></label>'
        f'<label class="pf-tog full"><input type="checkbox" id="im-enabled" {"checked" if st["enabled"] else ""}>Enable read-only IMAP (unattended confirmation detection &amp; alert emails)</label>'
        '</div>'
        f'<div class="im-acts">'
        '<button type="button" class="btn sm" id="im-test">Test connection</button>'
        '<button type="button" class="btn sm primary" id="im-save">Save email settings</button>'
        f'{scan_btn}'
        '<span class="ai-status" id="im-status" role="status"></span></div></section>'
    )


def _monitored_email():
    """The inbox the AI watches for replies: preferences.json -> candidate.monitored_email."""
    try:
        from . import score
        return score.load_prefs().get("candidate", {}).get("monitored_email") or "your inbox"
    except Exception:
        return "your inbox"

def spark(cells, days):
    """14 fixed 3px slots on a shared 1px baseline. Run = grey bar (height = new roles, min 6px),
    amber/red only for degraded/failed; no run = faint 2px stub."""
    vals = [c[0] for c in cells if c]
    mx = max(vals) if vals and max(vals) else 1
    slot, w, h = 7, 3, 16
    out = [f'<rect x="0" y="{h}" width="{len(cells) * slot - (slot - w)}" height="1" fill="var(--gray-300)"/>']
    for i, (c, d) in enumerate(zip(cells, days)):
        x = i * slot
        if c is None:
            out.append(f'<rect x="{x}" y="{h - 2}" width="{w}" height="2" fill="var(--gray-400)"><title>{d}: no run</title></rect>')
            continue
        f, st = c
        bh = max(6, round(f / mx * h)) if f else 6
        col = {"warn": "var(--amber-700)", "failed": "var(--red-700)"}.get(st, "var(--gray-900)")
        out.append(f'<rect x="{x}" y="{h - bh}" width="{w}" height="{bh}" fill="{col}"><title>{d}: {RUN_STATUS.get(st, (st,))[0]}, {f} new</title></rect>')
    return f'<svg class="spk" width="{len(cells) * slot - (slot - w)}" height="{h + 1}" role="img" aria-label="Runs over 14 days">{"".join(out)}</svg>'


def area(series, height=140):
    """Step line (1.5px, blue) with a 10% fill; 3 y ticks; hover tooltip per day."""
    W, H, L, B = 1000, height, 36, 20
    n = len(series)
    mx = max(v for _, v in series) or 1
    top = nice(mx)
    sx = lambda i: L + (W - L) * i / n
    sy = lambda v: (H - B) - (H - B - 8) * v / top
    pts = []
    for i, (_, v) in enumerate(series):
        pts += [(sx(i), sy(v)), (sx(i + 1), sy(v))]
    line = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    fill = line + f" L{sx(n):.1f},{sy(0):.1f} L{sx(0):.1f},{sy(0):.1f} Z"
    ticks = "".join(f'<line x1="{L}" x2="{W}" y1="{sy(t):.1f}" y2="{sy(t):.1f}" stroke="var(--gray-300)"/>'
                    f'<text x="{L - 10}" y="{sy(t) + 4:.1f}" text-anchor="end">{t}</text>' for t in (0, top // 2, top))
    xl = "".join(f'<text x="{sx(i):.1f}" y="{H - 4}" text-anchor="{a}">{dt.date.fromisoformat(series[i][0]).strftime("%d %b")}</text>'
                 for i, a in ((0, "start"), (n - 1, "end")))
    hits = "".join(f'<rect x="{sx(i):.1f}" y="0" width="{(W - L) / n:.1f}" height="{H - B}" fill="transparent" '
                   f'data-tip="{dt.date.fromisoformat(d).strftime("%a %d %b")} · {v} role{"s" if v != 1 else ""} found"/>'
                   for i, (d, v) in enumerate(series))
    return (f'<svg class="area" viewBox="0 0 {W} {H}" preserveAspectRatio="none" width="100%" height="{H}">'
            f'<g class="ax">{ticks}{xl}</g><path d="{fill}" fill="var(--blue-700)" fill-opacity=".1"/>'
            f'<path d="{line}" fill="none" stroke="var(--blue-700)" stroke-width="1.5" vector-effect="non-scaling-stroke"/>{hits}</svg>')


QUIET = ("healthy",)
CLOCK = '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5"/><path d="M8 5v3.2l2 1.3"/></svg>'
XICON = '<svg viewBox="0 0 16 16"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/></svg>'


def chip(health):
    lab, cls = HEALTH[health]
    if health in QUIET:  # quiet by default: only exceptions get colour
        return f'<span class="quiet"><span class="dot" style="background:var(--gray-500)"></span>{lab}</span>'
    return f'<span class="chip {cls}"><i class="{"pulse" if health in ("running", "queued") else ""}"></i>{lab}</span>'


def next_check(after, hhmm):
    """First daily check at hhmm on or after `after`."""
    h, m = map(int, hhmm.split(":"))
    t = after.replace(hour=h, minute=m, second=0, microsecond=0)
    return t if t >= after else t + dt.timedelta(days=1)


def due_text(i, now, hhmm):
    """Real next run: scheduled scan = the task's next run; Claude sweeps = first 07:30 check on/after due."""
    if i["health"] == "off":
        return '<span class="dimmer" title="JobSpy is opt-in">off</span>'
    if i["health"] == "paused":
        return "paused"
    if not i["due"]:
        return "—"
    d = dt.datetime.fromisoformat(i["due"])
    if i["runner"] == "local":
        return f'<span class="mono" title="{e(ui.when(i["due"]))}">{d:%a %H:%M}</span>'
    # runs at the check on the day it falls due (a 24h sweep from 10:20 Fri runs at Sat 07:30)
    day_start = max(d, now).replace(hour=0, minute=0, second=0, microsecond=0)
    run = next_check(max(day_start, now), hhmm)
    clock = ""
    if d < now:
        late = ui.ago(i["due"]).replace(" ago", "")
        return f'<span title="was due {e(ui.when(i["due"]))} ({e(late)} overdue)">{clock}<span class="mono">{run:%a %H:%M}</span> <span class="dimmer">catch-up</span></span>'
    return f'<span title="due {e(ui.when(i["due"]))}; runs at the {hhmm} Claude check that day">{clock}<span class="mono">{run:%a %H:%M}</span></span>'


def nice(mx):
    for step in (1, 2, 5, 10, 20, 25, 50, 100):
        if mx <= step * 2:
            return step * 2
    return -(-mx // 100) * 100


CADENCES = (12, 24, 48, 72, 168)


def every(i, sched):
    if i["key"] == "daily_scan":
        t = sched.get("time") or "07:30"
        opts = "".join(f'<option {"selected" if f"{h:02d}:30" == t else ""}>{h:02d}:30</option>' for h in range(5, 11))
        if t not in [f"{h:02d}:30" for h in range(5, 11)]:
            opts = f"<option selected>{e(t)}</option>" + opts
        return f'<select class="sel" data-time title="Daily start time (updates the platform scheduler)">{opts}</select>'
    opts = "".join(f'<option value="{h}" {"selected" if h == i["cadence"] else ""}>{"weekly" if h == 168 else f"{h}h"}</option>' for h in CADENCES)
    return f'<select class="sel" data-cadence="{i["key"]}" title="How often it should run">{opts}</select>'


def build(snap, prefs=None):
    from . import profile, profile_page
    prefs = prefs if prefs is not None else profile.load_prefs()
    items, runs, sched = snap["items"], snap["runs"], snap["sched"]
    now = dt.datetime.now()
    try:
        from . import dispatch
        waiting = dispatch.waiting_status()
    except Exception:
        waiting = {"message": "", "count": 0}
    waiting_banner = (f'<div class="alert" role="status"><b>{e(waiting["message"])}</b></div>'
                      if waiting.get("queued_apply") and waiting.get("count", 0) >= waiting.get("max_waiting", 3) else "")
    healthy = sum(1 for i in items if i["health"] == "healthy")
    lh, ls = snap["last_harvest"], snap["last_scan"]
    names = {i["key"]: i["name"] for i in items}
    names.setdefault("advert_closed", "Advert closed")
    names.setdefault("assistant", "Ask AI (you applied)")
    found7 = sum(snap["by_src"].values())
    src_line = " · ".join(f"{SHORT[k]} {snap['by_src'].get(k, 0)}" for k in SHORT if snap["by_src"].get(k))
    nxt = sched.get("next")
    check = "07:30 check"
    for i in items:
        i["check"] = check

    # ---- alerts (reference: one card per anomaly, the only loud thing on the page)
    alerts = []
    missing_keys = _missing_api_keys(prefs)
    for i in items:
        if i.get("why"):
            why, fix = i["why"]
            if i["key"] == "daily_scan" and i["health"] == "warn" and missing_keys:
                act = '<a class="btn sm" href="#connections">Get API keys</a>'
            else:
                act = (f'<button class="btn sm" data-run="{i["key"]}">{ui.ICONS["play"] if i["runner"] == "local" else CLOCK}'
                       f'{"Run now" if i["runner"] == "local" else "Queue run"}</button>')
            if i["health"] in ("warn", "failed"):
                ask_q = f"Why is '{i['name']}' {HEALTH[i['health']][0].lower()}? Check get_automations, recent_errors and doctor_report, explain what went wrong, and tell me how to fix it."
                act = f'<button class="btn sm ghost" data-askrun="{e(ask_q)}">Ask AI</button> ' + act
            alerts.append((HEALTH[i["health"]], i["name"], why, why + " " + fix, act))
    if sys.platform == "win32" and snap["late"] and not sched.get("wake"):
        lt = snap["late"]
        times = ", ".join(r["started_at"][11:16] for r in lt[:3])
        alerts.append((("Late", "c-amber"), "Daily scan & score",
                       f"{len(lt)} of the last {len(snap['scans'])} scans started late ({times}) - PC asleep at {sched.get('time') or '07:30'}",
                       "Windows ran the task when the PC woke. Wake-to-run lets Windows wake the PC for it (it sleeps again afterwards).",
                       '<button class="btn sm" data-wake>Enable wake-to-run</button>'))
    alert_html = "".join(
        f'<div class="alert" title="{e(f)}"><span class="chip {c[1]}"><i></i>{c[0]}</span><b class="an">{e(n)}</b>'
        f'<span class="aw">{e(w)}</span><span class="aa">{act}</span></div>'
        for c, n, w, f, act in alerts)
    alert_panel = (f'<section class="panel"><div class="ph"><h2>Needs attention</h2><span class="sub">{len(alerts)} issue{"s" if len(alerts) != 1 else ""} across {len({x[1] for x in alerts})} automations</span></div>{alert_html}</section>'
                   if alerts else "")

    stat = lambda l, v, s: f'<div class="st"><span class="l">{l}</span><span class="v">{v}</span><span class="s">{s}</span></div>'
    late_now = bool(ls and ls in snap["late"])
    strip = ('<div class="strip">'
             + stat("Last harvest", e(lh["started_at"][11:16]) if lh else "—", e(names.get(lh["automation"], "")) if lh else "")
             + stat("Next scan", e(dt.datetime.fromisoformat(nxt).strftime("%a %H:%M")) if nxt else "—",
                    f'last {e(ls["started_at"][11:16]) if ls else "—"}{" (late)" if late_now else ""}')
             + stat("New roles · 7d", found7, e(src_line))
             + stat("Healthy", f'{healthy}/{len(items)}', f'{snap["queue"]} queued')
             + '</div>')

    rows = []
    for i in items:
        last = i["last"]
        busy = i["health"] in ("running", "queued")
        paused = i["health"] == "paused"
        off = i["health"] == "off"   # JobSpy opt-in: never a failure, just off with the hint
        if i["health"] == "queued":
            run_btn = f'<button class="btn xs icon ghost" data-cancel="{i["key"]}" title="Cancel queued run">{XICON}</button>'
        else:
            tip = e(i["reason"]) if off else ("Run now on this PC" if i["runner"] == "local" else "Queue for your AI assistant's next session")
            run_btn = (f'<button class="btn xs icon ghost" data-run="{i["key"]}" title="{tip}" {"disabled" if busy or paused or off else ""}>'
                       f'{ui.ICONS["play"] if i["runner"] == "local" else CLOCK}</button>')
        btns = run_btn + ("" if off else
                          f'<button class="btn xs icon ghost" data-toggle="{i["key"]}" data-on="{0 if paused else 1}" '
                          f'title="{"Resume" if paused else "Pause"} {e(i["name"])}">{ui.ICONS["play"] if paused else PAUSE}</button>')
        new = last["new"] if last and last["new"] is not None else "—"
        if i["health"] == "stale" and last:
            new = f'<span class="dimmer" title="{new} new on the last run, {e(ui.when(last["started_at"]))}">—</span>'
        rows.append(f"""<tr class="{'faded' if paused else ''}">
 <td class="trunc" title="{e(i['name'])} · {e(i['target'])} (via {METHOD[i['method']]}) - last: {e(i['reason'])}"><span style="font-weight:500">{e(i['name'])}</span> <span class="dimmer{' mono' if '@' in i['target'] else ''}">{e(i['target'])}</span></td>
 <td>{every(i, sched)}</td>
 <td class="mono dimmer" title="{e(ui.when(last['started_at'])) if last else ''}">{e(ui.ago(last['started_at'])) if last else '—'}</td>
 <td class="mono dimmer">{due_text(i, now, sched.get("time") or "07:30")}</td>
 <td class="r mono">{new}</td>
 <td>{spark(i['spark'], snap['days'])}</td>
 <td class="r mono dimmer" title="days with a run, of the last 14">{sum(1 for x in i['spark'] if x)}/14</td>
 <td>{chip(i['health'])}</td>
 <td class="r"><span class="acts">{btns}</span></td></tr>""")

    legend = ('<span class="auto-legend"><span><span class="dot" style="background:var(--blue-700)"></span>New roles</span>'
              '<span class="mono">14 days</span></span>')
    key = (f'<span class="auto-legend"><span><span class="sw" style="background:var(--gray-900)"></span>run</span>'
           f'<span><span class="sw" style="background:var(--amber-700)"></span>degraded</span>'
           f'<span>{ui.ICONS["play"]}this PC</span><span>{CLOCK}AI · {check}</span><span>{PAUSE}pause</span></span>')
    off_hint = "".join(f'<div class="keyrow"><span class="dim">{e(i["reason"]).replace("`", "")}</span></div>'
                       for i in items if i["health"] == "off")
    table = f"""<section class="panel">
 <div class="ph"><h2>Sweeps</h2><span class="sub">{len(items)} configured</span><div class="tools">{key}</div></div>
 <table class="t fixed auto"><colgroup><col><col style="width:76px"><col style="width:88px"><col style="width:168px"><col style="width:64px"><col style="width:126px"><col style="width:68px"><col style="width:108px"><col style="width:64px"></colgroup>
 <thead><tr><th>Automation · source</th><th>Every</th><th>Last run</th><th>Next run</th><th class="r" title="new roles from the last run">New</th><th>Runs · 14 days</th><th class="r" title="days with a run, of the last 14">Days</th><th>Status</th><th></th></tr></thead>
 <tbody>{''.join(rows)}</tbody></table>{off_hint}</section>"""
    panel = f"""<section class="panel">
 <div class="ph"><h2>Harvest</h2><span class="sub">new roles kept per day, all sources</span><div class="tools">{legend}</div></div>
 <div class="chart">{area(snap['harvest'], 140)}</div></section>"""

    def _log_row(k, r):
        label = names.get(r["automation"], r["automation"])
        when_s = ui.when(r["started_at"])
        trig = {"claude session": "claude", "schedule (late)": "schedule"}.get(r["trigger"], r["trigger"])
        if r["status"] == "ok":
            st_cell = '<td><span class="quiet"><span class="dot" style="background:var(--gray-500)"></span>Success</span></td>'
            trig_cell = f'<td class="dimmer">{e(trig)}</td>'
        else:
            st_lbl, st_cls = RUN_STATUS.get(r["status"], (r["status"], "c-gray"))
            st_cell = f'<td><span class="chip {st_cls}"><i></i>{e(st_lbl)}</span></td>'
            ask_q = (f"Why was '{label}' {st_lbl.lower()} on {when_s} ({(r.get('started_at') or '')[:16]})? "
                     f"Check get_automations (including recent_runs), recent_errors and doctor_report, explain what went wrong, and tell me how to fix it.")
            trig_cell = f'<td class="r"><button class="btn xs ghost" data-askrun="{e(ask_q)}" title="Ask your AI why this run was {e(st_lbl.lower())}">Ask AI</button></td>'
        return (f'<tr style="opacity:{max(.7, 1 - k * .04):.2f}"><td class="mono dimmer">{e(when_s)}</td>'
                f'<td class="trunc dim">{e(label)}</td>{st_cell}'
                f'<td class="r mono dim">{r["new"] if r["new"] is not None else "—"}</td>'
                f'<td class="dimmer trunc" title="{e(r["note"])}">{e(r["note"])}</td>{trig_cell}</tr>')

    log_rows = "".join(_log_row(k, r) for k, r in enumerate(runs[:25]))
    log = f"""<section class="panel">
 <div class="ph"><h2>Run log</h2><span class="sub">latest {min(25, len(runs))} of {len(runs)}</span></div>
 <table class="t dense fixed"><colgroup><col style="width:136px"><col style="width:168px"><col style="width:108px"><col style="width:72px"><col><col style="width:88px"></colgroup><thead><tr><th>When</th><th>Automation</th><th>Result</th><th class="r">New</th><th>Note</th><th>Trigger</th></tr></thead>
 <tbody>{log_rows or '<tr><td colspan=6 class="empty">No runs yet</td></tr>'}</tbody></table></section>"""

    from . import scheduler as _scheduler
    on_windows = _scheduler.backend() == "schtasks"
    sched_ok = sched.get("state") == "Ready" and (sched.get("result") == "0" or not on_windows)
    scheduler_name = _scheduler.name()
    schedule_detail = (f"Last ran {ui.when(sched.get('last'))} · exit {sched.get('result', '?')}" if on_windows
                       else f"Daily at {sched['time']}" if sched.get("time") else (sched.get("error") or "Not installed"))
    conns = [
        _gmail_connection(prefs),
        ("Chrome", "claude-in-chrome", "Reed · Indeed · LinkedIn harvests", ("Connected", "c-green")),
        (scheduler_name, TASK_NAME, schedule_detail,
         ("Ready", "c-green") if sched_ok else ("Disabled", "c-gray") if sched.get("state") == "Disabled" else ("Check", "c-amber")),
        ("AI hand-off", _worker_label(), "Apply + AI sweeps start in your AI as soon as you click",
         (f"{snap['queue']} queued", "c-blue" if snap["queue"] else "c-gray")),
        _api_connection(),
        _boards_connection(),
    ]
    def _conn_status(c):
        if c[1] in ("c-green", "c-gray"):
            return '<span class="quiet"><span class="dot" style="background:var(--gray-500)"></span>' + e(c[0]) + '</span>'
        return '<span class="chip ' + c[1] + '"><i></i>' + e(c[0]) + '</span>'

    conn_rows = "".join(f'<tr><td><div class="trunc"><span style="font-weight:500">{e(n)}</span> <span class="mono dimmer">{e(a)}</span></div>'
                        f'<div class="sub2 trunc">{e(d)}</div></td><td class="r" style="width:124px">{_conn_status(c)}</td></tr>'
                        for n, a, d, c in conns)
    boards_hint = ('<details class="keyrow"><summary class="dim">Advanced: add another job board</summary>'
                   '<p>Boards shared by other job seekers can be added from a terminal: '
                   '<code class="mono">legwork sources add-portal &lt;folder URL&gt;</code> '
                   '<a href="https://github.com/ai-job-search-dev/community-portals/tree/main/portals" target="_blank" rel="noopener">community-portals ↗</a></p></details>')
    alerts_hint = ('<div class="keyrow"><span class="dim">Email alerts:</span> '
                   '<a href="/alerts-setup">Set up free job-board alerts + the Gmail filters file ↗</a></div>')
    keys = ('<div class="keyrow"><span class="dim">Job-board API keys:</span> <a href="https://developer.adzuna.com/" target="_blank" rel="noopener">Adzuna ↗</a>'
            '<a href="https://www.reed.co.uk/developers" target="_blank" rel="noopener">Reed ↗</a></div>')
    companion_status = {}
    availability = extension_status.extension_status()
    if availability["available"]:
        from . import browser_bridge
        companion_status = browser_bridge.status()
        last_seen = companion_status.get("last_heartbeat")
        last_seen_label = ui.ago(dt.datetime.fromtimestamp(last_seen).isoformat()) if last_seen else "never"
        companion_badge = ('<span class="quiet"><span class="dot" style="background:var(--green-700)"></span>Connected</span>'
                           if companion_status.get("connected") else '<span class="chip c-gray"><i></i>Not connected</span>')
        if companion_status.get("paused"):
            companion_badge = '<span class="chip c-amber"><i></i>Paused</span>'
        stores = "".join(
            f'<a class="btn sm" href="{extension_status.safe_store_url(store["url"])}" target="_blank" rel="noopener">Add to {browser.title()}</a>'
            for browser, store in availability["stores"].items() if store.get("url")
        )
        pairing_button = ('<button type="button" class="btn sm" data-start-pair>Connect browser</button>'
                          if not companion_status.get("connected") else '<span class="quiet">Connected</span>')
        if companion_status.get("paused"):
            companion_status_text = f"Paused · last seen {e(last_seen_label)}. Legwork won't use this browser until you resume."
        elif companion_status.get("connected"):
            companion_status_text = (
                f"Connected · last seen {e(last_seen_label)}. Legwork reads blocked adverts and fills "
                "application forms in this browser. It never presses Submit."
            )
        elif not last_seen:
            companion_status_text = "Not connected yet. Install the browser extension, then click Connect browser."
        else:
            companion_status_text = (
                f"Not connected · last seen {e(last_seen_label)}. Open your browser with the extension "
                "installed, then click Connect browser."
            )
        companion_panel = (
            '<section class="panel" id="browser-companion"><div class="ph"><h2>Browser companion</h2>'
            '<span class="sub">Reads job adverts and fills application forms in your browser. You always press Submit yourself.</span><div class="tools">' + companion_badge + '</div></div>'
            f'<div class="auto-session-bar"><span class="tx">{companion_status_text}</span>'
            '<div class="acts">' + stores + pairing_button +
            f'<label class="pf-tog"><input type="checkbox" data-companion-pause {"checked" if companion_status.get("paused") else ""}>Pause</label>'
            '<span class="ai-status" data-companion-note role="status"></span></div></div>'
            '<details class="keyrow"><summary>Advanced: manual setup</summary><p>Commands for development builds and troubleshooting.</p>'
            '<button type="button" class="btn sm" data-copy-companion>Copy token</button>'
            '<code class="mono">python extension/build.py</code> · load the unpacked extension or use a store link above.</details></section>'
        )
    else:
        companion_panel = f'<p class="auto-soon" id="browser-companion">{extension_status.COMING_SOON}</p>'
    ai_session_panel = (
        '<section class="panel"><div class="auto-session-bar">'
        '<span class="tx"><b>Interactive terminal session</b> · Open your AI (' + e(_worker_label()) + ') in a window '
        'to watch or guide what it prepares. It never submits an application.</span>'
        '<button type="button" class="btn sm" data-openai>Open AI session</button></div></section>'
    ) if _worker_label() != "none found" else ""
    connections = f"""<section class="panel" id="connections"><div class="ph"><h2>Connections &amp; job sources</h2><span class="sub">{len(conns)}</span></div>
 <table class="t fixed two"><tbody>{conn_rows}</tbody></table>{alerts_hint}{boards_hint}{keys}</section>"""

    ai_panel = profile_page.ai_card(prefs)
    imap_panel = _imap_card(prefs)

    # Tab status indicators
    from . import ai_routing, imap_alerts
    ai_missing_key = any(not ai_routing.env_key_status(p["api_key_env"])["set"]
                         for p in ai_routing.configured_providers(prefs))
    imap_st = imap_alerts.ui_state(prefs)
    email_warn = (not imap_st["ready"]) or missing_keys
    sweeps_badge = f'<span class="tb-cnt warn">{len(alerts)}</span>' if alerts else ""
    ai_badge = '<span class="tb-dot warn" title="API key missing"></span>' if ai_missing_key else ""
    email_badge = ('<span class="tb-dot warn" title="Email or API setup incomplete"></span>'
                   if email_warn else '<span class="tb-dot ok" title="Connected"></span>')
    act_badge = f'<span class="tb-cnt">{len(runs)}</span>' if runs else ""

    tabs = (
        '<nav class="auto-tabs" role="tablist" aria-label="Automations sections">'
        f'<button type="button" class="auto-tab" role="tab" id="tab-sweeps" data-autotab="sweeps" aria-selected="true" aria-controls="pane-sweeps">Sweeps{sweeps_badge}</button>'
        f'<button type="button" class="auto-tab" role="tab" id="tab-ai" data-autotab="ai" aria-selected="false" aria-controls="pane-ai">AI &amp; models{ai_badge}</button>'
        f'<button type="button" class="auto-tab" role="tab" id="tab-email" data-autotab="email" aria-selected="false" aria-controls="pane-email">Email &amp; sources{email_badge}</button>'
        f'<button type="button" class="auto-tab" role="tab" id="tab-activity" data-autotab="activity" aria-selected="false" aria-controls="pane-activity">Activity{act_badge}</button>'
        '</nav>'
    )

    body = f"""<style>{CSS}{profile_page.AI_CSS}</style><div class="auto-view"><div class="head"><div><h1>Automations</h1>
 <p class="lede">Sweeps, AI models, inbox connections, and run history.</p></div></div>
{tabs}
<div class="auto-pane" id="pane-sweeps" role="tabpanel" aria-labelledby="tab-sweeps">{waiting_banner}{companion_panel if availability["available"] else ""}{strip}{alert_panel}{table}{"" if availability["available"] else companion_panel}</div>
<div class="auto-pane" id="pane-ai" role="tabpanel" aria-labelledby="tab-ai" hidden>{ai_panel}{ai_session_panel}</div>
<div class="auto-pane" id="pane-email" role="tabpanel" aria-labelledby="tab-email" hidden>{imap_panel}{connections}</div>
<div class="auto-pane" id="pane-activity" role="tabpanel" aria-labelledby="tab-activity" hidden>{panel}{log}</div>
</div>"""
    script = """(()=>{
 const MAP={sweeps:'sweeps',ai:'ai','ai-models':'ai',email:'email','gmail-imap':'email',connections:'email',sources:'email',activity:'activity',runs:'activity',harvest:'activity'};
 const HASH={sweeps:'sweeps',ai:'ai-models',email:'email',activity:'activity'};
 const tabs=[...document.querySelectorAll('[data-autotab]')],panes={sweeps:'pane-sweeps',ai:'pane-ai',email:'pane-email',activity:'pane-activity'};
 let active='sweeps';
 function activate(tab,pushHash,anchorId){
  active=panes[tab]?tab:'sweeps';
  tabs.forEach(t=>t.setAttribute('aria-selected',String(t.dataset.autotab===active)));
  Object.entries(panes).forEach(([k,id])=>{const el=document.getElementById(id);if(el)el.hidden=k!==active});
  if(pushHash)history.replaceState(null,'','#'+(HASH[active]||active));
  if(anchorId){const a=document.getElementById(anchorId);if(a)setTimeout(()=>a.scrollIntoView({block:'start'}),30)}
 }
 function syncHash(){
  const raw=(location.hash||'').replace(/^#/,'').toLowerCase();
  const target=MAP[raw]||'sweeps';
  activate(target,false,(raw==='gmail-imap'||raw==='connections')?raw:null);
 }
 tabs.forEach((t,i)=>{
  t.addEventListener('click',()=>activate(t.dataset.autotab,true));
  t.addEventListener('keydown',ev=>{
   if(ev.key==='ArrowRight'||ev.key==='ArrowLeft'){ev.preventDefault();const n=tabs[(i+(ev.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length];n.focus();activate(n.dataset.autotab,true)}
  });
 });
 window.addEventListener('hashchange',syncHash);
 syncHash();
 window.__autoActiveTab=()=>active;
})();
(()=>{
 const tokenButton=document.querySelector('[data-copy-companion]'),pause=document.querySelector('[data-companion-pause]'),note=document.querySelector('[data-companion-note]'),pairButton=document.querySelector('[data-start-pair]');
 const post=async(body,button=null)=>actionRequest('/action',body,{'Content-Type':'application/json','X-Legwork-Token':document.querySelector('meta[name="jh-token"]')?.content||''},button);
 if(pairButton)pairButton.addEventListener('click',async()=>{pairButton.disabled=true;note.textContent='Waiting for the browser companion…';try{const r=await fetch('/welcome/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},body:JSON.stringify({action:'pair_code'})}).then(r=>r.json());if(!r.ok)throw Error(r.error||'Could not start pairing');window.postMessage({type:'legwork-pair-start',code:r.code,session:r.session,base:location.origin},location.origin);note.textContent='Confirm the connection in your browser extension.';let n=0;const timer=setInterval(async()=>{n++;const token=document.querySelector('meta[name="jh-token"]')?.content||'';const st=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork-Token':token},body:JSON.stringify({action:'companion_status'})}).then(x=>x.json()).catch(()=>({}));if(st.connected){clearInterval(timer);note.textContent='Connected';pairButton.textContent='Connected'}if(n>120){clearInterval(timer);pairButton.disabled=false;note.textContent='Pairing expired. Try again.'}},1000)}catch(err){note.textContent=err.message||'Could not pair';pairButton.disabled=false}});
 if(tokenButton)tokenButton.addEventListener('click',async()=>{tokenButton.disabled=true;try{const r=await post({action:'companion_token'},tokenButton);if(!r.ok)throw new Error(r.error||'Could not retrieve pairing token');await navigator.clipboard.writeText(r.token);note.textContent='Manual token copied. Paste it into the extension popup.'}catch(err){note.textContent=err.message||'Could not copy token'}finally{tokenButton.disabled=false}});
 if(pause)pause.addEventListener('change',async()=>{pause.disabled=true;try{const r=await post({action:'companion_pause',paused:pause.checked},pause);if(!r.ok)throw new Error(r.error||'Could not update pause state');note.textContent=pause.checked?'Browser companion paused.':'Browser companion resumed.'}catch(err){pause.checked=!pause.checked;note.textContent=err.message||'Could not update pause state'}finally{pause.disabled=false}});
})();
document.querySelectorAll('[data-askrun]').forEach(b=>b.addEventListener('click',()=>{
 if(!window.jhChat){toast('Ask AI panel is off');return}
 window.jhChat.open();
 const inp=document.getElementById('jhchat-in');
 if(inp){inp.value=b.dataset.askrun||'';inp.dispatchEvent(new Event('input',{bubbles:true}));inp.focus()}
}));
document.querySelectorAll('[data-cancel]').forEach(b=>b.addEventListener('click',async()=>{
 b.disabled=true;
 const r=await actionRequest('/action',{action:'cancel',automation:b.dataset.cancel},{'Content-Type':'application/json'},b);
 if(!r.ok){b.disabled=false;toast(r.error||'Could not cancel queued run');return}toast('Queued run cancelled');setTimeout(()=>location.reload(),700)}));
document.querySelectorAll('[data-cadence]').forEach(sl=>sl.addEventListener('change',async()=>{
 const r=await actionRequest('/action',{action:'cadence',automation:sl.dataset.cadence,hours:+sl.value},{'Content-Type':'application/json'},sl);
 toast(r.ok?'Schedule updated':(r.error||'Could not update'));if(r.ok)setTimeout(()=>location.reload(),600)}));
document.querySelectorAll('[data-time]').forEach(sl=>sl.addEventListener('change',async()=>{
 const r=await actionRequest('/action',{action:'time',time:sl.value},{'Content-Type':'application/json'},sl);
 toast(r.ok?'Daily scan now runs at '+sl.value:'Could not change: '+(r.error||'error'));if(r.ok)setTimeout(()=>location.reload(),800)}));
document.querySelectorAll('[data-wake]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;
 const r=await actionRequest('/action',{action:'wake'},{'Content-Type':'application/json'},b);
 toast(r.ok?'Wake-to-run enabled':'Could not change: '+(r.error||'error'));b.disabled=false;if(r.ok)setTimeout(()=>location.reload(),900)}));
document.querySelectorAll('[data-toggle]').forEach(b=>b.addEventListener('click',async()=>{
 b.disabled=true;const on=b.dataset.on==='1';const r=await actionRequest('/action',{action:on?'pause':'resume',automation:b.dataset.toggle},{'Content-Type':'application/json'},b);
 toast(r.ok?(on?'Paused':'Resumed'):('Could not change: '+(r.error||'error')));b.disabled=false;if(r.ok)setTimeout(()=>location.reload(),700)}));
(()=>{const t=document.createElement('div');t.id='tip';document.body.appendChild(t);
document.querySelectorAll('[data-tip]').forEach(el=>{el.addEventListener('mousemove',ev=>{t.textContent=el.dataset.tip;t.style.opacity=1;
t.style.left=Math.min(ev.clientX+12,innerWidth-t.offsetWidth-8)+'px';t.style.top=(ev.clientY+14)+'px'});el.addEventListener('mouseleave',()=>t.style.opacity=0)})})();
(()=>{const g=id=>document.getElementById(id),box=g('gmail-imap');if(!box)return;
 const setSt=(txt,cls)=>{const s=g('im-status');s.textContent=txt||'';s.className='ai-status'+(cls?' '+cls:'')};
 const readForm=()=>({enabled:g('im-enabled').checked,imap_user:g('im-user').value.trim(),imap_host:g('im-host').value.trim(),
  folder:g('im-folder').value.trim(),since_days:g('im-days').value});
 async function ipost(action,payload,button=null){return actionRequest('/profile/action',Object.assign({action},payload||{}),{'Content-Type':'application/json','X-Legwork':'1'},button)}
 box.querySelectorAll('[data-improv]').forEach(c=>c.addEventListener('click',()=>{
  box.querySelectorAll('[data-improv]').forEach(x=>x.classList.remove('on'));c.classList.add('on');
  const mode=c.dataset.improv;
  if(mode==='gmail'){g('im-host').value='imap.gmail.com';g('im-pass').placeholder='xxxx xxxx xxxx xxxx (16-char Google App Password)'}
  else{if(g('im-host').value==='imap.gmail.com')g('im-host').value='';g('im-host').focus();g('im-pass').placeholder='App-specific IMAP password'}
 }));
 g('im-pass').addEventListener('input',()=>{if(g('im-pass').value.trim())g('im-enabled').checked=true});
 g('im-test').addEventListener('click',async()=>{const b=g('im-test');b.disabled=true;setSt('Testing read-only IMAP login…','');
  const r=await ipost('imap_test',{form:readForm(),password:g('im-pass').value.trim()||null},b);b.disabled=false;
  setSt(r.ok?(r.note||'Connected'):(r.error||'Connection failed'),r.ok?'ok':'err')});
 g('im-save').addEventListener('click',async()=>{const b=g('im-save');b.disabled=true;setSt('Saving…','');
  const r=await ipost('imap_save',{form:readForm(),password:g('im-pass').value.trim()||null},b);
  if(!r.ok){setSt((r.errors||[r.error]).join(' · ')||'Could not save','err');b.disabled=false;return}
  toast('Email settings saved');setTimeout(()=>location.reload(),450)});
 const sb=g('im-scan');if(sb)sb.addEventListener('click',async()=>{sb.disabled=true;setSt('Scanning INBOX for application confirmations…','');
  const r=await ipost('imap_scan_confirmations',{dry_run:false},sb);sb.disabled=false;
  if(!r.ok){setSt(r.error||'Scan failed','err');return}
  const rec=(r.recorded||[]).length,m=(r.matched||[]).length,sc=r.scanned||0;
  setSt(`Scanned ${sc} email(s): ${m} confirmation(s) matched, ${rec} newly recorded.`,'ok');
  if(rec)setTimeout(()=>location.reload(),1200)})})();
(()=>{const sched=()=>{setTimeout(()=>{
 const tab=window.__autoActiveTab?window.__autoActiveTab():'sweeps';
 if(tab==='ai'||tab==='email'){sched();return}
 location.reload()},60000)};sched()})();""" + profile_page.AI_JS
    return body, script
