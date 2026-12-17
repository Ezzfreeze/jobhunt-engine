"""Profile: keep a person's CV facts, interview answers and settings current after setup.

Everything here is pure-ish logic shared by the dashboard Profile page and the `legwork profile`
CLI. The rules:

* Nothing is silently overwritten. A new CV produces a **diff** against the current facts; the person
  ticks which changes to keep (additions ticked by default, removals unticked).
* Every save first writes a **snapshot** of preferences.json, cv_content.json and interview.json to
  ``profile/history/<timestamp>/`` (last 30 kept). Restores are diffed and confirmed like any change.
* Facts only: CV re-reads go through the same grounding check as `legwork setup` (cv_ai.parse).
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import re
import shutil
import threading
import uuid
from pathlib import Path

from . import paths

HISTORY_KEEP = 30
CV_STALE_DAYS = 90
UPLOAD_MAX_BYTES = 5 * 1024 * 1024
UPLOAD_EXTS = (".pdf", ".docx", ".txt")
VARIANTS = ("dream", "stopgap", "allrounder")
SEP = "  |  "


# ------------------------------------------------------------------ files
def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return copy.deepcopy(default)


def load_content() -> dict:
    """The person's cv_content.json ({} if they have none yet - never the fictional example)."""
    return _read_json(paths.cv_content_path(), {})


def load_prefs() -> dict:
    from . import score
    return score.load_prefs()


def load_interview() -> dict:
    return _read_json(paths.profile_dir() / "interview.json", {"answers": []})


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    paths.invalidate_file_cache(p)


# ------------------------------------------------------------------ history
TRACKED = ("preferences.json", "cv_content.json", "interview.json", "stories.json")


def history_dir() -> Path:
    return paths.profile_dir() / "history"


def snapshot(reason: str) -> str:
    """Copy the current profile files into history/<ts>/ (before a change). Returns the timestamp id."""
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    d = history_dir() / ts
    d.mkdir(parents=True, exist_ok=True)
    saved = []
    for name in TRACKED:
        src = paths.profile_dir() / name
        if src.exists():
            shutil.copyfile(src, d / name)
            saved.append(name)
    (d / "meta.json").write_text(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"),
                                             "reason": str(reason)[:200], "files": saved,
                                             "tracked": list(TRACKED)}, ensure_ascii=False),
                                 encoding="utf-8")
    _prune()
    return ts


def _prune():
    snaps = sorted((p for p in history_dir().iterdir() if p.is_dir()), key=lambda p: p.name)
    for old in snaps[:-HISTORY_KEEP]:
        shutil.rmtree(old, ignore_errors=True)


_TS = re.compile(r"^\d{8}-\d{6}-\d{6}$")


def history() -> list[dict]:
    d = history_dir()
    if not d.exists():
        return []
    out = []
    for p in sorted((x for x in d.iterdir() if x.is_dir() and _TS.match(x.name)), key=lambda x: x.name, reverse=True):
        meta = _read_json(p / "meta.json", {})
        out.append({"ts": p.name, "at": meta.get("at") or p.name, "reason": meta.get("reason", ""),
                    "files": meta.get("files", [])})
    return out


def _snap_path(ts: str) -> Path:
    if not _TS.match(ts or ""):
        raise ValueError("bad snapshot id")
    p = history_dir() / ts
    if not p.is_dir():
        raise ValueError("no such snapshot")
    return p


# Files a restore may delete when the snapshot records them as absent. preferences.json is never deleted:
# a restore always leaves the person with settings.
_REMOVABLE = ("cv_content.json", "interview.json", "stories.json")


def _absent_in(p: Path) -> set:
    """Tracked files the snapshot at ``p`` records as *not existing* at the time. Snapshots written before
    presence was recorded (no ``tracked`` list) never report absence, so they never delete anything."""
    meta = _read_json(p / "meta.json", {})
    tracked = meta.get("tracked")
    if not isinstance(tracked, list):
        return set()
    files = set(meta.get("files") or [])
    return {n for n in tracked if n in _REMOVABLE and n not in files and not (p / n).exists()}


