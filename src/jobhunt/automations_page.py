"""Automations control page (/automations): every sweep, its health, history, re-trigger and pause."""
import datetime as dt

from . import ui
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
.auto-view .panel{border-radius:17px;min-width:0;overflow-x:auto}
.auto-view .ph h2{font:400 23px/1.25 Georgia,serif;letter-spacing:-.035em}
.auto-view .ph .sub,.auto-view .alert .aw{white-space:normal;overflow-wrap:anywhere}
.auto-view .alert{height:auto;min-height:52px;flex-wrap:wrap;padding-block:10px}
.auto-view .t.auto{min-width:1030px}.auto-view .t.dense{min-width:768px}.auto-view .t.two{min-width:360px}
.auto-view .t tbody tr:hover{background:color-mix(in srgb,var(--green-700) 6%,transparent)}
.auto-view .t :is(select,input){background:var(--bg-100);color:var(--gray-1000);border:1px solid var(--gray-300);border-radius:8px;min-height:30px}
.auto-view .keyrow,.auto-view .seg-group{flex-wrap:wrap;height:auto;gap:8px}
.auto-view .chart svg{min-width:560px}.auto-view .ax text{fill:var(--gray-900)}
.auto-panels{display:grid;grid-template-columns:minmax(0,2fr) minmax(360px,1fr);gap:18px;align-items:start}
@media(max-width:1350px){.auto-panels{grid-template-columns:minmax(0,1fr)}}
@media(max-width:640px){.auto-view .alert .aw{flex-basis:100%;padding:6px 0}}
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
        return f'<select class="sel" data-time title="Daily start time (changes the Windows task)">{opts}</select>'
    opts = "".join(f'<option value="{h}" {"selected" if h == i["cadence"] else ""}>{"weekly" if h == 168 else f"{h}h"}</option>' for h in CADENCES)
    return f'<select class="sel" data-cadence="{i["key"]}" title="How often it should run">{opts}</select>'


