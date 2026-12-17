"""Shared responsive Legwork navigation, page actions and UI primitives."""
import datetime as dt
import hashlib
import html
import re
from urllib.parse import urlsplit

from . import studio_theme

FONTS = ('<style>@font-face{font-family:Geist;src:url("/assets/fonts/Geist-Variable.woff2") format("woff2");'
         'font-style:normal;font-weight:100 900;font-display:swap}'
         '@font-face{font-family:"Geist Mono";src:url("/assets/fonts/GeistMono-Variable.woff2") format("woff2");'
         'font-style:normal;font-weight:100 900;font-display:swap}</style>')


def safe_href(value: str | None, allow_relative: bool = False) -> str:
    """An attribute-escaped http(s) URL for an ``href``, or "" when it is not safe to link.

    Every page that links a job / company / apply URL goes through this: ``javascript:``, ``data:``,
    ``vbscript:`` (any case, any surrounding whitespace or control characters) and scheme-less values give
    no link. ``allow_relative`` also admits same-origin paths such as ``/pdf/<id>`` (never ``//host``)."""
    raw = str(value or "").strip()
    if not raw or any(ord(ch) < 32 or ch == "\\" for ch in raw):
        return ""
    if allow_relative and raw.startswith("/") and not raw.startswith("//"):
        return e(raw)
    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc or not parsed.hostname:
            return ""
    except ValueError:
        return ""
    return e(raw)


CSS = r"""
:root{--sans:"Geist",system-ui,-apple-system,"Segoe UI",sans-serif;--mono:"Geist Mono",ui-monospace,"Cascadia Mono",Consolas,monospace}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg-100);color:var(--gray-1000);font:400 13px/1.5 var(--sans);-webkit-font-smoothing:antialiased}
a{color:inherit;text-decoration:none}
.mono{font-family:var(--mono);font-size:12px;font-weight:400}
.num{font-variant-numeric:tabular-nums}
.dim{color:var(--gray-900)}.dimmer{color:var(--gray-700)}
.app{display:grid;grid-template-columns:minmax(0,1fr);min-height:100vh}
.main{min-width:0;container:jhmain / inline-size}
.head{display:flex;align-items:flex-end;justify-content:space-between;gap:24px;margin:0 0 24px}
h1{font-size:32px;line-height:1.15;font-weight:600;letter-spacing:-0.04em;margin:0}
.lede{color:var(--gray-900);font-size:13px;margin:6px 0 0}
/* primitives */
.trustbn{display:flex;align-items:center;gap:12px;padding:8px 12px;margin:0 0 12px;border:1px solid var(--amber-700);border-radius:8px;background:color-mix(in srgb,var(--amber-700) 10%,transparent);font-size:13px}.trustbn{flex-wrap:wrap}.trustbn>summary{cursor:pointer;list-style:none;flex:1 1 100%;display:flex;align-items:center;gap:6px}.trustbn>summary [data-dismiss]{margin-left:auto}.trustbn>summary::-webkit-details-marker{display:none}.trustbn>summary span{color:var(--gray-700);margin-left:6px}.trustbn:not([open]) .tx,.trustbn:not([open]) .btn[data-openai]{display:none}
.trustbn .tx{flex:1;min-width:0}.trustbn b{font-weight:600}
.trustbn .steps{margin:6px 0 0;padding-left:20px}.trustbn .steps li{margin:2px 0}.trustbn code{font-family:var(--mono,monospace);padding:0 4px;border-radius:4px;background:color-mix(in srgb,currentColor 12%,transparent)}
.trustbn.wait{border-color:var(--blue-700,#2563eb);background:color-mix(in srgb,var(--blue-700,#2563eb) 10%,transparent)}
.trustbn.ok{border-color:var(--green-700,#15803d);background:color-mix(in srgb,var(--green-700,#15803d) 14%,transparent)}
.trustbn .big{font-size:15px}.trustbn .pulse{display:inline-block;width:8px;height:8px;border-radius:50%;background:currentColor;margin-right:8px;animation:jhp 1.2s ease-in-out infinite}
@keyframes jhp{0%,100%{opacity:.25}50%{opacity:1}}
@media (max-width:640px){.trustbn{flex-wrap:wrap}.trustbn .tx{flex-basis:100%}}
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
.tag{display:inline-flex;align-items:center;height:20px;padding:0 6px;border-radius:4px;border:1px solid var(--gray-300);font:400 12px var(--mono);color:var(--gray-900)}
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
table.t tbody tr:hover{background:color-mix(in srgb,var(--gray-1000) 4%,transparent)}
table.t .r{text-align:right}
table.t.dense td{height:28px;font-size:13px}
table.t.two td{height:52px}
table.t.dense .chip{height:20px}
table.t.fixed{table-layout:fixed}
.trunc{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sub2{color:var(--gray-700);font-size:12px;margin-top:1px}
.btn.icon{width:28px;padding:0;justify-content:center}
.acts{display:inline-flex;gap:4px;justify-content:flex-end}
tr.faded td{opacity:.6}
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
table.t tbody tr:hover .sel,.sel:focus{border-color:var(--ctl,var(--gray-300));color:var(--gray-1000)}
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
.lnk{color:var(--gray-700);font-size:12px;margin-left:6px}.lnk:hover{color:var(--gray-1000)}
table.jobs td.role{white-space:nowrap}
table.jobs td.factors-col{white-space:normal;font-size:11px;line-height:1.35;color:var(--gray-700)}
table.jobs .factors-col{white-space:normal}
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
.tg{font:400 12px var(--mono);color:var(--gray-700);margin-right:10px}
table.jobs tbody tr td{opacity:var(--fade,1)}table.jobs tbody tr:hover td{opacity:1}
.whyt{color:var(--gray-700)}
.tr-adj{margin-top:3px;font-size:12px;color:var(--green-700)}
.tr-adj.tr-low{color:var(--gray-600);opacity:.72}
.tr-learn,.tr-why{color:var(--gray-700)}
.pfoot{margin-top:-1px}
.empty{padding:32px 16px;color:var(--gray-700);text-align:center}
#toast{position:fixed;right:24px;bottom:24px;background:var(--gray-1000);color:#000;font-size:13px;font-weight:500;padding:10px 14px;border-radius:8px;opacity:0;transform:translateY(6px);transition:opacity .15s,transform .15s;pointer-events:none;z-index:20}
#toast.on{opacity:1;transform:none}
.hb-teaser{margin:0 0 18px;font-size:13px;color:var(--gray-900)}
.hb-teaser a{color:var(--gray-1000)}
"""

