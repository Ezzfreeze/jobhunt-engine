"""MCP server: lets an AI assistant (Claude Desktop, Claude Code, any MCP client) use JobHunt.

    jobhunt mcp            # stdio transport - your assistant starts it, you don't

The assistant can search, read adverts, record its reading of fit, draft CVs and log what YOU
did. There is deliberately no tool that submits an application or sends a message.
"""
from __future__ import annotations

from . import tools

INSTRUCTIONS = """JobHunt is the user's local job-search engine. Work with the person, not for them:
- Use list_board / get_job to find roles; read the FULL advert (get_job) before judging fit.
- After reading, call record_review with an honest 0-100 likelihood, the reason, haves and gaps.
- draft_cv only rearranges the user's real facts. Never add experience, dates or skills they don't have.
- draft_cover_letter returns 'flags' (unverified sentences): show them to the person; never present them as fact.
- You must never submit applications or contact employers. Prepare, then let the person decide and submit.
- Only call log_application after the person confirms THEY submitted it; log_outcome needs evidence
  (e.g. source='gmail', ref=<message id>).
- Harvest gently: search_jobs at most a few times a day."""


def build_server():
    try:  # MCP Python SDK 2.x
        from mcp.server.mcpserver import MCPServer as Server
    except ImportError:
        try:  # SDK 1.x
            from mcp.server.fastmcp import FastMCP as Server
        except ImportError as e:  # pragma: no cover - depends on the optional extra
            raise SystemExit('The MCP server needs the mcp extra:  pip install "jobhunt-engine[mcp]"') from e
    mcp = Server("jobhunt", instructions=INSTRUCTIONS)
    for fn in (tools.get_profile, tools.list_board, tools.get_job, tools.record_review, tools.search_jobs,
               tools.draft_cv, tools.log_application, tools.log_outcome, tools.list_applications, tools.get_insights, tools.read_adverts, tools.skip_job,
               tools.draft_cover_letter):
        mcp.tool()(fn)

    @mcp.tool()
    def rescore_board() -> dict:
        """Re-score every stored job with the current preferences (no harvesting)."""
        r = tools.run_pipeline(harvest=False, auto_read=False)
        r.pop("log", None)
        return r

    @mcp.tool()
    def finish_task(task_id: int, status: str, result: str = "", found: int | None = None,
                    new: int | None = None) -> dict:
        """Report a dashboard hand-off task as finished (status ok|warn|failed, one-line result).
        Writes the Automations run log and starts the next queued task."""
        from . import dispatch
        return dispatch.finish(task_id, status, result, found, new)

    return mcp


def main():
    build_server().run()  # stdio


if __name__ == "__main__":
    main()
