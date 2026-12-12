"""Shared app shell for JobHunt pages: Geist dark tokens, sidebar, top bar, primitives.

Every page = ui.shell(active, title, body, ...). Tokens follow design/design-system.md.
Desktop-first; layout is CSS grid so a phone layout can collapse the sidebar later.
"""
import datetime as dt
import html

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
         '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600&family=Geist+Mono:wght@400;500&display=swap" rel="stylesheet">')

CSS = r"""
:root{color-scheme:dark;
 --bg-100:hsl(0,0%,4%);--bg-200:#000;--gray-100:hsl(0,0%,10%);--gray-200:hsl(0,0%,12%);--gray-300:hsl(0,0%,16%);
 --gray-400:hsl(0,0%,18%);--gray-500:hsl(0,0%,27%);--gray-700:hsl(0,0%,56%);--gray-900:hsl(0,0%,63%);--gray-1000:hsl(0,0%,93%);
 --blue-700:hsl(212,100%,48%);--blue-900:hsl(210,100%,66%);--amber-700:hsl(39,100%,57%);--red-700:hsl(358,75%,59%);
 --green-700:hsl(131,41%,46%);--orange:#e76624;
 --sans:"Geist",system-ui,-apple-system,"Segoe UI",sans-serif;--mono:"Geist Mono",ui-monospace,"Cascadia Mono",Consolas,monospace}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg-100);color:var(--gray-1000);font:400 13px/1.5 var(--sans);-webkit-font-smoothing:antialiased}
a{color:inherit;text-decoration:none}
.mono{font-family:var(--mono);font-size:12px;font-weight:400}
.num{font-variant-numeric:tabular-nums}
.dim{color:var(--gray-900)}.dimmer{color:var(--gray-700)}
/* shell */
.app{display:grid;grid-template-columns:240px minmax(0,1fr);min-height:100vh}
.side{background:var(--bg-200);border-right:1px solid var(--gray-300);display:flex;flex-direction:column;position:sticky;top:0;height:100vh}
.brand{height:56px;display:flex;align-items:center;gap:10px;padding:0 16px;border-bottom:1px solid var(--gray-300);font-weight:600;font-size:14px}
.brand svg{flex:none}
.nav{padding:12px 8px;display:flex;flex-direction:column;gap:2px}
.nav .sec{font-size:12px;color:var(--gray-700);padding:12px 8px 4px}
.nav a{height:32px;display:flex;align-items:center;gap:10px;padding:0 8px;border-radius:6px;color:var(--gray-900);font-size:14px;transition:background .15s,color .15s}
.nav a:hover{background:var(--gray-100);color:var(--gray-1000)}
.nav a.on{background:var(--gray-100);color:var(--gray-1000);font-weight:500}
.nav a .count{margin-left:auto;font-family:var(--mono);font-size:12px;color:var(--gray-700)}
.nav svg{width:16px;height:16px;flex:none;stroke:currentColor;fill:none;stroke-width:1.5}
.sidefoot{margin-top:auto;border-top:1px solid var(--gray-300);padding:12px 16px;display:flex;flex-direction:column;gap:6px;font-size:12px}
.sidefoot .row{display:flex;justify-content:space-between;gap:8px;color:var(--gray-900)}
.sidefoot .row b{font-weight:400;font-family:var(--mono);color:var(--gray-1000)}
.main{min-width:0;display:flex;flex-direction:column}
.top{height:56px;display:flex;align-items:center;gap:12px;padding:0 32px;border-bottom:1px solid var(--gray-300);position:sticky;top:0;background:var(--bg-100);z-index:5}
.crumbs{display:flex;align-items:center;gap:8px;font-size:14px;color:var(--gray-900)}
.crumbs b{color:var(--gray-1000);font-weight:500}
.crumbs .sl{color:var(--gray-500)}
.top .right{margin-left:auto;display:flex;align-items:center;gap:12px}
.content{padding:32px;max-width:1400px;width:100%}
.head{display:flex;align-items:flex-end;justify-content:space-between;gap:24px;margin:0 0 24px}
h1{font-size:32px;line-height:1.15;font-weight:600;letter-spacing:-0.04em;margin:0}
.lede{color:var(--gray-900);font-size:13px;margin:6px 0 0}
/* primitives */
.trustbn{display:flex;align-items:center;gap:12px;padding:12px 16px;margin:0 0 16px;border:1px solid var(--amber-700);border-radius:8px;background:color-mix(in srgb,var(--amber-700) 10%,transparent);font-size:13px}
.trustbn .tx{flex:1;min-width:0}.trustbn b{font-weight:600}
.trustbn .steps{margin:6px 0 0;padding-left:20px}.trustbn .steps li{margin:2px 0}.trustbn code{font-family:var(--mono,monospace);padding:0 4px;border-radius:4px;background:color-mix(in srgb,currentColor 12%,transparent)}
.trustbn.wait{border-color:var(--blue-700,#2563eb);background:color-mix(in srgb,var(--blue-700,#2563eb) 10%,transparent)}
.trustbn.ok{border-color:var(--green-700,#15803d);background:color-mix(in srgb,var(--green-700,#15803d) 14%,transparent)}
.trustbn .big{font-size:15px}.trustbn .pulse{display:inline-block;width:8px;height:8px;border-radius:50%;background:currentColor;margin-right:8px;animation:jhp 1.2s ease-in-out infinite}
@keyframes jhp{0%,100%{opacity:.25}50%{opacity:1}}
@media (max-width:640px){.trustbn{flex-wrap:wrap}}
.btn{height:32px;display:inline-flex;align-items:center;gap:8px;padding:0 12px;border-radius:6px;border:1px solid var(--gray-300);background:transparent;color:var(--gray-1000);font:500 13px var(--sans);cursor:pointer;transition:background .15s,border-color .15s;white-space:nowrap}
.btn:hover{background:var(--gray-100);border-color:var(--gray-400)}
.btn.primary{background:var(--gray-1000);color:#000;border-color:var(--gray-1000)}
.btn.primary:hover{background:hsl(0,0%,80%)}
.btn.sm{height:28px;padding:0 10px;font-size:12px}
.btn[disabled]{color:var(--gray-500);cursor:default;background:transparent}
.btn:focus-visible{outline:2px solid var(--blue-700);outline-offset:2px}
.btn svg{width:14px;height:14px;stroke:currentColor;fill:none;stroke-width:1.75}
.chip{display:inline-flex;align-items:center;gap:6px;height:22px;padding:0 8px;border-radius:6px;font-size:12px;font-weight:500;white-space:nowrap}
.chip i{width:6px;height:6px;border-radius:50%;background:currentColor;flex:none}
.c-green{color:var(--green-700);background:hsla(131,41%,46%,.10)}
.c-amber{color:var(--amber-700);background:hsla(39,100%,57%,.09)}
.c-red{color:var(--red-700);background:hsla(358,75%,59%,.10)}
.c-blue{color:var(--blue-900);background:hsla(212,100%,48%,.16)}
.c-gray{color:var(--gray-900);background:var(--gray-200)}
.tag{display:inline-flex;align-items:center;height:20px;padding:0 6px;border-radius:4px;border:1px solid var(--gray-300);font:400 11px var(--mono);color:var(--gray-900)}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block;flex:none}
.pulse{animation:pulse 1.6s ease-in-out infinite}@keyframes pulse{50%{opacity:.35}}
.panel{border:1px solid var(--gray-300);border-radius:8px;background:var(--bg-100);margin:0 0 16px;min-width:0}
.ph{height:48px;display:flex;align-items:center;gap:12px;padding:0 16px;border-bottom:1px solid var(--gray-300)}
.ph h2{font-size:14px;font-weight:500;margin:0}
.ph .sub{color:var(--gray-700);font-size:13px}
.ph .tools{margin-left:auto;display:flex;align-items:center;gap:8px}
.seg-group{display:inline-flex;border:1px solid var(--gray-300);border-radius:6px;overflow:hidden}
.seg-group>span{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 10px;font-size:12px;color:var(--gray-900);border-left:1px solid var(--gray-300)}
.seg-group>span:first-child{border-left:0}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border:1px solid var(--gray-300);border-radius:8px;margin:0 0 16px}
.kpi{padding:16px;border-left:1px solid var(--gray-300);min-width:0}
.kpi:first-child{border-left:0}
.kpi .l{color:var(--gray-900);font-size:13px;display:flex;align-items:center;gap:8px}
.kpi{height:102px}
.kpi .l{line-height:20px}
.kpi .v{font-size:20px;line-height:28px;font-weight:500;letter-spacing:-0.02em;margin-top:4px;font-variant-numeric:tabular-nums;white-space:nowrap}
.kpi .s{color:var(--gray-700);font-size:12px;line-height:16px;margin-top:4px;font-family:var(--mono);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
table.t{width:100%;border-collapse:collapse}
table.t th{height:32px;text-align:left;font-weight:400;color:var(--gray-900);font-size:13px;padding:0 16px;border-bottom:1px solid var(--gray-300);white-space:nowrap}
table.t td{height:28px;padding:0 16px;white-space:nowrap;border-bottom:1px solid var(--gray-300);vertical-align:middle}
table.t tr:last-child td{border-bottom:0}
table.t tbody tr{transition:background .15s}
table.t tbody tr:hover{background:hsla(0,0%,100%,.025)}
table.t .r{text-align:right}
table.t.dense td{height:28px;font-size:13px}
table.t.two td{height:52px}
table.t.dense .chip{height:20px}
table.t.fixed{table-layout:fixed}
.trunc{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sub2{color:var(--gray-700);font-size:12px;margin-top:1px}
.btn.icon{width:28px;padding:0;justify-content:center}
.acts{display:inline-flex;gap:4px;justify-content:flex-end}
tr.faded td{opacity:.45}
.chart{padding:16px 16px 4px}
.area .ax text{font:400 12px var(--mono);fill:var(--gray-700)}
.pfoot{display:flex;align-items:center;gap:16px;padding:0 16px;height:40px;border-top:1px solid var(--gray-300);color:var(--gray-700);font-size:12px}
.pfoot .sw{display:inline-block;width:4px;height:10px;border-radius:1px;margin-right:6px;vertical-align:-1px}
#tip{position:fixed;pointer-events:none;background:var(--gray-1000);color:#000;font-size:12px;padding:4px 8px;border-radius:6px;opacity:0;transition:opacity .1s;z-index:30;white-space:nowrap}
.nav a .count.warn{color:var(--amber-700)}
.btn.ghost{border-color:transparent;color:var(--gray-700)}
table.t tbody tr:hover .btn.ghost:not([disabled]){border-color:var(--gray-300);color:var(--gray-1000)}
.btn.ghost:hover{background:var(--gray-100)}
.quiet{display:inline-flex;align-items:center;gap:8px;color:var(--gray-900);font-size:12px}
.hot{color:var(--gray-1000)}
table.t.dense td{border-bottom:0}
table.t tr.why td{height:auto;padding:0 16px 12px 16px;white-space:normal;font-size:12px;color:var(--gray-900)}
table.t tr.why td .dot{width:6px;height:6px;margin-right:8px;vertical-align:1px}
table.t tr.why .wt{color:var(--gray-1000)}
table.t tr.why .fix{margin-left:12px;color:var(--gray-700)}
table.t tr.why .fix::before{content:"→ ";}
table.t.auto tr:has(+ tr.why) td{border-bottom:0}
.pfoot .keys{margin-left:auto;display:flex;gap:16px}
.pfoot .keys span{display:inline-flex;align-items:center;gap:6px}
.pfoot svg{width:12px;height:12px;stroke:currentColor;fill:none;stroke-width:1.75}
.btn.xs{height:24px;font-size:12px;padding:0 8px}.btn.xs.icon{width:24px;padding:0}
.btn.xs svg{width:12px;height:12px}
.sel{appearance:none;-webkit-appearance:none;height:24px;width:62px;font-family:var(--mono) !important;background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='8' height='5'%3E%3Cpath d='M.5.5l3.5 3.5 3.5-3.5' fill='none' stroke='%238f8f8f' stroke-width='1.2'/%3E%3C/svg%3E");background-position:right 4px center;background-size:8px 5px;background-repeat:no-repeat;padding-right:14px !important;background-color:transparent;border:1px solid transparent;border-radius:6px;color:var(--gray-900);font:400 12px var(--mono);padding:0 4px;cursor:pointer}
table.t tbody tr:hover .sel,.sel:focus{border-color:var(--gray-300);color:var(--gray-1000);outline:none}
.sel option{background:#111;color:var(--gray-1000)}
.strip{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border:1px solid var(--gray-300);border-radius:8px;margin:0 0 16px}
.st{height:46px;display:grid;grid-template-columns:auto 1fr;grid-template-rows:auto auto;column-gap:10px;align-content:center;padding:0 16px;border-left:1px solid var(--gray-300);min-width:0;white-space:nowrap}
.st:first-child{border-left:0}
.st .l{color:var(--gray-900);grid-column:1/3;font-size:12px;line-height:16px}.st .v{font:400 14px var(--mono);color:var(--gray-1000);line-height:20px}.st .s{color:var(--gray-700);font-size:12px;overflow:hidden;text-overflow:ellipsis}
.alert{display:flex;align-items:center;gap:16px;padding:0 16px;border-top:1px solid var(--gray-300)}
.ph+.alert{border-top:0}
.alert .at{display:flex;align-items:center;gap:10px;line-height:22px}
.alert .al{flex:1;min-width:0;font-size:13px;line-height:20px;padding:12px 0}
.alert .aw{color:var(--gray-900);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:4px}
.alert .al b{font-weight:500}
.alert .fixl{color:var(--gray-700);font-size:12px;line-height:16px}.alert .fixl::before{content:"→ "}
.alert .aa{flex:none}
.cl svg{width:11px;height:11px;stroke:currentColor;fill:none;stroke-width:1.75;vertical-align:-1px;margin-right:6px}
.alert{height:44px;gap:12px}
.alert .an{font-weight:500;flex:none}
.alert .aw{flex:1;min-width:0;color:var(--gray-900);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sp{display:inline-flex;align-items:center;gap:8px}
.spk{display:block}
.keyrow{display:flex;gap:16px;align-items:center;height:40px;padding:0 16px;border-top:1px solid var(--gray-300);font-size:12px}
.keyrow a{color:var(--gray-1000)}.keyrow a:hover{text-decoration:underline}
.seg-group.key svg{width:12px;height:12px;stroke:currentColor;fill:none;stroke-width:1.75}
.seg-group.key .sw{display:inline-block;width:3px;height:10px;border-radius:1px}
.search{box-sizing:border-box;height:32px;width:200px;background:transparent;border:1px solid var(--gray-300);border-radius:6px;color:var(--gray-1000);font:400 13px var(--sans);padding:0 10px}
.search:focus{outline:2px solid var(--blue-700);outline-offset:-1px;border-color:transparent}
.search::placeholder{color:var(--gray-700)}
.seg-group.fg{overflow:hidden}
.fbtn{height:30px;padding:0 10px;background:transparent;border:0;border-left:1px solid var(--gray-300);color:var(--gray-900);font:400 12px var(--sans);cursor:pointer}
.fbtn:first-child{border-left:0}.fbtn:hover{color:var(--gray-1000);background:var(--gray-100)}
.fbtn.on{color:var(--gray-1000);background:var(--gray-200)}
a.tt{font-weight:500;color:var(--gray-1000)}a.tt:hover{text-decoration:underline;text-underline-offset:3px}
.lnk{color:var(--gray-700);font-size:11px;margin-left:6px}.lnk:hover{color:var(--gray-1000)}
table.jobs td.role{white-space:nowrap}
table.jobs .acts{align-items:center}
table.jobs .btn.xs{gap:6px}
.g2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}
.sbar{display:flex;gap:2px;height:8px;align-items:stretch;width:120px}
.sbar span{min-width:2px}
.irow{display:flex;gap:12px;align-items:center;height:36px;padding:0 16px;border-top:1px solid var(--gray-300);color:var(--gray-900);min-width:0}
.irow.goal{color:var(--gray-1000)}
.irow>span:last-child{min-width:0}
.ph+.irow{border-top:0}
.irow .ib{font:400 12px var(--mono);color:var(--gray-700);flex:none}
.head .tools{display:flex}
.btn.ghost.done{color:var(--gray-1000)}
.btn.ghost.busy{color:var(--blue-900);cursor:default}
a.tt.quietlink,span.tt.quietlink{font-weight:400;color:var(--gray-900)}
table.jobs tbody tr:hover .btn.ghost{color:var(--gray-1000);border-color:var(--gray-300)}
.tg{font:400 11px var(--mono);color:var(--gray-700);margin-right:10px}
table.jobs tbody tr td{opacity:var(--fade,1)}table.jobs tbody tr:hover td{opacity:1}
.whyt{color:var(--gray-700)}
.pfoot{margin-top:-1px}
.empty{padding:32px 16px;color:var(--gray-700);text-align:center}
#toast{position:fixed;right:24px;bottom:24px;background:var(--gray-1000);color:#000;font-size:13px;font-weight:500;padding:10px 14px;border-radius:8px;opacity:0;transform:translateY(6px);transition:opacity .15s,transform .15s;pointer-events:none;z-index:20}
#toast.on{opacity:1;transform:none}
"""

