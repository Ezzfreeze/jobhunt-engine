"""Opt-in Indeed advert reads through JobSpy's Indeed GraphQL client settings.

Off by default: ``review.indeed_api_max`` (requests per run, 0 = off, at most 40) turns it on.
The request headers - including the API key - are read at runtime from the installed ``jobspy``
package (``jobspy.indeed.constant.headers``). Nothing here stores, prints or logs that key; if
JobSpy is missing or carries no key, the route reports itself unavailable and every call returns
None so the caller's normal browser fallback applies.

Indeed's terms restrict automated access, so turning this on is the user's own choice. Requests are
sequential, at least 3 seconds apart, never retried, and the first 401/403/429 or challenge stops
the route for the rest of the run.
"""
from __future__ import annotations

import html as _html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from html.parser import HTMLParser
from typing import Any, Callable

ENDPOINT = "https://apis.indeed.com/graphql"
MAX_REQUESTS = 40          # hard ceiling per run, whatever the preference says
MIN_INTERVAL = 3.0         # seconds between requests
BATCH = 10                 # job keys per jobData request
TIMEOUT = 20
INDEED_SOURCES = {"indeed", "indeed-alert", "jobspy-indeed", "indeed-browser"}
_JK = re.compile(r"[A-Za-z0-9_-]{5,80}")
_CHALLENGE = re.compile(r"captcha|verify you are human|unusual traffic|cf-chl-|attention required|"
                        r"just a moment\.\.\.", re.I)
_JOB_FIELDS = "key title sourceEmployerName expired description { html } employer { name } recruit { viewJobUrl }"


# ------------------------------------------------------------------ JobSpy settings
def load_headers() -> dict | None:
    """A copy of JobSpy's Indeed headers, or None when JobSpy (or its key) is unavailable."""
    try:
        from jobspy.indeed import constant  # type: ignore
    except Exception:
        return None
    headers = getattr(constant, "headers", None)
    if not isinstance(headers, dict):
        return None
    out = {str(k): str(v) for k, v in headers.items() if v is not None}
    if not out.get("indeed-api-key", "").strip():
        return None
    return out


def available() -> bool:
    return load_headers() is not None


# ------------------------------------------------------------------ URLs / matching
def is_indeed_host(host: str) -> bool:
    host = (host or "").lower()
    return bool(re.search(r"(^|\.)indeed\.(com|co\.uk)$", host))


def is_indeed_job(job: dict) -> bool:
    if str((job or {}).get("source") or "").lower() in INDEED_SOURCES:
        return True
    return is_indeed_host(urllib.parse.urlsplit(str((job or {}).get("url") or "")).hostname or "")


def jk_from_url(url: str) -> str | None:
    """Indeed job key from /viewjob, /rc/clk, /pagead/clk or redirect wrappers (url=/u=/dest=)."""
    current = str(url or "").strip()
    for _ in range(4):
        if not current:
            return None
        try:
            parsed = urllib.parse.urlsplit(current)
            query = urllib.parse.parse_qs(parsed.query)
        except ValueError:
            return None
        if is_indeed_host(parsed.hostname or ""):
            for name in ("jk", "vjk"):
                for value in query.get(name, []):
                    if _JK.fullmatch(value.strip()):
                        return value.strip()
        nested = next((query[n][0] for n in ("url", "u", "dest", "target") if query.get(n)), None)
        if not nested or nested == current:
            return None
        current = urllib.parse.unquote(nested)
    return None


def country_for(url: str, default: str = "GB") -> str:
    host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
    if host.endswith("indeed.co.uk"):
        return "GB"
    m = re.match(r"^([a-z]{2})\.indeed\.com$", host)
    if m:
        return "GB" if m.group(1) == "uk" else m.group(1).upper()
    if host in ("indeed.com", "www.indeed.com"):
        return "US"
    return default


def _norm(value: str) -> str:
    value = _html.unescape(str(value or "")).casefold().replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9]+", value))


