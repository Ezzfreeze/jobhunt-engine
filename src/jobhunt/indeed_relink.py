"""Repair Indeed alert rows whose saved URLs do not identify an advert.

Uses only messages from the person's existing read-only alert folder; no Indeed API/page
requests. A dry-run plan is the default and changes nothing.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

from . import imap_alerts


def _job_key(url: str) -> str | None:
    try:
        return (parse_qs(urlsplit(str(url or "")).query).get("jk") or [None])[0]
    except ValueError:
        return None


def _is_alert_search(url: str) -> bool:
    value = str(url or "").lower()
    return any(marker in value for marker in ("indeed.com/jobs", "indeed.co.uk/jobs", "indeed.com/search"))


def _title_key(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def relink(prefs=None, *, dry_run=True, c=None, messages=None) -> dict:
    prefs = prefs or {}
    own = c is None
    if own:
        from . import db
        c = db.init_db()
    try:
        candidates = c.execute("SELECT job_id,title,company,url FROM jobs WHERE "
                                "lower(coalesce(url,'')) LIKE '%indeed.com%' OR lower(coalesce(url,'')) LIKE '%indeed.co.uk%'").fetchall()
        candidates = [row for row in candidates if _is_alert_search(row["url"])]
        if messages is None:
            messages = imap_alerts.fetch(prefs)
        parsed = [job for job in imap_alerts.parse_all(messages) if job.get("source") == "indeed-alert"]
        by_key = {}
        for job in parsed:
            key = _job_key(job.get("url"))
            if key:
                by_key.setdefault(key.casefold(), job)
        by_title = {}
        for job in parsed:
            by_title.setdefault(_title_key(job.get("title")), []).append(job)
        plans = []
        for row in candidates:
            match = None
            old_key = _job_key(row["url"])
            if old_key:
                match = by_key.get(old_key.casefold())
            if match is None:
                matches = by_title.get(_title_key(row["title"]), [])
                company = str(row["company"] or "").casefold()
                company_matches = [job for job in matches
                                   if company and company in str(job.get("company") or "").casefold()]
                if len(company_matches) == 1:
                    match = company_matches[0]
                elif len(matches) == 1:
                    match = matches[0]
            if match and match["url"] != row["url"]:
                plans.append((row["job_id"], row["url"], match["url"], row["title"]))
        if not dry_run:
            for jid, _old, new, _title in plans:
                c.execute("UPDATE jobs SET url=? WHERE job_id=?", (new, jid))
            c.commit()
        return {"relinked": len(plans), "written": not dry_run,
                "items": [{"job_id": jid, "title": title, "old_url": old, "new_url": new}
                          for jid, old, new, title in plans]}
    finally:
        if own:
            c.close()
