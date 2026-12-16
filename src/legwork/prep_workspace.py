"""The interview prep workspace: hub, readiness, focused practice with scores, and the day-of one-pager.

Everything here sits on top of the prep pack (``interview_prep``) and the story bank (``stories``):

* ``hub_rows()``      - every application at screening / assessment / interview, with its date (if the
                        person entered one), a countdown and a readiness meter.
* ``readiness(p)``    - four things that make someone ready: pack sections reviewed, stories approved,
                        some practice done, questions-to-ask chosen.
* ``practise(...)``   - one question, one answer: the person's AI scores it 1-5 with feedback on STAR
                        structure, specifics, length and ONE improvement (rules fallback without AI).
                        Attempts are saved to the pack. This never touches settings: it is a plain AI
                        call with no tools, separate from the chat panel.
* ``day_of(p)``       - the printable / phone-friendly one-pager. Every line passes the person's
                        banned-phrase filter (e.g. "never say 'made redundant'") before it is shown.
"""
from __future__ import annotations

import datetime as dt
import re

from . import interview_prep as ip

PRACTICE = """TASK: PRACTICE_FEEDBACK
You are an experienced UK interviewer coaching a candidate. Score ONE answer and give brief, kind, specific feedback.
Judge only what is written. Do not invent facts about the candidate or the employer.
Return ONLY JSON:
{"score": 1-5, "structure": "one line on STAR (situation, task, action, result)",
 "specifics": "one line on how concrete it is (names, numbers, what THEY did)",
 "length": "one line - too short / about right / too long for 1.5-2 minutes spoken",
 "improvement": "the ONE change that would most improve it"}
Scale: 1 = doesn't answer the question; 2 = vague or no clear action; 3 = OK but missing a result or specifics;
4 = clear STAR with a result; 5 = clear, specific, well-paced, ends on a result that matters to this role.
ROLE: %TITLE% at %COMPANY%
QUESTION: %Q%
ANSWER: %A%"""

WEAK_SCORE = 2          # answers at or below this go on the "revisit" list
CLEAN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _today() -> dt.date:
    return dt.date.today()


# ------------------------------------------------------------------ readiness
def readiness(p: dict | None, bank: list[dict] | None = None) -> dict:
    """{"pct": 0-100, "items": [{"key", "label", "done", "detail", "weight"}]}."""
    from . import stories
    p = p or {}
    bank = stories.load() if bank is None else bank
    secs = [k for k in ip.SECTION_KEYS if (p.get("sections") or {}).get(k)]
    reviewed = [k for k in secs if k in (p.get("reviewed") or {})]
    approved = [s for s in bank if s.get("status") == "approved"]
    practice = p.get("practice") or []
    mock = (p.get("mock") or {})
    practised = bool(practice) or bool(mock.get("cli")) or bool(mock.get("conv_ids"))
    chosen = p.get("ask_chosen") or []
    items = [
        {"key": "sections", "label": "Pack read through", "weight": 40,
         "done": bool(secs) and len(reviewed) == len(secs),
         "frac": (len(reviewed) / len(secs)) if secs else 0.0,
         "detail": f"{len(reviewed)} of {len(secs)} sections reviewed" if secs else "no pack yet"},
        {"key": "stories", "label": "Stories ready", "weight": 20,
         "done": len(approved) >= 3, "frac": min(1.0, len(approved) / 3),
         "detail": f"{len(approved)} approved in your story bank (3+ is ideal)"},
        {"key": "practice", "label": "Practised out loud", "weight": 25,
         "done": practised, "frac": 1.0 if practised else 0.0,
         "detail": (f"{len(practice)} practice answer(s)" if practice else ("mock interview done" if practised else "not yet"))},
        {"key": "ask", "label": "Questions to ask chosen", "weight": 15,
         "done": bool(chosen), "frac": 1.0 if chosen else 0.0,
         "detail": f"{len(chosen)} picked" if chosen else "pick 2-3"},
    ]
    pct = round(sum(i["weight"] * i["frac"] for i in items))
    return {"pct": int(pct), "items": items}


# ------------------------------------------------------------------ hub
def _when(p: dict | None) -> dt.datetime | None:
    w = ((p or {}).get("inputs") or {}).get("when")
    try:
        return dt.datetime.fromisoformat(str(w)) if w else None
    except ValueError:
        return None


def countdown(when: dt.datetime | None, today: dt.date | None = None) -> str:
    if not when:
        return "date not set"
    days = (when.date() - (today or _today())).days
    if days < 0:
        return f"{-days} day{'s' if days != -1 else ''} ago"
    if days == 0:
        return f"today at {when:%H:%M}"
    if days == 1:
        return f"tomorrow at {when:%H:%M}"
    return f"in {days} days"


