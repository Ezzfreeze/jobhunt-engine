"""Open an interactive AI session in the Legwork home, and the one-time workspace-trust step.

Claude Code asks you to *trust* a folder before it will work there unattended. Legwork's
hand-offs (``jobhunt.dispatch``) run Claude in your Legwork home, so that folder must be trusted
once. Legwork never accepts that prompt for you and never passes a flag that skips it: it opens a
normal, visible terminal running ``claude`` in the right folder, and you answer the prompt yourself.

The same launcher lets you start a session with your AI any time (dashboard button, ``jobhunt
open-ai``), e.g. to watch or steer the work.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import paths

NOT_TRUSTED_RE = r"not trusted|trust prompt|trust this folder|do you trust"
CLI_NAMES = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini", "antigravity": "Antigravity"}


def _norm(p) -> str:
    return str(p).replace("\\", "/").lower().rstrip("/")


def claude_config() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_PATH") or (Path.home() / ".claude.json"))


def trust_state(key: str = "claude", home=None, probe: bool = False) -> bool | None:
    """True = trusted, False = needs the one-time step, None = unknown / not applicable.
    Reads Claude Code's own record of accepted folders; with probe=True and no record, runs a
    tiny `claude -p` in the folder and looks for the not-trusted message."""
    if key != "claude":
        return None
    home = _norm(home or paths.home())
    try:
        projects = paths.read_json_cached(claude_config()).get("projects", {})
        for k, v in projects.items():
            if _norm(k) == home:
                return bool(v.get("hasTrustDialogAccepted"))
        if not probe:
            return False   # never opened there, so never trusted
    except (OSError, ValueError):
        if not probe:
            return None
    return _probe(home)


def _probe(home) -> bool | None:
    from . import dispatch
    import re
    exe = dispatch.worker_exe("claude")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, "-p", "Reply with the word ok."], cwd=str(paths.home()), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=45,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = f"{p.stdout}\n{p.stderr}"
    if re.search(NOT_TRUSTED_RE, out, re.I):
        return False
    return True if p.returncode == 0 else None


def intro_lines(key: str, needs_trust: bool) -> list[str]:
    """Short note printed in the terminal above the AI, so the person knows what to do and when to close it.
    Plain words only - no characters cmd.exe treats specially (& | < > ^ % parentheses)."""
    name = CLI_NAMES.get(key, key)
    if needs_trust:
        return ["Legwork - one-time step",
                f"1. {name} will ask if you trust this folder. Choose YES.",
                "2. Then CLOSE this window - type /exit and press Enter, or click the X.",
                "The Legwork dashboard will turn green when it sees the change."]
    return [f"Legwork - {name} session in your Legwork folder.",
            "Ask it anything about your job search. Type /exit and press Enter to close this window."]


def launch_command(key: str, exe: str, home, platform: str | None = None, which=shutil.which,
                   needs_trust: bool = False, model: str | None = None, chrome: bool = False) -> dict | None:
    """How to open a NEW, visible terminal running the AI's CLI in `home`. None = no terminal found
    (print the command instead). Never includes a flag that skips trust or permissions.
    The window shows a short note first and closes itself when the AI exits."""
    platform = platform or sys.platform
    home = str(home)
    title = f"Legwork-{CLI_NAMES.get(key, key)}"   # no spaces: cmd would keep the quotes in the title
    lines = intro_lines(key, needs_trust)
    extra = []
    if key == "claude" and model:
        extra += ["--model", model]
    if key == "claude" and chrome:
        extra += ["--chrome"]
    if platform.startswith("win"):
        argv = ["cmd.exe", "/c", "title", title]
        for ln in lines:
            argv += ["&&", "echo", ln]
        argv += ["&&", "echo.", "&&", exe, *extra]
        return {"argv": argv, "cwd": home, "new_console": True}
    cmd_sh = " ".join(shlex.quote(x) for x in [exe, *extra])
    echo = "; ".join(f"echo {shlex.quote(ln)}" for ln in lines)
    if platform == "darwin":
        script = f"cd {shlex.quote(home)} && {echo}; echo; {cmd_sh}; exit"
        return {"argv": ["osascript", "-e", f'tell application "Terminal" to do script "{script}"',
                         "-e", 'tell application "Terminal" to activate'], "cwd": home, "new_console": False}
    sh = ["sh", "-c", f"{echo}; echo; {cmd_sh}"]
    for term, args in (("x-terminal-emulator", ["-e"] + sh), ("gnome-terminal", ["--working-directory", home, "--"] + sh),
                       ("konsole", ["--workdir", home, "-e"] + sh), ("xterm", ["-e"] + sh)):
        if which(term):
            return {"argv": [term] + args, "cwd": home, "new_console": False}
    return None


def manual_command(exe: str, home) -> str:
    return f'cd "{home}" && "{exe}"' if sys.platform.startswith("win") else f"cd {shlex.quote(str(home))} && {shlex.quote(exe)}"


def open_session(key: str | None = None, dry_run: bool = False, popen=None) -> dict:
    """Open a visible terminal with the AI's CLI in the JobHunt home. The person drives it."""
    from . import dispatch
    key = key or dispatch.worker_key() or "claude"
    gw = dispatch.gateway_spec() if key == "claude" else None
    exe = dispatch.worker_exe(key)
    if not exe:
        return {"ok": False, "error": f"{CLI_NAMES.get(key, key)} isn't installed (or not on PATH)"}
    home = paths.home()
    needs_trust = key == "claude" and trust_state("claude") is not True
    spec = launch_command(key, exe, home, needs_trust=needs_trust,
                          model=(gw["model"] if gw else None), chrome=bool(gw))
    manual = manual_command(exe, home)
    if dry_run or spec is None:
        return {"ok": spec is not None or dry_run, "launched": False, "key": key, "spec": spec, "manual": manual,
                "message": "Run this in a terminal: " + manual if spec is None else "dry run - nothing opened"}
    kw = {"cwd": spec["cwd"]}
    if gw:
        try:
            kw["env"] = dispatch.child_env(gw)
        except RuntimeError as e:
            return {"ok": False, "error": str(e)}
    if spec["new_console"]:
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    try:
        (popen or subprocess.Popen)(spec["argv"], **kw)
    except OSError as e:
        return {"ok": False, "error": f"couldn't open a terminal ({e}). Run this yourself: {manual}", "manual": manual}
    shown = f"{CLI_NAMES.get(key, key)} ({gw['model']})" if gw else CLI_NAMES.get(key, key)
    msg = (f"Opened {shown} in {home}. "
           + ("If it asks whether to trust this folder, choose Yes - it's a one-time step." if key == "claude" else ""))
    return {"ok": True, "launched": True, "key": key, "manual": manual, "message": msg.strip(),
            "needs_trust": needs_trust}


def needs_trust_step(c=None) -> dict | None:
    """For the dashboard banner: why the one-time step is needed, or None."""
    from . import dispatch, automation
    key = dispatch.worker_key()
    if key != "claude":
        return None
    state = trust_state("claude")
    if state is True:
        return None   # trusted (even after an earlier failure, the dispatcher clears its backoff on next poll)
    own = c is None
    conn = automation.ensure_tables(c) if c is not None else automation.conn()
    try:
        last = conn.execute(
            "SELECT status, note FROM runs WHERE automation IN ('apply_prep','gmail','reed','indeed','linkedin','alerts') "
            "AND trigger LIKE 'dashboard%' ORDER BY started_at DESC, run_id DESC LIMIT 1").fetchone()
    finally:
        if own:
            conn.close()
    import re
    last_trust_fail = bool(last and last["status"] == "failed" and re.search(r"trust", last["note"] or "", re.I))
    if state is None and not last_trust_fail:
        return None
    return {"key": key, "reason": "last hand-off was refused (folder not trusted)" if last_trust_fail
            else "Claude hasn't been allowed to work in your Legwork folder yet"}
