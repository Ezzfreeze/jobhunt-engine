# CLAUDE.md — Legwork

Read [AGENTS.md](AGENTS.md). It holds the workflow and hard rules for **Legwork**: facts only, never auto-submit, harvest gently, evidence for every outcome.

Quick reference:
- Install for development: `pip install -e ".[dev,mcp,import]"`, then run `pytest`.
- First-run wizard: `legwork setup` (detects AI tools, grounded CV parse, optional interview, MCP connect; `--dry-run` writes nothing). Never point it at a real user's AI configs in tests: fake HOME/USERPROFILE/APPDATA.
- Try it safely: `legwork demo --no-serve`, then `LEGWORK_HOME=~/.legwork-demo legwork board` (use an isolated demo home).
- Hand-offs: dashboard Apply / AI sweeps go to the user's AI via `legwork.dispatch` (`legwork dispatch status|kick|finish`); `legwork open-ai` opens a visible session (one-time folder trust). Tests must fake the runner/Popen - never launch a real CLI or window.
- Profile page (/profile) and `legwork profile`: every change is a diff the person confirms; every save snapshots profile/ to profile/history/ first. Never write cv_content.json/preferences.json behind the person's back.
- Interview prep (`interview_prep`, `stories`, /prep/<app_id>, /stories): story bank facts must stay grounded (cited CV lines, no new numbers); the post-check enforces banned phrases from profile/notes.md. Never send email, never let mock mode change anything. Tests: fake providers, LEGWORK_AUTO_PREP=0 by default.
- CV Studio (`cv_designs`, `cv_studio_page`, /cv-studio, `legwork cv-design`): the AI designs only (layout/colours/fonts/CSS), never content. All AI CSS goes through `cv_designs.sanitise_css`; saving needs the person's click. Tests: fake providers via monkeypatching `cv_designs.pick_provider`.
- MCP server: `legwork mcp` (register with `claude mcp add legwork -- legwork mcp`). `LEGWORK_HOME` is set for worker processes; previous home settings are mapped only by the one-release compatibility layer.
- Existing previous-default-home data stays in place until moved with `legwork migrate-home`; environment aliases remain supported for this release.
