#!/usr/bin/env python3
"""Insights tab (/insights): 'What's holding you back'.

Server-rendered from holdback.py: the top recurring gaps across the real advert reads, each with a
concrete next step. Everything is escaped; nothing here is invented.
"""
import html

from . import holdback

CSS = r"""
.hb .head{margin:0 0 8px}
.hb .basis{color:var(--gray-900);font-size:13px;margin:6px 0 22px}
.hb .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:16px}
.hb .card{border:1px solid var(--gray-300);border-radius:8px;background:var(--bg-100);padding:16px;min-width:0}
.hb .card .top{display:flex;align-items:baseline;gap:10px}
.hb .card .rank{font:400 12px var(--mono);color:var(--gray-700)}
.hb .card h2{font-size:17px;font-weight:600;letter-spacing:-0.02em;margin:0;overflow-wrap:anywhere}
.hb .card .meta{color:var(--gray-900);font-size:13px;margin:6px 0 10px}
.hb .card .meta b{color:var(--gray-1000);font-weight:500}
.hb .card .ex{margin:0 0 12px;padding:0;list-style:none;color:var(--gray-900);font-size:13px}
.hb .card .ex li{padding:2px 0 2px 14px;position:relative;overflow-wrap:anywhere}
.hb .card .ex li::before{content:"·";position:absolute;left:2px;color:var(--gray-700)}
.hb .card .next{border-top:1px solid var(--gray-300);padding-top:10px}
.hb .card .next .txt{font-size:13px;line-height:1.5;margin-top:8px;overflow-wrap:anywhere}
.hb .empty{border:1px solid var(--gray-300);border-radius:8px;background:var(--bg-100);padding:22px;max-width:640px}
.hb .empty h2{font-size:15px;margin:0 0 6px}
.hb .empty p{color:var(--gray-900);font-size:13px;margin:0}
"""

CHIP = {"CV wording": "c-blue", "Short course": "c-amber", "Search change": "c-green", "Accept": "c-gray"}


def _e(v) -> str:
    return html.escape(str(v if v is not None else ""))


def _chip(kind: str) -> str:
    return '<span class="chip ' + CHIP.get(kind, "c-gray") + '">' + _e(kind) + "</span>"


def _card(i: int, t: dict) -> str:
    track = t.get("track") or "main"
    meta = ("<b>" + str(t.get("count", 0)) + "</b> role" + ("" if t.get("count") == 1 else "s")
            + " · average likelihood <b>" + str(t.get("avg", 0)) + "%</b> · mostly <b>" + _e(track) + "</b>")
    ex = "".join('<li>' + _e(x) + "</li>" for x in (t.get("examples") or []))
    step = t.get("next_step") or {}
    next_html = (_chip(str(step.get("type") or "")) + '<div class="txt">' + _e(step.get("text")) + "</div>")
    return ('<section class="card"><div class="top"><span class="rank">' + ("%02d" % (i + 1)) + '</span>'
            '<h2>' + _e(t.get("label")) + '</h2></div>'
            '<p class="meta">' + meta + '</p>'
            + ('<ul class="ex">' + ex + "</ul>" if ex else "")
            + '<div class="next">' + next_html + "</div></section>")


def build(days=None, prefs=None, c=None) -> tuple:
    """(body, script) for ui.shell. Server-rendered; the script is empty."""
    res = holdback.insights(days=days or holdback.DEFAULT_DAYS, prefs=prefs, c=c)
    n, d = res.get("reads", 0), res.get("days", holdback.DEFAULT_DAYS)
    basis = "Based on " + str(n) + " advert read" + ("" if n == 1 else "s") + " in the last " + str(d) + " days."
    head = ('<div class="head"><div><h1>What&rsquo;s holding you back</h1>'
            '<p class="lede">The gaps that keep coming up when your adverts are read in full &mdash; '
            'facts from your stored reads, never invented.</p></div></div>')
    if res.get("empty"):
        left = max(0, holdback.MIN_READS - n)
        empty = ('<div class="empty"><h2>Not enough reads yet</h2><p>'
                 + _e(basis) + " Read " + str(left) + " more full advert" + ("" if left == 1 else "s")
                 + " and the themes appear. A read only counts when the advert was actually read, "
                   "not guessed from the title.</p></div>")
        return ('<style>' + CSS + '</style><div class="hb">' + head
                + '<p class="basis">' + _e(basis) + "</p>" + empty + "</div>"), ""
    top = res["themes"][:holdback.MAX_THEMES]
    if not top:
        empty = ('<div class="empty"><h2>No recurring gaps yet</h2><p>Your reads did not record a shared '
                 'gap so far. As more adverts are read in full, the reasons they mark you down appear '
                 'here.</p></div>')
        return ('<style>' + CSS + '</style><div class="hb">' + head
                + '<p class="basis">' + _e(basis) + "</p>" + empty + "</div>"), ""
    cards = "".join(_card(i, t) for i, t in enumerate(top))
    rank = "Ranked by how many roles hit the gap and how low they scored."
    return ('<style>' + CSS + '</style><div class="hb">' + head
            + '<p class="basis">' + _e(basis + " " + rank) + "</p>"
            + '<div class="cards">' + cards + "</div></div>"), ""
