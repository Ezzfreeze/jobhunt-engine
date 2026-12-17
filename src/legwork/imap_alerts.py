#!/usr/bin/env python3
"""Read job-alert emails straight from ONE IMAP folder - no AI, any provider (stdlib only).

Job boards (Totaljobs, CV-Library, jobs.ac.uk, Indeed, LinkedIn, Reed...) e-mail alerts the
person already signed up for. This module logs into their mailbox with an **app password**,
reads one folder READ-ONLY, pulls the job links out of the HTML/text bodies with a generic
link parser, and feeds them into the same seed -> score path the rest of the engine uses.

Config lives in ``preferences.json`` under ``alerts``::

    "alerts": {"imap_host": "imap.gmail.com", "imap_user": "", "folder": "Legwork/Alerts",
               "since_days": 3, "enabled": false}

The password is read from ``LEGWORK_IMAP_PASSWORD`` in the process environment or a private
platform credential store. It is never written to ``preferences.json``, never printed and never logged (it is also scrubbed from
logs and bug reports - see ``sources.configured_key_values`` / ``redact.py``).

Safety: login -> SELECT the one folder with ``readonly=True`` -> SEARCH SINCE -> FETCH
``BODY.PEEK[]`` (nothing is marked read) -> logout. No other folder is touched, and nothing is
deleted, flagged, moved or sent.
"""
from __future__ import annotations

import contextlib
import datetime
import html as htmlmod
import imaplib
import json
import os
import re
import sys
from email import message_from_bytes
from email.utils import parseaddr
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import paths
from .compat import LEGACY_IMAP_PASSWORD_ENV as LEGACY_ENV_PASSWORD

ENV_PASSWORD = "LEGWORK_IMAP_PASSWORD"

DEFAULTS = {
    "imap_host": "imap.gmail.com",
    "imap_user": "",
    "folder": "Legwork/Alerts",
    "since_days": 3,
    "enabled": False,
    "poll_minutes": 15,   # `legwork serve` checks the alert folder this often (0 = only in the daily run)
}

# URL bits that only track the click - stripped from every job link.
TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "yclid", "trk",
    "trkemail", "trackingid", "tracking_id", "ref", "referrer", "source", "src", "cid", "sid",
    "spm", "campaignid", "campaign_id", "adid", "ad_id", "clickid", "click_id",
}
TRACKING_RE = re.compile(r"^(utm_|pk_|mtm_|hsa_|_hs|vero_|oly_|sc_)|(_campaign|_source|_medium)$", re.I)

# An anchor is a job advert when its href looks like one on the sender's own site.
JOB_URL_RE = re.compile(
    r"/(?:jobs?|vacanc(?:y|ies)|candidate/jobadvert|jobadvert|job-advert|jobdetail|job-detail|"
    r"jobsearch|positions?|openings?|careers?|rc/clk|pagead/clk)(?:[/?#]|$)"
    r"|[?&](?:jobid|job_id|jobID|jid|vacancyid|vacancy_id|advertid|advert_id|jk)=",
    re.I)
HREF_RE = re.compile(r"""<a\b[^>]*?href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))[^>]*>(.*?)</a>""",
                     re.I | re.S)
ANCHOR_TEXT_RE = re.compile(r"<[^>]+>")
BLOCK_RE = re.compile(r"</?(?:td|th|tr|table|div|p|li|ul|ol|h[1-6]|br)\b[^>]*>", re.I)
SUBJECT_PREFIX_RE = re.compile(r"^(?:new\s+)?(?:jobs?|vacanc(?:y|ies)|roles?|alerts?)\s*(?:at|from|in|for)?\s*", re.I)
SUBJECT_SUFFIX_RE = re.compile(r"\s*[-|·]\s*(?:job\s*alerts?|new\s+jobs?|daily|weekly|alerts?)\s*$", re.I)
SALARY_LABEL_RE = re.compile(r"(?i)\b(?:salary|pay|rate|package)\s*[:\-]\s*([^\n<]{2,60})")
SALARY_RE = re.compile(r"£\s?\d[\d,]*(?:\.\d+)?(?:\s*(?:-|–|to)\s*£?\s?\d[\d,]*(?:\.\d+)?)?"
                       r"(?:\s*(?:per\s+(?:year|annum|hour|day|week)|\/\s*(?:yr|year|hour|hr|day)))")
COMPANY_LABEL_RE = re.compile(r"(?i)\bcompany\s*[:\-]\s*([^\n<|]{2,60})")
EMPLOYER_LABEL_RE = re.compile(r"(?i)\bemployer\s*[:\-]\s*([^\n<|]{2,60})")
LOCATION_LABEL_RE = re.compile(r"(?i)\b(?:location|based in|where)\s*[:\-]\s*([^\n<|·]{1,40})")
PART_RE = re.compile(r"(?i)\b(?:full[- ]time|part[- ]time|contract|permanent|temporary|fixed[- ]term|"
                     r"hybrid|remote|onsite|on-site)\b")
