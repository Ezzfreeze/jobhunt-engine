#!/usr/bin/env python3
"""Stats tab for the Legwork app (/stats). Server-rendered HTML, no external libs.

Outcome colours (validated with the dataviz palette checker, light + dark, CVD-safe):
  progressed = blue (series-1), declined = orange (series-2), awaiting / ghosted = neutral greys.
Identity is never colour-only: every bar has a legend, direct counts and a table view.
"""
import html

from . import report as reportmod

OUTCOMES = [("progressed", "Progressed"), ("declined", "Declined / closed"),
            ("ghosted", "Ghosted (14d+)"), ("awaiting", "Awaiting reply")]

CSS = r"""
.viz{--o-prog:#257de0;--o-decl:#f47230;--o-ghost:#b8bec7;--o-wait:#dde1e6;--grid:#e7e7e7}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]) .viz{--o-prog:#338ced;--o-decl:#e76624;--o-ghost:#5a616b;--o-wait:#353b44;--grid:#303030}}
:root[data-theme=dark] .viz{--o-prog:#338ced;--o-decl:#e76624;--o-ghost:#5a616b;--o-wait:#353b44;--grid:#303030}
.tabs{display:flex;gap:6px;margin:0 0 18px}
.tabs a{padding:7px 14px;border-radius:999px;border:1px solid var(--line);color:var(--mut);text-decoration:none;font-weight:600;font-size:14px;background:var(--card)}
.tabs a.on{background:var(--ink);color:var(--bg);border-color:var(--ink)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:14px 0 22px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.kpi b{display:block;font-size:26px;line-height:1.1;font-variant-numeric:tabular-nums}
.kpi span{color:var(--mut);font-size:13px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 16px 12px;margin:0 0 16px}
.panel h2{font-size:16px;margin:0 0 2px}.panel .sub{color:var(--mut);font-size:13px;margin:0 0 12px}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:var(--mut);margin:0 0 14px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.brow{display:grid;grid-template-columns:minmax(120px,190px) 1fr 44px;gap:10px;align-items:center;margin:0 0 9px;font-size:14px}
.brow .lab{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.brow .n{text-align:right;color:var(--mut);font-variant-numeric:tabular-nums;font-size:13px}
.track{display:flex;gap:2px;height:22px}
.seg{height:100%;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:600;color:#fff;min-width:2px;cursor:default}
.seg:first-child{border-radius:4px 0 0 4px}.seg:last-child{border-radius:0 4px 4px 0}.seg:only-child{border-radius:4px}
.seg.wait,.seg.ghost{color:var(--ink)}
.insights{margin:0;padding-left:18px}.insights li{margin:0 0 6px}
details.tbl{margin-top:8px}details.tbl summary{cursor:pointer;color:var(--mut);font-size:13px}
details.tbl table,.log table{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px}
details.tbl th,details.tbl td,.log th,.log td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}
.log td.when{white-space:nowrap;color:var(--mut)}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}
.p-progressed{background:var(--o-prog);color:#fff}.p-declined{background:var(--o-decl);color:#fff}
.p-awaiting{background:var(--o-wait);color:var(--ink)}.p-ghosted{background:var(--o-ghost);color:var(--ink)}
.days{display:flex;align-items:flex-end;gap:4px;height:90px;border-bottom:1px solid var(--grid);padding-top:6px}
.days .col{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%}
.days .bar{width:70%;max-width:34px;background:var(--o-prog);border-radius:4px 4px 0 0}
.days .v{font-size:12px;color:var(--mut)}.dlab{display:flex;gap:4px}.dlab span{flex:1;text-align:center;font-size:11px;color:var(--mut)}
#tip{position:fixed;pointer-events:none;background:var(--ink);color:var(--bg);font-size:12px;padding:6px 9px;border-radius:8px;opacity:0;transition:opacity .08s;z-index:9;max-width:260px}
@media (max-width:560px){.brow{grid-template-columns:110px 1fr 34px}.seg{font-size:11px}}
"""