def restore_preview(ts: str) -> dict:
    """What restoring snapshot ``ts`` would change: settings lines, CV change labels, interview answers,
    story bank, and ``absent`` - files that exist now but did not then (a restore removes them)."""
    from . import interview
    p = _snap_path(ts)
    absent = _absent_in(p)
    here = paths.profile_dir()
    out = {"ts": ts, "settings": [], "cv": [], "interview": False, "stories": False,
           "absent": sorted(n for n in absent if (here / n).exists())}
    if (p / "preferences.json").exists():
        out["settings"] = [x.strip() for x in interview.diff(load_prefs(), _read_json(p / "preferences.json", {}))]
    if (p / "cv_content.json").exists():
        out["cv"] = [c["label"] for c in cv_diff(load_content(), _read_json(p / "cv_content.json", {}))]
    elif "cv_content.json" in out["absent"]:
        out["cv"] = [c["label"] for c in cv_diff(load_content(), {})] or ["CV facts will be removed"]
    if (p / "interview.json").exists():
        out["interview"] = load_interview() != _read_json(p / "interview.json", {})
    elif "interview.json" in out["absent"]:
        out["interview"] = True
    if (p / "stories.json").exists():
        out["stories"] = _read_json(here / "stories.json", {}) != _read_json(p / "stories.json", {})
    elif "stories.json" in out["absent"]:
        out["stories"] = True
    return out


def restore(ts: str) -> str:
    """Snapshot the current state, then put snapshot ``ts`` back - including removing tracked files the
    snapshot records as absent. Returns the new safety snapshot id."""
    p = _snap_path(ts)
    absent = _absent_in(p)
    safety = snapshot(f"before restoring {ts}")
    for name in TRACKED:
        dst = paths.profile_dir() / name
        if (p / name).exists():
            shutil.copyfile(p / name, dst)
        elif name in absent:
            dst.unlink(missing_ok=True)
        else:
            continue
        paths.invalidate_file_cache(dst)
    return safety


# ------------------------------------------------------------------ CV facts model
def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _split(s, sep="|") -> list[str]:
    return [x.strip() for x in str(s or "").split(sep) if x.strip()]


def _primary(content: dict) -> list:
    v = content.get("variants") or {}
    for k in VARIANTS:
        if (v.get(k) or {}).get("experience"):
            return v[k]["experience"]
    return []


def facts(content: dict) -> dict:
    """Flatten cv_content into comparable facts: roles (with bullets), skills, certs, education, contact."""
    roles, cur = [], None
    for row in _primary(content):
        if row and row[0] == "role":
            cur = {"title": row[1], "employer": row[2] if len(row) > 2 else "", "dates": row[3] if len(row) > 3 else "",
                   "bullets": []}
            roles.append(cur)
        elif row and row[0] == "bullet" and cur is not None:
            cur["bullets"].append(row[1])
    skills = []
    groups = content.get("skill_groups") if isinstance(content.get("skill_groups"), dict) else {}
    for g in groups.values():
        val = g[1] if isinstance(g, (list, tuple)) and len(g) > 1 else ""
        for s in _split(val, ","):
            if s not in skills and not s.upper().startswith("TODO"):
                skills.append(s)
    for v in (content.get("variants") or {}).values():
        for row in (v or {}).get("skills") or []:
            if row and row[0] == "kv":
                for s in _split(row[2], ","):
                    if s not in skills and not s.upper().startswith("TODO"):
                        skills.append(s)
    real = lambda xs: [x for x in xs if not _is_todo(x)]
    for r in roles:
        r["bullets"] = real(r["bullets"])
    name = content.get("name") or ""
    return {"name": "" if _is_todo(name) else name, "contact": real(_split(content.get("contact"), "|")),
            "roles": roles, "skills": skills, "certs": real(_split(content.get("certs"))),
            "education": real(_split(content.get("education")))}


def _is_todo(s) -> bool:
    """Placeholder text the importers write for gaps - never offered as a CV fact."""
    return str(s or "").strip().upper().startswith("TODO")


def summary(content: dict | None = None) -> dict:
    """Card numbers: roles, skills, certs, last updated, TODO / UNVERIFIED counts."""
    content = load_content() if content is None else content
    f = facts(content)
    raw = json.dumps({k: v for k, v in content.items() if k != "_note"}, ensure_ascii=False)
    p = paths.cv_content_path()
    updated = dt.datetime.fromtimestamp(p.stat().st_mtime) if p.exists() else None
    return {"exists": bool(content), "name": f["name"], "roles": f["roles"], "n_roles": len(f["roles"]),
            "skills": f["skills"], "certs": f["certs"], "education": f["education"], "contact": f["contact"],
            "todo": raw.count("TODO"), "unverified": raw.count("UNVERIFIED"),
            "updated": updated.isoformat(timespec="seconds") if updated else None,
            "age_days": (dt.datetime.now() - updated).days if updated else None}


# ------------------------------------------------------------------ CV diff
def _role_key(r) -> tuple:
    return (_norm(r["title"]).replace("unverified - check: ", ""), _norm(r["employer"]).replace("unverified - check: ", ""))