WS_RE = re.compile(r"\s+")


def config(prefs=None):
    """The ``alerts`` config with defaults filled in (never includes the password)."""
    got = ((prefs or {}).get("alerts") or {})
    cfg = dict(DEFAULTS)
    for k, v in got.items():
        if v is not None and k in DEFAULTS:
            cfg[k] = v
    if not str(cfg.get("imap_host") or "").strip():
        cfg["imap_host"] = DEFAULTS["imap_host"]
    if not str(cfg.get("folder") or "").strip():
        cfg["folder"] = DEFAULTS["folder"]
    try:
        cfg["since_days"] = max(1, int(cfg.get("since_days") or DEFAULTS["since_days"]))
    except (TypeError, ValueError):
        cfg["since_days"] = DEFAULTS["since_days"]
    cfg["enabled"] = bool(cfg.get("enabled"))
    try:
        minutes = int(cfg.get("poll_minutes"))
    except (TypeError, ValueError):
        minutes = DEFAULTS["poll_minutes"]
    cfg["poll_minutes"] = 0 if minutes <= 0 else max(5, minutes)   # never hammer the mailbox
    return cfg


def password_from_env():
    """The app password, or "". Loaded from the process environment or private secret store."""
    from . import ai_routing, compat
    compat.apply_env_fallbacks()
    if not os.environ.get(ENV_PASSWORD):
        ai_routing.hydrate_user_env()
    return (os.environ.get(ENV_PASSWORD) or "").strip()


def _scrub(msg, *secrets):
    """Hide any secret that might have leaked into a message (our own belt-and-braces)."""
    text = str(msg)
    for sec in secrets:
        if sec:
            text = text.replace(str(sec), "<password>")
    if password_from_env():
        text = text.replace(password_from_env(), "<password>")
    return text


def _quiet(fn, *args, **kw):
    """Run something noisy (the daily scorer) and return (result, captured stdout)."""
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        res = fn(*args, **kw)
    return res, buf.getvalue()


# ------------------------------------------------------------------ IMAP fetch
def _since_token(days, today=None):
    day = (today or datetime.date.today()) - datetime.timedelta(days=max(1, int(days)))
    return day.strftime("%d-%b-%Y")          # IMAP wants 12-Jul-2026


IMAP_TIMEOUT = 20


def _open_imap(host: str, client_factory=imaplib.IMAP4_SSL, timeout: int = IMAP_TIMEOUT):
    """Open an IMAP4_SSL connection with an explicit socket timeout when using stdlib IMAP4_SSL."""
    if client_factory is imaplib.IMAP4_SSL:
        import ssl
        # imaplib's default context verifies nothing; the app password must only go to the real server
        return client_factory(host, timeout=timeout, ssl_context=ssl.create_default_context())
    return client_factory(host)


ENV_PASSWORD_HOST = "LEGWORK_IMAP_PASSWORD_HOST"   # the mail server the saved password belongs to


def password_host() -> str:
    """The IMAP server the saved password is bound to, or "" when no binding has been recorded yet."""
    host = os.environ.get(ENV_PASSWORD_HOST, "")
    if not host:
        try:
            from . import ai_routing
            host = (ai_routing._read_windows_user_env() if sys.platform == "win32"
                    else ai_routing._read_secret_file()).get(ENV_PASSWORD_HOST, "")
        except Exception:
            host = ""
    return str(host or "").strip().lower()


def bind_password_host(host: str) -> bool:
    """Record which server the saved password may be sent to (process env + private credential store)."""
    host = str(host or "").strip().lower()
    if not host:
        return False
    os.environ[ENV_PASSWORD_HOST] = host
    try:
        from . import ai_routing
        if sys.platform == "win32":
            return bool(ai_routing._persist_windows_user_env(ENV_PASSWORD_HOST, host))
        return bool(ai_routing._persist_secret_file({ENV_PASSWORD_HOST: host}))
    except Exception:
        return False


def _saved_password_host(prefs=None) -> str:
    """The server the saved password is bound to; for an install that predates binding, the configured one."""
    return password_host() or str(config(prefs).get("imap_host") or DEFAULTS["imap_host"]).strip().lower()


