"""`legwork setup` - the recommended first-run wizard.

  1. Find the AI tools on this computer (Claude Code, Codex, Gemini, Antigravity, Claude Desktop,
     Cursor, Ollama).
  2. Read your CV with the AI you choose (or Ollama, fully local), then check every fact against
     the CV text. Nothing invented; gaps stay TODO; anything doubtful is flagged.
  3. Ask a few basics (pre-filled from the CV).
  4. Where to look for jobs: Adzuna and Reed API keys (optional quick test each; Reed is free, Adzuna
     has a limited free/trial tier and heavier use may need a paid plan), a pointer to
     community job boards (needs Bun), then JobSpy (scraping Indeed/LinkedIn) as a last, honest
     opt-in - off unless you say yes. Warns if no source ends up on.
  5. Optional interview - up to 10 questions about what you can't/won't do, your dream job, pay...
  6. Connect Legwork to the AI tools you tick (MCP), with a preview, a backup, and your OK.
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
        self._read_override = None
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
        if getattr(self.a, "remove_native", False):
            from . import native_messaging
            result = native_messaging.unregister()
            self.out("Browser native messaging " + ("removed" if result.get("ok") else "could not be removed: " + str(result.get("error"))))
            return 0 if result.get("ok") else 1
        self.out("Legwork setup - everything stays on this computer unless you choose an online AI below.")
        if self.dry:
            self.out("(dry run: nothing will be written)")
        prefs_exist = paths.prefs_path().exists()
        if prefs_exist and not self.a.force and not self.dry:
            if not self.yes(f"You already have {paths.prefs_path()}. Replace it (a backup is kept)?", False):
                self.out("Nothing changed. Use `legwork init` to edit basics, or `legwork setup --force`.")
                return 1

        # 1. detect
        self.section("1. AI tools on this computer")
        self.tools = ai_detect.detect(check_cli_connections=False) if not self.a.provider == "fake" else []
        self.out(ai_detect.table(self.tools) if self.tools else "  (detection skipped)")
        provider = self.choose_provider()
        from . import ai_routing
        default_spec = "rules" if provider is None or getattr(provider, "key", "") in ("fake", "openai-compat") else getattr(provider, "key", "rules")
        if getattr(provider, "key", "") == "openai-compat":
            default_spec = {"provider": "openai-compat", "model": provider.model,
                            "base_url": provider.base_url, "api_key_env": provider.api_key_env}
        if default_spec == "ollama" and getattr(provider, "model", None):
            default_spec = "ollama:" + provider.model
        if self.interactive and (not self.a.provider or self.a.provider == "fake"):
            options = ai_routing.options(prefs={}, tools=self.tools)
            if options:
                self.out("\n  Use a different AI for bulk advert reading? (Enter = same as default)")
                for index, (spec, label) in enumerate(options, 1):
                    choice = spec if isinstance(spec, str) else "openai-compat"
                    self.out(f"    {index}. {choice:<18} {label}")
                read_choice = self.ask("  bulk advert reading AI (number or provider key)", "")
                if read_choice:
                    try:
                        if not read_choice.isdigit() and read_choice.startswith("openai-compat"):
                            read_choice = "Invalid gateway selection; choose its numbered option."
                        if read_choice.isdigit() and 1 <= int(read_choice) <= len(options):
                            default_read_spec = options[int(read_choice) - 1][0]
                        else:
                            if read_choice.startswith("Invalid gateway"):
                                raise ValueError("gateway choice needs its configured numbered option")
                            default_read_spec = ai_routing.validate_spec(read_choice)
                    except ValueError:
                        self.out("  Unknown choice - keeping your default for advert reading.")
                    else:
                        if default_read_spec != default_spec:
                            self._read_override = default_read_spec
        elif getattr(self.a, "provider", None) and self.a.provider != "fake":
            default_spec = ai_routing.validate_spec(self.a.provider)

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
            self.out("  skipped - you can run `legwork init --from-cv FILE --force` later")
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
        title_excludes = self.ask_title_excludes()
        prefs = wizard.build_prefs(
            name=g.get("name") or self.a.name or "Your Name", email=g.get("email") or "", phone=g.get("phone") or "",
            town=town, nearby=nearby, radius=radius, remote_ok=remote_ok, floor=floor, main_family=main_family,
            stopgap_family=stop_family, main_titles=", ".join(g.get("likely_titles") or []) if main_family == "custom" else "",
            skills=g.get("skills") or (), excludes=self.a.exclude or "")
        if title_excludes:
            prefs.setdefault("scoring", {})["title_exclude"] = title_excludes
        if g.get("likely_titles") and main_family != "custom":
            prefs = interview.apply_patch(prefs, {"dream_titles": g["likely_titles"][:3]})
        ai_cfg = prefs.setdefault("ai", {})
        ai_cfg["default"] = ai_routing.validate_spec(default_spec)
        if getattr(self, "_read_override", None) is not None:
            ai_cfg.setdefault("tasks", {})["reads"] = self._read_override
        try:
            from . import score, profile
            old_prefs = score.load_prefs()
            routing_diff = profile.settings_diff(old_prefs, prefs)
        except Exception:
            old_prefs, routing_diff = {}, []
        self.out("\n  AI routing changes:")
        if not self.interactive:
            self.out("    saved as requested")
        else:
            self.out(f"    default: {ai_routing.provider_name(default_spec)}")
        if self.interactive and getattr(self, "_read_override", None) is not None:
            self.out(f"    advert reading override: {ai_routing.provider_name(self._read_override)}")
        if routing_diff:
            for line in routing_diff:
                if line.startswith("ai."):
                    self.out("    " + line)
        if self.interactive and not self.yes("  Save this AI routing as part of your preferences?", True):
            previous_ai = old_prefs.get("ai")
            if previous_ai:
                prefs["ai"] = previous_ai
            else:
                prefs.pop("ai", None)
        self._had_prefs_before = paths.prefs_path().exists()

        # 4. Sources: official free APIs first; JobSpy (scrapes Indeed/LinkedIn) is a last, honest opt-in.
        self.section("4. Where should I look for jobs?")
        self.ask_sources(prefs)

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
        if not self.dry and not getattr(self.a, "remove_native", False) and not os.environ.get("PYTEST_CURRENT_TEST"):
            from . import native_messaging
            native_result = native_messaging.register()
            self.out("  Browser bridge: " + ("native messaging registered" if native_result.get("registered") else
                                              "native messaging registration skipped: " + str(native_result.get("error") or "unavailable")))

        # 6. connect
        self.section("6. Connect Legwork to your AI tools (MCP)")
        self.connect()

        # 7. one-time Claude folder trust (hand-offs run Claude unattended in the Legwork home)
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

    # -------------------------------------------------- step 4: sources
    @staticmethod
    def mask(key) -> str:
        key = str(key or "")
        return "****" + key[-4:] if len(key) > 4 else "****"

    def probe(self, name, cfg):
        """One real request to check a key works. Returns (ok, detail). Tests replace this."""
        import base64
        import urllib.parse
        from . import sources
        try:
            if name == "adzuna":
                q = urllib.parse.urlencode({"app_id": cfg["app_id"], "app_key": cfg["app_key"],
                                            "results_per_page": "1", "what": "assistant",
                                            "content-type": "application/json"})
                data = sources._get_json(f"https://api.adzuna.com/v1/api/jobs/{cfg.get('country', 'gb')}/search/1?{q}")
            else:
                auth = base64.b64encode(f"{cfg['api_key']}:".encode()).decode()
                data = sources._get_json("https://www.reed.co.uk/api/1.0/search?keywords=assistant&resultsToTake=1",
                                         headers={"Authorization": f"Basic {auth}", "User-Agent": "Legwork/1.0"})
        except Exception as e:  # network, bad key, rate limit: all just "didn't work"
            return False, str(e)[:120]
        return True, f"{len(data.get('results', []))} result(s)"

    def ask_key_source(self, prefs, name, label, blurb, url, fields, key_line=None):
        """Ask for one API source. Blank = skip. Returns True if switched on."""
        self.out(f"\n  {label}: {blurb}")
        self.out("  " + (key_line or f"Free key: {url}"))
        vals = {}
        for f in fields:
            vals[f] = self.ask(f"  {f} (Enter to skip)", "").strip()
            if not vals[f]:
                self.out(f"  {label}: skipped - you can add it later in profile/preferences.json (sources.{name}).")
                return False
        cfg = {"enabled": True, **vals}
        if name == "adzuna":
            cfg["country"] = "gb"
        prefs.setdefault("sources", {})[name] = cfg
        self.out(f"  {label}: on. Saved " + ", ".join(f"{f} {self.mask(v)}" for f, v in vals.items())
                 + " (kept in your local preferences file; it never leaves this computer).")
        if self.yes("  Run one quick test search now?", True):
            ok, detail = self.probe(name, cfg)
            if ok:
                self.out(f"  Test search worked ({detail}).")
            else:
                self.out(f"  The test search didn't work ({detail}). Your keys are kept; check them at {url} "
                         "and run `legwork doctor` later.")
        return True

    def ask_sources(self, prefs):
        self.out("  Legwork can look in several places. Reed is a free official job-board API; Adzuna has a")
        self.out("  limited free/trial tier, and ongoing or heavier use may need a paid plan. Each key takes")
        self.out("  about two minutes. You can skip either and add it later.")
        on = []
        adzuna_line = ("Adzuna: register for an API key at https://developer.adzuna.com/ - there is a limited "
                       "free/trial tier; ongoing or heavier use may need a paid plan (check their current terms).")
        if self.ask_key_source(prefs, "adzuna", "Adzuna", "gathers listings from many UK job boards, with salary and location data.",
                               "https://developer.adzuna.com/", ("app_id", "app_key"), key_line=adzuna_line):
            on.append("Adzuna")
        if self.ask_key_source(prefs, "reed", "Reed", "one of the biggest UK job boards, searchable by keyword, place and salary.",
                               "https://www.reed.co.uk/developers", ("api_key",)):
            on.append("Reed")
        # community job boards
        from . import portals
        if portals.bun_exe():
            self.out("\n  Community job boards: boards like NHS Jobs can be added later with")
            self.out("  `legwork sources add-portal <board folder URL>` then `legwork sources enable <board> --accept-terms`")
            self.out("  (see docs/JOB_BOARDS.md).")
        else:
            self.out("\n  Community job boards (such as NHS Jobs) need Bun, which isn't installed. See docs/JOB_BOARDS.md.")
        # JobSpy, last
        self.out("\n  Optional extra: Indeed and LinkedIn directly. Their terms forbid automated scraping, so this is off unless you choose it.")
        if on:
            self.out(f"  You already have {len(on)} source{'s' if len(on) != 1 else ''} on, so you can safely skip this.")
        jobspy_on = self.ask_jobspy()
        prefs.setdefault("harvest", {})["jobspy_enabled"] = jobspy_on
        if jobspy_on:
            on.append("JobSpy")
        if not on:
            self.out("\n  ! No job source is on, so the daily scan will find nothing until you switch one on:")
            self.out("    - Adzuna (limited free/trial tier; may need a paid plan): https://developer.adzuna.com/")
            self.out("    - Reed (free key): https://www.reed.co.uk/developers")
            self.out("    - or `legwork sources jobspy on`")
            self.out("    Add keys under sources in your preferences file, or re-run `legwork setup --force`.")

    def ask_title_excludes(self) -> list[str]:
        """Ask once for optional whole-title words/phrases to block; unattended setup defaults to none."""
        from . import profile
        raw = self.ask("Any kinds of job you never want to see? (optional, comma list)", "")
        try:
            return [profile._clean_title_block(item) for item in profile._clean_list(raw, max_items=100, max_len=40)]
        except ValueError as exc:
            self.out(f"  Ignored blocked titles: {exc}")
            return []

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
                                         "off - enable it later with `legwork sources jobspy on`"))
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
        from . import profile
        profile.snapshot("before legwork setup preferences write")
        if dest.exists():
            dest.replace(dest.with_suffix(".json.bak"))
        dest.parent.mkdir(parents=True, exist_ok=True)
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
            self.out("  none chosen - you can run `legwork setup --connect claude` later")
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
        self.section("7. Allow Claude to work in your Legwork folder (one time)")
        home = paths.home()
        if ai_session.trust_state("claude") is True:
            self.out(f"  ✓ Claude is already allowed to work in {home}.")
            return
        self.out("  When you press Apply (or Run on an email/browser sweep), Legwork hands the job to Claude Code,")
        self.out("  which works in the background in your Legwork folder. Claude Code asks you to trust a folder")
        self.out("  once before it works there on its own. Legwork never answers that question for you.")
        self.out(f"  Folder: {home}")
        if self.dry or not self.interactive:
            self.out("  Later, run `legwork open-ai` (or press 'Open Claude here' on the dashboard) and answer Yes.")
            return
        if not self.yes("  Open Claude now in a new window?", True):
            self.out("  OK - run `legwork open-ai` when you're ready. Until then Apply/sweeps wait in the queue.")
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
            self.out("  Not confirmed yet. Run `legwork open-ai` again and answer Yes to the trust question.")

    def summary(self, prefs, parsed):
        p = prefs
        self.out(f"  Main track:     {', '.join(p['tracks']['dream']['titles'][:5])}")
        self.out(f"  Stop-gap track: {', '.join(p['tracks']['stopgap']['titles'][:5])}")
        self.out(f"  Pay floor:      £{p['salary']['floor']:,}   Remote OK: {p['location'].get('remote_ok')}")
        self.out(f"  Searches:       {len(p['harvest']['searches'])}")
        src = p.get("sources", {})
        st = lambda k: "on" if (src.get(k) or {}).get("enabled") else "off"
        self.out(f"  Sources:        Adzuna {st('adzuna')}, Reed {st('reed')}, "
                 f"JobSpy {'on' if p.get('harvest', {}).get('jobspy_enabled') else 'off (`legwork sources jobspy on`)'}")
        if parsed:
            body = json.dumps({k: v for k, v in parsed["content"].items() if k != "_note"})
            todos, unv = body.count("TODO"), body.count("UNVERIFIED")
            self.out(f"  CV facts:       {todos} TODO(s), {unv} UNVERIFIED item(s) to check in {paths.cv_content_path()}")
        self.out("\nNext:\n  legwork demo     look around with fictional data\n"
                 "  legwork run      harvest and score today's roles\n  legwork serve    open your dashboard\n"
                 "  legwork doctor   check everything, including your AI connections")


def run(args, input_fn=input, out=_out) -> int:
    return Wizard(args, input_fn, out).run()
