# Contributing to Legwork

Thanks for helping. Issues and pull requests are welcome.

## Set up

```bash
git clone https://github.com/Ezzfreeze/jobhunt-engine
cd jobhunt-engine
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev,mcp,import]"
pytest
```

`jobhunt demo --no-serve` builds fictional data in `~/.jobhunt-demo` to develop against.

## Ground rules

- **Keep the human in the loop.** Features that submit applications or message employers automatically won't be merged.
- **Facts only.** Anything that writes CV or application text must only use the person's own content.
- **Fictional examples.** No real people, employers or contact details in code, tests, fixtures or screenshots.
- **Be gentle with job boards.** New sources should be rate-limited and respect each site's terms.
- **Tests.** Add or update a test in `tests/`. Tests must use a temporary `JOBHUNT_HOME` (see `tests/conftest.py`).
- **Cross-platform.** Use `pathlib` / `paths.py`. CI runs on Ubuntu and Windows.

## Where things go

New operations go in `src/jobhunt/tools.py` first, then get a CLI command in `cli.py` and, if they suit an assistant, an MCP tool in `mcp_server.py`. See [AGENTS.md](AGENTS.md).
