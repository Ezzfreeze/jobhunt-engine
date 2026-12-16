"""Scrub personal data out of error logs and bug reports, then check nothing slipped through.

The same pipeline runs when an error is written to ``data/logs/errors.jsonl`` and when a bug report
is drafted or re-checked. One :class:`Redactor` per report keeps placeholders stable, so the same
value always gets the same tag (``<EMAIL_1>``, ``<COMPANY_2>``).

Order: known literals (paths, name, contact, employers, companies, town, OS user) -> URLs ->
secrets -> e-mails / phones / postcodes / addresses / NI numbers -> other paths -> IPs / ids ->
high-entropy strings. :func:`leak_scan` then looks for every known literal again, including
spaced-out or dotted variants, so a person's own edits can't re-introduce their name.
"""
from __future__ import annotations

import getpass
import json
import math
import os
import re
import socket
import sqlite3
import time
from pathlib import Path

from . import compat, paths

PKG_DIR = Path(__file__).resolve().parent

ALLOWED_HOSTS = ("indeed.com", "indeed.co.uk", "uk.indeed.com", "linkedin.com", "reed.co.uk", "adzuna.co.uk",
                 "totaljobs.com", "cv-library.co.uk", "findajob.dwp.gov.uk", "github.com", "anthropic.com",
                 "claude.ai", "claude.com", "openai.com", "google.com", "ollama.com", "docs.anthropic.com")

_SECRETS = [
    r"sk-ant-[A-Za-z0-9_\-]{8,}", r"\bsk-[A-Za-z0-9_\-]{16,}", r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}", r"\bxox[abp]-[A-Za-z0-9\-]{10,}", r"\bAIza[0-9A-Za-z_\-]{20,}",
    r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}",          # JWT
    r"(?i:\bBearer\s+[A-Za-z0-9._\-+/=]{8,})",
    r"(?i:\b(?:api[_-]?key|app[_-]?key|key|token|secret|password|passwd|pwd)\s*[=:]\s*[^\s&\"',;]{3,})",
    r"(?im:^\s*(?:set-)?cookie:\s*.+$)",
]
SECRET_RE = re.compile("|".join(f"(?:{p})" for p in _SECRETS))
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<![\w+])(?:(?:\+44\s?|0)7\d{3}\s?\d{3}\s?\d{3}|(?:\+44\s?|0)(?:1|2|3)\d{2,3}\s?\d{3}\s?\d{3,4}|\+\d{10,15})(?!\w)")
# any case ("bs1 4dj"); not glued to "-" or "_" so ids such as E-a1b2cd are left alone
POSTCODE_RE = re.compile(r"(?<![\w\-])[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}(?![\w\-])", re.I)
ADDRESS_RE = re.compile(r"\b\d{1,4}[A-Za-z]?\s+(?:[A-Z][a-z]+\s+){1,3}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Close|Drive|Dr|"
                        r"Way|Court|Ct|Crescent|Cres|Place|Pl|Terrace|Gardens|Grove|Hill|Row|Square|Sq)\b")
# lower-case addresses ("12 gloucester road"): only street words that are rarely ordinary prose
ADDRESS_LC_RE = re.compile(r"\b\d{1,4}[a-z]?\s+(?:[a-z]+\s+){1,3}(?:street|road|avenue|lane|drive|crescent|terrace|"
                           r"gardens|grove|square)\b", re.I)
NINO_RE = re.compile(r"\b(?!BG|GB|NK|KN|TN|NT|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b")
URL_RE = re.compile(r"\b(?:https?|file)://[^\s<>\"')\]]+", re.I)
WINPATH_RE = re.compile(r"(?<![\w/])[A-Za-z]:[\\/][^\s\"'<>|*?)\]]*")
UNC_RE = re.compile(r"\\\\[^\s\"'<>|\\]+\\[^\s\"'<>|]*")
POSIXPATH_RE = re.compile(r"(?<![\w.])(?:/(?:Users|home|root|var/folders|private)/[^\s\"'<>|]*|~[/\\][^\s\"'<>|]*)")
IP_RE = re.compile(r"\b(?!127\.)(?!0\.0\.0\.0)(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}\b")
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
LONG_RE = re.compile(r"[A-Za-z0-9_\-+/=]{32,}")
PLACEHOLDER_RE = re.compile(r"<[A-Z_]+(?:_\d+)?>")