def fetch(prefs, client_factory=imaplib.IMAP4_SSL, today=None):
    """Log in, read ONE folder read-only, and return the alert emails as ``email.message.Message``.

    ``client_factory`` is injectable so tests never open a socket. Raises on a login/select error
    (the caller decides what to do); the password is never in the exception text we produce.
    """
    cfg = config(prefs)
    user = str(cfg.get("imap_user") or "").strip()
    host = str(cfg.get("imap_host") or DEFAULTS["imap_host"]).strip()
    pwd = password_from_env()
    bound = password_host()
    if pwd and not bound:
        bind_password_host(host)   # first scan since binding was introduced: trust the current server
    elif pwd and host.lower() != bound:
        # The server changed since the password was saved/tested: never send it to the new host unattended.
        raise RuntimeError("The IMAP server changed since the app password was saved - re-enter the password and "
                           "press Test on Automations -> Gmail / IMAP before scans resume")
    if not user:
        raise RuntimeError("alerts.imap_user is not set in preferences.json")
    if not pwd:
        raise RuntimeError(ENV_PASSWORD + " is not set")

    client = _open_imap(host, client_factory)
    try:
        client.login(user, pwd)
        # Read-only SELECT: the folder is quoted by imaplib itself (Legwork/Alerts -> "Legwork/Alerts").
        typ, _ = client.select(str(cfg["folder"]).strip(), readonly=True)
        if typ != "OK":
            raise RuntimeError("could not select folder " + str(cfg["folder"]))
        typ, data = client.search(None, "SINCE", _since_token(cfg["since_days"], today))
        if typ != "OK":
            raise RuntimeError("IMAP search failed")
        ids = (data[0] if data else b"")
        ids = ids.split() if isinstance(ids, (bytes, bytearray)) else str(ids or "").split()
        if not ids:
            return []
        # BODY.PEEK leaves the messages unread (plain RFC822 would mark them \Seen).
        message_set = ",".join(x.decode() if isinstance(x, (bytes, bytearray)) else str(x) for x in ids)
        typ, parts = client.fetch(message_set, "(BODY.PEEK[])")
        if typ != "OK":
            raise RuntimeError("IMAP fetch failed")
        return _messages_from_fetch(parts)
    finally:
        with contextlib.suppress(Exception):
            client.logout()


def _messages_from_fetch(parts):
    """[(b'1 (BODY[] {n}', b'<rfc822>'), b')'] -> [Message] (junk entries skipped)."""
    out = []
    for item in parts or []:
        if not isinstance(item, tuple) or len(item) < 2:
            continue
        raw = item[1]
        if isinstance(raw, (bytes, bytearray)):
            try:
                out.append(message_from_bytes(bytes(raw)))
            except Exception:
                continue
    return out


# ------------------------------------------------------------------ parsing
def _text_part(msg, want="html"):
    """The first html (or plain) body part as text, "" when there is none."""
    if msg is None:
        return ""
    walk = msg.walk() if msg.is_multipart() else [msg]
    for part in walk:
        if part.get_content_maintype() != "text":
            continue
        sub = (part.get_content_subtype() or "").lower()
        if want == "html" and sub != "html":
            continue
        if want == "text" and sub not in ("plain", ""):
            continue
        try:
            payload = part.get_payload(decode=True)
        except Exception:
            payload = None
        if payload is None:
            continue
        if isinstance(payload, bytes):
            charset = part.get_content_charset() or "utf-8"
            try:
                return payload.decode(charset, "replace")
            except (LookupError, UnicodeDecodeError):
                return payload.decode("utf-8", "replace")
        return str(payload)
    return ""


def _body(msg):
    """Prefer the HTML body (links live there); fall back to the plain-text body."""
    return _text_part(msg, "html") or _text_part(msg, "text")


def _as_text(fragment):
    """HTML fragment -> readable text (block tags become newlines so labels stay per line)."""
    text = BLOCK_RE.sub("\n", fragment or "")
    text = ANCHOR_TEXT_RE.sub(" ", text)
    text = htmlmod.unescape(text)
    return "\n".join(WS_RE.sub(" ", ln).strip() for ln in text.splitlines())


def clean_url(url):
    """Drop tracking query params (and the fragment) from a safe HTTP(S) job link."""
    if not url:
        return ""
    u = htmlmod.unescape(str(url).strip())
    try:
        parts = urlsplit(u)
        if parts.scheme.lower() not in ("http", "https") or not parts.netloc or not parts.hostname:
            return ""
    except ValueError:
        return ""
    try:
        from .email_ingest import indeed_job_url
        normalized = indeed_job_url(u)
        if normalized != u:
            return normalized
    except Exception:
        pass
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not (TRACKING_RE.search(k) or k.lower() in TRACKING_PARAMS)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), ""))


