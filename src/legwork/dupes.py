"""Cross-source duplicate detection: the same role listed by Indeed + LinkedIn + JobSpy + e-mail alerts + Adzuna.

Same match key = same role. Rows are never deleted: one canonical row stays on the board and the
others get ``duplicate_of=<canonical job_id>`` (hidden from the board, digest, coverage and read
candidates). The canonical row records where else the role was seen (``also_json``) so the UI can
show "also on: LinkedIn, Indeed". Reads, status and applications carry over to the canonical row.

Matching is deliberately strict (no fuzzy guessing):
  * title (noise like "(remote)", "hybrid", "- 12 month FTC" dropped; seniority words kept)
  * company (ltd / limited / plc / uk / group dropped; "&" -> "and"). An agency copy and an
    employer copy have different company names, so they stay separate.
  * town: different towns are different vacancies ("Team Leader" at one chain in five towns).
    A missing location on one side matches only when the other fields match and both were posted
    within 14 days of each other.
Two copies that both have applications are never merged (logged instead).
"""
from __future__ import annotations

import datetime as dt
import json
import re

from . import db

POSTED_WINDOW_DAYS = 14
_NOISE = (r"remote|hybrid|ftc|fixed[\s-]*term|\d+[\s-]*months?|\d+[\s-]*mth|contract|temporary|temp|permanent|"
          r"part[\s-]*time|full[\s-]*time|wfh|home[\s-]*based|work from home|urgent|immediate start|immediately")
_NOISE_PAREN = re.compile(r"[\(\[][^)\]]*\b(?:" + _NOISE + r")\b[^)\]]*[\)\]]", re.I)
_NOISE_DASH = re.compile(r"\s[-–—|:/]\s[^-–—|]*\b(?:" + _NOISE + r")\b.*$", re.I)
_NOISE_WORD = re.compile(r"\b(?:remote|hybrid|wfh)\b", re.I)
_CO_SUFFIX = re.compile(r"\b(?:ltd|limited|plc|llp|inc|uk|group|co)\b", re.I)
_VAGUE_LOC = {"uk", "united kingdom", "england", "scotland", "wales", "great britain", "gb", "britain", "anywhere",
              "nationwide", "various", "multiple locations", "flexible"}
_UNKNOWN_CO = {"", "unknown", "company n/a", "n/a", "confidential", "not specified"}
HIDE_SQL = "duplicate_of IS NULL"
# statuses that carry over from a hidden copy to the canonical row (dead/closed links stay with the copy)
CARRY = ("applied", "shortlisted", "skipped", "rejected")
READ_TABLES = ("advert_reads", "adverts", "reviews")


# ------------------------------------------------------------------ normalisation
def norm_title(t) -> str:
    s = str(t or "")
    s = _NOISE_PAREN.sub(" ", s)
    s = _NOISE_DASH.sub(" ", s)
    s = _NOISE_WORD.sub(" ", s)
    s = re.sub(r"[^a-z0-9+#/ ]+", " ", s.lower().replace("&", " and "))
    s = s.replace("/", " ")
    return " ".join(s.split())


def norm_company(c):
    s = str(c or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = _CO_SUFFIX.sub(" ", s)
    s = " ".join(s.split())
    return None if s in _UNKNOWN_CO else s


def norm_location(loc):
    """Town-level: 'remote' for remote roles, None when missing or only a country/region."""
    s = str(loc or "").lower().strip()
    if not s:
        return None
    if re.search(r"\bremote\b|work(ing)? from home|\bwfh\b", s):
        return "remote"
    s = re.sub(r"\([^)]*\)", " ", s)
    s = s.split(",")[0]
    s = re.sub(r"\b[a-z]{1,2}\d[a-z\d]?\s*\d[a-z]{2}\b", " ", s)         # postcode
    s = re.sub(r"\b(?:city of|greater|hybrid)\b", " ", s)
    s = " ".join(re.sub(r"[^a-z ]+", " ", s).split())
    return None if (not s or s in _VAGUE_LOC) else s


def match_key(job):
    """(title, company, town) or None when the job can't be matched safely (no title / unknown company)."""
    t, c = norm_title(job.get("title")), norm_company(job.get("company"))
    if not t or not c:
        return None
    return (t, c, norm_location(job.get("location")))


def _posted(job):
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(job.get("posted") or ""))
    try:
        return dt.date.fromisoformat(m.group(0)) if m else None
    except ValueError:
        return None


def _near(a, b) -> bool:
    pa, pb = _posted(a), _posted(b)
    return bool(pa and pb and abs((pa - pb).days) <= POSTED_WINDOW_DAYS)


# ------------------------------------------------------------------ grouping
def cluster(jobs):
    """Group dict rows into same-role clusters (lists of size > 1 only)."""
    by_tc = {}
    for j in jobs:
        k = match_key(j)
        if k:
            by_tc.setdefault(k[:2], []).append((k[2], j))
    out = []
    for rows in by_tc.values():
        known, unknown = {}, []
        for loc, j in rows:
            (known.setdefault(loc, []) if loc else unknown).append(j)
        groups = [list(v) for v in known.values()]
        if unknown:
            if len(groups) == 1:           # one town known: unknown-town copies join if posted close by
                near = [u for u in unknown if any(_near(u, g) for g in groups[0])]
                groups[0] += near
            elif not groups:               # nothing has a town: chain by posted date
                unknown.sort(key=lambda j: str(j.get("posted") or ""))
                cur = [unknown[0]]
                for u in unknown[1:]:
                    if _near(u, cur[-1]):
                        cur.append(u)
                    else:
                        groups.append(cur)
                        cur = [u]
                groups.append(cur)
            # several known towns: ambiguous, leave the unknown-town copies alone
        out += [g for g in groups if len(g) > 1]
    return out


