#!/usr/bin/env python3
"""Commute page (/commute): interactive UK commute map, radius controls, and verdict audit.

Shows an offline Studio SVG map of the UK (Great Britain + Northern Ireland) with the person's
home town, true-to-scale mile radius ring, commutable towns, and classified office pins from the
current board. Lets the person adjust home town, radius, commutable towns, postcode areas, and
remote/hybrid/relocate flags and save straight to preferences.json (snapshotted in Profile History).
Advert text is escaped everywhere (ui.e / html.escape): nothing from an advert is ever rendered raw.
"""
from __future__ import annotations

import json
import math
import re

from . import ui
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

# ------------------------------------------------------------------ UK projection & offline geography
# Equirectangular projection scaled by cos(54.2 deg) so 1 mile == ~0.846 SVG units in both X and Y.
_LAT_MAX, _LAT_MIN = 58.75, 49.85
_LON_MIN = -8.25
_COS_LAT = 0.5850
_SCALE = 520.0 / (_LAT_MAX - _LAT_MIN)   # 58.427 px/deg lat
_PX_PER_MILE = _SCALE / 69.05            # 0.84615 px/mile
_PAD_X, _PAD_Y = 36.0, 20.0


def _proj(lat: float, lon: float) -> tuple[float, float]:
    x = _PAD_X + (lon - _LON_MIN) * _COS_LAT * _SCALE
    y = _PAD_Y + (_LAT_MAX - lat) * _SCALE
    return round(x, 1), round(y, 1)


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 3958.7613
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


# Simplified, accurate WGS84 coastline polygons (lat, lon) for Great Britain, Northern Ireland & key islands.
_GB_COAST = [
    (58.64, -3.07), (58.50, -3.10), (58.20, -3.45), (57.85, -3.95), (57.60, -4.15), (57.68, -3.55),
    (57.70, -2.00), (57.15, -2.08), (56.70, -2.45), (56.45, -2.95), (56.25, -2.60), (56.00, -3.20),
    (55.98, -2.55), (55.77, -2.00), (55.35, -1.55), (55.00, -1.42), (54.60, -1.15), (54.48, -0.60),
    (54.12, -0.10), (53.60, 0.12), (53.55, -0.05), (53.30, 0.25), (52.95, 0.05), (52.95, 0.50),
    (52.75, 1.72), (52.45, 1.76), (52.00, 1.45), (51.80, 1.20), (51.50, 0.70), (51.40, 1.45),
    (51.12, 1.32), (50.90, 0.95), (50.76, 0.28), (50.80, -0.15), (50.73, -0.78), (50.85, -1.10),
    (50.72, -1.85), (50.56, -2.45), (50.68, -2.95), (50.62, -3.42), (50.35, -3.52), (50.22, -3.65),
    (50.36, -4.15), (50.32, -4.45), (50.15, -5.05), (49.96, -5.21), (50.07, -5.71), (50.22, -5.50),
    (50.55, -4.95), (50.85, -4.55), (51.15, -4.22), (51.22, -3.65), (51.22, -3.00), (51.55, -2.65),
    (51.65, -2.75), (51.45, -3.18), (51.40, -3.55), (51.58, -3.95), (51.56, -4.30), (51.68, -4.95),
    (51.90, -5.30), (52.10, -4.65), (52.42, -4.08), (52.78, -4.12), (52.80, -4.75), (53.05, -4.40),
    (53.32, -3.85), (53.35, -3.18), (53.45, -3.02), (53.75, -3.05), (54.05, -2.90), (54.10, -3.25),
    (54.55, -3.60), (54.95, -3.20), (54.85, -3.65), (54.78, -4.40), (54.65, -4.90), (55.02, -5.12),
    (55.45, -4.65), (55.90, -4.85), (55.35, -5.60), (55.85, -5.65), (56.45, -5.50), (56.82, -5.85),
    (57.25, -5.75), (57.65, -5.85), (58.15, -5.35), (58.62, -5.00), (58.55, -4.05),
]
_NI_COAST = [
    (55.20, -6.55), (55.22, -6.05), (54.95, -5.92), (54.68, -5.70), (54.45, -5.45), (54.15, -5.90),
    (54.05, -6.28), (54.22, -6.70), (54.12, -7.50), (54.45, -8.15), (54.75, -7.85), (55.02, -7.30),
]
_ISLANDS = [
    [(50.76, -1.30), (50.68, -1.08), (50.58, -1.28), (50.66, -1.56)],   # Isle of Wight
    [(53.41, -4.55), (53.42, -4.18), (53.20, -4.15), (53.15, -4.45)],   # Anglesey
    [(54.41, -4.36), (54.22, -4.32), (54.06, -4.68), (54.26, -4.76)],   # Isle of Man
]