def cv_diff(old: dict, new: dict) -> list[dict]:
    """Changes that would turn ``old`` CV facts into ``new``. Each change has an id, a kind, a label,
    a default tick (additions/changes on, removals off) and the data needed to apply it."""
    a, b = facts(old), facts(new)
    out = []

    def add(kind, label, default, **data):
        out.append({"id": f"c{len(out)}", "kind": kind, "label": label, "default": default, **data})

    if b["name"] and _norm(a["name"]) != _norm(b["name"]):
        add("name", f"Name: {a['name'] or '(none)'} -> {b['name']}", not a["name"] or "TODO" in a["name"],
            value=b["name"])
    old_roles = {_role_key(r): r for r in a["roles"]}
    new_roles = {_role_key(r): r for r in b["roles"]}
    for k, r in new_roles.items():
        if k not in old_roles:
            todo = any("TODO" in str(r[k]) for k in ("title", "employer", "dates"))
            add("role_add", f"+ Role: {r['title']} - {r['employer']} ({r['dates']})"
                + (" - has gaps to fill after adding" if todo else ""), not todo, role=r)
            continue
        o = old_roles[k]
        if r["dates"] and _norm(r["dates"]) != _norm(o["dates"]):
            add("role_dates", f"~ Dates for {o['title']} - {o['employer']}: {o['dates']} -> {r['dates']}", True,
                key=list(k), value=r["dates"])
        ob = {_norm(x) for x in o["bullets"]}
        nb = {_norm(x) for x in r["bullets"]}
        for x in r["bullets"]:
            if _norm(x) not in ob:
                add("bullet_add", f"+ {o['title']}: {x}", True, key=list(k), value=x)
        for x in o["bullets"]:
            if _norm(x) not in nb:
                add("bullet_remove", f"- {o['title']}: {x}", False, key=list(k), value=x)
    for k, r in old_roles.items():
        if k not in new_roles:
            add("role_remove", f"- Role: {r['title']} - {r['employer']} ({r['dates']})", False, key=list(k))
    for field, noun in (("skills", "skill"), ("certs", "certificate"), ("education", "education"),
                        ("contact", "contact")):
        olds = {_norm(x) for x in a[field]}
        news = {_norm(x) for x in b[field]}
        for x in b[field]:
            if _norm(x) not in olds:
                add(f"{field}_add", f"+ {noun.capitalize()}: {x}", True, value=x)
        for x in a[field]:
            if _norm(x) not in news:
                add(f"{field}_remove", f"- {noun.capitalize()}: {x}", False, value=x)
    return out


def _year(dates: str) -> tuple[int, int]:
    """Sort key for a role's dates: (end year, start year); 'Present' ends in 9999."""
    ys = [int(y) for y in re.findall(r"(?:19|20)\d\d", str(dates or ""))]
    end = 9999 if re.search(r"present|current|now", str(dates or ""), re.I) else (max(ys) if ys else 0)
    return end, (min(ys) if ys else 0)


def _role_rows(exp) -> list[tuple[int, int]]:
    """(start, end) index ranges of each role block in an experience list."""
    starts = [i for i, r in enumerate(exp) if r and r[0] == "role"]
    return [(s, (starts[j + 1] if j + 1 < len(starts) else len(exp))) for j, s in enumerate(starts)]


def _find_role(exp, key) -> tuple[int, int] | None:
    for s, e in _role_rows(exp):
        r = exp[s]
        if _role_key({"title": r[1], "employer": r[2] if len(r) > 2 else ""}) == tuple(key):
            return s, e
    return None


def _set_list_str(content, field, items):
    content[field] = " | ".join(items)