ICONS = {
    "jobs": '<svg viewBox="0 0 16 16"><rect x="2" y="4.5" width="12" height="9" rx="1.5"/><path d="M5.5 4.5V3a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v1.5M2 8.5h12"/></svg>',
    "stats": '<svg viewBox="0 0 16 16"><path d="M2.5 13.5h11M4.5 11V7M8 11V3.5M11.5 11V8.5"/></svg>',
    "auto": '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="2.25"/><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4"/></svg>',
    "apps": '<svg viewBox="0 0 16 16"><path d="M3 2.5h7l3 3v8H3z"/><path d="M10 2.5v3h3M5.5 8.5h5M5.5 11h3"/></svg>',
    "play": '<svg viewBox="0 0 16 16"><path d="M5 3.5v9l7-4.5z"/></svg>',
    "refresh": '<svg viewBox="0 0 16 16"><path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9M13.5 2.5v3h-3"/></svg>',
    "profile": '<svg viewBox="0 0 16 16"><circle cx="8" cy="5.5" r="2.75"/><path d="M2.75 13.75c.6-2.6 2.7-4 5.25-4s4.65 1.4 5.25 4"/></svg>',
}
MARK = ('<svg width="20" height="20" viewBox="0 0 20 20"><rect x=".5" y=".5" width="19" height="19" rx="5" fill="#000" '
        'stroke="hsl(0,0%,27%)"/><path d="M6 13.5l3-3 2 2 3.5-5" fill="none" stroke="hsl(0,0%,93%)" stroke-width="1.6" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>')

