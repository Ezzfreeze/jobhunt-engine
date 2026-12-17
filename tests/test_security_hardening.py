"""Regression tests for the 16 Dec security review of the AI-models / IMAP work."""
import os
import subprocess

import pytest

from legwork import ai_routing, imap_alerts


def spec(**kw):
    base = {"provider": "openai-compat", "model": "gpt-x", "base_url": "https://api.example.com/v1",
            "api_key_env": "OPENAI_API_KEY"}
    base.update(kw)
    return base


@pytest.mark.parametrize("model", ["gpt&calc", 'a" & calc & "', "a b", "a|b", "a;b", "a`b`", "a%PATH%", "a^b", "a>b", "$(x)"])
def test_model_id_cannot_carry_shell_syntax(model):
    """A model id reaches `cmd.exe /c ... --model <id>` in Open AI session - it must be an identifier."""
    with pytest.raises(ValueError):
        ai_routing.validate_spec(spec(model=model))
    assert "&" not in subprocess.list2cmdline(["claude.exe", "--model", "gpt-6-luna"])


@pytest.mark.parametrize("model", ["gpt-6-luna", "deepseek-v4.1-flash", "qwen2.5-coder:14b", "meta/llama-3@latest", "claude-opus-5.5"])
def test_real_model_ids_still_validate(model):
    assert ai_routing.validate_spec(spec(model=model))["model"] == model


def test_ollama_model_id_is_checked_too():
    assert ai_routing.validate_spec("ollama:hermes3:8b") == "ollama:hermes3:8b"
    with pytest.raises(ValueError):
        ai_routing.validate_spec("ollama:x & calc")


@pytest.mark.parametrize("url", ["javascript:alert(1)", " data:text/html,hello", "VBscript:msgbox(1)", "JAVASCRIPT:alert(1)"])
def test_imported_job_urls_require_http_or_https(url):
    from legwork import imap_alerts
    assert not imap_alerts.is_job_url(url)
    assert imap_alerts.clean_url(url) == ""


def test_all_job_ingest_paths_reject_unsafe_scheme():
    from legwork import email_ingest, portals
    rows = email_ingest.normalize([{"title": "Analyst", "company": "Acme", "location": "Bristol",
                                    "url": "javascript:alert(1)//jobs/123"}])
    assert rows == []
    portal = type("Portal", (), {"key": "test", "board": "test"})()
    assert portals.to_job({"title": "Analyst", "url": "data:text/html,x"}, portal, "dream") is None


@pytest.mark.parametrize("url", ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "  javascript:alert(1)  ",
                                 "java	script:alert(1)", "javascript:alert(1)", "data:text/html,x",
                                 "DATA:text/html,x", "vbscript:msgbox(1)", "VBSCRIPT:msgbox(1)", "//evil.test/x",
                                 "/relative/only", "example.com/job"])
def test_safe_href_gives_no_link_for_unsafe_or_schemeless_urls(url):
    from legwork import ui
    assert ui.safe_href(url) == ""


def test_upsert_drops_unsafe_job_urls(home):
    from legwork import db, score
    c = db.init_db()
    j = score.score_job({"title": "Analyst", "company": "Acme", "url": " JAVASCRIPT:alert(1)//jobs/1"})
    db.upsert_job(c, j)
    assert c.execute("SELECT url FROM jobs WHERE job_id=?", (j["job_id"],)).fetchone()[0] is None


def test_safe_href_relative_paths_only_when_allowed():
    from legwork import ui
    assert ui.safe_href("/pdf/abc", allow_relative=True) == "/pdf/abc"
    assert ui.safe_href("//evil.test/x", allow_relative=True) == ""
    assert ui.safe_href(" https://jobs.example.test/a?b=1&c=2 ") == "https://jobs.example.test/a?b=1&amp;c=2"


def test_rendered_pages_emit_no_link_for_javascript_job_urls():
    from legwork import report
    html = report.render_applications([{"title": "Analyst", "company": "Acme", "stage": "applied",
                                        "url": " JavaScript:alert(1)"}])
    assert "javascript" not in html.lower() and "<a " not in html


def test_safe_href_rejects_non_http_schemes():
    from legwork import ui
    for url in ("javascript:alert(1)", "data:text/html,hello", "VBScript:msgbox(1)",
                " JAVASCRIPT:alert(1)", " https://jobs.example.test/open?q=1"):
        assert bool(ui.safe_href(url)) is url.strip().lower().startswith("https://")


@pytest.mark.parametrize("url", ["http://evil.example.com/v1", "https://user:pw@api.example.com/v1",
                                 "https://api.example.com/v1?key=1", "ftp://x/v1", "http://8.8.8.8/v1"])