def is_job_url(url):
    """True when the href looks like an advert on a job board (path or jobid-style query).

    Only the path and query are tested, so a board's own hostname cannot make a footer or
    unsubscribe link look like a job."""
    if not url:
        return False
    try:
        parts = urlsplit(str(url).strip())
        if parts.scheme.lower() not in ("http", "https") or not parts.netloc or not parts.hostname:
            return False
    except ValueError:
        return False
    target = parts.path + ("?" + parts.query if parts.query else "")
    return JOB_URL_RE.search(target) is not None


def _context(html, start, end, before=1500, after=800):
    """The card around an anchor: the block element that holds it, as readable text.

    Looking for the last block *opening* tag before the anchor keeps a whole `<td>`/`<li>` card
    together, so "Company · Location · Salary" lines stay in one context."""
    s = _block_open_before(html, start, before)
    e = _block_close_after(html, end, after)
    return _as_text(html[s:e])


def _block_open_before(html, pos, window):
    """Index of the opening block tag nearest before ``pos`` (the anchor's own tag excluded)."""
    low = max(0, pos - window)
    cands = [html.rfind("<" + tag, low, pos) for tag in ("td", "th", "li", "div", "p", "tr", "table")]
    found = [c for c in cands if c != -1]
    return max(found) if found else low


def _block_close_after(html, pos, window):
    """Index just past the matching closing block tag after ``pos`` (or the window's end)."""
    tests = [html.find("</" + tag, pos, pos + window) for tag in ("td", "th", "li", "div", "p", "tr", "table")]
    found = [t for t in tests if t != -1]
    if not found:
        return min(len(html), pos + window)
    stop = min(found)
    gt = html.find(">", stop)
    return (gt + 1) if gt != -1 else stop


def _first_line(text, rx):
    m = rx.search(text or "")
    return WS_RE.sub(" ", m.group(1)).strip(" .,;:-") if m else ""


def _company_from(subject, sender):
    """Best-effort: an explicit 'Company:' wins, then the subject, then the sender's display name."""
    if subject:
        s = WS_RE.sub(" ", SUBJECT_PREFIX_RE.sub("", SUBJECT_PREFIX_RE.sub("", subject).strip()).strip())
        s = SUBJECT_SUFFIX_RE.sub("", s).strip(" -–|·")
        # "New jobs at Northwind Traders" -> "Northwind Traders"; a bare subject is no company
        if s and SUBJECT_PREFIX_RE.sub("", subject) != subject and 2 <= len(s) <= 60:
            return s
    name = (parseaddr(sender or "")[0] or "").strip().strip('"')
    if name and "@" not in name:
        name = re.sub(r"(?i)\b(job\s*)?alerts?\b", "", name).strip(" -–|·,")
        if name:
            return name[:60]
    return ""


def _subject(msg):
    try:
        return str(msg.get("Subject") or "")
    except Exception:
        return ""


def _location_from(context, skip=()):
    """Best-effort location: an explicit label, else a 'Town · ...' metadata segment, else "".

    Deliberately conservative - a place name is one or two capitalised words (or a remote/hybrid
    marker) with no digits, no "£" and no job-title/company words. Nothing is invented."""
    text = context or ""
    m = LOCATION_LABEL_RE.search(text)
    if m:
        return WS_RE.sub(" ", m.group(1)).strip(" .,;:-")
    skip = {str(s).strip().lower() for s in skip if s}
    for line in text.splitlines():
        for seg in re.split(r"[·|]", line):
            seg = WS_RE.sub(" ", seg).strip(" .,;:-")
            if not seg or SALARY_RE.search(seg) or "£" in seg or seg.lower() in skip:
                continue
            words = seg.split()
            if not (1 <= len(words) <= 3) or len(seg) > 40 or any(ch.isdigit() for ch in seg):
                continue
            if seg.lower() in ("remote", "hybrid", "onsite", "on-site"):
                return "Remote" if seg.lower() == "remote" else seg
            if PART_RE.search(seg) or re.search(r"(?i)\b(?:job|role|apply|alert|view|more)\b", seg):
                continue
            if all(w[0].isupper() for w in words if w):
                return seg
    return ""


LABEL_LINE_RE = re.compile(r"(?i)^(?:salary|location|company|employer|job\s*type|contract|posted|ref|reference|"
                           r"hours|closing\s*date|contract\s*type)\s*[:\-]")
URL_LINE_RE = re.compile(r"(?i)^\s*(?:view\s+(?:all|more)|see\s+(?:all|more)|all\s+jobs|https?://\S+)\s*$")
PREAMBLE_RE = re.compile(r"(?i)^.*\b(?:matching your alert|new jobs?|job alerts?|your alerts?)\b.*:?\s*$")


