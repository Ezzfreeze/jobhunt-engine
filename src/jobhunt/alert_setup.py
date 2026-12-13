#!/usr/bin/env python3
"""Low-friction job-alert setup: pre-filled search links + a narrow Gmail filters export.

Every UK job board lets you save a search as a free email alert, but finding the right page and
filling in the same keywords/location/radius eight times is fiddly. This module turns the person's
own preferences.json into ready-to-open links (see :func:`links`) and a Gmail filters export
(:func:`gmail_filters_xml`) that files the alert mail under a label.

Two rules matter:

* The Gmail export contains ONLY narrow, alert-only rules: the person's own ``+jobalerts`` address
  and senders we know send nothing but alerts (jobs.ac.uk). We never emit a broad
  ``from:<site domain>`` rule, because that would hide real application replies too.
* Unknown sender addresses stay ``None`` - a guess here can silently file a recruiter's reply.

No network here: this module only builds strings.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus

ATOM_NS = "http://www.w3.org/2005/Atom"
APPS_NS = "http://schemas.google.com/apps/2006"
DEFAULT_LABEL = "JobHunt/Alerts"


# name, alert-page URL, local search template, remote template (or None), how-to, max alerts,
# known alert senders (or None), whether those senders are alert-only, alert-only subject hint
SITES = [
    {
        "name": "Civil Service Jobs",
        "url": "https://www.civilservicejobs.service.gov.uk/csr/index.cgi?pageaction=search",
        "template": ("https://www.civilservicejobs.service.gov.uk/csr/index.cgi"
                     "?pageaction=search&search_text={kw}&location={loc}"),
        "remote_template": None,
        "howto": "Search, sign in, then choose 'Save this search' to email you new matches.",
        "max_alerts": None,
        "senders": ["noreply@civilservicejobs.service.gov.uk"],
        "alert_only": False,
        "subject_hint": None,
    },
    {
        "name": "Totaljobs",
        "url": "https://www.totaljobs.com/",
        "template": "https://www.totaljobs.com/jobs/{kw_slug}/in-{loc_slug}?radius={r}",
        "remote_template": "https://www.totaljobs.com/jobs/{kw_slug}/remote",
        "howto": "Search, then press 'Create alert'.",
        "max_alerts": 3,
        "senders": ["alerts@mail.totaljobs.com"],
        "alert_only": False,
        "subject_hint": None,
    },
    {
        "name": "CV-Library",
        "url": "https://www.cv-library.co.uk/",
        "template": "https://www.cv-library.co.uk/{kw_slug}-jobs-in-{loc_slug}?distance={r}",
        "remote_template": "https://www.cv-library.co.uk/{kw_slug}-jobs-remote",
        "howto": "Search, then press 'Create alert'.",
        "max_alerts": None,
        "senders": ["jobalerts@cv-library.co.uk"],
        "alert_only": False,
        "subject_hint": None,
    },
    {
        "name": "CharityJob",
        "url": "https://www.charityjob.co.uk/jobs",
        "template": "https://www.charityjob.co.uk/jobs?keywords={kw}&location={loc}&radius={r}",
        "remote_template": "https://www.charityjob.co.uk/jobs?keywords={kw}&remote=1",
        "howto": "Search, then press 'Create alert'.",
        "max_alerts": None,
        "senders": ["jobs@charityjob.co.uk"],
        "alert_only": False,
        "subject_hint": None,
    },
    {
        "name": "jobs.ac.uk",
        "url": "https://www.jobs.ac.uk/",
        "template": "https://www.jobs.ac.uk/search/?keywords={kw}&location={loc}",
        "remote_template": "https://www.jobs.ac.uk/search/?keywords={kw}&remote=1",
        "howto": "Search, then set up 'jobs by email' for the search.",
        "max_alerts": 5,
        "senders": ["jobsbyemail@jbe.jobs.ac.uk"],
        "alert_only": True,
        "subject_hint": "jobs by email",
    },
    {
        "name": "Indeed",
        "url": "https://uk.indeed.com/",
        "template": "https://uk.indeed.com/jobs?q={kw}&l={loc}&radius={r}",
        "remote_template": "https://uk.indeed.com/jobs?q={kw}&l=Remote&radius={r}",
        "howto": "Search, then press 'Create alert' (sign in first).",
        "max_alerts": None,
        "senders": None,
        "alert_only": False,
        "subject_hint": None,
    },
    {
        "name": "LinkedIn",
        "url": "https://www.linkedin.com/jobs/",
        "template": "https://www.linkedin.com/jobs/search/?keywords={kw}&location={loc}&distance={r}",
        "remote_template": "https://www.linkedin.com/jobs/search/?keywords={kw}&location=United%20Kingdom&f_WT=2",
        "howto": "Search, then switch on 'Set alert' (sign in first).",
        "max_alerts": None,
        "senders": None,
        "alert_only": False,
        "subject_hint": None,
    },
    {
        "name": "Reed",
        "url": "https://www.reed.co.uk/",
        "template": "https://www.reed.co.uk/jobs/{kw_slug}-jobs-in-{loc_slug}?radius={r}",
        "remote_template": "https://www.reed.co.uk/jobs/{kw_slug}-jobs?remote=true",
        "howto": "Search, then press 'Create alert'.",
        "max_alerts": None,
        "senders": None,
        "alert_only": False,
        "subject_hint": None,
    },
]

MAX_TITLES = 3
DEFAULT_RADIUS = 25


def site(name):
    """The site entry with this display name (case-insensitive), or None."""
    low = (name or "").strip().lower()
    for s in SITES:
        if s["name"].lower() == low:
            return s
    return None


def _slug(text):
    """'Business Analyst (remote)' -> 'business-analyst'."""
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")


def _fill(template, title, town, radius):
    """Put the keyword/location/radius into a site's URL template, tidying an empty location."""
    url = template.format(kw=quote_plus(title), loc=quote_plus(town), r=radius,
                          kw_slug=_slug(title), loc_slug=_slug(town))
    if not town:
        # Templates like .../{kw}/in-{loc}-jobs read badly with no town: drop the empty segment.
        url = url.replace("-in-?", "?").replace("-in-", "").replace("location=&", "")
    return url