def apply_changes(content: dict, changes: list[dict], selected: set | list) -> dict:
    """Pure: apply only the ticked changes to a copy of ``content`` (every CV variant kept in step)."""
    c = copy.deepcopy(content) if content else {}
    sel = set(selected)
    variants = c.setdefault("variants", {})
    if not variants:
        variants["dream"] = {"summary": "", "experience": []}
    exps = [v.setdefault("experience", []) for v in variants.values() if isinstance(v, dict)]
    for ch in changes:
        if ch["id"] not in sel:
            continue
        k = ch["kind"]
        if k == "name":
            c["name"] = ch["value"]
        elif k == "role_add":
            r = ch["role"]
            block = [["role", r["title"], r["employer"], r["dates"]]] + [["bullet", b] for b in r["bullets"]]
            for exp in exps:
                pos = len(exp)
                for s, _e in _role_rows(exp):
                    if _year(r["dates"]) > _year(exp[s][3] if len(exp[s]) > 3 else ""):
                        pos = s
                        break
                exp[pos:pos] = copy.deepcopy(block)
        elif k == "role_remove":
            for exp in exps:
                hit = _find_role(exp, ch["key"])
                if hit:
                    del exp[hit[0]:hit[1]]
        elif k == "role_dates":
            for exp in exps:
                hit = _find_role(exp, ch["key"])
                if hit:
                    row = exp[hit[0]]
                    while len(row) < 4:
                        row.append("")
                    row[3] = ch["value"]
        elif k == "bullet_add":
            for exp in exps:
                hit = _find_role(exp, ch["key"])
                if hit and _norm(ch["value"]) not in {_norm(x[1]) for x in exp[hit[0] + 1:hit[1]]}:
                    exp.insert(hit[1], ["bullet", ch["value"]])
        elif k == "bullet_remove":
            for exp in exps:
                hit = _find_role(exp, ch["key"])
                if hit:
                    for i in range(hit[1] - 1, hit[0], -1):
                        if exp[i][0] == "bullet" and _norm(exp[i][1]) == _norm(ch["value"]):
                            del exp[i]
        elif k in ("skills_add", "skills_remove"):
            _apply_skill(c, ch["value"], add=k.endswith("add"))
        elif k in ("certs_add", "certs_remove", "education_add", "education_remove"):
            field = k.split("_")[0]
            items = [x for x in _split(c.get(field)) if not x.upper().startswith("TODO")]
            if k.endswith("add"):
                if _norm(ch["value"]) not in {_norm(x) for x in items}:
                    items.append(ch["value"])
            else:
                items = [x for x in items if _norm(x) != _norm(ch["value"])]
            _set_list_str(c, field, items)
        elif k in ("contact_add", "contact_remove"):
            items = _split(c.get("contact"), "|")
            if k.endswith("add"):
                if _norm(ch["value"]) not in {_norm(x) for x in items}:
                    items.append(ch["value"])
            else:
                items = [x for x in items if _norm(x) != _norm(ch["value"])]
            c["contact"] = SEP.join(items)
    return c


def _apply_skill(c: dict, skill: str, add: bool):
    groups = c.setdefault("skill_groups", {})
    kvs = [row for v in (c.get("variants") or {}).values() if isinstance(v, dict)
           for row in (v.get("skills") or []) if row and row[0] == "kv"]
    if add:
        have = {_norm(s) for g in groups.values() for s in _split(g[1] if len(g) > 1 else "", ",")}
        if _norm(skill) in have:
            return
        if groups:
            first = next(iter(groups))
            g = groups[first]
            vals = [s for s in _split(g[1], ",") if not s.upper().startswith("TODO")] + [skill]
            groups[first] = [g[0], ", ".join(vals)]
        else:
            groups["other"] = ["Skills", skill]
        for row in kvs[:1]:
            vals = [s for s in _split(row[2], ",") if not s.upper().startswith("TODO")]
            if _norm(skill) not in {_norm(s) for s in vals}:
                row[2] = ", ".join(vals + [skill])
    else:
        for key, g in list(groups.items()):
            groups[key] = [g[0], ", ".join(s for s in _split(g[1], ",") if _norm(s) != _norm(skill))]
        for row in kvs:
            row[2] = ", ".join(s for s in _split(row[2], ",") if _norm(s) != _norm(skill))


def save_content(content: dict, reason: str) -> str:
    ts = snapshot(reason)
    _write_json(paths.cv_content_path(), content)
    return ts


# ------------------------------------------------------------------ inline edit
_EDIT_PATH = re.compile(r"^(name|contact|certs|education|"
                        r"variants\.(dream|stopgap|allrounder)\.(summary|headline)|"
                        r"variants\.(dream|stopgap|allrounder)\.experience\.(\d{1,3})\.([1-3]))$")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def validate_text(value, max_len=600) -> str:
    v = str(value if value is not None else "")
    if _CTRL.search(v):
        raise ValueError("text contains control characters")
    v = re.sub(r"\s+", " ", v).strip()
    if not v:
        raise ValueError("can't be empty - remove the line instead")
    if len(v) > max_len:
        raise ValueError(f"too long (max {max_len} characters)")
    return v


def edit_field(content: dict, path: str, value) -> dict:
    """Pure: set one field/bullet by a whitelisted dotted path. Raises ValueError when invalid."""
    m = _EDIT_PATH.match(path or "")
    if not m:
        raise ValueError("that field can't be edited here")
    v = validate_text(value, 300 if path in ("name",) else 600)
    c = copy.deepcopy(content)
    if m.group(1) in ("name", "contact", "certs", "education"):
        c[m.group(1)] = v
        return c
    parts = path.split(".")
    var = (c.get("variants") or {}).get(parts[1])
    if var is None:
        raise ValueError("no such CV variant")
    if parts[2] in ("summary", "headline"):
        var[parts[2]] = v
        return c
    i, j = int(parts[3]), int(parts[4])
    exp = var.get("experience") or []
    if i >= len(exp) or j >= len(exp[i]):
        raise ValueError("no such line")
    if exp[i][0] == "bullet" and j != 1:
        raise ValueError("no such line")
    exp[i][j] = v
    return c


