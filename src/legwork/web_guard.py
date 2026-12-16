"""Request guard for the local dashboard.

* Every route, when the dashboard is bound to loopback (the default): the ``Host`` header must be
  ``127.0.0.1:PORT`` or ``localhost:PORT`` (421 otherwise) - this stops DNS-rebinding pages from
  reading the dashboard or its token. With ``serve --host 0.0.0.0`` (or a LAN address) the pages are
  meant to be reached from other machines, so only ``/chat/*`` and ``/clientlog`` keep the Host check.
* ``/chat/*`` and ``/clientlog`` (POST only): exact ``Origin``, ``Sec-Fetch-Site: same-origin`` when
  present, the per-server-start token header (with its previous name accepted for compatibility), from the page,
  ``Content-Type: application/json``, a body cap and token-bucket rate limits.

``/action`` keeps its existing origin check (requiring the token there is a follow-up).
"""
from __future__ import annotations

import hmac
import secrets
import socket
import threading
import time

TOKEN = secrets.token_urlsafe(32)   # once per server start; never logged
BODY_MAX = 64 * 1024
CLIENTLOG_MAX = 16 * 1024
SECURITY_HEADERS = {"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}

# (capacity, window seconds) per bucket; several buckets may apply to one route
LIMITS = {
    "/chat/send": [(20, 600), (200, 86400)],
    "/chat/report/draft": [(10, 3600)],
    "/clientlog": [(20, 60)],
}
_lock = threading.Lock()
_hits: dict[str, list[float]] = {}
_extra_hosts: set[str] = set()
_bind = {"loopback": True}
LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")


def set_bind(host: str) -> None:
    """Record the address the server listens on (app.main)."""
    _bind["loopback"] = (host or "127.0.0.1").lower() in LOOPBACK


def allow_bind_hosts(host: str, port: int) -> None:
    """--allow-remote-chat: accept the Host values a LAN browser actually sends. For a wildcard bind
    that is this machine's name and addresses, never the literal ``0.0.0.0``."""
    names = {host}
    if host in ("0.0.0.0", "::", ""):
        names = set()
        try:
            hn = socket.gethostname()
            names |= {hn, f"{hn}.local", socket.getfqdn()}
            names |= set(socket.gethostbyname_ex(hn)[2])
        except OSError:
            pass
    for n in names:
        if n and n.lower() not in LOOPBACK and n not in ("0.0.0.0", "::"):
            allow_host(f"{n}:{port}")


def allow_host(host: str) -> None:
    """--allow-remote-chat: also accept this Host header value."""
    _extra_hosts.add(host.lower())


def reset() -> None:
    with _lock:
        _hits.clear()
    _bind["loopback"] = True
    _extra_hosts.clear()


def hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}"} | _extra_hosts


def origins(port: int) -> set[str]:
    return {f"http://{h}" for h in hosts(port)}


def host_ok(handler, port: int, chat: bool = False) -> bool:
    if not chat and not _bind["loopback"]:     # a LAN dashboard: any Host for the read-only pages
        return True
    return (handler.headers.get("Host") or "").strip().lower() in hosts(port)


def rate(route: str, now: float | None = None) -> tuple[bool, float | None]:
    """(allowed, retry_at epoch). Sliding-window counters, in memory."""
    now = now or time.time()
    rules = LIMITS.get(route)
    if not rules:
        return True, None
    with _lock:
        hist = _hits.setdefault(route, [])
        longest = max(w for _, w in rules)
        hist[:] = [t for t in hist if now - t < longest]
        for cap, win in rules:
            inside = [t for t in hist if now - t < win]
            if len(inside) >= cap:
                return False, inside[0] + win
        hist.append(now)
    return True, None


def check(handler, port: int, *, chat: bool, expected_token=None) -> tuple[bool, int, str]:
    """(ok, status, message). `chat` = the full guard for /chat/* and /clientlog."""
    if not host_ok(handler, port, chat):
        return False, 421, "misdirected request"
    if not chat:
        return True, 200, ""
    h = handler.headers
    origin = h.get("Origin")
    if not origin or origin == "null" or origin not in origins(port):
        return False, 403, "forbidden origin"
    sfs = h.get("Sec-Fetch-Site")
    if sfs and sfs != "same-origin":
        return False, 403, "cross-site request"
    from . import compat
    supplied_token = h.get("X-Legwork-Token") or h.get(compat.LEGACY_TOKEN_HEADER) or ""
    if not hmac.compare_digest(supplied_token.encode(), (expected_token or TOKEN).encode()):
        return False, 403, "bad token"
    if (h.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
        return False, 403, "content-type must be application/json"
    try:
        n = int(h.get("Content-Length") or 0)
    except ValueError:
        return False, 413, "bad length"
    cap = CLIENTLOG_MAX if handler.path.split("?")[0] == "/clientlog" else BODY_MAX
    if n > cap:
        return False, 413, "body too large"
    return True, 200, ""
