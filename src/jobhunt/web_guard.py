"""Request guard for the local dashboard.

* Every route: the ``Host`` header must be ``127.0.0.1:PORT`` or ``localhost:PORT`` (421 otherwise) -
  this stops DNS-rebinding pages from reading the dashboard or its token.
* ``/chat/*`` and ``/clientlog`` (POST only): exact ``Origin``, ``Sec-Fetch-Site: same-origin`` when
  present, the per-server-start ``X-JobHunt-Token`` (from the page's ``<meta name="jh-token">``),
  ``Content-Type: application/json``, a body cap and token-bucket rate limits.

``/action`` keeps its existing origin check (requiring the token there is a follow-up).
"""
from __future__ import annotations

import hmac
import secrets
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


def allow_host(host: str) -> None:
    """--allow-remote-chat: also accept this Host header value."""
    _extra_hosts.add(host.lower())


def reset() -> None:
    with _lock:
        _hits.clear()


def hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}"} | _extra_hosts


def origins(port: int) -> set[str]:
    return {f"http://{h}" for h in hosts(port)}


def host_ok(handler, port: int) -> bool:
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


def check(handler, port: int, *, chat: bool) -> tuple[bool, int, str]:
    """(ok, status, message). `chat` = the full guard for /chat/* and /clientlog."""
    if not host_ok(handler, port):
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
    if not hmac.compare_digest((h.get("X-JobHunt-Token") or "").encode(), TOKEN.encode()):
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
