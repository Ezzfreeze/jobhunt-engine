"""`legwork profile` and `legwork setup --update` - the Profile page in the terminal.

Same rules as the page: show a diff, ask before saving, snapshot every save.
"""
from __future__ import annotations

from pathlib import Path

from . import profile, ui

SET_KEYS = {
    "floor": "floor", "target": "target", "town": "town", "radius": "radius",
    "remote": "remote_ok", "hybrid": "hybrid_ok",
    "main-titles": "main_titles", "stopgap-titles": "stopgap_titles",
    "exclude-employers": "employer_exclude", "exclude-sectors": "sector_exclude",
    "template": "cv_template", "palette": "cv_palette", "photo": "cv_photo",
}


def _confirm(a, prompt, input_fn) -> bool:
    if getattr(a, "yes", False):
        return True
    try:
        return input_fn(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def show(out=print) -> int:
    s = profile.summary()
    sv = profile.settings_view()
    out("Your CV facts")
    if not s["exists"]:
        out("  none yet - run `legwork setup --update --cv FILE` (or `legwork setup`)")
    else:
        out(f"  {s['name']}  ·  {s['n_roles']} roles  ·  {len(s['skills'])} skills  ·  {len(s['certs'])} certs")
        out(f"  last updated {ui.ago(s['updated'])}  ·  {s['todo']} TODO  ·  {s['unverified']} UNVERIFIED")
        for r in s["roles"][:8]:
            out(f"    - {r['title']} | {r['employer']} | {r['dates']}")
    out("\nSettings")
    out(f"  pay floor £{sv['floor'] or 0:,}   target £{sv['target'] or 0:,}")
    out(f"  home {sv['town'] or '-'}  radius {sv['radius'] or '-'} miles  remote {'yes' if sv['remote_ok'] else 'no'}  "
        f"hybrid {'yes' if sv['hybrid_ok'] else 'no'}")
    out(f"  main titles: {', '.join(sv['main_titles']) or '-'}")
    out(f"  stop-gap titles: {', '.join(sv['stopgap_titles']) or '-'}")
    out(f"  avoid employers: {', '.join(sv['employer_exclude']) or '-'}   avoid words: {', '.join(sv['sector_exclude']) or '-'}")
    if sv["cv_template"]:
        out(f"  CV look: {sv['cv_template']} {sv['cv_palette']}{'  (photo)' if sv['cv_photo'] else ''}")
    ns = profile.nudges()
    if ns:
        out("\nSuggestions")
        for n in ns:
            out(f"  * {n['text']}")
    h = profile.history()
    out(f"\nHistory: {len(h)} save(s) - `legwork profile history`")
    out("Change a setting: `legwork profile set floor 32000` (keys: " + ", ".join(SET_KEYS) + ")")
    return 0


def set_value(a, input_fn=input, out=print) -> int:
    key = SET_KEYS.get(a.key)
    if not key:
        out(f"unknown key {a.key!r} - use one of: {', '.join(SET_KEYS)}")
        return 2
    val = a.value
    if key in ("remote_ok", "hybrid_ok"):
        val = str(val).lower() in ("1", "yes", "y", "true", "on")
    old = profile.load_prefs()
    new, errs = profile.apply_settings(old, {key: val})
    if errs:
        for e in errs:
            out(f"  ! {e}")
        return 2
    diff = profile.settings_diff(old, new)
    if not diff:
        out("No change.")
        return 0
    out("Proposed changes:")
    for d in diff:
        out(f"  {d}")
    if not _confirm(a, "Save?", input_fn):
        out("Nothing saved.")
        return 1
    profile.save_prefs(new, f"`legwork profile set {a.key}`")
    out("Saved (undo with `legwork profile history` / `restore`).")
    return 0


def history(a, out=print) -> int:
    h = profile.history()
    if not h:
        out("No saves yet.")
        return 0
    for x in h:
        out(f"  {x['ts']}  {ui.when(x['at']):<20} {x['reason']}")
    out("\nRestore one with `legwork profile restore <id>`.")
    return 0


def restore(a, input_fn=input, out=print) -> int:
    try:
        r = profile.restore_preview(a.ts)
    except ValueError as e:
        out(f"  ! {e}")
        return 2
    if not (r["settings"] or r["cv"] or r["interview"] or r.get("stories") or r.get("absent")):
        out("That save matches what you have now - nothing to restore.")
        return 0
    for title, lines in (("Settings", r["settings"]), ("CV facts", r["cv"])):
        if lines:
            out(title)
            for line in lines:
                out(f"  {line}")
    if r["interview"]:
        out("Interview answers will change back too.")
    if r.get("stories"):
        out("Story bank will change back too.")
    for name in r.get("absent", []):
        out(f"{name} will be removed (it was not present in this save).")
    if not _confirm(a, "Restore this save? (your current state is saved first)", input_fn):
        out("Nothing changed.")
        return 1
    safety = profile.restore(a.ts)
    out(f"Restored. Your previous state is saved as {safety}.")
    return 0


def _pick(changes, a, input_fn, out) -> list[str]:
    defaults = [c["id"] for c in changes if c["default"]]
    if getattr(a, "yes", False):
        return defaults
    out("\nPick changes: Enter = the ticked ones [x], 'all', 'none', or numbers like 1,3,5")
    try:
        ans = input_fn("> ").strip().lower()
    except EOFError:
        ans = ""
    if not ans:
        return defaults
    if ans == "all":
        return [c["id"] for c in changes]
    if ans == "none":
        return []
    picked = []
    for tok in ans.replace(" ", "").split(","):
        if tok.isdigit() and 1 <= int(tok) <= len(changes):
            picked.append(changes[int(tok) - 1]["id"])
    return picked


def update_cv(a, input_fn=input, out=print) -> int:
    """`legwork setup --update --cv FILE`: re-read a CV and merge chosen changes (nothing silent)."""
    path = Path(a.cv or "")
    if not a.cv or not path.exists():
        out("Give your new CV with --cv FILE (.pdf, .docx or .txt).")
        return 2
    provider = None
    if a.provider and a.provider != "none":
        from . import ai_runner
        try:
            provider = ai_runner.get(a.provider, None if a.provider == "fake" else None, getattr(a, "model", None))
        except ai_runner.AIError as e:
            out(f"  {e} - using the rule-based importer.")
    elif not a.provider:
        provider = profile.worker_provider()
    if provider is not None and not provider.local:
        out(f"Your CV text will be sent to {provider.name} to read it.")
    res = profile.parse_cv_job(path, lambda step: out(f"  {step}..."), provider_factory=lambda: provider)
    if res["error"]:
        out(f"  AI read failed ({res['error']}) - used the rule-based importer.")
    for line in res["report"][:12]:
        out(f"  ! not in the file, left out: {line}")
    ch = res["changes"]
    if not ch:
        out("Your CV facts already match this file - nothing to change.")
        return 0
    out(f"\n{len(ch)} change(s) from {path.name} (read with {res['method']}):")
    for i, c in enumerate(ch, 1):
        out(f"  {i:>2}. [{'x' if c['default'] else ' '}] {c['label']}")
    sel = _pick(ch, a, input_fn, out)
    if not sel:
        out("Nothing saved.")
        return 1
    if getattr(a, "dry_run", False):
        out(f"(dry run) would apply {len(sel)} change(s).")
        return 0
    new = profile.apply_changes(profile.load_content(), ch, sel)
    profile.save_content(new, f"CV updated from {path.name} ({len(sel)} change(s))")
    out(f"Saved {len(sel)} change(s) to {profile.paths.cv_content_path()} (undo with `legwork profile history`).")
    return 0


def set_ai(a, input_fn=input, out=print) -> int:
    from . import ai_routing
    old = profile.load_prefs()
    task = a.task
    spec = a.spec
    try:
        if task == "default":
            new, errs = profile.apply_ai_routing(old, default=ai_routing.validate_spec(spec), tasks=None)
        elif task in ai_routing.TASK_KEYS:
            new, errs = profile.apply_ai_routing(old, tasks={task: None if spec == "default" else ai_routing.validate_spec(spec)})
        else:
            out("unknown task " + repr(task) + " - use default or: " + ", ".join(ai_routing.TASK_KEYS))
            return 2
    except ValueError as exc:
        out("  ! " + str(exc))
        return 2
    if errs:
        for err in errs:
            out("  ! " + err)
        return 2
    diff = profile.settings_diff(old, new)
    if not diff:
        out("No change.")
        return 0
    out("Proposed AI routing changes:")
    for line in diff:
        out("  " + line)
    if not _confirm(a, "Save?", input_fn):
        out("Nothing saved.")
        return 1
    profile.save_prefs(new, f"`legwork ai set {task} {spec}`")
    out("Saved (undo with `legwork profile history` / `restore`).")
    return 0


def run(a, input_fn=input, out=print) -> int:
    act = getattr(a, "pact", None) or "show"
    if act == "show":
        return show(out)
    if act == "set":
        return set_value(a, input_fn, out)
    if act == "history":
        return history(a, out)
    if act == "restore":
        return restore(a, input_fn, out)
    out(f"unknown: {act}")
    return 2
