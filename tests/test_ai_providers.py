"""Custom API models, Claude-compatible gateways, OpenAI-compat chat and Profile UI actions.

Network-free: HTTP calls use monkeypatched `urlopen` or a loopback test server.
"""
from __future__ import annotations

import io
import json
import os
import threading
import types
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from legwork import ai_routing, ai_runner, ai_session, chat_providers as cp
from legwork import chat_store, chat_tools, db, dispatch, paths, profile, profile_page

GW_SPEC = {
    "provider": "claude-gateway",
    "model": "gpt-6-luna",
    "base_url": "https://api.example-gw.ai",
    "api_key_env": "TEST_GW_API_KEY",
    "label": "Gateway · Luna",
}
OAI_SPEC = {
    "provider": "openai-compat",
    "model": "deepseek-v4.1-flash",
    "base_url": "https://api.example-gw.ai/v1",
    "api_key_env": "TEST_GW_API_KEY",
    "label": "Gateway · Flash",
}
SECRET = "sk-super-secret-do-not-leak-8421"


class _Resp:
    def __init__(self, payload, headers=None):
        self._body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        self.headers = headers or {"Content-Type": "application/json"}

    def read(self, *a):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_claude_gateway_spec_validation_and_crud():
    norm = ai_routing.validate_spec(dict(GW_SPEC, base_url="https://api.example-gw.ai/"))
    assert norm["provider"] == "claude-gateway"
    assert norm["base_url"] == "https://api.example-gw.ai"
    assert norm["label"] == "Gateway · Luna"
    assert ai_routing.provider_name(norm) == "Gateway · Luna"
    assert ai_routing.spec_provider(norm) == "claude-gateway"
    assert ai_routing.spec_capabilities(norm)["chrome_handoff"] is True
    assert ai_routing.spec_capabilities(OAI_SPEC)["chrome_handoff"] is False
    assert ai_routing.spec_key(norm).startswith("gw:")
    assert ai_routing.spec_key(OAI_SPEC).startswith("api:")

    prefs, errs = ai_routing.upsert_provider({}, GW_SPEC, set_default=True)
    assert not errs
    assert prefs["ai"]["default"] == norm
    assert len(prefs["ai"]["providers"]) == 1

    # Editing an entry also syncs ai.default if it pointed at the old identity
    edited = dict(GW_SPEC, model="gpt-6-luna-v2")
    prefs2, errs = ai_routing.upsert_provider(prefs, edited, index=0)
    assert not errs
    assert prefs2["ai"]["default"]["model"] == "gpt-6-luna-v2"
    assert prefs2["ai"]["providers"][0]["model"] == "gpt-6-luna-v2"

    prefs3, errs = ai_routing.delete_provider(prefs2, 0)
    assert not errs
    assert "providers" not in prefs3["ai"]


def test_save_env_key_guards_and_sets_process_env(monkeypatch):
    monkeypatch.delenv("MY_CUSTOM_API_KEY", raising=False)
    for bad_name in ("PATH", "LEGWORK_HOME", "123BAD", "PLAIN_NAME"):
        with pytest.raises(ValueError):
            ai_routing.save_env_key(bad_name, SECRET, persist=False)
    with pytest.raises(ValueError):
        ai_routing.save_env_key("MY_CUSTOM_API_KEY", "bad\nline", persist=False)

    res = ai_routing.save_env_key("MY_CUSTOM_API_KEY", SECRET, persist=False)
    assert res["ok"] is True and res["env"] == "MY_CUSTOM_API_KEY"
    assert SECRET not in json.dumps(res)
    assert os.environ["MY_CUSTOM_API_KEY"] == SECRET
    assert ai_routing.env_key_status("MY_CUSTOM_API_KEY")["set"] is True


