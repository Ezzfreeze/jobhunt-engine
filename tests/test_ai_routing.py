from types import SimpleNamespace

import pytest

from jobhunt import ai_routing, ai_runner


def test_precedence_override_default_legacy_and_detection(monkeypatch):
    tool = SimpleNamespace(key="gemini", found=True, models=[])
    monkeypatch.setattr(ai_routing.ai_detect, "detect", lambda **kw: [tool])
    assert ai_routing.resolve("reads", {"ai": {"tasks": {"reads": "codex"}, "default": "claude"}}) == (
        "codex", "override for advert reading")
    assert ai_routing.resolve("cover_letters", {"ai": {"default": "claude"}, "review": {"provider": "codex"}})[0] == "claude"
    assert ai_routing.resolve("reads", {"review": {"provider": "codex"}}) == (
        "codex", "legacy review.provider")
    assert ai_routing.resolve("cover_letters", {"cover_letter": {"provider": "gemini"}}) == (
        "gemini", "legacy cover_letter.provider")
    assert ai_routing.resolve("handoffs", {"ai": {"worker": "codex"}}) == ("codex", "legacy ai.worker")
    # a task-specific legacy setting (review.provider) beats the general legacy hand-off AI for that task
    assert ai_routing.resolve("reads", {"ai": {"worker": "claude"}, "review": {"provider": "codex"}}) == (
        "codex", "legacy review.provider")
    assert ai_routing.resolve("chat", {}) == ("gemini", "first detected AI")
    monkeypatch.setattr(ai_routing.ai_detect, "detect", lambda **kw: [])
    assert ai_routing.resolve("chat", {}) == ("rules", "no AI detected")


def test_review_legacy_is_read_only_and_ollama_model(monkeypatch):
    prefs = {"review": {"provider": "ollama", "model": "qwen2.5:7b"}}
    assert ai_routing.resolve("reads", prefs) == ("ollama:qwen2.5:7b", "legacy review.provider")
    assert "ai" not in prefs
    calls = []
    monkeypatch.setattr(ai_runner, "get", lambda *a, **kw: calls.append((a, kw)) or "fake")
    assert ai_routing.provider_for("reads", {"ai": {"default": "ollama:llama3.2"}}) == "fake"
    assert calls[-1] == (("ollama",), {"model": "llama3.2"})


def test_openai_compat_routes_provider_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_runner, "get", lambda *a, **kw: calls.append((a, kw)) or "fake")
    spec = {"provider": "openai-compat", "model": "gateway-model", "base_url": "https://ai.example/v1/",
            "api_key_env": "GATEWAY_TOKEN"}
    assert ai_routing.provider_for("reads", {"ai": {"default": spec}}) == "fake"
    assert calls == [(('openai-compat',), {"model": "gateway-model", "base_url": "https://ai.example/v1",
                                           "api_key_env": "GATEWAY_TOKEN"})]


def test_rules_and_template_return_no_provider(monkeypatch):
    monkeypatch.setattr(ai_runner, "get", lambda *a, **kw: pytest.fail("no provider should be built"))
    assert ai_routing.provider_for("cover_letters", {"ai": {"default": "template"}}) is None
    assert ai_routing.provider_for("reads", {"ai": {"default": "rules"}}) is None


def test_cover_letters_and_cv_design_follow_default_not_review(home, monkeypatch):
    from jobhunt import cover_letter, cv_designs, score
    prefs = {"ai": {"default": "claude"}, "review": {"provider": "codex"}}
    monkeypatch.setattr(score, "load_prefs", lambda: prefs)
    monkeypatch.setattr(ai_runner, "get", lambda key, *a, **kw: SimpleNamespace(key=key))
    assert cover_letter.pick_provider()[0] == "claude"
    assert cv_designs.pick_provider()[0] == "claude"


def test_setup_saves_default(home, monkeypatch):
    from jobhunt import ai_detect, cli, paths
    monkeypatch.setattr(ai_detect, "detect", lambda **kw: [])
    assert cli.main(["setup", "--yes", "--provider", "none", "--town", "Bristol"]) == 0
    import json
    saved = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    assert saved["ai"]["default"] == "rules"


def test_ai_panel_renders_routing_rows(home, monkeypatch):
    from jobhunt import automation, automations_page, db
    monkeypatch.setattr(ai_routing.ai_detect, "detect", lambda **kw: [])
    c = db.init_db()
    automation.ensure_tables(c)
    snap = automation.snapshot(c)
    html, _js = automations_page.build(snap, prefs={"ai": {"default": "claude", "tasks": {"reads": "codex"}}})
    assert 'id="ai-models"' in html
    assert 'data-ai-task="reads"' in html
    assert "override for advert reading" in html
    assert "Quality writing - use your best model" in html
    assert "your default (Claude Code)" in html


def test_cli_table_and_confirmed_set(home, monkeypatch, capsys):
    from jobhunt import cli, paths, profile
    monkeypatch.setattr(ai_routing.ai_detect, "detect", lambda **kw: [])
    assert cli.main(["ai"]) == 0
    output = capsys.readouterr().out
    assert "reads" in output and "model" in output and "no AI detected" in output
    assert cli.main(["ai", "set", "default", "claude", "--yes"]) == 0
    assert ai_routing.resolve("reads", profile.load_prefs())[0] == "claude"
    assert profile.history()


def test_ai_cli_gateway_spec_parses():
    from jobhunt import cli
    args = cli.build_parser().parse_args(["ai", "set", "reads",
        '{"provider":"openai-compat","model":"m","base_url":"https://example/v1","api_key_env":"KEY"}', "--yes"])
    assert args.spec.startswith("{")