NAV = [("jobs", "/", "Jobs", "jobs"), ("stats", "/stats", "Stats", "stats"), ("automations", "/automations", "Automations", "auto"),
       ("profile", "/profile", "Profile", "profile")]

e = lambda s: html.escape(str(s if s is not None else ""))


def ago(iso, ref=None):
    if not iso:
        return "never"
    t = dt.datetime.fromisoformat(iso[:19])
    s = ((ref or dt.datetime.now()) - t).total_seconds()
    if s < 0:
        s = -s
        return "in " + (f"{int(s // 60)}m" if s < 3600 else f"{int(s // 3600)}h {int(s % 3600 // 60)}m" if s < 86400 else f"{int(s // 86400)}d")
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)}m ago"
    if s < 86400:
        return f"{int(s // 3600)}h ago"
    return f"{int(s // 86400)}d ago"


def when(iso):
    """'Today 09:07' / 'Yesterday 08:24' / 'Tue 8 Dec 14:01'."""
    if not iso:
        return "—"
    t = dt.datetime.fromisoformat(iso[:19]); d = (dt.date.today() - t.date()).days
    day = {0: "Today", 1: "Yesterday", -1: "Tomorrow"}.get(d) or f"{t:%a} {t.day} {t:%b}"
    return f"{day} {t:%H:%M}"