def test_list_models_and_test_provider_redact_secrets(monkeypatch):
    monkeypatch.setenv("TEST_GW_API_KEY", SECRET)
    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append((req.full_url, dict(req.header_items())))
        if req.full_url.endswith("/models"):
            return _Resp({"data": [{"id": "gpt-6-luna"}, {"id": "deepseek-v4.1-flash"}]})
        if req.full_url.endswith("/chat/completions"):
            return _Resp({"choices": [{"message": {"content": "OK"}}]})
        if req.full_url.endswith("/v1/messages"):
            return _Resp({"content": [{"type": "text", "text": "OK"}]})
        raise AssertionError(req.full_url)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/claude.exe")

    ml = ai_routing.list_models(OAI_SPEC["base_url"], OAI_SPEC["api_key_env"])
    assert ml["ok"] and ml["models"] == ["deepseek-v4.1-flash", "gpt-6-luna"]

    t_oai = ai_routing.test_provider(OAI_SPEC)
    assert t_oai["ok"] and t_oai["reply"] == "OK"

    t_gw = ai_routing.test_provider(GW_SPEC)
    assert t_gw["ok"] and t_gw["cli_found"] is True

    # Error responses echoing the secret must redact it
    def err_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {},
                                     io.BytesIO(f"invalid {SECRET}".encode()))

    monkeypatch.setattr(urllib.request, "urlopen", err_urlopen)
    bad = ai_routing.test_provider(GW_SPEC)
    assert not bad["ok"] and SECRET not in bad["error"] and "401" in bad["error"]


def test_claude_gateway_ai_runner_injects_env_and_never_stores_key(monkeypatch):
    monkeypatch.setenv("TEST_GW_API_KEY", SECRET)
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/claude.exe")
    monkeypatch.setattr(ai_runner.ai_detect, "detect", lambda **kw: [])
    prov = ai_routing.provider_from_spec(GW_SPEC)
    assert isinstance(prov, ai_runner.ClaudeProvider)
    assert SECRET not in repr(prov)
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": '{"ok": true}'}), stderr="")

    monkeypatch.setattr(ai_runner.subprocess, "run", fake_run)
    assert prov.json("hi") == {"ok": True}
    assert "--model" in seen["cmd"] and "gpt-6-luna" in seen["cmd"]
    assert seen["env"]["ANTHROPIC_BASE_URL"] == "https://api.example-gw.ai"
    assert seen["env"]["ANTHROPIC_API_KEY"] == SECRET


def test_dispatch_and_session_use_claude_gateway_for_chrome_handoffs(home, monkeypatch):
    from legwork import demo as demo_mod
    demo_mod.build(home)
    dispatch._fail.update(msg=None, at=None)
    monkeypatch.setenv("TEST_GW_API_KEY", SECRET)
    monkeypatch.setattr(dispatch, "worker_exe", lambda key: "C:/bin/claude.exe")
    prefs = profile.load_prefs()
    prefs["ai"] = {"default": GW_SPEC, "providers": [GW_SPEC]}
    profile.save_prefs(prefs, "switch to gateway")

    assert dispatch.worker_key(task="handoffs") == "claude"
    assert dispatch.worker_key(task="browser_reads") == "claude"
    assert dispatch.gateway_spec(task="handoffs")["model"] == "gpt-6-luna"

    c = db.init_db()
    job_id = c.execute("SELECT job_id FROM jobs LIMIT 1").fetchone()["job_id"]
    c.execute("DELETE FROM agent_tasks")
    c.commit()
    db.enqueue_task(c, job_id, "apply")

    calls = []

    def runner(cmd, **kw):
        calls.append((cmd, kw))
        return types.SimpleNamespace(returncode=0, stdout="Started 99aabbcc", stderr="")

    res = dispatch.kick(runner=runner)
    assert res["state"] == "dispatched" and res["ref"] == "99aabbcc"
    cmd, kw = calls[0]
    assert "--chrome" in cmd and "--model" in cmd and "gpt-6-luna" in cmd
    assert kw["env"]["ANTHROPIC_BASE_URL"] == "https://api.example-gw.ai"
    assert kw["env"]["ANTHROPIC_API_KEY"] == SECRET

    # Interactive terminal session passes gateway key ONLY in env, never in argv
    opened = {}
    monkeypatch.setattr(ai_session, "launch_command",
                        lambda key, exe, h, **kw: {"argv": ["term", exe, "--model", kw["model"]], "cwd": str(h), "new_console": False})
    r_open = ai_session.open_session(popen=lambda argv, **kw: opened.update(argv=argv, kw=kw))
    assert r_open["ok"] and "gpt-6-luna" in opened["argv"]
    assert SECRET not in " ".join(opened["argv"])
    assert opened["kw"]["env"]["ANTHROPIC_API_KEY"] == SECRET


