"""Tests for the demo guard. Run from demo/: python -m pytest container/test_guard.py -q"""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guard  # noqa: E402


class FakeDashboard(BaseHTTPRequestHandler):
    """Stands in for `legwork serve`: records every request that reaches it."""
    protocol_version = "HTTP/1.1"
    requests: list[tuple[str, str, dict]] = []

    def log_message(self, *_args):
        pass

    def _reply(self, status, body, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "upstream=1")
        self.send_header("X-Upstream", "fixture")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.requests.append((self.command, self.path, dict(self.headers)))
        path = self.path.split("?")[0]
        if path == "/assets/fonts/Geist-Variable.woff2":
            return self._reply(200, b"\x00\x01\x02font", "font/woff2")
        if path == "/apply-queue/section":
            return self._reply(200, b'<div class="aq">fragment</div>', "text/html; charset=utf-8")
        if path == "/profile/template-preview":
            body = b"<!doctype html><html><body><main>cv</main></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/state":
            return self._reply(200, b'{"ok":true}', "application/json")
        body = (b'<!doctype html><html><head><title>Fixture</title></head>'
                b'<body class="app"><main>Welcome ' + path.encode() + b'</main></body></html>')
        self._reply(200, body, "text/html; charset=utf-8")

    # A real dashboard would accept these; the guard must never let them through.
    def do_POST(self):
        self.requests.append((self.command, self.path, dict(self.headers)))
        self._reply(200, b"{}", "application/json")

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_POST


@pytest.fixture
def port():
    FakeDashboard.requests = []
    guard._RATE_HITS.clear()
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeDashboard)
    upstream.daemon_threads = True
    proxy = guard.make_server("127.0.0.1", 0, "127.0.0.1", upstream.server_port)
    threads = [threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True) for s in (upstream, proxy)]
    for t in threads:
        t.start()
    try:
        yield proxy.server_port
    finally:
        for s in (proxy, upstream):
            s.shutdown()
            s.server_close()