def shell(active, title, body, crumbs=None, top_right="", status=None, counts=None, extra_head="", script="", banner="",
          chat=None):
    """`chat` = None (no panel) or {"token", "read_only", "ai_name", ...page context} for the Ask AI side panel."""
    status = status or {}
    chat_html = chat_css = chat_js = ""
    if chat is not None:
        from . import chat_panel
        chat_html, chat_css, chat_js = chat_panel.render(active or "", chat)
        extra_head = (f'<meta name="jh-token" content="{e(chat.get("token", ""))}">' + chat_panel.PREPAINT + extra_head)
        top_right = ('<button class="btn" data-askai aria-controls="jhchat-panel" aria-expanded="false" '
                     'title="Ask your AI (Ctrl+/)">Ask AI <span class="kbd">Ctrl /</span></button>') + top_right
        chat_js = chat_panel.CLIENTLOG + chat_js
    chat_tag = f"<script>{chat_js}</script>" if chat_js else ""
    counts = counts or {}
    nav = "".join(
        f'<a href="{href}" class="{"on" if key == active else ""}">{ICONS[ic]}{label}'
        f'{(f"<span class=\"count\" title=\"{counts[key]} need attention\"><span class=\"dot\" style=\"width:6px;height:6px;background:var(--amber-700);margin-right:6px;vertical-align:1px\"></span>{counts[key]}</span>" if key == "automations" else f"<span class=count>{counts[key]}</span>") if counts.get(key) is not None else ""}</a>'
        for key, href, label, ic in NAV)
    crumbs = crumbs or [title]
    cr = '<span class="sl">/</span>'.join(
        [f'<span>JobHunt</span>'] + [f'<b>{e(c)}</b>' if i == len(crumbs) - 1 else f'<span>{e(c)}</span>' for i, c in enumerate(crumbs)])
    sd = status.get("dot", "var(--green-700)")
    foot = (f'<div class="row"><span style="display:flex;align-items:center;gap:8px"><span class="dot" style="background:{sd}"></span>'
            f'{e(status.get("label", "All systems normal"))}</span></div>'
            + "".join(f'<div class="row"><span>{e(k)}</span><b>{e(v)}</b></div>' for k, v in status.get("rows", [])))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} · JobHunt</title>
{FONTS}<style>{CSS}{chat_css}</style>{extra_head}</head><body>
<div class="app">
<aside class="side"><div class="brand">{MARK}<span>JobHunt</span></div>
<nav class="nav"><div class="sec">Workspace</div>{nav}</nav>
<div class="sidefoot">{foot}</div></aside>
<div class="main"><header class="top"><div class="crumbs">{cr}</div><div class="right">{top_right}</div></header>
<main class="content">{banner}{body}</main></div>{chat_html}</div>
<div id="toast"></div>
<script>
function toast(m){{const t=document.getElementById('toast');t.textContent=m;t.classList.add('on');clearTimeout(t._h);t._h=setTimeout(()=>t.classList.remove('on'),2600)}}
document.querySelectorAll('[data-run]').forEach(b=>b.addEventListener('click',async()=>{{
 b.disabled=true;const r=await fetch('/action',{{method:'POST',headers:{{'Content-Type':'application/json'}},
 body:JSON.stringify({{action:'run',automation:b.dataset.run}})}}).then(r=>r.json()).catch(()=>({{ok:false}}));
 if(!r.ok){{toast('Could not start run');b.disabled=false;return}}
 toast(r.state==='queued'?'Handed to your AI - it runs now (one task at a time)':'Running now…');setTimeout(()=>location.reload(),r.state==='queued'?900:4000)}}));
