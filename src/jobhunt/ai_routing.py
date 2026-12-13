"""Resolve one explicit AI choice for each JobHunt task.

Preferences live under ``ai``. Resolution is read-only: legacy settings continue to work,
but are never migrated or rewritten automatically.
"""
from __future__ import annotations

import copy
import re
from urllib.parse import urlparse

from . import ai_detect

TASKS = (
    ("reads", "Advert reading", "Read and score full job adverts", "Advert reading - bulk, runs daily; a cheap/fast model is fine"),
    ("browser_reads", "Browser advert reads", "Read adverts blocked from plain fetching", "Blocked adverts via the browser - needs Claude Code + Claude in Chrome"),
    ("cover_letters", "Cover letters", "Draft and review application letters", "Quality writing - use your best model"),
    ("interview_prep", "Interview prep", "Build grounded interview preparation packs", ""),
    ("cv_design", "CV design", "Design CV layouts, colours and typography", ""),
    ("insights_wording", "Insights wording", "Polish wording of evidence-based suggestions", ""),
    ("chat", "Chat", "The dashboard Ask AI panel", "The chat panel"),
    ("handoffs", "Apply / sweeps hand-offs", "Prepare applications and run dashboard hand-offs", "Apply / sweeps hand-offs"),
)
TASK_KEYS = tuple(row[0] for row in TASKS)
TASK_BY_KEY = {row[0]: row for row in TASKS}
ORDER = ("claude", "codex", "gemini", "antigravity", "ollama")
_ENV = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_spec(spec):
    """Return a normalized supported provider spec or raise ValueError."""
    if isinstance(spec, dict):
        if spec.get("provider") != "openai-compat":
            raise ValueError("provider objects must use provider='openai-compat'")
        model = str(spec.get("model") or "").strip()
        base_url = str(spec.get("base_url") or "").strip()
        api_key_env = str(spec.get("api_key_env") or "OPENAI_API_KEY").strip()
        parsed = urlparse(base_url)
        if not model:
            raise ValueError("openai-compat needs a model")
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("openai-compat needs an http(s) base_url")
        if not _ENV.fullmatch(api_key_env):
            raise ValueError("api_key_env must be an environment-variable name")
        return {"provider": "openai-compat", "model": model, "base_url": base_url.rstrip("/"),
                "api_key_env": api_key_env}
    if not isinstance(spec, str):
        raise ValueError("provider spec must be a provider name or openai-compat object")
    value = spec.strip()
    if value.startswith("{"):
        import json
        try:
            return validate_spec(json.loads(value))
        except (ValueError, TypeError) as exc:
            raise ValueError("openai-compat spec must be valid JSON") from exc
    if value in ("none", "off"):
        return "rules"
    if value in ("rules", "template", "claude", "codex", "gemini", "antigravity", "ollama"):
        return value
    if value.startswith("ollama:") and value[len("ollama:"):].strip():
        return "ollama:" + value[len("ollama:"):].strip()
    raise ValueError("spec must be claude|codex|gemini|antigravity|ollama[:model]|rules|template or openai-compat JSON")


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
        return "openai-compat"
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


def resolve(task, prefs=None):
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
    detected = first_detected(prefs=p)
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
        return ai_runner.get("openai-compat", model=spec["model"], base_url=spec["base_url"],
                             api_key_env=spec.get("api_key_env"))
    if spec.startswith("ollama:"):
        return ai_runner.get("ollama", model=spec.split(":", 1)[1])
    return ai_runner.get(spec)


def provider_for(task, prefs=None):
    """Build the resolved ``ai_runner`` provider; no-AI choices return None."""
    return provider_from_spec(resolve(task, prefs)[0])


def options(prefs=None, tools=None):
    """Dropdown specs: detected providers, Ollama models and configured gateway specs."""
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
        key = repr(normalized)
        if key in seen:
            return
        seen.add(key)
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
    ai = p.get("ai") if isinstance(p.get("ai"), dict) else {}
    configured = ai.get("providers") or []
    if isinstance(configured, dict):
        configured = list(configured.values())
    configured_specs = []
    for entry in configured if isinstance(configured, list) else []:
        if isinstance(entry, dict) and entry.get("provider") == "openai-compat":
            configured_specs.append(entry)
        elif isinstance(entry, dict):
            configured_specs.append({"provider": "openai-compat", "model": entry.get("model"),
                                     "base_url": entry.get("base_url"), "api_key_env": entry.get("api_key_env")})
        else:
            configured_specs.append(entry)
    for spec in configured_specs:
        add(spec)
    for spec in [ai.get("default"), *((ai.get("tasks") or {}).values() if isinstance(ai.get("tasks"), dict) else [])]:
        add(spec)
    for task in TASK_KEYS:
        try:
            add(resolve(task, p)[0])
        except ValueError:
            pass
    return out


def apply_config(prefs, default=None, tasks=None):
    """Purely validate and apply routing selections, returning (prefs, errors)."""
    new = copy.deepcopy(prefs or {})
    ai = new.setdefault("ai", {})
    errors = []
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
            for task, spec in tasks.items():
                if task not in TASK_KEYS:
                    errors.append("unknown task: " + str(task))
                    continue
                if spec in (None, "default", ""):
                    dest.pop(task, None)
                    continue
                try:
                    normalized = validate_spec(spec)
                    if normalized == ai.get("default"):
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


def routing_table(prefs=None):
    p = _prefs(prefs)
    rows = []
    for key, label, _description, note in TASKS:
        spec, why = resolve(key, p)
        rows.append({"task": key, "label": label, "spec": spec, "model": provider_name(spec),
                     "why": why, "recommended": note})
    return rows