# UK Gazetteer: name -> (lat, lon, major_city_bool)
UK_TOWNS: dict[str, tuple[float, float, bool]] = {
    # South West (Devon, Cornwall, Somerset, Bristol, Dorset)
    "Plymouth": (50.3755, -4.1427, True), "Saltash": (50.4083, -4.2167, False),
    "Ivybridge": (50.3895, -3.9195, False), "Tavistock": (50.5494, -4.1445, False),
    "Totnes": (50.4317, -3.6844, False), "Torquay": (50.4619, -3.5253, False),
    "Paignton": (50.4353, -3.5625, False), "Newton Abbot": (50.5290, -3.6096, False),
    "Exeter": (50.7184, -3.5339, True), "Liskeard": (50.4539, -4.4648, False),
    "Launceston": (50.6373, -4.3607, False), "Bodmin": (50.4718, -4.7219, False),
    "St Austell": (50.3413, -4.7905, False), "Truro": (50.2632, -5.0510, False),
    "Penzance": (50.1188, -5.5376, False), "Barnstaple": (51.0802, -4.0609, False),
    "Taunton": (51.0150, -3.1029, False), "Yeovil": (50.9416, -2.6321, False),
    "Bristol": (51.4545, -2.5879, True), "Bath": (51.3758, -2.3599, False),
    "Weston-super-Mare": (51.3460, -2.9770, False), "Gloucester": (51.8642, -2.2382, False),
    "Cheltenham": (51.8994, -2.0783, False), "Swindon": (51.5558, -1.7797, False),
    "Salisbury": (51.0688, -1.7945, False), "Bournemouth": (50.7192, -1.8808, True),
    "Poole": (50.7150, -1.9872, False), "Dorchester": (50.7112, -2.4412, False),
    # South East & London & East
    "London": (51.5074, -0.1278, True), "Southampton": (50.9097, -1.4044, True),
    "Portsmouth": (50.8198, -1.0880, False), "Winchester": (51.0632, -1.3080, False),
    "Brighton": (50.8225, -0.1372, True), "Crawley": (51.1091, -0.1872, False),
    "Guildford": (51.2362, -0.5704, False), "Reading": (51.4543, -0.9781, True),
    "Slough": (51.5105, -0.5950, False), "Basingstoke": (51.2665, -1.0924, False),
    "Oxford": (51.7520, -1.2577, True), "Milton Keynes": (52.0406, -0.7594, False),
    "Watford": (51.6565, -0.3903, False), "St Albans": (51.7520, -0.3360, False),
    "Maidstone": (51.2704, 0.5227, False), "Canterbury": (51.2802, 1.0789, False),
    "Cambridge": (52.2053, 0.1218, True), "Norwich": (52.6309, 1.2974, True),
    "Ipswich": (52.0567, 1.1482, False), "Colchester": (51.8959, 0.8919, False),
    "Chelmsford": (51.7356, 0.4685, False), "Peterborough": (52.5695, -0.2405, False),
    # Wales
    "Cardiff": (51.4816, -3.1791, True), "Newport": (51.5842, -2.9977, False),
    "Swansea": (51.6214, -3.9436, True), "Bridgend": (51.5042, -3.5769, False),
    "Wrexham": (53.0462, -2.9925, False), "Aberystwyth": (52.4153, -4.0829, False),
    # Midlands
    "Birmingham": (52.4862, -1.8904, True), "Coventry": (52.4068, -1.5197, False),
    "Wolverhampton": (52.5870, -2.1288, False), "Solihull": (52.4118, -1.7776, False),
    "Worcester": (52.1936, -2.2216, False), "Hereford": (52.0565, -2.7160, False),
    "Telford": (52.6784, -2.4453, False), "Shrewsbury": (52.7073, -2.7553, False),
    "Stoke-on-Trent": (53.0027, -2.1794, False), "Derby": (52.9225, -1.4746, False),
    "Nottingham": (52.9548, -1.1581, True), "Leicester": (52.6369, -1.1398, True),
    "Northampton": (52.2405, -0.9027, False), "Lincoln": (53.2307, -0.5406, False),
    # North West, Yorkshire & North East
    "Manchester": (53.4808, -2.2426, True), "Liverpool": (53.4084, -2.9916, True),
    "Chester": (53.1934, -2.8931, False), "Warrington": (53.3900, -2.5970, False),
    "Preston": (53.7632, -2.7031, False), "Blackpool": (53.8175, -3.0357, False),
    "Lancaster": (54.0466, -2.8007, False), "Carlisle": (54.8925, -2.9329, False),
    "Leeds": (53.8008, -1.5491, True), "Sheffield": (53.3811, -1.4701, True),
    "Bradford": (53.7960, -1.7594, False), "York": (53.9591, -1.0815, True),
    "Hull": (53.7676, -0.3274, True), "Doncaster": (53.5228, -1.1285, False),
    "Newcastle": (54.9783, -1.6178, True), "Sunderland": (54.9069, -1.3838, False),
    "Durham": (54.7753, -1.5849, False), "Middlesbrough": (54.5742, -1.2350, False),
    # Scotland & Northern Ireland
    "Edinburgh": (55.9533, -3.1883, True), "Glasgow": (55.8642, -4.2518, True),
    "Dundee": (56.4620, -2.9707, False), "Aberdeen": (57.1497, -2.0943, True),
    "Inverness": (57.4778, -4.2247, True), "Stirling": (56.1165, -3.9369, False),
    "Perth": (56.3950, -3.4308, False),
    "Belfast": (54.5973, -5.9301, True), "Derry": (54.9966, -7.3086, False),
    "Lisburn": (54.5162, -6.0580, False),
}

