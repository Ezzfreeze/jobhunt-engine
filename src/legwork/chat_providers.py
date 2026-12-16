"""Chat adapters for the AI the person already has.

=============  =========  ==============================================================
Provider       Tools      Isolation (all must hold, or chat is off for that provider)
=============  =========  ==============================================================
Claude Code    MCP        ``--strict-mcp-config --mcp-config data/chat/mcp-chat.json``,
                          ``--tools ""`` (no built-ins), exact ``--allowedTools``, a
                          ``--disallowedTools`` list, ``--no-chrome``; the ``system/init``
                          event may only list ``mcp__legwork_chat__*`` tools
Ollama         native     loopback only; tool loop in process (max 6 calls per turn)
Codex CLI      context    ``exec --json --sandbox read-only -c mcp_servers={}`` (probe). Its shell
                          tool can still READ any file the person can: off until they opt in
Gemini CLI     context    ``--approval-mode plan --allowed-mcp-server-names __legwork_none__``.
                          read_file / web_fetch stay on in plan mode: off until they opt in
Antigravity    context    MCP isolation can't be confirmed: off until the person opts in
Fake           scripted   tests and screenshots (``LEGWORK_FAKE_CHAT``)
=============  =========  ==============================================================

Each turn runs in a fresh empty temp folder with the prompt on stdin (argv for agy) and, for the
context CLIs, without the ``LEGWORK_*`` variables (so the data folder isn't handed to them). Never
``--chrome``, ``--bg``, ``--permission-mode auto`` or any skip-permissions flag.
"""
from __future__ import annotations

import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from . import ai_detect, chat_tools, compat, paths

CAPS: dict = {}          # (key, exe) -> {flag: bool}
CLAUDE_SERVER = "legwork_chat"
CLAUDE_PREFIX = f"mcp__{CLAUDE_SERVER}__"
CLAUDE_OK_EXTRA = ("ListMcpResourcesTool", "ReadMcpResourceTool")   # resource readers scoped to our one server
DISALLOWED = ("Bash", "PowerShell", "Read", "Glob", "Grep", "LS", "Edit", "Write", "MultiEdit", "NotebookEdit",
              "NotebookRead", "WebFetch", "WebSearch", "Task", "Agent", "TodoWrite", "Skill", "SlashCommand",
              "ExitPlanMode", "EnterPlanMode", "BashOutput", "KillShell", "KillBash", "Monitor")
NEVER_FLAGS = ("--chrome", "--bg", "auto", "--dangerously-skip-permissions", "bypassPermissions", "yolo")
TIMEOUTS = {"claude": (90, 90, 240), "ollama": (30, 60, 120), "default": (90, 90, 180), "fake": (90, 90, 180)}
ACTION_RE = re.compile(r"```legwork-action\s*\n(.*?)```", re.S)
PROPOSE_KINDS = ("settings", "apply_handoff", "automation", "bug_report")
NAMES = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini", "antigravity": "Antigravity", "ollama": "Ollama",
         "fake": "Test AI"}
VENDOR = {"claude": "Anthropic", "codex": "OpenAI", "gemini": "Google", "antigravity": "Google"}


class ChatError(RuntimeError):
    def __init__(self, code, text, hint="", stderr_tail="", exit_code=None):
        super().__init__(text)
        self.code, self.text, self.hint, self.stderr_tail, self.exit_code = code, text, hint, stderr_tail, exit_code


# ------------------------------------------------------------------ capability probe
def probe(key: str, exe, help_text: str | None = None) -> dict:
    """Parse ``--help`` once per exe; cache the flags we rely on."""
    ck = (key, str(exe))
    if help_text is None and ck in CAPS:
        return CAPS[ck]
    if help_text is None:
        argv = (list(exe) if isinstance(exe, (list, tuple)) else [exe]) + (["exec", "--help"] if key == "codex" else ["--help"])
        try:
            r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                               stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            help_text = (r.stdout or "") + (r.stderr or "")
        except (OSError, subprocess.SubprocessError):
            help_text = ""
    h = help_text
    flags = ("--strict-mcp-config", "--mcp-config", "--allowedTools", "--disallowedTools", "--tools", "--no-chrome",
             "--chrome", "--no-session-persistence", "--include-partial-messages", "--max-turns", "--verbose",
             "--output-format", "--approval-mode", "--allowed-mcp-server-names", "--sandbox", "--json",
             "--skip-git-repo-check", "--mode", "--print", "--extensions")
    caps = {f: (f in h) for f in flags}
    caps["-c"] = bool(re.search(r"(^|\s)-c,?\s|--config", h)) and key == "codex"
    caps["stream-json"] = "stream-json" in h
    caps["plan"] = '"plan"' in h or "plan" in h
    CAPS[ck] = caps
    return caps


def isolation_ok(key: str, caps: dict) -> tuple[bool, str]:
    if key == "claude":
        need = ("--strict-mcp-config", "--mcp-config", "--allowedTools", "--disallowedTools", "--output-format")
    elif key == "codex":
        need = ("-c", "--sandbox", "--json", "--skip-git-repo-check")
    elif key == "gemini":
        need = ("--approval-mode", "--allowed-mcp-server-names", "plan")
    elif key == "antigravity":
        need = ("--mode", "--output-format")
    else:
        return True, ""
    missing = [f for f in need if not caps.get(f)]
    if missing:
        return False, f"{NAMES.get(key, key)} can't be isolated on this version (missing {', '.join(missing)})"
    return True, ""


