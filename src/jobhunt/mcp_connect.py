"""Register `jobhunt mcp` with the AI tools a person ticks during `jobhunt setup`.

Rules: show exactly what will change, ask before changing anything, back up any file we edit
(``<file>.bak-<timestamp>``), merge rather than overwrite (other MCP servers are kept), and do
nothing if Legwork is already registered the same way. ``dry_run`` only prints.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

SERVER = "jobhunt"


def server_command() -> tuple[str, list[str]]:
    """Absolute command that starts the MCP server, so GUI apps without your PATH can still run it."""
    exe = shutil.which("jobhunt") or shutil.which("legwork")
    if not exe:  # running from a venv that isn't activated: use the launcher we were started from
        me = Path(sys.argv[0]) if sys.argv and sys.argv[0] else None
        for cand in ([me, me.with_suffix(".exe")] if me else []):
            if cand and cand.stem.lower() in ("jobhunt", "legwork") and cand.is_file():
                exe = str(cand)
                break
    if exe:
        return str(Path(exe).resolve()), ["mcp"]
    return sys.executable, ["-m", "jobhunt", "mcp"]


@dataclass
class Plan:
    tool: str
    action: str            # "edit-json" | "edit-toml" | "run" | "none" | "manual"
    target: str            # file path or command line
    preview: str           # what will change, human readable
    already: bool = False  # already registered identically -> nothing to do


def _stamp():
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    b = path.with_name(f"{path.name}.bak-{_stamp()}")
    shutil.copy2(path, b)
    return b


# ------------------------------------------------------------------ JSON (Claude Desktop, Cursor, Gemini)
def json_merge(cfg: dict, command: str, args: list[str]) -> tuple[dict, bool]:
    """Return (new config, changed?). Never removes or alters other servers or keys."""
    new = json.loads(json.dumps(cfg or {}))
    servers = new.setdefault("mcpServers", {})
    want = {"command": command, "args": list(args)}
    cur = servers.get(SERVER)
    if isinstance(cur, dict) and cur.get("command") == command and list(cur.get("args") or []) == list(args):
        return new, False
    merged = dict(cur) if isinstance(cur, dict) else {}
    merged.update(want)
    servers[SERVER] = merged
    return new, True


def plan_json(tool: str, path: Path, command: str, args: list[str]) -> Plan:
    try:
        cfg = json.loads(path.read_text(encoding="utf-8") or "{}") if path.exists() else {}
    except ValueError:
        return Plan(tool, "manual", str(path), f"{path} is not valid JSON - add this under \"mcpServers\" yourself:\n"
                    + json.dumps({SERVER: {"command": command, "args": args}}, indent=2))
    _, changed = json_merge(cfg, command, args)
    snippet = json.dumps({"mcpServers": {SERVER: {"command": command, "args": args}}}, indent=2)
    others = [k for k in (cfg.get("mcpServers") or {}) if k != SERVER]
    preview = (f"{'update' if path.exists() else 'create'} {path}\n  add/replace mcpServers.{SERVER}:\n"
               + "\n".join("    " + ln for ln in snippet.splitlines())
               + (f"\n  keeps your other servers: {', '.join(others)}" if others else ""))
    return Plan(tool, "edit-json", str(path), preview, already=not changed)


def apply_json(path: Path, command: str, args: list[str]) -> str:
    cfg = json.loads(path.read_text(encoding="utf-8") or "{}") if path.exists() else {}
    new, changed = json_merge(cfg, command, args)
    if not changed:
        return "already connected - nothing changed"
    b = backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return f"written{f' (backup: {b.name})' if b else ''}"


# ------------------------------------------------------------------ TOML (Codex)
def _toml_str(s: str) -> str:
    return json.dumps(s)  # a JSON string is a valid TOML basic string


def toml_block(command: str, args: list[str]) -> str:
    return (f"[mcp_servers.{SERVER}]\ncommand = {_toml_str(command)}\n"
            f"args = [{', '.join(_toml_str(a) for a in args)}]\n")


_SECTION = re.compile(rf"^\[mcp_servers\.{SERVER}\]\s*$.*?(?=^\[|\Z)", re.M | re.S)


def toml_merge(text: str, command: str, args: list[str]) -> tuple[str, bool]:
    block = toml_block(command, args)
    m = _SECTION.search(text or "")
    if m:
        if m.group(0).strip() == block.strip():
            return text, False
        return text[:m.start()] + block + ("\n" if text[m.end():].strip() else "") + text[m.end():].lstrip("\n"), True
    sep = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
    return (text or "") + sep + block, True


def plan_toml(tool: str, path: Path, command: str, args: list[str]) -> Plan:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    _, changed = toml_merge(text, command, args)
    return Plan(tool, "edit-toml", str(path),
                f"{'update' if path.exists() else 'create'} {path}\n  add/replace:\n"
                + "\n".join("    " + ln for ln in toml_block(command, args).splitlines()), already=not changed)


def apply_toml(path: Path, command: str, args: list[str]) -> str:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new, changed = toml_merge(text, command, args)
    if not changed:
        return "already connected - nothing changed"
    b = backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    return f"written{f' (backup: {b.name})' if b else ''}"


# ------------------------------------------------------------------ CLI-managed (Claude Code, Antigravity)
def cli_command(tool_key: str, exe: str, command: str, args: list[str]) -> list[str]:
    if tool_key == "claude":
        return [exe, "mcp", "add", "--scope", "user", SERVER, "--", command, *args]
    if tool_key == "antigravity":
        return [exe, "mcp", "add", SERVER, "--", command, *args]
    raise ValueError(tool_key)


def _quote(cmd):
    return " ".join(f'"{c}"' if " " in c else c for c in cmd)


# ------------------------------------------------------------------ public API
def plan(tool, command=None, args=None) -> Plan:
    """`tool` is an ai_detect.Tool."""
    if command is None:
        command, args = server_command()
    if tool.mcp_method == "json":
        return plan_json(tool.key, Path(tool.config_path), command, args)
    if tool.mcp_method == "toml":
        return plan_toml(tool.key, Path(tool.config_path), command, args)
    if tool.mcp_method == "cli":
        cmd = cli_command(tool.key, tool.path, command, args)
        return Plan(tool.key, "run", _quote(cmd), f"run: {_quote(cmd)}", already=bool(tool.connected))
    return Plan(tool.key, "manual", "", f"Add an MCP server named {SERVER!r} running: {_quote([command, *args])}")


def apply(tool, p: Plan, command=None, args=None, runner=subprocess.run) -> str:
    if command is None:
        command, args = server_command()
    if p.already:
        return "already connected - nothing changed"
    if p.action == "edit-json":
        return apply_json(Path(p.target), command, args)
    if p.action == "edit-toml":
        return apply_toml(Path(p.target), command, args)
    if p.action == "run":
        cmd = cli_command(tool.key, tool.path, command, args)
        r = runner(cmd, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        if r.returncode != 0 and "already exists" in out.lower():
            return "already connected - nothing changed"
        return "done" if r.returncode == 0 else f"failed ({r.returncode}): {out[:300]}"
    return "manual step - see above"


def connect(tools, *, dry_run=False, ask=None, out=print) -> dict:
    """Plan, show, confirm and apply for each tool. `ask(question)->bool`; None = yes to all."""
    command, args = server_command()
    results = {}
    for t in tools:
        p = plan(t, command, args)
        out(f"\n{t.name}:")
        if p.already:
            out("  already connected - nothing to do")
            results[t.key] = "already"
            continue
        out("  " + p.preview.replace("\n", "\n  "))
        if dry_run:
            results[t.key] = "dry-run"
            continue
        if p.action == "manual":
            results[t.key] = "manual"
            continue
        if ask is not None and not ask(f"  Make this change for {t.name}?"):
            out("  skipped")
            results[t.key] = "skipped"
            continue
        res = apply(t, p, command, args)
        out(f"  {res}")
        results[t.key] = res
    return results
