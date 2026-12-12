# CLAUDE.md

Read [AGENTS.md](AGENTS.md). It holds the workflow and the hard rules: facts only, never auto-submit, harvest gently, evidence for every outcome.

Quick reference:
- Install for development: `pip install -e ".[dev,mcp,import]"`, then run `pytest`.
- Try it safely: `jobhunt demo --no-serve`, then `JOBHUNT_HOME=~/.jobhunt-demo jobhunt board`.
- MCP server: `jobhunt mcp` (register with `claude mcp add jobhunt -- jobhunt mcp`).
