#!/usr/bin/env python3
"""Commute page (/commute): what the commute check makes of every open role.

Shows the verdict counts, the roles with unreachable office days (and the parsed reason - "2
days/week in Birmingham"), the occasional-travel ones, and what the checkbox/preference means.
Advert text is escaped everywhere (ui.e / html.escape): nothing from an advert is ever rendered raw.
"""
from .ui import e
from . import commute

VERDICT_LABEL = {"remote": "Remote", "local": "Local", "reachable": "Reachable", "occasional": "Occasional",
                 "too_far": "Too far", "unknown": "Unclear"}
VERDICT_CHIP = {"remote": "c-green", "local": "c-green", "reachable": "c-blue", "occasional": "c-amber",
                "too_far": "c-red", "unknown": "c-gray"}
VERDICT_HELP = {
    "remote": "no regular office days to attend",
    "local": "office days (or the location, including its postcode area) are inside your commutable list",
    "reachable": "office days in a named place that is not on your list - maybe by train, check it yourself",
    "occasional": "remote/hybrid with rare travel (about one day a month at most)",
    "too_far": "at least one office day a week somewhere you cannot reach - no AI read is spent on these",
    "unknown": "the advert does not say clearly enough (we never guess)",
}


def _prefs_note(prefs) -> str:
    loc = (prefs or {}).get("location") or {}
    places = loc.get("commutable") or []
    town = loc.get("search_town") or ""
    bits = []
    if town:
        bits.append(f"search town <b>{e(town)}</b>")
    if places:
        bits.append("commutable: " + e(", ".join(str(p) for p in places[:14]))
                    + (" …" if len(places) > 14 else ""))
    areas = commute.commutable_postcodes(prefs)
    if areas:
        bits.append("postcode areas: " + e(", ".join(areas)))
    if loc.get("relocate"):
        bits.append("relocating, so distance is ignored")
    else:
        bits.append("not relocating")
    return " · ".join(bits)


def _table(rows, empty) -> str:
    if not rows:
        return f'<tbody><tr><td colspan="5" class="empty">{e(empty)}</td></tr></tbody>'
    body = []
    for r in rows:
        v = commute.verdict_key(r.get("verdict"))
        chip = f'<span class="chip {VERDICT_CHIP.get(v, "c-gray")}"><i></i>{e(VERDICT_LABEL.get(v, v))}</span>'
        url = str(r.get("url") or "")
        title = e(r.get("title") or "Role")
        link = (f'<a class="tt" href="{e(url)}" target="_blank" rel="noopener">{title}</a>'
                if url.startswith("http") else f'<span class="tt">{title}</span>')
        body.append(
            f'<tr><td>{chip}</td><td class="trunc">{link} <span class="dimmer">{e(r.get("company") or "")}</span></td>'
            f'<td class="trunc">{e(r.get("place") or "—")}</td>'
            f'<td class="r mono">{e(r.get("days_text") or "—")}</td>'
            f'<td class="trunc" title="{e(r.get("reason") or "")}">{e(r.get("reason") or "")}</td></tr>')
    return ('<tbody>' + "".join(body) + '</tbody>')


def build(conn=None, prefs=None) -> str:
    """The /commute page body (the shell/nav is added by app.py)."""
    from . import score
    prefs = prefs or score.load_prefs()
    rows = commute.classify_board(conn, prefs)
    n = commute.counts(rows, prefs)
    on = commute.enabled(prefs)
    too_far = [r for r in rows if r.get("verdict") == "too_far"]
    occasional = [r for r in rows if r.get("verdict") == "occasional"]

    def kpi(key, label, hint):
        return (f'<div class="st"><span class="l">{e(label)}</span><span class="v">{n.get(key, 0)}</span>'
                f'<span class="s" title="{e(hint)}">{e(hint)}</span></div>')

    strip = '<div class="strip">' + (
        kpi("too_far", "Too far", VERDICT_HELP["too_far"]) + kpi("local", "Local", VERDICT_HELP["local"])
        + kpi("remote", "Remote", VERDICT_HELP["remote"]) + kpi("occasional", "Occasional", VERDICT_HELP["occasional"])
    ) + '</div>'

    state = (f'The check is <b>on</b>. {_prefs_note(prefs)}.'
             if on else
             'The check is <b>off</b> (<code>location.commute_check: false</code>), so nothing is skipped '
             'and no role is capped for distance.')
    explain = (f'<section class="panel"><div class="ph"><h2>What this does</h2>'
               f'<span class="sub">preferences → location.commute_check (default true)</span></div>'
               f'<div class="keyrow"><span>{state}</span></div>'
               f'<div class="keyrow"><span class="dimmer">Before any AI read, adverts naming regular office days '
               f'in a place outside this list are skipped - the run note says how many. On the board they stay '
               f'visible but are capped at a score of 25 with the flag "office days too far", so a deliberate '
               f'search still finds them. Switch the check off in your profile to restore the old behaviour.</span></div>'
               f'</section>')

    def panel(title, sub, rs, empty):
        return (f'<section class="panel"><div class="ph"><h2>{e(title)}</h2><span class="sub">{e(sub)}</span></div>'
                f'<table class="t fixed"><colgroup><col style="width:104px"><col><col style="width:150px">'
                f'<col style="width:96px"><col style="width:38%"></colgroup>'
                f'<thead><tr><th>Verdict</th><th>Role · company</th><th>Office</th><th class="r">Days</th>'
                f'<th>Reason</th></tr></thead>{_table(rs, empty)}</table></section>')

    unclear = [r for r in rows if r.get("verdict") == "unknown"]
    body = (f'<div class="head"><div><h1>Commute</h1>'
            f'<p class="lede">Which office days you could actually attend - checked before any AI read is spent, '
            f'and flagged on the board when they are out of reach.</p></div></div>'
            + strip + explain
            + panel("Too far", f"{len(too_far)} role(s) with office days you cannot reach",
                    too_far, "Nothing skipped - every open role is within reach or remote.")
            + panel("Occasional travel", f"{len(occasional)} role(s) with rare travel",
                    occasional, "No occasional-travel roles right now.")
            + panel("Not clear", f"{len(unclear)} role(s) the advert doesn't pin down",
                    unclear, "Every advert was clear enough to judge."))
    return body
