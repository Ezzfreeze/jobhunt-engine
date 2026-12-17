"""JobSpy harvesting is opt-in (Indeed/LinkedIn forbid automated scraping).

The rules under test:
  * a NEW home (no preferences.json) is OFF;
  * a home from before the opt-in (preferences.json with no `harvest.jobspy_enabled` key) still
    harvests, and its file is never rewritten to add the key;
  * `legwork sources jobspy on|off|status` is the only way to change it, and `on` needs consent;
  * `legwork run` skips JobSpy with one clear line when it is off.

Nothing here touches the network: the harvest entry points are monkeypatched or gated.
"""
import json
import types

from legwork import cli, jobspy_harvest, paths, profile, score, tools


def _write_prefs(**harvest):
    """A preferences.json in the test home: the shipped example, without the JobSpy key by default."""
    p = json.loads(paths.resource("preferences.example.json").read_text(encoding="utf-8"))
    p["harvest"].pop(jobspy_harvest.PREF_KEY, None)
    p["harvest"].update(harvest)
    paths.prefs_path().write_text(json.dumps(p, indent=1, ensure_ascii=False), encoding="utf-8")
    return paths.prefs_path()


def _key():
    return json.loads(paths.prefs_path().read_text(encoding="utf-8"))["harvest"].get(jobspy_harvest.PREF_KEY, "<absent>")


# ------------------------------------------------------------------ the rule
def test_new_home_is_disabled(home):
    assert not paths.prefs_path().exists()
    assert jobspy_harvest.enabled(score.load_prefs()) is False
    assert jobspy_harvest.enabled() is False
    # and the entry points refuse without touching a network or writing a seed file
    assert jobspy_harvest.run(prefs=score.load_prefs()) == (None, [], [jobspy_harvest.OFF_HINT])
    assert jobspy_harvest.harvest(48, 20, ["indeed"], prefs=score.load_prefs()) == ([], [jobspy_harvest.OFF_HINT])
    assert not list(paths.data_dir().glob("seed_jobspy_*.json"))


def test_existing_home_without_the_key_is_enabled_and_untouched(home, capsys):
    p = _write_prefs()
    before = p.read_bytes()
    assert jobspy_harvest.PREF_KEY not in score.load_prefs()["harvest"]
    assert jobspy_harvest.enabled() is True
    assert cli.main(["sources", "jobspy", "status"]) == 0
    assert "ON" in capsys.readouterr().out
    assert p.read_bytes() == before        # reading the rule never rewrites their file
    assert _key() == "<absent>"            # ...and never adds the key behind their back
    assert profile.history() == []         # no snapshot for a read either


def test_key_true_opens_and_key_false_closes(home):
    _write_prefs(**{jobspy_harvest.PREF_KEY: True})
    assert jobspy_harvest.enabled() is True
    _write_prefs(**{jobspy_harvest.PREF_KEY: False})
    assert jobspy_harvest.enabled() is False


# ------------------------------------------------------------------ `legwork sources jobspy`
def test_sources_jobspy_on_yes_writes_the_key_and_snapshots(home):
    _write_prefs()
    assert cli.main(["sources", "jobspy", "on", "--yes"]) == 0
    assert _key() is True
    assert jobspy_harvest.enabled(score.load_prefs()) is True
    assert profile.history()               # profile.save_prefs keeps a snapshot first
    assert cli.main(["sources", "jobspy", "off"]) == 0
    assert _key() is False
    assert jobspy_harvest.enabled() is False


def test_sources_jobspy_on_consent(home, capsys, monkeypatch):
    _write_prefs()
    monkeypatch.setattr("builtins.input", lambda *a, **k: "")      # pressed Enter -> no consent
    assert cli.main(["sources", "jobspy", "on"]) == 1
    out = capsys.readouterr().out
    assert "terms of service" in out and "Nothing changed" in out
    assert _key() == "<absent>"
    monkeypatch.setattr("builtins.input", lambda *a, **k: "yes")   # typed yes -> writes the key
    assert cli.main(["sources", "jobspy", "on"]) == 0
    assert _key() is True


def test_sources_jobspy_on_needs_a_profile_first(home, capsys):
    # never materialise the shipped fictional example as someone's real settings
    assert not paths.prefs_path().exists()
    assert cli.main(["sources", "jobspy", "on", "--yes"]) == 1
    assert "legwork setup" in capsys.readouterr().out
    assert not paths.prefs_path().exists()


def test_sources_jobspy_status_defaults_to_status(home, capsys):
    _write_prefs(**{jobspy_harvest.PREF_KEY: False})
    assert cli.main(["sources", "jobspy"]) == 0
    assert "JobSpy harvest: off" in capsys.readouterr().out


# ------------------------------------------------------------------ `legwork init`
def test_init_records_the_off_default_for_a_new_home(home):
    assert cli.main(["init", "--yes", "--name", "Jo", "--town", "Leeds"]) == 0
    assert _key() is False and jobspy_harvest.enabled() is False