_TOWN_LOOKUP = {k.lower(): k for k in UK_TOWNS}
_TOWN_ALIASES = {
    "newcastle upon tyne": "Newcastle", "kingston upon hull": "Hull", "londonderry": "Derry",
    "devon": "Exeter", "cornwall": "Truro", "south devon": "Totnes", "weston super mare": "Weston-super-Mare",
    "stoke on trent": "Stoke-on-Trent", "st. albans": "St Albans", "st. austell": "St Austell",
    "greater london": "London", "central london": "London", "city of london": "London",
}


def _match_town(raw: str) -> str | None:
    s = re.sub(r"[^a-z\s.-]", " ", (raw or "").lower()).strip()
    if not s:
        return None
    if s in _TOWN_LOOKUP:
        return _TOWN_LOOKUP[s]
    if s in _TOWN_ALIASES:
        return _TOWN_ALIASES[s]
    # Check longest matching town substring in strings like "Plymouth, Devon" or "Central Bristol"
    for k in sorted(_TOWN_LOOKUP, key=len, reverse=True):
        if re.search(rf"\b{re.escape(k)}\b", s):
            return _TOWN_LOOKUP[k]
    for k, v in _TOWN_ALIASES.items():
        if re.search(rf"\b{re.escape(k)}\b", s):
            return v
    return None


def _poly_d(pts: list[tuple[float, float]]) -> str:
    xy = [_proj(lat, lon) for lat, lon in pts]
    return "M " + " L ".join(f"{x} {y}" for x, y in xy) + " Z"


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
        safe_url = ui.safe_href(r.get("url"))
        title = e(r.get("title") or "Role")
        link = (f'<a class="tt" href="{safe_url}" target="_blank" rel="noopener">{title}</a>'
                if safe_url else f'<span class="tt">{title}</span>')
        body.append(
            f'<tr><td>{chip}</td><td class="trunc">{link} <span class="dimmer">{e(r.get("company") or "")}</span></td>'
            f'<td class="trunc">{e(r.get("place") or "—")}</td>'
            f'<td class="r mono">{e(r.get("days_text") or "—")}</td>'
            f'<td class="trunc" title="{e(r.get("reason") or "")}">{e(r.get("reason") or "")}</td></tr>')
    return '<tbody>' + "".join(body) + '</tbody>'