def request(port, method="GET", path="/", headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, body=body, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data


# ------------------------------------------------------------------------------------ allowed
@pytest.mark.parametrize("path", [
    "/", "/stats", "/insights", "/commute", "/track-record", "/automations", "/alerts-setup",
    "/profile", "/cv-studio", "/prep", "/stories", "/prep/12", "/prep/12/practice", "/prep/job/abc_1/day",
    "/stats?range=30",
])
def test_read_only_pages_render_with_banner(port, path):
    status, headers, body = request(port, path=path)
    assert status == 200
    assert b"Welcome" in body
    assert guard.BANNER_TEXT.split(" Install")[0].encode() in body
    assert guard.INSTALL_URL.encode() in body
    # banner sits right after <body ...> and carries no inline script/style
    after_body = body.split(b'<body class="app">', 1)[1]
    assert after_body.startswith(guard.BANNER_HTML)
    assert b"<script" not in guard.BANNER_HTML and b"style=" not in guard.BANNER_HTML
    assert headers["x-robots-tag"] == "noindex"
    assert "set-cookie" not in headers
    assert headers["x-upstream"] == "fixture"


def test_fragments_and_json_and_binary_are_not_decorated(port):
    _s, _h, frag = request(port, path="/apply-queue/section")
    assert frag == b'<div class="aq">fragment</div>'
    _s, _h, state = request(port, path="/state")
    assert json.loads(state) == {"ok": True}
    status, _h, font = request(port, path="/assets/fonts/Geist-Variable.woff2")
    assert status == 200 and font == b"\x00\x01\x02font"


def test_banner_stylesheet_is_served_by_guard(port):
    status, headers, body = request(port, path=guard.BANNER_CSS_PATH)
    assert status == 200 and headers["content-type"].startswith("text/css")
    assert b".lw-demo-banner" in body
    assert not FakeDashboard.requests


def test_head_is_forwarded_as_get_without_body(port):
    status, headers, body = request(port, method="HEAD", path="/stats")
    assert status == 200 and body == b""
    assert FakeDashboard.requests[-1][0] == "GET"


def test_only_safe_request_headers_are_forwarded(port):
    request(port, path="/", headers={"Cookie": "a=b", "Authorization": "Bearer x", "Origin": "https://evil.example",
                                     "X-Legwork": "1", "X-Legwork-Token": "t", "Accept": "text/html"})
    sent = {k.lower() for k in FakeDashboard.requests[-1][2]}
    assert not sent & {"cookie", "authorization", "origin", "x-legwork", "x-legwork-token", "x-forwarded-for"}
    assert "accept" in sent


# ------------------------------------------------------------------------------- method deny
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS", "PROPFIND"])
@pytest.mark.parametrize("path", ["/", "/action", "/profile/action", "/ext/pair", "/chat/send"])
def test_non_get_methods_are_405_before_upstream(port, method, path):
    status, headers, body = request(port, method=method, path=path, body=b'{"action":"run"}',
                                    headers={"Accept": "application/json", "Content-Type": "application/json"})
    assert status == 405
    assert json.loads(body)["ok"] is False
    assert not FakeDashboard.requests


# --------------------------------------------------------------------------------- path deny
DENIED = [
    # writes / actions / AI
    "/action", "/welcome/action", "/profile/action", "/profile/upload", "/prep/action", "/cv-studio/action",
    "/chat/send", "/chat/stream", "/chat/proposal", "/chat/report/draft", "/clientlog", "/bug-report",
    # browser companion bridge, pairing, native endpoints
    "/ext/pair-code", "/ext/pair", "/ext/status", "/ext/control", "/ext/poll", "/ext/result", "/ext/context",
    "/welcome", "/welcome/pair-status", "/welcome/later", "/connect-browser",
    # generated documents and exports
    "/cv/job123", "/pdf/job123", "/cover/job123", "/cover/job123/docx", "/cover/job123/pdf", "/cover/job123/status",
    "/prep/file/app-1.pdf", "/prep/file/job-x.md", "/prep/status/app-1",
    "/cv-studio/draft-preview", "/cv-studio/export/my-design.json", "/alerts-setup/filters.xml",
    # private previews / raw reads / internal
    "/profile/job/abc", "/profile/template-preview", "/job-desc/abc", "/tasks", "/trust", "/design",
    # case variants
    "/EXT/pair-code", "/Cv/job123", "/TASKS",
]


@pytest.mark.parametrize("path", DENIED)
def test_denied_routes_are_403_before_upstream(port, path):
    status, headers, body = request(port, path=path, headers={"Accept": "application/json"})
    assert status == 403, path
    assert json.loads(body)["ok"] is False
    assert headers["cache-control"] == "no-store"
    assert not FakeDashboard.requests


def test_denied_html_page_is_friendly_and_bannered(port):
    status, _h, body = request(port, path="/cover/job123", headers={"Accept": "text/html"})
    assert status == 403
    assert guard.INSTALL_URL.encode() in body


@pytest.mark.parametrize("path", ["/nope", "/stats2", "/statsx/../cv/1", "/index.php", "/prep/abc"])
def test_unknown_routes_are_closed(port, path):
    status, _h, _b = request(port, path=path)
    assert status in (400, 404)
    assert not FakeDashboard.requests


@pytest.mark.parametrize("path", [
    "/stats/../tasks", "/tasks/../stats", "/%74asks", "/stats%2f..%2ftasks", "/stats/./x", "//cv/1",
    "/stats\\..\\tasks", "/prep/1/../../cv/2",
])
def test_encoded_and_dot_segment_tricks_are_rejected(port, path):
    status, _h, _b = request(port, path=path)
    assert status in (400, 403, 404)
    assert not FakeDashboard.requests


@pytest.mark.parametrize("query", ["t=modern&p=", "t=classic", "t=modern&p=forest"])
def test_template_preview_allowed_with_plain_names(port, query):
    status, headers, body = request(port, path="/profile/template-preview?" + query)
    assert status == 200
    assert b"lw-demo-banner" not in body  # sandboxed preview with its own CSP stays untouched
    assert "sandbox" in headers["content-security-policy"]
    assert FakeDashboard.requests[-1][1] == "/profile/template-preview?" + query


@pytest.mark.parametrize("query", ["", "t=../../x", "t=..%2f..%2fx", "t=a&p=b&photo=1", "t=user-x/../y", "p=a&t=b"])
def test_template_preview_rejects_odd_queries(port, query):
    status, _h, _b = request(port, path="/profile/template-preview" + ("?" + query if query else ""))
    assert status == 403
    assert not FakeDashboard.requests


def test_absolute_form_target_is_rejected(port):
    status, _h, _b = request(port, path="http://example.com/")
    assert status == 400
    assert not FakeDashboard.requests


def test_classify_audit_table_is_consistent():
    for path in DENIED:
        assert guard.classify(path)[0] == guard.DENY, path
    for path in guard.ALLOWED_EXACT:
        assert guard.classify(path)[0] == guard.ALLOW, path


def test_rate_limit_is_per_ip(port, monkeypatch):
    monkeypatch.setattr(guard, "RATE_MAX", 2)
    for _ in range(2):
        assert request(port, headers={"X-Forwarded-For": "203.0.113.4"})[0] == 200
    status, headers, _b = request(port, headers={"X-Forwarded-For": "203.0.113.4"})
    assert status == 429 and int(headers["retry-after"]) > 0
    assert request(port, headers={"X-Forwarded-For": "203.0.113.5"})[0] == 200