ICONS = {
    "jobs": '<svg viewBox="0 0 16 16"><rect x="2" y="4.5" width="12" height="9" rx="1.5"/><path d="M5.5 4.5V3a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v1.5M2 8.5h12"/></svg>',
    "stats": '<svg viewBox="0 0 16 16"><path d="M2.5 13.5h11M4.5 11V7M8 11V3.5M11.5 11V8.5"/></svg>',
    "auto": '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="2.25"/><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4"/></svg>',
    "apps": '<svg viewBox="0 0 16 16"><path d="M3 2.5h7l3 3v8H3z"/><path d="M10 2.5v3h3M5.5 8.5h5M5.5 11h3"/></svg>',
    "play": '<svg viewBox="0 0 16 16"><path d="M5 3.5v9l7-4.5z"/></svg>',
    "refresh": '<svg viewBox="0 0 16 16"><path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9M13.5 2.5v3h-3"/></svg>',
    "profile": '<svg viewBox="0 0 16 16"><circle cx="8" cy="5.5" r="2.75"/><path d="M2.75 13.75c.6-2.6 2.7-4 5.25-4s4.65 1.4 5.25 4"/></svg>',
    "commute": '<svg viewBox="0 0 16 16"><path d="M8 1.75 13.5 6.5H11v7H5v-7H2.5z"/><path d="M6.25 13.5v-3h3.5v3"/></svg>',
}
MARK = ('<svg aria-hidden="true" class="lw-mark" width="34" height="34" viewBox="0 0 32 32">'
        '<rect width="32" height="32" rx="8" fill="#155540"/>'
        '<g fill="#e8f3dc">'
        '<path d="M8.3 18.7C7.9 18.5 7.8 18.1 8.1 17.3C8.5 15.9 9.1 14.3 10.5 13.2C11.6 12.3 12.9 12.3 13.8 12.8C14.9 13.5 15.4 15 14.7 16.6C14.1 18 13 19 12.3 19.8C12.1 20.2 11.7 20.2 11.3 20C10.3 19.5 9.1 19.1 8.3 18.7ZM10.7 22.2C11.1 22.4 11.2 22.7 10.9 23.2C10.7 23.7 10.5 24.1 10.3 24.4C9.7 25.3 8.6 25.5 7.5 25C6.5 24.5 6 23.6 6.3 22.5C6.4 22.2 6.5 21.8 6.8 21.3C7 20.8 7.3 20.7 7.7 20.9C8.7 21.3 9.8 21.7 10.7 22.2ZM23 14.9C23.4 15 23.7 14.8 24.2 14.1C25 12.8 25.8 11.4 25.8 9.6C25.8 8.2 25 7.2 24 6.8C22.7 6.4 21.3 7.1 20.5 8.6C19.8 9.9 19.7 11.4 19.5 12.5C19.4 12.9 19.6 13.2 20 13.4C21.1 13.8 22.2 14.5 23 14.9ZM18.7 15.2C18.4 15.1 18.1 15.2 17.9 15.7C17.6 16.2 17.4 16.6 17.4 16.9C17.1 18 17.6 19 18.6 19.5C19.7 19.9 20.8 19.7 21.4 18.8C21.5 18.5 21.7 18.2 22 17.6C22.2 17.2 22.1 16.9 21.7 16.6C20.8 16.2 19.7 15.6 18.7 15.2Z"/></g></svg>')
