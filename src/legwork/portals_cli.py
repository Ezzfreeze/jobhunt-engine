"""`legwork sources ...` - manage community-portals job boards (see portals.py)."""
from __future__ import annotations

import re
import textwrap

from . import portals


_BULLET = re.compile(r"^([-*]|\d+\.)\s")


def _wrap(text: str, indent: str = "    ") -> str:
    """Re-flow markdown paragraphs (SKILL.md hard-wraps its lines) but keep each bullet on its own line."""
    out = []
    for par in re.split(r"\n\s*\n", (text or "").strip()):
        items, cur = [], []
        for ln in (x.strip() for x in par.splitlines()):
            if not ln:
                continue
            if _BULLET.match(ln) and cur:
                items.append(" ".join(cur))
                cur = []
            cur.append(ln)
        if cur:
            items.append(" ".join(cur))
        out.append("\n".join(textwrap.fill(it, 96, initial_indent=indent,
                                           subsequent_indent=indent + ("  " if _BULLET.match(it) else ""))
                             for it in items))
    return "\n\n".join(p for p in out if p)


def _state(p: portals.Portal) -> str:
    if p.enabled:
        return "enabled"
    if portals.needs_acceptance(p) and not p.terms_accepted:
        return "disabled (read its terms, then: legwork sources enable %s --accept-terms)" % p.label
    return "disabled"


def show_terms(p_or_info) -> None:
    terms = p_or_info.terms if isinstance(p_or_info, portals.Portal) else p_or_info.get("terms", "")
    ships = p_or_info.ships_enabled if isinstance(p_or_info, portals.Portal) else p_or_info.get("ships_enabled")
    if not ships:
        print("  This board ships DISABLED (its authors want you to switch it on knowingly).")
    if terms:
        print("  Terms, quoted from its SKILL.md:")
        print(_wrap(terms))


def _jobspy(a) -> int:
    """`legwork sources jobspy on|off|status` - the JobSpy opt-in (see jobspy_harvest.enabled).

    JobSpy scrapes Indeed and LinkedIn, whose terms prohibit automated scraping, so it is off
    until the person says yes here. Writes go through profile.save_prefs (snapshot first)."""
    from . import jobspy_harvest, paths, profile, score
    op = getattr(a, "jop", None) or "status"
    try:
        prefs = score.load_prefs()
    except (OSError, ValueError) as e:   # never write over a file we cannot read
        print(f"Can't read {paths.prefs_path()}: {e}")
        return 1
    # The key as WRITTEN: None on a home from before the opt-in (which counts as ON, see enabled()).
    written = (prefs.get("harvest") or {}).get(jobspy_harvest.PREF_KEY, None)
    on = jobspy_harvest.enabled(prefs)
    if op == "status":
        print(f"JobSpy harvest: {'ON' if on else 'off'}")
        if on:
            print("  Indeed + LinkedIn via python-jobspy. Respect their terms: a few searches a day."
                  + ("" if written is not None else "  (kept on from before this opt-in existed)"))
        else:
            print(f"  {jobspy_harvest.OFF_HINT}")
        return 0
    if op == "on":
        if not paths.prefs_path().exists():   # never write the shipped fictional example as their settings
            print("No preferences.json yet - run `legwork setup` (or `legwork init`) first, then opt in here.")
            return 1
        if written is True:
            print("JobSpy harvest is already on.")
            return 0
        for line in jobspy_harvest.TERMS_WARNING:
            print("  " + line)
        try:
            agreed = bool(getattr(a, "yes", False)) or \
                input("Type 'yes' to switch JobSpy harvesting on: ").strip().lower() in ("y", "yes")
        except (EOFError, OSError):
            agreed = False
        if not agreed:
            print("Nothing changed. Read the warning above, then: legwork sources jobspy on --yes")
            return 1
        prefs.setdefault("harvest", {})[jobspy_harvest.PREF_KEY] = True
        profile.save_prefs(prefs, "`legwork sources jobspy on`")
        print(f"JobSpy harvest: ON. Saved {paths.prefs_path()} (the previous settings are in profile/history).")
        print("Turn it off any time: legwork sources jobspy off")
        return 0
    if not on:   # off: already off explicitly, or a new home (where nothing is written)
        print("JobSpy harvest is already off.")
        return 0
    prefs.setdefault("harvest", {})[jobspy_harvest.PREF_KEY] = False
    profile.save_prefs(prefs, "`legwork sources jobspy off`")
    print("JobSpy harvest: off. Nothing was deleted; `legwork sources jobspy on` switches it back.")
    return 0


