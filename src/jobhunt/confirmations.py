"""Conservatively detect application confirmation emails and log their evidence.

The detector does no network work unless ``scan_imap`` is explicitly called. IMAP access is
read-only, restricted to INBOX, and fetches only headers plus the opening 2 KiB of each body.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import email
import email.header
import email.utils
import html
import imaplib
import re

from . import imap_alerts

_CONFIRMATION_RE = re.compile(
    r"\bapplication\s+(?:(?:has|have|was|were)\s+)?(?:been\s+)?"
    r"(?:submitted|sent|received|acknowledged|confirmed)\b|"
    r"\bapplication\s+(?:confirmation|submitted|received)\b|"
    r"\bthank you(?: so much)? for (?:applying|your application)\b|"
    r"\bthanks for applying\b|"
    r"\bwe (?:have )?received your application\b|"
    r"\byour application to .{0,120} has been sent\b|"
    r"\bsuccessfully submitted (?:your )?application\b", re.I)
_REJECTION_RE = re.compile(
    r"\bunfortunately\b|\bnot been successful\b|\bother candidates\b|"
    r"\bwe regret\b|\bunsuccessful\b|\bnot successful\b", re.I)
_ALERT_RE = re.compile(
    r"jobs you may be interested|new jobs|recommended jobs?|job alert|jobs matching your",
    re.I)
_INTERVIEW_RE = re.compile(
    r"\b(?:invitation|invite|invited|schedule|book|availability).{0,50}\binterview\b|"
    r"\binterview.{0,50}\b(?:invitation|invite|invited|schedule|book|availability)\b",
    re.I)
_HTML_RE = re.compile(r"<[^>]*>")
_WORD_RE = re.compile(r"[a-z0-9]+", re.I)
_SUFFIX_RE = re.compile(r"\b(?:limited|ltd|plc|uk|group)\b", re.I)
_PAREN_FOR_RE = re.compile(r"\s*\(\s*for\s+[^)]*\)\s*$", re.I)
_BOARD_RE = re.compile(
    r"linkedin|indeed|reed\.co|teamtailor|workday|successfactors|greenhouse|lever\.co|"
    r"civilservicejobs|nhs\.uk", re.I)
_STOP_TITLE_WORDS = {"a", "an", "and", "at", "for", "in", "of", "the", "to", "with"}
_SUBJECT_TERMS = ("application", "applying", "applied", "submitted", "received", "confirmation", "sent", "thank")


def _value(msg, key, default=""):
    if isinstance(msg, dict):
        return msg.get(key, default)
    return getattr(msg, key, default)


def _body_text(msg):
    body = _value(msg, "body") or _value(msg, "snippet") or ""
    text = re.sub(r"</?(?:br|p|div|li|tr|td|h[1-6])\b[^>]*>", "\n", str(body), flags=re.I)
    text = html.unescape(text)
    text = _HTML_RE.sub(" ", text)
    return "\n".join(re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip())


def classify(msg):
    """Return ``"confirmation"`` only for a clear sent/received application confirmation."""
    subject = str(_value(msg, "subject") or "").strip()
    opening = _body_text(msg)[:1800]
    evidence_text = subject + "\n" + opening
    if not evidence_text.strip():
        return None
    if _REJECTION_RE.search(evidence_text) or _ALERT_RE.search(evidence_text):
        return None
    if _INTERVIEW_RE.search(subject) or _INTERVIEW_RE.search(opening[:900]):
        return None
    if _CONFIRMATION_RE.search(subject) or _CONFIRMATION_RE.search("\n".join(opening.splitlines()[:8])):
        return "confirmation"
    return None


def _company_words(value):
    text = _PAREN_FOR_RE.sub("", str(value or "").lower())
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = [word for word in text.split() if not _SUFFIX_RE.fullmatch(word)]
    return words


def _company_match(company, haystack):
    words = _company_words(company)
    if not words:
        return False
    phrase = " ".join(words)
    normalized = re.sub(r"[^a-z0-9]+", " ", str(haystack or "").lower())
    compact_company = "".join(words)
    compact_haystack = "".join(normalized.split())
    if phrase in normalized:
        return True
    if len(compact_company) >= 5 and compact_company in compact_haystack:
        return True
    return False


def _title_words(title):
    return [word.lower() for word in _WORD_RE.findall(str(title or ""))
            if len(word) > 2 and word.lower() not in _STOP_TITLE_WORDS]


def _title_match(title, text):
    words = _title_words(title)
    lower = str(text or "").lower()
    return bool(words) and all(re.search(r"\b" + re.escape(word) + r"\b", lower) for word in words)


def _as_date(value):
    if not value:
        return None
    text = str(value).strip()
    try:
        return dt.date.fromisoformat(text[:10])
    except (TypeError, ValueError):
        pass
    try:
        parsed = email.utils.parsedate_to_datetime(text)
        return parsed.date() if parsed else None
    except (TypeError, ValueError, OverflowError):
        return None


def _event_time(c, app_id, kind, value, day):
    text = str(value or "").strip()
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        try:
            parsed = email.utils.parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            parsed = None
    if parsed and isinstance(parsed, dt.datetime):
        candidate = parsed.replace(tzinfo=None).isoformat(timespec="seconds")
        if len(text) == 10:
            candidate = day + "T09:00:00"
    else:
        candidate = day + "T09:00:00"
    base = dt.datetime.fromisoformat(candidate)
    while c.execute("SELECT 1 FROM app_events WHERE app_id=? AND kind=? AND at=?",
                     (int(app_id), kind, candidate)).fetchone():
        base += dt.timedelta(seconds=1)
        candidate = base.isoformat(timespec="seconds")
    return candidate


def _has_ack(application):
    return bool(application.get("has_ack") or application.get("ack") or application.get("acknowledged"))


def match(msg, applications):
    """Return ``(app_id, confidence, why)`` for one uniquely best eligible application, else None."""
    if classify(msg) != "confirmation":
        return None
    received = _as_date(_value(msg, "received_at"))
    if received is None:
        return None
    sender = str(_value(msg, "from_addr") or "")
    display = str(_value(msg, "display_name") or "")
    subject = str(_value(msg, "subject") or "")
    body = _body_text(msg)
    content = subject + " " + body
    sender_domain = email.utils.parseaddr(sender)[1].rsplit("@", 1)[-1]
    board_sender = bool(_BOARD_RE.search(sender_domain))

    ranked = []
    for app in applications:
        stage = str(app.get("stage") or "").lower()
        if stage not in ("prepared", "applied") or (stage == "applied" and _has_ack(app)):
            continue
        message_id = str(_value(msg, "message_id") or _value(msg, "ref") or "").strip()
        if message_id and message_id in (app.get("ack_refs") or []):
            continue
        if stage == "applied":
            try:
                evidence = app.get("confirmation_at") or app.get("ack_at")
                if evidence and str(_as_date(evidence)) <= str(received):
                    continue
            except Exception:
                pass
        prepared = _as_date(app.get("applied_at"))
        if prepared is None:
            continue
        age = (received - prepared).days
        if age < 0 or age > 14:
            continue

        company = str(app.get("company") or "")
        title = str(app.get("title") or "")
        company_any = _company_match(company, display + " " + sender_domain + " " + content)
        company_in_content = _company_match(company, content)
        title_in_body = _title_match(title, body)
        title_in_subject = _title_match(title, subject)
        title_signal = title_in_body or (board_sender and title_in_subject)
        if board_sender and not (company_in_content or title_in_body or title_in_subject):
            continue
        if not company_any and not title_signal:
            continue

        score = int(company_any) + int(title_signal)
        signals = []
        if company_any:
            signals.append("company name matches sender or message")
        if title_signal:
            signals.append("job title matches message")
        why = "; ".join(signals) + f"; received {age} day(s) after the application date"
        confidence = 0.96 if score == 2 else 0.82
        ranked.append((score, int(app["app_id"]), confidence, why))

    if not ranked:
        return None
    best_score = max(item[0] for item in ranked)
    best = [item for item in ranked if item[0] == best_score]
    if len(best) != 1:
        return None
    _, app_id, confidence, why = best[0]
    return app_id, confidence, why


def apply(c, app_id, msg):
    """Record a confirmation as an applied event and acknowledgement, keyed by email message ID."""
    from . import db as dbmod
    from . import outcomes

    # `c` may be the main jobs connection, where outcomes tables have not been initialized yet.
    schema = outcomes.conn()
    schema.close()
    row = c.execute("SELECT app_id, job_id, title, company, stage FROM applications WHERE app_id=?",
                    (int(app_id),)).fetchone()
    if not row:
        return {"ok": False, "error": f"no application #{app_id}"}
    ref = str(_value(msg, "message_id") or _value(msg, "ref") or "").strip()
    if not ref:
        return {"ok": False, "error": "a message id is required as evidence"}
    if c.execute("SELECT 1 FROM app_events WHERE app_id=? AND ref=? LIMIT 1", (int(app_id), ref)).fetchone():
        return {"ok": True, "app_id": int(app_id), "stage": row["stage"], "changed": False, "duplicate": True}

    source = str(_value(msg, "source") or "imap").strip().lower()
    raw_date = _value(msg, "received_at") or _value(msg, "date")
    received = _as_date(raw_date) or dt.date.today()
    event_at = _event_time(c, app_id, "applied", raw_date, received.isoformat())
    applied_at = event_at
    note = str(_value(msg, "note") or "").strip()
    subject = str(_value(msg, "subject") or "").strip()
    if not note:
        note = "Application confirmation email" + (": " + subject if subject else "")

    moved = str(row["stage"] or "").lower() == "prepared"
    previous_date = _as_date(c.execute("SELECT applied_at FROM applications WHERE app_id=?", (int(app_id),)).fetchone()[0])
    if moved:
        c.execute("UPDATE applications SET stage='applied', applied_at=?, updated_at=? WHERE app_id=?",
                  (applied_at, dbmod.now(), int(app_id)))
        if row["job_id"]:
            c.execute("UPDATE jobs SET status='applied' WHERE job_id=?", (row["job_id"],))
        c.commit()
        try:
            if row["job_id"]:
                from . import score, track_record
                job = c.execute("SELECT * FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone()
                if job:
                    track_record.record_application_snapshot(c, int(app_id), dict(job),
                                                             method="imap confirmation" if source == "imap" else "gmail confirmation",
                                                             prefs=score.load_prefs())
                    c.commit()
        except Exception:
            pass
        outcomes.log(c, app_id, "applied", event_at, source, ref, note)

    ack_at = _event_time(c, app_id, "ack", raw_date, received.isoformat())
    outcomes.log(c, app_id, "ack", ack_at, source, ref, note)
    current = c.execute("SELECT stage FROM applications WHERE app_id=?", (int(app_id),)).fetchone()
    return {"ok": True, "app_id": int(app_id), "stage": current["stage"], "changed": moved,
            "duplicate": False, "source": source, "ref": ref, "date": event_at,
            "evidence_date": received.isoformat(), "previous_date": previous_date.isoformat() if previous_date else None}


def _decode_header(value):
    if not value:
        return ""
    try:
        return str(email.header.make_header(email.header.decode_header(str(value))))
    except (TypeError, LookupError, UnicodeDecodeError):
        return str(value)


def _date_header(value):
    try:
        parsed = email.utils.parsedate_to_datetime(str(value or ""))
        return parsed.isoformat() if parsed else ""
    except (TypeError, ValueError, OverflowError):
        return ""


def _fetch_message(client, message_id):
    """Fetch only headers and the first 2 KiB of text, without setting the Seen flag."""
    typ, parts = client.fetch(message_id, "(BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.2048>)")
    if typ != "OK":
        return None
    header = b""
    body = b""
    for item in parts or []:
        if not isinstance(item, tuple) or len(item) < 2 or not isinstance(item[1], (bytes, bytearray)):
            continue
        marker = item[0].upper() if isinstance(item[0], bytes) else str(item[0]).upper().encode()
        payload = bytes(item[1])
        if b"BODY[HEADER" in marker:
            header = payload
        elif b"BODY[TEXT" in marker:
            body = payload
    raw = header.rstrip(b"\r\n") + b"\r\n\r\n" + body
    try:
        parsed = email.message_from_bytes(raw)
    except Exception:
        return None
    if not parsed:
        return None
    text = imap_alerts._body(parsed)
    if not text and body:
        text = body.decode("utf-8", "replace")
    from_display, from_addr = email.utils.parseaddr(_decode_header(parsed.get("From", "")))
    msg_id = str(parsed.get("Message-ID") or "").strip().strip("<>")
    return {"from_addr": from_addr, "display_name": from_display, "subject": _decode_header(parsed.get("Subject", "")),
            "snippet": text[:1000], "body": text[:2048], "received_at": _date_header(parsed.get("Date")),
            "message_id": msg_id, "source": "imap"}


def _fetch_inbox(prefs, days, client_factory=None, today=None):
    cfg = imap_alerts.config(prefs)
    user = str(cfg.get("imap_user") or "").strip()
    password = imap_alerts.password_from_env()
    if not user:
        raise RuntimeError("alerts.imap_user is not set in preferences.json")
    if not password:
        raise RuntimeError(imap_alerts.ENV_PASSWORD + " is not set")
    client_factory = client_factory or imaplib.IMAP4_SSL
    client = client_factory(str(cfg["imap_host"]).strip())
    try:
        client.login(user, password)
        typ, _ = client.select("INBOX", readonly=True)
        if typ != "OK":
            raise RuntimeError("could not select INBOX")
        since = imap_alerts._since_token(days, today)
        identifiers = []
        seen = set()
        for term in _SUBJECT_TERMS:
            typ, data = client.search(None, "SINCE", since, "SUBJECT", term)
            if typ != "OK":
                raise RuntimeError("IMAP application-confirmation search failed")
            raw_ids = data[0] if data else b""
            raw_ids = raw_ids.split() if isinstance(raw_ids, (bytes, bytearray)) else str(raw_ids or "").split()
            for value in raw_ids:
                value = value.decode() if isinstance(value, (bytes, bytearray)) else str(value)
                if value not in seen:
                    seen.add(value)
                    identifiers.append(value)
        out = []
        for identifier in identifiers:
            message = _fetch_message(client, identifier)
            if message:
                out.append(message)
        return out
    finally:
        with contextlib.suppress(Exception):
            client.logout()


def _configured(prefs):
    cfg = imap_alerts.config(prefs)
    return bool(cfg.get("enabled") and str(cfg.get("imap_user") or "").strip())


def scan_imap(days=14, dry_run=False, prefs=None, client_factory=None, trigger="cli"):
    """Scan recent INBOX confirmations and log unique matches; optionally report without writing outcomes."""
    from . import automation, outcomes, score

    prefs = prefs if prefs is not None else score.load_prefs()
    cfg = imap_alerts.config(prefs)
    if not cfg.get("enabled"):
        return {"status": "warn", "found": 0, "new": 0,
                "note": "IMAP alerts are off. Enable alerts.enabled and set alerts.imap_user, or use the Gmail sweep."}
    try:
        messages = _fetch_inbox(prefs, max(1, int(days)), client_factory=client_factory)
    except Exception as exc:
        note = "IMAP application-confirmation scan failed: " + imap_alerts._scrub(exc)
        if not dry_run:
            automation.log_run(automation.conn(), "apply_detect", None, None, note, "warn", trigger)
        return {"status": "warn", "found": 0, "new": 0, "note": note}

    c = outcomes.conn()
    applications = [dict(row) for row in c.execute(
        "SELECT * FROM applications WHERE lower(coalesce(stage,'')) IN ('prepared','applied')")]
    ack_rows = [dict(row) for row in c.execute(
        "SELECT app_id, at, source, ref FROM app_events WHERE lower(kind)='ack'")]
    for app in applications:
        app_acks = [row for row in ack_rows if row["app_id"] == app["app_id"]]
        app["has_ack"] = any(str(row.get("source") or "").lower() in ("gmail", "imap") for row in app_acks)
        app["ack_at"] = max((row["at"] for row in app_acks), default=None)
        app["ack_refs"] = [row.get("ref") for row in app_acks if row.get("ref")]

    found = 0
    moved = []
    notes = []
    for msg in messages:
        if classify(msg) != "confirmation":
            continue
        result = match(msg, applications)
        if not result:
            continue
        app_id, confidence, why = result
        app = next((item for item in applications if item["app_id"] == app_id), None)
        if app is None:
            continue
        found += 1
        applied_before = str(app.get("stage") or "").lower() == "prepared"
        msg["source"] = "imap"
        if dry_run:
            outcome = {"ok": True, "app_id": app_id, "changed": applied_before, "duplicate": False}
        else:
            outcome = apply(c, app_id, msg)
        if not outcome.get("ok") or outcome.get("duplicate"):
            continue
        app["stage"] = "applied"
        app["has_ack"] = True
        if outcome.get("changed"):
            moved.append(app)
            notes.append(f"#{app_id} {app.get('title') or 'Role'} @ {app.get('company') or 'unknown company'}")

    note = ("Moved: " + "; ".join(notes)) if notes else (
        f"Matched {found} confirmation email(s); no prepared applications moved" if found else
        f"Scanned {len(messages)} recent email(s); no application confirmations matched")
    if not dry_run:
        automation.log_run(automation.conn(), "apply_detect", found, len(moved), note, "ok", trigger)
    return {"status": "ok", "found": found, "new": len(moved), "moved": [
        {"app_id": app["app_id"], "title": app.get("title"), "company": app.get("company")} for app in moved],
        "note": note, "dry_run": bool(dry_run)}