FAVICON = '<link rel="icon" type="image/svg+xml" href="/favicon.svg">'

NAV = [("profile", "/profile", "Profile", "profile"), ("studio", "/cv-studio", "CV Studio", "apps"),
       ("prep", "/prep", "Interview prep", "jobs"), ("stories", "/stories", "Story bank", "jobs"), ("commute", "/commute", "Commute", "commute"), ("stats", "/stats", "Stats", "stats"),
       ("insights", "/insights", "Insights", "stats"),
       ("track-record", "/track-record", "Track record", "stats"),
       ("automations", "/automations", "Automations", "auto")]

_html_escape = html.escape


def e(s):
    if s is None:
        return ""
    return _html_escape(s) if type(s) is str else _html_escape(str(s))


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


_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_CSS_WS_RE = re.compile(r"\s+")
_CSS_BRACES_RE = re.compile(r"\s*([{};])\s*")
_CSS_COMMA_RE = re.compile(r",\s+")
_ASSET_CACHE: dict[str, tuple[str, bytes, str]] = {}


def compress_css(css: str) -> str:
    """Strip CSS comments and collapse redundant whitespace without altering selectors or calc()."""
    out = _CSS_COMMENT_RE.sub("", css)
    out = _CSS_WS_RE.sub(" ", out)
    out = _CSS_BRACES_RE.sub(r"\1", out)
    out = _CSS_COMMA_RE.sub(",", out)
    return out.replace(";}", "}").strip()


def _versioned_bytes(key: str, text: str) -> tuple[bytes, str]:
    hit = _ASSET_CACHE.get(key)
    if hit is not None and hit[0] == text:
        return hit[1], hit[2]
    data = text.encode("utf-8")
    ver = hashlib.sha256(data).hexdigest()[:8]
    _ASSET_CACHE[key] = (text, data, ver)
    return data, ver


def base_css_asset() -> tuple[bytes, str]:
    return _versioned_bytes("app.css", compress_css(CSS + "\n" + studio_theme.CSS))


def chat_assets() -> tuple[bytes, str, bytes, str]:
    from . import chat_panel
    css_b, css_v = _versioned_bytes("chat.css", compress_css(chat_panel.CSS))
    js_txt = chat_panel.CLIENTLOG + "\n" + chat_panel.JS.replace("__SEND__", chat_panel.SEND).replace("__STOP__", chat_panel.STOP)
    js_b, js_v = _versioned_bytes("chat.js", js_txt)
    return css_b, css_v, js_b, js_v


def studio_assets() -> tuple[bytes, str, bytes, str]:
    from . import paths
    css_b, css_v = _versioned_bytes("studio.css", compress_css(paths.read_resource_text("studio.css")))
    js_b, js_v = _versioned_bytes("studio.js", paths.read_resource_text("studio.js"))
    return css_b, css_v, js_b, js_v


