"""`jobhunt sources ...` - manage community-portals job boards (see portals.py)."""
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
        return "disabled (read its terms, then: jobhunt sources enable %s --accept-terms)" % p.label
    return "disabled"


def show_terms(p_or_info) -> None:
    terms = p_or_info.terms if isinstance(p_or_info, portals.Portal) else p_or_info.get("terms", "")
    ships = p_or_info.ships_enabled if isinstance(p_or_info, portals.Portal) else p_or_info.get("ships_enabled")
    if not ships:
        print("  This board ships DISABLED (its authors want you to switch it on knowingly).")
    if terms:
        print("  Terms, quoted from its SKILL.md:")
        print(_wrap(terms))


def cmd_sources(a) -> int:
    op = getattr(a, "op", None) or "list"
    try:
        if op == "list":
            reg = portals.load()
            if not reg:
                print("No job boards installed yet.")
                print(f"Browse boards: {portals.COMMUNITY_URL}/tree/main/portals")
                print("Add one:       jobhunt sources add-portal <github folder URL or local path>")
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
                      "then `jobhunt sources update`.")
            if p.enabled:
                print(f"Enabled - it joins your next harvest (`jobhunt run`). Try it now: jobhunt sources run {p.label}")
            else:
                print(f"Installed but DISABLED. After reading the terms above: jobhunt sources enable {p.label} --accept-terms")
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
                print(f"\nTo switch it on after reading the above: jobhunt sources enable {p.label} --accept-terms")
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
    print("usage: jobhunt sources list|add-portal|show|enable|disable|remove|update|run")
    return 2


def add_parser(add) -> None:
    """Register `jobhunt sources` on the main parser (add = cli.build_parser's add())."""
    p = add("sources", cmd_sources, "Job boards from ai-job-search's community-portals: add, list, enable, update")
    sp = p.add_subparsers(dest="op", metavar="<op>")
    sp.add_parser("list", help="installed boards and whether they're enabled (default)")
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