# ------------------------------------------------------------------ process plumbing
def _popen_kw():
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def kill_tree(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=15)
        else:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run_cli(argv, stdin_text, on_line, cancel, timeouts, holder=None, env=None):
    """Run a CLI in an empty temp folder, feeding stdout lines to on_line. Enforces first-output,
    idle and hard timeouts and cancel; kills the whole process tree. Returns stderr tail."""
    first, idle, hard = timeouts
    with tempfile.TemporaryDirectory(prefix="legwork-chat-", dir=paths.tmp_dir(), ignore_cleanup_errors=True) as cwd:
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    cwd=cwd, env=env, **_popen_kw())
        except OSError as e:
            raise ChatError("provider_exit", f"could not start: {e}", "Is it installed and on PATH?")
        if holder is not None:
            holder["proc"] = proc
        q: queue.Queue = queue.Queue()
        err: list[str] = []

        def rd():
            for raw in iter(proc.stdout.readline, b""):
                q.put(raw.decode("utf-8", "replace"))
            q.put(None)

        def rde():
            for raw in iter(proc.stderr.readline, b""):
                err.append(raw.decode("utf-8", "replace").rstrip())
                del err[:-20]
        def wr():   # on its own thread: a child that doesn't read stdin must not block the timeout loop
            try:
                if stdin_text:
                    proc.stdin.write(stdin_text.encode("utf-8"))
                proc.stdin.close()
            except (OSError, ValueError):
                pass
        start = last = time.time()
        threading.Thread(target=rd, daemon=True).start()
        threading.Thread(target=rde, daemon=True).start()
        threading.Thread(target=wr, daemon=True).start()
        got = False
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise ChatError("cancelled", "Stopped.")
                now = time.time()
                if now - start > hard:
                    raise ChatError("timeout", f"No answer within {hard}s.", "Try a shorter question.")
                if not got and now - start > first:
                    raise ChatError("timeout", f"No output within {first}s.", "Is your AI signed in? Try `Check my setup`.")
                if got and now - last > idle:
                    raise ChatError("idle_timeout", f"Stalled for {idle}s.", "Try again.")
                try:
                    line = q.get(timeout=0.25)
                except queue.Empty:
                    continue
                if line is None:
                    break
                got, last = True, time.time()
                on_line(line.rstrip("\r\n"))
            rc = proc.wait(timeout=10)
            if cancel is not None and cancel.is_set():
                raise ChatError("cancelled", "Stopped.")
        except ChatError:
            kill_tree(proc)
            raise
        finally:
            if proc.poll() is None:
                kill_tree(proc)
        tail = "\n".join(err[-20:])
        if rc != 0:
            low = tail.lower()
            code = "not_signed_in" if re.search(r"not (signed|logged) in|login|authenticat|api key", low) else "provider_exit"
            raise ChatError(code, f"exited with code {rc}", "Run it once in a terminal to sign in." if code ==
                            "not_signed_in" else "See the error log for details.", tail, rc)
        return tail


# ------------------------------------------------------------------ action blocks
def parse_actions(text: str) -> tuple[str, list, list]:
    """-> (visible text, [action dicts], [errors]). Blocks quoted inside <untrusted> are ignored."""
    spans = [(m.start(), m.end()) for m in re.finditer(r"<untrusted\b.*?</untrusted>", text or "", re.S)]
    actions, errors = [], []

    def repl(m):
        if any(a <= m.start() < b for a, b in spans):
            return ""
        try:
            d = json.loads(m.group(1))
        except ValueError as e:
            errors.append(f"not valid JSON: {e}")
            return ""
        if not isinstance(d, dict) or d.get("propose") not in PROPOSE_KINDS:
            errors.append(f"'propose' must be one of {', '.join(PROPOSE_KINDS)}")
            return ""
        actions.append(d)
        return ""
    visible = ACTION_RE.sub(repl, text or "").strip()
    return visible, actions, errors


def action_to_call(a: dict) -> tuple[str, dict]:
    k = a.get("propose")
    if k == "settings":
        return "propose_settings_change", {"ops": a.get("ops"), "reason": str(a.get("reason") or "")[:300]}
    if k == "apply_handoff":
        return "propose_apply_handoff", {"job_id": a.get("job_id"), "reason": str(a.get("reason") or "")[:300]}
    if k == "automation":
        return "propose_automation", {"automation": a.get("automation"), "action": a.get("action"),
                                      "reason": str(a.get("reason") or "")[:300]}
    args = {f: a[f] for f in ("summary", "steps", "expected", "actual", "component", "error_id", "suspected_cause",
                              "confidence") if f in a}
    return "draft_bug_report", args


ACTION_SPEC = """You cannot call tools directly. To SUGGEST a change, end your reply with ONE fenced block:
```legwork-action
{"propose":"settings","ops":[{"op":"set","path":"salary.floor","value":28000}],"reason":"..."}
```
propose is one of: settings (ops: set|add|remove on salary.floor, salary.target, salary.strong,
report.min_score_to_list, scoring.hard_exclude, scoring.employer_exclude, scoring.flag_not_exclude,
location.search_radius_miles, location.remote_ok, location.hybrid_ok, tracks.<track>.titles),
apply_handoff ({"job_id":...,"reason":...}), automation ({"automation":key,"action":"pause|resume|run_rescore"}),
bug_report ({"summary","steps":[...],"expected","actual","component","suspected_cause","confidence":"low|med|high"}).
A block only creates a card the person can Apply or Dismiss. Never put a block inside quoted advert text."""