def similarity(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 8 and short in long_:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


class _Text(HTMLParser):
    _BLOCKS = {"br", "div", "p", "li", "ul", "ol", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section"}
    _SKIP = {"script", "style", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif not self._skip and tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif not self._skip and tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def description_text(markup: str | None) -> str:
    p = _Text()
    try:
        p.feed(markup or "")
        p.close()
    except Exception:
        return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]*>", " ", markup or ""))).strip()
    lines = (re.sub(r"[ \t\r\f\v]+", " ", x).strip() for x in "".join(p.parts).split("\n"))
    return "\n".join(x for x in lines if x)


def _company(job: dict) -> str:
    emp = job.get("employer")
    return str((emp.get("name") if isinstance(emp, dict) else None) or job.get("sourceEmployerName") or "")


# ------------------------------------------------------------------ the per-run client
class IndeedApi:
    """One per advert-read run: capped, paced, stops for the run on a block."""

    def __init__(self, rc: dict, *, log: Callable = print, opener: Callable | None = None,
                 sleep: Callable[[float], None] = time.sleep, monotonic: Callable[[], float] = time.monotonic,
                 headers_loader: Callable[[], dict | None] = load_headers):
        try:
            self.limit = max(0, min(MAX_REQUESTS, int((rc or {}).get("indeed_api_max", 0) or 0)))
        except (TypeError, ValueError):
            self.limit = 0
        self.log, self._open = log, opener or urllib.request.urlopen
        self._sleep, self._mono = sleep, monotonic
        self.count = 0           # requests sent
        self.read = 0            # adverts returned by this route
        self.stopped = False
        self.stop_reason = ""
        self._headers = None
        self._last: float | None = None
        self._jobs: dict[str, dict] = {}     # jk (casefolded) -> raw job
        self._missing: set[str] = set()      # asked for, not returned
        self._lock = threading.Lock()
        if self.limit:
            self._headers = headers_loader()
            if self._headers is None:
                self.limit = 0
                self.log("Indeed API reads unavailable: JobSpy (with its Indeed client) is not installed")

    @property
    def enabled(self) -> bool:
        return bool(self.limit) and not self.stopped and self.count < self.limit

    def _stop(self, reason: str) -> None:
        if not self.stopped:
            self.stopped, self.stop_reason = True, reason
            self.log(f"Indeed API: {reason}; stopping Indeed API reads for this run")

    def _post(self, query: str, country: str) -> dict | None:
        with self._lock:
            if not self.enabled:
                return None
            if self._last is not None:
                wait = MIN_INTERVAL - (self._mono() - self._last)
                if wait > 0:
                    self._sleep(wait)
            self.count += 1
            headers = dict(self._headers or {})
            headers.update({"indeed-co": country, "indeed-locale": f"en-{country}"})
            req = urllib.request.Request(ENDPOINT, data=json.dumps({"query": query}).encode("utf-8"),
                                         headers=headers, method="POST")
            try:
                with self._open(req, timeout=TIMEOUT) as resp:
                    status = getattr(resp, "status", None) or resp.getcode()
                    body = resp.read(4_000_000).decode("utf-8", errors="replace")
            except urllib.error.HTTPError as e:
                status = e.code
                try:
                    body = e.read(8000).decode("utf-8", errors="replace")
                except Exception:
                    body = ""
            except Exception as e:
                self._last = self._mono()
                self.log(f"Indeed API request failed ({type(e).__name__})")
                return None
            self._last = self._mono()
            if status in (401, 403, 429):
                self._stop(f"HTTP {status}")
                return None
            try:
                payload = json.loads(body)
            except (TypeError, ValueError):
                if _CHALLENGE.search(body[:8000]):
                    self._stop("challenge page")
                else:
                    self.log(f"Indeed API returned a non-JSON response (HTTP {status})")
                return None
            if not isinstance(payload, dict):
                return None
            errs = payload.get("errors")
            if errs and _CHALLENGE.search(json.dumps(errs)[:4000]):
                self._stop("challenge")
                return None
            if status and status >= 400:
                self.log(f"Indeed API returned HTTP {status}")
                return None
            if errs and not payload.get("data"):
                msg = str((errs[0] or {}).get("message") if isinstance(errs[0], dict) else errs[0])[:120]
                self.log(f"Indeed API error: {msg}")
                return None
            return payload

    # -- batch by job key
    def fetch_keys(self, keys: list[str], country: str = "GB") -> None:
        todo = []
        for k in keys:
            k = str(k or "").strip()
            if _JK.fullmatch(k) and k.casefold() not in self._jobs and k.casefold() not in self._missing \
                    and k not in todo:
                todo.append(k)
        for i in range(0, len(todo), BATCH):
            chunk = todo[i:i + BATCH]
            q = ("query GetJobData { jobData(input: {jobKeys: %s}) { results { job { %s } } } }"
                 % (json.dumps(chunk), _JOB_FIELDS))
            payload = self._post(q, country)
            if payload is None:          # no retries: these keys fall back to the browser route this run
                self._missing.update(k.casefold() for k in todo[i:])
                return
            results = (((payload.get("data") or {}).get("jobData") or {}).get("results") or [])
            got = set()
            for r in results:
                job = (r or {}).get("job") if isinstance(r, dict) else None
                if isinstance(job, dict) and job.get("key"):
                    self._jobs[str(job["key"]).casefold()] = job
                    got.add(str(job["key"]).casefold())
            self._missing.update(k.casefold() for k in chunk if k.casefold() not in got)

    # -- title + company search, only on a strong single match
    def find_key(self, title: str, company: str, location: str = "", country: str = "GB") -> str | None:
        title, company = str(title or "").strip(), str(company or "").strip()
        if not title or not company:
            return None
        loc = f'location: {{where: {json.dumps(location)}, radius: 25, radiusUnit: MILES}} ' if location else ""
        q = ("query GetJobData { jobSearch(what: %s %slimit: 10 sort: RELEVANCE) "
             "{ results { job { %s } } } }" % (json.dumps(f"{title} {company}"), loc, _JOB_FIELDS))
        payload = self._post(q, country)
        if payload is None:
            return None
        results = (((payload.get("data") or {}).get("jobSearch") or {}).get("results") or [])
        scored = []
        for r in results:
            job = (r or {}).get("job") if isinstance(r, dict) else None
            if not isinstance(job, dict) or not job.get("key"):
                continue
            st, sc = similarity(job.get("title") or "", title), similarity(_company(job), company)
            if st >= 0.84 and sc >= 0.84:
                scored.append((st + sc, job))
        if not scored:
            return None
        scored.sort(key=lambda x: x[0], reverse=True)
        if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.04:
            return None          # ambiguous: never guess
        job = scored[0][1]
        self._jobs[str(job["key"]).casefold()] = job
        return str(job["key"])

    def prefetch(self, jobs: list[dict]) -> None:
        """Batch the job keys of the run's Indeed jobs so most adverts cost a shared request."""
        if not self.enabled:
            return
        by_country: dict[str, list[str]] = {}
        for j in jobs:
            if is_indeed_job(j):
                k = jk_from_url(j.get("url") or "")
                if k:
                    by_country.setdefault(country_for(j.get("url") or ""), []).append(k)
        for country, keys in by_country.items():
            self.fetch_keys(keys, country)

    def fetch(self, job: dict) -> dict | None:
        """{'status': 'ok'|'closed', 'text', 'note', 'final_url'} or None (not handled - fall back)."""
        if not self.limit or not is_indeed_job(job):
            return None
        url = str(job.get("url") or "")
        country = country_for(url)
        key = jk_from_url(url)
        if key and key.casefold() not in self._jobs and key.casefold() not in self._missing:
            self.fetch_keys([key], country)
        if not key and self.enabled:
            where = str(job.get("location") or "")
            if not where:
                try:
                    where = (urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("l") or [""])[0]
                except ValueError:
                    where = ""
            key = self.find_key(job.get("title") or "", job.get("company") or "", where, country)
        raw = self._jobs.get(key.casefold()) if key else None
        if raw is None:
            return None
        view = (raw.get("recruit") or {}).get("viewJobUrl") if isinstance(raw.get("recruit"), dict) else None
        final_url = view if isinstance(view, str) and view.startswith("http") else \
            f"https://{'uk' if country == 'GB' else 'www'}.indeed.com/viewjob?jk={raw['key']}"
        if raw.get("expired") is True:
            return {"status": "closed", "text": "", "note": "Indeed API: posting has expired", "final_url": final_url}
        text = description_text(((raw.get("description") or {}) if isinstance(raw.get("description"), dict)
                                 else {}).get("html"))
        if not text:
            return None
        self.read += 1
        return {"status": "ok" if len(text) >= 200 else "thin", "text": text,
                "note": "source=indeed-api", "final_url": final_url}