def edit_everywhere(content: dict, path: str, value) -> dict:
    """edit_field, plus the same line in the other CV variants (they usually share roles and bullets)."""
    new = edit_field(content, path, value)
    parts = path.split(".")
    if len(parts) == 5 and parts[2] == "experience":
        i, j = int(parts[3]), int(parts[4])
        old_row = ((content.get("variants") or {}).get(parts[1]) or {}).get("experience", [])[i]
        for name, var in (new.get("variants") or {}).items():
            if name == parts[1] or not isinstance(var, dict):
                continue
            for row in var.get("experience") or []:
                if row and row[0] == old_row[0] and len(row) > j and _norm(row[j]) == _norm(old_row[j]):
                    row[j] = new["variants"][parts[1]]["experience"][i][j]
    return new


# ------------------------------------------------------------------ quick settings
def settings_view(prefs: dict | None = None) -> dict:
    p = prefs if prefs is not None else load_prefs()
    loc, sal, tr, sc = p.get("location", {}), p.get("salary", {}), p.get("tracks", {}), p.get("scoring", {})
    cv = p.get("cv", {})
    return {"floor": sal.get("floor"), "target": sal.get("target"), "town": loc.get("search_town", ""),
            "radius": loc.get("search_radius_miles"), "remote_ok": bool(loc.get("remote_ok", True)),
            "hybrid_ok": bool(loc.get("hybrid_ok", True)),
            "main_titles": list((tr.get("dream") or {}).get("titles", [])),
            "stopgap_titles": list((tr.get("stopgap") or {}).get("titles", [])),
            "title_exclude": list(sc.get("title_exclude", [])),
            "employer_exclude": list(sc.get("employer_exclude", [])), "sector_exclude": list(sc.get("hard_exclude", [])),
            "cv_template": cv.get("template", ""), "cv_palette": cv.get("palette", ""), "cv_photo": cv.get("photo", "")}


def _clean_list(v, max_items=60, max_len=80) -> list[str]:
    items = v if isinstance(v, list) else re.split(r"[,\n;]", str(v or ""))
    out = []
    for x in items:
        x = re.sub(r"\s+", " ", str(x)).strip()
        if _CTRL.search(x):
            raise ValueError("a list item contains control characters")
        if x and x.lower() not in [o.lower() for o in out]:
            if len(x) > max_len:
                raise ValueError(f"'{x[:30]}...' is too long")
            out.append(x)
    if len(out) > max_items:
        raise ValueError(f"too many items (max {max_items})")
    return out


def apply_settings(prefs: dict, form: dict) -> tuple[dict, list[str]]:
    """Pure: validate a settings form and return (new prefs, errors). Only fields present in ``form`` change."""
    p = copy.deepcopy(prefs)
    errs = []

    def num(name, lo, hi):
        v = form.get(name)
        if v in (None, ""):
            return None
        try:
            n = int(str(v).replace(",", "").replace("£", "").strip())
        except ValueError:
            errs.append(f"{name}: not a number")
            return None
        if not lo <= n <= hi:
            errs.append(f"{name}: must be between {lo:,} and {hi:,}")
            return None
        return n
    sal = p.setdefault("salary", {})
    fl, tg = num("floor", 5000, 500000), num("target", 5000, 500000)
    if fl is not None:
        sal["floor"] = fl
    if tg is not None:
        sal["target"] = tg
    if sal.get("floor") and sal.get("target") and sal["target"] < sal["floor"]:
        if tg is None:          # only the floor moved: lift the target with it (shown in the diff)
            sal["target"] = sal["floor"]
        else:
            errs.append("target: must be at least the pay floor")
    loc = p.setdefault("location", {})
    if "town" in form:
        try:
            loc["search_town"] = validate_text(form["town"], 60)
        except ValueError as e:
            errs.append(f"town: {e}")
    r = num("radius", 1, 200)
    if r is not None:
        loc["search_radius_miles"] = r
    for k in ("remote_ok", "hybrid_ok"):
        if k in form:
            loc[k] = bool(form[k]) and str(form[k]).lower() not in ("0", "false", "off", "no")
    tr = p.setdefault("tracks", {})
    for fk, track in (("main_titles", "dream"), ("stopgap_titles", "stopgap")):
        if fk in form:
            try:
                titles = [t.lower() for t in _clean_list(form[fk])]
                if track == "dream" and not titles:
                    errs.append("main_titles: keep at least one job title")
                tr.setdefault(track, {})["titles"] = titles
            except ValueError as e:
                errs.append(f"{fk}: {e}")
    sc = p.setdefault("scoring", {})
    if "title_exclude" in form:
        try:
            blocked = [x.lower() for x in _clean_list(form["title_exclude"], max_items=100, max_len=40)]
            if any(len(item) < 2 or re.search(r"[^a-z0-9 &+./'-]", item, re.I) for item in blocked):
                raise ValueError("use plain words or phrases, 2-40 characters; regex is not allowed")
            sc["title_exclude"] = blocked
        except ValueError as e:
            errs.append(f"title_exclude: {e}")
    for fk, dest in (("employer_exclude", "employer_exclude"), ("sector_exclude", "hard_exclude")):
        if fk in form:
            try:
                sc[dest] = [x.lower() for x in _clean_list(form[fk])]
            except ValueError as e:
                errs.append(f"{fk}: {e}")
    if any(k in form for k in ("cv_template", "cv_palette", "cv_photo")):
        cv = p.setdefault("cv", {})
        for fk, dest in (("cv_template", "template"), ("cv_palette", "palette")):
            if fk in form:
                val = str(form[fk] or "").strip()
                if val and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", val):
                    errs.append(f"{fk}: unknown name")
                elif val:
                    cv[dest] = val
                else:
                    cv.pop(dest, None)
        if "cv_photo" in form:
            ph = str(form["cv_photo"] or "").strip()
            if ph and not Path(ph).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                errs.append("cv_photo: use a .jpg, .png or .webp file")
            elif ph:
                cv["photo"] = ph
            else:
                cv.pop("photo", None)
    return p, errs