JS = r"""
(()=>{const t=document.getElementById('tip');
document.querySelectorAll('[data-tip]').forEach(el=>{
 el.addEventListener('mousemove',e=>{t.textContent=el.dataset.tip;t.style.opacity=1;
  const x=Math.min(e.clientX+14,innerWidth-t.offsetWidth-8);t.style.left=x+'px';t.style.top=(e.clientY+14)+'px'});
 el.addEventListener('mouseleave',()=>t.style.opacity=0);});})();
"""

CLS = {"progressed": "prog", "declined": "decl", "ghosted": "ghost", "awaiting": "wait"}
VAR = {"progressed": "--o-prog", "declined": "--o-decl", "ghosted": "--o-ghost", "awaiting": "--o-wait"}


def legend():
    return '<div class="legend">' + "".join(
        f'<span><i style="background:var({VAR[k]})"></i>{l}</span>' for k, l in OUTCOMES) + "</div>"


def bars(dim, scale_max):
    out = []
    for r in dim["rows"]:
        segs = []
        for k, lab in OUTCOMES:
            v = r[k]
            if not v:
                continue
            pct = 100 * v / scale_max
            tip = f"{r['cat']}: {v} {lab.lower()} of {r['n']}"
            segs.append(f'<div class="seg {CLS[k]}" style="width:{pct:.2f}%;background:var({VAR[k]})" '
                        f'data-tip="{html.escape(tip)}">{v if pct >= 6 else ""}</div>')
        rate = f"{round(100 * r['progressed'] / r['n'])}% progressed" if r["n"] else ""
        out.append(f'<div class="brow"><div class="lab" title="{html.escape(r["cat"])}">{html.escape(str(r["cat"]))}</div>'
                   f'<div class="track" role="img" aria-label="{html.escape(r["cat"])}: {r["progressed"]} progressed, '
                   f'{r["declined"]} declined, {r["ghosted"]} ghosted, {r["awaiting"]} awaiting">{"".join(segs)}</div>'
                   f'<div class="n" data-tip="{html.escape(rate)}">{r["n"]}</div></div>')
    table = ("<details class='tbl'><summary>Table view</summary><table><thead><tr><th>"
             + html.escape(dim["label"]) + "</th><th>Applied</th><th>Progressed</th><th>Declined</th>"
             "<th>Ghosted</th><th>Awaiting</th><th>Progress rate</th></tr></thead><tbody>"
             + "".join(f"<tr><td>{html.escape(str(r['cat']))}</td><td>{r['n']}</td><td>{r['progressed']}</td>"
                       f"<td>{r['declined']}</td><td>{r['ghosted']}</td><td>{r['awaiting']}</td>"
                       f"<td>{round(100 * r['progressed'] / r['n']) if r['n'] else 0}%</td></tr>" for r in dim["rows"])
             + "</tbody></table></details>")
    return "".join(out) + table


def panel(title, sub, body):
    return f'<section class="panel"><h2>{title}</h2><p class="sub">{sub}</p>{body}</section>'


