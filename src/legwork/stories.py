"""Story bank: STAR stories (situation, task, action, result) built from the person's real CV facts.

Interview prep points every likely question at one of these stories, so they must be TRUE.
Each story cites the CV lines it comes from (`sources`). A deterministic grounding check then:

  * confirms the role and employer exist in the CV facts;
  * confirms every cited source line is really in the profile;
  * confirms every number in the story (18 people, £2m, 40%, 2019...) appears in the profile.

Anything that fails is listed in the story's `flags` and the story is marked ``unverified`` -
never silently kept as fact. The person edits and approves stories on the /stories page.

Files: ``<home>/profile/stories.json`` (the bank; snapshotted with the profile history) and
``<home>/profile/stories_draft.json`` (AI drafts waiting for the person's approval - the MCP tool
`build_story_bank` only ever writes here).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import uuid

from . import paths

FIELDS = ("situation", "task", "action", "result")
TAGS = ("stakeholders", "process improvement", "data quality", "automation", "reporting", "conflict",
        "safety", "leadership", "training", "customer", "failure/lesson", "change", "compliance")
TAG_WORDS = {
    "stakeholders": ("stakeholder", "director", "manager", "client", "team", "contractor", "shift"),
    "process improvement": ("process", "mapped", "sop", "swimlane", "improv", "standard", "lean"),
    "data quality": ("reconcil", "data", "validation", "accuracy", "exceptions"),
    "automation": ("automat", "python", "power automate", "script", "api"),
    "reporting": ("report", "dashboard", "kpi", "power bi", "pack"),
    "safety": ("safe", "h&s", "iosh", "risk", "permit"),
    "leadership": ("led", "lead", "supervis", "huddle", "shift of"),
    "training": ("train", "coach", "new starter", "induct"),
    "compliance": ("iso", "complian", "audit", "document control"),
}
NUM = re.compile(r"£\s?\d[\d,]*(?:\.\d+)?\s?[kKmM]?|\d[\d,]*(?:\.\d+)?\s?%|\b\d[\d,]*(?:\.\d+)?\b")


# ------------------------------------------------------------------ files
def bank_path():
    return paths.profile_dir() / "stories.json"


def draft_path():
    return paths.profile_dir() / "stories_draft.json"


def _read(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def load() -> list[dict]:
    return list((_read(bank_path(), {}) or {}).get("stories") or [])


def load_drafts() -> list[dict]:
    return list((_read(draft_path(), {}) or {}).get("stories") or [])


def save(stories: list[dict], reason: str) -> str:
    """Snapshot the profile (incl. stories.json) first, then write the bank. Returns the snapshot id."""
    from . import profile
    ts = profile.snapshot(reason)
    _write(bank_path(), {"updated_at": dt.datetime.now().isoformat(timespec="seconds"), "stories": stories})
    return ts


def save_drafts(stories: list[dict]):
    _write(draft_path(), {"created_at": dt.datetime.now().isoformat(timespec="seconds"), "stories": stories})


def get(story_id: str) -> dict | None:
    return next((s for s in load() if s.get("id") == story_id), None)


# ------------------------------------------------------------------ grounding
def corpus() -> str:
    """Everything a story may be traced back to: CV facts + candidate notes + private notes."""
    from . import advert_read
    return advert_read.profile_text() + "\n" + advert_read.notes_text()


def _numkey(s: str) -> str:
    s = s.lower().replace(",", "").replace(" ", "").replace("£", "")
    if s.endswith("k") and s[:-1].replace(".", "").isdigit():
        try:
            return str(int(float(s[:-1]) * 1000))
        except ValueError:
            return s
    return s.rstrip("%") + ("%" if s.endswith("%") else "")


def numbers(text: str) -> set[str]:
    return {_numkey(m.group(0)) for m in NUM.finditer(text or "") if m.group(0).strip()}


def ungrounded_numbers(text: str, corpus_text: str) -> list[str]:
    have = numbers(corpus_text)
    # also accept the bare number for "40%" vs "40" and thousands written in full vs "k"
    bare = {n.rstrip("%") for n in have}
    out = []
    for m in NUM.finditer(text or ""):
        k = _numkey(m.group(0))
        if k in have or k.rstrip("%") in bare:
            continue
        if len(k.rstrip("%")) == 1 and not m.group(0).strip().startswith("£"):   # "one", "2 rounds" -> too noisy
            continue
        out.append(m.group(0).strip())
    return out


def _role_ok(role: str, employer: str, facts: dict) -> bool:
    n = lambda s: re.sub(r"[^a-z0-9 ]+", " ", str(s or "").lower()).split()
    rset, eset = set(n(role)), set(n(employer))
    for r in facts.get("roles", []):
        rt, re_ = set(n(r["title"])), set(n(r["employer"]))
        if rset and eset and rset <= rt | re_ and eset <= re_ | rt:
            return True
        if rset and rset == rt and (not eset or eset & re_):
            return True
    return False


def ground_story(s: dict, facts: dict, text: str) -> dict:
    """Return a copy with `flags` (why it can't be trusted yet) and `status`."""
    from .cv_ai import grounded, _norm_text, _tokens, _compact
    norm, toks, comp = _norm_text(text), set(_tokens(text)), _compact(text)
    out = dict(s)
    flags = []
    if not _role_ok(s.get("role", ""), s.get("employer", ""), facts):
        flags.append(f"role '{s.get('role', '')} - {s.get('employer', '')}' is not in your CV")
    srcs = [x for x in (s.get("sources") or []) if str(x).strip()]
    if not srcs:
        flags.append("no CV line cited as the source")
    for src in srcs:
        if not grounded(str(src), norm, toks, 0.8, comp):
            flags.append(f"cited line not found in your CV: '{str(src)[:80]}'")
    body = " ".join(str(s.get(f) or "") for f in FIELDS)
    for num in ungrounded_numbers(body, text):
        flags.append(f"'{num}' does not appear in your CV facts")
    out["flags"] = flags
    if out.get("status") != "approved" or flags:
        out["status"] = "unverified" if flags else (out.get("status") if out.get("status") == "approved" else "draft")
    return out


def tags_for(text: str) -> list[str]:
    t = (text or "").lower()
    return [k for k, words in TAG_WORDS.items() if any(w in t for w in words)][:4]


# ------------------------------------------------------------------ building
PROMPT = """TASK: STORY_BANK
Write interview STAR stories (situation, task, action, result) for this person, using ONLY the CV facts below.
Rules:
- One story per real achievement. Never invent people, numbers, employers, tools or results that are not in the facts.
- If the result is not stated in the facts, say what changed in plain words without inventing a number.
- `sources` must copy, word for word, the CV line(s) each story comes from.
- Write in the first person, plain British English, 1-3 sentences per field.
Return ONLY JSON: {"stories": [{"title": "...", "role": "job title", "employer": "...", "situation": "...",
 "task": "...", "action": "...", "result": "...", "tags": [from: %TAGS%], "sources": ["exact CV line"]}]}

=== CV FACTS ===
%FACTS%
"""


def _facts():
    from . import profile
    return profile.facts(profile.load_content())


def _facts_text(facts: dict) -> str:
    rows = []
    for r in facts.get("roles", []):
        rows.append(f"ROLE: {r['title']} - {r['employer']} ({r['dates']})")
        rows += [f"  - {b}" for b in r.get("bullets", [])]
    if facts.get("skills"):
        rows.append("SKILLS: " + ", ".join(facts["skills"]))
    if facts.get("certs"):
        rows.append("CERTIFICATIONS: " + "; ".join(facts["certs"]))
    return "\n".join(rows)


def rules_stories(facts: dict) -> list[dict]:
    """No-AI fallback: one plain story per CV bullet (always grounded - it IS the CV line)."""
    out = []
    for r in facts.get("roles", []):
        for b in r.get("bullets", []):
            out.append({"title": b[:60].rstrip(" ,.;") + ("…" if len(b) > 60 else ""), "role": r["title"],
                        "employer": r["employer"], "situation": f"As {r['title']} at {r['employer']} ({r['dates']}).",
                        "task": "", "action": b, "result": "", "tags": tags_for(b), "sources": [b]})
    return out


def _clean(d: dict) -> dict:
    s = {k: re.sub(r"\s+", " ", str(d.get(k) or "")).strip()[:700] for k in ("title", "role", "employer") + FIELDS}
    s["title"] = s["title"][:90] or (s["action"][:60] + "…")
    s["tags"] = [t for t in (d.get("tags") or []) if isinstance(t, str) and t.lower() in TAGS][:5] or tags_for(
        " ".join(s[f] for f in FIELDS))
    s["sources"] = [str(x)[:400] for x in (d.get("sources") or []) if str(x).strip()][:4]
    return s


def build(provider=None, log=print) -> dict:
    """Draft stories (AI or rules), ground them and return {"stories", "method", "flagged"} - NOT saved
    to the bank. Callers decide: the CLI/dashboard show them for approval."""
    facts = _facts()
    if not facts.get("roles"):
        return {"stories": [], "method": "none", "flagged": 0,
                "error": "No CV facts yet - run `legwork setup` or fill in your CV on the Profile page."}
    text = corpus()
    method = "rules"
    raw = []
    if provider is not None:
        try:
            d = provider.json(PROMPT.replace("%TAGS%", ", ".join(TAGS)).replace("%FACTS%", _facts_text(facts)))
            raw = d.get("stories") if isinstance(d, dict) else d
            if not isinstance(raw, list) or not raw:
                raise ValueError("no stories in the reply")
            method = f"ai:{getattr(provider, 'key', 'ai')}"
        except Exception as e:
            log(f"  story bank: AI draft failed ({e}) - using one story per CV line")
            raw = []
    if not raw:
        raw = rules_stories(facts)
    stories = []
    for d in raw[:24]:
        if not isinstance(d, dict):
            continue
        s = _clean(d)
        s["id"] = "st-" + uuid.uuid4().hex[:8]
        s["status"] = "draft"
        stories.append(ground_story(s, facts, text))
    return {"stories": stories, "method": method, "flagged": sum(1 for s in stories if s["flags"])}


def regrounded(stories: list[dict]) -> list[dict]:
    facts, text = _facts(), corpus()
    return [ground_story(s, facts, text) for s in stories]


def approve(story_id: str) -> dict:
    """Approve one story. A story with flags can't be approved until it's edited so the flags clear."""
    bank = load()
    for i, s in enumerate(bank):
        if s.get("id") == story_id:
            g = regrounded([s])[0]
            if g["flags"]:
                return {"ok": False, "error": "Fix the flagged parts first: " + "; ".join(g["flags"][:3])}
            g["status"] = "approved"
            bank[i] = g
            save(bank, f"approved story {story_id}")
            return {"ok": True, "story": g}
    return {"ok": False, "error": "no such story"}


def edit(story_id: str, fields: dict) -> dict:
    bank = load()
    for i, s in enumerate(bank):
        if s.get("id") == story_id:
            s = dict(s)
            for k in ("title",) + FIELDS:
                if k in fields:
                    v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(fields[k] or "")).strip()
                    s[k] = v[:700]
            if isinstance(fields.get("tags"), list):
                s["tags"] = [t for t in fields["tags"] if t in TAGS][:5]
            if isinstance(fields.get("sources"), list):
                s["sources"] = [str(x)[:400] for x in fields["sources"] if str(x).strip()][:4]
            s["edited"] = True
            s["status"] = "draft"
            g = regrounded([s])[0]
            bank[i] = g
            save(bank, f"edited story {story_id}")
            return {"ok": True, "story": g}
    return {"ok": False, "error": "no such story"}