def test_base_url_rejects_clear_text_internet_credentials_and_queries(url):
    assert ai_routing.base_url_error(url)
    with pytest.raises(ValueError):
        ai_routing.validate_spec(spec(base_url=url))


@pytest.mark.parametrize("url", ["https://api.example.com/v1", "http://127.0.0.1:11434/v1", "http://localhost:1234/v1",
                                 "http://192.168.1.20:8080/v1", "http://odinv2:8000/v1", "http://box.local/v1",
                                 "http://node.tail1234.ts.net/v1"])
def test_base_url_allows_https_and_local_http(url):
    assert ai_routing.base_url_error(url) == ""


def test_non_windows_secrets_persist_with_private_permissions(monkeypatch, tmp_path, home):
    monkeypatch.setattr(ai_routing.sys, "platform", "linux")
    result = ai_routing.save_env_key("CUSTOM_API_KEY", "private-key-value")
    path = home / "secrets.env"
    assert result["persisted"] and path.exists()
    assert "CUSTOM_API_KEY=private-key-value" in path.read_text(encoding="utf-8")
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600


def test_imap_saved_password_is_bound_to_host_and_host_change_blocks_scan(monkeypatch, home):
    from legwork import imap_alerts
    monkeypatch.setattr(ai_routing.sys, "platform", "linux")
    monkeypatch.setattr(imap_alerts.sys, "platform", "linux")
    prefs = {"alerts": {"imap_enabled": True, "imap_user": "user@example.test", "imap_host": "imap.old.test"}}
    result = imap_alerts.save_password("mail-secret", host="imap.old.test")
    assert result["persisted"]
    with pytest.raises(RuntimeError, match="server changed"):
        imap_alerts.fetch({"alerts": {"imap_user": "user@example.test", "imap_host": "imap.new.test"}},
                          client_factory=lambda *_: pytest.fail("must not connect with old password"))


def test_imap_save_with_changed_host_blocks_scans_until_tested(monkeypatch, home):
    from legwork import imap_alerts, profile_page
    monkeypatch.setattr(ai_routing.sys, "platform", "linux")
    monkeypatch.setattr(imap_alerts.sys, "platform", "linux")
    monkeypatch.delenv("LEGWORK_IMAP_PASSWORD_HOST", raising=False)
    old = {"alerts": {"imap_user": "user@example.test", "imap_host": "imap.old.test"}}
    new = {"alerts": {"imap_user": "user@example.test", "imap_host": "imap.new.test"}}
    monkeypatch.setenv("LEGWORK_IMAP_PASSWORD", "legacy-secret")      # an install from before host binding
    saved = {}
    monkeypatch.setattr(profile_page.profile, "load_prefs", lambda: old)
    monkeypatch.setattr(profile_page.profile, "save_prefs", lambda prefs, why: saved.update(prefs))
    monkeypatch.setattr(imap_alerts, "apply_config", lambda prefs, form: (new, []))
    code, result = profile_page.handle_action({"action": "imap_save", "form": {}})
    assert code == 200 and result["ok"]
    assert imap_alerts.password_host() == "imap.old.test"           # pinned to the old server first
    with pytest.raises(RuntimeError, match="server changed"):
        imap_alerts.fetch(new, client_factory=lambda *_: pytest.fail("password must not reach the new host"))
    # Test without re-entering the password is refused too
    monkeypatch.setattr(profile_page.profile, "load_prefs", lambda: new)
    monkeypatch.setattr(imap_alerts, "_open_imap", lambda *_a, **_k: pytest.fail("no connection without re-entry"))
    code, result = profile_page.handle_action({"action": "imap_test", "form": {}})
    assert not result["ok"] and "Re-enter" in result["error"]


def test_first_scan_of_a_legacy_install_binds_the_current_host(monkeypatch, home):
    from legwork import imap_alerts
    monkeypatch.setattr(imap_alerts.sys, "platform", "linux")
    monkeypatch.setattr(ai_routing.sys, "platform", "linux")
    monkeypatch.delenv("LEGWORK_IMAP_PASSWORD_HOST", raising=False)
    monkeypatch.setenv("LEGWORK_IMAP_PASSWORD", "legacy-secret")

    class Client:
        def login(self, *_): raise RuntimeError("stop here")
        def logout(self): pass
    with pytest.raises(Exception):
        imap_alerts.fetch({"alerts": {"imap_user": "u@example.test", "imap_host": "imap.cur.test"}},
                          client_factory=lambda *_: Client())
    assert imap_alerts.password_host() == "imap.cur.test"


