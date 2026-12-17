#!/usr/bin/env python3
"""Email-alert setup page (/alerts-setup): ready-to-open searches per site + the Gmail filters file.

Built like the other page modules (see automations_page.py): build(prefs) returns (body, script)
and app.py wraps it in ui.shell. Every site name, how-to, sender and user-derived title/location
goes through ui.e before it reaches the HTML.
"""
from __future__ import annotations

from . import alert_setup, ui
from .ui import e

INTRO = ("Alerts are free and within each site's terms. Sign in, open each link, click Create alert. "
         "Then import the filters file in Gmail (Settings > Filters and Blocked Addresses > Import filters).")

CSS = r"""
.al-intro{border:1px solid var(--gray-300);border-radius:8px;padding:14px 16px;margin:0 0 16px;color:var(--gray-900);display:flex;gap:16px;align-items:center;flex-wrap:wrap}
.al-intro p{margin:0;flex:1;min-width:260px;line-height:1.5}
.al-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}
@media(max-width:1100px){.al-grid{grid-template-columns:minmax(0,1fr)}}
.al-card{margin:0}
.al-card .ph h2{font:400 16px/1.25 Georgia,serif;letter-spacing:-.02em}
.al-card .ph .sub{font-size:12px}
.al-body{padding:12px 16px}
.al-how{margin:0 0 4px;color:var(--gray-900);line-height:1.5}
.al-meta{margin:0 0 10px;color:var(--gray-700);font-size:12px;line-height:1.5}
.al-link{display:flex;align-items:center;gap:10px;height:30px;border-top:1px solid var(--gray-300);min-width:0}
.al-link .tt{flex:none}
.al-link .u{color:var(--gray-700);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-left:auto}
.al-note{color:var(--gray-700);font-size:12px;margin:10px 0 0;line-height:1.5}
.al-note code{font-family:var(--mono);padding:0 4px;border-radius:4px;background:var(--gray-200)}
"""


def _link_row(link):
    tag = "Remote" if link["remote"] else "Local"
    cls = "chip c-blue" if link["remote"] else "chip c-gray"
    safe_url = ui.safe_href(link.get("url"))
    query = (f'<a class="tt" href="{safe_url}" target="_blank" rel="noopener">{e(link["query"])}</a>'
             if safe_url else f'<span class="tt">{e(link["query"])}</span>')
    return ('<div class="al-link"><span class="' + cls + '">' + e(tag) + '</span>'
            + query + '<span class="mono u" title="' + e(link["url"]) + '">' + e(link["url"]) + '</span></div>')


def _card(group):
    s = group["site"]
    n = len(group["links"])
    if s.get("max_alerts"):
        maxnote = "Up to " + str(s["max_alerts"]) + " alerts on this site."
    else:
        maxnote = "No alert limit we know of."
    if s.get("senders"):
        meta = maxnote + " Alert email from " + ", ".join(s["senders"]) + "."
        if s.get("subject_hint"):
            meta += ' Subject: "' + s["subject_hint"] + '".'
    else:
        meta = maxnote + " Alert sender address not confirmed - check your first alert email."
    rows = "".join(_link_row(l) for l in group["links"])
    plural = "s" if n != 1 else ""
    safe_site_url = ui.safe_href(s.get("url"))
    site_action = ('<a class="btn sm" href="' + safe_site_url + '" target="_blank" rel="noopener">'
                   'Open ' + e(s["name"]) + ' &#8599;</a>') if safe_site_url else ''
    return ('<section class="panel al-card">'
            '<div class="ph"><h2>' + e(s["name"]) + '</h2>'
            '<span class="sub">' + str(n) + ' link' + plural + '</span>'
            '<div class="tools">' + site_action + '</div></div>'
            '<div class="al-body"><p class="al-how">' + e(s["howto"]) + '</p>'
            '<p class="al-meta">' + e(meta) + '</p>' + rows + '</div></section>')


def build(prefs):
    """Return (body, script) for ui.shell."""
    groups = alert_setup.links_by_site(prefs)
    plus = str((prefs.get("alerts") or {}).get("plus_address") or "").strip()
    if plus:
        plus_note = ('The filters file files mail sent to <code class="mono">' + e(plus) + '</code> '
                     'under the label. Add more rules? Re-export and import again.')
    else:
        plus_note = ('Tip: put a <code class="mono">+jobalerts</code> alias (e.g. '
                     '<code class="mono">you+jobalerts@example.com</code>) in <code class="mono">'
                     'alerts.plus_address</code> in preferences.json and re-run <code class="mono">'
                     'legwork alerts filters</code> to file alert mail without touching replies.')
    intro = ('<div class="al-intro"><p>' + INTRO + '</p>'
             '<a class="btn primary" href="/alerts-setup/filters.xml" download>Download Gmail filters</a></div>')
    cards = "".join(_card(g) for g in groups)
    if not cards:
        cards = '<section class="panel"><div class="empty">No main-track titles in your preferences yet. ' \
                'Add some on the Profile page, then come back.</div></section>'
    body = ('<style>' + CSS + '</style><div class="al-view"><div class="head"><div><h1>Email alerts</h1>'
            '<p class="lede">Set up free daily alerts on the job boards, then file them in Gmail.</p></div></div>'
            + intro + '<div class="al-grid">' + cards + '</div>'
            '<p class="al-note">' + plus_note + '</p></div>')
    return body, ""
