"""Detect and manage suspicious job adverts using explainable local signals."""
from __future__ import annotations

import html
import json
import re
import urllib.parse

DEFAULT_POSTERS = ("cv-bridge",)
ATS_HOSTS = (
    "myworkdayjobs.com", "greenhouse.io", "lever.co", "ashbyhq.com", "teamtailor.com",
    "successfactors.com", "oraclecloud.com", "workable.com", "peoplehr.net", "peoplehr.com",
    "icims.com", "smartrecruiters.com", "jobvite.com", "tal.net", "nhsjobs.com", "civilservicejobs.service.gov.uk",
)


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower().strip(".")
    except ValueError:
        return ""


def _same_domain(a: str, b: str) -> bool:
    return bool(a and b and (a == b or a.endswith("." + b) or b.endswith("." + a)))


def _signup_url(url: str) -> bool:
    text = urllib.parse.unquote(str(url or "")).lower()
    return bool(re.search(r"account|sign[-_ ]?up|register|create[-_ ]?(?:an?[-_ ]?)?account|join", text))


def apply_url_from_fetched(job: dict, fetched) -> str | None:
    """Extract a visible apply link from already-fetched page text/HTML without following it."""
    note = str(getattr(fetched, "note", "") or "")
    match = re.search(r"(?:^|[;\s])apply=([^;\s]+)", note)
    if match:
        target = urllib.parse.urljoin(str(getattr(fetched, "final_url", "") or job.get("url") or ""),
                                      urllib.parse.unquote(match.group(1)))
        source_host, target_host = _host(job.get("url")), _host(target)
        if target_host == "linkedin.com" or target_host.endswith(".linkedin.com"):
            return None
        if source_host.endswith("adzuna.co.uk") or source_host.endswith("adzuna.com"):
            return target
    raw = str(getattr(fetched, "raw_html", "") or "")
    for anchor in re.finditer(r"<a\b([^>]*)>(.*?)</a\s*>", raw, re.I | re.S):
        href = re.search(r"\bhref\s*=\s*(['\"])(.*?)\1", anchor.group(1), re.I | re.S)
        label = re.sub(r"<[^>]*>", " ", anchor.group(2))
        if href and re.search(r"apply|application", label + " " + href.group(2), re.I):
            target = urllib.parse.urljoin(str(getattr(fetched, "final_url", "") or job.get("url") or ""),
                                          html.unescape(href.group(2)))
            source_host, target_host = _host(job.get("url")), _host(target)
            if target_host == "linkedin.com" or target_host.endswith(".linkedin.com"):
                continue
            if source_host.endswith("adzuna.co.uk") or source_host.endswith("adzuna.com"):
                return target
    return None


def evaluate(job: dict, advert_text: str, apply_url: str | None = None, prefs: dict | None = None) -> dict:
    """Return ``ok|check|suspicious`` plus short, attributable evidence records."""
    prefs = prefs or {}
    scoring = prefs.get("scoring") or {}
    configured = scoring.get("suspicious_posters") or DEFAULT_POSTERS
    company = str(job.get("company") or "").strip()
    text = re.sub(r"\s+", " ", html.unescape(str(advert_text or "")))
    low_company, low_text = company.casefold(), text.casefold()
    signals = []

    poster = next((str(term).strip().casefold() for term in configured if str(term).strip()
                   and str(term).strip().casefold() in low_company), None)
    if poster:
        signals.append({"signal": "known-suspicious-poster", "evidence": company[:100]})

    poster_host, apply_host = _host(job.get("url")), _host(apply_url)
    if apply_url and _same_domain(poster_host, apply_host) and _signup_url(apply_url):
        signals.append({"signal": "poster-domain-account-wall", "evidence": str(apply_url)[:180]})
    if poster_host and poster_host in low_text and re.search(r"sign\s*up|create\s+an?\s+account|register\s+to\s+apply", low_text):
        signals.append({"signal": "poster-domain-account-wall", "evidence": text[:180]})
    elif poster_host and re.search(r"sign\s*up|create\s+an?\s+account|register\s+to\s+apply", low_text):
        signals.append({"signal": "account-wall", "evidence": text[:180]})

    fee = re.search(r"(?:pay|payment|fee|charge|costs? of)\s+(?:a\s+|the\s+)?(?:cv\s+review|cv\s+check|training|registration|application|placement|processing)?\s*(?:fee|charge)|"
                    r"(?:cv\s+review|cv\s+check|training|registration|application|placement|processing)\s+fee|"
                    r"£\s?\d[\d,.]*\s+(?:for|to)\s+(?:a\s+)?(?:cv|training|review|registration)", low_text)
    if fee:
        start = max(0, fee.start() - 30)
        signals.append({"signal": "payment-request", "evidence": text[start:fee.end()][:120]})

    generic_employer = not company or bool(re.search(r"\b(?:confidential|undisclosed|private client|our client)\b", low_company))
    generic_ad = len(text) < 800 or not re.search(r"\b(?:we are|our team|the employer|company|organisation|organization)\b", low_text)
    if generic_employer and generic_ad:
        signals.append({"signal": "unnamed-end-employer", "evidence": (company or "No named end employer")[:120]})

    suspicious_signals = {"known-suspicious-poster", "poster-domain-account-wall", "account-wall", "payment-request"}
    if any(row["signal"] in suspicious_signals for row in signals):
        legitimacy = "suspicious"
    elif any(row["signal"] == "unnamed-end-employer" for row in signals):
        legitimacy = "check"
    else:
        legitimacy = "ok"
    reason = "; ".join(row["evidence"] for row in signals)[:200]
    if legitimacy == "ok" and str(job.get("company") or "").strip():
        return {"legitimacy": "ok", "legitimacy_reason": "", "signals": []}
    return {"legitimacy": legitimacy, "legitimacy_reason": reason, "signals": signals}


