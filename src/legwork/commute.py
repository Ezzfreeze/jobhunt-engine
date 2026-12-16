#!/usr/bin/env python3
"""Commute check: is the office a hybrid advert names actually reachable?

A hybrid advert that says "2 days a week in Birmingham" passes a title/keyword pre-filter (the
role reads as an analyst job, the pay is fine), so it used to be fetched and sent to an AI for a
full read - and then sat on the board looking like a real option. Someone who lives two hundred miles away can
never attend those days, so the read is wasted and the board is cluttered.

This module reads the advert text (title + description + location) and answers two questions:

    office_days(text) -> (days_per_week | None, [places])
        "2 days a week in Birmingham"   -> (2.0, ["Birmingham"])
        "hybrid (3 days office)"        -> (3.0, [])
        "office-based in Leeds"         -> (5.0, ["Leeds"])
        "fully remote"                  -> (None, [])
        "remote with occasional travel" -> (None, [])
        "3 days a month in Bristol"     -> (0.69, ["Bristol"])   monthly, normalised to a week
        "2 days monthly in the office"  -> (0.46, [])            monthly, not 2 days a week
        "at least 3 days a week in the office" -> (3.0, [])      "least 3" is not a place
        anything vague                  -> (None, [])            never guess

    classify(job, prefs) -> {"verdict", "days", "place", "reason", ...}
        remote      the advert is remote-only (no regular office days)
        local       the office days (or the location) are in the person's commutable list - a
                    postcode counts when its AREA ("PL1 1AE" -> PL) is on the commutable list
        reachable   office days in a place we know, but not on the commutable list
        occasional  remote/hybrid with only rare travel (<= ~1 day a week; <= 2 days a month)
        too_far     >= 1 office day a week in a place the person can't reach - only when a real
                    place (from the advert, or the job's own location) is actually known
        unknown     nothing clear enough to decide - never guess, and never too_far

    The job's own location field wins over a place named in the advert text: a role listed in
    the person's home town stays local even when the description says "5 days a week in Wiltshire". Country and
    region words ("United Kingdom", "England", "Remote", "Nationwide", "Various", "Multiple
    locations") are not places at all, so a job whose only location is one of those is unknown.

Wired in before the AI read: `advert_read.candidates` skips too_far roles (counted in the run
note) and `score.score_job` caps their pre-score at 25 with an "office days too far" flag - it
never excludes them, so a deliberate search still finds them.

Preferences (profile/preferences.json -> "location"):
    commutable      places the person will travel to
    commutable_postcodes
                    postcode areas the person will travel into, e.g. ["PL", "TQ"]. Default when
                    unset: the area of search_postcode ("TQ1 1AA" -> ["TQ"]); none if that is unset too
    search_postcode home postcode, used to derive the default postcode areas
    search_town     home town
    remote_ok       false -> remote-only roles are too_far too
    hybrid_ok       false -> hybrid roles are too_far too
    relocate        true  -> distance is not a consideration at all
    commute_check   false -> switch the whole check off (default true)
"""
from __future__ import annotations

import re

DAYS_PER_MONTH = 4.33      # weeks in a month: 52 / 12
OCCASIONAL_MAX = 1.0       # <= 1 day a week counts as "occasional" travel, not regular office days
ONSITE_DAYS = 5.0          # "office-based" / "on-site" with no number = the full week

VERDICTS = ("remote", "local", "reachable", "occasional", "too_far", "unknown")