CSS = r"""
.cm-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(320px,370px);gap:18px;align-items:start;margin-bottom:18px}
.cm-ctl{position:sticky;top:16px}
.cm-archive .ph{border-bottom:0}
.cm-acc{border-top:1px solid var(--gray-300)}
.cm-acc>summary{display:flex;align-items:center;gap:10px;padding:12px 16px;cursor:pointer;list-style:none;font-size:13px;min-height:44px}
.cm-acc>summary::-webkit-details-marker{display:none}
.cm-acc>summary::after{content:"▸";margin-left:auto;color:var(--gray-700);flex:none}
.cm-acc[open]>summary::after{content:"▾"}
.cm-acc>summary:hover{background:var(--bg-100)}
.cm-acc>summary b{font-weight:600;white-space:nowrap}
.cm-acc>summary .sub{color:var(--gray-700);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.cm-acc-body{overflow-x:auto;border-top:1px solid var(--gray-300)}
.cm-acc-body .t{min-width:640px}
.cm-acc-body .keyrow{height:auto;padding:10px 16px}
.cm-map-card{display:flex;flex-direction:column;overflow:hidden}
.cm-map-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:10px 14px;border-top:1px solid var(--gray-300);background:var(--bg-100);font-size:12px;color:var(--gray-700)}
.cm-zgrp{display:inline-flex;border:1px solid var(--ctl);border-radius:8px;overflow:hidden;background:var(--bg-200)}
.cm-zbtn{border:0;background:transparent;color:var(--gray-900);font:500 12px var(--sans);padding:5px 10px;cursor:pointer;min-height:28px}
.cm-zbtn.on{background:var(--blue-700);color:var(--bg-200)}
.cm-map-wrap{position:relative;height:calc(100vh - 260px);min-height:560px;max-height:920px;background:color-mix(in srgb,var(--blue-700) 5%,var(--bg-100));display:flex;align-items:center;justify-content:center;padding:10px}
.cm-svg{width:100%;height:100%;display:block;user-select:none}
.cm-land{fill:var(--bg-200);stroke:var(--gray-400);stroke-width:1.1;stroke-linejoin:round}
.cm-rad{fill:color-mix(in srgb,var(--green-700) 14%,transparent);stroke:var(--green-700);stroke-width:1.4;stroke-dasharray:4 3;transition:r .15s ease,cx .15s ease,cy .15s ease}
.cm-rad.off{opacity:.25;stroke-dasharray:2 4}
.cm-home{fill:var(--blue-700);stroke:var(--bg-200);stroke-width:1.8}
.cm-home-ring{fill:none;stroke:var(--blue-700);stroke-width:1.1;opacity:.45}
.cm-town{cursor:pointer;transition:transform .1s}
.cm-town circle{stroke:var(--bg-200);stroke-width:1}
.cm-town.in circle{fill:var(--green-700)}
.cm-town.out circle{fill:var(--gray-400)}
.cm-town.job-bad circle{fill:var(--red-700)}
.cm-town.job-occ circle{fill:var(--amber-700)}
.cm-town text{font:500 8.5px var(--sans);fill:var(--gray-900);pointer-events:none;paint-order:stroke;stroke:var(--bg-200);stroke-width:2.2px;stroke-linejoin:round}
.cm-town.major text{font-weight:600;fill:var(--gray-1000)}
.cm-town:hover circle{stroke:var(--gray-1000);stroke-width:1.6}
.cm-tip{position:absolute;left:12px;bottom:12px;background:var(--bg-200);border:1px solid var(--gray-300);border-radius:9px;padding:6px 10px;font-size:12px;color:var(--gray-1000);box-shadow:0 4px 14px rgba(0,0,0,.08);pointer-events:none;max-width:calc(100% - 24px)}
.cm-tip[hidden]{display:none}
.cm-legend{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
.cm-legend span{display:inline-flex;align-items:center;gap:5px}
.cm-legend i{width:8px;height:8px;border-radius:50%;display:inline-block}
.cm-form{padding:14px 16px;display:grid;grid-template-columns:minmax(0,1fr);gap:12px}
.cm-form .full{grid-column:1/-1}
.cm-form label{display:flex;flex-direction:column;gap:5px;font-size:12px;font-weight:500;color:var(--gray-900)}
.cm-in{width:100%;box-sizing:border-box;background:var(--bg-200);border:1px solid var(--ctl);border-radius:9px;color:var(--gray-1000);font:400 13px var(--sans);height:36px;padding:0 10px;min-width:0}
.cm-in:focus{outline:2px solid var(--blue-700);outline-offset:1px;border-color:var(--blue-700)}
.cm-range-row{display:flex;align-items:center;gap:12px}
.cm-range{flex:1;accent-color:var(--blue-700);cursor:pointer;height:24px}
.cm-rval{font:600 13px var(--mono);color:var(--blue-900);white-space:nowrap;min-width:108px;text-align:right}
.cm-togs{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:8px 20px;padding:10px 12px;border-radius:10px;background:var(--bg-100);border:1px solid var(--gray-300)}
.cm-tog{flex-direction:row !important;align-items:center;gap:8px !important;color:var(--gray-1000) !important;font-size:13px !important;font-weight:400 !important;min-height:30px;cursor:pointer}
.cm-tog input{accent-color:var(--blue-700);width:16px;height:16px;cursor:pointer}
.cm-chips{display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-height:42px;border:1px solid var(--ctl);border-radius:9px;background:var(--bg-200);padding:6px 8px}
.cm-chips:focus-within{outline:2px solid var(--blue-700);outline-offset:1px;border-color:var(--blue-700)}
.cm-chips .chip{background:var(--gray-200);color:var(--gray-1000);min-height:26px;height:auto;padding:1px 2px 1px 10px;border:1px solid var(--gray-300);font-size:12px;gap:2px}
.cm-chips .chip button{background:none;border:0;color:var(--gray-700);cursor:pointer;font:500 14px/1 var(--sans);min-width:24px;min-height:24px;border-radius:99px;display:inline-flex;align-items:center;justify-content:center}
.cm-chips .chip button:hover{color:var(--gray-1000);background:color-mix(in srgb,var(--gray-700) 14%,transparent)}
.cm-chips input{flex:1;min-width:120px;background:transparent;border:0;color:var(--gray-1000);font:400 13px var(--sans);min-height:26px;outline:none;padding:0 4px}
.cm-acts{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:12px 16px;border-top:1px solid var(--gray-300)}
.cm-st{font-size:12px;color:var(--gray-700);margin-right:auto}
.cm-st.ok{color:var(--green-700)}.cm-st.err{color:var(--red-700)}
.cm-hint{font-size:12px;font-weight:400;color:var(--gray-700);line-height:1.45}
.cm-det{border-top:1px solid var(--gray-300)}
.cm-det>summary{padding:12px 16px;cursor:pointer;font-size:13px;font-weight:500;color:var(--gray-900);list-style:none}
.cm-det>summary::-webkit-details-marker{display:none}
.cm-det>summary::before{content:"▸ ";margin-right:4px}.cm-det[open]>summary::before{content:"▾ "}
@media(max-width:940px){.cm-grid{grid-template-columns:minmax(0,1fr)}.cm-ctl{position:static}.cm-map-wrap{height:72vh;min-height:420px}}
@media(max-width:640px){.cm-form{grid-template-columns:minmax(0,1fr)}.cm-acts .btn{min-height:40px}.cm-chips .chip{min-height:32px}.cm-chips .chip button{min-width:32px;min-height:32px}}
"""


