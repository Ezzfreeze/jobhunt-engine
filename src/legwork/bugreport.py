"""Bug reports the person reads, edits and submits themselves (schema ``legwork-bug/1``).

The engine assembles the report (environment, recent errors, failed runs, setup checks), redacts
it and leak-scans the finished Markdown. The person sees exactly that text. "Open GitHub issue"
builds a prefilled *issue form* URL on :data:`REPO` (field ids match
``.github/ISSUE_TEMPLATE/bug_report.yml``) for them to submit in their own browser. Legwork never
posts anything, holds no GitHub token and makes no network call here.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import secrets
import sys
import urllib.parse

from . import errlog, paths, redact

REPO = "Ezzfreeze/legwork-app"  # REPO-RENAME: update after repository rename
SCHEMA = "legwork-bug/1"
URL_CAP = 7500
PROSE = ("title", "summary", "steps", "expected", "actual", "assistant_summary")
UI_ONLY = ("markdown", "leaks", "leak_ok", "include_assistant_summary", "tainted", "_fixed_counts")
TAINT_CLIP = 500       # AI-written fields after the chat read untrusted text stay short
TAINT_NOTE = ("Drafted after your AI read a job advert or other untrusted text. Adverts can ask an AI to copy your "
              "details into a report - check every field before you share it.")
COMPONENTS = ("dashboard", "chat", "dispatch", "harvest", "scoring", "cv", "mcp", "automations", "setup")
FIELD_IDS = ("title", "version", "component", "summary", "steps", "expected", "actual", "environment", "error_log")
ERR_COMPONENT = {"dashboard": "app", "chat": "chat", "dispatch": "dispatch", "automations": "automation", "cv": "cv",
                 "mcp": "mcp", "harvest": "automation", "scoring": "app", "setup": "cli"}


def _clip(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def _install_kind() -> str:
    exe = sys.executable.lower()
    if "pipx" in exe:
        return "pipx"
    if os.path.exists(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "pyproject.toml")):
        return "source"
    return "venv" if sys.prefix != getattr(sys, "base_prefix", sys.prefix) else "system"


def _os() -> str:
    try:
        if sys.platform == "win32":
            build = int(platform.version().split(".")[-1])
            return f"Windows {'11' if build >= 22000 else platform.release()}"
        return f"{platform.system()} {platform.release()}"
    except Exception:
        return platform.system()


def environment(page: str = "", read_only: bool = False, ai: dict | None = None) -> dict:
    from . import __version__
    env = {"app_version": __version__, "install": _install_kind(), "python": platform.python_version(), "os": _os(),
           "page": page or "", "dashboard": "read-only" if read_only else "normal",
           "ai": ai or {"provider": None, "version": None, "mode": "help"}, "trust": "n/a", "dispatch": {}}
    try:
        from . import ai_session, dispatch
        key = dispatch.worker_key()
        if key == "claude":
            st = ai_session.trust_state("claude")
            env["trust"] = "ok" if st else ("needed" if st is False else "n/a")
        c = dispatch.conn()
        q = c.execute("SELECT sum(status='queued'), sum(status='doing') FROM agent_tasks").fetchone()
        env["dispatch"] = {"worker": key, "queued": q[0] or 0, "doing": q[1] or 0}
    except Exception:
        pass
    return env


def _prefs_shape() -> dict:
    """Whether each editable setting is set / list lengths - never the values."""
    try:
        from . import score
        p = score.load_prefs()
    except Exception:
        return {}
    out = {}
    for path in ("salary.floor", "salary.target", "salary.strong", "report.min_score_to_list",
                 "location.search_radius_miles", "location.remote_ok", "location.hybrid_ok"):
        a, b = path.split(".")
        out[path] = "set" if (p.get(a) or {}).get(b) is not None else "unset"
    for path in ("scoring.hard_exclude", "scoring.employer_exclude", "scoring.flag_not_exclude"):
        a, b = path.split(".")
        out[path] = len((p.get(a) or {}).get(b) or [])
    out["harvest.searches"] = len((p.get("harvest") or {}).get("searches") or [])
    out["tracks"] = len(p.get("tracks") or {})
    return out


def _errors(error_id: str | None, component: str) -> list[dict]:
    groups = errlog.recent(200)
    picked, seen = [], set()

    def take(g):
        if g["fingerprint"] in seen or len(picked) >= 10:
            return
        seen.add(g["fingerprint"])
        d = g["latest_record"]
        picked.append({"id": d["id"], "fingerprint": d["fingerprint"], "count": g["count"], "where": d.get("where"),
                       "exc_type": d.get("exc_type"), "message": d.get("message"), "frames": d.get("frames", [])[-6:],
                       "last_seen": g["last_seen"]})
    if error_id:
        rec = errlog.get(error_id)
        if rec:
            g = next((g for g in groups if g["fingerprint"] == rec["fingerprint"]), None)
            take(g or {"fingerprint": rec["fingerprint"], "count": 1, "last_seen": rec["ts"], "latest_record": rec})
    comp = ERR_COMPONENT.get(component)
    for g in groups:
        if g["latest_record"].get("component") == comp:
            take(g)
    for g in groups:
        take(g)
    return picked


def _runs() -> list[dict]:
    try:
        from . import automation
        rows = automation.conn().execute("SELECT automation, status, note, started_at FROM runs WHERE status IN "
                                         "('failed','error','warn') ORDER BY started_at DESC LIMIT 5").fetchall()
        return [{"automation": r["automation"], "status": r["status"], "note": _clip(r["note"], 160),
                 "at": r["started_at"]} for r in rows]
    except Exception:
        return []


def _doctor() -> list[dict]:
    try:
        from . import ops
        return [c for c in ops.doctor_checks(network=False)]
    except Exception:
        return []


def draft(user_text: str, expected: str = "", steps=None, error_id: str | None = None, component: str = "dashboard",
          severity: str = "major", title: str = "", include: dict | None = None, page: str = "",
          read_only: bool = False, ai: dict | None = None, assistant_summary: dict | None = None,
          actual: str = "", extra_redactions=None, tainted: bool = False) -> dict:
    """Assemble, redact and leak-scan a report. Returns the redacted report dict (with markdown).

    ``tainted``: written by an AI in a chat that read untrusted text. Its prose is clipped short and
    the assistant's summary is left out unless the person ticks it back in."""
    include = {"errors": True, "runs": True, "env": True, "assistant_summary": not tainted, **(include or {})}
    if tainted:
        user_text, expected, actual = (_clip(x, TAINT_CLIP) for x in (user_text, expected, actual))
    component = component if component in COMPONENTS else "dashboard"
    severity = severity if severity in ("blocker", "major", "minor") else "major"
    if isinstance(steps, str):
        steps = [s.strip(" -0123456789.)") for s in steps.splitlines() if s.strip()]
    steps = [_clip(s, 300) for s in (steps or [])][:10]
    summary = _clip(user_text, 4000)
    rid = f"BR-{dt.date.today():%Y%m%d}-{secrets.token_hex(2)}"
    rep = {"schema": SCHEMA, "id": rid, "created": dt.datetime.now().replace(microsecond=0).isoformat(),
           "title": _clip(title or f"[bug] {component}: {summary.splitlines()[0] if summary else 'problem'}", 100),
           "component": component, "severity": severity, "summary": summary, "steps": steps,
           "expected": _clip(expected, 2000), "actual": _clip(actual or summary, 2000),
           "env": environment(page, read_only, ai) if include["env"] else {},
           "errors": _errors(error_id, component) if include["errors"] else [],
           "recent_runs": _runs() if include["runs"] else [],
           "doctor": _doctor() if include["env"] else [],
           "prefs_shape": _prefs_shape() if include["env"] else {},
           "assistant_summary": assistant_summary or None,
           "include_assistant_summary": bool(assistant_summary and include["assistant_summary"]),
           "redactions": {}}
    if tainted:
        rep["tainted"] = True
    return finalise(rep, extra_redactions)