def ensure_table(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS suspicious_flags (
        job_id TEXT PRIMARY KEY, legitimacy TEXT NOT NULL, reason TEXT NOT NULL,
        evidence_json TEXT NOT NULL, flagged_at TEXT NOT NULL, previous_status TEXT NOT NULL)""")
    conn.commit()


def record(conn, job_id: str, legitimacy: str, reason: str, evidence: list[dict] | None = None) -> None:
    if legitimacy not in ("ok", "check", "suspicious"):
        raise ValueError("legitimacy must be ok, check or suspicious")
    ensure_table(conn)
    row = conn.execute("SELECT status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return
    previous = conn.execute("SELECT previous_status FROM suspicious_flags WHERE job_id=?", (job_id,)).fetchone()
    previous_status = previous["previous_status"] if previous else (row["status"] or "new")
    from . import db
    conn.execute("INSERT OR REPLACE INTO suspicious_flags VALUES (?,?,?,?,?,?)",
                 (job_id, legitimacy, str(reason or "")[:300], json.dumps(evidence or [], ensure_ascii=False),
                  db.now(), previous_status))
    if legitimacy == "suspicious":
        conn.execute("UPDATE jobs SET status='flagged' WHERE job_id=?", (job_id,))
        _remove_from_queue(conn, job_id)
    conn.commit()


def flag_job(conn, job_id: str, evidence: str) -> dict:
    evidence = re.sub(r"\s+", " ", str(evidence or "")).strip()
    if not evidence or len(evidence) > 500:
        return {"ok": False, "error": "evidence is required and must be 500 characters or fewer"}
    row = conn.execute("SELECT status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return {"ok": False, "error": f"no job {job_id!r}"}
    record(conn, job_id, "suspicious", evidence, [{"signal": "person-flagged", "evidence": evidence}])
    return {"ok": True, "job_id": job_id, "status": "flagged", "evidence": evidence}


def _remove_from_queue(conn, job_id: str) -> None:
    try:
        conn.execute("UPDATE apply_queue SET state='removed', note='flagged as suspicious', updated_at=? "
                     "WHERE job_id=? AND state IN ('queued','preparing','ready','failed')",
                     (__import__("legwork.db", fromlist=["now"]).now(), job_id))
    except Exception:
        pass
    conn.execute("UPDATE agent_tasks SET status='cancelled', result='flagged as suspicious', updated_at=? "
                 "WHERE job_id=? AND action='apply' AND status IN ('queued','doing')",
                 (__import__("legwork.db", fromlist=["now"]).now(), job_id))


def restore_flag(conn, job_id: str) -> dict:
    ensure_table(conn)
    row = conn.execute("SELECT previous_status FROM suspicious_flags WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return {"ok": False, "error": f"no flag for {job_id!r}"}
    conn.execute("UPDATE jobs SET status=? WHERE job_id=? AND status='flagged'", (row["previous_status"] or "new", job_id))
    conn.execute("DELETE FROM suspicious_flags WHERE job_id=?", (job_id,))
    conn.commit()
    return {"ok": True, "job_id": job_id, "status": row["previous_status"] or "new"}


def remove_flag(conn, job_id: str) -> dict:
    ensure_table(conn)
    row = conn.execute("SELECT 1 FROM suspicious_flags WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return {"ok": False, "error": f"no flag for {job_id!r}"}
    conn.execute("UPDATE jobs SET status='removed' WHERE job_id=? AND status='flagged'", (job_id,))
    conn.execute("DELETE FROM suspicious_flags WHERE job_id=?", (job_id,))
    conn.commit()
    return {"ok": True, "job_id": job_id, "status": "removed"}


def flag_details(conn, job_id: str) -> dict | None:
    ensure_table(conn)
    row = conn.execute("SELECT * FROM suspicious_flags WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return None
    result = dict(row)
    try:
        result["evidence"] = json.loads(result.pop("evidence_json") or "[]")
    except ValueError:
        result["evidence"] = []
    return result
