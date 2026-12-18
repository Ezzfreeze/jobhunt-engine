"""Resolve one explicit AI choice for each Legwork task.

Preferences live under ``ai``. Resolution is read-only: legacy settings continue to work,
but are never migrated or rewritten automatically.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from . import ai_detect, compat

TASKS = (
    ("reads", "Advert reading", "Read and score full job adverts", "Advert reading - bulk, runs daily; a cheap/fast model is fine"),
    ("browser_reads", "Browser advert reads", "Read adverts blocked from plain fetching", "Blocked adverts via the browser - needs Claude Code or a Claude gateway + Chrome"),
    ("cover_letters", "Cover letters", "Draft and review application letters", "Quality writing - use your best model"),
    ("interview_prep", "Interview prep", "Build grounded interview preparation packs", ""),
    ("cv_design", "CV design", "Design CV layouts, colours and typography", ""),
    ("insights_wording", "Insights wording", "Polish wording of evidence-based suggestions", ""),
    ("chat", "Chat", "The dashboard Ask AI panel", "The chat panel"),
    ("handoffs", "Apply / sweeps hand-offs", "Prepare applications and run dashboard hand-offs", "Any AI fills forms with the browser companion; without it, Claude Code + Chrome"),
)
TASK_KEYS = tuple(row[0] for row in TASKS)
TASK_BY_KEY = {row[0]: row for row in TASKS}
ORDER = ("claude", "codex", "gemini", "antigravity", "ollama")
DICT_PROVIDERS = ("openai-compat", "claude-gateway")
_ENV = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
# A model id ends up on a command line (`--model <id>`, sometimes via cmd.exe or a .cmd shim), so it
# is an identifier, never free text: no spaces, quotes, &, |, <, >, ^, %, ; or backticks.
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,99}$")
# Names Legwork will store a key under / read a key from: FOO_API_KEY, FOO_TOKEN, FOO_SECRET.
_CRED_ENV = re.compile(r"^[A-Za-z][A-Za-z0-9_]*_(?:KEY|TOKEN|SECRET)$")
_LAN_SUFFIXES = (".local", ".lan", ".internal", ".home.arpa", ".ts.net")
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_BLOCKED_ENV = frozenset({
    "SSLKEYLOGFILE", "GITHUB_TOKEN", "GH_TOKEN", "NPM_TOKEN", "PYPI_TOKEN",
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "WINDIR", "PYTHONPATH", "PYTHONHOME",
    "LEGWORK_HOME", compat.LEGACY_HOME_ENV,
    "USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
    "CLAUDE_CONFIG_PATH", "LD_PRELOAD", "LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES",
    "NODE_OPTIONS", "SHELL", "PSMODULEPATH",
})

PRESETS = (
    {"id": "experiential-claude", "name": "Experiential Gateway (Claude + Chrome)",
     "provider": "claude-gateway", "base_url": "https://api.experientiallabs.ai",
     "model": "gpt-6-luna", "api_key_env": "EXPLABS_API_KEY",
     "label": "Experiential · gpt-6-luna (Chrome)",
     "note": "Runs Claude Code + Chrome on the Experiential gateway (zero Claude Max quota)."},
    {"id": "experiential-api", "name": "Experiential Gateway (OpenAI API / Chat)",
     "provider": "openai-compat", "base_url": "https://api.experientiallabs.ai/v1",
     "model": "deepseek-v4.1-flash", "api_key_env": "EXPLABS_API_KEY",
     "label": "Experiential · deepseek-v4.1-flash",
     "note": "Fast/cheap API model for advert reads, cover letters, prep and chat."},
    {"id": "anthropic-api", "name": "Anthropic API (Claude + Chrome)",
     "provider": "claude-gateway", "base_url": "https://api.anthropic.com",
     "model": "claude-sonnet-4-6", "api_key_env": "ANTHROPIC_API_KEY",
     "label": "Anthropic API · Sonnet",
     "note": "Pay-as-you-go Anthropic API key driving Claude Code + Chrome."},
    {"id": "openai", "name": "OpenAI API",
     "provider": "openai-compat", "base_url": "https://api.openai.com/v1",
     "model": "gpt-4o", "api_key_env": "OPENAI_API_KEY",
     "label": "OpenAI · gpt-4o",
     "note": "Works for advert reads, cover letters, interview prep, CV design and chat."},
    {"id": "openrouter", "name": "OpenRouter",
     "provider": "openai-compat", "base_url": "https://openrouter.ai/api/v1",
     "model": "anthropic/claude-sonnet-4", "api_key_env": "OPENROUTER_API_KEY",
     "label": "OpenRouter",
     "note": "Access many models via one OpenAI-compatible key."},
    {"id": "deepseek", "name": "DeepSeek API",
     "provider": "openai-compat", "base_url": "https://api.deepseek.com/v1",
     "model": "deepseek-chat", "api_key_env": "DEEPSEEK_API_KEY",
     "label": "DeepSeek",
     "note": "Low-cost API for bulk advert reading, drafts and chat."},
    {"id": "gemini-api", "name": "Google Gemini (OpenAI-compat API)",
     "provider": "openai-compat", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
     "model": "gemini-2.5-flash", "api_key_env": "GEMINI_API_KEY",
     "label": "Gemini API · 2.5 Flash",
     "note": "Google AI Studio key via Gemini's OpenAI-compatible endpoint."},
    {"id": "local-openai", "name": "Local OpenAI-compatible (LM Studio / vLLM)",
     "provider": "openai-compat", "base_url": "http://127.0.0.1:1234/v1",
     "model": "local-model", "api_key_env": "LOCAL_API_KEY",
     "label": "Local API",
     "note": "Runs on this computer (set any placeholder key if your server ignores auth)."},
    {"id": "custom-openai", "name": "Custom OpenAI-compatible API",
     "provider": "openai-compat", "base_url": "", "model": "", "api_key_env": "OPENAI_API_KEY",
     "label": "", "note": "Any /chat/completions endpoint."},
    {"id": "custom-claude-gw", "name": "Custom Claude-compatible gateway",
     "provider": "claude-gateway", "base_url": "", "model": "", "api_key_env": "ANTHROPIC_API_KEY",
     "label": "", "note": "Any Anthropic Messages-compatible gateway for Claude Code + Chrome."},
)


def validate_spec(spec):
    """Return a normalized supported provider spec or raise ValueError."""
    if isinstance(spec, dict):
        prov = str(spec.get("provider") or "").strip()
        if prov not in DICT_PROVIDERS:
            raise ValueError("provider objects must use provider='openai-compat' or 'claude-gateway'")
        model = str(spec.get("model") or "").strip()
        base_url = str(spec.get("base_url") or "").strip()
        default_env = "ANTHROPIC_API_KEY" if prov == "claude-gateway" else "OPENAI_API_KEY"
        api_key_env = str(spec.get("api_key_env") or default_env).strip()
        parsed = urlparse(base_url)
        if not model or not _MODEL.fullmatch(model):
            raise ValueError(f"{prov} needs a valid model id (letters, numbers and . _ : / @ + - only)")
        url_error = base_url_error(base_url)
        if url_error:
            raise ValueError(f"{prov}: {url_error}")
        if not cred_env_ok(api_key_env):
            raise ValueError("api_key_env must be a key variable name such as OPENAI_API_KEY")
        out = {"provider": prov, "model": model, "base_url": base_url.rstrip("/"),
               "api_key_env": api_key_env}
        label = str(spec.get("label") or "").strip()
        if label:
            if _CTRL.search(label):
                raise ValueError("label contains control characters")
            out["label"] = label[:60]
        return out
    if not isinstance(spec, str):
        raise ValueError("provider spec must be a provider name or openai-compat/claude-gateway object")
    value = spec.strip()
    if value.startswith("{"):
        try:
            return validate_spec(json.loads(value))
        except (ValueError, TypeError) as exc:
            raise ValueError("provider spec JSON must be valid") from exc
    if value in ("none", "off"):
        return "rules"
    if value in ("rules", "template", "claude", "codex", "gemini", "antigravity", "ollama"):
        return value
    if value.startswith("ollama:") and value[len("ollama:"):].strip():
        ollama_model = value[len("ollama:"):].strip()
        if not _MODEL.fullmatch(ollama_model):
            raise ValueError("ollama model id may only use letters, numbers and . _ : / @ + -")
        return "ollama:" + ollama_model
    raise ValueError("spec must be claude|codex|gemini|antigravity|ollama[:model]|rules|template or provider JSON")


def cred_env_ok(name) -> bool:
    """True for a variable name Legwork may store an API key under or read one from."""
    n = str(name or "").strip()
    upper = n.upper()
    return bool(_CRED_ENV.fullmatch(n)) and upper not in _BLOCKED_ENV and not upper.startswith(
        ("LEGWORK_", compat.LEGACY_PREFIX)
    )


def base_url_error(base_url) -> str:
    """'' when the address is acceptable, else why not. https anywhere; plain http only for this
    machine or the local network (a key must never cross the internet in clear); no user:pass@ and
    no query string (they would be stored and shown)."""
    import ipaddress
    try:
        parsed = urlparse(str(base_url or "").strip())
        host = (parsed.hostname or "").lower()
    except ValueError:
        return "needs a valid http(s) base_url"
    if parsed.scheme not in ("http", "https") or not host:
        return "needs an http(s) base_url"
    if parsed.username or parsed.password or "@" in (parsed.netloc or ""):
        return "base_url must not contain a username or password"
    if parsed.query or parsed.fragment:
        return "base_url must not contain a query string"
    if parsed.scheme == "http":
        local = host == "localhost" or "." not in host or host.endswith(_LAN_SUFFIXES)
        if not local:
            try:
                ip = ipaddress.ip_address(host)
                local = ip.is_loopback or ip.is_private or ip.is_link_local
            except ValueError:
                local = False
        if not local:
            return "use https for addresses outside this machine or your local network"
    return ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None     # a 3xx becomes an HTTPError: an API key is never re-sent to another host


_OPENER = urllib.request.build_opener(_NoRedirect)
_STDLIB_URLOPEN = urllib.request.urlopen


def open_authenticated(req, timeout):
    """urlopen for requests that carry an API key: never follows redirects."""
    if urllib.request.urlopen is not _STDLIB_URLOPEN:      # a test replaced urlopen: stay network-free
        return urllib.request.urlopen(req, timeout=timeout)
    return _OPENER.open(req, timeout=timeout)


def read_capped(resp, limit: int = MAX_RESPONSE_BYTES) -> bytes:
    data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return data


def spec_identity(spec):
    """Canonical equality key for a validated spec (ignores optional display label)."""
    s = validate_spec(spec)
    if isinstance(s, dict):
        return (s["provider"], s["base_url"], s["model"], s["api_key_env"])
    return s


def spec_key(spec) -> str:
    """Short stable identifier for UI / chat selection (safe chars, <= 48 chars)."""
    s = validate_spec(spec)
    if isinstance(s, str):
        return s
    prefix = "gw" if s["provider"] == "claude-gateway" else "api"
    slug = re.sub(r"[^a-z0-9._-]+", "-", s["model"].lower()).strip("-")[:24] or "model"
    raw = "|".join((s["provider"], s["base_url"], s["model"], s["api_key_env"])).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:6]
    return f"{prefix}:{slug}-{digest}"


def spec_capabilities(spec) -> dict:
    """What tasks a spec can drive."""
    s = validate_spec(spec)
    if isinstance(s, dict):
        if s["provider"] == "claude-gateway":
            return {"api": True, "chat": True, "handoff": True, "chrome_handoff": True,
                    "summary": "All tasks + Chrome apply"}
        return {"api": True, "chat": True, "handoff": False, "chrome_handoff": False,
                "summary": "API tasks + Chat"}
    if s == "claude":
        return {"api": True, "chat": True, "handoff": True, "chrome_handoff": True,
                "summary": "All tasks + Chrome apply"}
    if s in ("codex", "gemini", "antigravity"):
        return {"api": True, "chat": True, "handoff": True, "chrome_handoff": False,
                "summary": "API tasks, Chat + materials hand-off"}
    if s == "ollama" or s.startswith("ollama:"):
        return {"api": True, "chat": True, "handoff": False, "chrome_handoff": False,
                "summary": "Local API tasks + Chat"}
    return {"api": False, "chat": False, "handoff": False, "chrome_handoff": False, "summary": "No AI"}


def _prefs(prefs=None):
    if prefs is not None:
        return prefs or {}
    try:
        from . import score
        return score.load_prefs()
    except Exception:
        return {}


def _legacy_spec(task, prefs):
    if task == "reads":
        legacy = (prefs.get("review") or {}).get("provider")
        if legacy:
            rc = prefs.get("review") or {}
            if legacy == "openai-compat":
                if not rc.get("base_url"):
                    return "rules", "legacy review.provider"
                return validate_spec({"provider": legacy, "model": rc.get("model"),
                                      "base_url": rc.get("base_url"), "api_key_env": rc.get("api_key_env")}), "legacy review.provider"
            if legacy == "ollama" and rc.get("model"):
                legacy = "ollama:" + str(rc["model"])
            return validate_spec(legacy), "legacy review.provider"
    if task == "cover_letters":
        cover_letter = prefs.get("cover_letter") or {}
        legacy = cover_letter.get("provider")
        if legacy is None:
            cover_letter = prefs.get("cover") or {}
            legacy = cover_letter.get("provider")
        if legacy:
            if legacy == "openai-compat":
                if not cover_letter.get("base_url"):
                    return None, ""
                return validate_spec({"provider": legacy, "model": cover_letter.get("model"),
                                      "base_url": cover_letter.get("base_url"),
                                      "api_key_env": cover_letter.get("api_key_env")}), "legacy cover_letter.provider"
            if legacy == "ollama" and cover_letter.get("model"):
                legacy = "ollama:" + str(cover_letter["model"])
            return validate_spec(legacy), "legacy cover_letter.provider"
    return None, ""


def provider_name(spec):
    try:
        spec = validate_spec(spec)
    except ValueError:
        return str(spec or "No AI")
    if isinstance(spec, dict):
        if spec.get("label"):
            return spec["label"]
        if spec["provider"] == "claude-gateway":
            return "Claude gateway (" + spec["model"] + ")"
        return "OpenAI-compatible (" + spec["model"] + ")"
    if spec in ("rules", "template"):
        return "No AI (rules/template)"
    if spec.startswith("ollama:"):
        return "Ollama (" + spec.split(":", 1)[1] + ")"
    return {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI",
            "antigravity": "Antigravity", "ollama": "Ollama"}.get(spec, spec)


def spec_provider(spec):
    spec = validate_spec(spec)
    if isinstance(spec, dict):
        return spec["provider"]
    if spec.startswith("ollama:"):
        return "ollama"
    return spec


def first_detected(prefs=None, tools=None):
    if tools is None:
        try:
            tools = ai_detect.detect(check_versions=False)
        except TypeError:
            tools = ai_detect.detect()
    found = {tool.key: tool for tool in tools if getattr(tool, "found", False)}
    for key in ORDER:
        tool = found.get(key)
        if not tool:
            continue
        if key == "ollama" and getattr(tool, "models", None):
            try:
                from .ai_runner import pick_ollama_model
                return "ollama:" + pick_ollama_model(tool.models)
            except Exception:
                pass
            return "ollama"
        return key
    return None


def resolve(task, prefs=None, tools=None):
    """Return ``(spec, why)`` for a task; no preferences are written during resolution."""
    if task not in TASK_KEYS and task != "default":
        raise ValueError("unknown AI task: " + str(task))
    p = _prefs(prefs)
    ai = p.get("ai") if isinstance(p.get("ai"), dict) else {}
    if task != "default":
        tasks = ai.get("tasks") if isinstance(ai.get("tasks"), dict) else {}
        if task in tasks and tasks[task] is not None:
            return validate_spec(tasks[task]), "override for " + TASK_BY_KEY[task][1].lower()
    if "default" in ai and ai.get("default") is not None:
        default = validate_spec(ai["default"])
        return default, "your default (" + provider_name(default) + ")"
    worker = ai.get("worker")
    if task != "default":
        legacy, why = _legacy_spec(task, p)
        if legacy is not None:
            return legacy, why
    if worker not in (None, "", "none", "off"):
        try:
            return validate_spec(worker), "legacy ai.worker"
        except ValueError:
            pass
    if worker in ("none", "off"):
        return "rules", "legacy ai.worker"
    detected = first_detected(prefs=p, tools=tools)
    if detected is not None:
        return detected, "first detected AI"
    return "rules", "no AI detected"


def provider_from_spec(spec):
    """Build an ``ai_runner`` provider from one normalized spec; no-AI choices return None."""
    spec = validate_spec(spec)
    if spec in ("rules", "template"):
        return None
    from . import ai_runner
    if isinstance(spec, dict):
        return ai_runner.get(spec["provider"], model=spec["model"], base_url=spec["base_url"],
                             api_key_env=spec.get("api_key_env"))
    if spec.startswith("ollama:"):
        return ai_runner.get("ollama", model=spec.split(":", 1)[1])
    return ai_runner.get(spec)


def provider_for(task, prefs=None):
    """Build the resolved ``ai_runner`` provider; no-AI choices return None."""
    return provider_from_spec(resolve(task, prefs)[0])


def configured_providers(prefs=None) -> list[dict]:
    """Return normalized custom provider entries saved under ``ai.providers``."""
    p = _prefs(prefs)
    ai = p.get("ai") if isinstance(p.get("ai"), dict) else {}
    raw = ai.get("providers") or []
    if isinstance(raw, dict):
        raw = list(raw.values())
    out, seen = [], set()
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        cand = dict(entry)
        if not cand.get("provider"):
            cand["provider"] = "openai-compat"
        try:
            norm = validate_spec(cand)
        except ValueError:
            continue
        ident = spec_identity(norm)
        if ident in seen:
            continue
        seen.add(ident)
        out.append(norm)
    return out


def options(prefs=None, tools=None):
    """Dropdown specs: detected providers, Ollama models and configured gateway/API specs."""
    p = _prefs(prefs)
    if tools is None:
        try:
            tools = ai_detect.detect(check_versions=False)
        except TypeError:
            tools = ai_detect.detect()
    out, seen = [], set()

    def add(spec, label=None):
        try:
            normalized = validate_spec(spec)
        except ValueError:
            return
        if normalized in ("rules", "template"):
            return
        ident = spec_identity(normalized)
        if ident in seen:
            return
        seen.add(ident)
        out.append((normalized, label or provider_name(normalized)))

    found = {tool.key: tool for tool in tools if getattr(tool, "found", False)}
    for key in ORDER:
        tool = found.get(key)
        if not tool:
            continue
        if key == "ollama" and getattr(tool, "models", None):
            for model in tool.models:
                add("ollama:" + str(model), "Ollama (" + str(model) + ")")
        else:
            add(key, getattr(tool, "name", None) or provider_name(key))
    for spec in configured_providers(p):
        add(spec)
    ai = p.get("ai") if isinstance(p.get("ai"), dict) else {}
    for spec in [ai.get("default"), *((ai.get("tasks") or {}).values() if isinstance(ai.get("tasks"), dict) else [])]:
        add(spec)
    for task in TASK_KEYS:
        try:
            add(resolve(task, p, tools=tools)[0])
        except ValueError:
            pass
    return out


def apply_config(prefs, default=None, tasks=None, providers=None):
    """Purely validate and apply routing selections (and optional saved providers), returning (prefs, errors)."""
    new = copy.deepcopy(prefs or {})
    ai = new.setdefault("ai", {})
    errors = []
    if providers is not None:
        if not isinstance(providers, list):
            errors.append("providers: expected a list")
        else:
            cleaned, seen = [], set()
            for i, entry in enumerate(providers):
                try:
                    norm = validate_spec(entry)
                    if not isinstance(norm, dict):
                        raise ValueError("must be an openai-compat or claude-gateway object")
                    ident = spec_identity(norm)
                    if ident not in seen:
                        seen.add(ident)
                        cleaned.append(norm)
                except ValueError as exc:
                    errors.append(f"provider #{i + 1}: {exc}")
            if cleaned:
                ai["providers"] = cleaned
            else:
                ai.pop("providers", None)
    if default is not None:
        try:
            normalized_default = validate_spec(default)
            ai["default"] = normalized_default
        except ValueError as exc:
            errors.append("default: " + str(exc))
    if tasks is not None:
        if not isinstance(tasks, dict):
            errors.append("tasks: expected an object")
        else:
            dest = ai.setdefault("tasks", {})
            default_ident = spec_identity(ai["default"]) if "default" in ai else None
            for task, spec in tasks.items():
                if task not in TASK_KEYS:
                    errors.append("unknown task: " + str(task))
                    continue
                if spec in (None, "default", ""):
                    dest.pop(task, None)
                    continue
                try:
                    normalized = validate_spec(spec)
                    if default_ident is not None and spec_identity(normalized) == default_ident:
                        dest.pop(task, None)
                    else:
                        dest[task] = normalized
                except ValueError as exc:
                    errors.append(task + ": " + str(exc))
            if not dest:
                ai.pop("tasks", None)
    if not ai:
        new.pop("ai", None)
    return new, errors


def upsert_provider(prefs, spec, index=None, set_default=False):
    """Add or update a custom provider in ``ai.providers`` (and optionally set as ``ai.default``)."""
    try:
        norm = validate_spec(spec)
        if not isinstance(norm, dict):
            raise ValueError("provider must be an openai-compat or claude-gateway object")
    except ValueError as exc:
        return copy.deepcopy(prefs or {}), [str(exc)]
    existing = configured_providers(prefs)
    updated = list(existing)
    if index is not None:
        if not isinstance(index, int) or index < 0 or index >= len(updated):
            return copy.deepcopy(prefs or {}), ["provider index out of range"]
        old_ident = spec_identity(updated[index])
        updated[index] = norm
    else:
        old_ident = None
        new_ident = spec_identity(norm)
        pos = next((i for i, item in enumerate(updated) if spec_identity(item) == new_ident), None)
        if pos is not None:
            updated[pos] = norm
        else:
            updated.append(norm)
    new, errs = apply_config(prefs, default=(norm if set_default else None), providers=updated)
    if errs:
        return new, errs
    # If an edited provider was referenced in ai.default or ai.tasks, keep those references in sync.
    if old_ident is not None and old_ident != spec_identity(norm):
        ai = new.get("ai") or {}
        if isinstance(ai.get("default"), dict) and spec_identity(ai["default"]) == old_ident:
            ai["default"] = copy.deepcopy(norm)
        tasks = ai.get("tasks")
        if isinstance(tasks, dict):
            for tk, tv in list(tasks.items()):
                if isinstance(tv, dict) and spec_identity(tv) == old_ident:
                    tasks[tk] = copy.deepcopy(norm)
    return new, []


def delete_provider(prefs, index: int):
    """Remove a saved provider from ``ai.providers`` by index."""
    existing = configured_providers(prefs)
    if not isinstance(index, int) or index < 0 or index >= len(existing):
        return copy.deepcopy(prefs or {}), ["provider index out of range"]
    remaining = [item for i, item in enumerate(existing) if i != index]
    return apply_config(prefs, providers=remaining)


def routing_table(prefs=None, tools=None):
    p = _prefs(prefs)
    if tools is None:
        try:
            tools = ai_detect.detect(check_versions=False)
        except TypeError:
            tools = ai_detect.detect()
    rows = []
    for key, label, _description, note in TASKS:
        spec, why = resolve(key, p, tools=tools)
        rows.append({"task": key, "label": label, "spec": spec, "model": provider_name(spec),
                     "why": why, "recommended": note})
    return rows


# ------------------------------------------------------------------ env keys, model discovery & testing
def _redact(text: str, secret: str | None) -> str:
    if not secret:
        return text
    return text.replace(secret, "[redacted]")


def env_key_status(env_name: str) -> dict:
    """Whether an API key environment variable is currently set (never returns its value)."""
    name = str(env_name or "").strip()
    if not _ENV.fullmatch(name):
        return {"env": name, "set": False, "valid": False}
    return {"env": name, "set": bool(os.environ.get(name)), "valid": True}


def save_env_key(env_name: str, value: str, persist: bool = True) -> dict:
    """Set an API key in this process and the platform's private credential store.

    Never writes the key to preferences or returns it in the result.
    """
    name = str(env_name or "").strip()
    if not _ENV.fullmatch(name):
        raise ValueError("API key variable name must be letters, numbers and underscores")
    upper = name.upper()
    if upper in _BLOCKED_ENV or upper.startswith(("LEGWORK_", compat.LEGACY_PREFIX)):
        raise ValueError(f"{name} is a reserved environment variable")
    if not cred_env_ok(name):
        raise ValueError("API key variable name must end in _KEY, _TOKEN or _SECRET (e.g. OPENAI_API_KEY)")
    secret = str(value or "").strip()
    if not secret:
        raise ValueError("API key cannot be empty")
    if len(secret) > 512 or _CTRL.search(secret):
        raise ValueError("API key contains invalid characters or is too long")
    os.environ[name] = secret
    persisted = False
    if persist:
        if sys.platform == "win32":
            persisted = _persist_windows_user_env(name, secret)
        else:
            persisted = _persist_secret_file({name: secret})
    return {"ok": True, "env": name, "persisted": persisted}


def _secret_file() -> Path:
    from . import paths
    return paths.home() / "secrets.env"


def _persist_secret_file(values: dict[str, str]) -> bool:
    """Persist credentials in a private per-user file without shell-sourcing its contents."""
    try:
        path = _secret_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = {}
        if path.exists():
            try:
                path.chmod(0o600)
            except OSError:
                pass
            for line in path.read_text(encoding="utf-8").splitlines():
                key, sep, val = line.partition("=")
                if sep and _ENV.fullmatch(key):
                    existing[key] = val
        existing.update(values)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix="secrets-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                for key, val in sorted(existing.items()):
                    handle.write(f"{key}={val}\n")
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, path)
            try:
                path.chmod(0o600)
            except OSError:
                pass
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        return True
    except OSError:
        return False


def _read_secret_file() -> dict[str, str]:
    try:
        out = {}
        for line in _secret_file().read_text(encoding="utf-8").splitlines():
            key, sep, val = line.partition("=")
            if sep and _ENV.fullmatch(key) and val:
                out[key] = val
        return out
    except OSError:
        return {}


def _persist_windows_user_env(name: str, secret: str) -> bool:
    try:
        import ctypes
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, secret)
        # Notify Explorer / new shells without blocking.
        try:
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 1000, None)
        except Exception:
            pass
        return True
    except Exception:
        return False


def _delete_windows_user_env(name: str) -> bool:
    try:
        import ctypes
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                return True
        try:
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 1000, None)
        except Exception:
            pass
        return True
    except Exception:
        return False


def _read_windows_user_env() -> dict[str, str]:
    if sys.platform != "win32":
        return {}
    out: dict[str, str] = {}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as k:
            i = 0
            while True:
                try:
                    name, val, _vtype = winreg.EnumValue(k, i)
                    i += 1
                except OSError:
                    break
                if isinstance(name, str) and isinstance(val, str):
                    out[name] = val
    except Exception:
        return {}
    return out


def hydrate_user_env(reader=None, force: bool = False) -> int:
    """Load persisted API and IMAP credentials into the process environment.

    Existing process values win. Tests inject a reader or monkeypatch the config home; production
    behavior is the same in every process and does not depend on pytest's environment variables.
    """
    if reader is not None:
        items = reader()
    else:
        items = _read_windows_user_env() if sys.platform == "win32" else _read_secret_file()
    loaded = 0
    for name, val in (items or {}).items():
        if not name or not val or not _ENV.fullmatch(name):
            continue
        upper = name.upper()
        is_imap = upper in ("LEGWORK_IMAP_PASSWORD", compat.LEGACY_IMAP_PASSWORD_ENV)
        if upper in _BLOCKED_ENV and not is_imap and upper != compat.LEGACY_IMAP_PASSWORD_ENV:
            continue
        if upper.startswith(("LEGWORK_", compat.LEGACY_PREFIX)) and not is_imap:
            continue
        if is_imap:
            alias = compat.LEGACY_IMAP_PASSWORD_ENV if upper == "LEGWORK_IMAP_PASSWORD" else "LEGWORK_IMAP_PASSWORD"
            if os.environ.get(alias):
                continue
        if not (is_imap or upper in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "REED_API_KEY")
                or any(tok in upper for tok in ("KEY", "TOKEN", "SECRET", "PASSWORD"))):
            continue
        if not os.environ.get(name):
            os.environ[name] = val.strip()
            loaded += 1
    return loaded


def _resolve_key(env_name: str, override: str | None = None) -> str:
    if override and str(override).strip():
        return str(override).strip()
    if not cred_env_ok(env_name):   # never read PATH, LEGWORK_IMAP_PASSWORD, GITHUB_TOKEN ... as "an API key"
        raise ValueError("api_key_env must be a key variable name such as OPENAI_API_KEY")
    val = os.environ.get(env_name)
    if not val:
        raise ValueError(f"{env_name} is not set")
    return val


def list_models(base_url: str, api_key_env: str = "OPENAI_API_KEY", provider: str = "openai-compat",
                api_key_override: str | None = None, timeout: int = 10) -> dict:
    """Query ``/models`` on a gateway or OpenAI-compatible API; returns ``{ok, models|error}``."""
    base = str(base_url or "").strip().rstrip("/")
    url_error = base_url_error(base)
    if url_error:
        return {"ok": False, "error": "Enter a valid base URL first - " + url_error}
    try:
        key = _resolve_key(api_key_env or "OPENAI_API_KEY", api_key_override)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    urls = [base + "/models"] if base.endswith("/v1") or provider == "openai-compat" else [base + "/v1/models", base + "/models"]
    headers = {"Authorization": f"Bearer {key}", "x-api-key": key, "anthropic-version": "2023-06-01"}
    last_err = "Could not fetch model list"
    for url in urls:
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with open_authenticated(req, timeout) as r:
                payload = json.loads(read_capped(r).decode("utf-8", "replace"))
            data = payload.get("data") if isinstance(payload, dict) else payload
            ids = []
            if isinstance(data, list):
                for item in data:
                    mid = item.get("id") if isinstance(item, dict) else (item if isinstance(item, str) else None)
                    if isinstance(mid, str) and mid.strip():
                        ids.append(mid.strip())
            return {"ok": True, "models": sorted(set(ids))[:200]}
        except urllib.error.HTTPError as e:
            try:
                detail = e.read()[:180].decode("utf-8", "replace")
            except Exception:
                detail = ""
            last_err = _redact(f"HTTP {e.code}: {detail}".strip(), key)
        except Exception as e:
            last_err = _redact(f"Request failed: {type(e).__name__}", key)
    return {"ok": False, "error": last_err}


def test_provider(spec, api_key_override: str | None = None, timeout: int = 20) -> dict:
    """Send a minimal probe to verify endpoint, model and API key. Never leaks the key."""
    try:
        norm = validate_spec(spec)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not isinstance(norm, dict):
        return {"ok": False, "error": "Only API/gateway providers can be tested here"}
    try:
        key = _resolve_key(norm["api_key_env"], api_key_override)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    t0 = time.monotonic()
    if norm["provider"] == "openai-compat":
        url = norm["base_url"] + "/chat/completions"
        body = json.dumps({
            "model": norm["model"],
            "messages": [{"role": "user", "content": "Reply with OK."}],
            "max_tokens": 16,
            "temperature": 0,
        }).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with open_authenticated(req, timeout) as r:
                payload = json.loads(read_capped(r).decode("utf-8", "replace"))
            text = str(((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            ms = int((time.monotonic() - t0) * 1000)
            return {"ok": True, "ms": ms, "reply": text[:80] or "OK", "provider": norm["provider"]}
        except urllib.error.HTTPError as e:
            try:
                detail = e.read()[:200].decode("utf-8", "replace")
            except Exception:
                detail = ""
            return {"ok": False, "error": _redact(f"HTTP {e.code}: {detail}".strip(), key)}
        except Exception as e:
            return {"ok": False, "error": _redact(f"Request failed: {type(e).__name__}", key)}
    # claude-gateway: verify claude CLI is installed AND probe Anthropic Messages API
    from . import dispatch
    cli_ok = bool(dispatch.worker_exe("claude"))
    base = norm["base_url"]
    url = (base + "/messages") if base.endswith("/v1") else (base + "/v1/messages")
    body = json.dumps({
        "model": norm["model"],
        "max_tokens": 16,
        "messages": [{"role": "user", "content": "Reply with OK."}],
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "Content-Type": "application/json",
    })
    try:
        with open_authenticated(req, timeout) as r:
            payload = json.loads(read_capped(r).decode("utf-8", "replace"))
        blocks = payload.get("content") if isinstance(payload, dict) else []
        text = " ".join(str(b.get("text", "")) for b in (blocks or []) if isinstance(b, dict)).strip()
        ms = int((time.monotonic() - t0) * 1000)
        note = "" if cli_ok else " (API works, but Claude Code CLI was not found on PATH for Chrome hand-offs)"
        return {"ok": True, "ms": ms, "reply": (text[:60] or "OK") + note, "provider": norm["provider"],
                "cli_found": cli_ok}
    except urllib.error.HTTPError as e:
        try:
            detail = e.read()[:200].decode("utf-8", "replace")
        except Exception:
            detail = ""
        return {"ok": False, "error": _redact(f"HTTP {e.code}: {detail}".strip(), key)}
    except Exception as e:
        return {"ok": False, "error": _redact(f"Request failed: {type(e).__name__}", key)}
