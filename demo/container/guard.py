#!/usr/bin/env python3
"""Read-only reverse proxy: the ONLY public surface of the Legwork demo container.

The Legwork dashboard runs on 127.0.0.1 inside the container. This guard listens on 0.0.0.0:8080
(the Cloudflare Containers default port) and forwards a short allowlist of read-only GET pages to
it. Everything else is refused before it reaches the app:

* any method other than GET/HEAD -> 405 (default deny; HEAD is sent upstream as GET, body dropped)
* routes that can write, run a subprocess or AI, reach the network, read files outside the demo,
  pair the browser companion, or hand out generated documents/exports -> 403
* any path that is not on the allowlist -> 404 (new app routes stay closed until reviewed here)
* paths with percent-encoding, backslashes, empty or dot segments -> 400 (no normalisation
  tricks: the app routes on the raw path with startswith(), so what we match is what it sees)

Every full HTML page gets a slim demo banner (static text, no user data, no inline script or
style: the styling is a same-origin stylesheet the guard serves itself, so it fits any CSP).
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

INSTALL_URL = "https://getlegwork.app/install"
BANNER_TEXT = "Demo with made-up data. Nothing you do is saved. Install Legwork to use it for real."
BANNER_CSS_PATH = "/__demo/banner.css"
BANNER_CSS = (
    ".lw-demo-banner{box-sizing:border-box;margin:0;padding:8px 16px;background:#e8f3ec;color:#173b29;"
    "font:500 13px/1.45 system-ui,-apple-system,'Segoe UI',sans-serif;text-align:center;"
    "border-bottom:1px solid #b6d2bf;position:relative;z-index:2147483000}"
    ".lw-demo-banner a{color:#14532d;font-weight:650;text-decoration:underline}"
    "@media (prefers-color-scheme:dark){.lw-demo-banner{background:#12261b;color:#d4ecdc;"
    "border-bottom-color:#2a4a36}.lw-demo-banner a{color:#9fe0b5}}"
).encode("utf-8")
BANNER_HTML = (
    f'<link rel="stylesheet" href="{BANNER_CSS_PATH}">'
    '<aside class="lw-demo-banner" role="note" aria-label="Demo notice">'
    'Demo with made-up data. Nothing you do is saved. '
    f'<a href="{INSTALL_URL}" target="_top" rel="noopener">Install Legwork</a> to use it for real.</aside>'
).encode("utf-8")

# ---------------------------------------------------------------------------------- route policy
# Exact read-only pages and fragments. Each one only renders the fictional demo database.
ALLOWED_EXACT = frozenset({
    "/", "/index.html",                 # Today / Discover / Pipeline board
    "/state",                           # board JSON polled by the page (counts, cards)
    "/read-progress",                   # progress of advert reads (read-only status)
    "/apply-queue/section",             # apply-queue HTML fragment (read-only render)
    "/prepared/section",                # prepared-applications HTML fragment
    "/stats", "/insights", "/commute", "/track-record",
    "/automations",                     # automation status page (actions are POST /action: 405)
    "/alerts-setup",                    # email-alert instructions page (export is denied below)
    "/profile",                         # profile page (diffs/saves/uploads are POST: 405/403)
    "/cv-studio",                       # CV Studio page (AI design, previews, exports denied)
    "/prep", "/stories",                # interview-prep hub and story bank pages
    "/favicon.svg", "/favicon.ico",
    "/brand/logo-mark.svg", "/brand/logo-mark-light.svg", "/brand/logo-mark-mono.svg",
    "/brand/logo-mark-mono-white.svg", "/brand/logo-wordmark.svg",
    "/brand/logo-wordmark-light.svg", "/brand/favicon.svg",
    "/assets/app.css", "/assets/chat.css", "/assets/chat.js", "/assets/studio.css", "/assets/studio.js",
    "/assets/fonts/Geist-Variable.woff2", "/assets/fonts/GeistMono-Variable.woff2",
})
# Interview-prep pages for one application / job (render only; generation is POST /prep/action).
ALLOWED_PATTERNS = (
    re.compile(r"/prep/\d{1,9}(?:/(?:practice|day))?/?"),
    re.compile(r"/prep/job/[A-Za-z0-9_-]{1,64}(?:/(?:practice|day))?/?"),
)

# Known routes that are refused with 403, with the reason (shown in the audit table and tests).
DENIED_EXACT = {
    "/action": "action dispatch: runs AI sweeps, Indeed/LinkedIn reads, IMAP alert poll, apply queue, cadence changes",
    "/clientlog": "stores client error reports (user text, stack details)",
    "/bug-report": "bug-report generation/saving",
    "/tasks": "task results can carry exception text and local paths",
    "/trust": "local AI-folder trust state",
    "/design": "dev design-loop page; reads a file from the app home",
    "/welcome": "first-run setup wizard (writes a draft profile)",
    "/connect-browser": "creates a browser-companion pairing code",
    "/alerts-setup/filters.xml": "export (generated Gmail filter file)",
}
DENIED_PREFIXES = {
    "/ext/": "browser companion bridge (pair-code, pair, status, control, poll, result, context)",
    "/welcome/": "setup wizard actions and pairing status",
    "/chat/": "Ask AI: calls providers, saves reports, applies proposals",
    "/profile/": "profile actions/upload, background job (CV parse) results",
    "/cv-studio/": "CV Studio AI action, draft previews, design exports",
    "/cover/": "generated cover letters (page, DOCX/PDF/TXT files) and generation status",
    "/cv/": "generated CV files (DOCX)",
    "/pdf/": "generated CV files (PDF)",
    "/prep/file/": "generated interview-prep exports (MD/DOCX/PDF)",
    "/prep/status/": "interview-prep generation status",
    "/prep/action": "interview-prep AI generation and saves",
    "/job-desc/": "raw advert text reads",
}

# Read-only renders that sit under a denied prefix, allowed only with a strictly shaped query.
# /profile/template-preview: CV Studio's template thumbnails (the fictional CV in a built-in
# template; served by the app with a sandbox CSP). The app joins `t` onto a directory path, so
# the guard only lets plain template/palette names through.
_NAME = r"[a-z0-9][a-z0-9_-]{0,40}"
QUERY_GATED = {
    "/profile/template-preview": re.compile(rf"t={_NAME}(?:&p=(?:{_NAME})?)?"),
}

ALLOW, DENY, UNKNOWN, INVALID = "allow", "deny", "unknown", "invalid"
_SAFE_PATH = re.compile(r"/[A-Za-z0-9._~/-]*")


def classify(path: str, query: str | None = None) -> tuple[str, str]:
    """Return (decision, reason) for a request path (and, for gated routes, its query string)."""
    if not _SAFE_PATH.fullmatch(path or ""):
        return INVALID, "unsupported characters or encoding in path"
    segments = path.split("/")[1:]
    if any(seg in (".", "..") for seg in segments) or "//" in path:
        return INVALID, "dot or empty path segments"
    if path in QUERY_GATED:
        if query is not None and QUERY_GATED[path].fullmatch(query):
            return ALLOW, "read-only template preview of the fictional CV (query validated)"
        return DENY, "template preview with an unexpected query"
    lowered = path.lower()
    # Deny checks are case-insensitive so /CV/x or /Ext/pair never slip past; allow is exact.
    for exact, reason in DENIED_EXACT.items():
        if lowered == exact or lowered == exact + "/":
            return DENY, reason
    for prefix, reason in DENIED_PREFIXES.items():
        if lowered.startswith(prefix):
            return DENY, reason
    if path == BANNER_CSS_PATH:
        return ALLOW, "demo banner stylesheet (served by the guard)"
    if path in ALLOWED_EXACT or (path != "/" and path.rstrip("/") in ALLOWED_EXACT and path.endswith("/")):
        return ALLOW, "read-only page"
    if any(p.fullmatch(path) for p in ALLOWED_PATTERNS):
        return ALLOW, "read-only interview-prep page"
    return UNKNOWN, "not part of the demo"


def _is_blocked(path: str) -> bool:
    return classify(path)[0] != ALLOW


# ------------------------------------------------------------------------------------ plumbing
HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "proxy-connection",
})
# Request headers worth forwarding; everything else (cookies, auth, origin tricks) is dropped.
FORWARD_REQUEST_HEADERS = frozenset({
    "accept", "accept-language", "user-agent", "if-none-match", "if-modified-since", "cache-control",
})
HEADER_LIMIT = 64 * 1024
RATE_MAX = 60
RATE_WINDOW = 10.0
SOCKET_TIMEOUT = 20
BANNER_SCAN_LIMIT = 512 * 1024
_RATE_LOCK = threading.Lock()
_RATE_HITS: dict[str, list[float]] = {}


def _client_ip(handler: BaseHTTPRequestHandler) -> str:
    """The Worker overwrites X-Forwarded-For with CF-Connecting-IP; fall back to the peer."""
    forwarded = handler.headers.get("X-Forwarded-For", "").split(",", 1)[0].strip()
    try:
        return str(ipaddress.ip_address(forwarded or handler.client_address[0]))
    except ValueError:
        return str(ipaddress.ip_address(handler.client_address[0]))


def _rate_allowed(ip: str, now: float | None = None) -> tuple[bool, int]:
    now = time.monotonic() if now is None else now
    with _RATE_LOCK:
        stale_before = now - RATE_WINDOW
        for key in list(_RATE_HITS):
            hits = [t for t in _RATE_HITS[key] if t > stale_before]
            if hits:
                _RATE_HITS[key] = hits
            else:
                del _RATE_HITS[key]
        hits = _RATE_HITS.setdefault(ip, [])
        if len(hits) >= RATE_MAX:
            return False, max(1, int(RATE_WINDOW - (now - hits[0]) + 0.999))
        hits.append(now)
        return True, 0


def _html_chunks(response):
    """Insert the banner right after <body ...> of full documents; fragments pass through untouched."""
    pending = b""
    done = False
    body_tag = re.compile(rb"<body\b[^>]*>", flags=re.IGNORECASE)
    while True:
        chunk = response.read(64 * 1024)
        if not chunk:
            break
        if done:
            yield chunk
            continue
        pending += chunk
        match = body_tag.search(pending)
        if match:
            yield pending[:match.end()] + BANNER_HTML + pending[match.end():]
            pending, done = b"", True
        elif len(pending) >= BANNER_SCAN_LIMIT:
            yield pending              # no <body> early on: not a page we decorate
            pending, done = b"", True
    if pending:
        yield pending


class _HeaderLimitExceeded(Exception):
    pass


class _HeaderCountingReader:
    def __init__(self, stream, initial_bytes: int):
        self._stream = stream
        self._bytes = initial_bytes
        self._in_headers = True

    def readline(self, size: int = -1):
        line = self._stream.readline(size)
        if self._in_headers:
            self._bytes += len(line)
            if self._bytes > HEADER_LIMIT:
                raise _HeaderLimitExceeded
            if line in (b"\r\n", b"\n", b""):
                self._in_headers = False
        return line

    def __getattr__(self, name):
        return getattr(self._stream, name)


class GuardHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "LegworkDemoGuard"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(SOCKET_TIMEOUT)

    def log_message(self, _format, *_args):
        return  # never log paths, queries or client addresses on a public demo

    def parse_request(self):
        original = self.rfile
        self.rfile = _HeaderCountingReader(original, len(self.raw_requestline))
        try:
            return super().parse_request()
        except _HeaderLimitExceeded:
            self.close_connection = True
            self._send_error(431, "Request headers are too large.")
            return False
        finally:
            self.rfile = original

    def do_GET(self):
        self._handle_read()

    def do_HEAD(self):
        self._handle_read()

    def do_POST(self):
        self._method_not_allowed()

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = do_CONNECT = do_POST

    def send_error(self, code, message=None, explain=None):
        if code == 501:  # unknown methods: default deny with a clear 405
            return self._method_not_allowed()
        self._send_error(code, message or "The request could not be processed.")

    def _send_error(self, code: int, message: str, extra_headers=()):
        headers = getattr(self, "headers", None)
        wants_html = headers is not None and "text/html" in headers.get("Accept", "").lower()
        if wants_html:
            escaped = (message.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                       .replace('"', "&quot;"))
            body = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width,initial-scale=1">'
                    '<title>Legwork demo</title></head><body>' + BANNER_HTML.decode("utf-8") +
                    '<main style="font:16px/1.5 system-ui,sans-serif;max-width:36rem;margin:10vh auto;padding:1rem">'
                    f'<h1>Not available in the demo</h1><p>{escaped}</p>'
                    '<p><a href="/">Back to the demo</a></p></main></body></html>').encode("utf-8")
            ctype = "text/html; charset=utf-8"
        else:
            body = json.dumps({"ok": False, "error": message}).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Robots-Tag", "noindex")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in extra_headers:
            self.send_header(name, value)
        self.send_header("Connection", "close")
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(body)

    def _method_not_allowed(self):
        # Read (and discard) a small body first so the client gets the 405 rather than a reset.
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if 0 < length <= 64 * 1024:
                self.rfile.read(length)
        except (OSError, ValueError):
            pass
        self._send_error(405, "Only GET and HEAD are available in this demo. Nothing you do is saved.",
                         extra_headers=(("Allow", "GET, HEAD"),))

    def _handle_read(self):
        self.close_connection = True
        if "\r" in self.path or "\n" in self.path or not self.path.startswith("/"):
            self._send_error(400, "Invalid request path.")  # also rejects absolute-form targets
            return
        parts = urlsplit(self.path)
        decision, _reason = classify(parts.path, parts.query)
        if decision == INVALID:
            self._send_error(400, "Invalid request path.")
            return
        if decision == DENY:
            self._send_error(403, "This part of Legwork is switched off in the demo. Install Legwork to use it.")
            return
        if decision == UNKNOWN:
            self._send_error(404, "This page is not part of the demo.")
            return
        allowed, retry = _rate_allowed(_client_ip(self))
        if not allowed:
            self._send_error(429, "Too many requests. Please wait a few seconds and try again.",
                             extra_headers=(("Retry-After", str(retry)),))
            return
        if parts.path == BANNER_CSS_PATH:
            self._send_static(BANNER_CSS, "text/css; charset=utf-8")
            return
        target = parts.path + ("?" + parts.query if parts.query else "")
        try:
            self._proxy(target)
        except (OSError, http.client.HTTPException, ValueError):
            try:
                self._send_error(502, "The demo dashboard is temporarily unavailable. Please try again shortly.")
            except OSError:
                pass

    def _send_static(self, body: bytes, ctype: str):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("X-Robots-Tag", "noindex")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _proxy(self, target: str):
        upstream = http.client.HTTPConnection(self.server.upstream_host, self.server.upstream_port,
                                              timeout=SOCKET_TIMEOUT)
        try:
            forwarded = {name: value for name, value in self.headers.items()
                         if name.lower() in FORWARD_REQUEST_HEADERS}
            forwarded["Host"] = f"{self.server.upstream_host}:{self.server.upstream_port}"
            forwarded["Accept-Encoding"] = "identity"
            # The dashboard has no HEAD handler; ask for GET and drop the body ourselves.
            upstream.request("GET", target, headers=forwarded)
            response = upstream.getresponse()
            html_response = "text/html" in (response.getheader("Content-Type", "") or "").lower()
            # Documents the app ships with their own CSP are sandboxed iframe previews (CV templates),
            # not pages: leave them untouched so the banner never fights their policy.
            decorate = html_response and not response.getheader("Content-Security-Policy")
            dynamic_hop = set()
            for value in response.headers.get_all("Connection", []) or []:
                dynamic_hop.update(t.strip().lower() for t in value.split(",") if t.strip())
            excluded = HOP_BY_HOP | dynamic_hop | {
                "content-length", "content-encoding", "x-robots-tag", "server", "date", "set-cookie",
            }
            no_body = self.command == "HEAD" or response.status in (204, 304) or 100 <= response.status < 200
            self.send_response(response.status, response.reason)
            for name, value in response.getheaders():
                if name.lower() not in excluded:
                    self.send_header(name, value)
            self.send_header("X-Robots-Tag", "noindex")
            self.send_header("Connection", "close")
            length = response.getheader("Content-Length")
            if decorate:
                length = None  # the banner changes the length
            chunked = length is None and not no_body
            if length is not None and not no_body:
                self.send_header("Content-Length", length)
            elif chunked:
                self.send_header("Transfer-Encoding", "chunked")
            elif self.command == "HEAD" and length is not None:
                self.send_header("Content-Length", length)
            self.end_headers()
            if not no_body:
                chunks = _html_chunks(response) if decorate else iter(lambda: response.read(64 * 1024), b"")
                for chunk in chunks:
                    if not chunk:
                        continue
                    if chunked:
                        self.wfile.write(f"{len(chunk):X}\r\n".encode("ascii") + chunk + b"\r\n")
                    else:
                        self.wfile.write(chunk)
                if chunked:
                    self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        finally:
            upstream.close()


def make_server(bind_host: str, bind_port: int, upstream_host: str, upstream_port: int):
    server = ThreadingHTTPServer((bind_host, bind_port), GuardHandler)
    server.daemon_threads = True
    server.upstream_host = upstream_host
    server.upstream_port = int(upstream_port)
    return server


def main():
    parser = argparse.ArgumentParser(description="Legwork demo read-only guard")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--upstream-host", default="127.0.0.1")
    parser.add_argument("--upstream-port", type=int, default=8090)
    args = parser.parse_args()
    server = make_server(args.host, args.port, args.upstream_host, args.upstream_port)
    print(f"Legwork demo guard on {args.host}:{args.port} -> {args.upstream_host}:{args.upstream_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
