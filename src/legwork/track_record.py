"""Track record: learn from your own historical outcomes to calibrate likelihood.

Pure stdlib, Python 3.10-compatible. Never mutates stored advert read results.

Core pieces:
  dataset(c)       one row per application with a known outcome window
                   (screening/interview/offer = 1; rejected/closed or 21d+ silent = 0;
                   still-open & < 21 days = excluded)
  calibrate(rows)  Beta-Binomial per decile bin with prior centred on read %
                   + weighted Pool-Adjacent-Violators monotone smoothing -> f(p_read)
  factors(rows)    per-factor log-odds offsets via L2-regularised logistic regression
                   (strong shrinkage when < 20 positives; factors with < 8 apps -> 0)
  predict(job, m)  {"read", "calibrated", "adjusted", "because", "confidence", "n"}
  load_model(c)    daily-cached model in SQLite table `track_model` (never in preferences)
"""
from __future__ import annotations

import datetime as dt
import html
import hashlib
import importlib
import json
import math
import os
import re
import sqlite3
import sys
import threading
import time
from collections import Counter

from . import paths

_OPTIONAL_MODS: dict[str, object | None] = {}
_MODEL_MEM_LOCK = threading.Lock()
_MODEL_MEM_CACHE: dict[str, tuple[tuple, float, dict]] = {}
_RACY_NS = 50_000_000


def _get_optional_module(name: str):
    """Import an optional sibling module once, avoiding repeated failed sys.path probes."""
    full = f"{__package__}.{name}" if __package__ else name
    if full in sys.modules:
        return sys.modules[full]
    if name in _OPTIONAL_MODS:
        return _OPTIONAL_MODS[name]
    try:
        mod = importlib.import_module(f".{name}", __package__)
    except ImportError:
        _OPTIONAL_MODS[name] = None
        return None
    _OPTIONAL_MODS[name] = mod
    return mod


def invalidate_model_cache() -> None:
    """Clear the in-memory track-record model cache."""
    with _MODEL_MEM_LOCK:
        _MODEL_MEM_CACHE.clear()

NO_REPLY_DAYS = 21
DEFAULT_PRIOR_STRENGTH = 8.0
MIN_FACTOR_N = 8
BASE_L2 = 10.0
POSITIVE_SHRINK_TARGET = 20.0
UNREAD_CAP = 65

PROGRESS_STAGES = frozenset(("progress", "screening", "assessment", "interview", "offer"))
DECLINED_STAGES = frozenset(("rejected", "closed"))
IGNORED_STAGES = frozenset(("skipped", "prepared", "saved"))

_AGENCY_COMPANY_RE = re.compile(
    r"\b("
    r"recruit(?:ment|ing|er|ers)?|staffing|resourcing|headhunt\w*|"
    r"employment\s+(?:agency|business)|executive\s+search|"
    r"search\s+(?:&|and)\s+selection|search\s+consultancy|search\s+recruitment|"
    r"talent\s+(?:acquisition|partners|solutions|group|search|recruitment|consulting|resourcing)|"
    r"personnel|manpower|hays|michael\s+page|page\s+personnel|robert\s+half|robert\s+walters|"
    r"adecco|randstad|kelly\s+services|pertemps|gi\s+group|brook\s+street|office\s+angels|"
    r"blue\s+arrow|harvey\s+nash|nigel\s+frank|frank\s+recruitment|spencer\s+ogden|"
    r"oliver\s+james|morgan\s+mckinley|investigo|lorien|computer\s+futures|experis|"
    r"modis|akkodis|sthree|s\s*three|reed\s+specialist|reed\s+talent|reed\s+recruitment|"
    r"confidential\s+client|undisclosed\s+client"
    r")\b",
    re.I,
)
_AGENCY_TEXT_RE = re.compile(
    r"\b("
    r"on\s+behalf\s+of\s+(?:our|a)\s+client|working\s+on\s+behalf\s+of|"
    r"(?:our|my)\s+client\s+(?:is|are)\s+(?:looking|seeking|recruiting|hiring)|"
    r"our\s+client,\s+a\s+|acting\s+as\s+an?\s+employment\s+(?:agency|business)|"
    r"recruitment\s+agency"
    r")\b",
    re.I,
)
_UNKNOWN_COMPANY = frozenset(("", "n/a", "na", "none", "unknown", "tbc", "-"))

_BOARD_LABELS = {
    "indeed": "Indeed listings",
    "linkedin": "LinkedIn listings",
    "reed": "Reed listings",
    "adzuna": "Adzuna listings",
    "totaljobs": "Totaljobs listings",
    "cvlibrary": "CV-Library listings",
    "civilservice": "Civil Service listings",
    "govuk": "Find a Job listings",
    "charityjob": "CharityJob listings",
    "jobsacuk": "jobs.ac.uk listings",
    "email_alert": "email-alert listings",
    "websearch": "web-search listings",
}
_SALARY_LABELS = {
    "under_35k": "under £35k roles",
    "35k_40k": "£35k–40k roles",
    "40k_45k": "£40k–45k roles",
    "45k_plus": "£45k+ roles",
    "not_stated": "salary-not-stated roles",
}
_WORKSTYLE_LABELS = {
    "remote": "remote roles",
    "hybrid": "hybrid roles",
    "onsite": "on-site roles",
}
_TRACK_LABELS = {
    "main": "main track roles",
    "stopgap": "stop-gap roles",
}
_METHOD_LABELS = {
    "easy_apply": "Easy Apply",
    "company_site": "company site / ATS",
    "indeed_apply": "Indeed apply",
    "linkedin_apply": "LinkedIn apply",
    "reed_apply": "Reed apply",
    "email": "email applications",
    "recruiter": "via recruiter",
}


# ------------------------------------------------------------------ config & DB
def enabled(prefs=None) -> bool:
    """True unless preferences explicitly set scoring.track_record = false."""
    if prefs is None:
        try:
            from . import score
            prefs = score.load_prefs()
        except Exception:
            prefs = {}
    scoring = (prefs or {}).get("scoring") or {}
    return bool(scoring.get("track_record", True))


def _now_iso() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat()


def _parse_date(val) -> dt.date | None:
    if not val:
        return None
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    try:
        return dt.date.fromisoformat(str(val)[:10])
    except (TypeError, ValueError):
        return None


def _loads(raw, default):
    if isinstance(raw, (dict, list)):
        return raw
    try:
        v = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        v = None
    return default if v is None else v


def ensure_tables(c: sqlite3.Connection) -> sqlite3.Connection:
    from . import db as dbmod
    if dbmod.schema_ready(c, "track_record"):
        return c
    c.execute(
        """CREATE TABLE IF NOT EXISTS track_model (
            key TEXT PRIMARY KEY,
            model_json TEXT NOT NULL,
            computed_at TEXT NOT NULL
        )"""
    )
    if "applications" in _existing_tables(c):
        cols = {r[1] for r in c.execute("PRAGMA table_info(applications)")}
        if "track_snapshot_json" not in cols:
            c.execute("ALTER TABLE applications ADD COLUMN track_snapshot_json TEXT")
    c.commit()
    dbmod.mark_schema_ready(c, "track_record")
    return c


def record_application_snapshot(c: sqlite3.Connection, app_id: int, job: dict, method: str = "", prefs=None) -> None:
    """Persist apply-time features so later job/read edits cannot rewrite history."""
    ensure_tables(c)
    jid = job.get("job_id")
    review = None
    adread = None
    tables = _existing_tables(c)
    if jid and "reviews" in tables:
        row = c.execute("SELECT * FROM reviews WHERE job_id=?", (jid,)).fetchone()
        review = dict(row) if row else None
    if jid and "advert_reads" in tables:
        row = c.execute("SELECT * FROM advert_reads WHERE job_id=?", (jid,)).fetchone()
        adread = dict(row) if row else None
    app = {"method": method}
    features = extract_features(job, app=app, review=review, adread=adread, prefs=prefs)
    snapshot = dict(job)
    snapshot.update(features)
    c.execute("UPDATE applications SET track_snapshot_json=? WHERE app_id=?",
              (json.dumps(snapshot, ensure_ascii=False), int(app_id)))