def _title_before(text, pos, look=6):
    """The advert's title from the lines just above a bare URL (plain-text alerts).

    Detail lines (Salary/Location/...) and other links are skipped, so the role name wins over the
    last detail line. The block above the URL, back to the previous blank line, is what we read."""
    lines = [ln.strip() for ln in text[:pos].splitlines()]
    if lines and PREAMBLE_RE.match(lines[0]) and not LABEL_LINE_RE.match(lines[0]):
        lines = lines[1:]            # "New jobs matching your alert:" is a header, not a title
    block, started = [], False
    for ln in reversed(lines):
        if not ln:
            if started:
                break
            continue
        started = True
        block.append(ln)
    block.reverse()
    for ln in block[-look:]:
        if LABEL_LINE_RE.match(ln) or URL_LINE_RE.match(ln):
            continue
        return re.sub(r"^[-*•·]\s*", "", ln).strip(" .,;:-")
    return ""


def _context_around(text, pos, lines=4):
    """The few lines around a bare URL (plain-text alerts) - the label lines carry the details."""
    head = text[:pos].splitlines()
    tail = text[pos:].splitlines()
    return "\n".join(head[-lines:] + tail[1:lines + 1])


BARE_URL_RE = re.compile(r"(?<![\"'=<])(https?://[^\s<>\"'?)#]+)")


def parse(msg):
    """One alert email -> list of job dicts. Conservative: anything unclear is left blank or skipped."""
    if msg is None:
        return []
    from .email_ingest import source_for_sender
    sender = str(msg.get("From") or "")
    source = source_for_sender(sender)
    subject = _subject(msg)
    body = _body(msg)
    if not body:
        return []

    candidates = []          # [(url, title, context)]
    if "<" in body and ">" in body:      # HTML alert: anchors whose href looks like an advert
        for m in HREF_RE.finditer(body):
            href = m.group(1) or m.group(2) or m.group(3) or ""
            if not is_job_url(href):
                continue
            title = WS_RE.sub(" ", _as_text(m.group(4))).strip(" .,;:-")
            if not title:
                continue
            # Blank the anchor itself so its text cannot masquerade as a location or company.
            masked = body[:m.start()] + " " * (m.end() - m.start()) + body[m.end():]
            candidates.append((href, title, _context(masked, m.start(), m.end())))
    else:                                # plain-text alert: bare URLs, titled by the line above
        for m in BARE_URL_RE.finditer(body):
            url = m.group(1)
            if not is_job_url(url):
                continue
            title = _title_before(body, m.start())
            if not title or title.lower().startswith(("http", "view", "see ", "all ")):
                continue
            candidates.append((url, title, _context_around(body, m.start())))

    jobs, seen = [], set()
    for href, title, ctx in candidates:
        url = clean_url(href)
        if not url or url.lower() in seen:
            continue
        seen.add(url.lower())
        sal_m = SALARY_RE.search(ctx)
        salary = _first_line(ctx, SALARY_LABEL_RE) or (sal_m.group(0).strip() if sal_m else "")
        company = (_first_line(ctx, COMPANY_LABEL_RE) or _first_line(ctx, EMPLOYER_LABEL_RE)
                   or _company_from(subject, sender))
        location = _location_from(ctx, skip=(title, company))
        jobs.append({
            "title": title[:200], "company": company[:120], "location": location[:120], "url": url,
            "salary_text": salary or None, "description": "", "source": source,
            "remote": ("remote" if "remote" in (title + " " + location).lower() else
                       ("hybrid" if "hybrid" in (title + " " + location).lower() else None)),
        })
    return jobs


def parse_email(msg):
    """First job that a single email yields (None when nothing parses). Handy for ad-hoc use."""
    got = parse(msg)
    return got[0] if got else None


def parse_all(msgs):
    """Many alert emails -> one deduped list of job dicts (URL case-insensitive)."""
    out, seen = [], set()
    for msg in msgs or []:
        for job in parse(msg):
            key = (job.get("url") or "").lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(job)
    return out