KIND_COUNT = {"EMAIL": "email", "PATH": "path", "LEGWORK_HOME": "path", "NAME": "name", "SECRET": "secret",
              "COMPANY": "company", "EMPLOYER": "company", "PHONE": "phone", "PLACE": "place", "POSTCODE": "place",
              "ADDRESS": "place", "NINO": "secret", "IP": "other", "REF": "other", "URL": "other", "USER": "name",
              "HOST": "other", "ROLE": "other"}
NOT_PLACES = {"remote", "hybrid", "uk", "united kingdom", "england", "wales", "scotland", "anywhere", "home", "onsite",
              "on-site", "various", "nationwide"}


def entropy(s: str) -> float:
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in (s.count(ch) for ch in set(s)))


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", (s or "").lower())


def _in_placeholder(text: str, start: int, end: int) -> bool:
    """True when [start, end) is the inner text of a ``<TAG>`` placeholder we emitted.

    Placeholders are our own tokens, not personal data: a company genuinely called "Path" must
    never match the word inside the path tag it already replaced (``<PATH>``).
    """
    if start <= 0 or end >= len(text) or text[start - 1] != "<" or text[end] != ">":
        return False
    return PLACEHOLDER_RE.fullmatch(text[start - 1:end + 1]) is not None


# ------------------------------------------------------------------ known literals
_cache: dict = {"key": None, "at": 0.0, "val": None}