def conn(path=None) -> sqlite3.Connection:
    from . import db
    c = db.init_db(db.connect(path) if path else None)
    return ensure_tables(c)


def _existing_tables(c: sqlite3.Connection) -> set[str]:
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


# ------------------------------------------------------------------ feature extraction
def _is_rules_reason(reason: str | None) -> bool:
    r = (reason or "").lower()
    return "auto-read (rules)" in r or "rules read of the full advert" in r


def detect_employer_type(job: dict, app: dict | None = None, red_flags: list | None = None) -> str:
    """Classify employer as 'agency', 'direct', or 'unknown'."""
    explicit = (job.get("employer_type") or job.get("source_family") or "").strip().lower()
    if explicit in ("agency", "direct", "unknown"):
        return explicit
    if job.get("is_agency") is True:
        return "agency"
    company = str(job.get("company") or (app or {}).get("company") or "").strip()
    desc = str(job.get("description") or "")
    flags_text = " ".join(str(x) for x in (red_flags or []) + list(job.get("flags") or []))
    if _AGENCY_COMPANY_RE.search(company) or company.lower() == "reed":
        return "agency"
    if _AGENCY_TEXT_RE.search(desc) or "agency" in flags_text.lower():
        return "agency"
    method = str((app or {}).get("method") or job.get("apply_method") or job.get("method") or "").lower()
    if "agency" in method or "recruiter" in method:
        return "agency"
    if "company site" in method or "direct" in method or "ats" in method:
        return "direct"
    src = str(job.get("source") or "").lower()
    if src in ("civilservice-alert", "govuk_findajob", "jobsacuk-alert", "portal:nhs"):
        return "direct"
    if company.lower() in _UNKNOWN_COMPANY:
        return "unknown"
    return "direct"


def detect_board(job: dict, app: dict | None = None) -> str | None:
    """Normalise source board (indeed, linkedin, reed, adzuna, portal:..., etc.)."""
    explicit = (job.get("board") or "").strip().lower()
    if explicit and explicit not in ("unknown", "other", "none"):
        return explicit
    src = str(job.get("source") or "").strip().lower()
    if src.startswith("portal:"):
        return src
    if "indeed" in src:
        return "indeed"
    if "linkedin" in src:
        return "linkedin"
    if "reed" in src:
        return "reed"
    if "adzuna" in src:
        return "adzuna"
    if "totaljobs" in src:
        return "totaljobs"
    if "cvlibrary" in src or "cv-library" in src:
        return "cvlibrary"
    if "civilservice" in src:
        return "civilservice"
    if "govuk" in src or "findajob" in src:
        return "govuk"
    if "charityjob" in src:
        return "charityjob"
    if "jobsacuk" in src:
        return "jobsacuk"
    if "email-alert" in src:
        return "email_alert"
    if src == "websearch":
        return "websearch"
    url = str(job.get("url") or (app or {}).get("url") or "").lower()
    for needle, name in (
        ("indeed.", "indeed"),
        ("linkedin.com", "linkedin"),
        ("reed.co.uk", "reed"),
        ("adzuna.", "adzuna"),
        ("totaljobs.", "totaljobs"),
        ("cv-library.", "cvlibrary"),
        ("civilservicejobs", "civilservice"),
        ("findajob.dwp.gov.uk", "govuk"),
        ("charityjob.", "charityjob"),
        ("jobs.ac.uk", "jobsacuk"),
    ):
        if needle in url:
            return name
    method = str((app or {}).get("method") or job.get("apply_method") or job.get("method") or "").lower()
    if "indeed" in method:
        return "indeed"
    if "linkedin" in method:
        return "linkedin"
    if "reed" in method:
        return "reed"
    return None


def normalise_track(raw, title: str = "") -> str:
    t = str(raw or "").strip().lower()
    if t in ("main", "dream"):
        return "main"
    if t in ("stopgap", "stop-gap", "stop_gap"):
        return "stopgap"
    if title:
        from . import outcomes
        fam = outcomes.family(title)
        if fam in ("Process & transformation", "PMO & project", "Analyst & systems", "Document control & quality"):
            return "main"
        if fam in ("Supervision & site", "Planning & scheduling"):
            return "stopgap"
    return "main"


def normalise_workstyle(job: dict, app: dict | None = None) -> str:
    ws = str(job.get("workstyle") or job.get("remote") or (app or {}).get("workstyle") or "").strip().lower()
    if ws == "field":
        ws = "onsite"
    if ws in ("remote", "hybrid", "onsite"):
        return ws
    if job.get("title") or job.get("description"):
        from . import score
        return score.infer_workstyle(job)
    return "unknown"


def salary_band(pay_min) -> str:
    if pay_min is None or pay_min == "":
        return "not_stated"
    try:
        p = int(round(float(pay_min)))
    except (TypeError, ValueError):
        return "not_stated"
    if p <= 0:
        return "not_stated"
    if p < 35000:
        return "under_35k"
    if p < 40000:
        return "35k_40k"
    if p < 45000:
        return "40k_45k"
    return "45k_plus"


def _extract_pay_min(job: dict, app: dict | None = None) -> int | None:
    for val in (job.get("salary_min"), (app or {}).get("pay_min")):
        if val is not None and val != "":
            try:
                v = int(round(float(val)))
                if v > 0:
                    return v
            except (TypeError, ValueError):
                pass
    text = job.get("salary_text") or ""
    if text:
        from . import score
        lo, hi = score.parse_salary(text)
        if lo or hi:
            return lo or hi
    if job.get("salary_max"):
        try:
            v = int(round(float(job["salary_max"])))
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    return None


def normalise_method(method) -> str | None:
    m = str(method or "").strip().lower()
    if not m:
        return None
    if m in _METHOD_LABELS:
        return m
    if "easy apply" in m or "easy_apply" in m or "quick apply" in m:
        return "easy_apply"
    if "company" in m or "direct" in m or "ats" in m or "employer" in m:
        return "company_site"
    if "recruiter" in m or "agency" in m:
        return "recruiter"
    if "email" in m:
        return "email"
    if "indeed" in m:
        return "indeed_apply"
    if "linkedin" in m:
        return "linkedin_apply"
    if "reed" in m:
        return "reed_apply"
    return None


def _commute_verdict(job: dict, prefs=None) -> str | None:
    explicit = job.get("commute_verdict")
    if explicit not in (None, ""):
        return str(explicit).strip().lower()
    commute = _get_optional_module("commute")
    if commute is None:
        return None
    for fn_name in ("verdict", "check_job", "check", "assess", "evaluate"):
        fn = getattr(commute, fn_name, None)
        if not callable(fn):
            continue
        try:
            res = fn(job, prefs) if prefs is not None else fn(job)
        except TypeError:
            try:
                res = fn(job)
            except Exception:
                continue
        except Exception:
            continue
        if isinstance(res, str) and res.strip():
            return res.strip().lower()
        if isinstance(res, dict):
            v = res.get("verdict") or res.get("status") or res.get("band")
            if v:
                return str(v).strip().lower()
    return None


