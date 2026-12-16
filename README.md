# Legwork

![Legwork](docs/brand/logo-wordmark.svg)

[![Tests](https://github.com/Ezzfreeze/jobhunt-engine/actions/workflows/tests.yml/badge.svg)](https://github.com/Ezzfreeze/jobhunt-engine/actions/workflows/tests.yml) [![Ko-fi](https://img.shields.io/badge/Ko--fi-support%20this%20project-FF5E5B?logo=ko-fi&logoColor=white)](https://ko-fi.com/danielvickery)

**Legwork does the legwork. You make the call.**

An open-source, local-first job-search assistant for UK job seekers that harvests roles, judges which ones you can realistically land, prepares a factual tailored CV, and learns from your outcomes. Never applies for you: you make every decision and press every Submit.

> Legwork was previously called JobHunt Engine; the `jobhunt` command still works.

Built as a personal project exploring AI-assisted job search, with a person always in control. It ships with fictional demo data so you can try it in minutes. See **[PRODUCT_PLAN.md](PRODUCT_PLAN.md)** for how it becomes a product.

**Case study:** how it was framed, specified and delivered, and the decisions the evidence changed - [read it](docs/case-study/index.html) or [download the PDF](docs/case-study/case-study.pdf).

**Documentation:** start at **[docs/README.md](docs/README.md)** for the full guide - what it is, what it never does, and where to begin. A hosted GitBook version is coming.

![Demo: a tour of the dashboard - Today, Discover with a role scored for fit and interview likelihood, a CV in CV Studio, a cover letter, interview prep, the Pipeline board, Automations and the Ask AI panel (fictional data)](docs/demo.gif)

![Discover: the ranked board with a role open](docs/screenshots/jobs.png)

## What it does

```
 Harvest ──► Judge ──► Prepare ──► (you submit) ──► Learn
   │           │          │                          │
 JobSpy      likelihood  CV: DOCX+PDF             outcomes logged
 browser     pay floor   from one factual          with evidence ──► re-weights
 alert mail  commute     content model             conversion stats   scoring
```

- **Harvest:** job boards from ai-job-search's [community-portals](docs/JOB_BOARDS.md) (NHS Jobs, Germany, Denmark and more), your own browser session, or job-alert emails. [JobSpy](https://github.com/speedyapply/JobSpy) (Indeed and LinkedIn, no API keys) is **opt-in**: it stays off until you read the terms warning and run `jobhunt sources jobspy on` (see [Responsible use](#responsible-use)). Rows are deduped, and expired or unverifiable adverts are kept off the board.
- **Judge:** each role gets a 0–100 score that is mostly *likelihood of landing it* (60%), plus pay (15), location and work style (15) and time to hire (5). Likelihood starts as requirements-vs-profile matching. When the full advert has been read, that reading overrides it, with the reason, the skills you have and the gaps recorded. Hard rules keep long shots and non-commutable on-site roles off the board.
- **Read:** after every harvest your AI automatically reads the full advert of each role that could reach the board, after the filters run and within a daily budget, and rescores it. Advert reads can use any OpenAI-compatible API ([advert reading](docs/ADVERT_READING.md)). "Not for me" on any role teaches it what to rank lower next time.
- **Morning digest:** the **Today** page's "New strong matches today" card lists the roles whose full advert was read today and scored at or above your likelihood floor (65% by default), each with its reason. See [the user guide](docs/GUIDE.md#the-today-page).
- **Prepare:** an ATS-friendly CV as DOCX and PDF from a single content model, with the headline and highlights tailored to the advert. It never invents experience. Pick from 12 CV designs and 58 colour combinations ([CV templates](docs/CV_TEMPLATES.md)). Or describe the look you want to your own AI in **CV Studio** and save it as your own template ([CV Studio](docs/CV_STUDIO.md)).
- **Cover letters:** your AI drafts a UK-style letter for the role, then a second pass checks every claim against your CV and the advert. Anything it can't trace is highlighted for you to check, never silently kept. DOCX, PDF in your CV's design, a text copy for application forms and a short version for Easy Apply ([cover letters](docs/COVER_LETTERS.md)).
- **Apply queue:** star a role (**Queue to apply**) and Legwork prepares its tailored CV, cover letter and grounded draft answers in the background, ready on the **Today** page for you to check and submit. Legwork can detect confirmation emails and mark a prepared application applied, while keeping the evidence; you still press Submit yourself. See [the user guide](docs/GUIDE.md#day-2-choose-what-to-apply-for) and [email alerts and application confirmations](docs/ALERTS.md#detect-application-confirmations).
- **Interview prep:** when an application reaches screening or interview, a prep pack is built: a checklist, a brief of the role from the advert, "tell me about yourself", likely questions with answers linked to your real STAR stories, the awkward points handled honestly, and questions to ask. A checker removes phrases your notes ban and flags any number it can't trace back to you. Then practise in a mock interview and log how it went ([interview prep](docs/INTERVIEW_PREP.md)).
- **Learn:** every reply (acknowledgement, screening, interview, rejection) is logged as an event with its source. The Stats page breaks conversion down by role type, pay band, work style, track and channel, and those numbers feed back into the scoring weights.
- **Operate:** an Automations page shows every sweep's last run, health and cadence, with run, queue and pause controls. A scheduled daily run harvests and rescores unattended.
- **Ask your AI:** a collapsible side panel on every page (Ctrl+/) talks to the AI you already use (Claude Code, Codex, Gemini, Antigravity or Ollama). It can read your board, suggest settings changes you confirm with one click (and undo), and draft a redacted bug report you file on GitHub yourself. See [the chat panel](docs/AI_ASSISTANTS.md#chat-panel) and [bug reports](docs/BUG_REPORTS.md).

| Stats | Automations |
|---|---|
| ![Stats](docs/screenshots/stats.png) | ![Automations](docs/screenshots/automations.png) |
| **Profile** ([docs/PROFILE.md](docs/PROFILE.md)) | |
| ![Profile](docs/screenshots/profile.png) | |

## How this compares to ai-job-search

Legwork complements [ai-job-search](https://github.com/ai-job-search-dev/ai-job-search) (MIT, by MadsLorentzen) rather than replacing it. It uses that project's community-portals job-board definitions and credits them - see [Job boards](docs/JOB_BOARDS.md).

| | ai-job-search | Legwork |
|---|---|---|
| Form | Claude Code slash-command framework | Installable Python package: CLI, local dashboard and MCP server |
| AI | Claude Code | Any: Claude Code, Codex, Gemini CLI, Antigravity, local Ollama, or an OpenAI-compatible API |
| Job sources | community portals | community portals + JobSpy opt-in + your browser session + job-alert emails |
| Scoring | AI-assisted evaluation | Likelihood from the full advert read, pay, location and speed; learns from "Not for me" |
| Tracking | Their tracker - see their docs | SQLite pipeline with evidence-logged outcomes and stats |
| CV + cover letters | Grounded and tailored - see their docs | Grounded and tailored: one factual content model, checked against your CV |
| Interview prep | See their docs | Story bank, prep packs and mock interviews |
| Best for | People who live in Claude Code | People who want a dashboard and scheduled daily runs |

## Results from real use

- One day's harvest of **168 roles came down to 4 worth applying for** after the adverts were read; keyword scoring alone had put 89 above the bar. That gap is why advert reading overrides keywords.
- Within a few weeks the outcome stats showed which role types and work styles were actually converting, and that roles rated "60%+ likely" were being over-scored. The scoring weights were rebalanced the same day.
- The **Track record** page (`/track-record`, `jobhunt track-record`) now calibrates read likelihoods against each user's own interview outcomes and learns strongly-shrunk factor offsets. With little history it stays close to the original read and labels the prediction as learning; unread adverts remain capped at 65%.
- Reconciliation checks caught dead and duplicate adverts, applications missing from the board, and a date error in a CV template. Each one became an automated rule.

## Quick start

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/Ezzfreeze/jobhunt-engine/main/install.ps1 | iex
```

**macOS / Linux (Terminal):**

```sh
curl -fsSL https://raw.githubusercontent.com/Ezzfreeze/jobhunt-engine/main/install.sh | sh
```

The installer creates an isolated Python environment, installs Legwork for your user, runs a check, and offers to open a fictional demo. It never changes system Python packages. See **[docs/INSTALL.md](docs/INSTALL.md)** for what it does and how to uninstall.

### Prefer to do it yourself?

You need Python 3.10 or newer:

```bash
pip install "jobhunt-engine[mcp,import] @ git+https://github.com/Ezzfreeze/jobhunt-engine"

legwork demo        # look around first: fictional data in its own folder, opens the dashboard
legwork setup       # first-run wizard: finds your AI tools, reads your CV, optional 10-question interview, connects MCP
legwork run         # harvest fresh roles, score them, write the report
legwork serve       # open the dashboard at http://127.0.0.1:8765
```

Both `legwork` and `jobhunt` run the same CLI. `legwork setup` works with whatever AI you already have (Claude Code, Codex, Gemini CLI, Antigravity, Claude Desktop, Cursor or local Ollama), or none. If an AI reads your CV, every fact it returns is checked against the CV text, and anything it can't trace is dropped or flagged. Only the AI you choose sees your CV; with Ollama it never leaves your computer. Prefer no AI? `legwork init` asks the basics instead.

Step-by-step instructions for Windows, macOS and Linux are in **[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)**.

New here? **[docs/GUIDE.md](docs/GUIDE.md)** is the user guide: a day-by-day walkthrough of your first week, every page, the settings that matter, troubleshooting and privacy.

### Everyday commands

| Command | What it does |
|---|---|
| `jobhunt run` | Harvest (JobSpy, opt-in), score, store and report. `--no-harvest` just re-scores |
| `jobhunt board` | Open roles above the bar, best first |
| `jobhunt job <id>` | One job in full: advert text, score reasons, your reviews |
| `jobhunt commute [--job <id>]` | What the commute check makes of the open roles (office days, distance, verdict) |
| `jobhunt review <id> 65 "why" --haves "a;b" --gaps "c"` | Record your read of the full advert; it overrides keyword matching |
| `jobhunt cv <id>` | Tailored CV as DOCX + PDF, built only from your facts |
| `jobhunt apply-log <id> --method "company site"` | Record an application you submitted |
| `jobhunt outcome <app> interview --source gmail --ref <msg id>` | Log a reply, with its evidence |
| `jobhunt prep <app>` / `jobhunt mock <app>` | Interview prep pack / practise with your AI as the interviewer |
| `jobhunt stats` | What is converting |
| `jobhunt schedule --install` | Run every morning (Task Scheduler, launchd or cron) |
| `jobhunt doctor` | Check the install, profile, database and connectivity |
| `legwork update` | Update this installed branch and show the version change |

Your data lives in `~/.jobhunt` (set `JOBHUNT_HOME` to move it). Every setting is explained in [docs/CONFIG.md](docs/CONFIG.md).

### Hook up your AI assistant

`jobhunt mcp` is an [MCP](https://modelcontextprotocol.io) server, so Claude (or any MCP client) can search, read adverts, record honest fit scores, draft CVs and log outcomes. It has no tool that submits applications or contacts employers.

```bash
claude mcp add jobhunt -- jobhunt mcp          # Claude Code
```

For Claude Desktop and example prompts, see [docs/AI_ASSISTANTS.md](docs/AI_ASSISTANTS.md). The working rules the assistant follows are in [AGENTS.md](AGENTS.md).

## How it's built

| Area | Files (`src/jobhunt/`) |
|---|---|
| CLI and MCP | `cli.py`, `mcp_server.py`, with `tools.py` as the shared operations layer (no submit tool by design) |
| Scoring | `score.py`: likelihood, pay, location and speed, with hard gates |
| Storage | `db.py`: SQLite with `jobs`, `applications`, `reviews`, `app_events`, `runs`, `agent_tasks` |
| Pipeline | `run_daily.py`: harvest → dedupe → score → reconcile → rescore → report |
| Harvest | `jobspy_harvest.py` (JobSpy, opt-in), plus `browser_indeed.py` and `email_ingest.py` for assistant-driven sweeps |
| Advert reads | `rescore_db.py`: the `reviews` table that overrides keyword likelihood |
| Outcomes | `outcomes.py`: evidence-logged events, plus stats and insights |
| Dashboard | `app.py` (stdlib HTTP), `ui.py` shell, `jobs_page.py`, `stats_page.py`, `automations_page.py` |
| CV | `cvbuild.py` (python-docx and reportlab from one content model), `cvimport.py` (CV to skeleton, never invents) |
| Setup | `wizard.py` (`jobhunt init`), `ops.py` (`doctor`, `schedule`), `paths.py` (where files live) |
| Design & brand | `design/design-system.md` (tokens and components), `design/bar.md` (the quality bar each page was reviewed against), `docs/brand/brand.md` (brand guide and logo assets) |

Tests: `pip install -e ".[dev,mcp,import]"`, then `pytest`. CI runs on Ubuntu and Windows with Python 3.10–3.12.

**Design choices**
- **Human in the loop.** The engine prepares and the person submits. Auto-apply bots break board terms, spam recruiters and get filtered out.
- **Local-first.** Your CV and outcomes stay on your machine. Harvesting runs from your session at a gentle pace.
- **Evidence over intuition.** Every outcome links back to the email or message that proves it, so the stats can be checked.
- **AI-agnostic.** The engine is plain Python and SQLite. Any assistant can drive it through the CLI or the MCP server. See the roadmap in [PRODUCT_PLAN.md](PRODUCT_PLAN.md).

## Responsible use

Respect each job board's terms. Keep harvesting low-volume and personal, never submit applications automatically, and only put true facts in your profile.

JobSpy harvests Indeed and LinkedIn by scraping, which those sites' terms of service prohibit. It is therefore off until you switch it on: `jobhunt run` skips it and prints one reminder line, and the Automations page shows it as Off. Read the warning and opt in with `jobhunt sources jobspy on` (it prints the warning first and asks for a `yes`); `jobhunt sources jobspy off` turns it back off and `jobhunt sources jobspy status` shows where you are. Accounts and IP addresses can be rate-limited or blocked, so keep it to a few searches a day - the choice, and the responsibility, are yours.

## Licence

MIT. JobSpy is MIT-licensed by its authors. Job-board definitions from ai-job-search-dev/community-portals (MIT).

## Support

Legwork is free and open source. If it saved you time or helped your search, you can [buy me a coffee on Ko-fi](https://ko-fi.com/danielvickery). Stars, issues and pull requests are just as welcome.