def title_block_candidate(title: str) -> str:
    """A safe proposed phrase from a title: remove location/company punctuation and generic words."""
    words = re.findall(r"[a-z0-9]+", str(title or "").lower())
    stop = {"the", "a", "an", "at", "in", "for", "with", "remote", "hybrid", "onsite", "on", "site",
            "senior", "junior", "lead", "principal", "temporary", "contract"}
    words = [word for word in words if word not in stop]
    if len(words) > 2:
        words = words[:2]
    phrase = " ".join(words)
    return phrase if 2 <= len(phrase) <= 40 else ""


def title_block_preview(prefs: dict, phrase, conn=None) -> dict:
    """Count currently open roles whose title matches proposed blocked phrases."""
    phrases = [_clean_title_block(item) for item in phrase] if isinstance(phrase, (list, tuple)) else [_clean_title_block(phrase)]
    own = conn is None
    if own:
        from . import db
        conn = db.init_db()
    try:
        from . import score
        bar = (prefs.get("report") or {}).get("min_score_to_list", 0)
        jobs = conn.execute("SELECT job_id,title FROM jobs WHERE excluded=0 AND duplicate_of IS NULL AND score>=? "
                            "AND coalesce(status,'new') NOT IN ('applied','rejected','skipped','closed','dead','nolink','flagged','removed')",
                            (bar,)).fetchall()
        hidden = {row["job_id"] for row in jobs if any(score._has(item, str(row["title"] or "").lower())
                                                       for item in phrases)}
        return {"phrase": phrases[0] if len(phrases) == 1 else phrases, "would_hide": len(hidden)}
    finally:
        if own:
            conn.close()


def _clean_title_block(phrase: str) -> str:
    value = re.sub(r"\s+", " ", str(phrase or "")).strip().lower()
    if not 2 <= len(value) <= 40 or re.search(r"[^a-z0-9 &+./'-]", value, re.I):
        raise ValueError("blocked title must be 2-40 plain-text characters; regex is not allowed")
    return value


def settings_diff(old: dict, new: dict) -> list[str]:
    from . import interview
    return [x.strip() for x in interview.diff(old, new)]


def apply_ai_routing(prefs: dict, default=None, tasks=None):
    from . import ai_routing
    return ai_routing.apply_config(prefs, default=default, tasks=tasks)


def save_prefs(prefs: dict, reason: str) -> str:
    ts = snapshot(reason)
    _write_json(paths.prefs_path(), prefs)
    return ts


# ------------------------------------------------------------------ interview
def interview_answers() -> list[dict]:
    iv = load_interview()
    return [{"q": str(x.get("q", "")), "a": str(x.get("a", ""))} for x in iv.get("answers") or [] if isinstance(x, dict)]


def clean_answers(qa) -> list[dict]:
    out = []
    for x in (qa or [])[:15]:
        if not isinstance(x, dict):
            continue
        q, a = str(x.get("q", ""))[:400], str(x.get("a", ""))[:1000]
        if _CTRL.search(q + a):
            raise ValueError("answers contain control characters")
        out.append({"q": q.strip(), "a": a.strip()})
    return out