def _url_rank(j) -> int:
    u, s = str(j.get("url") or "").lower(), str(j.get("source") or "").lower()
    return 2 if ("adzuna." in u or s == "adzuna") else 0


def _pick(group, apps, reads):
    def rank(j):
        return (0 if j["job_id"] in apps else 1, 0 if j["job_id"] in reads else 1, 1 if j.get("excluded") else 0,
                _url_rank(j), -len(j.get("description") or ""), str(j.get("first_seen") or "9999"), j["job_id"])
    return sorted(group, key=rank)


def _ids(c, sql):
    try:
        return {r[0] for r in c.execute(sql)}
    except Exception:
        return set()


# ------------------------------------------------------------------ apply
def apply(conn=None, dry_run=False) -> dict:
    """Find duplicate groups among visible rows and (unless dry_run) merge them. Idempotent.

    Returns {groups: [{canonical, hidden: [...]}], hidden, blocked: [...], visible_before, visible_after}."""
    from . import advert_read
    conn = conn or advert_read.conn()
    db.ensure_columns(conn)
    rows = [dict(r) for r in conn.execute("SELECT * FROM jobs WHERE duplicate_of IS NULL")]
    apps = _ids(conn, "SELECT DISTINCT job_id FROM applications WHERE job_id IS NOT NULL")
    reads = _ids(conn, "SELECT job_id FROM advert_reads") | _ids(conn, "SELECT job_id FROM reviews")
    report = {"groups": [], "hidden": 0, "blocked": [], "visible_before": len(rows)}
    for g in cluster(rows):
        ordered = _pick(g, apps, reads)
        with_apps = [j for j in g if j["job_id"] in apps]
        if len(with_apps) > 1:
            report["blocked"].append({"title": g[0].get("title"), "company": g[0].get("company"),
                                      "reason": "several copies have applications - left alone",
                                      "job_ids": [j["job_id"] for j in g]})
            continue
        canon, rest = ordered[0], ordered[1:]
        report["groups"].append({"canonical": canon["job_id"], "title": canon.get("title"), "company": canon.get("company"),
                                 "hidden": [j["job_id"] for j in rest],
                                 "sources": sorted({str(j.get("source") or "") for j in g})})
        report["hidden"] += len(rest)
        if not dry_run:
            _merge(conn, canon, rest)
    report["visible_after"] = report["visible_before"] - report["hidden"]
    if not dry_run:
        conn.commit()
    return report


def _merge(conn, canon, rest):
    cid = canon["job_id"]
    for d in rest:
        did = d["job_id"]
        conn.execute("UPDATE jobs SET duplicate_of=? WHERE job_id=?", (cid, did))
        conn.execute("UPDATE jobs SET duplicate_of=? WHERE duplicate_of=?", (cid, did))   # earlier chains
        for t in READ_TABLES:                      # a read on any copy is never lost
            try:
                cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})")]
                have = conn.execute(f"SELECT 1 FROM {t} WHERE job_id=?", (cid,)).fetchone()
                src = conn.execute(f"SELECT * FROM {t} WHERE job_id=?", (did,)).fetchone()
                if src is not None and not have:
                    vals = [cid if c == "job_id" else src[i] for i, c in enumerate(cols)]
                    conn.execute(f"INSERT INTO {t} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            except Exception:
                continue
        cur = conn.execute("SELECT status FROM jobs WHERE job_id=?", (cid,)).fetchone()
        if (cur[0] or "new") == "new":
            st = conn.execute("SELECT status FROM jobs WHERE job_id=?", (did,)).fetchone()[0]
            if st in CARRY:
                conn.execute("UPDATE jobs SET status=? WHERE job_id=?", (st, cid))
    alt = [{"job_id": r[0], "source": r[1], "url": r[2]} for r in conn.execute(
        "SELECT job_id, source, url FROM jobs WHERE duplicate_of=? ORDER BY first_seen, job_id", (cid,))]
    conn.execute("UPDATE jobs SET also_json=? WHERE job_id=?", (json.dumps(alt), cid))


def also_on(job, labels: dict) -> list[str]:
    """Display labels of the other sources this role was seen on, for the 'also on' chips."""
    raw = job.get("also_json")
    if not raw or raw == "[]":
        return []
    try:
        alts = json.loads(raw)
    except ValueError:
        return []
    own = str(job.get("source") or "").lower()
    out = []
    for a in alts:
        s = str(a.get("source") or "").lower()
        lab = labels.get(s, s or "seed")
        if s != own and lab not in out:
            out.append(lab)
    return out


def describe(report) -> str:
    lines = [f"{len(report['groups'])} duplicate group(s), {report['hidden']} extra row(s) "
             f"({report['visible_before']} visible -> {report['visible_after']})"]
    for g in report["groups"][:40]:
        lines.append(f"  {g['title']} - {g['company']}: keep {g['canonical']}, hide {len(g['hidden'])} "
                     f"({', '.join(g['sources'])})")
    for b in report["blocked"]:
        lines.append(f"  LEFT ALONE {b['title']} - {b['company']}: {b['reason']}")
    return "\n".join(lines)