def finalise(rep: dict, extra_redactions=None) -> dict:
    """Redact every string, render Markdown, leak-scan it and record counts."""
    lit = redact.known_literals()
    r = redact.Redactor(lit, extra=list(extra_redactions or []))
    keep = {k: rep[k] for k in ("schema", "id", "created", "component", "severity") + UI_ONLY[3:] if k in rep}
    skip = set(keep) | {"redactions", "markdown", "leaks", "leak_ok"}
    # environment / errors / runs are redacted once at draft time; their counts are fixed then, so
    # re-checks (which re-send the person's prose each time) don't count the same thing twice
    clean = r.scrub_obj({k: v for k, v in rep.items() if k not in skip and k not in PROSE})
    fixed = dict(rep.get("_fixed_counts") or r.counts)
    prose = r.scrub_obj({k: rep[k] for k in PROSE if k in rep})
    clean.update(prose)
    clean.update(keep)
    clean["_fixed_counts"] = fixed
    hidden = dict(fixed)    # prose: count the placeholders now in it (stable however often it is re-checked)
    for m in redact.PLACEHOLDER_RE.finditer(json.dumps(prose, ensure_ascii=False)):
        kind = redact.KIND_COUNT.get(re.sub(r"_\d+$", "", m.group(0)[1:-1]), "other")
        hidden[kind] = hidden.get(kind, 0) + 1
    clean["redactions"] = hidden
    clean["markdown"] = to_markdown(clean)
    leaks = redact.leak_scan(clean["markdown"], lit, extra=list(extra_redactions or []))
    clean["leaks"] = leaks
    clean["leak_ok"] = not leaks
    return clean