def hub_rows() -> list[dict]:
    """Applications at a prep stage (soonest interview first, then most recent), with pack state + readiness."""
    from . import stories
    c = ip._db()
    rows = c.execute("SELECT app_id, job_id, title, company, stage, applied_at FROM applications "
                     "WHERE lower(coalesce(stage,'')) IN (%s) ORDER BY applied_at DESC" % ",".join("?" * len(ip.PREP_STAGES)),
                     ip.PREP_STAGES).fetchall()
    bank = stories.load()
    out = []
    for r in rows:
        key = ip.key_for(app_id=r["app_id"])
        p = ip.load_pack(key)
        w = _when(p)
        st = (p or {}).get("status") or "none"
        if st == "ready" and not (p or {}).get("sections"):
            st = "none"
        out.append({"app_id": r["app_id"], "job_id": r["job_id"], "key": key, "title": (p or {}).get("title") or r["title"],
                    "company": (p or {}).get("company") or r["company"], "stage": r["stage"], "when": w.isoformat() if w else None,
                    "countdown": countdown(w), "pack": st, "ready": readiness(p, bank) if p and p.get("sections") else None,
                    "format": ((p or {}).get("inputs") or {}).get("format") or ""})
    soon = lambda x: (0, x["when"]) if x["when"] and x["when"][:10] >= _today().isoformat() else (1, "")
    out.sort(key=soon)
    return out


# ------------------------------------------------------------------ section review + questions to ask
def review_section(key: str, section: str, on: bool = True) -> dict:
    if section not in ip.SECTION_KEYS:
        raise ValueError("unknown section")
    p = ip.load_pack(key)
    if not p or not (p.get("sections") or {}).get(section):
        raise ValueError("no such section in this pack")
    rv = dict(p.get("reviewed") or {})
    if on:
        rv[section] = ip.now()
    else:
        rv.pop(section, None)
    p["reviewed"] = rv
    return ip.save_pack(p)


def ask_options(p: dict) -> list[str]:
    """The pack's 'questions to ask them', as a list."""
    txt = ((p.get("sections") or {}).get("ask_them") or {}).get("text") or ""
    return [re.sub(r"^[-*]\s+", "", ln).strip() for ln in txt.splitlines() if re.match(r"^\s*[-*]\s+\S", ln)][:12]


def choose_ask(key: str, chosen: list) -> dict:
    p = ip.load_pack(key)
    if not p:
        raise ValueError("no pack yet")
    opts = ask_options(p)
    keep = [CLEAN.sub("", str(x)).strip()[:300] for x in (chosen or []) if str(x).strip()][:6]
    p["ask_chosen"] = [x for x in keep if x in opts or len(x) > 3]   # their own wording is allowed too
    return ip.save_pack(p)


# ------------------------------------------------------------------ practice
def questions(p: dict) -> list[str]:
    return ip.mock_questions(p)


def rules_score(answer: str) -> dict:
    """No-AI scoring: the same checks as the CLI mock's rules feedback, turned into 1-5."""
    a = (answer or "").strip()
    words = len(a.split())
    low = a.lower()
    action = bool(re.search(r"\bi (led|built|mapped|ran|set up|automated|fixed|found|wrote|trained|reconciled|managed|"
                            r"created|designed|delivered|introduced|changed|improved|reduced)", low))
    result = bool(re.search(r"\d|result|so that|which meant|saved|reduced|improved|now |cut|faster|fewer", low))
    score = 1 if words < 15 else 2
    if words >= 40 or (action and result and words >= 20):
        score = 3          # a short answer with a clear action and a result is OK - it just needs more
    if action and result and 40 <= words <= 260:
        score = 4
    if action and result and 80 <= words <= 260 and re.search(r"\d", low):
        score = 5
    length = ("too short - aim for about 1.5-2 minutes" if words < 60 else
              "too long - lead with what you did" if words > 260 else "about right")
    return {"score": score, "structure": "clear action and result" if action and result else
            ("say what YOU did ('I mapped…')" if not action else "finish with the result - what was better afterwards"),
            "specifics": "has numbers or concrete detail" if re.search(r"\d", low) else "add one concrete detail (a number, a name, a tool)",
            "length": length, "improvement": ip.rules_feedback(a), "method": "rules"}


def _clamp_score(v) -> int:
    try:
        return max(1, min(5, int(round(float(v)))))
    except (TypeError, ValueError):
        return 0


def feedback(p: dict, q: str, answer: str, provider=None) -> dict:
    """Score one answer. AI if available, else rules. Banned phrases are stripped from the feedback text."""
    fb = None
    if provider is not None and answer.strip():
        try:
            r = provider.json(PRACTICE.replace("%TITLE%", str(p.get("title") or "")).replace("%COMPANY%", str(p.get("company") or ""))
                              .replace("%Q%", q[:600]).replace("%A%", answer[:4000]))
            if isinstance(r, dict) and _clamp_score(r.get("score")):
                fb = {k: str(r.get(k) or "")[:400] for k in ("structure", "specifics", "length", "improvement")}
                fb["score"] = _clamp_score(r.get("score"))
                fb["method"] = "ai"
        except Exception:
            fb = None
    fb = fb or rules_score(answer)
    banned = p.get("banned") or ip.banned_phrases()
    for k in ("structure", "specifics", "length", "improvement"):
        fb[k] = " ".join(s for s in re.split(r"(?<=[.!?])\s+", fb.get(k) or "") if not any(b.lower() in s.lower() for b in banned))
    return fb