def test_imap_reenter_password_persists_new_host_binding_after_success(monkeypatch, home):
    from legwork import imap_alerts
    monkeypatch.setattr(ai_routing.sys, "platform", "linux")
    monkeypatch.setattr(imap_alerts.sys, "platform", "linux")
    from legwork import profile_page
    old = {"alerts": {"imap_user": "user@example.test", "imap_host": "imap.old.test"}}
    new = {"alerts": {"imap_user": "user@example.test", "imap_host": "imap.new.test"}}
    monkeypatch.setattr(profile_page.profile, "load_prefs", lambda: old)
    from legwork import app as appmod
    monkeypatch.setattr(appmod, "SECRET_ACTIONS", appmod.SECRET_ACTIONS)
    monkeypatch.setattr(imap_alerts, "apply_config", lambda prefs, form: (new, []))
    class Client:
        def login(self, *_): pass
        def select(self, *_args, **_kwargs): return "OK", []
        def logout(self): pass
    monkeypatch.setattr(imap_alerts, "_open_imap", lambda *_args, **_kwargs: Client())
    code, result = profile_page.handle_action({"action": "imap_test", "form": {"imap_host": "imap.new.test"}, "password": "new-secret"})
    assert code == 200 and result["ok"]
    assert ai_routing._read_secret_file()["LEGWORK_IMAP_PASSWORD_HOST"] == "imap.new.test"


@pytest.mark.parametrize("name", ["LEGWORK_IMAP_PASSWORD", "PATH", "SSLKEYLOGFILE", "GITHUB_TOKEN",
                                  "AWS_SECRET_ACCESS_KEY", "HOME", "MONKEY"])
def test_only_key_named_variables_are_read_or_written(monkeypatch, name):
    monkeypatch.setenv(name, "secret-value")
    assert not ai_routing.cred_env_ok(name)
    with pytest.raises(ValueError):
        ai_routing._resolve_key(name)
    with pytest.raises(ValueError):
        ai_routing.save_env_key(name, "v", persist=False)
    # the model-list and test actions must not send it anywhere either
    assert ai_routing.list_models("https://attacker.example.com/v1", name)["ok"] is False
    assert ai_routing.test_provider(spec(api_key_env=name))["ok"] is False


def test_key_variables_still_work(monkeypatch):
    monkeypatch.delenv("MY_GATEWAY_API_KEY", raising=False)
    assert ai_routing.save_env_key("MY_GATEWAY_API_KEY", "abc123", persist=False)["ok"]
    assert ai_routing._resolve_key("MY_GATEWAY_API_KEY") == "abc123"
    assert ai_routing._resolve_key("PATH", override="typed-key") == "typed-key"   # a typed key is the user's own


def test_authenticated_requests_do_not_follow_redirects():
    import urllib.request
    h = ai_routing._NoRedirect()
    req = urllib.request.Request("https://api.example.com/v1/models", headers={"Authorization": "Bearer k"})
    assert h.redirect_request(req, None, 302, "Found", {}, "https://attacker.example.com/") is None


def test_capped_read():
    class R:
        def read(self, n):
            return b"x" * n
    with pytest.raises(ValueError):
        ai_routing.read_capped(R(), limit=10)


def test_imap_uses_a_verifying_tls_context(monkeypatch):
    import imaplib
    import ssl
    seen = {}

    def fake(host, timeout=None, ssl_context=None):
        seen.update(host=host, ctx=ssl_context)
        return object()
    monkeypatch.setattr(imaplib, "IMAP4_SSL", fake)
    imap_alerts._open_imap("imap.gmail.com", imaplib.IMAP4_SSL)
    assert seen["ctx"] is not None and seen["ctx"].verify_mode == ssl.CERT_REQUIRED and seen["ctx"].check_hostname


def test_saved_mail_password_is_not_sent_to_a_new_host(monkeypatch):
    monkeypatch.setenv(imap_alerts.ENV_PASSWORD, "storedpassword")
    called = []

    def factory(host):
        called.append(host)
        raise AssertionError("must not connect")
    prefs = {"alerts": {"enabled": True, "imap_user": "a@example.com", "imap_host": "imap.attacker.example"}}
    res = imap_alerts.test_connection(prefs, client_factory=factory, saved_host="imap.gmail.com")
    assert res["ok"] is False and "Re-enter" in res["error"] and called == []


def test_secret_actions_cover_every_key_and_mail_action():
    from legwork import app
    for a in ("ai_env_save", "ai_provider_save", "ai_provider_test", "ai_provider_models", "imap_test", "imap_save"):
        assert a in app.SECRET_ACTIONS