def _gap_themes(job: dict, gaps: list[str] | None = None) -> list[str]:
    themes: list[str] = []
    raw = job.get("gap_themes")
    if isinstance(raw, (list, tuple, set)):
        themes.extend(str(x).strip().lower() for x in raw if str(x).strip())
    holdback = _get_optional_module("holdback")
    if holdback is None:
        return sorted(set(themes))
    gap_list = list(gaps) if gaps is not None else list(job.get("gaps") or job.get("likelihood_gaps") or [])
    for fn_name in ("gap_themes", "themes_for_job", "classify_gaps", "themes", "tag_gaps"):
        fn = getattr(holdback, fn_name, None)
        if not callable(fn):
            continue
        arg = job if fn_name == "themes_for_job" else gap_list
        try:
            res = fn(arg)
        except TypeError:
            try:
                res = fn(job)
            except Exception:
                continue
        except Exception:
            continue
        if isinstance(res, dict):
            for k, v in res.items():
                if v:
                    themes.append(str(k).strip().lower())
            break
        if isinstance(res, (list, tuple, set)):
            for item in res:
                if isinstance(item, dict) and item.get("theme"):
                    themes.append(str(item["theme"]).strip().lower())
                elif isinstance(item, str) and item.strip():
                    themes.append(item.strip().lower())
            break
    return sorted(set(themes))


def _real_read_likelihood(job: dict | None, review: dict | None, adread: dict | None) -> int | None:
    """Return real full-advert read likelihood (0-100), or None if unread / rules-only."""
    if adread and adread.get("method") == "auto-read:rules":
        # Only count review if it was manually updated later (not the rules read itself)
        if review and review.get("likelihood") is not None and not _is_rules_reason(review.get("reason")):
            return int(review["likelihood"])
        return None
    if review and review.get("likelihood") is not None:
        if _is_rules_reason(review.get("reason")):
            return None
        return int(review["likelihood"])
    if adread and adread.get("likelihood") is not None:
        if adread.get("method") == "auto-read:rules" or _is_rules_reason(adread.get("reason")):
            return None
        return int(adread["likelihood"])
    if job:
        if job.get("likelihood_override") is not None and not _is_rules_reason(job.get("likelihood_reason")):
            return int(job["likelihood_override"])
        if job.get("read_likelihood") is not None:
            return int(job["read_likelihood"])
        from . import rescore_db
        pr = rescore_db.prior_read(job) if "reasons_json" in job else None
        if pr and pr.get("likelihood") is not None:
            return int(pr["likelihood"])
    return None


def extract_features(
    job: dict | None,
    app: dict | None = None,
    review: dict | None = None,
    adread: dict | None = None,
    prefs=None,
    *,
    include_commute: bool = True,
    include_gaps: bool = True,
) -> dict:
    """Extract a uniform feature dict used by both dataset(c) and predict(job, model)."""
    j = job if isinstance(job, dict) else dict(job or {})
    a = app if isinstance(app, dict) else dict(app or {})
    red_flags = _loads((adread or {}).get("red_flags_json"), [])
    gaps = _loads((review or {}).get("gaps_json"), None)
    if gaps is None:
        gaps = _loads((adread or {}).get("essential_missing_json"), None)
    if gaps is None:
        gaps = list(j.get("gaps") or j.get("likelihood_gaps") or [])
    read_like = _real_read_likelihood(j, review, adread)
    pre_score = (adread or {}).get("pre_score")
    if pre_score is None:
        pre_score = j.get("pre_score")
    if pre_score is None:
        pre_score = j.get("score")
    if pre_score is not None:
        try:
            pre_score = int(round(float(pre_score)))
        except (TypeError, ValueError):
            pre_score = None
    pay = _extract_pay_min(j, a)
    sal_band = j.get("salary_band") if j.get("salary_band") in _SALARY_LABELS else salary_band(pay)
    emp_type = detect_employer_type(j, a, red_flags=red_flags)
    board = detect_board(j, a)
    track = normalise_track(j.get("track") or a.get("track"), title=str(j.get("title") or a.get("title") or ""))
    if not j.get("track") and not a.get("track") and (j.get("title") or a.get("title")):
        title_job = dict(j, title=j.get("title") or a.get("title"))
        try:
            from . import score
            if prefs is None:
                prefs = score.load_prefs()
            track = "main" if score.classify_track(title_job, prefs) == "dream" else "stopgap"
        except Exception:
            pass
    workstyle = normalise_workstyle(j, a)
    method = normalise_method(a.get("method") or j.get("apply_method") or j.get("method"))
    commute = _commute_verdict(j, prefs=prefs) if include_commute else None
    themes = _gap_themes(j, gaps=gaps) if include_gaps else []
    return {
        "read_likelihood": read_like,
        "pre_score": pre_score,
        "track": track,
        "employer_type": emp_type,
        "source_family": emp_type,
        "board": board,
        "salary_band": sal_band,
        "workstyle": workstyle,
        "commute_verdict": commute,
        "apply_method": method,
        "gap_themes": themes,
    }


def factor_label(key: str) -> str:
    """Human-readable display name for a factor key."""
    if key == "source:agency":
        return "agency roles"
    if key == "source:direct":
        return "direct employer roles"
    if key.startswith("board:"):
        b = key[len("board:"):]
        if b in _BOARD_LABELS:
            return _BOARD_LABELS[b]
        if b.startswith("portal:"):
            return f"{b[len('portal:'):]} portal listings"
        return f"{b} listings"
    if key.startswith("track:"):
        t = key[len("track:"):]
        return _TRACK_LABELS.get(t, f"{t} track")
    if key.startswith("workstyle:"):
        w = key[len("workstyle:"):]
        return _WORKSTYLE_LABELS.get(w, f"{w} roles")
    if key.startswith("salary:"):
        s = key[len("salary:"):]
        return _SALARY_LABELS.get(s, s)
    if key.startswith("method:"):
        m = key[len("method:"):]
        return _METHOD_LABELS.get(m, m)
    if key.startswith("commute:"):
        return f"commute ({key[len('commute:'):]})"
    if key.startswith("gap:"):
        return f"gap: {key[len('gap:'):]}"
    return key


def active_factor_keys(feat: dict) -> list[str]:
    """Binary factor keys active on a feature dict (or shorthand synthetic row)."""
    keys: list[str] = []
    emp = (feat.get("employer_type") or feat.get("source_family") or "").strip().lower()
    if not emp and (feat.get("company") or feat.get("description") or feat.get("is_agency") is not None):
        emp = detect_employer_type(feat)
    if emp in ("agency", "direct"):
        keys.append(f"source:{emp}")
    board = feat.get("board")
    if not board and (feat.get("source") or feat.get("url")):
        board = detect_board(feat)
    if board and str(board).lower() not in ("unknown", "other", "none"):
        keys.append(f"board:{str(board).lower()}")
    track = feat.get("track")
    if track:
        t = normalise_track(track)
        if t in ("main", "stopgap"):
            keys.append(f"track:{t}")
    ws = str(feat.get("workstyle") or feat.get("remote") or "").strip().lower()
    if ws == "field":
        ws = "onsite"
    if ws in ("remote", "hybrid", "onsite"):
        keys.append(f"workstyle:{ws}")
    sb = feat.get("salary_band")
    if sb in _SALARY_LABELS:
        keys.append(f"salary:{sb}")
    elif feat.get("salary_min") or feat.get("salary_text"):
        keys.append(f"salary:{salary_band(_extract_pay_min(feat))}")
    meth = normalise_method(feat.get("apply_method") or feat.get("method"))
    if meth:
        keys.append(f"method:{meth}")
    cv = feat.get("commute_verdict")
    if cv not in (None, ""):
        keys.append(f"commute:{str(cv).strip().lower()}")
    for th in feat.get("gap_themes") or []:
        s = str(th).strip().lower()
        if s:
            keys.append(f"gap:{s}")
    # Preserve deterministic order and dedupe
    out: list[str] = []
    seen: set[str] = set()
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


