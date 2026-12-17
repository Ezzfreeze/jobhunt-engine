# Using Legwork with an AI assistant

Legwork includes an [MCP](https://modelcontextprotocol.io) server. Once it's connected, your assistant can do the legwork (searching, reading adverts, scoring fit honestly, drafting CVs, keeping the log) while you make the decisions.

**What it can't do:** there is no tool that submits an application or contacts an employer. That's deliberate. Legwork prepares the form — you review and press Submit yourself.

## Install with the MCP extra

```bash
pip install "legwork-app[mcp,import] @ git+https://github.com/Ezzfreeze/legwork-app"
```

## The easy way: `legwork setup`

`legwork setup` finds the AI tools you have and offers to connect each one. It shows the exact change first, asks you, backs up any file it edits, and never removes your other MCP servers. Run it again any time; if Legwork is already connected, it changes nothing.

```bash
legwork ai                              # what's installed, and is Legwork connected?
legwork setup --connect claude          # connect just one tool
legwork setup --connect all --dry-run   # preview every change without making it
```

It registers the **absolute path** to your `legwork` program, so apps that don't share your terminal's PATH (like Claude Desktop) can still start it.

## Connecting by hand

| Tool | How Legwork is registered | File or command |
|---|---|---|
| **Claude Code** | its own command | `claude mcp add --scope user legwork -- /full/path/to/legwork mcp` |
| **Google Antigravity** (`agy` CLI) | its own command | `agy mcp add legwork -- /full/path/to/legwork mcp` |
| **OpenAI Codex CLI** | TOML | `~/.codex/config.toml` (or `$CODEX_HOME/config.toml`), see below |
| **Gemini CLI** | JSON, `mcpServers` | `~/.gemini/settings.json` |
| **Claude Desktop** | JSON, `mcpServers` | Windows `%APPDATA%\Claude\claude_desktop_config.json` · macOS `~/Library/Application Support/Claude/claude_desktop_config.json` · Linux `~/.config/Claude/claude_desktop_config.json` |
| **Cursor** | JSON, `mcpServers` | `~/.cursor/mcp.json` |
| **Ollama** | (not an MCP host) | used only to read your CV and run the interview locally |

JSON tools (Claude Desktop, Cursor, Gemini) take an entry like this:

```json
{
  "mcpServers": {
    "legwork": {
      "command": "C:\\Users\\you\\legwork-env\\Scripts\\legwork.exe",
      "args": ["mcp"]
    }
  }
}
```

Codex takes:

```toml
[mcp_servers.legwork]
command = "/home/you/legwork-env/bin/legwork"
args = ["mcp"]
```

Restart a desktop app after changing its config. To keep your data somewhere other than `~/.legwork`, add `"env": {"LEGWORK_HOME": "/path/to/folder"}` (JSON) or `env = { LEGWORK_HOME = "/path" }` (TOML).

Any other client that can launch a stdio MCP server works too: the command is `legwork mcp`.

## Reading your CV with AI

During `legwork setup` the AI you choose reads your CV once, headlessly. Each tool runs in its own way, in an empty temporary folder, asked for JSON only:

| Tool | How it's run |
|---|---|
| Claude Code | `claude -p ... --output-format json` (file and web tools disabled) |
| Codex | `codex exec --sandbox read-only -` |
| Gemini CLI | `gemini -p ... --approval-mode plan` |
| Antigravity | `agy -p ... --mode plan` |
| Ollama | local HTTP API, any chat model you've pulled (`--model` to choose) |

Every fact it returns is then checked against your CV text. What can't be traced is dropped or marked UNVERIFIED. **Only the tool you choose sees your CV; Ollama keeps it on your computer.**

## Hand-off: buttons start your AI

The dashboard's buttons don't wait for you to open a chat:

- **Draft CV** builds the tailored DOCX + PDF straight away (no AI needed). It's ready in a few seconds.
- **Apply**, and **Run** on an email/browser sweep (Gmail, job-alert emails, Reed, Indeed, LinkedIn), queue the task
  *and* hand it to your AI at once:
  - **Claude Code** gets a background session with Chrome
    (`claude --bg --chrome --permission-mode default -n "Legwork: ..."`), started in your Legwork folder. Every
    browser action waits for your approval - Legwork never starts a browser hand-off in an auto or bypass
    permission mode, and refuses to launch one that would. Sweeps that don't use a browser (Gmail, alert emails)
    run without Chrome in automatic mode. Watch, approve or join it with `claude agents` / `claude attach <id>`.
    Legwork prepares the form — you review and press Submit yourself.
  - **Codex, Gemini CLI, Antigravity** run as a background process (log in `~/.legwork/data/worker_logs/`). They have
    no browser, so they prepare the materials: tailored CV and draft answers.
- One task runs at a time; the next starts when it finishes. If a hand-off fails, Legwork waits 10 minutes before
  retrying and logs the reason once.
- Everything shows on **Automations** in the run log: *Apply prep (AI hand-off)*, *CV drafts* and each sweep, with
  hand-off, finish and failure rows.

The AI chosen during `legwork setup` is the default for all tasks. Override hand-offs or any other task with
`legwork ai set handoffs codex`; run `legwork ai` to see every resolved model and why. `ai.worker` remains a
read-only legacy value for older preferences. By hand:

```bash
legwork dispatch status            # what's queued / with your AI
legwork dispatch kick --dry-run    # show the exact command it would run
legwork dispatch finish 12 ok "prepared at the review page"
```

### The one-time "trust this folder" step (Claude Code)

Claude Code asks you to trust a folder before it will work there on its own. Legwork's hand-offs run in your Legwork
folder, so it needs a Yes **once**:

```bash
legwork open-ai        # opens a normal Claude window in your Legwork folder - answer Yes, then close it
```

`legwork setup` offers this step, the dashboard shows an **Open Claude here** banner until it's done, and
`legwork doctor` reports it. Legwork never answers the question for you and never uses flags that skip it. Queued
tasks start by themselves once it's done. The **Open Claude session** button (top bar) opens the same window any
time you want to watch or steer the work.

### Your private notes

Put your own rules and context in `~/.legwork/profile/notes.md`, e.g. "never mention my notice period" or
"company X already said no". Every hand-off tells your AI to read it first, and `get_profile` returns it to MCP
clients. It lives in your home folder, never in the repo.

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

## Chat panel

Every dashboard page has an **Ask AI** panel on the right. Open it with the top-bar button, the speech-bubble rail, or **Ctrl+/** (Cmd+/ on a Mac). **Esc** stops an answer; a second Esc closes the panel. It never opens by itself.

![Chat panel, open, with a short conversation](screenshots/chat_conversation.png)

**It uses the AI you already have.** Legwork picks, in order: the AI you chose in **⋯ → Switch AI**, your hand-off AI, then the first one it finds that it can run safely.

| AI | How chat works | What leaves your computer |
|---|---|---|
| **Claude Code** | Looks things up live through a restricted Legwork connection (`legwork mcp --profile chat`), streams its answer | Your messages and the Legwork data it looks up go to Anthropic |
| **Ollama** | Looks things up live if the model supports tools; otherwise answers from a summary of your data | Nothing: it runs on this computer |
| **Codex CLI / Gemini CLI** | Answers from a summary of your data (profile without contact details, top of the board, recent errors). Off until you tick *I understand* in Switch AI: their read-only / plan modes block writes, not reads, so they can still read files on this computer (your CV, notes, other folders) and Gemini can fetch web pages | That summary, your messages and anything they choose to read go to OpenAI / Google |
| **Antigravity (`agy`)** | Same as Codex, also off until you tick *I understand* (it may load your own MCP servers) | As above, to Google |
| **Claude Desktop / Cursor** | Not available in the panel (they can't run headless). Chat with Legwork in the app itself | — |
| **None found** | Help mode: setup help, **Check my setup** and **Report a problem** still work | Nothing |

Before the first message to a cloud AI the panel asks you once. Your CV file and contact details are never sent from chat, and the history stays in `data/chat.db` on your computer (kept 30 days; **⋯ → Clear history** deletes it; `chat.retention_days` in preferences changes it).

**Your AI can only suggest; you decide.** When you ask for a change ("lower my pay floor", "stop showing warehouse jobs"), it creates a card showing exactly what would change and how your board would move. Nothing happens until you press **Apply**. Every applied change is backed up to `profile/backups/` first and can be undone for 24 hours (if nothing else has changed since). Cards expire after 30 minutes.

![A suggested settings change waiting for Apply](screenshots/chat_proposal.png)

What chat can change: pay floor / target / strong, the board bar, words and employers to hide or flag, search radius, remote/hybrid OK, and the job titles in each track. It can also suggest preparing an application (the normal Apply hand-off: your AI stops before Submit), pausing or resuming an automation, or re-scoring the board. It **cannot** touch your CV facts, contact details, saved searches, skills, scoring weights, API keys, notes, which AI Legwork uses, run harvests, log applications, or do anything on GitHub.

**Adverts can contain text aimed at AI.** Advert text is passed to your AI marked as untrusted data. Once your AI has read an advert (or application / run notes) in a conversation, the rest of that conversation counts as having read it, because the text is still in what the AI sees: every card says so, it can't remove a filter, prepare an application or pause an automation, a likelihood it wants to save becomes a card you apply, and a bug report it drafts is kept short and flagged. Start a **New chat** (the ⋯ menu) and ask again if you meant it.

**Help without an AI.** *Help me set up Claude in Chrome* shows the steps and a live checklist (Claude Code installed, `--chrome` available, folder trusted, MCP connected, Chrome installed, last Apply hand-off). **Check my setup** runs `legwork doctor`'s checks.

**From the terminal:** `legwork chat "which three jobs should I apply to today?"` uses the same engine (cards it suggests are applied from the dashboard). `serve --no-chat` hides the panel; a `serve --no-dispatch` dashboard is read-only, so cards can't be applied there.

How each AI is kept isolated, the HTTP API and the data formats are in [chat.md](chat.md).

## Ground rules

These are built into the server's instructions and spelled out in [AGENTS.md](https://github.com/Ezzfreeze/legwork-app/blob/main/AGENTS.md):
- **Facts only.** CVs and answers use only what's in your profile.
- **Never auto-submit.** The person reviews and submits every application.
- **Read before judging.** A likelihood comes from the full advert, not the title.
- **Harvest gently.** A few searches a day, not hundreds.
