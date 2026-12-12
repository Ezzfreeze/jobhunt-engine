# CLAUDE.md

Read [AGENTS.md](AGENTS.md). It holds the workflow and the hard rules: facts only, never auto-submit, harvest gently, evidence for every outcome.

Quick reference:
- Install for development: `pip install -e ".[dev,mcp,import]"`, then run `pytest`.
- First-run wizard: `jobhunt setup` (detects AI tools, grounded CV parse, optional interview, MCP connect; `--dry-run` writes nothing). Never point it at a real user's AI configs in tests: fake HOME/USERPROFILE/APPDATA.
- Try it safely: `jobhunt demo --no-serve`, then `JOBHUNT_HOME=~/.jobhunt-demo jobhunt board`.
- MCP server: `jobhunt mcp` (register with `claude mcp add jobhunt -- jobhunt mcp`).