document.querySelectorAll('[data-openai]').forEach(b=>b.addEventListener('click',async()=>{{
 b.disabled=true;const r=await fetch('/action',{{method:'POST',headers:{{'Content-Type':'application/json'}},
 body:JSON.stringify({{action:'open_ai_session'}})}}).then(r=>r.json()).catch(()=>({{ok:false,error:'no response'}}));
 toast(r.ok?(r.message||'Opened'):(r.error||'Could not open a terminal'));b.disabled=false;
 if(r.ok&&r.needs_trust)jhWatchTrust()}}));
function jhBanner(){{let bn=document.getElementById('trustbanner');if(!bn){{bn=document.createElement('div');bn.id='trustbanner';
 bn.className='trustbn';bn.setAttribute('role','status');const m=document.querySelector('main.content');if(m)m.prepend(bn)}}return bn}}
function jhWatchTrust(){{const bn=jhBanner();bn.className='trustbn wait';bn.dataset.sig='';
 bn.innerHTML='<div class="tx"><span class="pulse"></span><b>Waiting for you in the Claude window&hellip;</b>'+
 '<ol class="steps"><li>&#10003; Claude window opened.</li><li>Answer <b>Yes</b> when it asks to trust this folder.</li>'+
 '<li>Then <b>close that window</b> &mdash; type <code>/exit</code> and press Enter, or click its X.</li></ol></div>';
 let n=0;const t=setInterval(async()=>{{n++;if(n>300){{clearInterval(t);return}}
  const s=await fetch('/trust',{{cache:'no-store'}}).then(r=>r.json()).catch(()=>({{}}));
  if(s.trusted===true){{clearInterval(t);
   bn.className='trustbn ok';bn.innerHTML='<div class="tx"><b class="big">&#10003; Thanks &mdash; Claude can now work in your JobHunt folder.</b>'+
   '<div style="margin-top:6px"><b>Please close the Claude window now</b> (type <code>/exit</code>, or click its X). '+
   'You won&rsquo;t need to do this again. Your queued Apply and sweeps are starting &mdash; watch them on the Automations page.</div></div>'+
   '<button class="btn xs icon ghost" title="Done">&times;</button>';
   bn.querySelector('button').addEventListener('click',()=>bn.remove());
   fetch('/action',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{action:'kick'}})}}).catch(()=>{{}});
   toast('Claude is set up - thanks!')}}}},2000)}}
(function(){{const bn=document.getElementById('trustbanner');if(!bn)return;let k='jh-trust-dismissed';
 try{{if(sessionStorage.getItem(k)===bn.dataset.sig){{bn.remove();return}}}}catch(e){{}}
 const x=bn.querySelector('[data-dismiss]');if(x)x.addEventListener('click',()=>{{try{{sessionStorage.setItem(k,bn.dataset.sig)}}catch(e){{}}bn.remove()}});}})();
{script}
</script>{chat_tag}</body></html>"""
