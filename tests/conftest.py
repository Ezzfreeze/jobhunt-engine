import os

import pytest

# Advert reading runs after every `run`; in tests it would call a real AI CLI. Tests that
# exercise it opt back in with a fake provider.
os.environ.setdefault("LEGWORK_AUTO_READ", "0")
# Same for interview prep packs, built when an application reaches screening/interview.
os.environ.setdefault("LEGWORK_AUTO_PREP", "0")
# Apply-queue preparation runs in a background thread after a queue click; tests call it explicitly.
os.environ.setdefault("LEGWORK_AUTO_APPLYQ", "0")


@pytest.fixture(autouse=True)
def isolate_app_home(tmp_path, monkeypatch):
    """Every test starts with a temporary app home so old user settings cannot leak in."""
    monkeypatch.setenv("LEGWORK_HOME", str(tmp_path / "legwork-home"))
    import os
    from legwork import compat
    os.environ.pop(compat.LEGACY_HOME_ENV, None)
    os.environ.pop(compat.LEGACY_IMAP_PASSWORD_ENV, None)
    compat._LEGACY_ENV_USED.clear()
    compat._LEGACY_ENV_VALUES.clear()
    compat._SYNTHESIZED_ENV.clear()
    compat._LEGACY_HOME = None


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A throwaway Legwork home so tests never touch a real one."""
    h = tmp_path / "legwork-home"
    monkeypatch.setenv("LEGWORK_HOME", str(h))
    return h


@pytest.fixture(scope="session")
def demo_home(tmp_path_factory):
    """Build the fictional demo once for the whole session."""
    import os
    from legwork import demo
    h = tmp_path_factory.mktemp("demo")
    old = os.environ.get("LEGWORK_HOME")
    demo.build(h)
    if old is None:
        os.environ.pop("LEGWORK_HOME", None)
    else:
        os.environ["LEGWORK_HOME"] = old
    return h


@pytest.fixture()
def in_demo(demo_home, monkeypatch):
    monkeypatch.setenv("LEGWORK_HOME", str(demo_home))
    return demo_home


@pytest.fixture(autouse=True)
def fake_user_dirs(tmp_path, monkeypatch):
    """Every test gets a fake HOME / USERPROFILE / APPDATA so no real AI tool config is ever read or written."""
    u = tmp_path / "userhome"
    (u / "AppData" / "Roaming").mkdir(parents=True)
    (u / "AppData" / "Local").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(u))
    monkeypatch.setenv("USERPROFILE", str(u))
    monkeypatch.setenv("APPDATA", str(u / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(u / "AppData" / "Local"))
    monkeypatch.delenv("LEGWORK_FAKE_CHAT", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)   # native-messaging manifests land under the fake HOME
    from legwork import errlog, redact, web_guard
    errlog._last.clear(); errlog._skipped.clear()
    redact._cache.update(key=None, val=None)
    web_guard.reset()
    return u


@pytest.fixture(autouse=True)
def fake_user_credential_store(monkeypatch):
    """Never read or write the real Windows user environment (HKCU) from a test: saved API keys and
    IMAP passwords go to an in-memory store instead. Tests that need other behaviour patch over this."""
    from legwork import ai_routing
    store = {}
    monkeypatch.setattr(ai_routing, "_read_windows_user_env", lambda: dict(store))
    monkeypatch.setattr(ai_routing, "_persist_windows_user_env",
                        lambda name, value: store.__setitem__(name, value) or True)
    monkeypatch.setattr(ai_routing, "_delete_windows_user_env", lambda name: store.pop(name, None) is not None or True)
    return store


@pytest.fixture()
def chat_server(home, monkeypatch):
    """A live dashboard on an ephemeral port with a scripted FakeChat. Yields a small client."""
    import json as _json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from legwork import app, chat, chat_providers, demo

    demo.build(home)
    servers = []

    def start(script=None, read_only=False, chat_on=True, provider=None, **kw):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        srv.daemon_threads = True
        port = srv.server_address[1]
        monkeypatch.setattr(app, "PORT", port)
        monkeypatch.setattr(app, "READ_ONLY", read_only)
        p = provider or chat_providers.FakeChat(script or [], **kw)
        monkeypatch.setattr(app, "CHAT", chat.Chat(read_only=read_only, provider=p) if chat_on else None)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return Client(port, p)

    class Client:
        def __init__(self, port, provider):
            self.port, self.provider = port, provider
            from legwork import web_guard
            self.token = web_guard.TOKEN
            self.origin = f"http://127.0.0.1:{port}"

        def raw(self, path, body=None, headers=None, method=None):
            data = None if body is None else (body if isinstance(body, bytes) else _json.dumps(body).encode())
            h = {"Origin": self.origin, "X-Legwork-Token": self.token, "Content-Type": "application/json"}
            h.update(headers or {})
            removed_headers = {key.lower() for key, value in (headers or {}).items() if value is None}
            h = {k: v for k, v in h.items() if v is not None and k.lower() not in removed_headers}
            req = urllib.request.Request(self.origin + path, data=data, headers=h, method=method)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        def post(self, path, body=None, **kw):
            code, b = self.raw(path, body if body is not None else {}, **kw)
            try:
                return code, _json.loads(b or b"{}")
            except ValueError:
                return code, {"_raw": b}

        def get(self, path, headers=None):
            return self.raw(path, None, headers or {"Origin": None, "X-Legwork-Token": None, "Content-Type": None})

        def events(self, turn_id, after=0):
            code, b = self.raw("/chat/stream", {"turn_id": turn_id, "after": after})
            return [_json.loads(x) for x in b.decode().splitlines() if x.strip()]

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()
    from legwork import app as _app
    if _app.CHAT:
        _app.CHAT.shutdown()


@pytest.fixture()
def dashboard_server(home, monkeypatch):
    """Local dashboard HTTP server with per-test port and temporary Legwork home."""
    import threading
    from http.server import ThreadingHTTPServer
    from legwork import app, demo

    demo.build(home)
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    monkeypatch.setattr(app, "PORT", port)
    monkeypatch.setattr(app, "HOST", "127.0.0.1")
    monkeypatch.setattr(app, "CHAT", None)
    monkeypatch.setattr(app, "READ_ONLY", False)
    from legwork import web_guard
    web_guard.set_bind("127.0.0.1")
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()
    server.server_close()
