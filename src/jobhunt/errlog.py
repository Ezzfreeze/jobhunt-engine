"""One structured, local, append-only error log: ``data/logs/errors.jsonl`` (schema ``jobhunt-err/1``).

The dashboard server, the MCP child, the CLI, dispatch, automations, chat providers and the browser
(``POST /clientlog``) all write here. Each line is redacted before it is written (``redact.scrub``),
stays under 8 KB and is written with a single ``write()``, so several processes can append safely.
A writer logs a given fingerprint at most once per 60 s and carries the skipped count in
``suppressed``. Readers (:func:`recent`) group lines by fingerprint. Nothing here ever leaves the
computer: errors only travel inside a bug report the person reads and submits themselves.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
import traceback

from . import paths

SCHEMA = "jobhunt-err/1"
THROTTLE_S = 60
MAX_BYTES = 1_000_000
KEEP = 3
COMPONENTS = ("app", "chat", "dispatch", "automation", "cv", "ai_runner", "mcp", "cli", "client")
KINDS = ("exception", "failed_run", "failed_task", "provider_error", "timeout", "client_error", "warning")

_lock = threading.Lock()
_last: dict[str, tuple[float, str]] = {}   # fingerprint -> (time written, id of the line written)
_skipped: dict[str, int] = {}
_rotator = {"on": False}       # only the dashboard server rotates (one writer that owns the file)
_installed = {"on": False}


def _version() -> str:
    try:
        from . import __version__
        return __version__
    except Exception:
        return "?"


def _frames(exc) -> list[dict]:
    if exc is None or exc.__traceback__ is None:
        return []
    out = []
    pkg = os.path.dirname(os.path.abspath(__file__))
    for fs in traceback.extract_tb(exc.__traceback__)[-12:]:
        f = os.path.abspath(fs.filename)
        if f.lower().startswith(pkg.lower()):
            out.append({"file": "jobhunt/" + os.path.relpath(f, pkg).replace("\\", "/"), "line": fs.lineno,
                        "func": fs.name})
        else:
            out.append({"file": "<external>", "func": fs.name})
    return out


def fingerprint(exc_type: str, where: str, frames: list[dict], msg: str = "") -> str:
    """Same bug -> same fingerprint. With no stack frames to tell errors apart, the (normalised) start
    of the message is part of it, so different provider failures stay separate lines."""
    w = re.sub(r"#\d+|[0-9a-f]{8,}|\d+", "", where or "")
    top = [f"{f['file']}:{f.get('func')}" for f in frames if f.get("file", "").startswith("jobhunt/")][-3:]
    m = "" if top else _msg_key(msg)
    return hashlib.sha1(f"{exc_type}|{w}|{'|'.join(top)}|{m}".encode()).hexdigest()[:10]


def _msg_key(msg) -> str:
    """A short, data-free key for a message: its leading ``code:`` or its first three plain words."""
    t = str(msg or "")
    m = re.match(r"\s*([a-z][a-z_]{2,40}):", t)
    if m:
        return m.group(1)
    return " ".join(re.findall(r"[a-z]{2,}", t.lower())[:3])


def _new_id() -> str:
    return "E-" + secrets.token_hex(3)


def _clip(s, n):
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[:n - 1] + "…"


def record(component: str, kind: str, msg, exc: BaseException | None = None, ctx: dict | None = None,
           where: str = "") -> str:
    """Write one redacted error line; returns its id (``E-xxxxxx``). Never raises."""
    try:
        from . import redact
        component = component if component in COMPONENTS else "app"
        kind = kind if kind in KINDS else "exception"
        frames = _frames(exc)
        exc_type = type(exc).__name__ if exc is not None else (kind if kind != "exception" else "Error")
        where = where or f"{component}"
        fp = fingerprint(exc_type, where, frames, msg if msg else (str(exc) if exc else ""))
        eid = _new_id()
        now = time.time()
        with _lock:
            prev = _last.get(fp)
            if prev and now - prev[0] < THROTTLE_S:
                _skipped[fp] = _skipped.get(fp, 0) + 1
                return prev[1]          # the line that IS in the log, so errlog.get() finds it
            _last[fp] = (now, eid)
            suppressed = _skipped.pop(fp, 0)
        lit = redact.known_literals()
        r = redact.Redactor(lit)
        c = {}
        for k, v in (ctx or {}).items():
            if v is None:
                continue
            c[k] = _clip(r.scrub(v), 2000) if isinstance(v, str) else v
        line = {"schema": SCHEMA, "id": eid, "ts": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "version": _version(), "component": component, "kind": kind, "where": _clip(r.scrub(where), 120),
                "exc_type": exc_type, "message": _clip(r.scrub(msg if msg else (str(exc) if exc else "")), 500),
                "frames": frames, "ctx": c, "fingerprint": fp, "suppressed": suppressed}
        data = json.dumps(line, ensure_ascii=False)
        while len(data.encode("utf-8")) > 8000 and (line["frames"] or line["ctx"].get("stderr_tail")):
            if line["ctx"].get("stderr_tail"):
                line["ctx"]["stderr_tail"] = line["ctx"]["stderr_tail"][: len(line["ctx"]["stderr_tail"]) // 2]
            else:
                line["frames"] = line["frames"][1:]
            data = json.dumps(line, ensure_ascii=False)
        path = paths.errors_log()
        if _rotator["on"]:
            _rotate(path)
        _append(path, (data + "\n").encode("utf-8"))
        return eid
    except Exception:
        return "E-000000"


def _append(path, blob: bytes):
    """One write() per line. POSIX O_APPEND is atomic across processes; on Windows the C runtime only
    emulates it (seek, then write), so writers take a byte-range lock on a side file first."""
    if os.name != "nt":
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, blob)
        finally:
            os.close(fd)
        return
    import msvcrt
    lk = os.open(str(path) + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        for attempt in range(200):
            try:
                msvcrt.locking(lk, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.005)
        else:
            raise OSError("error log is locked")
        try:
            fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
            try:
                os.lseek(fd, 0, os.SEEK_END)
                os.write(fd, blob)
            finally:
                os.close(fd)
        finally:
            os.lseek(lk, 0, os.SEEK_SET)
            msvcrt.locking(lk, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(lk)


def _rotate(path):
    try:
        if path.exists() and path.stat().st_size > MAX_BYTES:
            with _lock:
                for i in range(KEEP - 1, 0, -1):
                    src = path.with_name(f"{path.name}.{i}")
                    if src.exists():
                        os.replace(src, path.with_name(f"{path.name}.{i + 1}"))
                os.replace(path, path.with_name(f"{path.name}.1"))
                old = path.with_name(f"{path.name}.{KEEP + 1}")
                if old.exists():
                    old.unlink()
    except OSError:
        pass


def lines(limit_files: int = KEEP + 1) -> list[dict]:
    """Every parseable line, oldest first (rotated files included)."""
    p = paths.errors_log()
    files = [p.with_name(f"{p.name}.{i}") for i in range(limit_files, 0, -1)] + [p]
    out = []
    for f in files:
        if not f.exists():
            continue
        for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("schema") == SCHEMA:
                out.append(d)
    return out


def get(error_id: str) -> dict | None:
    return next((d for d in reversed(lines()) if d.get("id") == error_id), None)


def recent(limit: int = 20, component: str | None = None) -> list[dict]:
    """Errors grouped by fingerprint, newest first: {fingerprint, count, first_seen, last_seen, latest_record}."""
    groups: dict[str, dict] = {}
    for d in lines():
        if component and d.get("component") != component:
            continue
        g = groups.setdefault(d["fingerprint"], {"fingerprint": d["fingerprint"], "count": 0, "first_seen": d["ts"],
                                                 "last_seen": d["ts"], "latest_record": d})
        g["count"] += 1 + int(d.get("suppressed") or 0)
        g["last_seen"] = d["ts"]
        g["latest_record"] = d
    return sorted(groups.values(), key=lambda g: g["last_seen"], reverse=True)[:limit]


# ------------------------------------------------------------------ hooks
class _Handler(logging.Handler):
    def emit(self, rec):
        if getattr(rec, "_jh_errlog", False):
            return
        exc = rec.exc_info[1] if rec.exc_info else None
        record("app", "exception" if exc else "warning", rec.getMessage(), exc, where=f"log:{rec.name}")


def install(rotate: bool = False) -> None:
    """Route jobhunt WARNINGs, uncaught exceptions and thread crashes into the error log."""
    if rotate:
        _rotator["on"] = True
    if _installed["on"]:
        return
    _installed["on"] = True
    lg = logging.getLogger("jobhunt")
    h = _Handler(level=logging.WARNING)
    lg.addHandler(h)
    prev = sys.excepthook

    def hook(t, v, tb):
        if not issubclass(t, KeyboardInterrupt):
            record("cli", "exception", str(v), v, where="uncaught")
        prev(t, v, tb)
    sys.excepthook = hook
    prev_t = threading.excepthook

    def thook(args):
        if args.exc_type is not SystemExit:
            record("app", "exception", str(args.exc_value), args.exc_value,
                   where=f"thread:{getattr(args.thread, 'name', '?')}")
        prev_t(args)
    threading.excepthook = thook
