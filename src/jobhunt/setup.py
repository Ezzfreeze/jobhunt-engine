"""`jobhunt setup` - the recommended first-run wizard.

  1. Find the AI tools on this computer (Claude Code, Codex, Gemini, Antigravity, Claude Desktop,
     Cursor, Ollama).
  2. Read your CV with the AI you choose (or Ollama, fully local), then check every fact against
     the CV text. Nothing invented; gaps stay TODO; anything doubtful is flagged.
  3. Ask a few basics (pre-filled from the CV).
  4. Ask once about JobSpy (scraping Indeed/LinkedIn) - it is off unless you say yes.
  5. Optional interview - up to 10 questions about what you can't/won't do, your dream job, pay...
  6. Connect JobHunt to the AI tools you tick (MCP), with a preview, a backup, and your OK.
  7. Summary and next steps.

`--dry-run` writes nothing anywhere. `--yes` runs unattended (flags/defaults; no tool configs are
changed unless you pass --connect).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import ai_detect, ai_runner, cv_ai, interview, mcp_connect, paths, wizard


def _out(*a):
    print(*a)


class Wizard:
    def __init__(self, args, input_fn=input, out=_out):
        self.a, self.input, self.out = args, input_fn, out
        self.interactive = not args.yes
        self.dry = args.dry_run
        self.launch = None   # tests replace the terminal launcher

    # -------------------------------------------------- prompts
    def ask(self, prompt, default=""):
        if not self.interactive:
            return default
        suffix = f" [{default}]" if default not in (None, "") else ""
        raw = self.input(f"{prompt}{suffix}: ").strip()
        return raw or default

    def yes(self, prompt, default=False):
        if not self.interactive:
            return default
        raw = self.input(f"{prompt} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
        return default if not raw else raw.startswith("y")

    def section(self, title):
        self.out(f"\n== {title} " + "=" * max(0, 60 - len(title)))

    # -------------------------------------------------- steps
    def run(self) -> int:
        self.out("JobHunt setup - everything stays on this computer unless you choose an online AI below.")
        if self.dry:
            self.out("(dry run: nothing will be written)")
        prefs_exist = paths.prefs_path().exists()
        if prefs_exist and not self.a.force and not self.dry:
            if not self.yes(f"You already have {paths.prefs_path()}. Replace it (a backup is kept)?", False):
                self.out("Nothing changed. Use `jobhunt init` to edit basics, or `jobhunt setup --force`.")
                return 1

        # 1. detect
        self.section("1. AI tools on this computer")
        self.tools = ai_detect.detect(check_cli_connections=False) if not self.a.provider == "fake" else []
        self.out(ai_detect.table(self.tools) if self.tools else "  (detection skipped)")
        provider = self.choose_provider()

        # 2. CV
        self.section("2. Your CV")
        cv_path = self.a.cv or (self.ask("Path to your CV (.pdf, .docx or .txt) - Enter to skip", "") if self.interactive else "")
        cv_path = cv_path.strip().strip('"') if cv_path else ""
        parsed = None
        if cv_path:
            if not Path(cv_path).exists():
                self.out(f"  can't find {cv_path} - skipping the CV step")
            else:
                if provider is not None and not provider.local:
                    self.out(f"  Your CV text will be sent to {provider.name} (the AI tool you chose) to read it.")
                    if not self.yes("  OK to send it?", True):
                        provider = None
                parsed = cv_ai.parse(cv_path, provider)
                self.report_cv(parsed)
        else:
            self.out("  skipped - you can run `jobhunt init --from-cv FILE --force` later")
        g = (parsed or {}).get("grounded") or {}

        # 3. basics
        self.section("3. The basics")
        town = self.a.town or self.ask("Home town or city (for local searches)",
                                       (g.get("location") or "").split(",")[0].strip() or "London")
        nearby = self.a.nearby or self.ask("Nearby towns you would commute to (comma separated)", "")
        radius = int(self.a.radius or self.ask("Local search radius in miles", "25") or 25)
        remote_ok = (not self.a.no_remote) if not self.interactive else self.yes("Open to remote roles?", True)
        floor = int(self.a.floor or self.ask("Lowest salary you would accept (GBP/year)", "30000") or 30000)
        fams = g.get("role_families") or []
        main_family = self.a.main_family or (fams[0] if fams else "analyst")
        stop_family = self.a.stopgap_family or (fams[1] if len(fams) > 1 else "operations")
        if self.interactive:
            self.out(f"  From your CV your main track looks like: {wizard.FAMILIES.get(main_family, {}).get('label', main_family)}")
            main_family = self.pick_family("Main track", main_family)
            stop_family = self.pick_family("Stop-gap track", stop_family)
        prefs = wizard.build_prefs(
            name=g.get("name") or self.a.name or "Your Name", email=g.get("email") or "", phone=g.get("phone") or "",
            town=town, nearby=nearby, radius=radius, remote_ok=remote_ok, floor=floor, main_family=main_family,
            stopgap_family=stop_family, main_titles=", ".join(g.get("likely_titles") or []) if main_family == "custom" else "",
            skills=g.get("skills") or (), excludes=self.a.exclude or "")
        if g.get("likely_titles") and main_family != "custom":
            prefs = interview.apply_patch(prefs, {"dream_titles": g["likely_titles"][:3]})

        # 4. JobSpy is opt-in: it scrapes Indeed/LinkedIn, whose terms forbid automated scraping.
        self.section("4. JobSpy harvesting (optional)")
        prefs.setdefault("harvest", {})["jobspy_enabled"] = self.ask_jobspy()

        # 5. interview
        self.section("5. Optional interview (up to 10 questions)")
        do_iv = self.a.interview if self.a.interview is not None else (
            self.yes("Answer a few questions so results fit you better?", True) if self.interactive else False)
        if do_iv:
            prefs = self.run_interview(prefs, provider, g)
        else:
            self.out("  skipped")

        # save
        self.save(prefs, parsed)

        # 6. connect
        self.section("6. Connect JobHunt to your AI tools (MCP)")
        self.connect()

        # 7. one-time Claude folder trust (hand-offs run Claude unattended in the JobHunt home)
        self.trust_step()

        # 8. summary
        self.section("Done")
        self.summary(prefs, parsed)
        return 0

    def choose_provider(self):
        if self.a.provider == "none":
            self.out("\n  No AI for reading the CV (rule-based import).")
            return None
        if self.a.provider == "fake":
            return ai_runner.get("fake")
        heads = ai_detect.headless_tools(self.tools)
        if not heads:
            self.out("\n  No AI tool that can read a CV was found - using the rule-based importer.")
            return None
        default = self.a.provider or ai_runner.default_key(self.tools)
        if self.interactive and not self.a.provider:
            self.out("\n  Which AI should read your CV and run the interview?")
            for t in heads:
                where = "stays on this computer" if t.key == "ollama" else "sent to that tool's online service"
                self.out(f"    {t.key:<12} {t.name} - {where}")
            self.out("    none         don't use AI (rule-based import)")
            default = self.ask("  choose", default)
            if default == "none":
                return None
        try:
            p = ai_runner.get(default, self.tools, self.a.model)
            self.out(f"\n  Using {p.name}{' (local)' if p.local else ''}.")
            return p
        except ai_runner.AIError as e:
            self.out(f"\n  {e} - using the rule-based importer.")
            return None

    def ask_jobspy(self) -> bool:
        """The JobSpy opt-in, asked once. Default No: scraping Indeed/LinkedIn is the person's call."""
        from . import jobspy_harvest
        for line in jobspy_harvest.TERMS_WARNING:
            self.out("  " + line)
        self.out("  (Job-board API keys for Adzuna/Reed can instead be set as environment variables: "
                 "ADZUNA_APP_ID, ADZUNA_APP_KEY, REED_API_KEY.)")
        on = self.yes("  Switch JobSpy harvesting on?", False)
        self.out("  JobSpy harvest: " + ("ON - keep it to a few searches a day and respect their terms."
                                         if on else
                                         "off - enable it later with `jobhunt sources jobspy on`"))
        return on

    def pick_family(self, label, default):
        keys = list(wizard.FAMILIES) + ["custom"]
        while True:
            v = self.ask(f"  {label} ({'/'.join(keys)})", default).lower()
            if v in keys:
                return v

    def report_cv(self, parsed):
        g = parsed["grounded"]
        self.out(f"  Read with: {parsed['method']}" + (f"  (AI failed: {parsed['error']})" if parsed["error"] else ""))
        self.out(f"  Name: {g.get('name') or '-'}   Email: {g.get('email') or '-'}   Phone: {g.get('phone') or '-'}")
        self.out(f"  Roles: {len(g['roles'])}   Skills: {len(g['skills'])}   Certs: {len(g['certs'])}")
        for r in g["roles"][:6]:
            self.out(f"    - {r['title']} | {r['employer']} | {r['dates']}  ({len(r['bullets'])} bullet(s))")
        if parsed["method"] == "rule-based importer":
            self.out("  Copied line by line from your CV (no AI) - fill the gaps marked TODO.")
        elif parsed["report"]:
            self.out("  Checked against your CV - these were NOT found in it and were dropped or flagged:")
            for line in parsed["report"][:20]:
                self.out(f"    ! {line}")
        else:
            self.out("  Every extracted fact was found in your CV.")

    def run_interview(self, prefs, provider, g):
        if self.a.answers:
            qa = json.loads(Path(self.a.answers).read_text(encoding="utf-8"))
            qa = [x if isinstance(x, dict) else {"q": "", "a": str(x)} for x in qa]
            # Pre-written answers are matched to questions by position, so they must use the
            # FIXED set: AI-written questions change from run to run and would misalign.
            qs = interview.questions(None, g)
            for i, x in enumerate(qa):
                if not x.get("q") and i < len(qs):
                    x["q"] = qs[i]
        else:
            if not self.interactive:
                self.out("  skipped (unattended - pass --answers FILE to supply answers)")
                return prefs
            qs = interview.questions(provider, g)
            qa = interview.ask_all(qs, self.input, self.out)
        patch = interview.map_answers(qa, provider, prefs)
        new = interview.apply_patch(prefs, patch)
        changes = interview.diff(prefs, new)
        if not changes:
            self.out("  Your answers didn't change any settings.")
        else:
            self.out("  Proposed changes to your settings:")
            for c in changes[:40]:
                self.out(c)
        if changes and not self.yes("  Apply these changes?", True):
            new = prefs
        if not self.dry:
            self.out(f"  Answers saved to {interview.save(qa, patch, provider.name if provider else 'fixed questions')}")
        return new

    def save(self, prefs, parsed):
        dest = paths.prefs_path()
        if self.dry:
            self.out(f"\n(dry run) would write {dest}" + (f" and {paths.cv_content_path()}" if parsed else ""))
            return
        if dest.exists():
            dest.replace(dest.with_suffix(".json.bak"))
        dest.write_text(json.dumps(prefs, indent=1, ensure_ascii=False), encoding="utf-8")
        self.out(f"\nSaved {dest}")
        if parsed:
            cp = paths.cv_content_path()
            if cp.exists():
                cp.replace(cp.with_suffix(".json.bak"))
            cp.write_text(json.dumps(parsed["content"], indent=1, ensure_ascii=False), encoding="utf-8")
            (paths.profile_dir() / "cv_import.txt").write_text(parsed["text"], encoding="utf-8")
            self.out(f"Saved {cp}  (fix any TODO / UNVERIFIED lines - facts only)")

    def connect(self):
        avail = ai_detect.mcp_tools(self.tools)
        if not avail:
            self.out("  No MCP-capable AI tools found. See docs/AI_ASSISTANTS.md to connect one later.")
            return
        wanted = [k.strip() for k in (self.a.connect or "").split(",") if k.strip()]
        chosen = []
        for t in avail:
            if wanted:
                if t.key in wanted or "all" in wanted:
                    chosen.append(t)
            elif self.interactive and self.yes(f"  Connect {t.name}?", t.key in ("claude", "claude-desktop")):
                chosen.append(t)
        if not chosen:
            self.out("  none chosen - you can run `jobhunt setup --connect claude` later")
            return
        if self.dry:
            mcp_connect.connect(chosen, dry_run=True, out=self.out)
            return
        ask = (lambda q: self.yes(q, True)) if self.interactive else None
        mcp_connect.connect(chosen, ask=ask, out=self.out)

    def trust_step(self):
        from . import ai_session
        if not any(t.key == "claude" and t.found for t in getattr(self, "tools", [])):
            return
        self.section("7. Allow Claude to work in your JobHunt folder (one time)")
        home = paths.home()
        if ai_session.trust_state("claude") is True:
            self.out(f"  ✓ Claude is already allowed to work in {home}.")
            return
        self.out("  When you press Apply (or Run on an email/browser sweep), JobHunt hands the job to Claude Code,")
        self.out("  which works in the background in your JobHunt folder. Claude Code asks you to trust a folder")
        self.out("  once before it works there on its own. JobHunt never answers that question for you.")
        self.out(f"  Folder: {home}")
        if self.dry or not self.interactive:
            self.out("  Later, run `jobhunt open-ai` (or press 'Open Claude here' on the dashboard) and answer Yes.")
            return
        if not self.yes("  Open Claude now in a new window?", True):
            self.out("  OK - run `jobhunt open-ai` when you're ready. Until then Apply/sweeps wait in the queue.")
            return
        res = (self.launch or ai_session.open_session)("claude")
        if not res.get("ok"):
            self.out(f"  ! {res.get('error') or res.get('message')}")
            return
        self.out("  " + (res.get("message") or "Opened."))
        self.input("  Press Enter here once you've answered Yes in the Claude window (you can then close it)... ")
        st = ai_session.trust_state("claude", probe=True)
        if st is True:
            self.out("  ✓ Done - Claude can now take tasks from the dashboard.")
        else:
            self.out("  Not confirmed yet. Run `jobhunt open-ai` again and answer Yes to the trust question.")

    def summary(self, prefs, parsed):
        p = prefs
        self.out(f"  Main track:     {', '.join(p['tracks']['dream']['titles'][:5])}")
        self.out(f"  Stop-gap track: {', '.join(p['tracks']['stopgap']['titles'][:5])}")
        self.out(f"  Pay floor:      £{p['salary']['floor']:,}   Remote OK: {p['location'].get('remote_ok')}")
        self.out(f"  Searches:       {len(p['harvest']['searches'])}")
        self.out(f"  JobSpy:         {'on' if p.get('harvest', {}).get('jobspy_enabled') else 'off (`jobhunt sources jobspy on`)'}")
        if parsed:
            body = json.dumps({k: v for k, v in parsed["content"].items() if k != "_note"})
            todos, unv = body.count("TODO"), body.count("UNVERIFIED")
            self.out(f"  CV facts:       {todos} TODO(s), {unv} UNVERIFIED item(s) to check in {paths.cv_content_path()}")
        self.out("\nNext:\n  jobhunt demo     look around with fictional data\n"
                 "  jobhunt run      harvest and score today's roles\n  jobhunt serve    open your dashboard\n"
                 "  jobhunt doctor   check everything, including your AI connections")


def run(args, input_fn=input, out=_out) -> int:
    return Wizard(args, input_fn, out).run()