def recheck(rep: dict, edited: dict | None = None, extra_redactions=None) -> dict:
    """Apply the person's edits (prose fields only), redact again and re-scan. The assistant's summary
    is kept on the draft either way; ``include_assistant_summary`` only decides whether it is shared."""
    rep = dict(rep)
    for k, v in (edited or {}).items():
        if k in ("title", "summary", "expected", "actual"):
            rep[k] = _clip(str(v), 4000)
        elif k == "steps":
            rep[k] = [_clip(s, 300) for s in (v if isinstance(v, list) else str(v).splitlines()) if str(s).strip()][:10]
        elif k == "include_assistant_summary":
            rep[k] = bool(v) and bool(rep.get("assistant_summary"))
    extra = [str(x)[:200] for x in (extra_redactions or [])][:20]
    return finalise(rep, extra)


def _env_table(env: dict) -> str:
    ai = env.get("ai") or {}
    rows = [("Legwork", f"{env.get('app_version')} ({env.get('install')})"),
            ("Python / OS", f"{env.get('python')} / {env.get('os')}"),
            ("AI", f"{ai.get('provider') or 'none'} {ai.get('version') or ''} ({ai.get('mode') or 'help'})".replace("  ", " ")),
            ("Page / dashboard", f"{env.get('page') or '-'} / {env.get('dashboard')}"),
            ("Folder trust", env.get("trust"))]
    return "| | |\n|---|---|\n" + "\n".join(f"| {a} | {b} |" for a, b in rows)


def error_json(rep: dict) -> str:
    body = {k: v for k, v in rep.items() if k not in UI_ONLY}
    if not rep.get("include_assistant_summary", True):
        body["assistant_summary"] = None
    return json.dumps(body, indent=1, ensure_ascii=False)


def to_markdown(rep: dict) -> str:
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(rep.get("steps") or [], 1)) or "_not given_"
    a = rep.get("assistant_summary") if rep.get("include_assistant_summary", True) else None
    asum = (f"\n### Assistant's summary (may be wrong)\n{a.get('text', '')} — suspected: {a.get('suspected_cause') or 'unknown'}"
            f" (confidence: {a.get('confidence') or 'low'})\n") if a else ""
    c = rep.get("redactions") or {}
    sub = (f"<sub>Redacted before you saw this: {c.get('email', 0)} emails · {c.get('path', 0)} paths · "
           f"{c.get('name', 0)} names · {c.get('secret', 0)} secrets (counts only). Report id {rep['id']}.</sub>")
    return (f"### Summary\n{rep.get('summary') or ''}\n\n### Steps to reproduce\n{steps}\n\n### Expected\n"
            f"{rep.get('expected') or '_not given_'}\n\n### What happened\n{rep.get('actual') or ''}\n\n### Environment\n"
            f"{_env_table(rep.get('env') or {})}\n{asum}\n### Error log\n```json\n{error_json(rep)}\n```\n\n{sub}\n")


def _compact_issue_log(rep: dict) -> str:
    """Keep useful evidence in the URL when the full local report exceeds URL_CAP."""
    errors = []
    for item in (rep.get("errors") or [])[-5:]:
        errors.append({key: item.get(key) for key in ("id", "where", "exc_type") if item.get(key)})
        if item.get("message"):
            errors[-1]["message"] = _clip(str(item["message"]), 180)
    doctor = [{"check": row.get("check"), "level": row.get("level"), "msg": _clip(str(row.get("msg") or ""), 100)}
              for row in (rep.get("doctor") or []) if row.get("level") in ("warn", "fail")][:5]
    return json.dumps({"schema": rep.get("schema"), "id": rep.get("id"), "errors": errors,
                       "doctor": doctor, "redactions": rep.get("redactions") or {}}, separators=(",", ":"))


def issue_url(rep: dict) -> tuple[str, bool]:
    """(url, fits). Over URL_CAP the long fields are replaced by a 'paste from clipboard' note."""
    env = rep.get("env") or {}
    base = f"https://github.com/{REPO}/issues/new?template=bug_report.yml"
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(rep.get("steps") or [], 1))
    fields = {"title": rep.get("title") or "[bug] ", "version": env.get("app_version") or "",
              "component": rep.get("component") or "dashboard", "summary": rep.get("summary") or "",
              "steps": steps, "expected": rep.get("expected") or "", "actual": rep.get("actual") or "",
              "environment": _env_table(env) if env else "", "error_log": error_json(rep)}
    enc = lambda f: base + "".join("&" + k + "=" + urllib.parse.quote(str(v), safe="") for k, v in f.items() if v != "")
    url = enc(fields)
    if len(url) <= URL_CAP:
        return url, True
    fields["error_log"] = _compact_issue_log(rep)
    url = enc(fields)
    if len(url) <= URL_CAP:
        return url, True
    short = {k: fields[k] for k in ("title", "summary", "component", "version")}
    short["summary"] = _clip(short["summary"], 1500)
    short["error_log"] = f"Full report is on your clipboard - paste it here (report id {rep['id']})"
    return enc(short), False


def save(rep: dict) -> dict:
    d = paths.bug_reports_dir()
    md, js = d / f"{rep['id']}.md", d / f"{rep['id']}.json"
    md.write_text(rep["markdown"], encoding="utf-8")
    js.write_text(error_json(rep), encoding="utf-8")
    return {"markdown": str(md), "json": str(js)}