def build(snap, prefs=None):
    from . import profile, profile_page
    prefs = prefs if prefs is not None else profile.load_prefs()
    items, runs, sched = snap["items"], snap["runs"], snap["sched"]
    now = dt.datetime.now()
    healthy = sum(1 for i in items if i["health"] == "healthy")
    lh, ls = snap["last_harvest"], snap["last_scan"]
    names = {i["key"]: i["name"] for i in items}
    names.setdefault("assistant", "Ask AI (you applied)")
    found7 = sum(snap["by_src"].values())
    src_line = " · ".join(f"{SHORT[k]} {snap['by_src'].get(k, 0)}" for k in SHORT if snap["by_src"].get(k))
    nxt = sched.get("next")
    check = "07:30 check"
    for i in items:
        i["check"] = check

    # ---- alerts (reference: one card per anomaly, the only loud thing on the page)
    alerts = []
    for i in items:
        if i.get("why"):
            why, fix = i["why"]
            act = (f'<button class="btn sm" data-run="{i["key"]}">{ui.ICONS["play"] if i["runner"] == "local" else CLOCK}'
                   f'{"Run now" if i["runner"] == "local" else "Queue run"}</button>' if i["key"] != "daily_scan" else
                   '<a class="btn sm" href="#connections">Get API keys</a>')
            short = {"daily_scan": "The scheduled `jobhunt run` harvests (JobSpy only when opted in) and re-scores; browser and inbox sweeps come from your AI assistant",
                     "alerts": f"Not read for {int((i['age_h'] or 0) // 24)} days - it wasn't in the 07:30 check until today. Next: Sat 07:30, or queue now"}.get(i["key"], why)
            alerts.append((HEALTH[i["health"]], i["name"], short, why + " " + fix, act))
    if snap["late"] and not sched.get("wake"):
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

    legend = ('<span class="seg-group"><span><span class="dot" style="background:var(--blue-700)"></span>New roles</span>'
              '<span class="mono">14 days</span></span>')
    key = (f'<span class="seg-group key"><span><span class="sw" style="background:var(--gray-900)"></span>run</span>'
           f'<span><span class="sw" style="background:var(--amber-700)"></span>degraded</span>'
           f'<span>{ui.ICONS["play"]}this PC</span><span>{CLOCK}Claude · {check}</span><span>{PAUSE}pause</span></span>')
    off_hint = "".join(f'<div class="keyrow"><span class="dim">{e(i["reason"]).replace("`", "")}</span></div>'
                       for i in items if i["health"] == "off")
    table = f"""<section class="panel">
 <div class="ph"><h2>Automations</h2><span class="sub">{len(items)} sweeps</span><div class="tools">{key}</div></div>
 <table class="t fixed auto"><colgroup><col><col style="width:76px"><col style="width:88px"><col style="width:168px"><col style="width:64px"><col style="width:126px"><col style="width:68px"><col style="width:108px"><col style="width:64px"></colgroup>
 <thead><tr><th>Automation · source</th><th>Every</th><th>Last run</th><th>Next run</th><th class="r" title="new roles from the last run">New</th><th>Runs · 14 days</th><th class="r" title="days with a run, of the last 14">Days</th><th>Status</th><th></th></tr></thead>
 <tbody>{''.join(rows)}</tbody></table>{off_hint}</section>"""
    panel = f"""<section class="panel">
 <div class="ph"><h2>Harvest</h2><span class="sub">new roles kept per day, all sources</span><div class="tools">{legend}</div></div>
 <div class="chart">{area(snap['harvest'], 120)}</div></section>"""

    log_rows = "".join(
        f'<tr style="opacity:{max(.7, 1 - k * .06):.2f}"><td class="mono dimmer">{e(ui.when(r["started_at"]))}</td><td class="trunc dim">{e(names.get(r["automation"], r["automation"]))}</td>'
        + (f'<td><span class="quiet"><span class="dot" style="background:var(--gray-500)"></span>Success</span></td>' if r["status"] == "ok" else
           f'<td><span class="chip {RUN_STATUS.get(r["status"], ("", "c-gray"))[1]}"><i></i>{RUN_STATUS.get(r["status"], (r["status"],))[0]}</span></td>')
        + f'<td class="r mono dim">{r["new"] if r["new"] is not None else "—"}</td>'
        f'<td class="dimmer trunc" title="{e(r["note"])}">{e(r["note"])}</td>'
        f'<td class="dimmer">{e({"claude session": "claude", "schedule (late)": "schedule"}.get(r["trigger"], r["trigger"]))}</td></tr>'
        for k, r in enumerate(runs[:12]))
    log = f"""<section class="panel">
 <div class="ph"><h2>Run log</h2><span class="sub">latest {min(12, len(runs))} of {len(runs)}</span></div>
 <table class="t dense fixed"><colgroup><col style="width:136px"><col style="width:168px"><col style="width:108px"><col style="width:72px"><col><col style="width:88px"></colgroup><thead><tr><th>When</th><th>Automation</th><th>Result</th><th class="r">New</th><th>Note</th><th>Trigger</th></tr></thead>
 <tbody>{log_rows or '<tr><td colspan=6 class="empty">No runs yet</td></tr>'}</tbody></table></section>"""

    sched_ok = sched.get("state") == "Ready" and sched.get("result") == "0"
    conns = [
        ("Gmail", _monitored_email(), "Outcome evidence + job-alert emails", ("Connected", "c-green")),
        ("Chrome", "claude-in-chrome", "Reed · Indeed · LinkedIn harvests", ("Connected", "c-green")),
        ("Task Scheduler", TASK_NAME, f"Last ran {ui.when(sched.get('last'))} · exit {sched.get('result', '?')}",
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
    boards_hint = ('<div class="keyrow"><span class="dim">Add a job board:</span> <code class="mono">jobhunt sources add-portal &lt;folder URL&gt;</code> '
                   '<a href="https://github.com/ai-job-search-dev/community-portals/tree/main/portals" target="_blank" rel="noopener">community-portals ↗</a></div>')
    alerts_hint = ('<div class="keyrow"><span class="dim">Email alerts:</span> '
                   '<a href="/alerts-setup">Set up free job-board alerts + the Gmail filters file ↗</a></div>')
    keys = ('<div class="keyrow"><span class="dim">Get API keys:</span> <a href="https://developer.adzuna.com/" target="_blank" rel="noopener">Adzuna ↗</a>'
            '<a href="https://www.reed.co.uk/developers" target="_blank" rel="noopener">Reed ↗</a></div>')
    ai_btn = ('<div class="keyrow"><span class="dim">Watch or steer the work:</span> '
              '<button class="btn sm" data-openai>Open AI session</button></div>') if _worker_label() != "none found" else ""
    connections = f"""<section class="panel" id="connections"><div class="ph"><h2>Connections</h2><span class="sub">{len(conns)}</span></div>
 <table class="t fixed two"><tbody>{conn_rows}</tbody></table>{ai_btn}{alerts_hint}{boards_hint}{keys}</section>"""

    ai_panel = profile_page.ai_card(prefs)
    body = f"""<style>{CSS}{profile_page.AI_CSS}</style><div class="auto-view"><div class="head"><div><h1>Automations</h1>
 <p class="lede">Every sweep that feeds the board: what ran, what it found, and what needs a nudge.</p></div>
 <div style="display:flex;gap:8px;flex-wrap:wrap"><a class="btn sm" href="#ai-models">AI &amp; models</a>
 <a class="btn sm" href="#connections">Connections</a></div></div>
{strip}{alert_panel}{table}{ai_panel}{panel}
<div class="auto-panels">{log}{connections}</div></div>"""
    script = """document.querySelectorAll('[data-cancel]').forEach(b=>b.addEventListener('click',async()=>{
 b.disabled=true;await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'cancel',automation:b.dataset.cancel})});
 toast('Queued run cancelled');setTimeout(()=>location.reload(),700)}));
document.querySelectorAll('[data-cadence]').forEach(sl=>sl.addEventListener('change',async()=>{
 const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'cadence',automation:sl.dataset.cadence,hours:+sl.value})}).then(r=>r.json()).catch(()=>({ok:false}));
 toast(r.ok?'Schedule updated':'Could not update');setTimeout(()=>location.reload(),600)}));
document.querySelectorAll('[data-time]').forEach(sl=>sl.addEventListener('change',async()=>{
 const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'time',time:sl.value})}).then(r=>r.json()).catch(()=>({ok:false}));
 toast(r.ok?'Daily scan now runs at '+sl.value:'Could not change: '+(r.error||'error'));setTimeout(()=>location.reload(),800)}));
document.querySelectorAll('[data-wake]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;
 const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'wake'})}).then(r=>r.json()).catch(()=>({ok:false}));
 toast(r.ok?'Wake-to-run enabled':'Could not change: '+(r.error||'error'));setTimeout(()=>location.reload(),900)}));
document.querySelectorAll('[data-toggle]').forEach(b=>b.addEventListener('click',async()=>{
 b.disabled=true;const on=b.dataset.on==='1';const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({action:on?'pause':'resume',automation:b.dataset.toggle})}).then(r=>r.json()).catch(()=>({ok:false}));
 toast(r.ok?(on?'Paused':'Resumed'):('Could not change: '+(r.error||'error')));setTimeout(()=>location.reload(),700)}));
(()=>{const t=document.createElement('div');t.id='tip';document.body.appendChild(t);
document.querySelectorAll('[data-tip]').forEach(el=>{el.addEventListener('mousemove',ev=>{t.textContent=el.dataset.tip;t.style.opacity=1;
t.style.left=Math.min(ev.clientX+12,innerWidth-t.offsetWidth-8)+'px';t.style.top=(ev.clientY+14)+'px'});el.addEventListener('mouseleave',()=>t.style.opacity=0)})})();
(()=>{const sched=()=>{setTimeout(()=>{
 const f=document.getElementById('ai-prov-form'),d=document.getElementById('aidiff'),m=document.getElementById('ai-models');
 if((f&&!f.hidden)||(d&&!d.hidden)||(m&&m.contains(document.activeElement))){sched();return}
 location.reload()},60000)};sched()})();""" + profile_page.AI_JS
    return body, script