def build(conn=None, prefs=None) -> str:
    """The /commute page body (the shell/nav is added by app.py)."""
    from . import score
    prefs = prefs or score.load_prefs()
    rows = commute.classify_board(conn, prefs)
    n = commute.counts(rows, prefs)
    on = commute.enabled(prefs)
    too_far = [r for r in rows if r.get("verdict") == "too_far"]
    occasional = [r for r in rows if r.get("verdict") == "occasional"]
    unclear = [r for r in rows if r.get("verdict") == "unknown"]
    reachable = [r for r in rows if r.get("verdict") in ("local", "reachable")]

    loc = (prefs or {}).get("location") or {}
    home_town = str(loc.get("search_town") or (prefs.get("candidate") or {}).get("base_location") or "London").strip()
    radius = int(loc.get("search_radius_miles") or 25)
    radius = max(5, min(80, radius))
    commutable = [str(p).strip() for p in (loc.get("commutable") or []) if str(p).strip()]
    postcodes = commute.commutable_postcodes(prefs)
    remote_ok = bool(loc.get("remote_ok", True))
    hybrid_ok = bool(loc.get("hybrid_ok", True))
    relocate = bool(loc.get("relocate", False))

    # Aggregate open-role office cities onto the UK gazetteer for map pins
    job_pins: dict[str, dict] = {}
    for r in rows:
        t = _match_town(r.get("place") or "")
        if not t:
            continue
        p = job_pins.setdefault(t, {"local": 0, "occasional": 0, "too_far": 0, "total": 0})
        v = r.get("verdict")
        p["total"] += 1
        if v == "too_far":
            p["too_far"] += 1
        elif v == "occasional":
            p["occasional"] += 1
        elif v in ("local", "reachable"):
            p["local"] += 1

    towns_payload = []
    for name, (lat, lon, major) in UK_TOWNS.items():
        x, y = _proj(lat, lon)
        towns_payload.append({
            "name": name, "lat": lat, "lon": lon, "x": x, "y": y, "major": major,
            "jobs": job_pins.get(name),
        })

    map_data = {
        "pxPerMile": round(_PX_PER_MILE, 4),
        "home": home_town,
        "homeMatched": _match_town(home_town) or "London",
        "radius": radius,
        "commutable": commutable,
        "commuteCheck": on,
        "relocate": relocate,
        "towns": towns_payload,
    }
    blob = json.dumps(map_data, ensure_ascii=False).replace("<", r"\u003c")

    gb_d = _poly_d(_GB_COAST)
    ni_d = _poly_d(_NI_COAST)
    isl_d = "".join(f'<path class="cm-land" d="{_poly_d(p)}"/>' for p in _ISLANDS)
    datalist = "".join(f'<option value="{e(k)}">' for k in sorted(UK_TOWNS))

    def kpi(key, label, hint):
        return (f'<div class="st"><span class="l">{e(label)}</span><span class="v">{n.get(key, 0)}</span>'
                f'<span class="s" title="{e(hint)}">{e(hint)}</span></div>')

    strip = '<div class="strip">' + (
        kpi("too_far", "Too far", VERDICT_HELP["too_far"]) + kpi("local", "Local", VERDICT_HELP["local"])
        + kpi("remote", "Remote", VERDICT_HELP["remote"]) + kpi("occasional", "Occasional", VERDICT_HELP["occasional"])
    ) + '</div>'

    map_panel = (
        '<div class="cm-grid">'
        '<section class="panel cm-map-card">'
        '<div class="ph"><h2>UK commute map</h2><span class="sub" id="cm-map-sub">click any town to toggle</span>'
        '<div class="cm-zgrp" role="group" aria-label="Map zoom">'
        '<button type="button" class="cm-zbtn on" data-cmzoom="uk">UK view</button>'
        '<button type="button" class="cm-zbtn" data-cmzoom="local">Zoom area</button></div></div>'
        '<div class="cm-map-wrap">'
        f'<svg class="cm-svg" id="cm-svg" viewBox="0 0 420 560" role="img" aria-label="United Kingdom commute radius map">'
        f'<g id="cm-land-g"><path class="cm-land" d="{gb_d}"/><path class="cm-land" d="{ni_d}"/>{isl_d}</g>'
        '<circle id="cm-rad" class="cm-rad" cx="200" cy="300" r="20"/>'
        '<g id="cm-towns-g"></g>'
        '<circle id="cm-home-ring" class="cm-home-ring" cx="200" cy="300" r="8"/>'
        '<circle id="cm-home" class="cm-home" cx="200" cy="300" r="4.5"/>'
        '<text id="cm-home-lbl" x="200" y="290" text-anchor="middle" style="font:700 10px var(--sans);fill:var(--blue-900);pointer-events:none"></text>'
        '</svg>'
        '<div class="cm-tip" id="cm-tip" hidden></div>'
        '</div>'
        '<div class="cm-map-bar">'
        '<div class="cm-legend">'
        '<span><i style="background:var(--blue-700)"></i>Home</span>'
        '<span><i style="background:var(--green-700)"></i>In reach / commutable</span>'
        '<span><i style="background:var(--amber-700)"></i>Occasional jobs</span>'
        '<span><i style="background:var(--red-700)"></i>Too-far jobs</span>'
        '</div>'
        '<span class="mono" id="cm-in-count"></span>'
        '</div></section>'
        '<section class="panel cm-ctl">'
        '<div class="ph"><h2>Commute zone &amp; rules</h2><span class="sub">changes save to preferences &amp; snapshot to History</span></div>'
        '<form class="cm-form" id="cm-form" autocomplete="off">'
        f'<label>Home town<input class="cm-in" id="cm-home-in" list="uk-towns-list" value="{e(home_town)}" placeholder="e.g. Plymouth or Bristol"><datalist id="uk-towns-list">{datalist}</datalist></label>'
        f'<label>Postcode areas (comma-separated)<input class="cm-in mono" id="cm-pc-in" value="{e(", ".join(postcodes))}" placeholder="e.g. PL, TQ, EX"></label>'
        '<label class="full">Search &amp; commute radius'
        '<div class="cm-range-row">'
        f'<input class="cm-range" id="cm-rad-in" type="range" min="5" max="80" step="5" value="{radius}">'
        f'<span class="cm-rval" id="cm-rval">{radius} mi · ~{round(radius * 1.5)} min</span>'
        '</div>'
        '<span class="cm-hint">Drag to preview your reach on the UK map. Used by Adzuna, JobSpy and town auto-fill.</span></label>'
        '<div class="cm-togs">'
        f'<label class="cm-tog"><input type="checkbox" id="cm-on" {"checked" if on else ""}>Commute check on</label>'
        f'<label class="cm-tog"><input type="checkbox" id="cm-rem" {"checked" if remote_ok else ""}>Open to remote</label>'
        f'<label class="cm-tog"><input type="checkbox" id="cm-hyb" {"checked" if hybrid_ok else ""}>Open to hybrid</label>'
        f'<label class="cm-tog"><input type="checkbox" id="cm-rel" {"checked" if relocate else ""}>Willing to relocate</label>'
        '</div>'
        '<label class="full">Commutable towns <span class="cm-hint" style="display:inline">(click towns on the map, type + Enter, or auto-fill from radius)</span>'
        '<div class="cm-chips" id="cm-chips"><input id="cm-chip-in" list="uk-towns-list" placeholder="add a town, press Enter" aria-label="Add commutable town"></div>'
        '</label>'
        '</form>'
        '<div class="cm-acts">'
        '<span class="cm-st" id="cm-status" role="status" aria-live="polite"></span>'
        '<button type="button" class="btn sm" id="cm-autofill">Fill towns in radius</button>'
        '<button type="button" class="btn sm primary" id="cm-save">Save &amp; re-check</button>'
        '</div></section></div>'
    )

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
               f'search still finds them.</span></div>'
               f'</section>')

    def panel(title, sub, rs, empty):
        return (f'<section class="panel"><div class="ph"><h2>{e(title)}</h2><span class="sub">{e(sub)}</span></div>'
                f'<table class="t fixed"><colgroup><col style="width:104px"><col><col style="width:150px">'
                f'<col style="width:96px"><col style="width:38%"></colgroup>'
                f'<thead><tr><th>Verdict</th><th>Role · company</th><th>Office</th><th class="r">Days</th>'
                f'<th>Reason</th></tr></thead>{_table(rs, empty)}</table></section>')

    local_panel = (
        f'<section class="panel"><details class="cm-det"><summary>Local &amp; reachable roles ({len(reachable)}) — click to inspect</summary>'
        f'<table class="t fixed"><colgroup><col style="width:104px"><col><col style="width:150px">'
        f'<col style="width:96px"><col style="width:38%"></colgroup>'
        f'<thead><tr><th>Verdict</th><th>Role · company</th><th>Office</th><th class="r">Days</th>'
        f'<th>Reason</th></tr></thead>{_table(reachable, "No local or reachable office roles right now.")}</table></details></section>'
    )

    def acc(key, title, sub, rs, empty, open_=False):
        chip = VERDICT_CHIP.get(key, "c-gray")
        return (f'<details class="cm-acc"{" open" if open_ else ""}><summary>'
                f'<span class="chip {chip}"><i></i>{len(rs)}</span><b>{e(title)}</b><span class="sub">{e(sub)}</span></summary>'
                f'<div class="cm-acc-body"><table class="t fixed"><colgroup><col style="width:104px"><col><col style="width:150px">'
                f'<col style="width:96px"><col style="width:38%"></colgroup>'
                f'<thead><tr><th>Verdict</th><th>Role · company</th><th>Office</th><th class="r">Days</th>'
                f'<th>Reason</th></tr></thead>{_table(rs, empty)}</table></div></details>')

    archive = (
        '<section class="panel cm-archive"><div class="ph"><h2>Role verdicts</h2>'
        '<span class="sub">every open role\'s commute check · expand a row to inspect</span></div>'
        + acc("too_far", "Too far", VERDICT_HELP["too_far"], too_far,
              "Nothing skipped - every open role is within reach or remote.")
        + acc("occasional", "Occasional travel", VERDICT_HELP["occasional"], occasional,
              "No occasional-travel roles right now.")
        + acc("unknown", "Not clear", VERDICT_HELP["unknown"], unclear, "Every advert was clear enough to judge.")
        + acc("local", "Local & reachable", VERDICT_HELP["local"], reachable,
              "No local or reachable office roles right now.")
        + '<details class="cm-acc"><summary><span class="chip c-gray"><i></i>?</span><b>How the check works</b>'
        '<span class="sub">preferences → location.commute_check</span></summary><div class="cm-acc-body">'
        f'<div class="keyrow"><span>{state}</span></div>'
        '<div class="keyrow"><span class="dimmer">Before any AI read, adverts naming regular office days in a place '
        'outside this list are skipped - the run note says how many. On the board they stay visible but are capped '
        'at a score of 25 with the flag "office days too far", so a deliberate search still finds them.</span></div>'
        '</div></details></section>')

    body = (f'<style>{CSS}</style>'
            f'<div class="head"><div><h1>Commute</h1>'
            f'<p class="lede">Your UK commute reach at a glance - set your radius and towns, then save to re-check every role.</p></div></div>'
            + strip + map_panel + archive
            + f'<script type="application/json" id="cm-data">{blob}</script>'
            + f'<script>{JS}</script>')
    return body