def practise(key: str, qi: int, answer: str, provider=None, seconds: int | None = None) -> dict:
    """Record one practice attempt for question `qi` and return it (with feedback + score)."""
    p = ip.load_pack(key)
    if not p or not p.get("sections"):
        raise ValueError("build the prep pack first")
    qs = questions(p)
    if not 0 <= int(qi) < len(qs):
        raise ValueError("no such question")
    a = CLEAN.sub("", str(answer or "")).strip()[:6000]
    if not a:
        raise ValueError("write (or dictate) an answer first")
    fb = feedback(p, qs[int(qi)], a, provider)
    att = {"qi": int(qi), "q": qs[int(qi)], "answer": a, "at": ip.now(),
           "seconds": int(seconds) if isinstance(seconds, (int, float)) and 0 < seconds < 7200 else None, **fb}
    p["practice"] = (p.get("practice") or []) + [att]
    p["practice"] = p["practice"][-200:]
    ip.save_pack(p)
    return att


def latest_by_question(p: dict) -> dict:
    out = {}
    for a in p.get("practice") or []:
        out[a["qi"]] = a
    return out


def weak_answers(p: dict) -> list[dict]:
    return [a for a in latest_by_question(p).values() if a.get("score", 0) <= WEAK_SCORE]


def progress(p: dict) -> dict:
    qs = questions(p)
    last = latest_by_question(p)
    done = [i for i in range(len(qs)) if i in last]
    avg = round(sum(last[i]["score"] for i in done) / len(done), 1) if done else None
    return {"total": len(qs), "done": len(done), "avg": avg, "weak": len(weak_answers(p))}


# ------------------------------------------------------------------ day-of one-pager
def _filter(text: str, banned: list[str]) -> str:
    """Drop any sentence/line using a banned phrase - the day-of page must never show one."""
    keep = []
    for ln in (text or "").splitlines():
        parts = re.split(r"(?<=[.!?])\s+", ln)
        parts = [s for s in parts if not any(b.lower() in s.lower() for b in banned)]
        if parts or not ln.strip():
            keep.append(" ".join(parts))
    return "\n".join(keep).strip()


def key_stories(p: dict, bank: list[dict], n: int = 3) -> list[dict]:
    """Stories the pack's questions point at (approved first), else the best approved ones."""
    by = {s["id"]: s for s in bank}
    ids = []
    for q in p.get("questions") or []:
        sid = q.get("story_id")
        if sid in by and sid not in ids:
            ids.append(sid)
    picked = [by[i] for i in ids]
    picked.sort(key=lambda s: s.get("status") != "approved")
    for s in bank:
        if len(picked) >= n:
            break
        if s not in picked and s.get("status") == "approved":
            picked.append(s)
    return picked[:n]


def day_of(p: dict, bank: list[dict] | None = None) -> dict:
    """Plain-text parts of the one-pager, all filtered through the person's banned phrases."""
    from . import stories
    bank = stories.load() if bank is None else bank
    banned = p.get("banned") or ip.banned_phrases()
    sec = lambda k: _filter(((p.get("sections") or {}).get(k) or {}).get("text") or "", banned)
    chosen = p.get("ask_chosen") or ask_options(p)[:3]
    st = []
    for s in key_stories(p, bank):
        st.append({"title": _filter(s.get("title") or "", banned),
                   "prompts": [_filter(f"{k[0].upper()}: {s.get(k) or ''}", banned)[:220] for k in stories.FIELDS if s.get(k)]})
    return {"title": p.get("title"), "company": p.get("company"), "logistics": sec("logistics"), "tell_me": sec("tell_me"),
            "stories": st, "ask": [_filter(a, banned) for a in chosen if _filter(a, banned)][:5],
            "pay": sec("pay_notice"), "calm": sec("calm"), "banned": banned}


# ------------------------------------------------------------------ terminal practice
def cli_practice(key: str, provider=None, input_fn=input, out=print) -> dict:
    p = ip.load_pack(key)
    if not p or not p.get("sections"):
        raise ValueError("build the prep pack first: legwork prep <id>")
    qs = questions(p)
    out(f"Practice: {p.get('title')} at {p.get('company')} - {len(qs)} questions. Blank to skip, 'q' to stop.\n")
    n = 0
    for i, q in enumerate(qs):
        out(f"Q{i + 1}/{len(qs)}. {q}")
        try:
            a = input_fn("> ")
        except EOFError:
            break
        if a.strip().lower() in ("q", "quit", "stop"):
            break
        if not a.strip():
            continue
        att = practise(key, i, a, provider)
        n += 1
        out(f"  Score {att['score']}/5 - {att['structure']}. {att['specifics']}. Length: {att['length']}.")
        out(f"  Try: {att['improvement']}\n")
    pr = progress(ip.load_pack(key))
    out(f"Done: {pr['done']}/{pr['total']} answered, average {pr['avg']}, {pr['weak']} to revisit.")
    return {"ok": True, "answered": n, **pr}