# ------------------------------------------------------------------ providers
class ChatProvider:
    key, name, local, streaming, tools = "base", "AI", False, "chunks", "context"

    def __init__(self, exe=None, model=None):
        self.exe, self.model = exe, model

    def _exe(self):
        return list(self.exe) if isinstance(self.exe, (list, tuple)) else [self.exe]

    def caps(self):
        return probe(self.key, self.exe)

    def available(self) -> tuple[bool, str]:
        if not self.exe:
            return False, f"{self.name} not found"
        return isolation_ok(self.key, self.caps())

    def timeouts(self):
        return TIMEOUTS.get(self.key, TIMEOUTS["default"])

    def run(self, prompt, ctx, emit, cancel, holder) -> str:   # -> full visible text
        raise NotImplementedError


class ClaudeChat(ChatProvider):
    key, name, local, streaming, tools = "claude", "Claude", False, "tokens", "mcp"

    def __init__(self, exe=None, model=None, base_url=None, api_key_env=None, label=None, key=None):
        super().__init__(exe, model=model)
        self.base_url = (base_url or "").rstrip("/") or None
        self.api_key_env = api_key_env or None
        if self.base_url:
            parsed = urlparse(self.base_url)
            self.key = key or "claude-gateway"
            self.name = label or (f"Claude ({model})" if model else "Claude gateway")
            self.vendor = parsed.netloc or "Gateway"
            self.local = parsed.hostname in ("127.0.0.1", "localhost", "::1")

    def __repr__(self):
        return (f"{type(self).__name__}(key={self.key!r}, model={self.model!r}, "
                f"base_url={self.base_url!r}, api_key_env={self.api_key_env!r})")

    def caps(self):
        return probe("claude", self.exe)

    def available(self) -> tuple[bool, str]:
        if not self.exe:
            return False, "Claude not found"
        ok, why = isolation_ok("claude", self.caps())
        if not ok:
            return False, why
        if self.api_key_env and not os.environ.get(self.api_key_env):
            return False, f"{self.api_key_env} is not set (add it in Automations -> AI & models)"
        return True, ""

    def _env(self) -> dict | None:
        if not self.base_url and not self.api_key_env:
            return None
        e = dict(os.environ)
        if self.api_key_env:
            key = os.environ.get(self.api_key_env)
            if not key:
                raise ChatError("not_signed_in", f"{self.api_key_env} is not set",
                                "Add the API key in Automations -> AI & models.")
            e["ANTHROPIC_API_KEY"] = key
        if self.base_url:
            e["ANTHROPIC_BASE_URL"] = self.base_url
        return e

    def mcp_config(self, ctx) -> str:
        cfg = {"mcpServers": {CLAUDE_SERVER: {"command": sys.executable, "args": ["-m", "legwork", "mcp", "--profile", "chat"],
                                              "env": {"LEGWORK_HOME": str(paths.home()), compat.LEGACY_HOME_ENV: str(paths.home()),
                                                      "LEGWORK_CHAT_CONV": ctx.conv_id or "", "LEGWORK_CHAT_TURN": ctx.turn_id or "",
                                                      "LEGWORK_CHAT_READONLY": "1" if ctx.read_only else ""}}}}
        p = paths.chat_dir() / "mcp-chat.json"
        p.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        return str(p)

    def argv(self, ctx, system) -> list[str]:
        c = self.caps()
        allowed = [CLAUDE_PREFIX + n for n in chat_tools.names()]
        a = self._exe() + ["-p", "--output-format", "stream-json", "--verbose"]
        if c.get("--include-partial-messages"):
            a.append("--include-partial-messages")
        a += ["--strict-mcp-config", "--mcp-config", self.mcp_config(ctx)]
        if c.get("--tools"):   # no built-ins at all; an empty argument survives npm's .cmd wrapper (%*) intact
            a += ["--tools", ""]
        if c.get("--no-chrome"):
            a.append("--no-chrome")
        if c.get("--no-session-persistence"):
            a.append("--no-session-persistence")
        if c.get("--max-turns"):
            a += ["--max-turns", "12"]
        if self.model:
            a += ["--model", self.model]
        a += ["--allowedTools", *allowed, "--disallowedTools", *DISALLOWED]
        return a

    def run(self, prompt, ctx, emit, cancel, holder, system=""):
        st = {"text": "", "partial": False, "tools": {}}
        run_env = self._env()

        def on_line(line):
            try:
                ev = json.loads(line)
            except ValueError:
                return
            t = ev.get("type")
            if t == "system" and ev.get("subtype") == "init":
                bad = [x for x in ev.get("tools") or [] if not str(x).startswith(CLAUDE_PREFIX) and x not in CLAUDE_OK_EXTRA]
                if bad:
                    raise ChatError("isolation_failed", f"Claude loaded tools Legwork didn't allow ({', '.join(bad[:4])}).",
                                    "Chat stopped for safety. Update Claude Code or switch AI.")
                emit({"e": "status", "phase": "thinking", "label": "Thinking…"})
            elif t == "stream_event":
                d = (ev.get("event") or {}).get("delta") or {}
                if d.get("type") == "text_delta" and d.get("text"):
                    st["partial"] = True
                    st["text"] += d["text"]
                    emit({"e": "delta", "text": d["text"]})
            elif t == "assistant":
                for blk in (ev.get("message") or {}).get("content") or []:
                    if blk.get("type") == "text" and not st["partial"]:
                        st["text"] += blk.get("text", "")
                        emit({"e": "delta", "text": blk.get("text", "")})
                    elif blk.get("type") == "tool_use":
                        nm = str(blk.get("name", "")).replace(CLAUDE_PREFIX, "")
                        st["tools"][blk.get("id")] = nm
                        emit({"e": "tool", "id": blk.get("id"), "name": nm, "status": "run",
                              "args_summary": _summ(blk.get("input"))})
                        emit({"e": "status", "phase": "tool", "label": _tool_label(nm)})
                if st["partial"] and st["text"] and not st["text"].endswith("\n"):
                    st["text"] += "\n\n"
                    emit({"e": "delta", "text": "\n\n"})
            elif t == "user":
                for blk in (ev.get("message") or {}).get("content") or []:
                    if blk.get("type") == "tool_result":
                        nm = st["tools"].get(blk.get("tool_use_id"), "?")
                        emit({"e": "tool", "id": blk.get("tool_use_id"), "name": nm,
                              "status": "denied" if blk.get("is_error") else "ok",
                              "why": _result_text(blk)[:160] if blk.get("is_error") else None})
                        emit({"e": "_tool_done", "name": nm})
            elif t == "result":
                if ev.get("is_error"):
                    raise ChatError("provider_exit", str(ev.get("result") or "Claude reported an error")[:300])
                st["usage"] = {"rounds": ev.get("num_turns"), "cost_usd": ev.get("total_cost_usd")}
                if not st["text"] and ev.get("result"):
                    st["text"] = ev["result"]
                    emit({"e": "delta", "text": ev["result"]})
        try:
            run_cli(self.argv(ctx, system), f"{system}\n\n{prompt}", on_line, cancel, self.timeouts(), holder,
                    env=run_env)
        except ChatError as e:
            secret = os.environ.get(self.api_key_env) if self.api_key_env else None
            if secret:
                e.text = e.text.replace(secret, "[redacted]")
                e.stderr_tail = e.stderr_tail.replace(secret, "[redacted]")
            raise
        ctx.usage = st.get("usage")
        return st["text"].strip()