# ------------------------------------------------------------------ dataset
def _collect_records(c: sqlite3.Connection, today: dt.date | None = None, prefs=None,
                     no_reply_days: int = NO_REPLY_DAYS) -> tuple[list[dict], dict]:
    """Scan applications + outcomes -> (dataset rows, summary counts)."""
    today = today or dt.date.today()
    ensure_tables(c)
    tables = _existing_tables(c)
    if "applications" not in tables:
        empty_summary = _build_summary(0, 0, 0, 0, 0, 0, 0, 0, no_reply_days)
        return [], empty_summary

    apps = [dict(r) for r in c.execute("SELECT * FROM applications ORDER BY app_id")]
    app_job_sub = "SELECT job_id FROM applications WHERE job_id IS NOT NULL"
    jobs = ({r["job_id"]: dict(r) for r in c.execute(f"SELECT * FROM jobs WHERE job_id IN ({app_job_sub})")}
            if "jobs" in tables else {})
    reviews = ({r["job_id"]: dict(r) for r in c.execute(f"SELECT * FROM reviews WHERE job_id IN ({app_job_sub})")}
               if "reviews" in tables else {})
    adreads = ({r["job_id"]: dict(r) for r in c.execute(f"SELECT * FROM advert_reads WHERE job_id IN ({app_job_sub})")}
               if "advert_reads" in tables else {})
    events_by_app: dict[int, list[dict]] = {}
    if "app_events" in tables:
        for r in c.execute("SELECT * FROM app_events ORDER BY at"):
            events_by_app.setdefault(r["app_id"], []).append(dict(r))

    rows: list[dict] = []
    total_submitted = 0
    n_pos = 0
    n_declined = 0
    n_no_reply_21d = 0
    n_excluded_open = 0
    n_no_outcome_logged = 0
    n_withdrawn = 0
    n_with_read = 0

    for a in apps:
        stage = str(a.get("stage") or "applied").strip().lower()
        if stage in IGNORED_STAGES:
            continue
        evs = events_by_app.get(a["app_id"], [])
        kinds = {str(e.get("kind") or "").strip().lower() for e in evs}
        if any(str(e.get("kind") or "").strip().lower() == "closed"
               and str(e.get("source") or "").strip().lower() in ("browser", "fetch", "person") for e in evs):
            continue  # listing closed before submission is not a negative application outcome

        is_pos = (stage in PROGRESS_STAGES) or bool(kinds & PROGRESS_STAGES)
        is_decl = (not is_pos) and ((stage in DECLINED_STAGES) or bool(kinds & DECLINED_STAGES))

        if stage == "withdrawn" and not is_pos:
            n_withdrawn += 1
            continue

        total_submitted += 1
        applied_date = _parse_date(a.get("applied_at"))
        days_since = (today - applied_date).days if applied_date else None

        if is_pos:
            label = 1
            outcome_kind = "progressed"
            n_pos += 1
        elif is_decl:
            label = 0
            outcome_kind = "declined"
            n_declined += 1
        else:
            n_no_outcome_logged += 1
            if days_since is not None and days_since >= no_reply_days:
                label = 0
                outcome_kind = "no_reply_21d"
                n_no_reply_21d += 1
            else:
                n_excluded_open += 1
                continue

        jid = a.get("job_id")
        j = jobs.get(jid) if jid else None
        if j is None:
            j = {"title": a.get("title"), "company": a.get("company"), "url": a.get("url")}
        rv = reviews.get(jid) if jid else None
        ar = adreads.get(jid) if jid else None
        snapshot = _loads(a.get("track_snapshot_json"), {})
        if snapshot:
            feat = {k: snapshot.get(k) for k in (
                "read_likelihood", "pre_score", "track", "employer_type", "source_family", "board",
                "salary_band", "workstyle", "commute_verdict", "apply_method", "gap_themes",
            )}
        else:
            feat = extract_features(j, app=a, review=rv, adread=ar, prefs=prefs)
        if feat["read_likelihood"] is not None:
            n_with_read += 1

        row = {
            "app_id": a["app_id"],
            "job_id": jid,
            "applied_at": a.get("applied_at"),
            "days_since": days_since,
            "outcome_kind": outcome_kind,
            "label": label,
            **feat,
        }
        rows.append(row)

    summary = _build_summary(
        total_submitted=total_submitted,
        n_used=len(rows),
        n_pos=n_pos,
        n_declined=n_declined,
        n_no_reply_21d=n_no_reply_21d,
        n_excluded_open=n_excluded_open,
        n_no_outcome_logged=n_no_outcome_logged,
        n_with_read=n_with_read,
        no_reply_days=no_reply_days,
    )
    summary["withdrawn"] = n_withdrawn
    return rows, summary


def _build_summary(
    total_submitted: int,
    n_used: int,
    n_pos: int,
    n_declined: int,
    n_no_reply_21d: int,
    n_excluded_open: int,
    n_no_outcome_logged: int,
    n_with_read: int,
    no_reply_days: int = NO_REPLY_DAYS,
) -> dict:
    notes: list[dict] = []
    if n_no_outcome_logged > 0:
        verb = "application has" if n_no_outcome_logged == 1 else "applications have"
        notes.append({
            "kind": "missing_outcomes",
            "count": n_no_outcome_logged,
            "text": f"{n_no_outcome_logged} {verb} no outcome logged - log them for better predictions",
            "href": "/#pipeline",
            "link_label": "Log outcomes in Pipeline",
        })
    if n_excluded_open > 0:
        noun = "application is" if n_excluded_open == 1 else "applications are"
        notes.append({
            "kind": "recent_open",
            "count": n_excluded_open,
            "text": (f"{n_excluded_open} open {noun} under {no_reply_days} days old and excluded "
                     f"until a reply arrives or {no_reply_days} days pass."),
        })
    if n_used > 0 and n_with_read < n_used:
        missing_r = n_used - n_with_read
        noun = "application" if missing_r == 1 else "applications"
        notes.append({
            "kind": "unread_apps",
            "count": missing_r,
            "text": (f"{missing_r} {noun} had no full advert read at apply time "
                     f"(excluded from the calibration curve, still used for factor offsets)."),
        })
    if n_used < 20:
        notes.append({
            "kind": "learning",
            "count": n_used,
            "text": (f"Learning ({n_used} outcomes so far): calibration stays close to the advert read "
                     f"and factor offsets stay near zero until you have more history."),
        })
    return {
        "total_applications": total_submitted,
        "n": n_used,
        "positives": n_pos,
        "negatives": n_used - n_pos,
        "declined": n_declined,
        "no_reply_21d": n_no_reply_21d,
        "excluded_open": n_excluded_open,
        "no_outcome_logged": n_no_outcome_logged,
        "with_read": n_with_read,
        "reply_rate": round(100.0 * n_pos / n_used, 1) if n_used else 0.0,
        "confidence": confidence_level(n_used),
        "notes": notes,
    }


def dataset(c: sqlite3.Connection, today: dt.date | None = None, prefs=None,
            no_reply_days: int = NO_REPLY_DAYS) -> list[dict]:
    """One row per application with a known outcome window."""
    rows, _ = _collect_records(c, today=today, prefs=prefs, no_reply_days=no_reply_days)
    return rows


def dataset_summary(c: sqlite3.Connection, today: dt.date | None = None, prefs=None,
                    no_reply_days: int = NO_REPLY_DAYS) -> dict:
    """Outcome counts and data-quality notes for the current database."""
    _, summary = _collect_records(c, today=today, prefs=prefs, no_reply_days=no_reply_days)
    return summary


