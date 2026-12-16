"""`jobhunt alerts ...` - job-alert emails read straight from the mailbox.

Currently one command: ``jobhunt alerts imap [--dry-run]`` (see imap_alerts.py). The group is a
plain subparser so more alert channels can hang off it later.
"""
from __future__ import annotations

import json


def cmd_alerts(a) -> int:
    op = getattr(a, "aact", None) or "imap"
    if op == "relink":
        from . import indeed_relink, score
        res = indeed_relink.relink(score.load_prefs(), dry_run=bool(getattr(a, "dry_run", True)))
        label = "Would relink" if res["written"] is False else "Relinked"
        print(f"{label} {res['relinked']} Indeed alert job(s).")
        for item in res["items"][:20]:
            print(f"  {item['title']}: {item['old_url']} -> {item['new_url']}")
        return 0
    if op != "imap":
        print("usage: jobhunt alerts imap [--dry-run]")
        return 2
    return _imap(a)


def _imap(a) -> int:
    from . import imap_alerts, score

    prefs = score.load_prefs()
    cfg = imap_alerts.config(prefs)
    pwd = imap_alerts.password_from_env()
    dry = bool(getattr(a, "dry_run", False))

    if not cfg.get("enabled"):
        print("IMAP alerts are off. In preferences.json set: "
              '"alerts": {"enabled": true, "imap_user": "you@example.com", "folder": "' + cfg["folder"] + '"}')
        print("and put the mailbox app password in the environment: "
              + imap_alerts.ENV_PASSWORD + " (see docs/CONFIG.md).")
        return 0
    if not str(cfg.get("imap_user") or "").strip():
        print("alerts.imap_user is not set in preferences.json.")
        return 1
    if not pwd:
        print(imap_alerts.ENV_PASSWORD + " is not set in this shell - nothing to log in with.")
        return 1

    res = imap_alerts.run(prefs, dry_run=dry, trigger="cli")
    if res["status"] == "failed" or (res["status"] == "warn" and not res["emails"]):
        print("IMAP alerts: " + (res["note"] or res["status"]))
        return 1

    if dry:
        print("DRY RUN - nothing written, nothing scored.")
        print(f"Would read {res['emails']} alert email(s) from folder {cfg['folder']} "
              f"and import {res['jobs']} role(s).")
        _preview(prefs, res, cfg)
        return 0

    print(f"Read {res['emails']} alert email(s) from folder {cfg['folder']} -> {res['jobs']} role(s)")
    if res.get("seed"):
        print("seed: " + res["seed"])
    if res.get("note"):
        print("note: " + res["note"])
    if not res["jobs"]:
        print("Nothing parsed. Check the folder holds your job-alert emails (other mail is ignored).")
    return 0


def _preview(prefs, res, cfg) -> None:
    """Show what a real import would bring in (dry-run reads the mailbox read-only, as always)."""
    from . import imap_alerts
    try:
        jobs = imap_alerts.parse_all(imap_alerts.fetch(prefs))
    except Exception as e:
        msg = str(e).replace(imap_alerts.password_from_env() or "\x00", "<password>")
        print("  (could not re-read for the preview: " + msg + ")")
        return
    for j in jobs[:10]:
        bits = " · ".join(x for x in (j.get("company"), j.get("location"), j.get("salary_text")) if x)
        print(f"  [{j['source']}] {j['title'][:52]}" + ("  (" + bits + ")" if bits else ""))
        print("      " + j["url"])
    if len(jobs) > 10:
        print(f"  ... and {len(jobs) - 10} more")
    if not jobs:
        print("  (no job links found)")


def add_parser(add) -> None:
    """Register `jobhunt alerts` on the main parser (add = cli.build_parser's add())."""
    p = add("alerts", cmd_alerts, "Job-alert emails over IMAP: read one folder, no AI, any provider")
    sp = p.add_subparsers(dest="aact", metavar="<command>")
    q = sp.add_parser("imap", help="read the alert folder now and import the roles it links to")
    q.add_argument("--dry-run", action="store_true", help="show what would be imported; write nothing")
    p.set_defaults(aact="imap", dry_run=False)