OPTIN = {   # provider -> (viewer key, what the person agrees to). Until ticked, chat is off for it.
    "codex": ("codex_reads_files_ok", "I understand Codex can read files on this computer (my CV, notes, other "
              "folders) while it answers"),
    "gemini": ("gemini_reads_files_ok", "I understand Gemini can read files on this computer and fetch web pages "
               "while it answers"),
    "antigravity": ("agy_unisolated_ok", "I understand agy may load my own MCP servers and read files on this computer"),
}


def opted_in(key) -> bool:
    if key not in OPTIN:
        return True
    from . import chat_store
    return chat_store.viewer_get(chat_store.conn(), OPTIN[key][0]) == "1"


def _child_env():
    """The person's environment minus Legwork's own variables (no pointer to the data folder)."""
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith(("LEGWORK_", compat.LEGACY_PREFIX))}


class _ContextCLI(ChatProvider):
    tools = "context"
    OPTIN_WHY = ""

    def available(self):
        ok, why = super().available()
        if not ok:
            return ok, why
        if not opted_in(self.key):
            return False, self.OPTIN_WHY
        return True, ""

    def run(self, prompt, ctx, emit, cancel, holder, system=""):
        st = {"text": ""}

        def on_line(line):
            piece = self.parse(line)
            if piece:
                st["text"] += piece
                emit({"e": "delta", "text": piece, "_raw": True})
        run_cli(self.argv(), self.stdin(system, prompt), on_line, cancel, self.timeouts(), holder, env=_child_env())
        return st["text"].strip()

    def stdin(self, system, prompt):
        return f"{system}\n\n{prompt}"

    def parse(self, line):
        return line + "\n"


class CodexChat(_ContextCLI):
    key, name, streaming = "codex", "Codex", "chunks"
    OPTIN_WHY = ("Codex's read-only mode still lets it read any file on this computer - tick 'I understand' in "
                 "Switch AI to use it")

    def argv(self):
        a = self._exe() + ["exec", "--json", "--skip-git-repo-check", "--sandbox", "read-only",
                           "-c", 'approval_policy="never"', "-c", "mcp_servers={}"]
        return a + (["--model", self.model] if self.model else []) + ["-"]

    def parse(self, line):
        try:
            ev = json.loads(line)
        except ValueError:
            return ""
        item = ev.get("item") or {}
        if ev.get("type") == "item.completed" and item.get("type") in ("agent_message", "assistant_message"):
            return (item.get("text") or "") + "\n"
        msg = ev.get("msg") or {}
        if msg.get("type") == "agent_message":
            return (msg.get("message") or "") + "\n"
        if ev.get("type") in ("error", "turn.failed"):
            raise ChatError("provider_exit", str(ev.get("message") or ev.get("error") or "Codex error")[:300])
        return ""


class GeminiChat(_ContextCLI):
    key, name = "gemini", "Gemini"
    OPTIN_WHY = ("Gemini's plan mode still lets it read files and fetch web pages - tick 'I understand' in "
                 "Switch AI to use it")

    @property
    def streaming(self):
        return "tokens" if self.caps().get("stream-json") else "none"

    def argv(self):
        c = self.caps()
        a = self._exe() + ["-p", "Reply to the conversation above as the Legwork assistant.",
                           "--approval-mode", "plan" if c.get("plan") else "default"]
        if c.get("stream-json"):
            a += ["--output-format", "stream-json"]
        if c.get("--extensions"):
            a += ["--extensions", "none"]
        if self.model:
            a += ["-m", self.model]
        return a + ["--allowed-mcp-server-names", "__legwork_none__"]

    def parse(self, line):
        if not self.caps().get("stream-json"):
            return line + "\n"
        try:
            ev = json.loads(line)
        except ValueError:
            return ""
        if ev.get("type") == "message" and ev.get("role") == "assistant":
            return ev.get("content") or ""
        if ev.get("type") == "error":
            raise ChatError("provider_exit", str(ev.get("message") or "Gemini error")[:300])
        return ""


