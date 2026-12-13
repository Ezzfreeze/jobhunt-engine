"""`jobhunt prep`, `jobhunt mock`, `jobhunt stories` - interview prep from the terminal."""
from __future__ import annotations

import sys


def _key(a):
    from . import interview_prep as ip
    if getattr(a, "job", None):
        return ip.key_for(job_id=a.job)
    if a.target is None:
        raise ValueError("give an application id (see `jobhunt applications`) or --job <job_id>")
    t = str(a.target)
    return ip.key_for(app_id=int(t)) if t.isdigit() else ip.key_for(job_id=t)


def _provider(name):
    from . import interview_prep as ip
    if name == "rules":
        return None
    if name:
        from . import advert_read
        return advert_read.pick_provider(name)[1]
    return ip.pick_provider()[1]


def cmd_prep_list() -> int:
    from . import prep_workspace as pw
    rows = pw.hub_rows()
    if not rows:
        print("No screenings or interviews yet - applications at screening/assessment/interview show up here.")
        return 0
    for r in rows:
        rd = r["ready"]
        ready = f"{rd['pct']:>3}% ready" if rd else f"{'pack ' + r['pack']:>10}"
        print(f"#{r['app_id']:<4} {ready}  {r['countdown']:<18} {r['stage']:<10} {r['title']} - {r['company']}")
    print()
    print("Open one: jobhunt prep <id>   Practise: jobhunt practice <id>   Dashboard: /prep")
    return 0


def cmd_prep(a):
    from . import interview_prep as ip
    if str(a.target or "") == "list" and not a.job:
        return cmd_prep_list()
    try:
        key = _key(a)
        if a.when or a.format or a.interviewer or a.notes:
            ip.set_inputs(key, {k: v for k, v in (("when", a.when), ("format", a.format), ("interviewer", a.interviewer),
                                                  ("notes", a.notes)) if v})
        p = ip.load_pack(key)
        if a.show and p:
            pass
        else:
            secs = [a.section] if a.section else None
            print(f"Building the prep pack for {key}…" + (" (no AI - template)" if a.provider == "rules" else ""))
            p = ip.build(key, provider=_provider(a.provider), sections=secs, force=bool(a.section))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if a.section:
        print((p["sections"].get(a.section) or {}).get("text", ""))
    else:
        print(ip.to_markdown(p))
    if a.out:
        fmt = a.out.rsplit(".", 1)[-1].lower()
        path = ip.export(key, fmt if fmt in ("md", "docx", "pdf") else "md")
        import shutil
        shutil.copyfile(path, a.out)
        print(f"\nsaved {a.out}")
    return 0


def cmd_mock(a):
    from . import interview_prep as ip
    try:
        key = _key(a)
        if not ip.load_pack(key):
            print("No prep pack yet - building one first…")
            ip.build(key, provider=_provider(a.provider))
        ip.cli_mock(key, provider=_provider(a.provider))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_practice(a):
    from . import interview_prep as ip, prep_workspace as pw
    try:
        key = _key(a)
        if not (ip.load_pack(key) or {}).get("sections"):
            print("No prep pack yet - building one first…")
            ip.build(key, provider=_provider(a.provider))
        pw.cli_practice(key, provider=_provider(a.provider))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_stories(a):
    from . import stories, interview_prep as ip
    if a.action == "list":
        bank = stories.load()
        if not bank:
            print("No stories yet - `jobhunt stories build`.")
        for s in bank:
            flag = f"  ⚠ {'; '.join(s['flags'][:2])}" if s.get("flags") else ""
            print(f"{s['id']}  [{s.get('status')}] {s.get('title')} ({s.get('role')}){flag}")
        drafts = stories.load_drafts()
        if drafts:
            print(f"\n{len(drafts)} drafted stories waiting - `jobhunt stories accept` or review them on /stories")
        return 0
    if a.action == "build":
        res = stories.build(provider=_provider(a.provider))
        if res.get("error"):
            print(f"error: {res['error']}", file=sys.stderr)
            return 1
        stories.save_drafts(res["stories"])
        print(f"Drafted {len(res['stories'])} stories ({res['method']}); {res['flagged']} have things to check.")
        for s in res["stories"]:
            print(f"  {s['id']}  {s['title']}" + (f"  ⚠ {'; '.join(s['flags'][:2])}" if s["flags"] else ""))
        print("Add them with `jobhunt stories accept` (or pick on /stories).")
        return 0
    if a.action == "accept":
        r = stories.accept_drafts(a.ids or None)
        print(f"added {r.get('added', 0)}" if r.get("ok") else f"error: {r.get('error')}")
        return 0 if r.get("ok") else 1
    if a.action == "approve":
        r = stories.approve(a.ids[0] if a.ids else "")
    elif a.action == "remove":
        r = stories.remove(a.ids[0] if a.ids else "")
    elif a.action == "edit":
        if not a.ids or not a.field:
            print("usage: jobhunt stories edit <id> --field action --value '...'", file=sys.stderr)
            return 1
        r = stories.edit(a.ids[0], {a.field: a.value or ""})
    else:
        return 1
    print("ok" if r.get("ok") else f"error: {r.get('error')}")
    if r.get("ok") and r.get("story", {}).get("flags"):
        print("  still flagged: " + "; ".join(r["story"]["flags"]))
    return 0 if r.get("ok") else 1


def add_parser(add):
    p = add("prep", cmd_prep, "Interview prep pack for an application (or --job): questions, stories, gaps, what to ask")
    p.add_argument("target", nargs="?", help="application id (or a job id), or 'list' for every upcoming interview")
    p.add_argument("--job", help="prepare from a job id instead of an application")
    p.add_argument("--section", help="regenerate / print only this section (logistics, brief, tell_me, why, "
                                     "questions, gaps, ask_them, pay_notice, calm)")
    p.add_argument("--show", action="store_true", help="print the saved pack without rebuilding")
    p.add_argument("--provider", help="claude|codex|gemini|antigravity|ollama|rules (default: your AI)")
    p.add_argument("--when", help="interview date/time, e.g. 2027-01-08T10:00")
    p.add_argument("--format", help="Phone | Video (Teams) | In person ...")
    p.add_argument("--interviewer", help="who you're meeting")
    p.add_argument("--notes", help="anything from the invite or recruiter")
    p.add_argument("--out", metavar="FILE", help="also save as .md / .docx / .pdf")
    p = add("practice", cmd_practice, "Practise the pack's questions one by one: each answer scored 1-5 with one improvement")
    p.add_argument("target", nargs="?", help="application id (or a job id)")
    p.add_argument("--job")
    p.add_argument("--provider", help="claude|codex|gemini|antigravity|ollama|rules")
    p = add("mock", cmd_mock, "Practise: your AI asks the pack's questions and gives feedback on each answer")
    p.add_argument("target", nargs="?", help="application id (or a job id)")
    p.add_argument("--job")
    p.add_argument("--provider", help="claude|codex|gemini|antigravity|ollama|rules")
    p = add("stories", cmd_stories, "Your STAR story bank: list | build | accept | approve | edit | remove")
    p.add_argument("action", choices=("list", "build", "accept", "approve", "edit", "remove"))
    p.add_argument("ids", nargs="*", help="story id(s)")
    p.add_argument("--provider")
    p.add_argument("--field", choices=("title", "situation", "task", "action", "result"))
    p.add_argument("--value")
