"""Request guard: Host on every route; Origin / token / content type / size / rate on /chat/* and /clientlog."""
import json

from legwork import web_guard


def test_rebinding_host_is_refused_everywhere(chat_server):
    cl = chat_server()
    assert cl.get("/", headers={"Host": "evil.example:80"})[0] == 421
    assert cl.post("/action", {"action": "refresh"}, headers={"Host": f"attacker.test:{cl.port}"})[0] == 421
    assert cl.post("/chat/state", {}, headers={"Host": "rebind.test"})[0] == 421


def test_origin_rules(chat_server):
    cl = chat_server()
    assert cl.post("/chat/state", {}, headers={"Origin": None})[0] == 403
    assert cl.post("/chat/state", {}, headers={"Origin": "null"})[0] == 403
    assert cl.post("/chat/state", {}, headers={"Origin": "http://evil.example"})[0] == 403
    assert cl.post("/chat/state", {}, headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
    assert cl.post("/chat/state", {}, headers={"Origin": f"http://localhost:{cl.port}", "Host": f"localhost:{cl.port}"})[0] == 200


def test_token_content_type_and_size(chat_server):
    cl = chat_server()
    assert cl.post("/chat/state", {}, headers={"X-Legwork-Token": None})[0] == 403
    assert cl.post("/chat/state", {}, headers={"X-Legwork-Token": "nope"})[0] == 403
    assert cl.post("/chat/state", {}, headers={"Content-Type": "text/plain"})[0] == 403
    code, _ = cl.raw("/chat/send", b"{" + b" " * (70 * 1024) + b"}")
    assert code == 413
    code, _ = cl.raw("/clientlog", json.dumps({"message": "x" * (20 * 1024)}).encode())
    assert code == 413
    assert cl.post("/chat/state", {})[0] == 200


def test_rate_limit_429(chat_server, monkeypatch):
    cl = chat_server()
    monkeypatch.setitem(web_guard.LIMITS, "/clientlog", [(3, 60)])
    codes = [cl.post("/clientlog", {"message": "m", "page": "/"})[0] for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    code, body = cl.post("/clientlog", {"message": "m"})
    assert body["retry_at"] > 0


def test_action_still_works_without_origin(chat_server):
    cl = chat_server()
    code, body = cl.post("/action", {"action": "kick"}, headers={"Origin": None, "X-Legwork-Token": None})
    assert code == 200 and body["ok"]


def test_token_in_page_meta_and_never_logged(chat_server):
    from legwork import paths, errlog
    cl = chat_server()
    code, html = cl.get("/")
    assert code == 200 and f'<meta name="jh-token" content="{web_guard.TOKEN}">'.encode() in html
    cl.post("/chat/state", {}, headers={"X-Legwork-Token": "wrong"})
    errlog.record("app", "warning", "after request", where="t")
    log = paths.errors_log().read_text(encoding="utf-8") if paths.errors_log().exists() else ""
    assert web_guard.TOKEN not in log


def test_security_headers(chat_server):
    import urllib.request
    cl = chat_server()
    with urllib.request.urlopen(cl.origin + "/stats", timeout=30) as r:
        assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["Referrer-Policy"] == "no-referrer"


def test_lan_bind_serves_pages_to_any_host_but_keeps_chat_strict(chat_server, monkeypatch):
    """serve --host 0.0.0.0: a browser on the LAN sends Host 192.168.x.y:PORT or mypc.local:PORT."""
    from legwork import app
    cl = chat_server()
    monkeypatch.setattr(app, "HOST", "0.0.0.0")
    monkeypatch.setattr(web_guard.socket, "gethostname", lambda: "mypc")
    monkeypatch.setattr(web_guard.socket, "getfqdn", lambda: "mypc.lan")
    monkeypatch.setattr(web_guard.socket, "gethostbyname_ex", lambda h: (h, [], ["192.168.1.20"]))
    web_guard.set_bind("0.0.0.0")
    for host in (f"192.168.1.20:{cl.port}", f"mypc.local:{cl.port}", f"127.0.0.1:{cl.port}"):
        assert cl.get("/", headers={"Host": host})[0] == 200, host
        assert cl.get("/stats", headers={"Host": host})[0] == 200, host
    # DNS rebinding: an attacker's name resolving to this PC must not read pages
    assert cl.get("/profile", headers={"Host": f"evil.example:{cl.port}"})[0] == 421
    lan = f"192.168.1.20:{cl.port}"
    assert cl.post("/chat/state", {}, headers={"Host": lan, "Origin": f"http://{lan}"})[0] == 421
    assert cl.post("/chat/state", {})[0] == 200


def test_loopback_bind_still_refuses_rebinding(chat_server):
    cl = chat_server()
    web_guard.set_bind("127.0.0.1")
    assert cl.get("/", headers={"Host": f"192.168.1.20:{cl.port}"})[0] == 421


def test_allow_remote_chat_accepts_real_lan_host_values(monkeypatch):
    monkeypatch.setattr(web_guard.socket, "gethostname", lambda: "mypc")
    monkeypatch.setattr(web_guard.socket, "getfqdn", lambda: "mypc.lan")
    monkeypatch.setattr(web_guard.socket, "gethostbyname_ex", lambda h: (h, [], ["192.168.1.20", "127.0.0.1"]))
    web_guard.allow_bind_hosts("0.0.0.0", 8765)
    hs = web_guard.hosts(8765)
    assert {"192.168.1.20:8765", "mypc:8765", "mypc.local:8765", "mypc.lan:8765"} <= hs
    assert "0.0.0.0:8765" not in hs
