from __future__ import annotations

from pathlib import Path


def test_environment_fallback_only_fills_unset_new_names(monkeypatch):
    from legwork import compat

    environ = {
        "JOBHUNT_HOME": "old-home",
        "JOBHUNT_IMAP_PASSWORD": "old-secret",
        "LEGWORK_HOME": "new-home",
    }
    used = compat.apply_env_fallbacks(environ)

    assert environ["JOBHUNT_HOME"] == "old-home"
    assert environ["LEGWORK_HOME"] == "new-home"
    assert environ["LEGWORK_IMAP_PASSWORD"] == "old-secret"
    assert used == {"JOBHUNT_IMAP_PASSWORD"}


def test_existing_default_legacy_home_is_reused(monkeypatch, tmp_path):
    from legwork import compat

    old_home = tmp_path / ".jobhunt"
    old_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("LEGWORK_HOME", raising=False)
    monkeypatch.delenv("JOBHUNT_HOME", raising=False)

    assert compat.home() == old_home
    assert ".jobhunt" in compat.compatibility_message()
    assert "migrate-home" in compat.compatibility_message()


def test_legacy_home_environment_fallback_is_used(monkeypatch, tmp_path):
    from legwork import compat

    old_home = tmp_path / "previous-home"
    old_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("JOBHUNT_HOME", str(old_home))
    monkeypatch.delenv("LEGWORK_HOME", raising=False)
    compat._LEGACY_ENV_USED.clear()
    compat.apply_env_fallbacks()

    assert compat.home() == old_home
    assert "previous environment-variable names" in compat.compatibility_message()
    assert compat.LEGACY_HOME_ENV in compat._LEGACY_ENV_VALUES


def test_migrate_home_dry_run_only_reports_changes(monkeypatch, tmp_path):
    from legwork import compat

    old_home = tmp_path / ".jobhunt"
    old_home.mkdir()
    (old_home / "profile.json").write_text("fictional", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("JOBHUNT_HOME", raising=False)
    monkeypatch.delenv("LEGWORK_HOME", raising=False)
    compat._LEGACY_ENV_USED.clear()
    compat._LEGACY_ENV_VALUES.clear()
    compat._SYNTHESIZED_ENV.clear()
    compat._LEGACY_HOME = old_home

    ok, message = compat.migrate_home(dry_run=True)

    assert ok and "would copy 1 file" in message
    assert old_home.is_dir()
    assert not (tmp_path / ".legwork").exists()
    assert not old_home.with_name(".jobhunt.migrated").exists()


def test_migrate_home_performs_verified_copy_then_rename(monkeypatch, tmp_path):
    from legwork import compat

    old_home = tmp_path / ".jobhunt"
    old_home.mkdir()
    (old_home / "profile.json").write_text("fictional", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("JOBHUNT_HOME", raising=False)
    monkeypatch.delenv("LEGWORK_HOME", raising=False)
    compat._LEGACY_ENV_USED.clear()
    compat._LEGACY_ENV_VALUES.clear()
    compat._SYNTHESIZED_ENV.clear()
    compat._LEGACY_HOME = old_home

    ok, message = compat.migrate_home()

    assert ok and "Copied and verified 1 file" in message
    assert (tmp_path / ".legwork" / "profile.json").read_text(encoding="utf-8") == "fictional"
    assert not old_home.exists()
    assert (tmp_path / ".jobhunt.migrated" / "profile.json").exists()
    assert compat.home() == tmp_path / ".legwork"
    monkeypatch.setenv("JOBHUNT_HOME", str(old_home))
    compat.apply_env_fallbacks()
    assert compat.home() == tmp_path / ".legwork"
    assert compat.migrate_home() == (False, f"Legacy home has already been migrated: {old_home.with_name(old_home.name + '.migrated')}")


def test_server_accepts_new_and_previous_headers(chat_server):
    client = chat_server()
    body = {"action": "settings_preview", "form": {"floor": "30000"}}

    new_header = client.post("/profile/action", body, headers={"X-JobHunt": None, "X-Legwork": "1"})
    old_header = client.post("/profile/action", body, headers={"X-Legwork": None, "X-JobHunt": "1"})

    assert new_header[0] == 200
    assert old_header[0] == 200


def test_server_accepts_previous_token_header(chat_server):
    client = chat_server()
    code, _ = client.post("/chat/state", {}, headers={"X-Legwork-Token": None, "X-JobHunt-Token": client.token})
    assert code == 200
