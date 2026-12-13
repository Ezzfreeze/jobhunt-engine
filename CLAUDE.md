# CLAUDE.md — Legwork

Read [AGENTS.md](AGENTS.md). It holds the workflow and the hard rules for **Legwork** (previously JobHunt Engine; both `legwork` and `jobhunt` commands work): facts only, never auto-submit, harvest gently, evidence for every outcome.

Quick reference:
- Install for development: `pip install -e ".[dev,mcp,import]"`, then run `pytest`.
- First-run wizard: `jobhunt setup` (detects AI tools, grounded CV parse, optional interview, MCP connect; `--dry-run` writes nothing). Never point it at a real user's AI configs in tests: fake HOME/USERPROFILE/APPDATA.
- Try it safely: `jobhunt demo --no-serve`, then `JOBHUNT_HOME=~/.jobhunt-demo jobhunt board`.
- Hand-offs: dashboard Apply / AI sweeps go to the user's AI via `jobhunt.dispatch` (`jobhunt dispatch status|kick|finish`); `jobhunt open-ai` opens a visible session (one-time folder trust). Tests must fake the runner/Popen - never launch a real CLI or window.
- Profile page (/profile) and `jobhunt profile`: every change is a diff the person confirms; every save snapshots profile/ to profile/history/ first. Never write cv_content.json/preferences.json behind the person's back.
- Interview prep (`interview_prep`, `stories`, /prep/<app_id>, /stories): story bank facts must stay grounded (cited CV lines, no new numbers); the post-check enforces banned phrases from profile/notes.md. Never send email, never let mock mode change anything. Tests: fake providers, JOBHUNT_AUTO_PREP=0 by default.
- CV Studio (`cv_designs`, `cv_studio_page`, /cv-studio, `jobhunt cv-design`): the AI designs only (layout/colours/fonts/CSS), never content. All AI CSS goes through `cv_designs.sanitise_css`; saving needs the person's click. Tests: fake providers via monkeypatching `cv_designs.pick_provider`.
- MCP server: `jobhunt mcp` (register with `claude mcp add jobhunt -- jobhunt mcp`).