def remap_preview(qa, provider=None, prefs=None) -> dict:
    """Answers -> proposed prefs + diff lines. Nothing saved."""
    from . import interview
    prefs = prefs if prefs is not None else load_prefs()
    patch = interview.map_answers(qa, provider, prefs)
    new = interview.apply_patch(prefs, patch)
    return {"patch": patch, "prefs": new, "diff": settings_diff(prefs, new)}


def save_interview(qa, patch, method, new_prefs=None) -> str:
    from . import interview
    ts = snapshot("interview answers updated")
    interview.save(qa, patch, method)
    if new_prefs is not None:
        _write_json(paths.prefs_path(), new_prefs)
    return ts


# ------------------------------------------------------------------ nudges
def nudges(prefs=None, content=None, stats=None, min_sent=5) -> list[dict]:
    """Suggestions only. Each may carry a ``patch`` (a function name + args) applied via preview/confirm."""
    out = []
    s = summary(content)
    if s["exists"] and s["age_days"] is not None and s["age_days"] > CV_STALE_DAYS:
        out.append({"id": "cv_stale", "level": "info",
                    "text": f"Your CV facts were last updated {s['age_days']} days ago.",
                    "action": "upload", "action_label": "Upload a newer CV"})
    if s["todo"] or s["unverified"]:
        out.append({"id": "cv_todo", "level": "warn",
                    "text": f"{s['todo']} TODO and {s['unverified']} UNVERIFIED item(s) left in your CV facts - "
                            "fix them so tailored CVs are complete and true.",
                    "action": "edit", "action_label": "Review CV facts"})
    if stats is None:
        oc = None
        try:
            from . import outcomes
            oc = outcomes.conn()
            outcomes.enrich(oc)
            stats = outcomes.compute(oc)
        except Exception:
            stats = None
        finally:
            if oc is not None:
                try:
                    oc.close()
                except Exception:
                    pass
    if stats and stats.get("dims"):
        prefs = prefs if prefs is not None else load_prefs()
        ws = {r["cat"]: r for r in stats["dims"]["workstyle"]["rows"]}
        rem = ws.get("remote")
        others_prog = sum(r["progressed"] for k, r in ws.items() if k != "remote")
        if rem and rem["n"] >= min_sent and rem["progressed"] == 0 and others_prog > 0:
            out.append({"id": "widen_local", "level": "suggest",
                        "text": f"Remote roles: 0 of {rem['n']} progressed, while hybrid/on-site roles have. "
                                "Widen your local searches?",
                        "action": "patch", "action_label": "Preview change", "patch": {"widen_local": True}})
        pb = {r["cat"]: r for r in stats["dims"]["pay_band"]["rows"]}
        hi = [pb[k] for k in ("£45k+", "£40–45k") if k in pb]
        n_hi, p_hi = sum(r["n"] for r in hi), sum(r["progressed"] for r in hi)
        tgt = (prefs.get("salary") or {}).get("target") or 0
        if n_hi >= min_sent and p_hi == 0 and tgt > 40000:
            out.append({"id": "pay_target", "level": "suggest",
                        "text": f"£40k+ roles: 0 of {n_hi} progressed. Your target is £{tgt:,} - aim nearer £40,000 for now?",
                        "action": "patch", "action_label": "Preview change", "patch": {"salary_target": 40000}})
        fam = stats["dims"]["role_family"]["rows"]
        worst = [r for r in fam if r["n"] >= min_sent and r["progressed"] == 0 and r["declined"] >= 3]
        for r in worst[:1]:
            out.append({"id": f"family_{_norm(r['cat'])[:20]}", "level": "info",
                        "text": f"'{r['cat']}' roles: 0 of {r['n']} progressed, {r['declined']} declined. "
                                "Worth re-reading those adverts before applying to more.",
                        "action": None})
    return out


def apply_nudge(prefs: dict, patch: dict) -> dict:
    """Pure: turn a nudge's patch into new prefs (shown as a diff before saving)."""
    p = copy.deepcopy(prefs)
    if patch.get("widen_local"):
        p.setdefault("location", {})["hybrid_ok"] = True
        searches = p.setdefault("harvest", {}).setdefault("searches", [])
        have = {(x[0], x[1].lower(), x[2]) for x in searches if len(x) >= 3}
        for t in ((p.get("tracks") or {}).get("dream") or {}).get("titles", [])[:3]:
            if ("dream", t.lower(), "local") not in have:
                searches.append(["dream", t, "local"])
    if patch.get("salary_target"):
        sal = p.setdefault("salary", {})
        sal["target"] = max(int(patch["salary_target"]), sal.get("floor") or 0)
    return p