def cmd_sources(a) -> int:
    op = getattr(a, "op", None) or "list"
    if op == "jobspy":
        return _jobspy(a)
    try:
        if op == "list":
            reg = portals.load()
            if not reg:
                print("No job boards installed yet.")
                print(f"Browse boards: {portals.COMMUNITY_URL}/tree/main/portals")
                print("Add one:       legwork sources add-portal <github folder URL or local path>")
                return 0
            v = portals.bun_version()
            print(f"Job boards (community-portals) · Bun {v or 'NOT INSTALLED - get it from https://bun.sh'}")
            for p in sorted(reg.values(), key=lambda x: x.board):
                print(f"  {p.board:28} {p.country or '-':7} {_state(p)}")
                print(f"  {'':28} from {p.source}  @ {p.sha[:12]}")
            return 0
        if op == "add-portal":
            info = portals.preview(a.source)
            print(f"{info['board']}  @ {info['sha'][:12]}")
            if info["problems"]:
                print("REFUSED - fails community-portals' safety checks:")
                for pr in info["problems"]:
                    print("  -", pr)
                return 1
            show_terms(info)
            p = portals.install(a.source, accept_terms=a.accept_terms)
            print(f"Installed into {p.dir()}")
            if p.needs_bun:
                print("Bun isn't installed: the board can't run until you install it (https://bun.sh), "
                      "then `legwork sources update`.")
            if p.enabled:
                print(f"Enabled - it joins your next harvest (`legwork run`). Try it now: legwork sources run {p.label}")
            else:
                print(f"Installed but DISABLED. After reading the terms above: legwork sources enable {p.label} --accept-terms")
            return 0
        if op == "show":
            p = portals.get(a.board)
            print(f"{p.board} ({p.country or 'community'}) - {_state(p)}")
            print(_wrap(p.description))
            if p.query_syntax:
                print("  Query syntax: " + p.query_syntax)
            print("  Flags it documents: " + ", ".join("--" + f for f in p.flags))
            show_terms(p)
            return 0
        if op == "enable":
            p = portals.get(a.board)
            if portals.needs_acceptance(p) and not p.terms_accepted and not a.accept_terms:
                show_terms(p)
                print(f"\nTo switch it on after reading the above: legwork sources enable {p.label} --accept-terms")
                return 1
            p = portals.set_enabled(a.board, True, accept_terms=a.accept_terms)
            print(f"{p.board}: enabled")
            return 0
        if op == "disable":
            print(f"{portals.set_enabled(a.board, False).board}: disabled")
            return 0
        if op == "remove":
            portals.remove(a.board)
            print(f"removed {a.board}")
            return 0
        if op == "update":
            for r in portals.update(a.board):
                if "error" in r:
                    print(f"{r['board']}: {r['error']}")
                    continue
                print(f"{r['board']} @ {r['sha'][:12]}: +{len(r['added'])} added, ~{len(r['changed'])} changed, "
                      f"-{len(r['removed'])} removed" + (" · TERMS CHANGED - re-read and re-enable" if r["terms_changed"] else ""))
                for k in ("added", "changed", "removed"):
                    for f in r[k][:20]:
                        print(f"    {k[0]} {f}")
            return 0
        if op == "run":
            from . import score, run_daily, tools
            prefs = score.load_prefs()
            only = [a.board] if a.board else None
            jobs, log, stats = portals.harvest(prefs, hours=a.hours, per=a.per, only=only)
            print("\n".join(log) or "no enabled job boards")
            portals.log_runs(stats, trigger="manual")
            if jobs and not a.no_score:
                seed = tools._merge_seed(None, jobs)
                run_daily.run(seed=seed)
            elif not jobs:
                print("0 roles found")
            return 0 if not any(s["errors"] and not s["found"] for s in stats.values()) else 1
    except portals.PortalError as e:
        print(str(e))
        return 1
    print("usage: legwork sources list|add-portal|show|enable|disable|remove|update|run|jobspy")
    return 2


def add_parser(add) -> None:
    """Register `legwork sources` on the main parser (add = cli.build_parser's add())."""
    p = add("sources", cmd_sources, "Job boards from ai-job-search's community-portals, plus the JobSpy opt-in: "
                                    "list, add, enable, update, jobspy on|off")
    sp = p.add_subparsers(dest="op", metavar="<op>")
    sp.add_parser("list", help="installed boards and whether they're enabled (default)")
    q = sp.add_parser("jobspy", help="JobSpy harvesting (Indeed + LinkedIn): off until you opt in")
    jq = q.add_subparsers(dest="jop", metavar="<on|off|status>")
    jq.add_parser("status", help="whether JobSpy is on (default)")
    r = jq.add_parser("on", help="opt in - prints the terms warning first")
    r.add_argument("--yes", "-y", action="store_true", help="I have read the warning and accept it")
    jq.add_parser("off", help="stop JobSpy harvesting (nothing is deleted)")
    q = sp.add_parser("add-portal", help="install a board from a GitHub folder URL or a local folder")
    q.add_argument("source", help="e.g. https://github.com/ai-job-search-dev/community-portals/tree/main/portals/gb/nhsjobs-search")
    q.add_argument("--accept-terms", action="store_true", help="I have read this board's terms - enable it now")
    for name, h in (("show", "a board's description, flags and quoted terms"), ("remove", "uninstall a board"),
                    ("disable", "keep it installed but stop harvesting it")):
        q = sp.add_parser(name, help=h)
        q.add_argument("board")
    q = sp.add_parser("enable", help="start harvesting a board (needs --accept-terms if it has terms)")
    q.add_argument("board")
    q.add_argument("--accept-terms", action="store_true")
    q = sp.add_parser("update", help="re-fetch at the latest version, re-check safety, show changed files")
    q.add_argument("board", nargs="?")
    q = sp.add_parser("run", help="harvest enabled boards now (or just one), then score")
    q.add_argument("board", nargs="?")
    q.add_argument("--hours", type=int, default=48)
    q.add_argument("--per", type=int, help="results per search (default: harvest.portal_limit or 10)")
    q.add_argument("--no-score", action="store_true", help="harvest only")
