"""The daily-scan scheduler interface: Windows schtasks, macOS launchd, Linux cron (subprocess always faked)."""
import plistlib
import types

import pytest

from legwork import automation, ops, scheduler


class FakeCron:
    """crontab -l / crontab - against an in-memory table."""

    def __init__(self, text="", missing=False):
        self.text, self.missing, self.calls = text, missing, []

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        if self.missing:
            raise FileNotFoundError("crontab")
        if cmd == ["crontab", "-l"]:
            if not self.text:
                return types.SimpleNamespace(returncode=1, stdout="", stderr="no crontab for user")
            return types.SimpleNamespace(returncode=0, stdout=self.text, stderr="")
        if cmd == ["crontab", "-"]:
            self.text = kw["input"]
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")


@pytest.fixture()
def linux(monkeypatch):
    monkeypatch.setattr(scheduler.sys, "platform", "linux")
    cron = FakeCron("MAILTO=me\n0 1 * * * backup.sh\n")
    monkeypatch.setattr(scheduler.subprocess, "run", cron)
    automation._sched["at"] = None
    return cron


@pytest.fixture()
def mac(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduler.sys, "platform", "darwin")
    monkeypatch.setattr(scheduler.Path, "home", lambda: tmp_path)
    calls = []
    monkeypatch.setattr(scheduler.subprocess, "run", lambda cmd, **kw: (
        calls.append(list(cmd)) or types.SimpleNamespace(returncode=0, stdout="", stderr="")))
    automation._sched["at"] = None
    return calls


def test_backend_per_platform():
    assert scheduler.backend("win32") == "schtasks"
    assert scheduler.backend("darwin") == "launchd"
    assert scheduler.backend("linux") == "cron"
    assert scheduler.backend("sunos5") is None


def test_cron_install_pause_resume_and_time_keep_other_lines(linux, monkeypatch, tmp_path):
    import shlex
    odd_home = tmp_path / "Legwork & co"     # a real, writable folder whose name needs shell quoting
    monkeypatch.setenv("LEGWORK_HOME", str(odd_home))
    assert ops.schedule("06:30", install=True) == 0
    assert f"30 6 * * * LEGWORK_HOME={shlex.quote(str(odd_home))} " in linux.text
    assert linux.text.rstrip().endswith("# legwork-daily")
    assert "0 1 * * * backup.sh" in linux.text and "MAILTO=me" in linux.text
    assert automation._query_scheduler()["state"] == "Ready"

    assert automation.set_enabled("daily_scan", False)["ok"]
    line = next(ln for ln in linux.text.splitlines() if "legwork-daily" in ln)
    assert line.startswith("# 30 6 * * * ") and line.endswith("# legwork-daily-paused")
    st = automation._query_scheduler()
    assert st["state"] == "Disabled" and st["time"] == "06:30"

    assert automation.set_time("08:30")["ok"]                     # a paused schedule stays paused
    st = automation._query_scheduler()
    assert st["state"] == "Disabled" and st["time"] == "08:30"

    assert automation.set_enabled("daily_scan", True)["ok"]
    line = next(ln for ln in linux.text.splitlines() if "legwork-daily" in ln)
    assert line.startswith("30 8 * * * ") and line.endswith("# legwork-daily")
    assert sum("legwork-daily" in ln for ln in linux.text.splitlines()) == 1

    assert ops.schedule(remove=True) == 0
    assert "legwork-daily" not in linux.text and "backup.sh" in linux.text


def test_cron_controls_without_a_schedule_explain_instead_of_crashing(linux):
    res = automation.set_time("06:30")
    assert not res["ok"] and "legwork schedule --install" in res["error"]
    assert not automation.set_enabled("daily_scan", False)["ok"]
    assert "error" in automation._query_scheduler()


def test_missing_crontab_binary_is_a_message_not_a_crash(monkeypatch):
    monkeypatch.setattr(scheduler.sys, "platform", "linux")
    monkeypatch.setattr(scheduler.subprocess, "run", FakeCron(missing=True))
    assert not automation.set_time("06:30")["ok"]
    assert "unavailable" in scheduler.status()["error"]


def test_launchd_install_pause_time_resume(mac, tmp_path, monkeypatch):
    monkeypatch.setenv("LEGWORK_HOME", str(tmp_path / "Legwork & Work"))
    legacy = tmp_path / "Library" / "LaunchAgents" / "com.legwork.daily.plist"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"old")
    assert ops.schedule("06:30", install=True) == 0
    path = tmp_path / "Library" / "LaunchAgents" / "app.legwork.daily.plist"
    data = plistlib.loads(path.read_bytes())
    assert data["Label"] == "app.legwork.daily"
    assert data["StartCalendarInterval"] == {"Hour": 6, "Minute": 30}
    assert data["EnvironmentVariables"]["LEGWORK_HOME"] == str(tmp_path / "Legwork & Work")
    assert not legacy.exists()
    assert ["launchctl", "load", "-w", str(path)] in mac

    assert automation.set_enabled("daily_scan", False)["ok"]
    assert plistlib.loads(path.read_bytes())["Disabled"] is True
    assert ["launchctl", "unload", "-w", str(path)] in mac
    assert automation._query_scheduler()["state"] == "Disabled"
    assert automation.set_time("09:30")["ok"]
    assert automation._query_scheduler() == dict(automation._query_scheduler(), state="Disabled", time="09:30")
    assert automation.set_enabled("daily_scan", True)["ok"]
    assert automation._query_scheduler()["state"] == "Ready"


def test_windows_controls_use_schtasks(monkeypatch):
    monkeypatch.setattr(scheduler.sys, "platform", "win32")
    calls = []
    monkeypatch.setattr(scheduler.subprocess, "run", lambda cmd, **kw: (
        calls.append(list(cmd)) or types.SimpleNamespace(returncode=0, stdout="SUCCESS", stderr="")))
    assert automation.set_time("06:30")["ok"]
    assert automation.set_enabled("daily_scan", False)["ok"]
    assert ["schtasks", "/change", "/tn", automation.TASK_NAME, "/st", "06:30"] in calls
    assert ["schtasks", "/change", "/tn", automation.TASK_NAME, "/disable"] in calls


def test_unsupported_platform_is_a_clear_message(monkeypatch, capsys):
    monkeypatch.setattr(scheduler.sys, "platform", "sunos5")
    monkeypatch.setattr(scheduler.subprocess, "run", lambda *a, **k: pytest.fail("no scheduler call"))
    assert ops.schedule("07:30", install=True) == 2
    assert "isn't supported" in capsys.readouterr().out
    res = automation.set_enabled("daily_scan", False)
    assert not res["ok"] and "isn't supported" in res["error"]
    assert "isn't supported" in automation._query_scheduler()["error"]


def test_wake_to_run_is_windows_only(monkeypatch):
    monkeypatch.setattr(automation.sys, "platform", "linux")
    monkeypatch.setattr(automation.subprocess, "run", lambda *a, **k: pytest.fail("no powershell"))
    assert not automation.set_wake(True)["ok"]


def test_bad_time_is_refused(linux):
    assert ops.schedule("25:00", install=True) == 2
    assert not automation.set_time("7:5")["ok"]
