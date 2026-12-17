"""`legwork setup`: AI detection, MCP connection, grounded CV parsing, interview mapping.

Nothing here touches a real AI tool or a real config: HOME/USERPROFILE/APPDATA point at tmp dirs,
and AI calls go through FakeProvider.
"""
import json
from pathlib import Path

import pytest

from legwork import ai_detect, ai_runner, cli, cv_ai, interview, mcp_connect, paths

CV_TEXT = """Jo Bloggs
jo.bloggs@example.com | 07700 900456 | Leeds

Warehouse Supervisor - Acme Logistics  Jan 2020 - Present
- Led a shift of 12 pickers and loaders
- Ran daily huddles and shift reporting
Picker - Acme Logistics  Mar 2016 - Jan 2020
- Picked and packed orders to target

Skills: Excel, SQL, health and safety
Certifications: IOSH Managing Safely
Education: BTEC Level 3 Business
"""


@pytest.fixture()
def fake_os_home(tmp_path, monkeypatch, home):
    h = tmp_path / "user"
    (h / "AppData" / "Roaming").mkdir(parents=True)
    for k in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(k, str(h))
    monkeypatch.setenv("APPDATA", str(h / "AppData" / "Roaming"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return h


def _fake_which(found):
    return lambda name, path=None: f"/fake/bin/{name}" if name in found else ""


# ------------------------------------------------------------------ detection
def test_browser_wizard_registers_native_host_during_real_setup(home, monkeypatch):
    from legwork import native_messaging, welcome_page

    calls = []
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_browser_wizard")
    monkeypatch.setattr(native_messaging, "register", lambda: calls.append("registered"))
    monkeypatch.setattr(welcome_page, "_start_first_scan", lambda: None)
    assert welcome_page.finish({"name": "Taylor", "town": "Leeds", "radius": 25,
                                "main_family": "analyst", "stopgap_family": "operations",
                                "ai_choice": "none"})[0] == 200
    assert calls == []


def test_detect_with_fake_path_and_home(fake_os_home, monkeypatch):
    monkeypatch.setattr(ai_detect, "_which", _fake_which({"claude", "gemini"}))
    monkeypatch.setattr(ai_detect, "_version", lambda exe, timeout=8: "9.9.9")
    monkeypatch.setattr(ai_detect, "ollama_models", lambda timeout=2.0: [])
    (fake_os_home / ".cursor").mkdir()
    (Path(ai_detect.claude_desktop_config()).parent).mkdir(parents=True)
    tools = {t.key: t for t in ai_detect.detect()}
    assert tools["claude"].found and tools["claude"].headless and tools["claude"].mcp_method == "cli"
    assert tools["gemini"].found and tools["gemini"].config_path.endswith("settings.json")
    assert not tools["codex"].found and not tools["antigravity"].found
    assert tools["cursor"].found and tools["cursor"].mcp and not tools["cursor"].headless
    assert tools["claude-desktop"].found and tools["claude-desktop"].connected is False
    assert not tools["ollama"].found
    assert ai_runner.default_key(list(tools.values())) == "claude"
    assert "Claude Code" in ai_detect.table(list(tools.values()))


def test_ollama_host_listen_address_is_translated(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0")
    assert ai_detect._ollama_url() == "http://127.0.0.1:11434"
    monkeypatch.setenv("OLLAMA_HOST", "http://gpu-box:12345")
    assert ai_detect._ollama_url() == "http://gpu-box:12345"


# ------------------------------------------------------------------ MCP config editing
def test_json_merge_keeps_other_servers_backs_up_and_is_idempotent(tmp_path):
    cfg = tmp_path / "settings.json"
    cfg.write_text(json.dumps({"theme": "dark", "mcpServers": {"other": {"command": "x", "args": []}}}))
    p = mcp_connect.plan_json("gemini", cfg, "/abs/legwork", ["mcp"])
    assert not p.already and "keeps your other servers: other" in p.preview
    assert mcp_connect.apply_json(cfg, "/abs/legwork", ["mcp"]).startswith("written (backup:")
    data = json.loads(cfg.read_text())
    assert data["theme"] == "dark" and "other" in data["mcpServers"]
    assert data["mcpServers"]["legwork"] == {"command": "/abs/legwork", "args": ["mcp"]}
    assert len(list(tmp_path.glob("settings.json.bak-*"))) == 1
    # second run: nothing to do, no new backup
    assert mcp_connect.plan_json("gemini", cfg, "/abs/legwork", ["mcp"]).already
    assert mcp_connect.apply_json(cfg, "/abs/legwork", ["mcp"]) == "already connected - nothing changed"
    assert len(list(tmp_path.glob("settings.json.bak-*"))) == 1


def test_json_creates_missing_file(tmp_path):
    cfg = tmp_path / "Claude" / "claude_desktop_config.json"
    assert mcp_connect.apply_json(cfg, "/abs/legwork", ["mcp"]) == "written"
    assert json.loads(cfg.read_text())["mcpServers"]["legwork"]["args"] == ["mcp"]


def test_invalid_json_is_never_overwritten(tmp_path):
    cfg = tmp_path / "mcp.json"
    cfg.write_text("{not json")
    p = mcp_connect.plan_json("cursor", cfg, "/abs/legwork", ["mcp"])
    assert p.action == "manual"
    assert cfg.read_text() == "{not json"


def test_toml_merge_for_codex(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('model = "gpt-5"\n\n[mcp_servers.other]\ncommand = "x"\nargs = []\n')
    assert mcp_connect.apply_toml(cfg, "C:\\bin\\legwork.exe", ["mcp"]).startswith("written")
    text = cfg.read_text()
    assert '[mcp_servers.other]' in text and 'model = "gpt-5"' in text
    assert '[mcp_servers.legwork]\ncommand = "C:\\\\bin\\\\legwork.exe"\nargs = ["mcp"]' in text
    assert mcp_connect.apply_toml(cfg, "C:\\bin\\legwork.exe", ["mcp"]) == "already connected - nothing changed"
    # a changed path replaces the block in place, keeping everything else
    mcp_connect.apply_toml(cfg, "/new/legwork", ["mcp"])
    text = cfg.read_text()
    assert text.count("[mcp_servers.legwork]") == 1 and "/new/legwork" in text and "[mcp_servers.other]" in text
    try:
        import tomllib
        tomllib.loads(text)  # still valid TOML
    except ImportError:  # Python 3.10
        pass


def test_cli_tools_are_registered_by_their_own_command():
    cmd = mcp_connect.cli_command("claude", "/bin/claude", "/abs/legwork", ["mcp"])
    assert cmd == ["/bin/claude", "mcp", "add", "--scope", "user", "legwork", "--", "/abs/legwork", "mcp"]
    assert mcp_connect.cli_command("antigravity", "/bin/agy", "/abs/legwork", ["mcp"])[:4] == \
        ["/bin/agy", "mcp", "add", "legwork"]


def test_connect_dry_run_and_decline_write_nothing(tmp_path):
    cfg = tmp_path / "mcp.json"
    t = ai_detect.Tool("cursor", "Cursor", True, mcp=True, mcp_method="json", config_path=str(cfg))
    lines = []
    res = mcp_connect.connect([t], dry_run=True, out=lines.append)
    assert res == {"cursor": "dry-run"} and not cfg.exists()
    res = mcp_connect.connect([t], ask=lambda q: False, out=lines.append)
    assert res == {"cursor": "skipped"} and not cfg.exists()
    res = mcp_connect.connect([t], ask=lambda q: True, out=lines.append)
    assert res["cursor"].startswith("written") and cfg.exists()


def test_cli_connect_uses_runner_not_real_tool():
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)

        class R:
            returncode, stdout, stderr = 0, "added", ""
        return R()
    t = ai_detect.Tool("claude", "Claude Code", True, path="/bin/claude", mcp=True, mcp_method="cli")
    p = mcp_connect.plan(t, "/abs/legwork", ["mcp"])
    assert mcp_connect.apply(t, p, "/abs/legwork", ["mcp"], runner=runner) == "done"
    assert calls[0][:3] == ["/bin/claude", "mcp", "add"]


# ------------------------------------------------------------------ AI runner + grounding
def test_extract_json_handles_fences_and_chatter():
    assert ai_runner.extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert ai_runner.extract_json('Here you go: {"a": {"b": "x}"}} thanks') == {"a": {"b": "x}"}}
    with pytest.raises(ai_runner.AIError):
        ai_runner.extract_json("no json here")


def test_grounding_flags_invented_facts():
    parsed = {
        "name": "Jo Bloggs", "email": "jo.bloggs@example.com", "phone": "07700 900456",
        "roles": [
            {"title": "Warehouse Supervisor", "employer": "Acme Logistics", "dates": "Jan 2020 - Present",
             "bullets": ["Led a shift of 12 pickers and loaders",
                         "Increased productivity by 40% through a new lean programme"]},   # invented
            {"title": "Operations Manager", "employer": "Globex", "dates": "2012 - 2015", "bullets": []},  # invented
        ],
        "skills": ["Excel", "SQL", "Kubernetes"],  # Kubernetes invented
        "certs": ["IOSH Managing Safely", "PRINCE2 Practitioner"],  # PRINCE2 invented
        "education": ["BTEC Level 3 Business"],
        "role_families": ["operations", "astronaut"],
    }
    g, report = cv_ai.ground(parsed, CV_TEXT)
    r0, r1 = g["roles"]
    assert r0["title"] == "Warehouse Supervisor" and r0["bullets"] == ["Led a shift of 12 pickers and loaders"]
    assert r1["title"].startswith(cv_ai.UNVERIFIED) and r1["employer"].startswith(cv_ai.UNVERIFIED)
    assert r1["dates"].startswith(cv_ai.UNVERIFIED)
    assert g["skills"] == ["Excel", "SQL"] and g["certs"] == ["IOSH Managing Safely"]
    assert g["role_families"] == ["operations"]
    text = "\n".join(report)
    assert "Increased productivity" in text and "Kubernetes" in text and "PRINCE2" in text


def test_grounding_survives_pdf_glued_lines():
    g, report = cv_ai.ground({"name": "Alex Morgan"}, "Alex MorganBusiness Analyst | Power BI")
    assert g["name"] == "Alex Morgan" and not report


def test_parse_with_fake_provider_and_fallback(home, tmp_path):
    cv = tmp_path / "cv.txt"
    cv.write_text(CV_TEXT, encoding="utf-8")
    fake = ai_runner.FakeProvider(replies=[{"name": "Jo Bloggs", "roles": [
        {"title": "Warehouse Supervisor", "employer": "Acme Logistics", "dates": "Jan 2020 - Present",
         "bullets": ["Ran daily huddles and shift reporting"]}], "skills": ["Excel"]}])
    r = cv_ai.parse(cv, fake)
    assert r["method"] == "Fake AI (testing)" and "TASK: CV_EXTRACT" in fake.prompts[0] and CV_TEXT[:20] in fake.prompts[0]
    exp = r["content"]["variants"]["dream"]["experience"]
    assert exp[0] == ["role", "Warehouse Supervisor", "Acme Logistics", "Jan 2020 - Present"]
    # an AI that returns garbage -> rule-based fallback, error reported
    r = cv_ai.parse(cv, ai_runner.FakeProvider(replies=["sorry, I can't"]))
    assert r["method"] == "rule-based importer" and r["error"]
    assert any(row[0] == "role" for row in r["content"]["variants"]["dream"]["experience"])


# ------------------------------------------------------------------ interview
def test_interview_ai_questions_mapping_and_diff(home):
    from legwork import wizard
    prefs = wizard.build_prefs(name="Jo", town="Leeds", floor=28000)
    fake = ai_runner.FakeProvider(replies=[
        {"questions": [f"Q{i}?" for i in range(14)]},
        {"dream_titles": ["Operations Manager"], "stopgap_titles": ["Shift Supervisor"], "salary_floor": 32000,
         "salary_target": 36000, "employer_exclude": ["Bad Corp"], "sector_exclude": ["gambling"],
         "remote_ok": False, "radius_miles": 15, "shifts_ok": False, "skills_add": ["forklift"],
         "available_from": "February", "notes": "no heavy lifting"}])
    qs = interview.questions(fake, {"roles": [{"title": "Warehouse Supervisor", "employer": "Acme", "dates": "2020"}]})
    assert len(qs) == 10 and "Warehouse Supervisor" in fake.prompts[0]
    qa = [{"q": q, "a": "something"} for q in qs]
    patch = interview.map_answers(qa, fake, prefs)
    new = interview.apply_patch(prefs, patch)
    assert new["tracks"]["dream"]["titles"][0] == "operations manager"
    assert new["salary"] == {**prefs["salary"], "floor": 32000, "target": 36000}
    assert "bad corp" in new["scoring"]["employer_exclude"] and "gambling" in new["scoring"]["hard_exclude"]
    assert new["location"]["remote_ok"] is False and new["location"]["search_radius_miles"] == 15
    assert "night shift" in new["scoring"]["flag_not_exclude"] and "forklift" in new["likelihood"]["have_skills"]
    assert any(s[:2] == ["dream", "Operations Manager"] for s in new["harvest"]["searches"])
    d = "\n".join(interview.diff(prefs, new))
    assert "salary.floor: 28000 -> 32000" in d and "+ scoring.employer_exclude" in d
    assert prefs["salary"]["floor"] == 28000  # apply_patch is pure


def test_interview_no_ai_fallback_rules():
    qs = interview.questions(None)
    assert len(qs) == 10
    answers = {0: "Operations manager", 3: "Acme Gaming, betting companies", 4: "£30k minimum, aiming for 35000", 5: "hybrid, up to 20 miles",
               6: "no nights please"}
    qa = [{"q": q, "a": answers.get(i, "")} for i, q in enumerate(qs)]
    p = interview.map_answers(qa)
    assert p["dream_titles"] == ["Operations manager"]
    assert p["salary_floor"] == 30000 and p["salary_target"] == 35000
    assert p["hybrid_ok"] is True and p["radius_miles"] == 20 and p["shifts_ok"] is False
    assert "remote_ok" not in p  # "hybrid" alone must not switch remote off
    assert p["employer_exclude"] == ["Acme Gaming"] and p["sector_exclude"] == ["betting"]
    assert interview.map_answers([{"q": "x", "a": ""}]) == {}


# ------------------------------------------------------------------ CLI end to end
def test_cli_setup_unattended_with_fake_ai(home, tmp_path, monkeypatch):
    cv = tmp_path / "cv.txt"
    cv.write_text(CV_TEXT, encoding="utf-8")
    script = tmp_path / "fake_ai.json"
    script.write_text(json.dumps({
        "cv": {"name": "Jo Bloggs", "email": "jo.bloggs@example.com", "location": "Leeds",
               "roles": [{"title": "Warehouse Supervisor", "employer": "Acme Logistics", "dates": "Jan 2020 - Present",
                          "bullets": ["Led a shift of 12 pickers and loaders", "Won employee of the year"]}],
               "skills": ["Excel", "SQL"], "role_families": ["operations", "customer"],
               "likely_titles": ["Warehouse Supervisor"]},
        "questions": {"questions": ["Dream job?", "Lowest pay?"]},
        "mapping": {"dream_titles": ["Operations Manager"], "salary_floor": 31000}}), encoding="utf-8")
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps(["Operations Manager", "31000"]), encoding="utf-8")
    monkeypatch.setenv("LEGWORK_FAKE_AI", str(script))
    rc = cli.main(["setup", "--yes", "--provider", "fake", "--cv", str(cv), "--town", "Leeds", "--floor", "28000",
                   "--interview", "--answers", str(answers)])
    assert rc == 0
    prefs = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    assert prefs["candidate"]["name"] == "Jo Bloggs" and prefs["salary"]["floor"] == 31000
    assert "operations manager" in prefs["tracks"]["dream"]["titles"]
    assert "operations supervisor" in prefs["tracks"]["dream"]["titles"]  # family from the CV
    content = json.loads(paths.cv_content_path().read_text(encoding="utf-8"))
    bullets = [r[1] for r in content["variants"]["dream"]["experience"] if r[0] == "bullet"]
    assert bullets == ["Led a shift of 12 pickers and loaders"]  # invented one dropped
    iv = json.loads((paths.profile_dir() / "interview.json").read_text(encoding="utf-8"))
    # --answers always pairs with the FIXED questions (AI-written ones vary run to run)
    from legwork import interview
    assert iv["answers"][0] == {"q": interview.FIXED[0][1], "a": "Operations Manager"}


def test_cli_setup_dry_run_writes_nothing(home, tmp_path, monkeypatch):
    cv = tmp_path / "cv.txt"
    cv.write_text(CV_TEXT, encoding="utf-8")
    monkeypatch.setattr(ai_detect, "detect", lambda **kw: [])
    rc = cli.main(["setup", "--yes", "--dry-run", "--provider", "none", "--cv", str(cv), "--town", "Leeds"])
    assert rc == 0
    assert not paths.prefs_path().exists() and not paths.cv_content_path().exists()


def test_bare_command_suggests_setup(home, capsys):
    assert cli.main([]) == 0
    assert "legwork setup" in capsys.readouterr().out


def test_rule_map_drops_workstyle_qualifiers_from_titles():
    from legwork import interview
    assert interview._titles("Process improvement lead, ideally hybrid") == ["Process improvement lead"]
    assert interview._titles("BI analyst / data analyst, remote") == ["BI analyst", "data analyst"]


# ------------------------------------------------------------------ step 4: sources
def _wiz(answers, monkeypatch, *, yes=False, dry=False, bun=False, probe=None):
    from types import SimpleNamespace
    from legwork import portals, setup as setup_mod
    monkeypatch.setattr(portals, "bun_exe", lambda: "/fake/bun" if bun else None)
    lines, it = [], iter(answers)
    w = setup_mod.Wizard(SimpleNamespace(yes=yes, dry_run=dry), input_fn=lambda prompt="": next(it), out=lines.append)
    w.probe = probe or (lambda name, cfg: pytest.fail("no network in tests"))
    return w, lines


def test_sources_adzuna_and_reed_enabled_and_masked(monkeypatch):
    calls = []
    w, lines = _wiz(["AZID1234", "SECRETKEY9876", "y", "reedkey-ABCD5678", "n", "n"], monkeypatch, bun=True,
                    probe=lambda n, c: calls.append(n) or (True, "1 result(s)"))
    prefs = {}
    w.ask_sources(prefs)
    assert prefs["sources"]["adzuna"] == {"enabled": True, "app_id": "AZID1234", "app_key": "SECRETKEY9876", "country": "gb"}
    assert prefs["sources"]["reed"]["enabled"] and prefs["sources"]["reed"]["api_key"] == "reedkey-ABCD5678"
    assert prefs["harvest"]["jobspy_enabled"] is False and calls == ["adzuna"]
    text = "\n".join(lines)
    assert "SECRETKEY9876" not in text and "reedkey-ABCD5678" not in text and "****9876" in text and "****5678" in text
    assert "You already have 2 sources on" in text and "will find nothing" not in text
    assert "legwork sources add-portal" in text and "Test search worked" in text


def test_sources_all_skipped_warns(monkeypatch):
    w, lines = _wiz(["", "", "n"], monkeypatch)
    prefs = {}
    w.ask_sources(prefs)
    assert not prefs.get("sources") and prefs["harvest"]["jobspy_enabled"] is False
    text = "\n".join(lines)
    assert "will find nothing" in text and "legwork sources jobspy on" in text and "need Bun" in text


def test_sources_jobspy_yes_path(monkeypatch):
    w, lines = _wiz(["", "", "y"], monkeypatch)
    prefs = {}
    w.ask_sources(prefs)
    assert prefs["harvest"]["jobspy_enabled"] is True
    text = "\n".join(lines)
    assert "will find nothing" not in text and "forbid automated scraping" in text
    assert "so you can safely skip" not in text


def test_sources_probe_failure_keeps_keys(monkeypatch):
    w, lines = _wiz(["id", "key1234", "y", "", "n"], monkeypatch, probe=lambda n, c: (False, "HTTP 401"))
    prefs = {}
    w.ask_sources(prefs)
    assert prefs["sources"]["adzuna"]["enabled"] and prefs["sources"]["adzuna"]["app_key"] == "key1234"
    assert "didn't work (HTTP 401)" in "\n".join(lines)


def test_sources_non_interactive_defaults_off_without_prompting(monkeypatch):
    w, lines = _wiz([], monkeypatch, yes=True)   # next() on empty iterator would raise
    prefs = {}
    w.ask_sources(prefs)
    assert not prefs.get("sources") and prefs["harvest"]["jobspy_enabled"] is False
    assert "will find nothing" in "\n".join(lines)


def test_setup_summary_lists_sources(home, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ai_detect, "detect", lambda **kw: [])
    rc = cli.main(["setup", "--yes", "--provider", "none", "--town", "Leeds"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Sources:        Adzuna off, Reed off, JobSpy off" in out and "will find nothing" in out
    prefs = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
    assert prefs["harvest"]["jobspy_enabled"] is False