# ------------------------------------------------------------------ uploads + background jobs
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str) -> str:
    """Basename only, safe characters, allowed extension. Raises ValueError otherwise."""
    base = re.split(r"[\\/]", str(name or ""))[-1].strip()
    base = _SAFE.sub("_", base).strip("._") or "cv"
    ext = Path(base).suffix.lower()
    if ext not in UPLOAD_EXTS:
        raise ValueError("upload a .pdf, .docx or .txt file")
    stem = Path(base).stem[:60] or "cv"
    return stem + ext


def store_upload(filename: str, data: bytes) -> Path:
    if not data:
        raise ValueError("the file is empty")
    if len(data) > UPLOAD_MAX_BYTES:
        raise ValueError("file is too big (max 5 MB)")
    name = safe_filename(filename)
    d = paths.profile_dir() / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    dest = (d / f"{dt.datetime.now():%Y%m%d-%H%M%S}_{name}").resolve()
    if d.resolve() not in dest.parents:
        raise ValueError("bad file name")
    dest.write_bytes(data)
    return dest


_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def job_get(jid: str) -> dict | None:
    with _jobs_lock:
        j = _jobs.get(jid)
        return copy.deepcopy(j) if j else None


def _job_set(jid, **kw):
    with _jobs_lock:
        _jobs.setdefault(jid, {}).update(kw)


def start_job(kind: str, fn, *args) -> str:
    """Run ``fn(*args, progress)`` in a thread; poll with job_get(id)."""
    jid = uuid.uuid4().hex[:12]
    _job_set(jid, id=jid, kind=kind, state="running", step="starting", result=None, error="")

    def progress(step):
        _job_set(jid, step=step)

    def run():
        try:
            res = fn(*args, progress)
            _job_set(jid, state="done", step="done", result=res)
        except Exception as e:   # shown to the person, never swallowed
            _job_set(jid, state="failed", error=str(e)[:300])
    threading.Thread(target=run, daemon=True).start()
    return jid


def worker_provider():
    """The person's chosen AI for reading (or None -> rule-based). Never raises."""
    try:
        from . import ai_runner, dispatch
        key = dispatch.worker_key()
        if not key:
            return None
        return ai_runner.get(key)
    except Exception:
        return None


def parse_cv_job(path, progress, provider_factory=worker_provider) -> dict:
    """Background: read a new CV (AI + grounding, or rule-based), diff it against the current facts."""
    from . import cv_ai
    progress("choosing an AI to read your CV")
    provider = provider_factory()
    progress(f"reading your CV with {provider.name if provider else 'the rule-based importer'}")
    parsed = cv_ai.parse(path, provider)
    progress("comparing with your current CV facts")
    current = load_content()
    changes = cv_diff(current, parsed["content"])
    return {"method": parsed["method"], "report": parsed["report"], "error": parsed.get("error", ""),
            "changes": changes, "new_content": parsed["content"],
            "file": re.sub(r"^\d{8}-\d{6}_", "", Path(path).name)}   # drop the storage timestamp


# ------------------------------------------------------------------ CV template picker (adapter)
def templates() -> list[dict] | None:
    """Template list from legwork.cv_render when it exists (another branch), else None ("coming soon").
    Normalised to [{"name","label","ats_safe","palettes":[...],"photo":bool,"description"}]."""
    try:
        from . import cv_render  # noqa: F401  (feat/cv-templates)
    except Exception:
        return None
    try:
        raw = cv_render.list_templates()
    except Exception:
        return None
    out = []
    for t in raw or []:
        d = t if isinstance(t, dict) else getattr(t, "__dict__", {"name": str(t)})
        pals = d.get("palettes") or []
        out.append({"name": str(d.get("name") or d.get("id") or ""), "label": str(d.get("label") or d.get("title") or d.get("name") or ""),
                    "ats_safe": bool(d.get("ats_safe")), "photo": bool(d.get("photo") or d.get("photo_support")),
                    "palettes": [p if isinstance(p, str) else (p.get("name") or p.get("id")) for p in pals],
                    "description": str(d.get("description") or "")})
    return [t for t in out if t["name"]]


def template_preview(template: str, palette: str = "", photo: bool = False) -> str | None:
    """HTML preview of the person's CV in a template, or None when templates aren't available."""
    try:
        from . import cv_render
    except Exception:
        return None
    content = load_content() or json.loads(paths.resource("cv_content.example.json").read_text(encoding="utf-8"))
    try:
        return cv_render.preview(content, template, palette or None, photo)
    except TypeError:
        return cv_render.preview(content, template, palette or None)