# "x days a week" / "x days a month" / "one day a week": the frequency patterns.
# The day count accepts word numbers too, so "two days a month" is read as a month (not a week).
_D = r"(once|twice|\d{1,2}(?:\.\d)?|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:(?:office|onsite|on-site|site)\s+)?days?"
_WORD_NUM = {"one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0, "six": 6.0,
             "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0}
_OFFICE = r"(?:the\s+office|office|onsite|on-site|site|head\s+office|hq)"
_WEEK_PHRASE = r"(?:\s*(?:a|per|each|/)\s*week|\s*(?:a|per|each|/)\s*wk|\s*weekly)?"
_BEFORE_PLACE = r"\s*(?:since|after)?\s*(?:a|per)?\s*(?:week|wk)?\s*(?:in|at|from|based\s+in|working\s+in)\s+"
_PLACE_CAP = r"([\u00c0-\u024fA-Z][^,.;:()\n]{1,40})"

# "2 days a week in Birmingham" / "3 days in the office" / "2 days in Bristol office"
_DAYS_IN = re.compile(_D + _BEFORE_PLACE + _PLACE_CAP, re.I)
# "one day a week" / "two days a week": the \b keeps "one day" out of the phrase "someday"
_WORD_DAYS_BARE = re.compile(r"\b(one|two|three|four|five|six)\s+days?\s+(?:a|per|each)\s+(?:week|wk)\b", re.I)
_WORD_DAYS_IN = re.compile(r"\b(one|two|three|four|five|six)\s+days?\s+(?:a|per|each)?\s*(?:week|wk)?\s*"
                           r"(?:in|at|from|based\s+in)\s+" + _PLACE_CAP, re.I)
_DAYS_IN_OFFICE = re.compile(_D + _WEEK_PHRASE + r"\s*(?:in|at|from)\s+(?:the\s+)?(?:office|site|onsite|on-site)\b", re.I)
_DAYS_IN_PARENS = re.compile(r"[({\[]\s*" + _D + r"(?:\s*(day|days|week|weeks|month|months|office|onsite|on-site)\b)?[^)\]}\n]{0,20}", re.I)
_DAYS_OFFICE_ORDER = re.compile(_D + r"[^.;\n]{0,30}?" + _OFFICE + r"\b", re.I)
_OFFICE_DAYS_ORDER = re.compile(_OFFICE + r"[^.;\n]{0,30}?" + _D, re.I)
_OFFICE_BASED_IN = re.compile(_OFFICE + r"(?:-based)?\s*(?:in|at)\s+" + _PLACE_CAP, re.I)
_OFFICE_BASED = re.compile(r"\b(?:office[- ]based|site[- ]based|onsite|on[- ]site|in[- ]office|in\s+the\s+office|"
                           r"office\s+attendance|days?\s+in\s+the\s+office)\b", re.I)
# "we are an on-site team" / "this is an office role": attendance stated without a number or a place
_ONSITE_HERE = re.compile(r"\bon[- ]site\b|\bonsite\b|\boffice[- ]based\b|\bsite[- ]based\b|"
                          r"\bin\s+the\s+office\b|\boffice\s+(?:role|position|job)\b", re.I)
_NUM_WORD = {"once": 1.0, "twice": 2.0}

# ---- frequency units ------------------------------------------------------------------------
# "N days a week / weekly" is a weekly pattern; "N days a month / monthly" is not - it has to be
# normalised to a week (and a couple of days a month is occasional travel, not office attendance).
# The connector ("a"/"per"/"each") is optional so the adverb forms ("2 days monthly") are read too.
_CONNECTOR = r"\s*(?:a|per|/|each)?\s*"
_WEEK_UNIT = r"(?:week|weeks|wk|weekly)"
_MONTH_UNIT = r"(?:month|months|monthly|mnth)"
_FORTNIGHT_UNIT = r"(?:fortnight|fortnights|fortnightly|two\s+weeks|2\s+weeks)"
_YEAR_UNIT = r"(?:year|years|yr|annum)"
_DAYS_WEEKLY = re.compile(_D + _CONNECTOR + _WEEK_UNIT + r"\b", re.I)
_DAYS_MONTHLY = re.compile(_D + _CONNECTOR + _MONTH_UNIT + r"\b", re.I)
_DAYS_FORTNIGHTLY = re.compile(_D + _CONNECTOR + _FORTNIGHT_UNIT + r"\b", re.I)
_DAYS_YEARLY = re.compile(_D + _CONNECTOR + _YEAR_UNIT + r"\b", re.I)
# "once a week" / "twice a week": a weekly pattern with no day word at all
_ONCE_WEEKLY = re.compile(r"\b(once|twice)\s*(?:a|per|/|each)\s*(?:week|wk)\b", re.I)
_MONTHLY_BARE = re.compile(r"\b(?:once|twice|\d{1,2})\s*(?:a|per|/|each)\s*(?:month|mnth)\b", re.I)
# a working arrangement (or a time word), never a town we can travel to: "least 3", "the office",
# "our site", "month", "a minimum of", "most weeks" ...
_NEVER_PLACE = re.compile(
    r"^(?:the|our|your|their|a|an|this|that|these|those|"
    r"least|most|minimum|maximum|max|min|approx\w*|about|around|over|under|up|to|and|or|of|"
    r"week|weeks|weekday|weekdays|weekend|weekends|weekly|"
    r"month|months|monthly|mnth|fortnight|fortnights|fortnightly|"
    r"day|days|daily|time|times|hour|hours|"
    r"office|offices|site|sites|onsite|on-site|home|remote|hybrid|head|hq|"
    r"anywhere|nationwide|flexible|full|part|per|each|"
    r"great\s+britain|britain|multiple\s+locations?|various(?:\s+locations?)?|"
    r"uk|united kingdom|england|scotland|wales|northern ireland)\b", re.I)
# countries, regions and arrangements that are never a place we can travel to. A location made
# only of these ("United Kingdom", "Remote, UK", "Multiple locations") is not a place at all.
_GENERIC_PLACES = frozenset({
    "uk", "u.k", "united kingdom", "great britain", "britain", "england", "scotland", "wales",
    "northern ireland", "remote", "nationwide", "national", "various", "various locations",
    "various location", "multiple locations", "multiple location", "anywhere", "flexible",
    "hybrid", "home", "wfh", "worldwide", "global", "europe", "emea", "onsite", "on-site",
})
# a place name is a real town, so it starts with a capital or a postcode (BS10, PL1 2AB)
_POSTCODE = re.compile(r"^[A-Z]{1,2}\d{1,2}[A-Z]?(?:\s*\d[A-Z]{2})?$", re.I)
# a UK postcode anywhere in a place string: "PL1 1AE", "PL11AE", "Bristol BS10" -> the area letters
_POSTCODE_AREA = re.compile(r"\b([A-Z]{1,2})\d{1,2}[A-Z]?(?:\s*\d[A-Z]{2})?\b", re.I)

_FULLY_REMOTE = re.compile(r"\b(?:fully|100%\s*|completely|entirely|permanently|totally|purely)\s*remote\b", re.I)
_REMOTE_ROLE = re.compile(r"\bremote[-\s]?(?:first|role|position|job|working|work|based)\b|\bwork(?:ing)?\s+from\s+home\b|"
                          r"\bwfh\b|\bhome[-\s]?based\b|\btelecommut\w+\b", re.I)
_HYBRID = re.compile(r"\bhybrid\b|\b(?:part|some|split)[-\s]?(?:time\s+)?remote\b", re.I)
_OCCASIONAL = re.compile(r"\boccasional\w*\b|\bvery\s+rare\w*\b|\bthe\s+odd\s+(?:day|visit|trip)\b|"
                         r"\bad[-\s]?hoc\s+(?:travel|visits?|days?)\b|\binfrequent\w*\b|"
                         r"\ba\s+couple\s+of\s+(?:days?|times?)\b|\bnow\s+and\s+then\b", re.I)
_TRAVEL = re.compile(r"\btravel\w*\b|\bvisits?\b|\bmeet(?:ings?)?\s+in\s+person\b|\baway\s+days?\b|\bclient\s+site\b", re.I)
_FULL_TIME_OFFICE = re.compile(r"\bfull[-\s]?time\s+(?:in|at|office|onsite|on[- ]site)\b|\b5\s*days?\s*(?:a|per)\s*week\b|"
                               r"\bfive\s+days?\s+(?:a|per)\s+week\b|\bmon(?:day)?\s*(?:-|\u2013|to)\s*fri(?:day)?\b", re.I)
_LOCATION_QUALIFIER = re.compile(r"\(([^)]{2,40})\)")
# a "place" that is really a working arrangement, not a town we can travel to
_REMOTE_PLACE_WORD = re.compile(r"^(?:remote|hybrid|home|wfh|anywhere|uk|united kingdom|nationwide|"
                                r"england|scotland|wales|flexible)\b|\b(?:remote|home|wfh|anywhere|uk|nationwide)\b", re.I)

_QUOTE_FIX = {0x2018: "'", 0x2019: "'", 0x201c: '"', 0x201d: '"', 0x2013: "-", 0x2014: "-"}


def _plain(text) -> str:
    """Normalise curly quotes/dashes and whitespace so the patterns see one shape of text."""
    s = str(text or "").translate(_QUOTE_FIX)
    s = s.replace("\u00a0", " ")
    s = s.replace("\r", "\n")
    return re.sub(r"[ \t]+", " ", s)


def _dedupe(items):
    out, seen = [], set()
    for x in items:
        k = re.sub(r"\s+", " ", str(x or "")).strip(" ,.;:-")
        if not k:
            continue
        k = k[:60]
        if k.lower() not in seen:
            seen.add(k.lower())
            out.append(k)
    return out


# ---- which workstyle does the text describe? ----------------------------------------------------
def _remote_only(text: str) -> bool:
    """True only when the advert says it IS remote (never when it merely mentions the word)."""
    if _FULLY_REMOTE.search(text):
        return True
    t = text.lower()
    if re.search(r"\bhybrid\b", t):
        return False
    if re.search(r"\bremote\b", t) and not re.search(r"\b(?:not|no|non)[-\s]?remote\b", t):
        return True
    return bool(_REMOTE_ROLE.search(text))


def _has_hybrid(text: str) -> bool:
    return bool(_HYBRID.search(text))


def location_is_remote(location) -> bool:
    """'Remote, UK' means the role is done remotely even if the advert mentions an office."""
    loc = _plain(location)
    if not loc:
        return False
    if re.search(r"\bremote\b", loc, re.I):
        return True
    for hit in _LOCATION_QUALIFIER.findall(loc):
        if re.search(r"\bremote\b|\bwork\s+from\s+home\b|\bwfh\b", hit, re.I):
            return True
    return False


# ---- place parsing ------------------------------------------------------------------------------
def _looks_like_place(s, known=None) -> bool:
    """True when the first word could be a town: capitalised, a known commute town, or a postcode.

    A parsed "place" must look like a place name. Words that are arrangements or quantities
    ("least", "most", "minimum", "month", "week", "office", "site", "the", "our") are never
    places, so a fragment like "least 3 days a week" is rejected and the caller falls back to the
    job's own location."""
    words = str(s or "").split()
    if not words:
        return False
    first = words[0].strip(" ,.;:-(){}[]'\"")
    if not first or not re.match(r"[A-Za-z]", first):
        return False
    if _NEVER_PLACE.match(first):
        return False
    if _POSTCODE.match(first):
        return True
    if first[0].isupper():
        return True
    return bool(known and _matches(first, known))


def _clean_place(fragment, known=None) -> str:
    """Trim a phrase captured after 'in'/'at' down to the town, or '' if it isn't one.

    People write "in Cheltenham office", "in our Bristol office", "in the Warwick office" and
    "in Bristol, England, UK": cut at the first lower-case word (which is never part of a town
    name) and at the first comma, then reject the generic words that are not places. A fragment
    whose first word is not a place-like name ("least 3", "month", "a minimum of") is rejected
    outright, so the caller can fall back to the job's location instead of inventing a town."""
    s = _plain(fragment).strip()
    s = re.sub(r"^(?:the|our|your|their|a|an)\s+", "", s, flags=re.I).strip()
    s = re.split(r"[,\n;]", s, 1)[0]
    s = re.split(r"\s+(?=[a-z])", s, 1)[0]
    s = re.sub(r"(?:-based)$", "", s.strip()).strip(" ,.;:-(){}[]")
    if len(s) < 3 or len(s) > 40 or not re.match(r"[A-Za-z]", s):
        return ""
    if _NEVER_PLACE.match(s):
        return ""
    if not _looks_like_place(s, known):
        return ""
    return s


def _is_generic_place(text) -> bool:
    """True when the text names only country/region/arrangement words, never a place.

    "United Kingdom", "UK", "England", "Great Britain", "Scotland", "Wales", "Remote",
    "Nationwide", "Various" and "Multiple locations" are not places: a job whose only location is
    one of these has no place to judge, so it stays unknown and is never too_far."""
    parts = [re.sub(r"\s+", " ", p).strip().strip(".").lower()
             for p in re.split(r"[,/|]", str(text or "")) if p.strip()]
    return bool(parts) and all(p in _GENERIC_PLACES for p in parts)


def postcode_area(text) -> str:
    """The area letters of a UK postcode in `text` ("PL1 1AE" -> "PL", "Bristol BS10" -> "BS").

    '' when the text names no postcode at all (a town, a country, an empty location)."""
    m = _POSTCODE_AREA.search(_plain(text))
    return m.group(1).upper() if m else ""


def _n_from_group(value):
    v = str(value or "").strip().lower()
    if v in _NUM_WORD:
        return _NUM_WORD[v]
    if v in _WORD_NUM:
        return _WORD_NUM[v]
    try:
        return float(v)
    except ValueError:
        return None


def _places_from_date_patterns(text: str, known=None):
    """(days per week, [places]) from monthly / fortnightly / yearly "N days ... in <place>".

    Weekly phrasings are deliberately not read here: the weekly branch of `office_days` applies the
    "from home" and office-word guards, and returning early here would skip them. Monthly days are
    normalised to a week, so "2 days a month" is ~0.46 days/week (occasional), not 2 days/week."""
    days, places = 0.0, []
    for rx, factor in ((_DAYS_MONTHLY, 1.0 / DAYS_PER_MONTH),
                       (_DAYS_FORTNIGHTLY, 0.5),
                       (_DAYS_YEARLY, 1.0 / 52.0)):
        for m in rx.finditer(text):
            n = _n_from_group(m.group(1))
            if n is None:
                continue
            days = max(days, min(n * factor, 7.0))
            tail = text[m.end():m.end() + 60]
            pm = re.match(r"\s*(?:in|at|from|based\s+in|on[- ]?site\s+in)\s+([^,.;:()\n]{2,40})", tail, re.I)
            if pm:
                p = _clean_place(pm.group(1), known)
                if p:
                    places.append(p)
    return days, places


def _office_attendance(text: str) -> bool:
    """True when the text ties the role to an office/site (not just the word "office" in a title)."""
    return bool(re.search(r"\b(?:in|at|to)\s+(?:the\s+)?(?:office|onsite|on-site)\b|"
                          r"\boffice[- ]based\b|\bsite[- ]based\b|\bonsite\b|\bon[- ]site\b|"
                          r"\boffice\s+(?:days?|attendance)\b", text, re.I))


def _home_based(text: str) -> bool:
    """'work from home' / 'home-based': the days belong at home, not at an office."""
    return bool(re.search(r"\bwork(?:ing)?\s+from\s+home\b|\bwfh\b|\bhome[-\s]?based\b|"
                          r"\bfrom\s+home\b|\bat\s+home\b", text, re.I))


def _mentions_known_place(text: str, known) -> bool:
    """True when the advert text itself names one of the person's commutable towns."""
    low = text.lower()
    for e in known or []:
        if len(e) >= 3 and e in low:
            return True
    return False


def office_days(text, known_places=None) -> tuple:
    """(days per week | None, places[]) parsed from advert text. None when unclear - never guessed.

    A number with no place ("3 days in the office") returns (n, []) so the caller can fall back to
    the location field. A bare "2 days a week" is only read as office days when the advert also ties
    it to a place (an office word, or one of `known_places`, normally the commutable list) - so a
    remote advert that just mentions "days" is never mistaken for a commute. Vague text -> None."""
    t = _plain(text)
    if not t.strip():
        return None, []
    lower = t.lower()
    places = []
    monthly, dplaces = _places_from_date_patterns(t, known_places)
    places += dplaces
    if monthly:
        return round(min(monthly, 7.0), 2), _dedupe(places)
    if _MONTHLY_BARE.search(lower) or _OCCASIONAL.search(lower):
        # "once a month", "occasional travel": real attendance, but not a weekly office pattern
        return None, _dedupe(places)

    # a stated number of days, most specific phrasing first
    weekly = None
    m = _DAYS_IN.search(t)
    if m:
        weekly = _n_from_group(m.group(1))
        p = _clean_place(m.group(2), known_places)
        if p:
            places.append(p)
    if weekly is None:
        m = _DAYS_IN_OFFICE.search(t)
        if m:
            weekly = _n_from_group(m.group(1))
    if weekly is None:
        m = _WORD_DAYS_IN.search(t)
        if m:
            weekly = _n_from_group(m.group(1))
            p = _clean_place(m.group(2), known_places)
            if p:
                places.append(p)
    if weekly is None:
        m = _WORD_DAYS_BARE.search(t)
        if m:
            weekly = _n_from_group(m.group(1))
    if weekly is None:
        m = _DAYS_IN_PARENS.search(t)
        if m and m.group(2):
            weekly = _n_from_group(m.group(1))
    if weekly is None:
        # "3 days weekly in Bristol" / "3 days a week in Bristol": the place sits after the unit
        m = _DAYS_WEEKLY.search(t)
        if m:
            weekly = _n_from_group(m.group(1))
            pm = re.match(r"\s*(?:in|at|from|based\s+in)\s+([^,.;:()\n]{2,40})", t[m.end():m.end() + 60], re.I)
            if pm:
                p = _clean_place(pm.group(1), known_places)
                if p:
                    places.append(p)
    if weekly is None:
        # "once a week in Bristol": a weekly pattern with no day word, so the place can be read
        m = _ONCE_WEEKLY.search(t)
        if m:
            weekly = _n_from_group(m.group(1))
            pm = re.match(r"\s*(?:in|at|from|based\s+in)\s+([^,.;:()\n]{2,40})", t[m.end():m.end() + 60], re.I)
            if pm:
                p = _clean_place(pm.group(1), known_places)
                if p:
                    places.append(p)
    if weekly is None:
        m = _DAYS_OFFICE_ORDER.search(t) or _OFFICE_DAYS_ORDER.search(t)
        if m:
            m2 = re.search(_D, m.group(0), re.I)
            weekly = _n_from_group(m2.group(1)) if m2 else None
    if weekly is not None:
        office_here = (places or _office_attendance(t) or _mentions_known_place(t, known_places)
                       or re.search(r"\boffice\b", t, re.I))
        if _home_based(t) or not office_here:
            # "3 days a week from home", or a bare "3 days a week" with no office anywhere:
            # too vague or plainly not an office pattern - the caller must not guess
            return None, []
        return round(min(weekly, 7.0), 2), _dedupe(places)

    # "office-based in Leeds" / "on-site in Leeds" - no number means the full week
    m = _OFFICE_BASED_IN.search(t)
    if m:
        p = _clean_place(m.group(1), known_places)
        if p:
            return ONSITE_DAYS, [p]
    if _FULL_TIME_OFFICE.search(t) or _ONSITE_HERE.search(t):
        return ONSITE_DAYS, []
    return None, []


def _extract_place(text: str, known=None) -> str:
    """A named place from the advert text, or '' (the caller decides whether to use the location).

    Only a real place name is returned: "working in the office at least 3 days a week" yields ''
    (not "least 3"), so the caller falls back to the job's own location field."""
    t = _plain(text)
    m = _OFFICE_BASED_IN.search(t)
    if m:
        p = _clean_place(m.group(1), known)
        if p:
            return p
    for m in _DAYS_IN.finditer(t):
        p = _clean_place(m.group(2), known)
        if p:
            return p
    m = _WORD_DAYS_IN.search(t)
    if m:
        p = _clean_place(m.group(2), known)
        if p:
            return p
    _, dplaces = _places_from_date_patterns(t, known)
    if dplaces:
        return dplaces[0]
    for m in re.finditer(r"\b(?:travel|commut\w+|trips?|visits?)\s+to\s+" + _PLACE_CAP, t, re.I):
        p = _clean_place(m.group(1), known)
        if p:
            return p
    return ""


# ---- preference matching ------------------------------------------------------------------------
def _norm_list(values):
    out = []
    for v in values or []:
        s = re.sub(r"\s+", " ", str(v or "")).strip().lower()
        if s:
            out.append(s)
    return out


def _matches(place, entries) -> bool:
    p = str(place or "").strip().lower()
    if len(p) < 3:
        return False
    for e in entries:
        if len(e) < 3:
            continue
        if e in p or p in e:
            return True
    return False


def commutable_places(prefs) -> list:
    """The person's commutable towns plus their search town, lowercased."""
    loc = (prefs or {}).get("location") or {}
    return _norm_list(list(loc.get("commutable") or []) + [loc.get("search_town")])


def _norm_area(value) -> str:
    """Normalise one commutable-postcode entry to its area letters ("pl1 1ae" -> "PL", "PL" -> "PL")."""
    s = str(value or "").strip()
    area = postcode_area(s)
    if area:
        return area
    m = re.match(r"^([A-Za-z]{1,2})\b", s)
    return m.group(1).upper() if m else ""


def commutable_postcodes(prefs) -> list:
    """The postcode areas the person will commute into, e.g. ["PL", "TQ"].

    location.commutable_postcodes wins when it is set (an entry may be an area or a full postcode).
    Otherwise the default is derived from location.search_postcode alone ("EX4 1AA" -> ["EX"]), so
    other postcode areas stay outside unless listed. No postcode and no list -> [] (towns still match)."""
    loc = (prefs or {}).get("location") or {}
    explicit = loc.get("commutable_postcodes")
    areas = [_norm_area(v) for v in explicit] if explicit else [postcode_area(loc.get("search_postcode"))]
    out = []
    for a in areas:
        if a and a not in out:
            out.append(a)
    return out


def known_place(place, prefs) -> bool:
    """True only when we can positively say the place is one the person can reach.

    A postcode is judged on its AREA ("PL1 1AE" -> PL) against location.commutable_postcodes;
    every other place is matched against the commutable town list."""
    p = str(place or "").strip()
    if not p:
        return False
    area = postcode_area(p)
    if area and area in commutable_postcodes(prefs):
        return True
    return _matches(p, commutable_places(prefs))


def enabled(prefs) -> bool:
    """The check is on by default; preferences location.commute_check = false switches it off."""
    loc = (prefs or {}).get("location") or {}
    val = loc.get("commute_check")
    if val is None:
        return True
    if isinstance(val, str):
        return val.strip().lower() not in ("0", "false", "off", "no", "")
    return bool(val)


# ---- verdict -----------------------------------------------------------------------------------
def verdict_key(verdict) -> str:
    return verdict if verdict in VERDICTS else "unknown"


def days_text(days, monthly=False) -> str:
    if not days:
        return ""
    n = f"{days:g}"
    return n + (" day/month" if monthly else (" day/week" if days == 1 else " days/week"))


def classify(job, prefs=None, office_text=None) -> dict:
    """Classify one advert. Returns {"verdict", "days", "place", "reason", "days_text", "monthly",
    "remote_only", "hybrid"} - and "unknown" whenever the text doesn't actually say.

    `office_text` (title + description) can be given when the caller has already built it; the
    location is always taken from the job. The job title is used for the remote/hybrid words but an
    office word in a title alone ("Office Administrator") never counts as stated office days."""
    if prefs is None:
        from . import score
        prefs = score.load_prefs()
    job = job or {}
    loc = (prefs or {}).get("location") or {}
    relocate = bool(loc.get("relocate"))
    hybrid_ok = loc.get("hybrid_ok", True)
    remote_ok = loc.get("remote_ok", True)

    location = _plain(job.get("location"))
    office_text = (_plain(office_text) if office_text is not None
                   else _plain(" ".join(str(job.get(k) or "") for k in ("title", "description"))))
    text = _plain(" ".join([office_text, location]).strip())
    commutable = commutable_places(prefs)
    days, places = office_days(office_text, known_places=commutable)
    # The advert's own place only when it named a real one; otherwise the job's location is the
    # only place we know, and a rule that can't name a place must never decide "too far". A
    # country/region-only location ("United Kingdom", "Remote, UK") is no place at all.
    advert_place = _extract_place(office_text, known=commutable)
    location_place = "" if _is_generic_place(location) else location
    place = advert_place or location_place
    remote_only = _remote_only(text) or location_is_remote(location)
    hybrid = _has_hybrid(text) or str(job.get("remote") or "").lower() == "hybrid"
    recurring = bool(_MONTHLY_BARE.search(text) or _DAYS_MONTHLY.search(text) or _DAYS_FORTNIGHTLY.search(text)
                     or _DAYS_YEARLY.search(text))
    monthly = bool(recurring or _OCCASIONAL.search(text))
    occasional_signal = bool(_OCCASIONAL.search(text))
    travel = bool(_TRAVEL.search(text) or _OCCASIONAL.search(text))
    dtext = days_text(days, monthly)
    reachable = known_place(place, prefs)
    location_local = bool(location_place and known_place(location_place, prefs))
    if location_local:
        # report the place the verdict rests on: a reachable advert place, else the location
        place = advert_place if (advert_place and reachable) else location_place

    out = {"verdict": "unknown", "days": days, "place": place, "reason": "",
           "days_text": dtext, "monthly": monthly, "remote_only": remote_only, "hybrid": hybrid}
    if relocate:
        out.update(verdict="remote" if remote_only else "reachable",
                   reason="you are open to relocating, so the commute is not a blocker")
        return out
    if remote_only and not remote_ok:
        out.update(verdict="too_far", reason="remote, but you have remote roles switched off")
        return out
    if not remote_only and not hybrid_ok and hybrid:
        out.update(verdict="too_far",
                   reason="hybrid role, but you have hybrid switched off"
                          + (f" ({dtext} in {place})" if dtext and place else ""))
        return out

    # The job's own location field is the structured source of truth: when it names a place on the
    # commutable list (town or postcode area), the role is local even if the advert text mentions
    # another office - "Rail Senior Quantity Surveyor", location Exeter, "5 days a week in
    # Wiltshire" is local. Explicit switches above still win.
    if not remote_only and location_local:
        out.update(verdict="local", reason=f"the job is in {location}, inside your commute")
        return out

    # occasional travel: real attendance, but rare enough to plan around. This is checked before
    # "remote" because a remote advert that names rare travel is still an occasional trip.
    if (days is None or days < OCCASIONAL_MAX) and (occasional_signal or travel or recurring):
        where = "" if (not place or _REMOTE_PLACE_WORD.search(place)) else f" to {place}"
        out.update(verdict="occasional", days=days,
                   reason=f"remote/hybrid with occasional travel{where}"
                          + (f" ({dtext})" if dtext else "")
                          + " - rare enough to plan around")
        return out

    if remote_only:
        source = "the advert is remote-only" if text else "the location says remote"
        out.update(verdict="remote", reason=source + "; no office days to attend")
        return out

    if days is None:
        if hybrid or _OFFICE_BASED.search(text):
            if reachable:
                out.update(verdict="local", reason=f"hybrid role in {place}, inside your commute")
                return out
            if place and location and _matches(location, commutable_places(prefs)):
                out.update(verdict="local", reason=f"hybrid role in {location}, inside your commute")
                return out
            out.update(verdict="reachable",
                       reason=f"hybrid role in {place or 'an unnamed place'} - office days not stated")
            return out
        if place and reachable:
            out.update(verdict="local", reason=f"based in {place}, inside your commute")
            return out
        out.update(verdict="unknown", reason="no office days or place clear enough to judge")
        return out

    if days < OCCASIONAL_MAX:
        where = f" to {place}" if place else ""
        out.update(verdict="occasional", reason=f"{dtext} of travel{where} - rare enough to plan around")
        return out

    if reachable:
        out.update(verdict="local",
                   reason=f"{dtext} in {place}, inside your commute" if place
                   else f"{dtext} at your local office")
        return out
    if not place:
        # days stated, but no town anywhere: in doubt, so never "too far"
        out.update(verdict="unknown",
                   reason=f"{dtext} stated, but no place clear enough to judge")
        return out
    out.update(verdict="too_far",
               reason=f"{dtext} in {place} - outside your commute and you are not relocating")
    return out


def flag_text(result) -> str:
    """The board/flag wording for a too-far verdict, e.g. 'office days too far (2 days/week in Birmingham)'."""
    r = result or {}
    n = r.get("days")
    place = r.get("place") or "an unnamed office"
    if n:
        n_txt = f"{n:g} day/week" if n == 1 else f"{n:g} days/week"
    else:
        n_txt = "regular office days"
    return f"office days too far ({n_txt} in {place})"


# ---- board helpers ------------------------------------------------------------------------------
def job_rows(conn, limit=None, job_id=None) -> list:
    """Open, non-duplicate roles - the same set the board shows, likelihood first."""
    if job_id:
        rows = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE excluded=0 AND duplicate_of IS NULL "
            "AND coalesce(status,'new') NOT IN ('applied','rejected','skipped','closed','dead','nolink','flagged','removed') "
            "ORDER BY score DESC, coalesce(first_seen,'') DESC").fetchall()
    out = [dict(r) for r in rows]
    if out:
        try:
            from . import score
            reads = None
            try:
                from . import advert_read
                states = advert_read.read_states(conn, [j["job_id"] for j in out])
                reads = {j["job_id"]: (state if state != "read" or score.advert_is_read(j) else "pending")
                         for j in out for state in [states.get(j["job_id"])]}
            except Exception:
                pass
            out = score.decorate_jobs(out, conn=conn, reads=reads)
        except Exception:
            pass
    return out[:limit] if limit else out


def classify_board(conn=None, prefs=None, limit=None, job_id=None) -> list:
    """[{job..., "verdict", "days", "place", "reason"}] for the open board."""
    from . import score
    prefs = prefs or score.load_prefs()
    if conn is None:
        from . import advert_read
        conn = advert_read.conn()
    return [dict(j, **classify(j, prefs)) for j in job_rows(conn, limit=limit, job_id=job_id)]


def counts(rows, prefs=None) -> dict:
    out = {v: 0 for v in VERDICTS}
    for r in rows:
        out[verdict_key(r.get("verdict"))] = out.get(verdict_key(r.get("verdict")), 0) + 1
    return out