def build(s, insights):
    c = s["counts"]
    kpis = [(s["total"], "applications sent"), (s["replied"], f"replies ({s['response_rate']}%)"),
            (c.get("progressed", 0), f"progressed ({s['progress_rate']}%)"),
            (c.get("declined", 0), "declined / closed"), (c.get("awaiting", 0), "awaiting reply"),
            (c.get("ghosted", 0), "ghosted (14d+)"),
            (f"{s['median_days_to_reply']}d" if s["median_days_to_reply"] is not None else "–", "typical reply time")]
    kpi_html = '<div class="kpis">' + "".join(f'<div class="kpi"><b>{v}</b><span>{l}</span></div>' for v, l in kpis) + "</div>"

    scale = max([r["n"] for d in s["dims"].values() for r in d["rows"]] + [1])
    panels = []
    subs = {"role_family": "Which kinds of role turn into conversations - the core question.",
            "pay_band": "Bottom of the advertised range. Where the ceiling is that still gets a reply.",
            "workstyle": "Remote vs hybrid vs on-site - the work-from-home goal.",
            "track": "Dream (analyst / PMO / process) vs stop-gap (site, supervision, production).",
            "channel": "Where the application went in.",
            "like_band": "Is the scoring honest? Higher predicted chance should mean more progressions."}
    for key in ("role_family", "pay_band", "workstyle", "track", "channel", "like_band"):
        d = s["dims"][key]
        panels.append(panel(html.escape(d["label"]), subs[key], legend() + bars(d, scale)))

    from . import outcomes as _oc
    bands = ["£45k+", "£40–45k", "£35–40k", "Under £35k", "Not stated"]
    styles = ["remote", "hybrid", "onsite"]
    cell = {}
    for r in s["rows"]:
        k = (_oc.pay_band(r.get("pay_min")), r.get("workstyle") or "onsite")
        n_, p_ = cell.get(k, (0, 0))
        cell[k] = (n_ + 1, p_ + (1 if r["outcome"] == "progressed" else 0))
    bestc = max((k for k, v in cell.items() if v[1]), key=lambda k: (cell[k][1] / cell[k][0], cell[k][0]), default=None)
    def gc(b, w):
        n_, p_ = cell.get((b, w), (0, 0))
        if not n_:
            return '<td class="r mono" style="color:var(--gray-500)">·</td>'
        if p_ and (b, w) != bestc:
            return f'<td class="r mono" title="{w}, {b}: {p_} progressed of {n_} sent">{p_}/{n_}</td>'
        if p_:
            return f'<td class="r" title="{w}, {b}: {p_} progressed of {n_} sent"><span class="chip c-blue">{p_}/{n_}</span></td>'
        return f'<td class="r mono dimmer" title="{w}, {b}: 0 progressed of {n_} sent">0/{n_}</td>'
    grid_rows = "".join(f'<tr><td class="dim">{b}</td>{"".join(gc(b, w) for w in styles)}</tr>' for b in bands)
    goal_panel = (f'<section class="panel"><div class="ph"><h2>Goal grid</h2><span class="sub">progressed / sent · goal = top-left</span></div>'
                  f'<table class="t fixed"><colgroup><col><col style="width:22%"><col style="width:22%"><col style="width:22%"></colgroup>'
                  f'<thead><tr><th>Pay (from)</th>{"".join(f"<th class=r>{w}</th>" for w in styles)}</tr></thead><tbody>{grid_rows}</tbody></table></section>')
    days = s["by_day"]
    mx = max(days.values() or [1])
    day_html = ('<div class="days">' + "".join(
        f'<div class="col" data-tip="{d}: {v} applied"><span class="v">{v}</span>'
        f'<div class="bar" style="height:{max(4, 70 * v / mx):.0f}px"></div></div>' for d, v in days.items())
                + '</div><div class="dlab">' + "".join(f"<span>{d[8:10]}/{d[5:7]}</span>" for d in days) + "</div>")

    log_rows = []
    for r in sorted(s["rows"], key=lambda r: (["progressed", "declined", "ghosted", "awaiting"].index(r["outcome"]),
                                              str(r.get("applied_at") or ""))):
        last = r["events"][-1] if r["events"] else {}
        ev = f"{html.escape(last.get('kind', ''))} · {html.escape(last.get('source') or '')}" if last else ""
        pay = f"£{r['pay_min']:,}" if r.get("pay_min") else "–"
        log_rows.append(f"<tr><td><span class='pill p-{r['outcome']}'>{r['outcome'].title()}</span></td>"
                        f"<td>{html.escape(r['title'] or '')}<br><small style='color:var(--mut)'>"
                        f"{html.escape(r['company'] or '')}</small></td><td>{html.escape(r.get('role_family') or '')}</td>"
                        f"<td>{html.escape(r.get('workstyle') or '')}</td><td>{pay}</td>"
                        f"<td class='when'>{str(r.get('applied_at') or '')[:10]}</td><td>{ev}</td></tr>")
    log = ('<section class="panel log"><h2>Evidence log</h2><p class="sub">Every outcome comes from a source we can '
           're-read (Gmail message, Indeed / LinkedIn message). Latest event shown.</p><div style="overflow-x:auto">'
           '<table><thead><tr><th>Outcome</th><th>Role</th><th>Type</th><th>Work</th><th>Pay from</th><th>Applied</th>'
           '<th>Latest evidence</th></tr></thead><tbody>' + "".join(log_rows) + "</tbody></table></div></section>")

    ins = '<ul class="insights">' + "".join(f"<li>{html.escape(i)}</li>" for i in insights) + "</ul>"
    body = (kpi_html + panel("What the data says", "Auto-generated from the outcomes below; refreshed on every load.", ins)
            + "".join(panels[:3])
            + panel("Applications per day", "Volume - the target was ~20/day in week one.", day_html)
            + "".join(panels[3:]) + log)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Legwork Stats</title><link rel="icon" type="image/svg+xml" href="/favicon.svg"><style>{reportmod._CSS}{CSS}</style></head>