class _OpenAIServer(BaseHTTPRequestHandler):
    script = []
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append((self.path, self.headers.get("Authorization"), body))
        step = type(self).script.pop(0) if type(self).script else {"content": "done"}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if step.get("tool"):
            args_str = json.dumps(step.get("args", {}))
            chunks = [
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                                        "function": {"name": step["tool"], "arguments": args_str[:4]}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": args_str[4:]}}]}}]},
            ]
        else:
            chunks = [{"choices": [{"delta": {"content": step.get("content", "")}}]}]
        for ch in chunks:
            self.wfile.write(f"data: {json.dumps(ch)}\n\n".encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")


def test_openai_compat_chat_streaming_tools_and_routing(in_demo, monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _OpenAIServer)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        _OpenAIServer.script = [
            {"tool": "list_board", "args": {"limit": 2}},
            {"content": "Here are your top two matches."},
        ]
        _OpenAIServer.seen = []
        monkeypatch.setenv("TEST_OAI_KEY", SECRET)
        spec = {"provider": "openai-compat", "model": "gpt-6-luna", "base_url": base,
                "api_key_env": "TEST_OAI_KEY", "label": "Local Test API"}
        prefs = profile.load_prefs()
        prefs["ai"] = {"default": spec, "providers": [spec]}
        profile.save_prefs(prefs, "use api chat")

        chosen, reason, listing = cp.choose(found=set())
        assert isinstance(chosen, cp.OpenAICompatChat) and reason == ""
        assert chosen.local is True
        assert any(row["key"] == chosen.key and row["ok"] for row in listing)
        assert chosen.key in cp.valid_choice_keys()

        c = chat_store.conn()
        cid = chat_store.new_conv(c, chosen.key)
        ctx = chat_tools.TurnCtx(conv_id=cid, turn_id=chat_store.start_turn(c, cid, chosen.key), store=c)
        evs = []
        reply = chosen.run("show my top jobs", ctx, evs.append, threading.Event(), {}, system="SYS")
        assert reply == "Here are your top two matches."
        assert any(e["e"] == "tool" and e["name"] == "list_board" and e["status"] == "ok" for e in evs)
        assert _OpenAIServer.seen[0][1] == f"Bearer {SECRET}"
    finally:
        srv.shutdown()


def test_profile_page_renders_saved_providers_and_preselects_overrides(home, monkeypatch):
    monkeypatch.setattr(ai_routing.ai_detect, "detect", lambda **kw: [])
    monkeypatch.delenv("TEST_GW_API_KEY", raising=False)
    monkeypatch.setattr(ai_routing, "_persist_windows_user_env", lambda name, val: True)

    code, res = profile_page.handle_action({
        "action": "ai_provider_save",
        "provider": GW_SPEC,
        "api_key": SECRET,
        "set_default": True,
    })
    assert code == 200 and res["ok"] and res["saved"] is True
    assert os.environ["TEST_GW_API_KEY"] == SECRET
    # The secret itself must NEVER be written to preferences.json
    raw_prefs = paths.prefs_path().read_text(encoding="utf-8")
    assert SECRET not in raw_prefs and "TEST_GW_API_KEY" in raw_prefs

    # Add an override for reads and verify the rendered HTML pre-selects it
    prefs = profile.load_prefs()
    prefs, errs = ai_routing.upsert_provider(prefs, OAI_SPEC)
    assert not errs
    prefs, errs = ai_routing.apply_config(prefs, tasks={"reads": OAI_SPEC})
    assert not errs
    profile.save_prefs(prefs, "override reads")

    from legwork import automation, automations_page
    c = db.init_db()
    automation.ensure_tables(c)
    html, _js = automations_page.build(automation.snapshot(c), prefs=prefs)
    assert "Gateway · Luna" in html and "All tasks + Chrome apply" in html
    assert "TEST_GW_API_KEY set" in html
    # The reads task row must have the OAI_SPEC option marked selected (regression test)
    reads_block = html.split('data-ai-task="reads"', 1)[1].split('data-ai-task=', 1)[0]
    assert 'deepseek-v4.1-flash' in reads_block and 'selected>Gateway · Flash</option>' in reads_block


def test_daily_scan_alert_only_shows_get_api_keys_when_keys_missing(home, monkeypatch):
    from legwork import automation, automations_page, demo as demo_mod
    demo_mod.build(home)
    c = db.init_db()
    automation.ensure_tables(c)
    # Force daily_scan to be stale (3 days old)
    c.execute("DELETE FROM runs WHERE automation='daily_scan'")
    c.execute("INSERT INTO runs (automation, started_at, finished_at, status, found, new, note, trigger) "
              "VALUES ('daily_scan','2026-12-01T07:30:00','2026-12-01T07:31:00','ok',50,10,'10 above bar','schedule')")
    c.commit()
    # With Reed key set: stale daily_scan must offer Run now, NOT Get API keys
    monkeypatch.setenv("REED_API_KEY", "test-reed-key")
    prefs = profile.load_prefs()
    prefs.setdefault("sources", {}).setdefault("reed", {})["enabled"] = True
    snap = automation.snapshot(c)
    html, _ = automations_page.build(snap, prefs=prefs)
    assert 'data-run="daily_scan"' in html
    assert 'Get API keys</a>' not in html

    # With NO keys set and status='warn': Get API keys is shown
    monkeypatch.delenv("REED_API_KEY", raising=False)
    monkeypatch.delenv("ADZUNA_APP_ID", raising=False)
    monkeypatch.delenv("ADZUNA_APP_KEY", raising=False)
    c.execute("DELETE FROM runs WHERE automation='daily_scan'")
    c.execute("INSERT INTO runs (automation, started_at, finished_at, status, found, new, note, trigger) "
              "VALUES ('daily_scan',?,?,'warn',50,0,'rescored','schedule')",
              (automation.now(), automation.now()))
    c.commit()
    snap2 = automation.snapshot(c)
    html2, _ = automations_page.build(snap2, prefs=prefs)
    assert 'Get API keys</a>' in html2


def test_gmail_imap_in_app_setup_test_and_secret_safety(home, monkeypatch):
    from legwork import automation, automations_page, imap_alerts
    monkeypatch.delenv(imap_alerts.ENV_PASSWORD, raising=False)
    monkeypatch.setattr(ai_routing, "_persist_windows_user_env", lambda name, val: True)

    class FakeIMAP:
        def __init__(self, host):
            self.host = host
            self.selected = []

        def login(self, user, pwd):
            if pwd != "abcd1234efgh5678":
                raise RuntimeError(f"AUTH failed for {pwd}")
            return "OK", [b"ok"]

        def select(self, folder, readonly=False):
            assert readonly is True
            self.selected.append(folder)
            return ("OK", [b"1"]) if folder == "INBOX" else ("NO", [b"missing"])

        def logout(self):
            return "BYE", []

    # Space-separated 16-char Google App Password works & strips spaces
    res_ok = imap_alerts.test_connection(
        {"alerts": {"imap_user": "user@gmail.com", "imap_host": "imap.gmail.com", "folder": "Legwork/Alerts"}},
        password_override="abcd 1234 efgh 5678",
        client_factory=FakeIMAP,
    )
    assert res_ok["ok"] and res_ok["inbox_ok"] is True and res_ok["folder_ok"] is False
    assert "INBOX ready" in res_ok["note"]

    # Bad password scrubs secret from error
    res_bad = imap_alerts.test_connection(
        {"alerts": {"imap_user": "user@gmail.com", "imap_host": "imap.gmail.com"}},
        password_override="wrong-secret-9999",
        client_factory=FakeIMAP,
    )
    assert not res_bad["ok"] and "wrong-secret-9999" not in res_bad["error"]

    # Saving via /profile/action writes config to preferences.json and password ONLY to env
    code, saved = profile_page.handle_action({
        "action": "imap_save",
        "form": {"enabled": True, "imap_user": "user@gmail.com", "imap_host": "imap.gmail.com",
                 "folder": "Legwork/Alerts", "since_days": 5},
        "password": "abcd 1234 efgh 5678",
    })
    assert code == 200 and saved["ok"] and saved["saved"] is True
    assert os.environ[imap_alerts.ENV_PASSWORD] == "abcd1234efgh5678"
    raw = paths.prefs_path().read_text(encoding="utf-8")
    assert "abcd1234efgh5678" not in raw and '"imap_user": "user@gmail.com"' in raw

    # Automations page shows Gmail IMAP connected
    c = db.init_db()
    automation.ensure_tables(c)
    html, _ = automations_page.build(automation.snapshot(c), prefs=profile.load_prefs())
    assert 'id="gmail-imap"' in html and "Connected · read-only" in html and "Scan confirmations now" in html


def test_hydrate_user_env_reads_non_windows_private_store(monkeypatch, home):
    monkeypatch.setattr(ai_routing.sys, "platform", "linux")
    (home / "secrets.env").parent.mkdir(parents=True, exist_ok=True)
    (home / "secrets.env").write_text("NEW_SAVED_API_KEY=local-secret\nLEGWORK_IMAP_PASSWORD=mail-secret\nLEGWORK_IMAP_PASSWORD_HOST=imap.gmail.com\n", encoding="utf-8")
    monkeypatch.delenv("NEW_SAVED_API_KEY", raising=False)
    monkeypatch.delenv("LEGWORK_IMAP_PASSWORD", raising=False)
    assert ai_routing.hydrate_user_env() == 2
    assert os.environ["NEW_SAVED_API_KEY"] == "local-secret"
    assert os.environ["LEGWORK_IMAP_PASSWORD"] == "mail-secret"


def test_hydrate_user_env_loads_persisted_keys_without_clobbering(monkeypatch):
    monkeypatch.delenv("NEW_SAVED_API_KEY", raising=False)
    monkeypatch.delenv("LEGWORK_IMAP_PASSWORD", raising=False)
    monkeypatch.setenv("EXISTING_API_KEY", "from-process")
    fake_reg = {
        "NEW_SAVED_API_KEY": "reg-secret-1",
        "LEGWORK_IMAP_PASSWORD": "reg-imap-2",
        "EXISTING_API_KEY": "reg-older",
        "PATH": "C:\\evil",
        "LEGWORK_HOME": "C:\\wrong",
        "PLAIN_VAR": "ignored",
    }
    n = ai_routing.hydrate_user_env(reader=lambda: fake_reg, force=True)
    assert n == 2
    assert os.environ["NEW_SAVED_API_KEY"] == "reg-secret-1"
    assert os.environ["LEGWORK_IMAP_PASSWORD"] == "reg-imap-2"
    assert os.environ["EXISTING_API_KEY"] == "from-process"
    assert "PLAIN_VAR" not in os.environ


def test_automations_four_tabs_and_email_provider_cards(home, monkeypatch):
    from legwork import automation, automations_page, imap_alerts
    monkeypatch.delenv(imap_alerts.ENV_PASSWORD, raising=False)
    monkeypatch.delenv("TEST_GW_API_KEY", raising=False)
    # CI machines have no AI CLI installed: pin a worker so the session bar renders the same everywhere
    monkeypatch.setattr(automations_page, "_worker_label", lambda: "Claude Code")
    monkeypatch.setenv("LEGWORK_EXTENSION_PREVIEW", "1")
    prefs = profile.load_prefs()
    prefs["ai"] = {"default": GW_SPEC, "providers": [GW_SPEC]}
    c = db.init_db()
    automation.ensure_tables(c)
    html, script = automations_page.build(automation.snapshot(c), prefs=prefs)
    # 4 sub-tabs and panes
    for tid in ('id="tab-sweeps"', 'id="tab-ai"', 'id="tab-email"', 'id="tab-activity"',
                'id="pane-sweeps"', 'id="pane-ai"', 'id="pane-email"', 'id="pane-activity"'):
        assert tid in html
    # Quiet inline legend (no fake segmented-button legend)
    assert 'class="auto-legend"' in html
    # Email provider cards (Gmail, Custom IMAP, Outlook coming soon)
    assert 'data-improv="gmail"' in html
    assert 'data-improv="custom"' in html
    assert "Outlook / Microsoft 365" in html and "Coming soon" in html
    assert "Browser companion" in html and "data-copy-companion" in html and "data-companion-pause" in html
    assert "companion_token" in script and "via browser companion" not in html
    # Interactive terminal session bar inside AI tab
    assert "Interactive terminal session" in html
    assert "data-autotab" in html and "ArrowRight" in script


def test_get_automations_includes_recent_runs_and_degraded_ask_ai_button(home):
    from legwork import automation, automations_page, chat_tools
    c = db.init_db()
    automation.ensure_tables(c)
    # Seed an older degraded run followed by a newer successful run
    c.execute("INSERT INTO runs (automation,started_at,finished_at,status,found,new,note,trigger) "
              "VALUES ('daily_scan','2026-12-14T07:30:00','2026-12-14T07:31:00','warn',10,0,'API quota hit','schedule')")
    c.execute("INSERT INTO runs (automation,started_at,finished_at,status,found,new,note,trigger) "
              "VALUES ('daily_scan','2026-12-15T07:30:00','2026-12-15T07:31:00','ok',12,3,'all good','schedule')")
    c.commit()

    ctx = chat_tools.TurnCtx()
    out = chat_tools.call("get_automations", {}, ctx)
    assert ctx.tainted is True
    assert len(out["recent_runs"]) >= 2
    warn_rows = [r for r in out["recent_runs"] if r["status"] == "warn"]
    assert warn_rows and "<untrusted" in warn_rows[0]["note"] and "API quota hit" in warn_rows[0]["note"]

    html, script = automations_page.build(automation.snapshot(c), prefs=profile.load_prefs())
    assert 'data-askrun=' in html and "Ask AI</button>" in html
    assert "data-askrun" in script and "jhChat.open()" in script


def test_cv_shorthand_hex_photo_escape_and_rescore_clear(home):
    from legwork import cv_designs, cv_render, cvbuild, rescore_db
    # 3-digit hex normalizes to 6-digit and works in DOCX RGB conversion
    cols, notes = cv_designs.validate_colours({"accent": "#abc"})
    assert cols["accent"] == "#aabbcc" and not notes
    assert cvbuild._rgb("#abc") == cvbuild._rgb("#aabbcc")

    # Bad data: photo URI is rejected rather than injected into HTML
    with pytest.raises(ValueError):
        cv_render._photo_html('data:text/html,<script>alert(1)</script>', "round")

    # Rescoring clears an old exclusion when the job is now allowed
    db.init_db()
    c = rescore_db.conn()
    c.execute("INSERT INTO jobs (job_id,source,title,company,location,workstyle,salary_min,salary_max,"
              "salary_text,url,description,posted,track,score,breakdown_json,reasons_json,flags_json,excluded,status) "
              "VALUES ('j1','reed','Business Analyst','Acme','Bristol','remote',36000,42000,'£36-42k',"
              "'https://example.com/j1','Process mapping and SQL','2026-12-15','dream',0,'{}','[]','[]',1,'new')")
    c.commit()
    rescore_db.rescore(c)
    row = c.execute("SELECT excluded, score FROM jobs WHERE job_id='j1'").fetchone()
    assert row["excluded"] == 0 and row["score"] > 0


def test_commute_uk_map_and_commute_save(home):
    from legwork import commute_page
    c = db.init_db()
    html = commute_page.build(c, profile.load_prefs())
    assert 'id="cm-svg"' in html and 'id="cm-rad-in"' in html and 'id="cm-autofill"' in html
    assert "Plymouth" in html and "Bristol" in html and "Edinburgh" in html

    code, res = profile_page.handle_action({
        "action": "commute_save",
        "form": {
            "search_town": "Plymouth",
            "search_radius_miles": 30,
            "commutable": ["plymouth", "saltash", "ivybridge"],
            "commutable_postcodes": ["pl", "tq"],
            "commute_check": True,
            "remote_ok": True,
            "hybrid_ok": True,
            "relocate": False,
        },
    })
    assert code == 200 and res["ok"] and res["saved"] is True
    loc = profile.load_prefs()["location"]
    assert loc["search_town"] == "Plymouth" and loc["search_radius_miles"] == 30
    assert loc["commutable_postcodes"] == ["PL", "TQ"]
    assert "saltash" in loc["commutable"]