class AgyChat(_ContextCLI):
    key, name, streaming = "antigravity", "Antigravity", "none"
    ARGV_CAP = 20000

    OPTIN_WHY = "Antigravity may load your own MCP servers - tick 'I understand' in Switch AI to use it"

    def run(self, prompt, ctx, emit, cancel, holder, system=""):
        self._prompt = self.fit(system, prompt)
        emit({"e": "status", "phase": "thinking", "label": "Antigravity is answering…"})
        return super().run(prompt, ctx, emit, cancel, holder, system)

    @classmethod
    def fit(cls, system, prompt) -> str:
        """System rules always survive; only the oldest part of the prompt is dropped to fit argv."""
        room = cls.ARGV_CAP - len(system) - 2
        if len(prompt) > room:
            prompt = ("…" + prompt[-(room - 1):]) if room > 1 else ""
        return f"{system}\n\n{prompt}"[:cls.ARGV_CAP]

    def argv(self):
        a = self._exe() + ["-p", self._prompt, "--mode", "plan", "--output-format", "text"]
        return a + (["--model", self.model] if self.model else [])

    def stdin(self, system, prompt):
        return ""


class OllamaChat(ChatProvider):
    key, name, local, streaming = "ollama", "Ollama", True, "tokens"
    MAX_TOOL_CALLS = 6

    def __init__(self, model=None, url=None):
        super().__init__(exe="ollama", model=model)
        self.url = url or ai_detect.OLLAMA_URL
        self._tools = None

    def available(self):
        host = re.sub(r"^https?://", "", self.url).split(":")[0]
        if host not in ("127.0.0.1", "localhost", "::1", "[::1]"):
            return False, "Ollama must run on this computer (loopback) for chat"
        if not self.model:
            return False, "Ollama has no models - `ollama pull qwen2.5` first"
        return True, ""

    @property
    def tools(self):
        if self._tools is None:
            try:
                body = json.dumps({"model": self.model}).encode()
                req = urllib.request.Request(self.url + "/api/show", data=body, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=5) as r:
                    caps = json.load(r).get("capabilities") or []
                self._tools = "native" if "tools" in caps else "context"
            except Exception:
                self._tools = "context"
        return self._tools

    def _chat(self, messages, emit, cancel, use_tools):
        body = {"model": self.model, "messages": messages, "stream": True, "options": {"temperature": 0.2}}
        if use_tools:
            body["tools"] = chat_tools.schemas()
        req = urllib.request.Request(self.url + "/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        first, idle, hard = self.timeouts()
        text, calls, start = "", [], time.time()
        try:
            with urllib.request.urlopen(req, timeout=max(first, idle)) as r:
                for raw in r:
                    if cancel is not None and cancel.is_set():
                        raise ChatError("cancelled", "Stopped.")
                    if time.time() - start > hard:
                        raise ChatError("timeout", f"No answer within {hard}s.")
                    try:
                        ev = json.loads(raw)
                    except ValueError:
                        continue
                    m = ev.get("message") or {}
                    if m.get("content"):
                        text += m["content"]
                        emit({"e": "delta", "text": m["content"], "_raw": not use_tools})
                    calls += m.get("tool_calls") or []
                    if ev.get("error"):
                        raise ChatError("provider_exit", str(ev["error"])[:300])
        except ChatError:
            raise
        except Exception as e:
            if "timed out" in str(e):
                raise ChatError("timeout", f"Ollama gave no output within {first}s.")
            raise ChatError("provider_exit", f"Ollama failed: {e}", "Is `ollama serve` running?")
        return text, calls

    def run(self, prompt, ctx, emit, cancel, holder, system=""):
        native = self.tools == "native"
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        out, n = "", 0
        for _ in range(self.MAX_TOOL_CALLS + 1):
            text, calls = self._chat(messages, emit, cancel, native)
            out += text
            if not (native and calls):
                break
            messages.append({"role": "assistant", "content": text, "tool_calls": calls})
            for call in calls:
                fn = call.get("function") or {}
                nm, args = fn.get("name"), fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                n += 1
                if n > self.MAX_TOOL_CALLS:
                    res = {"error": "tool limit reached for this message"}
                    emit({"e": "tool", "id": f"t{n}", "name": nm, "status": "denied"})
                else:
                    emit({"e": "tool", "id": f"t{n}", "name": nm, "status": "run", "args_summary": _summ(args)})
                    res = chat_tools.call(nm, args, ctx)
                    emit({"e": "tool", "id": f"t{n}", "name": nm, "status": "denied" if "error" in res else "ok",
                          "why": chat_tools.why(res) or None})
                    emit({"e": "_tool_done", "name": nm})
                messages.append({"role": "tool", "content": json.dumps(res, ensure_ascii=False, default=str)})
            if n > self.MAX_TOOL_CALLS:
                text, _ = self._chat(messages, emit, cancel, False)
                out += text
                break
        return out.strip()


class OpenAICompatChat(ChatProvider):
    """Any OpenAI-compatible ``/chat/completions`` API with in-process isolated tool calls."""
    key, name, local, streaming, tools = "openai-compat", "API model", False, "tokens", "native"
    MAX_TOOL_CALLS = 6

    def __init__(self, model, base_url, api_key_env="OPENAI_API_KEY", label=None, key=None):
        super().__init__(exe="openai-compat", model=model)
        self.base_url = (base_url or "").rstrip("/")
        self.api_key_env = api_key_env or "OPENAI_API_KEY"
        parsed = urlparse(self.base_url)
        self.vendor = parsed.netloc or "OpenAI-compatible API"
        self.local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
        self.key = key or "openai-compat"
        self.name = label or model or "OpenAI-compatible"

    def __repr__(self):
        return (f"{type(self).__name__}(key={self.key!r}, model={self.model!r}, "
                f"base_url={self.base_url!r}, api_key_env={self.api_key_env!r})")

    def available(self) -> tuple[bool, str]:
        if not self.base_url or not self.model:
            return False, "API model needs a base URL and model name"
        if not os.environ.get(self.api_key_env):
            return False, f"{self.api_key_env} is not set (add it in Automations -> AI & models)"
        return True, ""

    def _chat(self, messages, emit, cancel, use_tools):
        api_key = os.environ.get(self.api_key_env)
        if not api_key:
            raise ChatError("not_signed_in", f"{self.api_key_env} is not set",
                            "Add the API key in Automations -> AI & models.")
        body = {"model": self.model, "messages": messages, "stream": True, "temperature": 0.2}
        if use_tools:
            body["tools"] = chat_tools.schemas()
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                     "Accept": "text/event-stream, application/json"})
        first, idle, hard = self.timeouts()
        text, by_idx, start = "", {}, time.time()
        try:
            from . import ai_routing   # carries the key: never follow a redirect to another host
            with ai_routing.open_authenticated(req, max(first, idle)) as r:
                ctype = (r.headers.get("Content-Type") or "").lower()
                if "application/json" in ctype and "text/event-stream" not in ctype:
                    payload = json.loads(r.read().decode("utf-8", "replace"))
                    msg = ((payload.get("choices") or [{}])[0]).get("message") or {}
                    content = msg.get("content") or ""
                    if content:
                        text += content
                        emit({"e": "delta", "text": content, "_raw": not use_tools})
                    raw_calls = msg.get("tool_calls") or []
                    return text, raw_calls
                for raw in r:
                    if cancel is not None and cancel.is_set():
                        raise ChatError("cancelled", "Stopped.")
                    if time.time() - start > hard:
                        raise ChatError("timeout", f"No answer within {hard}s.")
                    line = raw.decode("utf-8", "replace").strip()
                    if not line or line.startswith(":"):
                        continue
                    if line.startswith("data:"):
                        line = line[5:].strip()
                    if line == "[DONE]":
                        break
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("error"):
                        err = ev["error"]
                        msg_err = err.get("message") if isinstance(err, dict) else str(err)
                        raise ChatError("provider_exit", str(msg_err or "API error")[:300].replace(api_key, "[redacted]"))
                    choices = ev.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if delta.get("content"):
                        text += delta["content"]
                        emit({"e": "delta", "text": delta["content"], "_raw": not use_tools})
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index", 0)
                        slot = by_idx.setdefault(idx, {"id": "", "type": "function",
                                                       "function": {"name": "", "arguments": ""}})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["function"]["arguments"] += fn["arguments"]
        except ChatError:
            raise
        except urllib.error.HTTPError as e:
            try:
                detail = e.read()[:240].decode("utf-8", "replace")
            except Exception:
                detail = ""
            clean = detail.replace(api_key, "[redacted]")
            if e.code == 400 and use_tools and re.search(r"tool|function", clean, re.I):
                return self._chat(messages, emit, cancel, False)
            code = "not_signed_in" if e.code in (401, 403) else "provider_exit"
            hint = "Check the API key and model in Automations -> AI & models." if code == "not_signed_in" else ""
            raise ChatError(code, f"{self.name} HTTP {e.code}: {clean}".strip(), hint) from None
        except Exception as e:
            if "timed out" in str(e).lower():
                raise ChatError("timeout", f"{self.name} gave no output within {first}s.") from None
            raise ChatError("provider_exit", f"{self.name} request failed: {type(e).__name__}",
                            "Check the base URL and network connection.") from None
        calls = [by_idx[i] for i in sorted(by_idx)]
        return text, calls

    def run(self, prompt, ctx, emit, cancel, holder, system=""):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        out, n = "", 0
        for _ in range(self.MAX_TOOL_CALLS + 1):
            text, calls = self._chat(messages, emit, cancel, True)
            out += text
            if not calls:
                break
            norm_calls = []
            for idx, call in enumerate(calls):
                fn = call.get("function") or {}
                cid = call.get("id") or f"call_{n + idx + 1}"
                raw_args = fn.get("arguments")
                if not isinstance(raw_args, str):
                    raw_args = json.dumps(raw_args or {}, ensure_ascii=False)
                norm_calls.append({"id": cid, "type": "function",
                                   "function": {"name": fn.get("name") or "", "arguments": raw_args}})
            messages.append({"role": "assistant", "content": text or None, "tool_calls": norm_calls})
            for call in norm_calls:
                fn = call["function"]
                nm = fn["name"]
                try:
                    args = json.loads(fn["arguments"]) if fn["arguments"] else {}
                except ValueError:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                n += 1
                if n > self.MAX_TOOL_CALLS:
                    res = {"error": "tool limit reached for this message"}
                    emit({"e": "tool", "id": call["id"], "name": nm, "status": "denied"})
                else:
                    emit({"e": "tool", "id": call["id"], "name": nm, "status": "run",
                          "args_summary": _summ(args)})
                    emit({"e": "status", "phase": "tool", "label": _tool_label(nm)})
                    res = chat_tools.call(nm, args, ctx)
                    emit({"e": "tool", "id": call["id"], "name": nm,
                          "status": "denied" if "error" in res else "ok",
                          "why": chat_tools.why(res) or None})
                    emit({"e": "_tool_done", "name": nm})
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps(res, ensure_ascii=False, default=str)})
            if n > self.MAX_TOOL_CALLS:
                text, _ = self._chat(messages, emit, cancel, False)
                out += text
                break
        return out.strip()