JS = r"""
(()=>{
 const D=JSON.parse(document.getElementById('cm-data').textContent);
 const $=id=>document.getElementById(id);
 const svg=$('cm-svg'),tg=$('cm-towns-g'),radEl=$('cm-rad'),hEl=$('cm-home'),hrEl=$('cm-home-ring'),hlEl=$('cm-home-lbl'),tip=$('cm-tip');
 const homeIn=$('cm-home-in'),pcIn=$('cm-pc-in'),radIn=$('cm-rad-in'),rVal=$('cm-rval');
 const onIn=$('cm-on'),remIn=$('cm-rem'),hybIn=$('cm-hyb'),relIn=$('cm-rel');
 const chipsBox=$('cm-chips'),chipIn=$('cm-chip-in'),stEl=$('cm-status');
 let zoomMode='uk';
 let comm=Array.from(new Set((D.commutable||[]).map(x=>String(x).trim()).filter(Boolean)));
 const norm=s=>String(s||'').trim().toLowerCase();
 const findTown=name=>{const q=norm(name);if(!q)return null;
  return D.towns.find(t=>norm(t.name)===q)||D.towns.find(t=>q.includes(norm(t.name)))||null};
 const hav=(a,b)=>{const R=3958.7613,r=Math.PI/180,dp=(b.lat-a.lat)*r,dl=(b.lon-a.lon)*r;
  const k=Math.sin(dp/2)**2+Math.cos(a.lat*r)*Math.cos(b.lat*r)*Math.sin(dl/2)**2;return 2*R*Math.asin(Math.min(1,Math.sqrt(k)))};
 const inComm=name=>comm.some(c=>norm(c)===norm(name));
 const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

 function renderChips(){
  chipsBox.querySelectorAll('.chip').forEach(x=>x.remove());
  for(const c of comm){
   const sp=document.createElement('span');sp.className='chip';sp.dataset.v=c;
   sp.innerHTML=`${esc(c)}<button type="button" aria-label="Remove ${esc(c)}">&times;</button>`;
   sp.querySelector('button').addEventListener('click',()=>{comm=comm.filter(x=>norm(x)!==norm(c));renderChips();renderMap()});
   chipsBox.insertBefore(sp,chipIn);
  }
 }

 function toggleTown(name){
  if(inComm(name))comm=comm.filter(x=>norm(x)!==norm(name));
  else comm.push(name);
  renderChips();renderMap();
 }

 function applyZoom(homeT,rad){
  if(zoomMode==='uk'||!homeT){svg.setAttribute('viewBox','0 0 420 560');return 1}
  const spanMiles=Math.max(80,rad*3.0);
  const w=Math.min(420,Math.max(125,spanMiles*D.pxPerMile*1.7));
  const h=w*(560/420);
  const vx=Math.max(0,Math.min(420-w,homeT.x-w/2));
  const vy=Math.max(0,Math.min(560-h,homeT.y-h/2));
  svg.setAttribute('viewBox',`${vx.toFixed(1)} ${vy.toFixed(1)} ${w.toFixed(1)} ${h.toFixed(1)}`);
  return w/420;
 }

 function renderMap(){
  const rad=Math.max(5,Math.min(80,parseInt(radIn.value,10)||25));
  rVal.textContent=`${rad} mi · ~${Math.round(rad*1.5)} min`;
  const homeT=findTown(homeIn.value)||findTown(D.homeMatched)||D.towns[0];
  const sc=applyZoom(homeT,rad);
  const rPx=rad*D.pxPerMile;
  radEl.setAttribute('cx',homeT.x);radEl.setAttribute('cy',homeT.y);
  radEl.setAttribute('r',relIn.checked?0:rPx.toFixed(1));
  radEl.style.strokeWidth=(1.5*sc).toFixed(2);
  radEl.style.strokeDasharray=`${(4*sc).toFixed(1)} ${(3*sc).toFixed(1)}`;
  radEl.classList.toggle('off',!onIn.checked||relIn.checked);
  hEl.setAttribute('cx',homeT.x);hEl.setAttribute('cy',homeT.y);hEl.setAttribute('r',(4.4*sc).toFixed(2));hEl.style.strokeWidth=(1.6*sc).toFixed(2);
  hrEl.setAttribute('cx',homeT.x);hrEl.setAttribute('cy',homeT.y);hrEl.setAttribute('r',(8*sc).toFixed(2));hrEl.style.strokeWidth=(1.1*sc).toFixed(2);
  hlEl.setAttribute('x',homeT.x);hlEl.setAttribute('y',(homeT.y-8*sc).toFixed(1));
  hlEl.style.fontSize=(10.5*sc).toFixed(1)+'px';
  hlEl.style.paintOrder='stroke';hlEl.style.stroke='var(--bg-200)';hlEl.style.strokeWidth=(2.6*sc).toFixed(2)+'px';
  hlEl.textContent=homeT.name;
  document.querySelectorAll('.cm-land').forEach(p=>p.style.strokeWidth=(1.1*sc).toFixed(2));

  const ns='http://www.w3.org/2000/svg';
  tg.innerHTML='';
  let inRadCount=0,jobsInRad=0;
  for(const t of D.towns){
   const dist=Math.round(hav(homeT,t));
   const inside=dist<=rad;
   const chosen=inComm(t.name);
   if(inside)inRadCount++;
   if(inside&&t.jobs)jobsInRad+=t.jobs.total;
   const isHome=norm(t.name)===norm(homeT.name);
   if(isHome)continue;
   const showLbl=zoomMode==='local'?(inside||dist<=rad*2.2||t.major):(t.major||(t.jobs&&t.jobs.total>0));
   const g=document.createElementNS(ns,'g');
   let cls='cm-town';
   if(t.major)cls+=' major';
   if(t.jobs&&t.jobs.too_far>0&&!inside&&!chosen)cls+=' job-bad';
   else if(t.jobs&&t.jobs.occasional>0&&!inside&&!chosen)cls+=' job-occ';
   else if(chosen||inside)cls+=' in';
   else cls+=' out';
   g.setAttribute('class',cls);
   const c=document.createElementNS(ns,'circle');
   c.setAttribute('cx',t.x);c.setAttribute('cy',t.y);
   const baseR=(t.jobs&&t.jobs.total>0)?4:(chosen||t.major?3:2.2);
   c.setAttribute('r',(baseR*sc).toFixed(2));
   c.style.strokeWidth=(1*sc).toFixed(2);
   g.appendChild(c);
   if(showLbl){
    const tx=document.createElementNS(ns,'text');
    tx.setAttribute('x',(t.x+4.8*sc).toFixed(1));
    tx.setAttribute('y',(t.y+2.6*sc).toFixed(1));
    tx.style.fontSize=(8.5*sc).toFixed(1)+'px';
    tx.style.strokeWidth=(2.2*sc).toFixed(2)+'px';
    tx.textContent=t.name;
    g.appendChild(tx);
   }
   g.addEventListener('mouseenter',()=>{
    const jb=t.jobs?` · ${t.jobs.total} board role(s)`:'';
    const tag=chosen?'commutable ✓':(inside?'inside radius':'outside radius');
    tip.textContent=`${t.name} · ${dist} mi from ${homeT.name} · ${tag}${jb} (click to ${chosen?'remove':'add'})`;
    tip.hidden=false;
   });
   g.addEventListener('mouseleave',()=>{tip.hidden=true});
   g.addEventListener('click',()=>toggleTown(t.name));
   tg.appendChild(g);
  }
  $('cm-in-count').textContent=relIn.checked?'Relocating · UK-wide':`${inRadCount} UK towns in ${rad} mi${jobsInRad?' · '+jobsInRad+' office role(s)':''}`;
 }

 document.querySelectorAll('[data-cmzoom]').forEach(b=>b.addEventListener('click',()=>{
  zoomMode=b.dataset.cmzoom;
  document.querySelectorAll('[data-cmzoom]').forEach(x=>x.classList.toggle('on',x.dataset.cmzoom===zoomMode));
  renderMap();
 }));
 radIn.addEventListener('input',renderMap);
 homeIn.addEventListener('input',renderMap);
 [onIn,relIn].forEach(x=>x.addEventListener('change',renderMap));
 $('cm-form').addEventListener('submit',e=>e.preventDefault());
 chipIn.addEventListener('keydown',e=>{
  if(e.key==='Enter'||e.key===','){e.preventDefault();const v=chipIn.value.trim().replace(/,$/,'');
   if(v&&!inComm(v)){comm.push(v);renderChips();renderMap()}chipIn.value=''}
 });
 $('cm-autofill').addEventListener('click',()=>{
  const rad=Math.max(5,Math.min(80,parseInt(radIn.value,10)||25));
  const homeT=findTown(homeIn.value)||findTown(D.homeMatched);
  if(!homeT){stEl.textContent='Pick a recognised UK home town first';stEl.className='cm-st err';return}
  let added=0;
  for(const t of D.towns){if(hav(homeT,t)<=rad&&!inComm(t.name)){comm.push(t.name);added++}}
  renderChips();renderMap();
  stEl.textContent=added?`Added ${added} town(s) within ${rad} mi of ${homeT.name}`:`All mapped towns within ${rad} mi are already listed`;
  stEl.className='cm-st ok';
 });
 $('cm-save').addEventListener('click',async()=>{
  const btn=$('cm-save');btn.disabled=true;stEl.textContent='Saving…';stEl.className='cm-st';
  const v=chipIn.value.trim();if(v&&!inComm(v)){comm.push(v);chipIn.value=''}
  const pcs=pcIn.value.split(/[\s,;]+/).map(x=>x.trim().toUpperCase()).filter(Boolean);
  try{
   const r=await fetch('/profile/action',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork':'1'},
    body:JSON.stringify({action:'commute_save',form:{
     search_town:homeIn.value.trim(),
     search_radius_miles:parseInt(radIn.value,10)||25,
     commutable:comm,
     commutable_postcodes:pcs,
     commute_check:onIn.checked,
     remote_ok:remIn.checked,
     hybrid_ok:hybIn.checked,
     relocate:relIn.checked,
    }})});
   const j=await r.json().catch(()=>({ok:false,error:'HTTP '+r.status}));
   if(!r.ok||!j.ok){stEl.textContent=(j.errors||[j.error]).join(' · ')||'Could not save';stEl.className='cm-st err';btn.disabled=false;return}
   if(window.toast)toast('Commute zone saved');
   stEl.textContent='Saved — refreshing verdicts…';stEl.className='cm-st ok';
   setTimeout(()=>location.reload(),450);
  }catch(e){stEl.textContent='Connection lost';stEl.className='cm-st err';btn.disabled=false}
 });

 renderChips();renderMap();
})();
"""