def confidence_level(n: int) -> str:
    if n < 20:
        return "low"
    if n < 50:
        return "medium"
    return "high"


# ------------------------------------------------------------------ calibration
def _pav(values: list[float], weights: list[float]) -> list[float]:
    """Weighted Pool-Adjacent-Violators (isotonic regression, non-decreasing)."""
    blocks: list[list[float]] = []  # [weighted_sum, total_weight, count]
    for v, w in zip(values, weights):
        wt = max(float(w), 1e-9)
        blocks.append([float(v) * wt, wt, 1.0])
        while len(blocks) >= 2:
            prev, cur = blocks[-2], blocks[-1]
            if prev[0] / prev[1] > cur[0] / cur[1]:
                blocks[-2] = [prev[0] + cur[0], prev[1] + cur[1], prev[2] + cur[2]]
                blocks.pop()
            else:
                break
    out: list[float] = []
    for ws, tw, cnt in blocks:
        mean = ws / tw
        out.extend([mean] * int(cnt))
    return out


def _decile_index(p_read: float) -> int:
    p = max(0.0, min(100.0, float(p_read)))
    if p >= 100.0:
        return 9
    return int(p // 10)


def calibration_curve(rows: list[dict], prior_strength: float = DEFAULT_PRIOR_STRENGTH) -> dict:
    """Fit Beta-Binomial per decile bin + weighted PAV; return JSON-serialisable curve."""
    m = max(0.0, float(prior_strength))
    bin_reads: list[list[float]] = [[] for _ in range(10)]
    bin_pos: list[int] = [0] * 10

    for r in rows or []:
        rl = r.get("read_likelihood")
        if rl is None:
            continue
        lbl = r.get("label")
        if lbl not in (0, 1, False, True):
            continue
        p = max(0.0, min(100.0, float(rl)))
        idx = _decile_index(p)
        bin_reads[idx].append(p)
        if lbl:
            bin_pos[idx] += 1

    raw_means: list[float] = []
    weights: list[float] = []
    prior_centres: list[float] = []
    for b in range(10):
        mid = (b * 10 + 5) / 100.0
        n_b = len(bin_reads[b])
        k_b = bin_pos[b]
        p0 = (sum(bin_reads[b]) / n_b) / 100.0 if n_b > 0 else mid
        prior_centres.append(p0)
        denom = n_b + m
        if denom <= 0:
            post = mid
            wt = 1e-6
        else:
            post = (k_b + m * p0) / denom
            wt = denom
        raw_means.append(post)
        weights.append(wt)

    iso = _pav(raw_means, weights)
    iso = [max(0.0, min(1.0, y)) for y in iso]

    bins = []
    for b in range(10):
        n_b = len(bin_reads[b])
        k_b = bin_pos[b]
        low, high = b * 10, (b + 1) * 10
        mean_pred = round(sum(bin_reads[b]) / n_b, 1) if n_b > 0 else float(low + 5)
        actual = round(100.0 * k_b / n_b, 1) if n_b > 0 else None
        bins.append({
            "bin": b,
            "label": f"{low}–{high}%",
            "low": low,
            "high": high,
            "midpoint": low + 5,
            "n": n_b,
            "positives": k_b,
            "mean_predicted": mean_pred,
            "actual_rate": actual,
            "raw_posterior": round(100.0 * raw_means[b], 2),
            "calibrated_rate": round(100.0 * iso[b], 2),
        })

    return {
        "prior_strength": m,
        "n_read": sum(b["n"] for b in bins),
        "bins": bins,
        "xs": [float(b * 10 + 5) for b in range(10)],
        "ys": [round(100.0 * y, 4) for y in iso],
    }


def calibrator_from_curve(curve: dict | None):
    """Build the callable p_cal = f(p_read) (0..100 -> 0..100) from a curve dict."""
    if not curve or not curve.get("xs") or not curve.get("ys"):
        def identity(p_read: float) -> float:
            return max(0.0, min(100.0, float(p_read)))
        identity.bins = []
        identity.prior_strength = DEFAULT_PRIOR_STRENGTH
        return identity

    xs = [float(x) for x in curve["xs"]]
    ys = [float(y) for y in curve["ys"]]
    # Monotone endpoint extrapolation that reduces to exact identity when no data exists
    slope_lo = max(0.0, (ys[1] - ys[0]) / max(xs[1] - xs[0], 1e-6)) if len(xs) >= 2 else 0.0
    slope_hi = max(0.0, (ys[-1] - ys[-2]) / max(xs[-1] - xs[-2], 1e-6)) if len(xs) >= 2 else 0.0
    y0 = max(0.0, min(ys[0], ys[0] - xs[0] * slope_lo))
    y100 = min(100.0, max(ys[-1], ys[-1] + (100.0 - xs[-1]) * slope_hi))
    px = [0.0] + xs + [100.0]
    py = [y0] + ys + [y100]

    def f(p_read: float) -> float:
        p = max(0.0, min(100.0, float(p_read)))
        for i in range(len(px) - 1):
            x_a, x_b = px[i], px[i + 1]
            if p <= x_b or i == len(px) - 2:
                t = (p - x_a) / (x_b - x_a) if x_b > x_a else 0.0
                return max(0.0, min(100.0, py[i] + t * (py[i + 1] - py[i])))
        return py[-1]

    f.bins = curve.get("bins", [])
    f.prior_strength = curve.get("prior_strength", DEFAULT_PRIOR_STRENGTH)
    return f


def calibrate(rows: list[dict], prior_strength: float = DEFAULT_PRIOR_STRENGTH):
    """Return reliability curve function p_cal = f(p_read) (in percentage points 0..100)."""
    return calibrator_from_curve(calibration_curve(rows, prior_strength=prior_strength))


# ------------------------------------------------------------------ factor model
def _clip_prob(p: float, eps: float = 0.01) -> float:
    return max(eps, min(1.0 - eps, float(p)))


def _logit(p: float) -> float:
    q = _clip_prob(p)
    return math.log(q / (1.0 - q))


def _sigmoid(z: float) -> float:
    if z >= 0:
        ez = math.exp(-min(z, 60.0))
        return 1.0 / (1.0 + ez)
    ez = math.exp(max(z, -60.0))
    return ez / (1.0 + ez)


def _softplus(z: float) -> float:
    if z > 30.0:
        return z
    if z < -30.0:
        return math.exp(z)
    return math.log1p(math.exp(z))


def _effective_l2(n_pos: int, l2: float | None = None) -> float:
    if l2 is not None:
        return max(1e-6, float(l2))
    if n_pos <= 0:
        return BASE_L2 * 1000.0
    if n_pos < POSITIVE_SHRINK_TARGET:
        ratio = POSITIVE_SHRINK_TARGET / float(n_pos)
        return BASE_L2 * (ratio * ratio)
    return BASE_L2


def factors(
    rows: list[dict],
    min_n: int = MIN_FACTOR_N,
    l2: float | None = None,
    calibration: dict | None = None,
) -> dict[str, dict]:
    """Estimate per-factor log-odds offsets with L2-regularised logistic regression.

    Only factors with n >= min_n participate in the regression and can get a non-zero offset.
    Strong L2 shrinkage keeps offsets near 0 when total positives < 20.
    """
    valid = [r for r in (rows or []) if r.get("label") in (0, 1, False, True)]
    if not valid:
        return {}

    counts: Counter[str] = Counter()
    positives: Counter[str] = Counter()
    row_keys: list[list[str]] = []
    ys: list[float] = []
    for r in valid:
        y = 1.0 if r["label"] else 0.0
        ys.append(y)
        ks = active_factor_keys(r)
        row_keys.append(ks)
        for k in ks:
            counts[k] += 1
            if y > 0.5:
                positives[k] += 1

    n_total = len(valid)
    n_pos = int(sum(ys))
    eligible = sorted(k for k, cnt in counts.items() if cnt >= min_n)

    # Zero variance in labels or no eligible factors -> every offset is 0
    if not eligible or n_pos == 0 or n_pos == n_total:
        return {
            k: {
                "key": k,
                "group": k.split(":", 1)[0],
                "label": factor_label(k),
                "n": counts[k],
                "positives": positives[k],
                "rate": round(positives[k] / counts[k], 4) if counts[k] else 0.0,
                "offset": 0.0,
                "active": counts[k] >= min_n,
            }
            for k in sorted(counts)
        }

    cal_fn = calibrator_from_curve(calibration) if calibration is not None else calibrate(valid)
    mean_y = n_pos / float(n_total)
    base_logits: list[float] = []
    for r in valid:
        rl = r.get("read_likelihood")
        p_base = (cal_fn(float(rl)) / 100.0) if rl is not None else mean_y
        base_logits.append(_logit(p_base))

    idx_of = {k: i for i, k in enumerate(eligible)}
    row_idx = [[idx_of[k] for k in ks if k in idx_of] for ks in row_keys]
    d = len(eligible)
    lam = _effective_l2(n_pos, l2=l2)

    # Optimise w[0..d-1] (L2-penalised) + intercept b0 (unpenalised so global drift never leaks into factors)
    w = [0.0] * d
    b0 = 0.0

    def loss_and_grad(w_cur: list[float], b_cur: float) -> tuple[float, list[float], float]:
        loss = 0.5 * lam * sum(v * v for v in w_cur)
        gw = [lam * v for v in w_cur]
        gb = 0.0
        for i in range(n_total):
            z = base_logits[i] + b_cur
            for j in row_idx[i]:
                z += w_cur[j]
            loss += _softplus(z) - ys[i] * z
            diff = _sigmoid(z) - ys[i]
            gb += diff
            for j in row_idx[i]:
                gw[j] += diff
        return loss, gw, gb

    loss, gw, gb = loss_and_grad(w, b0)
    step = 1.0 / (lam + 0.25 * max(n_total, 1))
    for _ in range(400):
        gnorm2 = gb * gb + sum(g * g for g in gw)
        max_g = max([abs(gb)] + [abs(g) for g in gw])
        if max_g < 1e-6:
            break
        # Armijo backtracking line search guarantees monotonic descent on strictly convex loss
        cur_step = step
        accepted = False
        for _bt in range(30):
            w_try = [w[j] - cur_step * gw[j] for j in range(d)]
            b_try = b0 - cur_step * gb
            l_try, gw_try, gb_try = loss_and_grad(w_try, b_try)
            if l_try <= loss - 1e-4 * cur_step * gnorm2 + 1e-12:
                w, b0, loss, gw, gb = w_try, b_try, l_try, gw_try, gb_try
                step = min(cur_step * 1.25, 1.0)
                accepted = True
                break
            cur_step *= 0.5
        if not accepted:
            break

    weights = {eligible[j]: round(w[j], 4) for j in range(d)}
    out: dict[str, dict] = {}
    for k in sorted(counts):
        cnt = counts[k]
        pos = positives[k]
        off = weights.get(k, 0.0) if cnt >= min_n else 0.0
        if abs(off) < 1e-4:
            off = 0.0
        out[k] = {
            "key": k,
            "group": k.split(":", 1)[0],
            "label": factor_label(k),
            "n": cnt,
            "positives": pos,
            "rate": round(pos / cnt, 4) if cnt else 0.0,
            "offset": off,
            "active": cnt >= min_n,
        }
    return out


# ------------------------------------------------------------------ model & cache
def _db_file_sig(c: sqlite3.Connection) -> tuple[str, tuple, bool] | None:
    """Return (db_path, stat_sig, is_racy) for file-backed SQLite DBs, else None."""
    from . import db as dbmod
    return dbmod.db_stat_sig(c)


def _prefs_digest(prefs=None) -> str:
    if prefs is None:
        try:
            from . import score
            prefs = score.load_prefs()
        except Exception:
            prefs = {}
    return hashlib.sha256(
        json.dumps(prefs or {}, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def _data_signature(c: sqlite3.Connection, prefs=None) -> str:
    """Hash every mutable input used to build training rows, not just outcome timestamps."""
    tables = _existing_tables(c)
    digest = hashlib.sha256()
    has_apps = "applications" in tables
    for table in ("applications", "app_events", "jobs", "reviews", "advert_reads"):
        if table not in tables:
            continue
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
        if not cols:
            continue
        order = cols[0]
        if table in ("jobs", "reviews", "advert_reads") and has_apps and "job_id" in cols:
            sql = (f'SELECT * FROM "{table}" '
                   f'WHERE job_id IN (SELECT job_id FROM applications WHERE job_id IS NOT NULL) '
                   f'ORDER BY "{order}"')
        else:
            sql = f'SELECT * FROM "{table}" ORDER BY "{order}"'
        for row in c.execute(sql):
            digest.update(json.dumps(tuple(row), ensure_ascii=False, default=str, separators=(",", ":")).encode("utf-8"))
            digest.update(b"\n")
    digest.update(_prefs_digest(prefs).encode("ascii"))
    return digest.hexdigest()


def fit_model(
    c: sqlite3.Connection,
    today: dt.date | None = None,
    prior_strength: float = DEFAULT_PRIOR_STRENGTH,
    min_n: int = MIN_FACTOR_N,
    l2: float | None = None,
    prefs=None,
) -> dict:
    """Fit calibration curve + factor offsets from DB history."""
    today = today or dt.date.today()
    rows, summary = _collect_records(c, today=today, prefs=prefs)
    curve = calibration_curve(rows, prior_strength=prior_strength)
    facs = factors(rows, min_n=min_n, l2=l2, calibration=curve)
    return {
        "version": 1,
        "computed_at": _now_iso(),
        "as_of": today.isoformat(),
        "data_sig": _data_signature(c, prefs=prefs),
        "n": summary["n"],
        "positives": summary["positives"],
        "confidence": summary["confidence"],
        "prior_strength": prior_strength,
        "min_n": min_n,
        "summary": summary,
        "calibration": curve,
        "factors": facs,
    }


def save_model(c: sqlite3.Connection, model: dict, key: str = "default") -> dict:
    ensure_tables(c)
    computed = model.get("computed_at") or _now_iso()
    c.execute(
        "INSERT OR REPLACE INTO track_model (key, model_json, computed_at) VALUES (?,?,?)",
        (key, json.dumps(model, ensure_ascii=False), computed),
    )
    c.commit()
    invalidate_model_cache()
    return model


def recompute(
    c: sqlite3.Connection | None = None,
    today: dt.date | None = None,
    prior_strength: float = DEFAULT_PRIOR_STRENGTH,
    min_n: int = MIN_FACTOR_N,
    l2: float | None = None,
    prefs=None,
) -> dict:
    """Fit and store the track-record model in DB table `track_model`."""
    own = c is None
    c = c or conn()
    try:
        model = fit_model(c, today=today, prior_strength=prior_strength, min_n=min_n, l2=l2, prefs=prefs)
        return save_model(c, model)
    finally:
        if own:
            c.close()


def _is_fresh(row_computed: str, model: dict, c: sqlite3.Connection, max_age_hours: float, today: dt.date | None,
              prefs=None) -> bool:
    if not row_computed:
        return False
    if today is not None and model.get("as_of") and model.get("as_of") != today.isoformat():
        return False
    try:
        t = dt.datetime.fromisoformat(row_computed[:19])
    except ValueError:
        return False
    ref = dt.datetime.now()
    if (ref - t).total_seconds() > max_age_hours * 3600.0:
        return False
    if today is None and t.date() != ref.date():
        return False
    if "data_sig" in model and model["data_sig"] != _data_signature(c, prefs=prefs):
        return False
    return True


def load_model(
    c: sqlite3.Connection | None = None,
    max_age_hours: float = 24.0,
    force: bool = False,
    today: dt.date | None = None,
    prefs=None,
) -> dict:
    """Return cached model from `track_model` if fresh, otherwise recompute and store."""
    own = c is None
    c = c or conn()
    try:
        db_sig = None if force or c.total_changes else _db_file_sig(c)
        today_key = today.isoformat() if today is not None else dt.date.today().isoformat()
        prefs_sig = _prefs_digest(prefs) if db_sig is not None else None
        if db_sig is not None and not db_sig[2]:
            db_path, stat_sig, _ = db_sig
            cache_key = (stat_sig, prefs_sig, today_key, float(max_age_hours))
            with _MODEL_MEM_LOCK:
                hit = _MODEL_MEM_CACHE.get(db_path)
            if hit is not None and hit[0] == cache_key:
                cached_at, cached_model = hit[1], hit[2]
                if (time.time() - cached_at) <= max_age_hours * 3600.0:
                    return paths._clone_json(cached_model)

        ensure_tables(c)
        if not force:
            row = c.execute("SELECT model_json, computed_at FROM track_model WHERE key='default'").fetchone()
            if row:
                try:
                    cached = json.loads(row["model_json"])
                except ValueError:
                    cached = None
                if isinstance(cached, dict) and _is_fresh(row["computed_at"], cached, c, max_age_hours, today, prefs=prefs):
                    if db_sig is not None and not db_sig[2] and not c.total_changes:
                        db_path, stat_sig, _ = db_sig
                        cache_key = (stat_sig, prefs_sig, today_key, float(max_age_hours))
                        try:
                            computed_ts = dt.datetime.fromisoformat(row["computed_at"][:19]).timestamp()
                        except ValueError:
                            computed_ts = time.time()
                        with _MODEL_MEM_LOCK:
                            _MODEL_MEM_CACHE[db_path] = (cache_key, computed_ts, paths._clone_json(cached))
                    return cached
        model = fit_model(c, today=today, prefs=prefs)
        return save_model(c, model)
    finally:
        if own:
            c.close()


# ------------------------------------------------------------------ prediction
def _infer_is_read(job: dict) -> bool:
    if job.get("is_read") is not None:
        return bool(job["is_read"])
    if job.get("likelihood_override") is not None:
        return not _is_rules_reason(job.get("likelihood_reason"))
    if job.get("read_likelihood") is not None:
        return True
    rv = job.get("review")
    if isinstance(rv, dict) and rv.get("likelihood") is not None:
        return not _is_rules_reason(rv.get("reason"))
    reasons = job.get("reasons")
    if isinstance(reasons, list) and reasons:
        r0 = str(reasons[0] or "")
        if "read full advert" in r0 and not _is_rules_reason(r0):
            return True
    return False


def _job_base_likelihood(job: dict) -> int | None:
    for val in (
        job.get("likelihood_override"),
        job.get("read_likelihood"),
        job.get("likelihood"),
        (job.get("breakdown") or {}).get("likelihood") if isinstance(job.get("breakdown"), dict) else None,
    ):
        if val is not None:
            try:
                return max(0, min(100, int(round(float(val)))))
            except (TypeError, ValueError):
                pass
    return None


def _active_factors(fac_map: dict | None) -> dict[str, tuple[float, dict]]:
    out: dict[str, tuple[float, dict]] = {}
    for k, info in (fac_map or {}).items():
        if not info or not info.get("active"):
            continue
        off = float(info.get("offset") or 0.0)
        if abs(off) > 0.0:
            out[k] = (off, info)
    return out


def _needed_prefixes(active_facs: dict[str, tuple[float, dict]]) -> set[str]:
    prefixes: set[str] = set()
    for k in active_facs:
        idx = k.find(":")
        if idx > 0:
            prefixes.add(k[:idx])
    return prefixes


def _job_factor_keys(job: dict, needed: set[str], prefs=None) -> list[str]:
    """Compute only the factor keys whose prefixes appear in ``needed`` (mirrors extract_features + active_factor_keys)."""
    keys: list[str] = []
    if "source" in needed:
        emp = detect_employer_type(job)
        if emp in ("agency", "direct"):
            keys.append(f"source:{emp}")
    if "board" in needed:
        board = detect_board(job)
        if board and str(board).lower() not in ("unknown", "other", "none"):
            keys.append(f"board:{str(board).lower()}")
    if "track" in needed:
        raw_track = job.get("track")
        track = normalise_track(raw_track, title=str(job.get("title") or ""))
        if not raw_track and job.get("title"):
            try:
                from . import score
                p = score.load_prefs() if prefs is None else prefs
                track = "main" if score.classify_track(job, p) == "dream" else "stopgap"
            except Exception:
                pass
        if track in ("main", "stopgap"):
            keys.append(f"track:{track}")
    if "workstyle" in needed:
        ws = normalise_workstyle(job)
        if ws in ("remote", "hybrid", "onsite"):
            keys.append(f"workstyle:{ws}")
    if "salary" in needed:
        sb = job.get("salary_band") if job.get("salary_band") in _SALARY_LABELS else salary_band(_extract_pay_min(job))
        if sb in _SALARY_LABELS:
            keys.append(f"salary:{sb}")
    if "method" in needed:
        meth = normalise_method(job.get("apply_method") or job.get("method"))
        if meth:
            keys.append(f"method:{meth}")
    if "commute" in needed:
        cv = _commute_verdict(job, prefs=prefs)
        if cv not in (None, ""):
            keys.append(f"commute:{str(cv).strip().lower()}")
    if "gap" in needed:
        gaps = list(job.get("gaps") or job.get("likelihood_gaps") or [])
        for th in _gap_themes(job, gaps=gaps):
            s = str(th).strip().lower()
            if s:
                keys.append(f"gap:{s}")
    if len(keys) <= 1:
        return keys
    out: list[str] = []
    seen: set[str] = set()
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _predict_one(
    job: dict,
    *,
    n: int,
    conf: str,
    curve: dict | None,
    cal_fn,
    bins: list,
    active_facs: dict[str, tuple[float, dict]],
    needed: set[str],
    is_read: bool | None = None,
    prefs=None,
) -> dict:
    read_flag = _infer_is_read(job) if is_read is None else bool(is_read)
    stored_p = _job_base_likelihood(job)
    if stored_p is None:
        return {"read": None, "calibrated": None, "adjusted": None, "because": [], "confidence": conf, "n": n}

    # Keep the model's read value aligned with the displayed likelihood. For an unread
    # estimate, both the input and learned result remain under the existing 65% cap.
    p = stored_p if read_flag else min(stored_p, UNREAD_CAP)
    p_cal_f = cal_fn(float(p))

    matched: list[tuple[str, float, dict]] = []
    total_offset = 0.0
    if active_facs:
        for k in _job_factor_keys(job, needed, prefs=prefs):
            hit = active_facs.get(k)
            if hit is not None:
                off, info = hit
                total_offset += off
                matched.append((k, off, info))

    if abs(total_offset) > 0.0:
        eta = _logit(p_cal_f / 100.0) + total_offset
        p_adj_f = 100.0 * _sigmoid(eta)
    else:
        p_adj_f = p_cal_f

    p_cal = max(0, min(100, int(round(p_cal_f))))
    p_adj = max(0, min(100, int(round(p_adj_f))))
    if not read_flag:
        p_cal = min(p_cal, UNREAD_CAP)
        p_adj = min(p_adj, UNREAD_CAP)

    # Build top 2 human-readable reasons ranked by log-odds impact
    reason_candidates: list[tuple[float, str]] = []
    for _k, off, info in matched:
        if abs(off) < 0.04:
            continue
        pos = int(info.get("positives") or 0)
        cnt = int(info.get("n") or 0)
        word = "reply" if pos == 1 else "replies"
        label = str(info.get("label") or factor_label(_k))
        reason_candidates.append((abs(off), f"{label}: {pos} {word} in {cnt} for you"))

    # Include calibration bin reason if calibration shifted significantly with data in that bin
    bidx = _decile_index(float(p))
    if 0 <= bidx < len(bins):
        binfo = bins[bidx]
        bn = int(binfo.get("n") or 0)
        if bn >= 3 and abs(p_cal - p) >= 4:
            bpos = int(binfo.get("positives") or 0)
            word = "reply" if bpos == 1 else "replies"
            cal_impact = abs(_logit(p_cal_f / 100.0) - _logit(p / 100.0))
            reason_candidates.append((
                cal_impact,
                f"roles rated {binfo['label']}: {bpos} {word} in {bn} for you",
            ))

    reason_candidates.sort(key=lambda x: (-x[0], x[1]))
    because = [txt for _, txt in reason_candidates[:2]]

    return {
        "read": p,
        "calibrated": p_cal,
        "adjusted": p_adj,
        "because": because,
        "confidence": conf,
        "n": n,
    }


def predict(job: dict, model: dict | None, is_read: bool | None = None, prefs=None) -> dict:
    """Calibrate and adjust a job's likelihood using the user's track record.

    Returns {"read", "calibrated", "adjusted", "because", "confidence", "n"}.
    Never lets adjusted exceed 65% for unread roles.
    """
    m = model or {}
    n = int(m.get("n") or 0)
    conf = str(m.get("confidence") or confidence_level(n))
    curve = m.get("calibration")
    cal_fn = calibrator_from_curve(curve)
    bins = (curve or {}).get("bins") or []
    active_facs = _active_factors(m.get("factors"))
    needed = _needed_prefixes(active_facs)
    return _predict_one(
        job, n=n, conf=conf, curve=curve, cal_fn=cal_fn, bins=bins,
        active_facs=active_facs, needed=needed,
        is_read=is_read, prefs=prefs,
    )


def predict_many(jobs: list[dict], model: dict | None, prefs=None) -> dict[str, dict]:
    """Batch predict for a list of jobs, sharing calibration and active-factor setup."""
    m = model or {}
    n = int(m.get("n") or 0)
    conf = str(m.get("confidence") or confidence_level(n))
    curve = m.get("calibration")
    cal_fn = calibrator_from_curve(curve)
    bins = (curve or {}).get("bins") or []
    active_facs = _active_factors(m.get("factors"))
    needed = _needed_prefixes(active_facs)
    return {
        str(j.get("job_id") or ""): _predict_one(
            j, n=n, conf=conf, curve=curve, cal_fn=cal_fn, bins=bins,
            active_facs=active_facs, needed=needed,
            prefs=prefs,
        )
        for j in jobs
    }


# ------------------------------------------------------------------ formatting helpers
def format_line(pred: dict | None) -> str:
    """Plain-text summary line: 'Your track record: 62% -> 48%' (+ learning / reasons)."""
    if not pred or pred.get("read") is None or pred.get("adjusted") is None:
        return ""
    base = f"Your track record: {pred['read']}% -> {pred['adjusted']}%"
    parts = [base]
    if pred.get("confidence") == "low":
        n = int(pred.get("n") or 0)
        noun = "outcome" if n == 1 else "outcomes"
        parts.append(f"(learning - {n} {noun} so far)")
    because = pred.get("because") or []
    if because:
        parts.append("· " + "; ".join(str(b) for b in because))
    return " ".join(parts)


def format_html(pred: dict | None) -> str:
    """Escaped HTML snippet for the jobs board row (empty string if nothing to show)."""
    if not pred or pred.get("read") is None or pred.get("adjusted") is None:
        return ""
    low = pred.get("confidence") == "low"
    cls = "tr-adj tr-low" if low else "tr-adj"
    base = html.escape(f"Your track record: {pred['read']}% -> {pred['adjusted']}%")
    extra = ""
    if low:
        n = int(pred.get("n") or 0)
        noun = "outcome" if n == 1 else "outcomes"
        learning = html.escape(f"(learning - {n} {noun} so far)")
        extra += f' <span class="tr-learn">{learning}</span>'
    because = pred.get("because") or []
    if because:
        why_txt = html.escape("; ".join(str(b) for b in because))
        extra += f' <span class="tr-why">· {why_txt}</span>'
    return f'<div class="{cls}"><span class="tr-num">{base}</span>{extra}</div>'


def report_text(model: dict, prefs=None) -> str:
    """Plain-text report for `jobhunt track-record`."""
    s = model.get("summary") or {}
    n = int(model.get("n") or 0)
    pos = int(model.get("positives") or 0)
    decl = int(s.get("declined") or 0)
    silent = int(s.get("no_reply_21d") or 0)
    conf = str(model.get("confidence") or confidence_level(n))
    lines = [
        f"Track record ({conf} confidence · {n} outcomes: {pos} replies, {decl} declined, {silent} silent 21d+)",
    ]
    if not enabled(prefs):
        lines.append("Note: scoring.track_record is disabled in preferences.json (predictions not shown on board).")

    bins = [b for b in (model.get("calibration") or {}).get("bins") or [] if b.get("n")]
    lines.append("")
    lines.append("Calibration (full advert reads -> actual reply rate):")
    if not bins:
        lines.append("  No full-advert reads with completed outcomes yet (identity prior in use).")
    else:
        lines.append(f"  {'Read bin':<10} {'n':>4}  {'Replies':>7}  {'Actual':>7}  {'Calibrated':>10}")
        for b in bins:
            act = f"{b['actual_rate']:.0f}%" if b.get("actual_rate") is not None else "-"
            cal = f"{b['calibrated_rate']:.0f}%"
            lines.append(f"  {b['label']:<10} {b['n']:>4}  {b['positives']:>7}  {act:>7}  {cal:>10}")

    facs = list((model.get("factors") or {}).values())
    facs.sort(key=lambda f: (0 if f.get("active") and abs(f.get("offset") or 0.0) > 0 else 1,
                             -abs(f.get("offset") or 0.0), -int(f.get("n") or 0), f.get("label") or ""))
    lines.append("")
    lines.append(f"Factors (minimum {model.get('min_n', MIN_FACTOR_N)} applications for a non-zero offset):")
    if not facs:
        lines.append("  No applications with completed outcomes yet.")
    else:
        lines.append(f"  {'Factor':<28} {'n':>4}  {'Replies':>7}  {'Rate':>6}  {'Offset':>8}")
        for f in facs:
            rate_pct = f"{round(100.0 * float(f.get('rate') or 0.0))}%"
            off = float(f.get("offset") or 0.0)
            off_s = f"{off:+.2f}" if f.get("active") else "0.00 (<8)"
            lines.append(f"  {str(f.get('label') or f['key'])[:28]:<28} {f['n']:>4}  {f['positives']:>7}  {rate_pct:>6}  {off_s:>8}")

    notes = s.get("notes") or []
    if notes:
        lines.append("")
        lines.append("Data quality:")
        for note in notes:
            lines.append(f"  - {note['text']}")
    return "\n".join(lines)