def test_init_force_on_a_legacy_home_keeps_its_choice(home):
    _write_prefs()
    assert cli.main(["init", "--yes", "--force", "--name", "Jo", "--town", "Leeds"]) == 0
    assert _key() == "<absent>"                # an existing home is not silently switched off
    assert jobspy_harvest.enabled() is True


# ------------------------------------------------------------------ `legwork run`
def test_run_skips_jobspy_when_disabled(home, monkeypatch, capsys):
    def boom(*a, **k):
        raise AssertionError("JobSpy must not run when it is off")
    monkeypatch.setattr(jobspy_harvest, "harvest", boom)
    monkeypatch.setattr(jobspy_harvest, "run", boom)
    assert cli.main(["run"]) == 0
    assert jobspy_harvest.OFF_HINT in capsys.readouterr().out


def test_empty_same_day_harvest_does_not_wipe_existing_seed(home, monkeypatch):
    import datetime
    prefs = _write_prefs(**{jobspy_harvest.PREF_KEY: True})
    from legwork import paths
    out = paths.data_dir() / f"seed_jobspy_{datetime.date.today()}.json"
    out.write_text('[{"title":"Saved seed","company":"Acme","url":"https://example.test/job/1"}]', encoding="utf-8")
    monkeypatch.setattr(jobspy_harvest, "harvest", lambda *a, **kw: ([], ["no new jobs"]))
    result_path, jobs, log = jobspy_harvest.run(prefs=score.load_prefs())
    assert result_path == str(out) and jobs == []
    assert json.loads(out.read_text(encoding="utf-8"))[0]["title"] == "Saved seed"
    assert any("kept existing seed" in line for line in log)


def test_run_uses_jobspy_when_enabled(home, monkeypatch):
    _write_prefs(**{jobspy_harvest.PREF_KEY: True})
    calls = []

    def fake_run(hours, per, sites, out=None, prefs=None):
        calls.append((hours, per, tuple(sites)))
        return None, [], ["fake harvest ran"]

    monkeypatch.setattr(jobspy_harvest, "run", fake_run)
    res = tools.run_pipeline(harvest=True, auto_read=False)
    assert calls and calls[0][2] == ("indeed", "linkedin")
    assert "fake harvest ran" in res["log"]


# ------------------------------------------------------------------ Automations page
def test_automations_page_shows_jobspy_off_not_failed(home):
    from legwork import automation, automations_page, db
    db.init_db()
    snap = automation.snapshot(automation.conn())
    row = next(i for i in snap["items"] if i["key"] == "jobspy")
    assert row["health"] == "off" and row["reason"] == jobspy_harvest.OFF_HINT
    assert row["why"] is None                    # Off is a choice, not an anomaly to chase
    body, _ = automations_page.build(snap)
    assert ">Off<" in body and "JobSpy harvest is off" in body
    assert automation.trigger("jobspy")["state"] == "off"


def test_automations_page_shows_jobspy_on_when_opted_in(home):
    from legwork import automation, automations_page, db
    db.init_db()
    _write_prefs(**{jobspy_harvest.PREF_KEY: True})
    snap = automation.snapshot(automation.conn())
    row = next(i for i in snap["items"] if i["key"] == "jobspy")
    assert row["health"] != "off"
    body, _ = automations_page.build(snap)
    assert ">Off<" not in body


# ------------------------------------------------------------------ setup wizard
def test_setup_asks_once_and_defaults_to_no(home):
    from legwork import setup as setup_mod
    lines, prompts = [], []

    def fake_input(prompt):
        prompts.append(prompt)
        return ""

    w = setup_mod.Wizard(types.SimpleNamespace(yes=False, dry_run=True), input_fn=fake_input, out=lines.append)
    assert w.ask_jobspy() is False
    text = "\n".join(lines)
    assert "Indeed and LinkedIn" in text and "terms of service" in text and "rate-limited or blocked" in text
    assert any("y/N" in p for p in prompts)       # the typed prompt defaults to No
    w2 = setup_mod.Wizard(types.SimpleNamespace(yes=False, dry_run=True), input_fn=lambda q: "y", out=lines.append)
    assert w2.ask_jobspy() is True


def test_setup_records_the_answer_in_a_new_home(home, monkeypatch):
    from legwork import ai_detect
    monkeypatch.setattr(ai_detect, "detect", lambda **kw: [])
    assert cli.main(["setup", "--yes", "--provider", "none", "--town", "Leeds"]) == 0
    assert _key() is False                     # --yes takes the default: off
    assert jobspy_harvest.enabled(score.load_prefs()) is False


# ------------------------------------------------------------------ demo stays offline
def test_demo_home_has_jobspy_off(in_demo):
    assert jobspy_harvest.enabled(score.load_prefs()) is False