def _collect(obj, keys, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in keys and isinstance(v, str):
                out.append(v)
            else:
                _collect(v, keys, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect(v, keys, out)


def known_literals(refresh: bool = False) -> dict[str, list[str]]:
    """{kind: [values]} of personal strings to hide. Cached for 60 s per LEGWORK_HOME."""
    legacy_home = Path.home() / compat.LEGACY_DEFAULT_HOME
    key = str(paths.home()) + (f"|{legacy_home}" if legacy_home.exists() else "")
    if not refresh and _cache["key"] == key and time.time() - _cache["at"] < 60 and _cache["val"] is not None:
        return {**_cache["val"], "KEY": _api_keys()}
    lit: dict[str, list[str]] = {"NAME": [], "EMAIL": [], "PHONE": [], "PLACE": [], "EMPLOYER": [], "COMPANY": [],
                                 "ROLE": [], "USER": [], "HOST": []}
    prefs, cv = {}, {}
    try:
        prefs = json.loads(paths.prefs_file().read_text(encoding="utf-8"))
    except Exception:
        pass
    try:
        cv = json.loads(paths.cv_content_file().read_text(encoding="utf-8"))
    except Exception:
        pass
    cand = prefs.get("candidate") or {}
    for name in {cand.get("name"), cv.get("name")} - {None, ""}:
        lit["NAME"].append(name)
        lit["NAME"] += [t for t in re.split(r"[\s.\-_]+", name) if len(t) >= 3]
    for k in ("apply_email", "monitored_email", "email"):
        if cand.get(k):
            lit["EMAIL"].append(cand[k])
            local = cand[k].split("@")[0]
            if len(local) >= 4:
                lit["NAME"].append(local)
    if cand.get("phone"):
        lit["PHONE"].append(cand["phone"])
    if cand.get("linkedin"):
        lit["NAME"].append(cand["linkedin"])
    places = [cand.get("base_location"), (prefs.get("location") or {}).get("search_town")]
    places += [x for x in ((prefs.get("location") or {}).get("commutable") or []) if isinstance(x, str)]
    for part in str(cv.get("contact") or "").split("|"):
        part = part.strip()
        if EMAIL_RE.fullmatch(part):
            lit["EMAIL"].append(part)
        elif PHONE_RE.search(part):
            lit["PHONE"].append(part)
        elif "/" not in part.split("(")[0] and re.fullmatch(r"[A-Za-z][A-Za-z .'\-]{2,40}", part.split("(")[0].strip()):
            places.append(part.split("(")[0].strip())          # "Bristol (remote / hybrid)" -> Bristol
    for place in places:
        if place and len(place.strip()) >= 3 and place.strip().lower() not in NOT_PLACES:
            lit["PLACE"].append(place)
    emp: list[str] = []
    _collect(cv, {"company", "employer", "organisation", "organization", "school", "institution", "university"}, emp)
    lit["EMPLOYER"] += [x for x in emp if len(x.strip()) >= 3]
    try:
        if paths.db_path().exists():
            c = sqlite3.connect(str(paths.db_path()), timeout=2)
            for (co,) in c.execute("SELECT DISTINCT company FROM jobs UNION SELECT DISTINCT company FROM applications"):
                if co and len(co.strip()) >= 3:
                    lit["COMPANY"].append(co.strip())
            for (ti,) in c.execute("SELECT DISTINCT title FROM applications"):     # roles the person applied for
                if ti and len(ti.strip()) >= 6:
                    lit["ROLE"].append(ti.strip())
            for (loc,) in c.execute("SELECT DISTINCT j.location FROM jobs j JOIN applications a ON a.job_id=j.job_id"):
                for piece in re.split(r"[,/;()]", loc or ""):
                    piece = piece.strip()
                    if len(piece) >= 3 and piece.lower() not in NOT_PLACES and not re.search(r"\d", piece):
                        lit["PLACE"].append(piece)
            c.close()
    except Exception:
        pass
    users = set()
    try:
        users.add(getpass.getuser())
    except Exception:
        pass
    for v in (os.environ.get("USERNAME"), os.environ.get("USER")):
        if v:
            users.add(v)
    for v in (os.environ.get("USERPROFILE"), os.environ.get("HOME")):
        if v:
            users.add(Path(v).name)
    lit["USER"] = [u for u in users if u and len(u) >= 3 and u.lower() not in ("root", "user", "admin", "home")]
    try:
        hn = socket.gethostname()
        if hn and len(hn) >= 3 and hn.lower() != "localhost":
            lit["HOST"].append(hn)
    except Exception:
        pass
    for k in lit:   # de-dup, longest first
        lit[k] = sorted({v.strip() for v in lit[k] if v and v.strip()}, key=len, reverse=True)
    _cache.update(key=key, at=time.time(), val=lit)
    return {**lit, "KEY": _api_keys()}


def _api_keys() -> list[str]:
    """Configured job-board API keys (environment + preferences.json), longest first. Read fresh, never cached."""
    try:
        from . import sources
        prefs = {}
        try:
            prefs = json.loads(paths.prefs_file().read_text(encoding="utf-8"))
        except Exception:
            pass
        return sorted(sources.configured_key_values(prefs), key=len, reverse=True)
    except Exception:
        return []


def _path_variants(p) -> list[str]:
    s = str(p).rstrip("\\/")
    if not s or len(s) < 4:
        return []
    return sorted({s, s.replace("\\", "/"), s.replace("/", "\\")}, key=len, reverse=True)


def _sep_variant(value: str) -> str:
    """'Alex Morgan' -> regex matching 'alex morgan', 'alex.morgan', 'alex_morgan', 'AlexMorgan'."""
    toks = [re.escape(t) for t in re.split(r"[\s.\-_]+", value) if t]
    return r"[\s._\-]?".join(toks)


# ------------------------------------------------------------------ redactor
class Redactor:
    def __init__(self, literals: dict | None = None, extra: list[str] | None = None):
        self.literals = literals if literals is not None else known_literals()
        self.extra = [x for x in (extra or []) if x and x.strip()]
        self.map: dict[tuple, str] = {}
        self.counts: dict[str, int] = {}
        self._n: dict[str, int] = {}

    # placeholder helpers
    def _tag(self, kind: str, value: str, numbered: bool = True) -> str:
        if not numbered:
            self._count(kind)
            return f"<{kind}>"
        k = (kind, _norm(value) or value)
        if k not in self.map:
            self._n[kind] = self._n.get(kind, 0) + 1
            self.map[k] = f"<{kind}_{self._n[kind]}>"
        self._count(kind)
        return self.map[k]

    def _count(self, kind):
        c = KIND_COUNT.get(kind, "other")
        self.counts[c] = self.counts.get(c, 0) + 1

    def _sub(self, rx, text, fn):
        return rx.sub(fn, text)

    def _literal(self, pat: str, text: str, kind: str, numbered: bool, value: str) -> str:
        """Tag one known literal, but never inside a ``<TAG>`` we already emitted.

        Without the guard a company called "Path" matches the word in the path tag it replaced
        and turns ``<PATH>`` into ``<<COMPANY_1>>``, losing the path.
        """
        def repl(m):
            if _in_placeholder(text, *m.span()):
                return m.group(0)
            return self._tag(kind, value, numbered)
        return re.sub(pat, repl, text, flags=re.I)

    def scrub(self, text) -> str:
        if text is None:
            return ""
        t = str(text)
        # 0. configured API keys, wherever they appear (even inside a URL)
        for v in self.literals.get("KEY", []):
            if len(v) >= 6:
                t = t.replace(v, self._tag("SECRET", "", False))
        # 1. known paths (package / Legwork home / APPDATA / user home)
        for v in _path_variants(PKG_DIR):
            t = re.sub(re.escape(v) + r"([\\/][^\s\"'<>|)\]]*)?",
                       lambda m: "legwork" + (m.group(1) or "").replace("\\", "/"), t, flags=re.I)
        legacy_home = Path.home() / compat.LEGACY_DEFAULT_HOME
        for v in {variant for base in (paths.home(), legacy_home) for variant in _path_variants(base)}:
            t = re.sub(re.escape(v) + r"((?:[\\/][^\s\"'<>|)\]\\/]+)*)",
                       lambda m: self._home_tag(m.group(1)), t, flags=re.I)
        for env in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME"):
            for v in _path_variants(os.environ.get(env) or ""):
                t = re.sub(re.escape(v) + r"([\\/][^\s\"'<>|)\]]*)?", lambda m: self._tag("PATH", "", False), t, flags=re.I)
        # 2. URLs: drop query + fragment; keep host only for allow-listed boards / AI vendors
        t = URL_RE.sub(self._url, t)
        # 3. any other path (before literals, so a user name inside one can't split it)
        t = UNC_RE.sub(lambda m: self._tag("PATH", "", False), t)
        t = WINPATH_RE.sub(lambda m: self._tag("PATH", "", False), t)
        t = POSIXPATH_RE.sub(lambda m: self._tag("PATH", "", False), t)
        # 3b. secrets
        t = SECRET_RE.sub(lambda m: self._tag("SECRET", "", False), t)
        # 4. e-mails (before names so alex.morgan@... becomes one tag)
        t = EMAIL_RE.sub(lambda m: self._tag("EMAIL", m.group(0)), t)
        # 5. known literals
        for v in self.extra:
            t = re.sub(r"(?i)" + re.escape(v), lambda m: self._tag("REDACTED", v, False), t)
        order = (("EMPLOYER", True), ("COMPANY", True), ("ROLE", True), ("HOST", False), ("USER", False),
                 ("NAME", False), ("PHONE", True), ("PLACE", False))
        for kind, numbered in order:
            for v in self.literals.get(kind, []):
                if len(v) < 3:
                    continue
                pat = (r"(?<!\w)" + _sep_variant(v) + r"(?!\w)") if kind in ("NAME", "USER") else (
                    r"(?<!\w)" + re.escape(v) + r"(?!\w)")
                t = self._literal(pat, t, kind, numbered, v)
        # 6. other personal patterns
        t = PHONE_RE.sub(lambda m: self._tag("PHONE", m.group(0)), t)
        t = NINO_RE.sub(lambda m: self._tag("NINO", "", False), t)
        t = POSTCODE_RE.sub(lambda m: self._tag("POSTCODE", "", False), t)
        t = ADDRESS_RE.sub(lambda m: self._tag("ADDRESS", "", False), t)
        t = ADDRESS_LC_RE.sub(lambda m: self._tag("ADDRESS", "", False), t)
        # 8. IPs, session ids, long random strings
        t = IP_RE.sub(lambda m: self._tag("IP", "", False), t)
        t = UUID_RE.sub(lambda m: self._tag("REF", "", False), t)
        t = LONG_RE.sub(lambda m: self._tag("SECRET", "", False) if entropy(m.group(0)) > 4.0 else m.group(0), t)
        return t

    def _home_tag(self, rest: str) -> str:
        self._count("PATH")
        parts = [p for p in re.split(r"[\\/]", rest or "") if p]
        # Legacy path values are data, but never preserve the retired branding in redacted output.
        return "<LEGWORK_HOME>" + ("/" + parts[-1] if parts else "")

    def _url(self, m) -> str:
        url = m.group(0)
        if url.lower().startswith("file:"):
            return self._tag("PATH", "", False)
        base = re.split(r"[?#]", url, 1)[0]
        host = re.sub(r"^https?://", "", base, flags=re.I).split("/", 1)[0].split(":")[0].lower()
        if host in ("127.0.0.1", "localhost"):
            return base
        if any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
            return base
        return self._tag("URL", "", False)

    def scrub_obj(self, obj):
        """Scrub every string inside a JSON-like structure (keys kept)."""
        if isinstance(obj, str):
            return self.scrub(obj)
        if isinstance(obj, list):
            return [self.scrub_obj(v) for v in obj]
        if isinstance(obj, dict):
            return {k: self.scrub_obj(v) for k, v in obj.items()}
        return obj


def scrub(text, literals=None) -> str:
    """One-off scrub (error log lines)."""
    try:
        return Redactor(literals).scrub(text)
    except Exception:  # never let redaction crash the thing that is reporting a crash
        return "<unredactable>"


# ------------------------------------------------------------------ leak scan
def leak_scan(text: str, literals: dict | None = None, extra: list[str] | None = None) -> list[dict]:
    """Spans of anything personal still in `text`: known literals (also spaced/dotted variants) and
    e-mail / phone / secret / NI number / drive-path patterns. Empty list = safe to share."""
    lit = literals if literals is not None else known_literals()
    text = text or ""
    hits: list[dict] = []

    def add(s, e, kind):
        if _in_placeholder(text, s, e):
            return
        if not any(h["start"] <= s < h["end"] for h in hits):
            hits.append({"start": s, "end": e, "kind": kind, "text": text[s:e]})

    pairs = [(k, v) for k, vals in list(lit.items()) + [("REDACTED", extra or [])] for v in vals if v and len(v) >= 3]
    for kind, v in sorted(pairs, key=lambda kv: len(kv[1]), reverse=True):   # longest (most specific) first
        for m in re.finditer(r"(?i)(?<!\w)" + _sep_variant(v) + r"(?!\w)", text):
            add(m.start(), m.end(), kind)
    # normalised pass: "a l e x . m o r g a n" and similar
    idx = [i for i, ch in enumerate(text) if ch.isalnum()]
    flat = "".join(text[i].lower() for i in idx)
    for kind, vals in lit.items():
        if kind not in ("NAME", "EMAIL", "PHONE", "EMPLOYER"):
            continue
        for v in vals:
            n = _norm(v)
            if len(n) < 8:
                continue
            for m in re.finditer(re.escape(n), flat):
                add(idx[m.start()], idx[m.end() - 1] + 1, kind)
    for rx, kind in ((EMAIL_RE, "EMAIL"), (PHONE_RE, "PHONE"), (SECRET_RE, "SECRET"), (NINO_RE, "NINO"),
                     (POSTCODE_RE, "POSTCODE"), (ADDRESS_RE, "ADDRESS"), (ADDRESS_LC_RE, "ADDRESS"), (IP_RE, "IP"),
                     (WINPATH_RE, "PATH"), (UNC_RE, "PATH"), (POSIXPATH_RE, "PATH")):
        for m in rx.finditer(text):
            add(m.start(), m.end(), kind)
    return sorted(hits, key=lambda h: h["start"])