def remove(story_id: str) -> dict:
    bank = load()
    keep = [s for s in bank if s.get("id") != story_id]
    if len(keep) == len(bank):
        return {"ok": False, "error": "no such story"}
    save(keep, f"removed story {story_id}")
    return {"ok": True}


def accept_drafts(ids: list[str] | None = None) -> dict:
    """Move drafted stories (all, or the chosen ids) into the bank, keeping the bank's edited stories."""
    drafts = load_drafts()
    chosen = [s for s in drafts if ids is None or s.get("id") in set(ids)]
    if not chosen:
        return {"ok": False, "error": "nothing to add"}
    bank = load()
    have = {(s.get("title", "").lower(), s.get("role", "").lower()) for s in bank}
    added = [s for s in regrounded(chosen) if (s.get("title", "").lower(), s.get("role", "").lower()) not in have]
    save(bank + added, f"added {len(added)} drafted stories")
    rest = [s for s in drafts if s not in chosen]
    if rest:
        save_drafts(rest)
    else:
        draft_path().unlink(missing_ok=True)
    return {"ok": True, "added": len(added)}


def for_prompt(stories: list[dict] | None = None, limit=20) -> str:
    stories = load() if stories is None else stories
    rows = []
    for s in stories[:limit]:
        flag = " [UNVERIFIED - don't rely on the flagged parts]" if s.get("flags") else ""
        rows.append(f"[{s['id']}] {s.get('title', '')} ({s.get('role', '')}, {s.get('employer', '')}){flag}\n"
                    f"  S: {s.get('situation', '')}\n  T: {s.get('task', '')}\n  A: {s.get('action', '')}\n"
                    f"  R: {s.get('result', '')}\n  tags: {', '.join(s.get('tags') or [])}")
    return "\n".join(rows) or "(no stories yet)"
