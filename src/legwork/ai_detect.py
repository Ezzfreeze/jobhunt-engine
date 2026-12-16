"""Find the AI tools installed on this computer (read-only).

For each tool we report whether it is present, its version and path, whether it can run a prompt
headlessly (used to read your CV and run the optional interview), and whether it can host an MCP
server (used to let it drive Legwork). Nothing here writes anything.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import compat

def _ollama_url() -> str:
    """OLLAMA_HOST is often a *listen* address (0.0.0.0, or just a port); turn it into one we can call."""
    h = (os.environ.get("OLLAMA_HOST") or "127.0.0.1:11434").strip().rstrip("/")
    if "://" not in h:
        h = "http://" + h
    scheme, rest = h.split("://", 1)
    host, _, port = rest.partition(":")
    if host in ("", "0.0.0.0", "::", "[::]"):
        host = "127.0.0.1"
    return f"{scheme}://{host}:{port or '11434'}"


OLLAMA_URL = _ollama_url()


@dataclass
class Tool:
    key: str
    name: str
    found: bool = False
    path: str = ""
    version: str = ""
    headless: bool = False          # can run a one-off prompt for CV parsing / interview
    mcp: bool = False               # can host the Legwork MCP server
    mcp_method: str = ""            # cli | json | toml | manual
    config_path: str = ""
    connected: bool | None = None   # is `legwork` already registered? None = unknown
    models: list = field(default_factory=list)
    note: str = ""

    def as_dict(self):
        return asdict(self)


def user_home() -> Path:
    """The user's home folder (tests point HOME/USERPROFILE somewhere fake)."""
    return Path(os.environ.get("USERPROFILE") or os.environ.get("HOME") or Path.home())


def appdata() -> Path:
    return Path(os.environ.get("APPDATA") or user_home() / "AppData" / "Roaming")


def claude_desktop_config() -> Path:
    if sys.platform == "win32":
        return appdata() / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return user_home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return user_home() / ".config" / "Claude" / "claude_desktop_config.json"


def codex_config() -> Path:
    return Path(os.environ.get("CODEX_HOME") or user_home() / ".codex") / "config.toml"


def gemini_settings() -> Path:
    return user_home() / ".gemini" / "settings.json"


def cursor_config() -> Path:
    return user_home() / ".cursor" / "mcp.json"


def _which(name, path=None):
    return shutil.which(name, path=path) or ""


def _version(exe, timeout=8) -> str:
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=timeout,
                             stdin=subprocess.DEVNULL)
        line = (out.stdout or out.stderr or "").strip().splitlines()
        return line[0].strip()[:60] if line else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _json_has_server(cfg: Path, name="legwork"):
    if not cfg.exists():
        return False
    try:
        servers = json.loads(cfg.read_text(encoding="utf-8") or "{}").get("mcpServers") or {}
        return name in servers or (name == "legwork" and compat.LEGACY_MCP_SERVER in servers)
    except (ValueError, OSError):
        return None


def _toml_has_server(cfg: Path, name="legwork"):
    if not cfg.exists():
        return False
    try:
        text = cfg.read_text(encoding="utf-8")
        return f"[mcp_servers.{name}]" in text or (
            name == "legwork" and f"[mcp_servers.{compat.LEGACY_MCP_SERVER}]" in text
        )
    except OSError:
        return None


def ollama_models(timeout=2.0) -> list[str]:
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=timeout) as r:
            return [m["name"] for m in json.load(r).get("models", []) if "embed" not in m["name"]]
    except Exception:
        return []


def detect(path=None, check_versions=True, check_cli_connections=False) -> list[Tool]:
    """Return every tool we know about, found or not. `path` overrides PATH (tests)."""
    ver = _version if check_versions else (lambda exe: "")
    tools = []

    exe = _which("claude", path)
    t = Tool("claude", "Claude Code (CLI)", bool(exe), exe, ver(exe) if exe else "", headless=bool(exe), mcp=bool(exe),
             mcp_method="cli", note="registers with `claude mcp add --scope user`")
    if exe and check_cli_connections:
        t.connected = _cli_has(exe, ["mcp", "get", "legwork"])
    tools.append(t)

    exe = _which("codex", path)
    cfg = codex_config()
    tools.append(Tool("codex", "OpenAI Codex CLI", bool(exe), exe, ver(exe) if exe else "", headless=bool(exe),
                      mcp=bool(exe), mcp_method="toml", config_path=str(cfg),
                      connected=_toml_has_server(cfg) if exe else None))

    exe = _which("gemini", path)
    cfg = gemini_settings()
    tools.append(Tool("gemini", "Gemini CLI", bool(exe), exe, ver(exe) if exe else "", headless=bool(exe),
                      mcp=bool(exe), mcp_method="json", config_path=str(cfg),
                      connected=_json_has_server(cfg) if exe else None))

    exe = _which("agy", path) or _which("antigravity", path)
    t = Tool("antigravity", "Google Antigravity (agy CLI)", bool(exe), exe, ver(exe) if exe else "",
             headless=bool(exe), mcp=bool(exe), mcp_method="cli", note="registers with `agy mcp add`")
    if exe and check_cli_connections:
        t.connected = _cli_has(exe, ["mcp", "list"], needle="legwork")
    tools.append(t)

    cfg = claude_desktop_config()
    found = cfg.parent.exists()
    tools.append(Tool("claude-desktop", "Claude Desktop", found, str(cfg.parent) if found else "", "",
                      headless=False, mcp=found, mcp_method="json", config_path=str(cfg),
                      connected=_json_has_server(cfg) if found else None, note="restart the app after connecting"))

    cfg = cursor_config()
    exe = _which("cursor", path)
    found = bool(exe) or cfg.parent.exists()
    tools.append(Tool("cursor", "Cursor", found, exe or (str(cfg.parent) if found else ""), "",
                      headless=False, mcp=found, mcp_method="json", config_path=str(cfg),
                      connected=_json_has_server(cfg) if found else None))

    exe = _which("ollama", path)
    models = ollama_models() if exe else []
    tools.append(Tool("ollama", "Ollama (local models)", bool(exe), exe, ver(exe) if exe else "",
                      headless=bool(models), mcp=False, models=models,
                      note=("runs on this computer - your CV never leaves it" if models else
                            "installed but not running or no models pulled") if exe else ""))
    return tools


def _cli_has(exe, args, needle=None, timeout=20):
    try:
        out = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if needle:
        return needle in (out.stdout or "")
    return out.returncode == 0


def table(tools: list[Tool], only_found=False) -> str:
    rows = []
    for t in tools:
        if only_found and not t.found:
            continue
        mark = "found " if t.found else "  -   "
        caps = []
        if t.headless:
            caps.append("can read CV")
        if t.mcp:
            caps.append("MCP" + (" (connected)" if t.connected else ""))
        if t.models:
            caps.append(f"{len(t.models)} model(s)")
        rows.append(f"  [{mark}] {t.name:<30} {t.version[:22]:<22} {', '.join(caps)}")
    return "\n".join(rows)


def headless_tools(tools):
    return [t for t in tools if t.found and t.headless]


def mcp_tools(tools):
    return [t for t in tools if t.found and t.mcp]