class FakeChat(ChatProvider):
    """Scripted provider for tests and screenshots. Script: a list of turns, each a list of steps:
    {"delta": str} | {"tool": name, "args": {...}} | {"sleep": s} | {"error": code} | {"cli": [argv...]}
    (runs a real process through run_cli, for timeout/cancel tests) | {"text_action": {...}} (appends an
    action block, context mode). With LEGWORK_FAKE_CHAT pointing at a JSON file, turns come from it."""
    key, name, local, streaming, tools = "fake", "Test AI", True, "tokens", "native"

    def __init__(self, script=None, timeouts=None, mode="native", local=True):
        compat.apply_env_fallbacks()
        super().__init__(exe="fake")
        self.display_key = None
        if script is None and os.environ.get("LEGWORK_FAKE_CHAT"):
            script = json.loads(open(os.environ["LEGWORK_FAKE_CHAT"], encoding="utf-8").read())
            if isinstance(script, dict):   # {"as": "claude", "local": false, "turns": [...]} - demo screenshots
                self.display_key, local = script.get("as"), script.get("local", local)
                script = script.get("turns")
        self.tools, self.local = mode, local
        self.script = list(script or [])
        self.prompts = []
        self._timeouts = timeouts

    def timeouts(self):
        return self._timeouts or TIMEOUTS["fake"]

    def available(self):
        return True, ""

    def run(self, prompt, ctx, emit, cancel, holder, system=""):
        self.prompts.append((system, prompt))
        steps = self.script.pop(0) if self.script else [{"delta": "(no scripted reply)"}]
        text = ""
        for i, s in enumerate(steps):
            if cancel is not None and cancel.is_set():
                raise ChatError("cancelled", "Stopped.")
            if "sleep" in s:
                end = time.time() + s["sleep"]
                while time.time() < end:
                    if cancel is not None and cancel.is_set():
                        raise ChatError("cancelled", "Stopped.")
                    time.sleep(0.02)
            if "delta" in s:
                text += s["delta"]
                emit({"e": "delta", "text": s["delta"]})
            if "tool" in s:
                tid = f"t{i}"
                emit({"e": "tool", "id": tid, "name": s["tool"], "status": "run", "args_summary": _summ(s.get("args"))})
                res = chat_tools.call(s["tool"], s.get("args") or {}, ctx)
                emit({"e": "tool", "id": tid, "name": s["tool"], "status": "denied" if "error" in res else "ok",
                      "rows": len(res.get("jobs", [])) if isinstance(res, dict) and "jobs" in res else None,
                      "why": chat_tools.why(res) or None})
                emit({"e": "_tool_done", "name": s["tool"]})
            if "text_action" in s:
                text += "\n```legwork-action\n" + json.dumps(s["text_action"]) + "\n```\n"
            if "error" in s:
                raise ChatError(s["error"], s.get("text", "scripted failure"), s.get("hint", ""), s.get("stderr", ""))
            if "cli" in s:
                def on_line(line):
                    nonlocal text
                    text += line + "\n"
                    emit({"e": "delta", "text": line + "\n"})
                run_cli(s["cli"], "", on_line, cancel, s.get("timeouts") or self.timeouts(), holder)
        return text.strip()