def _prefs_values(prefs):
    """(titles, town, radius) from preferences.json, with sane fallbacks."""
    prefs = prefs or {}
    loc = prefs.get("location") or {}
    town = str(loc.get("search_town") or "").strip()
    try:
        radius = int(loc.get("search_radius_miles") or DEFAULT_RADIUS)
    except (TypeError, ValueError):
        radius = DEFAULT_RADIUS
    raw = ((prefs.get("tracks") or {}).get("dream") or {}).get("titles") or []
    titles = [str(t).strip() for t in raw if str(t).strip()][:MAX_TITLES]
    return titles, town, radius


def links(prefs):
    """One link per site per main-track title, plus a remote variant where the site supports it.

    Returns ``[{"site", "query", "url", "remote"}]``: ``query`` is the job title searched for,
    ``remote`` is True for the UK-wide remote variant. At most ``MAX_TITLES`` titles are used.
    """
    titles, town, radius = _prefs_values(prefs)
    out = []
    for s in SITES:
        for title in titles:
            out.append({"site": s["name"], "query": title,
                        "url": _fill(s["template"], title, town, radius), "remote": False})
        if s.get("remote_template"):
            for title in titles:
                out.append({"site": s["name"], "query": title,
                            "url": _fill(s["remote_template"], title, town, radius), "remote": True})
    return out


def links_by_site(prefs):
    """``links(prefs)`` grouped in SITES order: ``[{"site": <site dict>, "links": [...]}]``."""
    every = links(prefs)
    out = []
    for s in SITES:
        mine = [l for l in every if l["site"] == s["name"]]
        if mine:
            out.append({"site": s, "links": mine})
    return out


def alert_only_senders():
    """(site, sender) for senders known to carry alerts only - the only from: rules we emit."""
    out = []
    for s in SITES:
        if s.get("alert_only"):
            for sender in (s.get("senders") or []):
                out.append((s["name"], sender))
    return out


def _property(entry, name, value):
    ET.SubElement(entry, "{%s}property" % APPS_NS, {"name": name, "value": value})


def _filter_entry(feed, props):
    entry = ET.SubElement(feed, "{%s}entry" % ATOM_NS)
    ET.SubElement(entry, "{%s}category" % ATOM_NS, {"term": "filter"})
    for name, value in props:
        _property(entry, name, value)


def gmail_filters_xml(prefs, label=DEFAULT_LABEL):
    """A Gmail filters export (Atom XML) that files the person's alert mail under ``label``.

    Import it in Gmail: Settings > Filters and Blocked Addresses > Import filters. Only narrow
    rules are emitted - the person's own ``+jobalerts`` address (prefs ``alerts.plus_address``)
    and the alert-only senders in SITES. No broad ``from:<site domain>`` rules.
    """
    prefs = prefs or {}
    label = label or DEFAULT_LABEL
    ET.register_namespace("", ATOM_NS)
    ET.register_namespace("apps", APPS_NS)
    feed = ET.Element("{%s}feed" % ATOM_NS)
    ET.SubElement(feed, "{%s}title" % ATOM_NS).text = "Legwork job-alert filters"
    base = [("label", label), ("shouldArchive", "true"), ("shouldNeverSpam", "true")]

    plus = str((prefs.get("alerts") or {}).get("plus_address") or "").strip()
    if plus:
        _filter_entry(feed, [("to", plus)] + base)
    for _site_name, sender in alert_only_senders():
        _filter_entry(feed, [("from", sender)] + base)

    body = ET.tostring(feed, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n"
