# Using JobHunt with an AI assistant

JobHunt includes an [MCP](https://modelcontextprotocol.io) server. Once it's connected, your assistant can do the legwork (searching, reading adverts, scoring fit honestly, drafting CVs, keeping the log) while you make the decisions.

**What it can't do:** there is no tool that submits an application, fills in a form or contacts an employer. That's deliberate. You review and press Submit yourself.

## Install with the MCP extra

```bash
pip install "jobhunt-engine[mcp,import] @ git+https://github.com/Ezzfreeze/jobhunt-engine"
```

## Claude Code

```bash
claude mcp add jobhunt -- jobhunt mcp
```

If `jobhunt` isn't on your PATH (for example, it's inside a virtual environment), give the full path instead:

```bash
claude mcp add jobhunt -- /home/you/jobhunt-env/bin/jobhunt mcp          # macOS / Linux
claude mcp add jobhunt -- C:\Users\you\jobhunt-env\Scripts\jobhunt.exe mcp   # Windows
```

## Claude Desktop

Open **Settings → Developer → Edit Config** and add a `jobhunt` entry to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "jobhunt": {
      "command": "C:\\Users\\you\\jobhunt-env\\Scripts\\jobhunt.exe",
      "args": ["mcp"]
    }
  }
}
```

On macOS or Linux, use the path to `jobhunt-env/bin/jobhunt`. Restart Claude Desktop, and "jobhunt" appears in the tools list.

To keep your data somewhere other than `~/.jobhunt`, add `"env": {"JOBHUNT_HOME": "/path/to/folder"}` to the entry.

## Other MCP clients

Any client that can launch a stdio server works: the command is `jobhunt mcp`.

## The tools

| Tool | What it does |
|---|---|
| `get_profile` | Your search settings: tracks, salary, area, skills (no keys) |
| `search_jobs` | Harvest fresh roles with JobSpy using your saved searches, score them, return the top of the board |
| `list_board` | Open roles above the bar, best first |
| `get_job` | One job in full: advert text, score breakdown, past reviews |
| `record_review` | Store an honest read of the full advert (0–100 likelihood, reason, haves, gaps) and rescore |
| `rescore_board` | Re-score everything with the current preferences |
| `draft_cv` | Build a DOCX + PDF CV, tailored to a job, from your facts only |
| `log_application` | Record an application **you** submitted |
| `log_outcome` | Record a reply, with evidence (e.g. `source="gmail"`, `ref=<message id>`) |
| `list_applications` | Your applications and their stage |
| `get_insights` | What's converting: reply rates by role type, pay, work style and channel |

## Prompts to try

- *"Check my job board and read the top five adverts properly. For each, tell me honestly how likely I am to get it and why, and record your reviews."*
- *"Search for new roles, then give me the three worth applying to today, with what I have and what I'd be missing."*
- *"Draft a tailored CV for job 4cb8f2c6d34e1bf6. Don't add anything that isn't already in my CV facts."*
- *"I just applied to the Tidewater Freight role through their website. Log it."*
- *"Here's a rejection email I got. Log it against the right application, with the message ID as evidence."*
- *"Look at my stats. What kinds of role should I focus on next week?"*

If your assistant can also read your email (for example, a Gmail connector), it can find replies and log them as outcomes, with the message ID as evidence. That keeps the Stats page honest.

## Ground rules

These are built into the server's instructions and spelled out in [AGENTS.md](../AGENTS.md):
- **Facts only.** CVs and answers use only what's in your profile.
- **Never auto-submit.** The person reviews and submits every application.
- **Read before judging.** A likelihood comes from the full advert, not the title.
- **Harvest gently.** A few searches a day, not hundreds.