def _result_text(blk) -> str:
    c = blk.get("content")
    if isinstance(c, list):
        c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return str(c or "").strip()


def _summ(args) -> str:
    if not isinstance(args, dict):
        return ""
    parts = []
    for k, v in list(args.items())[:3]:
        if isinstance(v, (list, dict)):
            v = f"[{len(v)}]"
        parts.append(f"{k}={str(v)[:24]}")
    return ", ".join(parts)


def _tool_label(name):
    return {"list_board": "Reading your board…", "get_job": "Reading the advert…", "get_settings": "Reading your settings…",
            "recent_errors": "Checking the error log…", "doctor_report": "Checking your setup…",
            "get_automations": "Checking automations…"}.get(name, f"Using {name}…")


# ------------------------------------------------------------------ choosing
_ORDER = ["claude", "codex", "gemini", "antigravity", "ollama"]
_FAKE: dict = {}


def build(key, tools_found=None, model=None) -> ChatProvider | None:
    if key == "fake":
        return FakeChat()
    from . import dispatch
    if key == "ollama":
        models = ai_detect.ollama_models()
        if model:
            return OllamaChat(model)
        if not models:
            return OllamaChat(None)
        from . import ai_runner
        return OllamaChat(ai_runner.pick_ollama_model(models))
    exe = dispatch.worker_exe(key)
    cls = {"claude": ClaudeChat, "codex": CodexChat, "gemini": GeminiChat, "antigravity": AgyChat}.get(key)
    return cls(exe, model=model) if cls and exe else None


def availability(key) -> dict:
    try:
        p = build(key)
        if not p:
            return {"ok": False, "reason": "not installed"}
        ok, why = p.available()
        return {"ok": ok, "reason": why}
    except Exception as e:
        return {"ok": False, "reason": str(e)[:120]}


