"""Changes the chat assistant suggests, applied only when the person clicks Apply.

Kinds: ``settings`` (a diff against an allowlist of preferences), ``apply_handoff`` (queue the
normal Apply hand-off for one job), ``automation`` (pause / resume / run rescore) and
``bug_report`` (a card only - nothing is applied). The ops stay on the server; the browser only
ever sends ``{proposal_id, decision}``.

Safety: pending proposals expire after 30 min; apply re-validates and refuses when the preferences
changed since (hash check); every write is backed up first and can be undone for 24 h while
nothing else has changed. In a *tainted* turn (the AI read an advert or other untrusted text)
risky ops are refused outright and every card carries a provenance note.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import re
import secrets
import threading

from . import chat_store, paths

EXPIRY_MIN = 30
UNDO_HOURS = 24
MAX_OPS = 8
MAX_ADDS = 10
MAX_PENDING = 5
TAINT_NOTE = ("Suggested after reading a job advert. Adverts can contain text aimed at AI. "
              "Check this is what you asked for.")
NEW_CHAT = "start a New chat (the ⋯ menu) and ask again if you meant it"
WORD_RE = re.compile(r"^[\w &'.\-]{2,60}$")

# path -> (ops, type, bounds, label)
EDITABLE = {
    "salary.floor": ("set", int, (0, 500000), "Pay floor"),
    "salary.target": ("set", int, (0, 500000), "Target pay"),
    "salary.strong": ("set", int, (0, 500000), "Strong pay"),
    "report.min_score_to_list": ("set", int, (0, 100), "Board bar"),
    "scoring.hard_exclude": ("list", str, (2, 40, 50), "Hide jobs mentioning"),
    "scoring.employer_exclude": ("list", str, (2, 40, 50), "Hide employers"),
    "scoring.flag_not_exclude": ("list", str, (2, 40, 50), "Flag but keep"),
    "location.search_radius_miles": ("set", int, (0, 200), "Search radius"),
    "location.remote_ok": ("set", bool, None, "Remote OK"),
    "location.hybrid_ok": ("set", bool, None, "Hybrid OK"),
}
REFUSE_COPY = {
    "candidate": "Your CV facts are edited in profile/cv_content.json or with `jobhunt init`, not from chat.",
    "ai": "Which AI Legwork uses is changed with `jobhunt setup`, not from chat.",
    "harvest": "Saved searches are edited in profile/preferences.json (harvest.searches), not from chat.",
    "likelihood": "Your skills are facts from your CV - edit cv_content.json, not from chat.",
    "sources": "API keys are never changed from chat.",
}


class ProposalError(ValueError):
    pass


def now():
    return dt.datetime.now().replace(microsecond=0)


def prefs_raw() -> dict:
    from . import score
    return score.load_prefs()


def prefs_hash() -> str:
    p = paths.prefs_path()
    data = p.read_bytes() if p.exists() else b""
    return hashlib.sha256(data).hexdigest()


def _get(prefs, path):
    cur = prefs
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def _set(prefs, path, value):
    keys = path.split(".")
    cur = prefs
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value


def _spec(path, prefs):
    if path in EDITABLE:
        return EDITABLE[path]
    m = re.fullmatch(r"tracks\.([A-Za-z0-9_\-]+)\.titles", path or "")
    if m and m.group(1) in (prefs.get("tracks") or {}):
        label = (prefs["tracks"][m.group(1)].get("label") or m.group(1)).split(" (")[0]
        return ("list", str, (2, 60, 30), f"{label} titles")
    return None


def _refuse_why(path):
    top = (path or "").split(".")[0]
    if path and path.startswith("scoring.weights"):
        return "Scoring weights are not changed from chat."
    return REFUSE_COPY.get(top, "That setting can't be changed from chat. Edit profile/preferences.json, or ask about it.")


def validate(ops, prefs, tainted=False) -> tuple[list, list, list]:
    """-> (accepted ops, diff rows, refused rows). Raises ProposalError only for a malformed request."""
    if not isinstance(ops, list) or not ops:
        raise ProposalError("ops must be a non-empty list")
    if len(ops) > MAX_OPS:
        raise ProposalError(f"at most {MAX_OPS} changes per proposal")
    work = copy.deepcopy(prefs)
    ok, diff, refused, adds = [], [], [], 0
    for op in ops:
        if not isinstance(op, dict) or set(op) - {"op", "path", "value"}:
            raise ProposalError("each op is {op, path, value}")
        kind, path, val = op.get("op"), str(op.get("path") or ""), op.get("value")
        spec = _spec(path, prefs)
        if not spec:
            refused.append({"path": path, "why": _refuse_why(path)})
            continue
        mode, typ, bounds, label = spec
        if mode == "set":
            if kind != "set":
                refused.append({"path": path, "why": f"{label} can only be set."})
                continue
            if typ is bool:
                if not isinstance(val, bool):
                    refused.append({"path": path, "why": f"{label} must be true or false."})
                    continue
            else:
                if isinstance(val, bool) or not isinstance(val, (int, float)) or int(val) != val:
                    refused.append({"path": path, "why": f"{label} must be a whole number."})
                    continue
                val = int(val)
                if not bounds[0] <= val <= bounds[1]:
                    refused.append({"path": path, "why": f"{label} must be between {bounds[0]:,} and {bounds[1]:,}."})
                    continue
            before = _get(work, path)
            _set(work, path, val)
            ok.append({"op": "set", "path": path, "value": val})
            diff.append({"path": path, "label": label, "before": before, "after": val, "kind": "set"})
        else:
            if kind not in ("add", "remove"):
                refused.append({"path": path, "why": f"{label} is a list - add or remove one entry at a time."})
                continue
            if not isinstance(val, str):
                refused.append({"path": path, "why": f"{label} entries are short text."})
                continue
            v = val.strip().lower()
            lo, hi, cap = bounds
            if not (lo <= len(v) <= hi) or not WORD_RE.match(v):
                refused.append({"path": path, "why": f"'{val[:40]}' isn't a valid entry ({lo}-{hi} letters, numbers, spaces)."})
                continue
            if tainted and kind == "remove" and path in ("scoring.hard_exclude", "scoring.employer_exclude"):
                refused.append({"path": path, "why": "Removing a filter in a chat that has read an advert is blocked - "
                                                     + NEW_CHAT + "."})
                continue
            lst = list(_get(work, path) or [])
            if kind == "add":
                if v in lst:
                    refused.append({"path": path, "why": f"'{v}' is already there."})
                    continue
                if len(lst) >= cap:
                    refused.append({"path": path, "why": f"{label} already has {cap} entries."})
                    continue
                adds += 1
                if adds > MAX_ADDS:
                    refused.append({"path": path, "why": f"At most {MAX_ADDS} additions per proposal."})
                    continue
                lst.append(v)
                diff.append({"path": path, "label": label, "before": None, "after": v, "kind": "add"})
            else:
                if v not in lst:
                    refused.append({"path": path, "why": f"'{v}' isn't in {label}."})
                    continue
                lst.remove(v)
                diff.append({"path": path, "label": label, "before": v, "after": None, "kind": "remove"})
            _set(work, path, lst)
            ok.append({"op": kind, "path": path, "value": v})
    sal = work.get("salary") or {}
    f, t, s = sal.get("floor"), sal.get("target"), sal.get("strong")
    if any(d["path"].startswith("salary.") for d in diff):
        vals = [x for x in (f, t, s) if x is not None]
        if vals != sorted(vals):
            bad = [d for d in diff if d["path"].startswith("salary.")]
            for d in bad:
                refused.append({"path": d["path"], "why": "Pay must stay floor ≤ target ≤ strong."})
            ok = [o for o in ok if not o["path"].startswith("salary.")]
            diff = [d for d in diff if not d["path"].startswith("salary.")]
    return ok, diff, refused


def apply_ops(prefs: dict, ops: list) -> tuple[dict, list]:
    """New prefs and the inverse ops."""
    new = copy.deepcopy(prefs)
    inverse = []
    for op in ops:
        if op["op"] == "set":
            inverse.insert(0, {"op": "set", "path": op["path"], "value": _get(new, op["path"])})
            _set(new, op["path"], op["value"])
        else:
            lst = list(_get(new, op["path"]) or [])
            if op["op"] == "add" and op["value"] not in lst:
                lst.append(op["value"])
                inverse.insert(0, {"op": "remove", "path": op["path"], "value": op["value"]})
            elif op["op"] == "remove" and op["value"] in lst:
                lst.remove(op["value"])
                inverse.insert(0, {"op": "add", "path": op["path"], "value": op["value"]})
            _set(new, op["path"], lst)
    return new, inverse


# ------------------------------------------------------------------ create
def _title(diff):
    if len(diff) == 1:
        d = diff[0]
        if d["kind"] == "set":
            v = f"£{d['after']:,}" if d["path"].startswith("salary.") else d["after"]
            return f"Change {d['label'].lower()} to {v}"
        return f"{'Add' if d['kind'] == 'add' else 'Remove'} '{d['after'] or d['before']}' {'to' if d['kind'] == 'add' else 'from'} {d['label'].lower()}"
    return f"Change {len(diff)} settings"


def _insert(c, conv_id, turn_id, kind, ops, preview, reason, tainted, inverse=None):
    pending = c.execute("SELECT id FROM proposals WHERE status='pending' ORDER BY created_at").fetchall()
    for r in pending[:max(0, len(pending) - MAX_PENDING + 1)]:
        c.execute("UPDATE proposals SET status='expired', decided_at=? WHERE id=?", (now().isoformat(), r["id"]))
    pid = "p_" + secrets.token_hex(6)
    c.execute("INSERT INTO proposals (id, conv_id, turn_id, kind, ops_json, inverse_json, preview_json, reason, tainted, "
              "prefs_hash_before, prefs_hash_after, status, created_at, expires_at, decided_at) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (pid, conv_id, turn_id, kind, json.dumps(ops), json.dumps(inverse) if inverse else None,
               json.dumps(preview), (reason or "")[:300], 1 if tainted else 0, prefs_hash(), None, "pending",
               now().isoformat(), (now() + dt.timedelta(minutes=EXPIRY_MIN)).isoformat(), None))
    c.commit()
    return pid


def create_settings(c, conv_id, turn_id, ops, reason, tainted=False) -> dict:
    prefs = prefs_raw()
    ok, diff, refused = validate(ops, prefs, tainted)
    if not ok:
        return {"error": "nothing to change", "refused": refused}
    preview = {"title": _title(diff), "diff": diff, "refused": refused}
    pid = _insert(c, conv_id, turn_id, "settings", ok, preview, reason, tainted)
    return {"proposal_id": pid, "refused": refused}


def create_handoff(c, conv_id, turn_id, job_id, reason, tainted=False) -> dict:
    if tainted:
        return {"error": "Preparing an application in a chat that has read an advert is blocked. "
                         "Ask the person to " + NEW_CHAT + "."}
    from . import db as dbmod
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", str(job_id or "")):
        return {"error": "bad job_id"}
    jc = dbmod.init_db()
    r = jc.execute("SELECT title, company FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not r:
        return {"error": f"no job {job_id!r}"}
    if jc.execute("SELECT 1 FROM applications WHERE job_id=?", (job_id,)).fetchone():
        return {"error": "there is already an application for this job"}
    preview = {"title": f"Prepare application: {r['title']} @ {r['company']}",
               "detail": "Your AI prepares it in Chrome and stops before Submit; you press Submit."}
    return {"proposal_id": _insert(c, conv_id, turn_id, "apply_handoff", {"job_id": job_id}, preview, reason, False)}


def create_automation(c, conv_id, turn_id, automation_key, action, reason, tainted=False) -> dict:
    from . import automation
    if automation_key not in automation.BY_KEY:
        return {"error": f"unknown automation {automation_key!r}"}
    if action not in ("pause", "resume", "run_rescore"):
        return {"error": "action must be pause, resume or run_rescore"}
    if action == "run_rescore" and automation_key != "daily_scan":
        return {"error": "only the daily scan can be re-run from chat (as a rescore, no harvest)"}
    if tainted and action == "pause":
        return {"error": "Pausing an automation in a chat that has read untrusted text is blocked. "
                         "Ask the person to " + NEW_CHAT + "."}
    name = automation.BY_KEY[automation_key][1]
    title = {"pause": f"Pause {name}", "resume": f"Resume {name}", "run_rescore": "Re-score the board now"}[action]
    return {"proposal_id": _insert(c, conv_id, turn_id, "automation", {"automation": automation_key, "action": action},
                                   {"title": title}, reason, tainted)}


def create_review(c, conv_id, turn_id, args: dict, tainted=True) -> dict:
    """A likelihood read the AI wants to store, as a card (used whenever the chat has read advert text,
    which can ask an AI to 'record likelihood 100')."""
    from . import db as dbmod
    job_id = str(args.get("job_id") or "")
    r = dbmod.init_db().execute("SELECT title, company FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not r:
        return {"error": f"no job {job_id!r}"}
    n = int(args["likelihood"])
    ops = {k: args.get(k) for k in ("job_id", "likelihood", "reason", "haves", "gaps")}
    bits = [f"Chance of landing it: {n}% likely · Ranking factors in the role's why breakdown"]
    if args.get("haves"):
        bits.append("Matches: " + ", ".join(args["haves"][:6]))
    if args.get("gaps"):
        bits.append("Gaps: " + ", ".join(args["gaps"][:6]))
    preview = {"title": f"Save the AI's read of {r['title']} @ {r['company']}", "detail": " · ".join(bits)}
    return {"proposal_id": _insert(c, conv_id, turn_id, "review", ops, preview, args.get("reason", ""), tainted),
            "note": "Saved as a card: the person applies it."}


def create_bug_card(c, conv_id, turn_id, report_id, title, tainted=False) -> dict:
    return {"proposal_id": _insert(c, conv_id, turn_id, "bug_report", {"report_id": report_id},
                                   {"title": title, "report_id": report_id}, "", tainted)}


# ------------------------------------------------------------------ read
def _expire(c):
    c.execute("UPDATE proposals SET status='expired' WHERE status='pending' AND expires_at<?", (now().isoformat(),))
    c.commit()


def public(row) -> dict:
    """The browser view of a proposal: no ops, just the diff."""
    d = dict(row)
    pv = json.loads(d.get("preview_json") or "{}")
    undo_until = None
    if d["status"] == "applied" and d.get("decided_at") and d["kind"] in ("settings",):
        undo_until = (dt.datetime.fromisoformat(d["decided_at"]) + dt.timedelta(hours=UNDO_HOURS)).isoformat()
    return {"id": d["id"], "turn_id": d.get("turn_id"), "kind": d["kind"], "title": pv.get("title"), "reason": d.get("reason") or "",
            "diff": pv.get("diff", []), "refused": pv.get("refused", []), "detail": pv.get("detail"),
            "report_id": pv.get("report_id"), "impact": pv.get("impact"),
            "tainted": bool(d["tainted"]), "taint_note": TAINT_NOTE if d["tainted"] else None,
            "status": d["status"], "expires_at": d["expires_at"], "decided_at": d.get("decided_at"),
            "undo_until": undo_until}


def get(c, pid):
    _expire(c)
    r = c.execute("SELECT * FROM proposals WHERE id=?", (pid,)).fetchone()
    return r


def listing(c, conv_id=None) -> list[dict]:
    _expire(c)
    cut = (now() - dt.timedelta(hours=UNDO_HOURS)).isoformat()
    q = "SELECT * FROM proposals WHERE (status='pending' OR (status='applied' AND decided_at>=?))"
    args = [cut]
    if conv_id:
        q += " AND conv_id=?"
        args.append(conv_id)
    return [public(r) for r in c.execute(q + " ORDER BY created_at", args)]


# ------------------------------------------------------------------ impact preview
def board_ids(prefs) -> set:
    """Job ids that would be on the board under `prefs` (scored in memory, nothing written)."""
    from . import db as dbmod, score, rescore_db
    from .tools import HIDDEN_STATUSES
    jc = dbmod.init_db()
    reviews = {}
    try:
        for r in rescore_db.conn().execute("SELECT job_id, likelihood FROM reviews"):
            reviews[r["job_id"]] = r["likelihood"]
    except Exception:
        pass
    bar = (prefs.get("report") or {}).get("min_score_to_list", 45)
    out = set()
    for r in jc.execute("SELECT * FROM jobs WHERE duplicate_of IS NULL AND coalesce(status,'new') NOT IN (%s)" % ",".join("?" * len(HIDDEN_STATUSES)),
                        HIDDEN_STATUSES):
        j = dict(r)
        if j["job_id"] in reviews:
            j["likelihood_override"] = reviews[j["job_id"]]
        s = score.score_job(j, prefs)
        if not s["excluded"] and s["score"] >= bar:
            out.add(j["job_id"])
    return out


def impact(pid) -> dict | None:
    """Before/after board counts for a pending settings proposal (stored on the proposal)."""
    c = chat_store.conn()
    r = c.execute("SELECT * FROM proposals WHERE id=?", (pid,)).fetchone()
    if not r or r["kind"] != "settings":
        return None
    prefs = prefs_raw()
    new, _ = apply_ops(prefs, json.loads(r["ops_json"]))
    before, after = board_ids(prefs), board_ids(new)
    from . import db as dbmod
    jc = dbmod.init_db()

    def names(ids):
        out = []
        for jid in list(ids)[:3]:
            row = jc.execute("SELECT title, company FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if row:
                out.append(f"{row['title']} @ {row['company']}")
        return out
    res = {"board_before": len(before), "board_after": len(after), "newly_shown": names(after - before),
           "newly_hidden": names(before - after)}
    pv = json.loads(r["preview_json"] or "{}")
    pv["impact"] = res
    c.execute("UPDATE proposals SET preview_json=? WHERE id=?", (json.dumps(pv), pid))
    c.commit()
    return res


# ------------------------------------------------------------------ decide
def _rescore_async():
    def run():
        try:
            from . import tools
            tools.run_pipeline(harvest=False)
        except Exception as e:
            from . import errlog
            errlog.record("chat", "exception", f"rescore after apply failed: {e}", e, where="chat:apply_rescore")
    threading.Thread(target=run, daemon=True).start()


def _runlog(note):
    try:
        from . import automation
        automation.log_run(automation.conn(), "assistant", 1, None, note[:160], "ok", "chat → you")
    except Exception:
        pass


def decide(c, pid, decision, read_only=False, rescore=True) -> tuple[int, dict]:
    """(http status, body). Uses only the server's stored ops."""
    if decision not in ("apply", "dismiss", "undo"):
        return 400, {"ok": False, "error": "bad decision"}
    r = get(c, pid)
    if not r:
        return 404, {"ok": False, "error": "no such proposal"}
    if decision == "dismiss":
        if r["status"] != "pending":
            return 409, {"ok": False, "error": r["status"], "proposal": public(r)}
        c.execute("UPDATE proposals SET status='dismissed', decided_at=? WHERE id=?", (now().isoformat(), pid))
        c.commit()
        chat_store.audit(c, "dismiss", pid, "ok")
        return 200, {"ok": True, "proposal": public(get(c, pid))}
    if read_only:
        return 409, {"ok": False, "error": "read_only",
                     "message": "Read-only dashboard - apply from the main one."}
    if r["kind"] == "bug_report":
        return 409, {"ok": False, "error": "bug reports are opened, not applied"}
    if decision == "undo":
        return _undo(c, r, rescore)
    if r["status"] != "pending":
        return 409, {"ok": False, "error": r["status"], "proposal": public(r)}
    effect = {}
    if r["kind"] == "settings":
        from . import tools
        with tools.prefs_lock():
            if prefs_hash() != r["prefs_hash_before"]:
                c.execute("UPDATE proposals SET status='stale', decided_at=? WHERE id=?", (now().isoformat(), pid))
                c.commit()
                chat_store.audit(c, "apply", pid, "stale")
                return 409, {"ok": False, "error": "stale", "message": "Your settings changed since; ask again.",
                             "proposal": public(get(c, pid))}
            prefs = prefs_raw()
            ops, _, refused = validate(json.loads(r["ops_json"]), prefs, bool(r["tainted"]))
            if not ops:
                return 409, {"ok": False, "error": "invalid", "refused": refused}
            before = len(board_ids(prefs)) if not rescore else None
            new, inverse = apply_ops(prefs, ops)
            tools.write_prefs_atomic(new)
            after_hash = prefs_hash()
        c.execute("UPDATE proposals SET status='applied', decided_at=?, inverse_json=?, prefs_hash_after=? WHERE id=?",
                  (now().isoformat(), json.dumps(inverse), after_hash, pid))
        c.commit()
        pv = json.loads(r["preview_json"] or "{}")
        effect = pv.get("impact") or ({"board_before": before} if before is not None else {})
        if rescore:
            _rescore_async()
        _runlog(f"Applied: {pv.get('title')} (backup saved)")
    elif r["kind"] == "apply_handoff":
        from . import db as dbmod, dispatch
        job_id = json.loads(r["ops_json"])["job_id"]
        tid = dbmod.enqueue_task(dbmod.init_db(), job_id, "apply")
        dispatch.kick_async()
        effect = {"task_id": tid}
        c.execute("UPDATE proposals SET status='applied', decided_at=? WHERE id=?", (now().isoformat(), pid))
        c.commit()
        _runlog(f"Apply hand-off queued for {job_id}")
    elif r["kind"] == "review":
        from . import tools
        o = json.loads(r["ops_json"])
        res = tools.record_review(o["job_id"], o["likelihood"], o.get("reason") or "", o.get("haves"), o.get("gaps"))
        if "error" in res:
            return 409, {"ok": False, "error": res["error"]}
        effect = res
        c.execute("UPDATE proposals SET status='applied', decided_at=? WHERE id=?", (now().isoformat(), pid))
        c.commit()
        _runlog(f"Saved AI read for {o['job_id']}: {o['likelihood']}/100")
    elif r["kind"] == "automation":
        from . import automation
        o = json.loads(r["ops_json"])
        if o["action"] == "run_rescore":
            if rescore:
                _rescore_async()
            res = {"ok": True}
        else:
            res = automation.set_enabled(o["automation"], o["action"] == "resume")
        if not res.get("ok"):
            return 409, {"ok": False, "error": res.get("error") or "failed"}
        c.execute("UPDATE proposals SET status='applied', decided_at=? WHERE id=?", (now().isoformat(), pid))
        c.commit()
        _runlog(f"{o['action']} {o['automation']}")
    chat_store.audit(c, "apply", pid, "ok")
    return 200, {"ok": True, "proposal": public(get(c, pid)), "effect": effect}


def _undo(c, r, rescore=True):
    if r["status"] != "applied" or r["kind"] != "settings":
        return 409, {"ok": False, "error": "only applied settings changes can be undone"}
    if now() - dt.datetime.fromisoformat(r["decided_at"]) > dt.timedelta(hours=UNDO_HOURS):
        return 409, {"ok": False, "error": "expired", "message": "Undo is only kept for 24 hours."}
    from . import tools
    with tools.prefs_lock():
        if prefs_hash() != r["prefs_hash_after"]:
            return 409, {"ok": False, "error": "stale",
                         "message": "Settings changed again since - undo it by hand (a backup is in profile/backups)."}
        new, _ = apply_ops(prefs_raw(), json.loads(r["inverse_json"] or "[]"))
        tools.write_prefs_atomic(new)
    c.execute("UPDATE proposals SET status='undone', decided_at=? WHERE id=?", (now().isoformat(), r["id"]))
    c.commit()
    chat_store.audit(c, "undo", r["id"], "ok")
    if rescore:
        _rescore_async()
    _runlog(f"Undid: {json.loads(r['preview_json'] or '{}').get('title')}")
    return 200, {"ok": True, "proposal": public(get(c, r["id"]))}