# ------------------------------------------------------------------ run
def write_seed(jobs, date=None, suffix=""):
    """Write data/seed_imap_<date><suffix>.json and return its path. Never writes an empty file."""
    if not jobs:
        return None
    date = date or datetime.date.today().isoformat()
    path = paths.data_dir() / ("seed_imap_" + str(date) + suffix + ".json")
    path.write_text(json.dumps(list(jobs), indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path)


def run(prefs=None, date=None, trigger="imap", dry_run=False, score=True):
    """Fetch + parse the alert emails, write the seed, score it, and log one Automations run row.

    Returns {"emails", "jobs", "seed", "status", "note"} - never raises for a mailbox problem.
    A dry run fetches and parses (both read-only) but writes nothing and scores nothing.
    ``score=False`` writes the seed and logs the run but leaves the scoring to the caller (`legwork
    run` uses it so the alert roles are scored once, by the very run that imported them).
    """
    prefs = prefs or {}
    cfg = config(prefs)
    pwd = password_from_env()
    out = {"emails": 0, "jobs": 0, "seed": None, "status": "ok", "note": ""}

    if not cfg.get("enabled"):
        out.update(status="warn", note="IMAP alerts are off (alerts.enabled is false)")
        return out
    if not pwd:
        out.update(status="warn", note=ENV_PASSWORD + " is not set")
        if not dry_run:
            _log(prefs, out, trigger)
        return out
    if not str(cfg.get("imap_user") or "").strip():
        out.update(status="warn", note="alerts.imap_user is not set")
        if not dry_run:
            _log(prefs, out, trigger)
        return out

    try:
        msgs = fetch(prefs)
    except Exception as e:
        out.update(status="failed", note=_scrub("IMAP read failed: " + type(e).__name__ + ": " + str(e), pwd))
        if not dry_run:
            _log(prefs, out, trigger)
        return out

    out["emails"] = len(msgs)
    jobs = parse_all(msgs)
    out["jobs"] = len(jobs)
    if dry_run:
        return out
    if not jobs:
        out.update(status="warn", note="no job links found in " + str(len(msgs)) + " alert email(s)")
        _log(prefs, out, trigger)
        return out

    seed = write_seed(jobs, date)
    out["seed"] = seed
    if score:
        try:
            from . import run_daily
            _, log = _quiet(run_daily.run, seed_only=seed)
            summary = next((ln.strip() for ln in log.splitlines() if ln.strip().startswith("Scored ")), "")
            out["note"] = "scored " + str(len(jobs)) + " alert role(s)" + (" · " + summary if summary else "")
        except Exception as e:
            out.update(status="warn", note=_scrub("scoring failed: " + type(e).__name__ + ": " + str(e), pwd))
    else:
        out["note"] = "imported " + str(len(jobs)) + " alert role(s) into " + str(seed)
    _log(prefs, out, trigger)
    return out


def _log(prefs, out, trigger):
    """One Automations run row named "imap_alerts" (a warn row carries its note)."""
    try:
        from . import automation
        c = automation.conn()
        automation.log_run(c, "imap_alerts", out.get("jobs") or None, out.get("jobs") or None,
                           out.get("note") or "", status=out.get("status") or "ok", trigger=trigger)
        c.commit()
    except Exception:
        pass



# ------------------------------------------------------------------ frequent poll (dashboard)
import threading as _threading

_poll_lock = _threading.Lock()
SEEN_MAX = 5000


def _seen_path():
    return paths.data_dir() / "imap_poll_seen.json"


def _load_seen():
    try:
        return set(json.loads(_seen_path().read_text(encoding="utf-8")))
    except Exception:
        return set()


def _save_seen(seen):
    try:
        _seen_path().write_text(json.dumps(sorted(seen)[-SEEN_MAX:]), encoding="utf-8")
    except OSError:
        pass


def _load_prefs():
    try:
        return json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def poll(prefs=None, conn=None, scorer=None):
    """One quiet check of the alert folder: import + score only roles not already known.

    Read-only on the mailbox (same fetch as :func:`run`). When nothing is new it writes nothing and
    logs nothing, so a 15-minute cadence never floods the run log or re-scores the board.
    Returns {"status", "new", "note"}.
    """
    prefs = _load_prefs() if prefs is None else prefs
    cfg = config(prefs)
    pwd = password_from_env()
    if not (cfg.get("enabled") and pwd and str(cfg.get("imap_user") or "").strip()):
        return {"status": "off", "new": 0, "note": ""}
    if not _poll_lock.acquire(blocking=False):
        return {"status": "busy", "new": 0, "note": ""}
    try:
        try:
            jobs = parse_all(fetch(prefs))
        except Exception as e:
            return {"status": "failed", "new": 0,
                    "note": _scrub("IMAP read failed: " + type(e).__name__ + ": " + str(e), pwd)}
        from . import db as dbmod
        c = conn or dbmod.init_db()
        try:
            seen = _load_seen()
            fresh = []
            for job in jobs:
                url = dbmod.http_url(job.get("url"))
                key = (url or "").lower()
                if not key or key in seen:
                    continue
                if c.execute("SELECT 1 FROM jobs WHERE lower(url)=?", (key,)).fetchone():
                    seen.add(key)
                    continue
                fresh.append(job)
        finally:
            if conn is None:
                c.close()
        if not fresh:
            _save_seen(seen)
            return {"status": "ok", "new": 0, "note": ""}
        seed = write_seed(fresh, suffix="_poll" + datetime.datetime.now().strftime("%H%M"))
        out = {"emails": None, "jobs": len(fresh), "seed": seed, "status": "ok",
               "note": "new alert role(s): " + str(len(fresh))}
        try:
            if scorer is not None:
                scorer(seed)
            else:
                from . import run_daily
                _quiet(run_daily.run, seed_only=seed, trigger="imap poll")
        except Exception as e:
            out.update(status="warn", note=_scrub("scoring failed: " + type(e).__name__ + ": " + str(e), pwd))
        else:
            seen.update((dbmod.http_url(j.get("url")) or "").lower() for j in fresh)
            _save_seen(seen)
        _log(prefs, out, "poll")
        return {"status": out["status"], "new": len(fresh), "note": out["note"]}
    finally:
        _poll_lock.release()


def poller(first_delay=120):
    """Background loop for `legwork serve`: check the alert folder every ``alerts.poll_minutes``."""
    def loop():
        import time
        time.sleep(first_delay)
        while True:
            minutes = DEFAULTS["poll_minutes"]
            try:
                prefs = _load_prefs()
                minutes = config(prefs)["poll_minutes"]
                if minutes:
                    poll(prefs)
            except Exception:
                pass
            time.sleep((minutes or DEFAULTS["poll_minutes"]) * 60)
    _threading.Thread(target=loop, name="legwork-imap-poll", daemon=True).start()

# ------------------------------------------------------------------ doctor
CHECK_TTL_SECONDS = 300
_last_check = {"at": 0.0, "ok": None, "count": 0}


def login_check(prefs=None):
    """Open the mailbox read-only and return True/False. False also when it is not configured.

    Records the result so :func:`status` can report "login failed" without repeating the call."""
    import time
    cfg = config(prefs)
    if not (cfg.get("enabled") and str(cfg.get("imap_user") or "").strip() and password_from_env()):
        return False
    try:
        emails = fetch(prefs)
        _last_check.update(at=time.time(), ok=True, count=len(emails))
        return True
    except Exception:
        _last_check.update(at=time.time(), ok=False, count=0)
        return False


def status(prefs=None, check_login=False):
    """Doctor wording. One of: off / enabled but no password / login failed / on (folder X).

    Never prints the password. ``check_login`` (opt-in) actually opens the mailbox read-only; a
    login failure is only reported after such a check has been run and is still recent."""
    import time
    prefs = prefs or {}
    cfg = config(prefs)
    folder = str(cfg.get("folder") or DEFAULTS["folder"])
    if not cfg.get("enabled"):
        return "off"
    if not str(cfg.get("imap_user") or "").strip() or not password_from_env():
        return "enabled but no password"
    if check_login:
        if not login_check(prefs):
            return "login failed"
    if _last_check["ok"] is False and (time.time() - float(_last_check["at"] or 0)) < CHECK_TTL_SECONDS:
        return "login failed"
    text = "on (folder " + folder + ")"
    if _last_check["ok"] is True and (time.time() - float(_last_check["at"] or 0)) < CHECK_TTL_SECONDS:
        text += " · " + str(int(_last_check["count"])) + " email(s)"
    return text


# ------------------------------------------------------------------ in-app setup helpers
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_HOST_RE = re.compile(r"^[A-Za-z0-9.-]{1,120}$")


def ui_state(prefs=None) -> dict:
    """Structured IMAP state for the dashboard (never includes the password)."""
    p = prefs or {}
    cfg = config(p)
    cand = p.get("candidate") if isinstance(p.get("candidate"), dict) else {}
    user = str(cfg.get("imap_user") or "").strip()
    default_email = str(cand.get("apply_email") or cand.get("monitored_email") or "").strip()
    pwd_set = bool(password_from_env())
    return {
        "enabled": bool(cfg.get("enabled")),
        "imap_user": user,
        "default_email": user or default_email,
        "imap_host": str(cfg.get("imap_host") or DEFAULTS["imap_host"]),
        "folder": str(cfg.get("folder") or DEFAULTS["folder"]),
        "since_days": int(cfg.get("since_days") or DEFAULTS["since_days"]),
        "password_set": pwd_set,
        "ready": bool(cfg.get("enabled") and user and pwd_set),
    }


def save_password(value: str, persist: bool = True, host: str | None = None) -> dict:
    """Save the IMAP password to process env and the platform's private credential store.

    Google shows 16-character App Passwords with spaces (``xxxx xxxx xxxx xxxx``); spaces are
    stripped automatically. Never written to preferences.json or returned in the result.
    """
    import sys
    secret = re.sub(r"\s+", "", str(value or ""))
    if not secret:
        raise ValueError("App password cannot be empty")
    if len(secret) > 128 or _CTRL.search(secret):
        raise ValueError("App password contains invalid characters or is too long")
    os.environ[ENV_PASSWORD] = secret
    persisted = False
    if persist:
        from . import ai_routing
        persisted = (ai_routing._persist_windows_user_env(ENV_PASSWORD, secret) if sys.platform == "win32"
                     else ai_routing._persist_secret_file({ENV_PASSWORD: secret}))
        if persisted and sys.platform == "win32":
            ai_routing._delete_windows_user_env(LEGACY_ENV_PASSWORD)
    bound_host = host or config().get("imap_host", DEFAULTS["imap_host"])
    if persist:
        persisted = bind_password_host(bound_host) and persisted
    else:
        os.environ[ENV_PASSWORD_HOST] = str(bound_host).strip().lower()
    os.environ.pop(LEGACY_ENV_PASSWORD, None)
    return {"ok": True, "env": ENV_PASSWORD, "persisted": persisted}


def apply_config(prefs: dict, form: dict) -> tuple[dict, list[str]]:
    """Purely validate and update ``prefs['alerts']`` from the dashboard form."""
    import copy
    new = copy.deepcopy(prefs or {})
    alerts = new.setdefault("alerts", {})
    errors = []
    enabled = bool(form.get("enabled"))
    imap_user = str(form.get("imap_user") or "").strip()
    imap_host = str(form.get("imap_host") or DEFAULTS["imap_host"]).strip()
    folder = str(form.get("folder") or DEFAULTS["folder"]).strip()
    if enabled and (not imap_user or "@" not in imap_user or _CTRL.search(imap_user) or " " in imap_user):
        errors.append("Enter a valid Gmail / IMAP email address")
    elif imap_user and ("@" not in imap_user or _CTRL.search(imap_user) or " " in imap_user):
        errors.append("IMAP email address looks invalid")
    if not _HOST_RE.fullmatch(imap_host) or "." not in imap_host:
        errors.append("IMAP server must be a valid hostname (e.g. imap.gmail.com)")
    if not folder or _CTRL.search(folder) or len(folder) > 120:
        errors.append("Folder / label name is invalid")
    try:
        since_days = int(form.get("since_days") if form.get("since_days") not in (None, "") else DEFAULTS["since_days"])
        if not 1 <= since_days <= 30:
            raise ValueError()
    except (TypeError, ValueError):
        errors.append("Lookback days must be between 1 and 30")
        since_days = DEFAULTS["since_days"]
    if not errors:
        alerts["enabled"] = enabled
        alerts["imap_user"] = imap_user
        alerts["imap_host"] = imap_host
        alerts["folder"] = folder
        alerts["since_days"] = since_days
    return new, errors


def test_connection(prefs: dict, password_override: str | None = None, client_factory=imaplib.IMAP4_SSL,
                    saved_host: str | None = None) -> dict:
    """Test read-only IMAP login, INBOX access and alerts folder availability. Never leaks password."""
    cfg = config(prefs)
    user = str(cfg.get("imap_user") or "").strip()
    host = str(cfg.get("imap_host") or DEFAULTS["imap_host"]).strip()
    folder = str(cfg.get("folder") or DEFAULTS["folder"]).strip()
    raw_pwd = re.sub(r"\s+", "", str(password_override or "")) if password_override else password_from_env()
    if not password_override and saved_host is not None and host.lower() != str(saved_host).strip().lower():
        return {"ok": False, "error": "Re-enter the app password to test a different mail server - "
                                      "the saved one is only sent to the server it was saved for"}
    if not user:
        return {"ok": False, "error": "Enter your Gmail / IMAP email address first"}
    if not raw_pwd:
        return {"ok": False, "error": f"{ENV_PASSWORD} is not set — paste your 16-character Gmail App Password"}
    client = None
    try:
        client = _open_imap(host, client_factory)
        client.login(user, raw_pwd)
        typ_in, _ = client.select("INBOX", readonly=True)
        inbox_ok = typ_in == "OK"
        typ_f, _ = client.select(folder, readonly=True)
        folder_ok = typ_f == "OK"
        if folder_ok:
            note = f"Connected read-only to {user} on {host} (INBOX + '{folder}' ready)"
        else:
            note = (f"Connected read-only to {user} on {host} (INBOX ready for application confirmations; "
                    f"label '{folder}' not found yet — optional for job-alert emails)")
        return {"ok": True, "inbox_ok": inbox_ok, "folder_ok": folder_ok, "folder": folder, "note": note}
    except Exception as exc:
        msg = _scrub(exc, raw_pwd)
        if re.search(r"auth|invalid credentials|application-specific password|web login required", msg, re.I):
            msg = "Login rejected — make sure 2-Step Verification is on and you pasted a 16-character Google App Password (not your normal Gmail password)."
        return {"ok": False, "error": msg[:260]}
    finally:
        if client is not None:
            with contextlib.suppress(Exception):
                client.logout()