<body><div class="wrap viz">
<nav class="tabs"><a href="/">Jobs board</a><a class="on" href="/stats">Stats</a></nav>
<header><div class="eyebrow">Legwork · what's working</div><h1>Application outcomes</h1>
<p class="lead">Since {html.escape(min((str(r.get('applied_at') or '')[:10] for r in s['rows'] if r.get('applied_at')), default='-'))} · as of {s['today']}. Goal: the best-paid remote role you can land.</p></header>
{body}
<div id="tip" role="tooltip"></div>
</div><script>{JS}</script></body></html>"""


# ---------------------------------------------------------------- shell version (design loop piece 3)
OC = {"progressed": "var(--green-700)", "declined": "var(--stat-closed)",
      "ghosted": "var(--stat-ghost)", "awaiting": "var(--stat-wait)"}

SHELL_CSS = r"""
.stats-view{--stat-closed:#c57337;--stat-ghost:#738891;--stat-wait:#c9d2d2;min-width:0}
html[data-theme=dark] .stats-view{--stat-closed:#efa569;--stat-ghost:#93a3b1;--stat-wait:#50635f}
.stats-view .panel{border-radius:17px;min-width:0;overflow-x:auto}
.stats-view .ph h2{font:400 23px/1.25 Georgia,serif;letter-spacing:-.035em}
.stats-view .ph .sub,.stats-view .irow .trunc{white-space:normal;overflow-wrap:anywhere}
.stats-view .ph .seg-group{display:flex;flex-wrap:wrap;height:auto;gap:8px}
.stats-view .irow{height:auto;min-height:44px;padding-block:10px;line-height:1.5}
.stats-view .irow .ib{color:var(--green-700)}
.stats-view .sbar{border-radius:6px;overflow:hidden}
.stats-view .g2{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,600px),1fr));gap:18px}
.stats-view .g2>.panel{min-width:0}
.stats-view table.t.fixed{min-width:555px}.stats-view table.t.fixed.dense{min-width:1000px}
.stats-view .chart svg{min-width:570px}.stats-view .chart .ax text{fill:var(--gray-900)}
.stats-view .t tbody tr:hover{background:color-mix(in srgb,var(--green-700) 6%,transparent)}
"""


def _sbar(r, scale):
    """Thin 8px stacked bar, 2px surface gaps, square ends; tooltip per segment."""
    segs = []
    for k, lab in OUTCOMES:
        v = r[k]
        if v:
            segs.append(f'<span style="flex:{v};background:{OC[k]}" data-tip="{html.escape(str(r["cat"]))}: {v} {lab.lower()} of {r["n"]}"></span>')
    pad = scale - r["n"]
    if pad > 0:
        segs.append(f'<span style="flex:{pad};background:transparent"></span>')
    return f'<div class="sbar">{"".join(segs)}</div>'


def build_shell(s, insights):
    from . import ui
    c = s["counts"]
    stat = lambda l, v, x: f'<div class="st"><span class="l">{l}</span><span class="v">{v}</span><span class="s">{x}</span></div>'
    strip = ('<div class="strip">' + stat("Sent", s["total"], f"since {min((str(r.get('applied_at') or '')[:10] for r in s['rows'] if r.get('applied_at')), default='-')}")
             + stat("Replies", s["replied"], f"{s['response_rate']}% reply rate")
             + stat("Progressed", c.get("progressed", 0), f"{s['progress_rate']}% · {c.get('declined', 0)} declined")
             + stat("Typical reply", f"{s['median_days_to_reply']}d" if s["median_days_to_reply"] is not None else "—",
                    f"{c.get('awaiting', 0)} awaiting") + '</div>')

    ins = "".join(f'<div class="irow{" goal" if t.startswith("Goal check") else ""}"><span class="ib">{i + 1:02d}</span><span class="trunc" title="{html.escape(t)}">{html.escape(t)}</span></div>' for i, t in enumerate(insights))
    ins_panel = f'<section class="panel"><div class="ph"><h2>What the data says</h2><span class="sub">recomputed on every load · * in tables = fewer than 5 sent, treat as a hint</span></div>{ins}</section>'

    legend = ('<span class="seg-group">' + "".join(f'<span><span class="dot" style="background:{OC[k]}"></span>{l}</span>' for k, l in OUTCOMES) + '</span>')
    subs = {"role_family": "Which kinds of role turn into conversations", "pay_band": "Bottom of the advertised range",
            "workstyle": "The work-from-home goal", "track": "Dream vs stop-gap",
            "channel": "Where the application went in", "like_band": "Is the scoring honest?"}
    panels = []
    gscale = max([r["n"] for dd in s["dims"].values() for r in dd["rows"]] + [1])   # one shared scale
    for key in ("role_family", "pay_band", "workstyle", "track", "channel", "like_band"):
        d = s["dims"][key]
        scale = gscale
        elig = [r for r in d["rows"] if r["n"] >= 5 and r["progressed"]]
        best = max(elig, key=lambda r: r["progressed"] / r["n"], default=None)
        z = lambda v: f'<td class="r mono{" dim" if v else ""}" style="{"" if v else "color:var(--gray-500)"}">{v}</td>'
        def rate(r):
            pct = f'{round(100 * r["progressed"] / r["n"]) if r["n"] else 0}%{"*" if r["n"] < 5 else ""}'
            if r is best:
                return f'<td class="r"><span class="chip c-blue" title="best rate with 5+ sent">{pct}</span></td>'
            return f'<td class="r mono dimmer">{pct}</td>'
        rows = "".join(
            f'<tr><td class="trunc dim" title="{html.escape(str(r["cat"]))}">{html.escape(str(r["cat"]))}</td><td>{_sbar(r, scale)}</td>'
            + z(r["n"]) + z(r["progressed"]) + z(r["declined"]) + z(r["awaiting"] + r["ghosted"]) + rate(r) + '</tr>' for r in d["rows"])
        title = {"like_band": "Predicted chance", "pay_band": "Pay (from)"}.get(key, d["label"])
        panels.append(f'<section class="panel"><div class="ph"><h2>{html.escape(title)}</h2><span class="sub">{subs[key]}</span></div>'
                      f'<table class="t fixed"><colgroup><col style="width:30%"><col><col style="width:60px"><col style="width:60px"><col style="width:60px"><col style="width:60px"><col style="width:68px"></colgroup>'
                      f'<thead><tr><th>Group</th><th>Outcomes</th><th class="r">Sent</th><th class="r" title="progressed">Prog</th><th class="r" title="declined / closed">Decl</th><th class="r" title="awaiting reply + ghosted">Wait</th><th class="r" title="progressed ÷ sent; * = fewer than 5 sent">Rate</th></tr></thead>'
                      f'<tbody>{rows}</tbody></table></section>')

    from . import outcomes as _oc
    bands = ["£45k+", "£40–45k", "£35–40k", "Under £35k", "Not stated"]
    styles = ["remote", "hybrid", "onsite"]
    cell = {}
    for r in s["rows"]:
        k = (_oc.pay_band(r.get("pay_min")), r.get("workstyle") or "onsite")
        n_, p_ = cell.get(k, (0, 0))
        cell[k] = (n_ + 1, p_ + (1 if r["outcome"] == "progressed" else 0))
    bestc = max((k for k, v in cell.items() if v[1]), key=lambda k: (cell[k][1] / cell[k][0], cell[k][0]), default=None)
    def gc(b, w):
        n_, p_ = cell.get((b, w), (0, 0))
        if not n_:
            return '<td class="r mono" style="color:var(--gray-500)">·</td>'
        if p_ and (b, w) != bestc:
            return f'<td class="r mono" title="{w}, {b}: {p_} progressed of {n_} sent">{p_}/{n_}</td>'
        if p_:
            return f'<td class="r" title="{w}, {b}: {p_} progressed of {n_} sent"><span class="chip c-blue">{p_}/{n_}</span></td>'
        return f'<td class="r mono dimmer" title="{w}, {b}: 0 progressed of {n_} sent">0/{n_}</td>'
    grid_rows = "".join(f'<tr><td class="dim">{b}</td>{"".join(gc(b, w) for w in styles)}</tr>' for b in bands)
    goal_panel = (f'<section class="panel"><div class="ph"><h2>Goal grid</h2><span class="sub">progressed / sent · goal = top-left</span></div>'
                  f'<table class="t fixed"><colgroup><col><col style="width:22%"><col style="width:22%"><col style="width:22%"></colgroup>'
                  f'<thead><tr><th>Pay (from)</th>{"".join(f"<th class=r>{w}</th>" for w in styles)}</tr></thead><tbody>{grid_rows}</tbody></table></section>')
    import datetime as _dt
    per = {}
    for r in s["rows"]:
        d = str(r.get("applied_at") or "")[:10]
        if d:
            per.setdefault(d, {k: 0 for k, _ in OUTCOMES})[r["outcome"]] += 1
    days = []
    if per:
        d0 = _dt.date.fromisoformat(min(per)); d1 = _dt.date.fromisoformat(s["today"])
        days = [(d0 + _dt.timedelta(i)).isoformat() for i in range((d1 - d0).days + 1)]
    W, H, L, B = 1000, 140, 36, 20
    n = max(len(days), 1)
    mx = max([sum(per.get(d, {}).values()) for d in days] + [1])
    top = -(-mx // 10) * 10
    bw = (W - L) / n
    sy = lambda v: (H - B) * v / top * (H - B - 6) / (H - B)
    marks = []
    for i, d in enumerate(days):
        y = H - B
        x = L + i * bw + bw / 2 - 4
        tot = sum(per.get(d, {}).values())
        for k, lab_ in OUTCOMES:
            v = per.get(d, {}).get(k, 0)
            if v:
                h = sy(v)
                marks.append(f'<rect x="{x:.1f}" y="{y - h:.1f}" width="8" height="{max(h - 1, 1):.1f}" fill="{OC[k]}" data-tip="{d}: {v} {lab_.lower()} (of {tot} sent)"/>')
                y -= h
    ticks = "".join(f'<line x1="{L}" x2="{W}" y1="{H - B - sy(t):.1f}" y2="{H - B - sy(t):.1f}" stroke="var(--gray-300)"/>'
                    f'<text x="{L - 8}" y="{H - B - sy(t) + 4:.1f}" text-anchor="end">{t}</text>' for t in (0, top // 2, top))
    xl = "".join(f'<text x="{L + i * bw + bw / 2:.1f}" y="{H - 4}" text-anchor="{a}">{_dt.date.fromisoformat(days[i]).strftime("%d %b")}</text>'
                 for i, a in ((0, "start"), (n // 2, "middle"), (n - 1, "end"))) if days else ""
    day_panel = (f'<section class="panel"><div class="ph"><h2>Applications per day</h2><span class="sub">every calendar day, coloured by what happened next</span>'
                 f'<div class="tools">{legend}</div></div>'
                 f'<div class="chart"><svg class="area" viewBox="0 0 {W} {H}" preserveAspectRatio="none" width="100%" height="{H}"><g class="ax">{ticks}{xl}</g>{"".join(marks)}</svg></div></section>')

    lab = dict(OUTCOMES)
    log_rows = []
    for k, r in enumerate(sorted(s["rows"], key=lambda r: (["progressed", "declined", "ghosted", "awaiting"].index(r["outcome"]),
                                                            str(r.get("applied_at") or "")))):
        last = r["events"][-1] if r["events"] else {}
        ev = f"{last.get('kind', '')} · {last.get('source') or ''}" if last else "—"
        ref = (last.get("ref") or "") if last else ""
        if ref:
            ev += f"  #{ref[:10]}"
        pay = f"£{r['pay_min']:,}" if r.get("pay_min") else "—"
        log_rows.append(f'<tr><td><span class="quiet"><span class="dot" style="background:{OC[r["outcome"]]}"></span>{lab[r["outcome"]]}</span></td>'
                        f'<td class="trunc"><span style="font-weight:500">{html.escape(r["title"] or "")}</span> <span class="dimmer">{html.escape(r["company"] or "")}</span></td>'
                        f'<td class="dim trunc">{html.escape(r.get("role_family") or "")}</td><td class="dim">{html.escape(r.get("workstyle") or "")}</td>'
                        f'<td class="r mono dim">{pay}</td><td class="mono dimmer">{str(r.get("applied_at") or "")[:10]}</td>'
                        f'<td class="dimmer trunc" title="{html.escape(ev)}">{html.escape(ev)}</td></tr>')
    log = (f'<section class="panel"><div class="ph"><h2>Evidence log</h2><span class="sub">{len(log_rows)} applications · latest event each · #id = Gmail message to re-read</span></div>'
           f'<table class="t fixed dense"><colgroup><col style="width:150px"><col><col style="width:150px"><col style="width:80px"><col style="width:88px"><col style="width:104px"><col style="width:220px"></colgroup>'
           f'<thead><tr><th>Outcome</th><th>Role · company</th><th>Type</th><th>Work</th><th class="r">Pay from</th><th>Applied</th><th>Latest evidence</th></tr></thead>'
           f'<tbody>{"".join(log_rows)}</tbody></table></section>')

    grid = lambda a, b: f'<div class="g2">{a}{b}</div>'
    body = (f'<style>{SHELL_CSS}</style><div class="stats-view"><div class="head"><div><h1>Stats</h1><p class="lede">See which roles, salary bands and working patterns lead to replies.</p></div>'
            f'</div>'
            + strip + day_panel + ins_panel + grid(goal_panel, panels[5]) + grid(panels[0], panels[1]) + grid(panels[2], panels[3]) + panels[4] + log + '</div>')
    script = """(()=>{const t=document.createElement('div');t.id='tip';document.body.appendChild(t);
document.querySelectorAll('[data-tip]').forEach(el=>{el.addEventListener('mousemove',ev=>{t.textContent=el.dataset.tip;t.style.opacity=1;
t.style.left=Math.min(ev.clientX+12,innerWidth-t.offsetWidth-8)+'px';t.style.top=(ev.clientY+14)+'px'});el.addEventListener('mouseleave',()=>t.style.opacity=0)})})();"""
    return body, script
