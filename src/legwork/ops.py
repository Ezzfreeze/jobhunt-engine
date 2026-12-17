"""`legwork doctor` and `legwork schedule`."""
from __future__ import annotations

import importlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from . import paths

OK, WARN, BAD = "ok", "warn", "FAIL"
REQUIRED_PREFS = ("candidate", "salary", "location", "tracks", "scoring", "report", "likelihood", "harvest")


def _check(results, level, what, detail=""):
    results.append((level, what, detail))


def doctor_checks(network=True, cli_connections=True) -> list[dict]:
    """Every install check as data: [{check, level: ok|warn|fail, msg}] (doctor() prints the same)."""
    rows = _run_checks(network, cli_connections)
    from . import compat
    message = compat.compatibility_message()
    if message:
        _check(rows, OK, "compatibility", message)
    return [{"check": w, "level": {BAD: "fail"}.get(lv, lv), "msg": d} for lv, w, d in rows]


def _run_checks(network=True, cli_connections=True) -> list:
    r = []
    v = sys.version_info
    _check(r, OK if v >= (3, 10) else BAD, "Python", f"{v.major}.{v.minor}.{v.micro} ({sys.executable})")
    for mod, need, hint in (("docx", True, "python-docx"), ("reportlab", True, "reportlab"),
                            ("jobspy", False, "only needed if you switch JobSpy on: legwork sources jobspy on"),
                            ("mcp", False, 'pip install "legwork-app[mcp]"'),
                            ("pypdf", False, 'pip install "legwork-app[import]" (PDF CV import)')):
        try:
            importlib.import_module(mod)
            _check(r, OK, f"package {mod}")
        except Exception as e:
            _check(r, BAD if need else WARN, f"package {mod}", f"missing - {hint} ({type(e).__name__})")
    home = paths.home()
    try:
        paths.data_dir()
        probe = home / ".write_test"
        probe.write_text("x")
        probe.unlink()
        _check(r, OK, "home folder", str(home))
    except OSError as e:
        _check(r, BAD, "home folder", f"{home} not writable: {e}")
    pp = paths.prefs_path()
    if pp.exists():
        try:
            p = json.loads(pp.read_text(encoding="utf-8"))
            missing = [k for k in REQUIRED_PREFS if k not in p]
            searches = p.get("harvest", {}).get("searches", [])
            if missing:
                _check(r, BAD, "preferences.json", f"missing sections: {', '.join(missing)}")
            elif not searches:
                _check(r, WARN, "preferences.json", "no harvest searches - `legwork harvest` will find nothing")
            else:
                _check(r, OK, "preferences.json", f"{len(searches)} searches, floor {p['salary'].get('floor')}")
        except ValueError as e:
            _check(r, BAD, "preferences.json", f"not valid JSON: {e}")
    else:
        _check(r, WARN, "preferences.json", "not created yet - run `legwork init` (using the fictional example)")
    cp = paths.cv_content_path()
    if cp.exists():
        try:
            c = json.loads(cp.read_text(encoding="utf-8"))
            body = json.dumps({k: v for k, v in c.items() if k != "_note"})
            todos = body.count("TODO") + body.count("UNVERIFIED")
            for k in ("name", "contact", "variants", "skill_groups"):
                c[k]
            _check(r, WARN if todos else OK, "cv_content.json", f"{todos} TODO/UNVERIFIED item(s) left to check" if todos else "complete")
        except (ValueError, KeyError) as e:
            _check(r, BAD, "cv_content.json", f"invalid: {e}")
    else:
        _check(r, WARN, "cv_content.json", "not created yet - CVs will use the fictional example")
    try:
        from . import db
        c = db.init_db()
        n = c.execute("SELECT count(*) FROM jobs").fetchone()[0]
        a = c.execute("SELECT count(*) FROM applications").fetchone()[0]
        _check(r, OK, "database", f"{paths.db_path()} - {n} jobs, {a} applications")
    except Exception as e:
        _check(r, BAD, "database", str(e))
    if network:
        try:
            req = urllib.request.Request("https://uk.indeed.com/", headers={"User-Agent": "Mozilla/5.0 legwork-doctor"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                _check(r, OK, "job boards reachable", f"indeed HTTP {resp.status}")
        except Exception as e:
            code = getattr(e, "code", None)
            _check(r, WARN, "job boards reachable",
                   f"indeed answered {code} (boards often block simple probes; harvest may still work)" if code
                   else f"no connection: {e}")
    try:
        from . import ai_detect
        tools = [t for t in ai_detect.detect(check_cli_connections=cli_connections) if t.found]
        if not tools:
            _check(r, WARN, "AI tools", "none found - Legwork works without one; `legwork setup` explains options")
        for t in tools:
            bits = []
            if t.headless:
                bits.append("can read CVs")
            if t.mcp:
                bits.append({True: "MCP connected", False: "MCP not connected - `legwork setup --connect "
                             + t.key + "`", None: "MCP status unknown"}[t.connected])
            if t.key == "ollama":
                bits.append(f"{len(t.models)} model(s)" if t.models else "not running / no models")
            _check(r, OK if (t.connected or not t.mcp) else WARN, f"AI: {t.name}",
                   f"{t.version} - {', '.join(bits)}".strip(" -"))
    except Exception as e:  # detection must never break doctor
        _check(r, WARN, "AI tools", f"detection failed: {e}")
    try:
        from . import dispatch
        lvl, msg = dispatch.trust_check()
        _check(r, OK if lvl == "ok" else WARN, "AI hand-off", msg)
    except Exception as e:
        _check(r, WARN, "AI hand-off", f"check failed: {e}")
    try:   # job-board APIs: state + call budget (keys are never printed)
        from . import sources, apibudget
        prefs_src = {}
        try:
            prefs_src = json.loads(paths.prefs_path().read_text(encoding="utf-8")).get("sources", {})
        except Exception:
            pass
        for name in sources.KEY_ENV:
            cfg = prefs_src.get(name) or {}
            st = sources.key_status(name, cfg)
            detail = st
            if cfg.get("enabled"):
                detail += " - " + apibudget.summary(name, cfg)
            _check(r, WARN if st == "enabled but no key" else OK, f"API {name}", detail)
    except Exception as e:
        _check(r, WARN, "job-board APIs", f"check failed: {e}")
    try:   # job-alert emails over IMAP (the app password comes from the environment; never printed)
        from . import imap_alerts
        prefs_imap = {}
        try:
            prefs_imap = json.loads(paths.prefs_path().read_text(encoding="utf-8"))
        except Exception:
            pass
        cfg_imap = imap_alerts.config(prefs_imap)
        probe = bool(network and cfg_imap.get("enabled") and imap_alerts.password_from_env())
        st = imap_alerts.status(prefs_imap, check_login=probe)
        _check(r, WARN if st in ("enabled but no password", "login failed") else OK, "IMAP alerts", st)
    except Exception as e:
        _check(r, WARN, "IMAP alerts", f"check failed: {e}")
    try:   # community-portals job boards (only shown once some are installed)
        from . import portals
        for lvl, what, detail in portals.doctor_rows():
            _check(r, OK if lvl == "ok" else WARN, what, detail)
    except Exception as e:
        _check(r, WARN, "job-board portals", f"check failed: {e}")
    try:
        from . import advert_read
        cov = advert_read.coverage()
        _check(r, WARN if cov["needs_browser"] > 25 or cov["unread"] > 100 else OK, "advert reads",
               advert_read.coverage_line(cov))
    except Exception as e:
        _check(r, WARN, "advert reads", f"check failed: {e}")
    return r


def doctor(network=True) -> int:
    r = _run_checks(network)
    from . import compat
    message = compat.compatibility_message()
    if message:
        _check(r, OK, "compatibility", message)
    width = max(len(w) for _, w, _ in r)
    for level, what, detail in r:
        print(f"  [{level:^4}] {what:<{width}}  {detail}")
    bad = sum(1 for lv, _, _ in r if lv == BAD)
    warn = sum(1 for lv, _, _ in r if lv == WARN)
    print(f"\n{bad} problem(s) to fix." if bad else
          ("\nAll good." if not warn else f"\nWorking, with {warn} warning(s) above."))
    return 1 if bad else 0


# ------------------------------------------------------------------ schedule
def _cmd():
    """Prefer the installed CLI next to the Python running this command."""
    exe = Path(sys.executable).with_name("legwork.exe" if sys.platform == "win32" else "legwork")
    if exe.is_file():
        return [str(exe), "run", "--log"]
    return [sys.executable, "-m", "legwork", "run", "--log"]


def schedule(time="07:30", install=False, remove=False) -> int:
    hh, mm = time.split(":")
    cmd = _cmd()
    env_home = os.environ.get("LEGWORK_HOME")
    if sys.platform == "win32":
        from . import compat
        from .automation import TASK_NAME
        tr = subprocess.list2cmdline(cmd)
        if env_home:
            tr = f'cmd /c "set LEGWORK_HOME={env_home}&& {tr}"'
        if remove:
            args = ["schtasks", "/delete", "/tn", TASK_NAME, "/f"]
        else:
            args = ["schtasks", "/create", "/tn", TASK_NAME, "/tr", tr, "/sc", "daily", "/st", time, "/f"]
        print("Windows Task Scheduler:\n  " + subprocess.list2cmdline(args))
        if install:
            old_args = ["schtasks", "/delete", "/tn", compat.LEGACY_TASK_NAME, "/f"]
            old = subprocess.run(old_args, capture_output=True, text=True)
            if old.returncode == 0:
                print("Removed previous Legwork scheduled task name.")
        if install or remove:
            p = subprocess.run(args, capture_output=True, text=True)
            print((p.stdout or p.stderr).strip())
            if p.returncode == 0 and install:
                print("Tip: on the Automations page you can tick 'wake to run' so a sleeping PC still runs it.")
            return p.returncode
    elif sys.platform == "darwin":
        plist = Path.home() / "Library" / "LaunchAgents" / "com.legwork.daily.plist"
        env = (f"<key>EnvironmentVariables</key><dict><key>LEGWORK_HOME</key><string>{env_home}</string></dict>"
               if env_home else "")
        body = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.legwork.daily</string>
  <key>ProgramArguments</key><array>{''.join(f'<string>{c}</string>' for c in cmd)}</array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{int(hh)}</integer><key>Minute</key><integer>{int(mm)}</integer></dict>
  {env}
</dict></plist>
"""
        print(f"launchd agent -> {plist}\n{body}")
        if remove:
            subprocess.run(["launchctl", "unload", str(plist)])
            plist.unlink(missing_ok=True)
            print("removed")
        elif install:
            plist.parent.mkdir(parents=True, exist_ok=True)
            plist.write_text(body)
            subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
            p = subprocess.run(["launchctl", "load", str(plist)], capture_output=True, text=True)
            print("installed" if p.returncode == 0 else p.stderr)
            return p.returncode
    else:
        prefix = f"LEGWORK_HOME={shlex.quote(env_home)} " if env_home else ""
        line = f"{int(mm)} {int(hh)} * * * {prefix}{' '.join(shlex.quote(c) for c in cmd)}  # legwork-daily"
        print(f"cron line:\n  {line}")
        if install or remove:
            cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
            kept = [ln for ln in cur.splitlines() if "# legwork-daily" not in ln]
            new = "\n".join(kept + ([] if remove else [line])) + "\n"
            p = subprocess.run(["crontab", "-"], input=new, text=True, capture_output=True)
            print("done" if p.returncode == 0 else p.stderr)
            return p.returncode
    if not (install or remove):
        print("\nNothing changed. Add --install to set this up (or --remove to take it away).")
    return 0