def shell(active, title, body, crumbs=None, top_right="", status=None, counts=None, extra_head="", script="", banner="",
          chat=None, http_status=200):
    """`chat` = None (no panel) or {"token", "read_only", "ai_name", ...page context} for the Ask AI side panel."""
    status = status or {}
    from . import ui_actions
    action_js = ui_actions.JS
    _, app_css_v = base_css_asset()
    styles = f'<link rel="stylesheet" href="/assets/app.css?v={app_css_v}">'
    chat_html = chat_tag = ask = ""
    if chat is not None:
        from . import chat_panel
        chat_html, _, _ = chat_panel.render(active or "", chat)
        _, chat_css_v, _, chat_js_v = chat_assets()
        styles += f'<link rel="stylesheet" href="/assets/chat.css?v={chat_css_v}">'
        extra_head = (f'<meta name="jh-token" content="{e(chat.get("token", ""))}">' + chat_panel.PREPAINT + extra_head)
        ask = ('<button class="btn" data-askai aria-controls="jhchat-panel" aria-expanded="false" '
               'title="Ask your AI (Ctrl+/)">Ask AI <span class="kbd">Ctrl /</span></button>')
        chat_tag = f'<script src="/assets/chat.js?v={chat_js_v}" defer></script>'
    counts = counts or {}
    nav = ""
    for key, href, label, ic in NAV:
        badge = ""
        if counts.get(key) is not None:
            badge = f'<span class="count warn" title="{e(counts[key])} need attention">{e(counts[key])}</span>'
        current = key == ("stories" if title == "Story bank" else active)
        nav += f'<a href="{href}" class="{"on" if current else ""}">{ICONS[ic]}{label}{badge}</a>'
    roles = f'<span class="jh-total">{e(counts["jobs"])}</span>' if counts.get("jobs") is not None else ""
    ready_badge = (f'<span class="count warn" title="forms ready for you to submit">{e(counts["prepared"])}</span>'
                   if counts.get("prepared") else "")
    crumbs = crumbs or [title]
    page_title = f"{title} · Legwork" if title != "Legwork" else "Legwork"
    cr = '<span class="sl">/</span>'.join(
        [f'<span>Legwork</span>'] + [f'<b>{e(c)}</b>' if i == len(crumbs) - 1 else f'<span>{e(c)}</span>' for i, c in enumerate(crumbs)])
    sd = status.get("dot", "var(--green-700)")
    foot = (f'<div class="row"><span style="display:flex;align-items:center;gap:8px"><span class="dot" style="background:{sd}"></span>'
            f'{e(status.get("label", "All systems normal"))}</span></div>'
            + "".join(f'<div class="row"><span>{e(k)}</span><b>{e(v)}</b></div>' for k, v in status.get("rows", [])))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(page_title)}</title>{FAVICON}
{studio_theme.HEAD}{FONTS}{styles}{extra_head}</head><body data-http-status="{http_status}">
<div class="app"><div class="main"><header class="top"><div class="jh-bar">
<a class="jh-brand" href="/#today">{MARK}<span>Legwork</span></a>
<nav class="jh-tabs" aria-label="Workspace">
<a href="/#today">Today{ready_badge}</a><a href="/#discover">Discover{roles}</a><a href="/#pipeline">Pipeline</a>
<details id="jh-more"><summary>More <span class="dot" style="background:{e(sd)}" title="{e(status.get('label', 'All systems normal'))}"></span></summary>
<div class="jh-menu">{nav}<div class="right">{top_right}</div><div class="sidefoot">{foot}</div></div></details></nav>
<div class="jh-actions"><select id="jh-theme" aria-label="Colour theme" title="Colour theme">
<option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select>{ask}</div>
</div></header>
<main class="content">{f'<div class="crumbs">{cr}</div>' if len(crumbs) > 1 else ''}{banner}{body}</main></div>{chat_html}</div>
<div id="toast" role="status" aria-live="polite"></div>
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
function jhBanner(){{let bn=document.getElementById('trustbanner');if(!bn){{bn=document.createElement('details');bn.id='trustbanner';bn.open=true;
 bn.className='trustbn';bn.setAttribute('role','status');const m=document.querySelector('main.content');if(m)m.prepend(bn)}}return bn}}
function jhWatchTrust(){{const bn=jhBanner();bn.className='trustbn wait';bn.open=true;bn.dataset.sig='';
 bn.innerHTML='<summary><b>One-time step: let Claude work in your Legwork folder.</b></summary><div class="tx"><span class="pulse"></span><b>Waiting for you in the Claude window&hellip;</b>'+
 '<ol class="steps"><li>&#10003; Claude window opened.</li><li>Answer <b>Yes</b> when it asks to trust this folder.</li>'+
 '<li>Then <b>close that window</b> &mdash; type <code>/exit</code> and press Enter, or click its X.</li></ol></div>';
 let n=0;const t=setInterval(async()=>{{n++;if(n>300){{clearInterval(t);return}}
  const s=await fetch('/trust',{{cache:'no-store'}}).then(r=>r.json()).catch(()=>({{}}));
  if(s.trusted===true){{clearInterval(t);
   bn.className='trustbn ok';bn.innerHTML='<div class="tx"><b class="big">&#10003; Thanks &mdash; Claude can now work in your Legwork folder.</b>'+
   '<div style="margin-top:6px"><b>Please close the Claude window now</b> (type <code>/exit</code>, or click its X). '+
   'You won&rsquo;t need to do this again. Your queued Apply and sweeps are starting &mdash; watch them on the Automations page.</div></div>'+
   '<button class="btn xs icon ghost" title="Done">&times;</button>';
   bn.querySelector('button').addEventListener('click',()=>bn.remove());
   fetch('/action',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{action:'kick'}})}}).catch(()=>{{}});
   toast('Claude is set up - thanks!')}}}},2000)}}
(function(){{const bn=document.getElementById('trustbanner');if(!bn)return;let k='jh-trust-dismissed';
 try{{if(sessionStorage.getItem(k)===bn.dataset.sig){{bn.remove();return}}}}catch(e){{}}
 const x=bn.querySelector('[data-dismiss]');if(x)x.addEventListener('click',ev=>{{ev.preventDefault();try{{sessionStorage.setItem(k,bn.dataset.sig)}}catch(e){{}}bn.remove()}});}})();
{action_js}
{script}
</script>{chat_tag}</body></html>"""