def build_spec(spec) -> ChatProvider | None:
    """Build a chat provider directly from a validated ``ai_routing`` spec."""
    from . import ai_routing, dispatch
    spec = ai_routing.validate_spec(spec)
    if spec in ("rules", "template"):
        return None
    if isinstance(spec, dict):
        key = ai_routing.spec_key(spec)
        label = ai_routing.provider_name(spec)
        if spec["provider"] == "openai-compat":
            return OpenAICompatChat(spec["model"], spec["base_url"], spec["api_key_env"],
                                    label=label, key=key)
        if spec["provider"] == "claude-gateway":
            exe = dispatch.worker_exe("claude")
            return ClaudeChat(exe, model=spec["model"], base_url=spec["base_url"],
                              api_key_env=spec["api_key_env"], label=label, key=key) if exe else None
        return None
    if spec.startswith("ollama:"):
        return build("ollama", model=spec.split(":", 1)[1])
    return build(spec)


def configured_chat_specs(prefs=None) -> list[dict]:
    """Custom API / gateway specs available to the chat panel (deduplicated)."""
    from . import ai_routing
    out, seen = [], set()
    for spec in ai_routing.configured_providers(prefs):
        ident = ai_routing.spec_identity(spec)
        if ident not in seen:
            seen.add(ident)
            out.append(spec)
    try:
        resolved, _ = ai_routing.resolve("chat", prefs)
        if isinstance(resolved, dict):
            ident = ai_routing.spec_identity(resolved)
            if ident not in seen:
                seen.add(ident)
                out.append(resolved)
    except Exception:
        pass
    return out


def valid_choice_keys(prefs=None) -> set[str]:
    """Every ``provider_key`` accepted by ``POST /chat/provider``."""
    from . import ai_routing
    keys = {"claude", "codex", "gemini", "antigravity", "ollama", "default"}
    for spec in configured_chat_specs(prefs):
        keys.add(ai_routing.spec_key(spec))
    return keys


def describe(p: ChatProvider | None, reason: str = "") -> dict:
    if not p:
        return {"key": None, "name": None, "local": True, "streaming": "none", "tools": "none", "isolated": False,
                "reason": reason or "No AI found"}
    try:
        tools_mode = p.tools
    except Exception:
        tools_mode = "context"
    shown = getattr(p, "display_key", None) or p.key
    vendor = getattr(p, "vendor", None) or VENDOR.get(shown)
    return {"key": p.key, "name": NAMES.get(shown, p.name), "local": p.local, "vendor": vendor,
            "streaming": p.streaming, "tools": tools_mode, "isolated": True, "reason": reason or None}


def choose(viewer_choice=None, found=None) -> tuple[ChatProvider | None, str, list]:
    """(provider, reason-if-none, listing). An explicit viewer choice wins; otherwise use chat routing."""
    if os.environ.get("LEGWORK_FAKE_CHAT"):
        if _FAKE.get("path") != os.environ["LEGWORK_FAKE_CHAT"]:   # one scripted instance per script file
            _FAKE.update(path=os.environ["LEGWORK_FAKE_CHAT"], p=FakeChat())
        p = _FAKE["p"]
        return p, "", [{"key": "fake", "name": NAMES.get(p.display_key or "fake"), "ok": True, "reason": ""}]
    from . import ai_routing
    if found is None:
        try:
            found = {t.key for t in ai_detect.detect(check_versions=False) if t.found}
        except TypeError:
            found = {t.key for t in ai_detect.detect() if t.found}
    listing, chosen, first_reason = [], None, ""
    chosen_model = None
    custom_specs = configured_chat_specs()
    custom_by_key = {ai_routing.spec_key(s): s for s in custom_specs}
    chosen_custom = None
    try:
        if viewer_choice is None or viewer_choice == "":
            spec, _why = ai_routing.resolve("chat")
            if spec in ("rules", "template"):
                chosen_key = None
                first_reason = "No AI selected for the chat panel"
            elif isinstance(spec, dict):
                chosen_key = ai_routing.spec_key(spec)
                chosen_custom = spec
                custom_by_key.setdefault(chosen_key, spec)
            else:
                chosen_key = ai_routing.spec_provider(spec)
                chosen_model = spec.split(":", 1)[1] if isinstance(spec, str) and spec.startswith("ollama:") else None
        else:
            chosen_key = viewer_choice
            chosen_custom = custom_by_key.get(viewer_choice)
    except (ValueError, TypeError):
        chosen_key = None

    order = [] if chosen_key in (None, "rules", "template") or chosen_custom is not None else [chosen_key]
    order += [key for key in _ORDER if key != chosen_key]
    seen = set()
    for k in order:
        if k in seen or k not in _ORDER:
            continue
        seen.add(k)
        if k not in found:
            if k == chosen_key and not first_reason:
                first_reason = f"{NAMES.get(k, k)} selected for chat is not detected"
            elif not first_reason:
                first_reason = "No AI that can chat was found"
            continue
        m = chosen_model if k == chosen_key else None
        p = build(k, model=m) if m else build(k)
        ok, why = (p.available() if p else (False, "not installed"))
        row = {"key": k, "name": NAMES.get(k, k), "ok": ok, "reason": why}
        if k in OPTIN and p and not ok and not opted_in(k):
            row["optin"] = OPTIN[k][1]
        listing.append(row)
        if ok and chosen is None and k == chosen_key:
            chosen = p
        elif not ok and not first_reason and k == chosen_key:
            first_reason = why

    for ck, cspec in custom_by_key.items():
        p = build_spec(cspec)
        ok, why = (p.available() if p else (False, "Claude Code CLI is not installed"))
        row = {"key": ck, "name": ai_routing.provider_name(cspec), "ok": ok, "reason": why}
        listing.append(row)
        if ck == chosen_key:
            if ok and chosen is None:
                chosen = p
            elif not ok and not first_reason:
                first_reason = why
    return chosen, ("" if chosen else (first_reason or "No AI that can chat was found")), listing
