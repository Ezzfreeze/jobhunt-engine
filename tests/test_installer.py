"""Installer entry points and update behavior; all tests are offline and isolated."""
from __future__ import annotations

import shutil
import subprocess
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from legwork import app, cli


REPO = Path(__file__).resolve().parents[1]


def _shell_path(path: Path) -> str:
    value = str(path)
    if path.drive:
        return "/" + path.drive[0].lower() + value[len(path.drive):].replace("\\", "/")
    return value


def test_installer_scripts_are_ascii_safe_and_have_one_repo_setting():
    expected = "https://github.com/Ezzfreeze/jobhunt-engine"
    for name in ("install.ps1", "install.sh"):
        data = (REPO / name).read_bytes()
        text = data.decode("ascii")
        assert text.count(expected) == 1
        assert "REPO-RENAME" in text
        assert "sudo" not in text.lower()
        assert "-executionpolicy" not in text.lower()


def test_posix_installer_passes_shell_syntax_check():
    shell = shutil.which("sh")
    if not shell:
        pytest.skip("sh is not installed")
    result = subprocess.run([shell, "-n", _shell_path(REPO / "install.sh")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_powershell_installer_passes_powershell_parser():
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if not powershell:
        pytest.skip("PowerShell is not installed")
    script = str(REPO / "install.ps1")
    script_literal = "'" + script.replace("'", "''") + "'"
    command = (
        "$tokens = $null; $errors = $null; "
        "[System.Management.Automation.Language.Parser]::ParseFile(" + script_literal + ", "
        "[ref]$tokens, [ref]$errors) > $null; "
        "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_ }; exit 1 }"
    )
    result = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_update_requires_managed_non_editable_virtualenv():
    target, reason = cli._update_target(
        {"kind": "git", "repo": "https://github.com/Ezzfreeze/jobhunt-engine", "branch": "main"},  # REPO-RENAME: update after repository rename
        in_venv=False,
        editable=False,
    )
    assert target is None
    assert "virtual environment" in reason.lower()
    assert cli._update_target({"kind": "local"}, in_venv=True, editable=False)[0] is None

    target, reason = cli._update_target(
        {"kind": "git", "repo": "https://github.com/Ezzfreeze/jobhunt-engine", "branch": "main"},  # REPO-RENAME: update after repository rename
        in_venv=True,
        editable=True,
    )
    assert target is None
    assert "editable" in reason.lower()


def test_update_target_is_derived_from_installer_metadata():
    target, reason = cli._update_target(
        {"kind": "git", "repo": "https://github.com/Ezzfreeze/jobhunt-engine", "branch": "release/1.2"},  # REPO-RENAME: update after repository rename
        in_venv=True,
        editable=False,
    )
    assert reason is None
    assert target == "legwork-app[mcp,import] @ git+https://github.com/Ezzfreeze/jobhunt-engine@release/1.2"  # REPO-RENAME: update after repository rename

    for metadata in (
        {"kind": "git", "repo": "https://evil.example/repo", "branch": "main"},
        {"kind": "git", "repo": "https://github.com/owner/repo?branch=main", "branch": "main"},
        {"kind": "git", "repo": "https://github.com/owner/repo", "branch": "../other"},
        {"kind": "git", "repo": "https://github.com/owner/repo", "branch": "feature//name"},
    ):
        target, reason = cli._update_target(metadata, in_venv=True, editable=False)
        assert target is None
        assert reason


def test_update_runs_pip_and_reports_version_change(monkeypatch, tmp_path, capsys):
    metadata = tmp_path / "install.json"
    metadata.write_text(
        '{"kind":"git","repo":"https://github.com/Ezzfreeze/jobhunt-engine","branch":"main"}',  # REPO-RENAME: update after repository rename
        encoding="utf-8",
    )
    monkeypatch.setattr(cli.sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(cli, "_is_editable_install", lambda: False)
    calls = []
    versions = iter(("0.4.0", "0.4.1"))

    def fake_run(command, **kwargs):
        calls.append(command)
        if "-m" in command and "pip" in command:
            return type("Result", (), {"returncode": 0})()
        return type("VersionResult", (), {"returncode": 0, "stdout": next(versions)})()

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    from legwork import ops
    monkeypatch.setattr(ops, "doctor", lambda network=False: 0)
    assert cli.cmd_update(None) == 0
    output = capsys.readouterr().out
    assert "0.4.0 -> 0.4.1" in output
    assert any("pip" in call for call in calls)


def test_fresh_serve_page_shows_demo_and_setup_guidance(home, monkeypatch):
    assert not (home / "profile" / "preferences.json").exists()
    from legwork import web_guard
    web_guard.set_bind("127.0.0.1")
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    monkeypatch.setattr(app, "PORT", server.server_address[1])
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = "http://127.0.0.1:%s/" % server.server_address[1]
        with urllib.request.urlopen(url, timeout=15) as response:
            page = response.read().decode("utf-8")
        assert "Welcome to Legwork" in page
        assert "legwork demo" in page
        assert "legwork demo" in page
        assert "browser setup wizard" in page
        assert not (home / "profile" / "preferences.json").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_install_sh_never_puts_a_heredoc_inside_command_substitution():
    """macOS /bin/bash 3.2 fails to parse $(cat <<EOF ... case ...) ... EOF) - CI caught it on 16 Dec."""
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")
    assert "$(cat <<" not in text
