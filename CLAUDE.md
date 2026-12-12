# CLAUDE.md

Read [AGENTS.md](AGENTS.md). It holds the workflow and the hard rules: facts only, never auto-submit, harvest gently, evidence for every outcome.

Quick reference:
- Install for development: `pip install -e ".[dev,mcp,import]"`, then run `pytest`.
- First-run wizard: `jobhunt setup` (detects AI tools, grounded CV parse, optional interview, MCP connect; `--dry-run` writes nothing). Never point it at a real user's AI configs in tests: fake HOME/USERPROFILE/APPDATA.
- Try it safely: `jobhunt demo --no-serve`, then `JOBHUNT_HOME=~/.jobhunt-demo jobhunt board`.
- Hand-offs: dashboard Apply / AI sweeps go to the user's AI via `jobhunt.dispatch` (`jobhunt dispatch status|kick|finish`); `jobhunt open-ai` opens a visible session (one-time folder trust). Tests must fake the runner/Popen - never launch a real CLI or window.
- Profile page (/profile) and `jobhunt profile`: every change is a diff the person confirms; every save snapshots profile/ to profile/history/ first. Never write cv_content.json/preferences.json behind the person's back.
- MCP server: `jobhunt mcp` (register with `claude mcp add jobhunt -- jobhunt mcp`).
