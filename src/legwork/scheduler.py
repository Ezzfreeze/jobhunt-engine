"""One daily-scan scheduler interface over the platform's own scheduler.

* Windows - Task Scheduler (``schtasks``), task ``automation.TASK_NAME``.
* macOS   - a launchd agent, ``~/Library/LaunchAgents/app.legwork.daily.plist``.
* Linux   - one user ``crontab`` line tagged ``# legwork-daily`` (``# legwork-daily-paused`` and commented out
  while paused, so the time survives a pause).

Every function returns ``(ok, message)`` (or a status dict) and never raises for a missing tool or an
unsupported platform: the dashboard shows the message instead.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import plistlib
import re
import shlex
import subprocess
import sys
from pathlib import Path

LABEL = "app.legwork.daily"
LEGACY_LABEL = "com.legwork.daily"
CRON_TAG = "# legwork-daily"
CRON_PAUSED_TAG = "# legwork-daily-paused"
NOT_INSTALLED = "No daily schedule is installed yet - run `legwork schedule --install`."
_TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def backend(platform: str | None = None) -> str | None:
    p = platform or sys.platform
    if p == "win32":
        return "schtasks"
    if p == "darwin":
        return "launchd"
    if p.startswith("linux"):
        return "cron"
    return None


def name(platform: str | None = None) -> str:
    return {"schtasks": "Task Scheduler", "launchd": "launchd", "cron": "cron"}.get(backend(platform), "Scheduler")


def unsupported() -> str:
    return (f"Daily scheduling isn't supported on {sys.platform} - run `legwork run` yourself, or use "
            "Windows Task Scheduler, macOS launchd or Linux cron.")


def _task_name() -> str:
    from .automation import TASK_NAME
    return TASK_NAME


def _run(cmd, **kw) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW, **kw)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, f"{cmd[0]} unavailable: {e}"
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def _hhmm(time: str) -> tuple[int, int]:
    m = _TIME.fullmatch(str(time or ""))
    if not m:
        raise ValueError("time must be HH:MM (24-hour)")
    return int(m.group(1)), int(m.group(2))


# ------------------------------------------------------------------ Windows
def _win_tr(cmd, env_home) -> str:
    tr = subprocess.list2cmdline(cmd)
    if env_home:
        tr = f'cmd /c "set "LEGWORK_HOME={str(env_home).replace(chr(34), "")}"&& {tr}"'
    return tr


# ------------------------------------------------------------------ launchd
def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _read_plist() -> dict | None:
    try:
        with plist_path().open("rb") as f:
            return plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None


def _write_plist(data: dict) -> None:
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        plistlib.dump(data, f)


# ------------------------------------------------------------------ cron
def _cron_read() -> tuple[bool, list[str], str]:
    rc, out = _run(["crontab", "-l"])
    if rc == 127:
        return False, [], out
    return True, (out.splitlines() if rc == 0 else []), ""   # rc 1 = "no crontab for user": start empty


def _cron_write(lines: list[str]) -> tuple[bool, str]:
    rc, out = _run(["crontab", "-"], input="\n".join(lines) + "\n")
    return rc == 0, out


def _cron_find(lines):
    for i, line in enumerate(lines):
        if CRON_TAG in line:
            text = line.strip()
            paused = text.startswith("#") and not text.startswith(CRON_TAG)
            body = re.sub(r"\s*# legwork-daily(-paused)?\s*$", "", text.lstrip("#").strip())
            fields = body.split(None, 5)
            try:
                return i, {"minute": int(fields[0]), "hour": int(fields[1]), "command": fields[5], "paused": paused}
            except (ValueError, IndexError):
                return i, None
    return None, None


def _cron_line(hour, minute, command, paused) -> str:
    line = f"{minute} {hour} * * * {command}  {CRON_PAUSED_TAG if paused else CRON_TAG}"
    return "# " + line if paused else line


# ------------------------------------------------------------------ the interface
def describe(time: str, cmd: list[str], env_home: str | None) -> str:
    """What `legwork schedule` would set up (printed before anything changes)."""
    hour, minute = _hhmm(time)
    kind = backend()
    if kind == "schtasks":
        return "Windows Task Scheduler:\n  " + subprocess.list2cmdline(
            ["schtasks", "/create", "/tn", _task_name(), "/tr", _win_tr(cmd, env_home), "/sc", "daily",
             "/st", f"{hour:02d}:{minute:02d}", "/f"])
    if kind == "launchd":
        return f"launchd agent -> {plist_path()} (daily at {hour:02d}:{minute:02d}): {' '.join(cmd)}"
    if kind == "cron":
        prefix = f"LEGWORK_HOME={shlex.quote(env_home)} " if env_home else ""
        return "cron line:\n  " + _cron_line(hour, minute, prefix + " ".join(shlex.quote(c) for c in cmd), False)
    return unsupported()


def install(time: str, cmd: list[str], env_home: str | None) -> tuple[bool, str]:
    hour, minute = _hhmm(time)
    kind = backend()
    if kind == "schtasks":
        from . import compat
        _run(["schtasks", "/delete", "/tn", compat.LEGACY_TASK_NAME, "/f"])
        rc, out = _run(["schtasks", "/create", "/tn", _task_name(), "/tr", _win_tr(cmd, env_home), "/sc", "daily",
                        "/st", f"{hour:02d}:{minute:02d}", "/f"])
        return rc == 0, out
    if kind == "launchd":
        legacy = plist_path().with_name(f"{LEGACY_LABEL}.plist")
        if legacy.exists():
            _run(["launchctl", "unload", str(legacy)])
            legacy.unlink(missing_ok=True)
        data = {"Label": LABEL, "ProgramArguments": [str(c) for c in cmd],
                "StartCalendarInterval": {"Hour": hour, "Minute": minute}, "Disabled": False}
        if env_home:
            data["EnvironmentVariables"] = {"LEGWORK_HOME": str(env_home)}
        try:
            _write_plist(data)
        except OSError as e:
            return False, f"could not write {plist_path()}: {e}"
        _run(["launchctl", "unload", str(plist_path())])
        rc, out = _run(["launchctl", "load", "-w", str(plist_path())])
        return rc == 0, out or "installed"
    if kind == "cron":
        ok, lines, err = _cron_read()
        if not ok:
            return False, err
        prefix = f"LEGWORK_HOME={shlex.quote(env_home)} " if env_home else ""
        command = prefix + " ".join(shlex.quote(c) for c in cmd)
        kept = [ln for ln in lines if CRON_TAG not in ln]
        ok, out = _cron_write(kept + [_cron_line(hour, minute, command, False)])
        return ok, out or "installed"
    return False, unsupported()


def remove() -> tuple[bool, str]:
    kind = backend()
    if kind == "schtasks":
        rc, out = _run(["schtasks", "/delete", "/tn", _task_name(), "/f"])
        return rc == 0, out
    if kind == "launchd":
        _run(["launchctl", "unload", "-w", str(plist_path())])
        plist_path().unlink(missing_ok=True)
        return True, "removed"
    if kind == "cron":
        ok, lines, err = _cron_read()
        if not ok:
            return False, err
        return _cron_write([ln for ln in lines if CRON_TAG not in ln])
    return False, unsupported()


def set_time(time: str) -> tuple[bool, str]:
    """Move the daily start time, keeping a paused schedule paused."""
    try:
        hour, minute = _hhmm(time)
    except ValueError as e:
        return False, str(e)
    kind = backend()
    if kind == "schtasks":
        rc, out = _run(["schtasks", "/change", "/tn", _task_name(), "/st", f"{hour:02d}:{minute:02d}"])
        return rc == 0, out
    if kind == "launchd":
        data = _read_plist()
        if data is None:
            return False, NOT_INSTALLED
        data["StartCalendarInterval"] = {"Hour": hour, "Minute": minute}
        try:
            _write_plist(data)
        except OSError as e:
            return False, str(e)
        if not data.get("Disabled"):
            _run(["launchctl", "unload", str(plist_path())])
            rc, out = _run(["launchctl", "load", "-w", str(plist_path())])
            return rc == 0, out
        return True, "time updated (schedule stays paused)"
    if kind == "cron":
        ok, lines, err = _cron_read()
        if not ok:
            return False, err
        i, cur = _cron_find(lines)
        if cur is None:
            return False, NOT_INSTALLED
        lines[i] = _cron_line(hour, minute, cur["command"], cur["paused"])
        return _cron_write(lines)
    return False, unsupported()


def set_enabled(on: bool) -> tuple[bool, str]:
    """Pause / resume the daily scan in the platform scheduler."""
    kind = backend()
    if kind == "schtasks":
        rc, out = _run(["schtasks", "/change", "/tn", _task_name(), "/enable" if on else "/disable"])
        return rc == 0, out
    if kind == "launchd":
        data = _read_plist()
        if data is None:
            return False, NOT_INSTALLED
        data["Disabled"] = not on
        try:
            _write_plist(data)
        except OSError as e:
            return False, str(e)
        rc, out = _run(["launchctl", "load" if on else "unload", "-w", str(plist_path())])
        return (rc == 0 or not on), out   # unloading an agent that isn't loaded is fine
    if kind == "cron":
        ok, lines, err = _cron_read()
        if not ok:
            return False, err
        i, cur = _cron_find(lines)
        if cur is None:
            return False, NOT_INSTALLED
        lines[i] = _cron_line(cur["hour"], cur["minute"], cur["command"], not on)
        return _cron_write(lines)
    return False, unsupported()


def _parse_uk(s):
    try:
        return dt.datetime.strptime(s, "%d/%m/%Y %H:%M:%S").isoformat()
    except Exception:
        return None


def status() -> dict:
    """{state: Ready|Disabled, time, next, last, result, wake, backend} or {error, backend}."""
    kind = backend()
    if kind == "schtasks":
        val = {"backend": kind}
        try:
            out = subprocess.run(["schtasks", "/query", "/tn", _task_name(), "/fo", "csv", "/v"],
                                 capture_output=True, text=True, timeout=10, creationflags=_NO_WINDOW).stdout
            rows = list(csv.reader(io.StringIO(out)))
            h, v = rows[0], rows[1]
            g = lambda k: v[h.index(k)].strip() if k in h else ""
            val.update({"next": _parse_uk(g("Next Run Time")), "last": _parse_uk(g("Last Run Time")),
                        "result": g("Last Result"), "state": g("Status"), "time": g("Start Time")[:5]})
        except Exception as e:
            val["error"] = str(e)
        try:
            w = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "(Get-ScheduledTask -TaskName '" + _task_name() + "').Settings.WakeToRun"],
                               capture_output=True, text=True, timeout=15, creationflags=_NO_WINDOW).stdout.strip()
            val["wake"] = w == "True"
        except Exception:
            val["wake"] = None
        return val
    base = {"backend": kind, "next": None, "last": None, "result": None, "wake": None}
    if kind == "launchd":
        data = _read_plist()
        if data is None:
            return {"backend": kind, "error": NOT_INSTALLED}
        cal = data.get("StartCalendarInterval") or {}
        try:
            when = f"{int(cal['Hour']):02d}:{int(cal['Minute']):02d}"
        except (KeyError, TypeError, ValueError):
            when = ""
        return dict(base, state="Disabled" if data.get("Disabled") else "Ready", time=when)
    if kind == "cron":
        ok, lines, err = _cron_read()
        if not ok:
            return {"backend": kind, "error": err}
        _i, cur = _cron_find(lines)
        if cur is None:
            return {"backend": kind, "error": NOT_INSTALLED}
        return dict(base, state="Disabled" if cur["paused"] else "Ready",
                    time=f"{cur['hour']:02d}:{cur['minute']:02d}")
    return {"backend": None, "error": unsupported()}
