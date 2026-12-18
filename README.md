<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-wordmark-light.svg">
    <img src="docs/brand/logo-wordmark.svg" alt="Legwork" width="320">
  </picture>
</p>

<p align="center"><strong>Legwork does the legwork. You make the call.</strong></p>

<p align="center">
A free job-search helper that runs on your own computer. It finds roles, reads the adverts, tells you honestly which ones are worth your time, and gets your CV and cover letter ready. You check everything and press Submit yourself.
</p>

<p align="center">
  <a href="https://github.com/Ezzfreeze/legwork-app/actions/workflows/tests.yml"><img src="https://github.com/Ezzfreeze/legwork-app/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="https://ko-fi.com/danielvickery"><img src="https://img.shields.io/badge/Ko--fi-support%20this%20project-FF5E5B?logo=ko-fi&amp;logoColor=white" alt="Ko-fi"></a>
</p>

![A short tour of Legwork: the Today page, a role scored for fit, a CV design, a cover letter, interview prep, the pipeline board and the Ask AI panel. All the data is fictional.](docs/demo.gif)

## What it does for you

- **Finds jobs for you.** Fresh roles from job boards, your own browser and your job-alert emails, so you are not searching every morning.
- **Actually reads the adverts.** It reads the whole advert, not just the title, and keeps expired and duplicate roles off your list.
- **Tells you the truth about your chances.** Each role gets a plain "how likely is an interview" figure, with the reasons and the gaps. A 30% match is called a 30% match.
- **Gets your paperwork ready.** A CV and a cover letter for each role, built only from facts in your own CV. It never invents experience, and it highlights anything it cannot trace back to you.
- **Legwork prepares the form — you review and press Submit yourself.** It drafts answers from your facts; it never sends anything or contacts an employer for you. With the browser companion connected, any AI Legwork supports (including local Ollama) fills the form in your browser, uploads your tailored CV and stops before Submit; without it, Claude Code can use Claude in Chrome, and other AIs prepare the materials.
- **Keeps your data at home.** Your CV, your notes and your results stay on your computer.

## See it

**Today: your morning at a glance.** The best new matches, each with the reason it made the list.

![Today page: new strong matches, each with a likelihood and a short reason, above a coastal sunrise illustration](docs/screenshots/today.png)

**Discover: every role ranked, with the honest reasons.** Open one to see what you have, what you lack and what to do next.

![Discover page: ranked roles on the left, one open on the right with its likelihood and reasons](docs/screenshots/discover.png)

**Pipeline: where every application stands.** Move a card when something happens. Nothing is sent to an employer.

![Pipeline page: Saved, Applied, Interview and Offer columns with application cards](docs/screenshots/pipeline.png)

**CV Studio: describe the look you want.** Your AI designs the layout and colours. Every word still comes from your own CV facts.

![CV Studio: a list of CV layouts beside a live preview of the CV](docs/screenshots/cv_studio.png)

<details>
<summary>More screenshots</summary>

| Interview prep | Cover letter |
|---|---|
| ![Interview prep workspace for a role, with a checklist and readiness score](docs/screenshots/prep_page.png) | ![A cover letter preview with a panel showing that every sentence was checked](docs/screenshots/cover_letter.png) |
| **Insights: what is holding you back** | **Track record** |
| ![Insights page: gaps that keep coming up in the adverts, with a next step for each](docs/screenshots/insights.png) | ![Track record page: how predicted likelihood compares with your real interview outcomes](docs/screenshots/track_record.png) |
| **Stats** | **Automations** |
| ![Stats page: applications per day and what the data says](docs/screenshots/stats.png) | ![Automations page: every scheduled task with its last run and health](docs/screenshots/automations.png) |
| **Commute** | **Profile** |
| ![Commute page: a UK map with your commute radius and settings](docs/screenshots/commute.png) | ![Profile page: your CV facts and search settings](docs/screenshots/profile.png) |

</details>

## Get started

One line installs it. You need Python 3.10 or newer; the installer tells you how to get it if you don't have it.

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/Ezzfreeze/legwork-app/main/install.ps1 | iex
```

**macOS / Linux (Terminal):**

```sh
curl -fsSL https://raw.githubusercontent.com/Ezzfreeze/legwork-app/main/install.sh | sh
```

It installs Legwork in its own folder for your user only (no admin rights), runs a health check, and offers to open a demo with made-up data. Run it again to update, or see [docs/INSTALL.md](docs/INSTALL.md) for what it does line by line and how to uninstall.

**Prefer to do it yourself?**

```bash
pip install "legwork-app[mcp,import] @ git+https://github.com/Ezzfreeze/legwork-app"

legwork demo        # look around first: fictional data in its own folder, opens the dashboard
legwork setup       # first-run wizard: finds your AI tools, reads your CV, optional 10-question interview, connects MCP
legwork run         # harvest fresh roles, score them, write the report
legwork serve       # open the dashboard at the local address it prints
```

`legwork demo` is the safe place to start: it uses made-up data and never touches your own. Existing data in the previous default home is reused automatically; run `legwork migrate-home` when you want to move it to `~/.legwork`.

Step-by-step instructions for Windows, macOS and Linux are in **[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)**. The **[user guide](docs/GUIDE.md)** walks through your first week, every page, the settings that matter, troubleshooting and privacy. The full documentation starts at **[docs/README.md](docs/README.md)**.

## Bring your own AI

Legwork works with the AI you already use: Claude Code, Gemini, Codex, Antigravity, a local Ollama model, or any OpenAI-compatible key. If you have none, it still runs, with simpler rules in place of the AI. Only the AI you choose sees your CV, and with Ollama nothing leaves your computer. A hosted "Legwork Pass", which needs no key of your own, is planned.

## The technical detail

Everything below is for people who want to see how it works.

<details>
<summary>What it does, in full</summary>

```
 Harvest ──► Judge ──► Prepare ──► (you submit) ──► Learn
   │           │          │                          │
 JobSpy      likelihood  CV: DOCX+PDF             outcomes logged
 browser     pay floor   from one factual          with evidence ──► re-weights
 alert mail  commute     content model             conversion stats   scoring
```

- **Harvest:** job boards from ai-job-search's [community-portals](docs/JOB_BOARDS.md) (NHS Jobs, Germany, Denmark and more), your own browser session, or job-alert emails. [JobSpy](https://github.com/speedyapply/JobSpy) (Indeed and LinkedIn, no API keys) is **opt-in**: it stays off until you read the terms warning and run `legwork sources jobspy on` (see [Responsible use](#responsible-use-and-job-board-terms)). Rows are deduped, and expired or unverifiable adverts are kept off the board.
- **Judge:** each role gets a 0–100 score that is mostly *likelihood of landing it* (60%), plus pay (15), location and work style (15) and time to hire (5). Likelihood starts as requirements-vs-profile matching. When the full advert has been read, that reading overrides it, with the reason, the skills you have and the gaps recorded. Hard rules keep long shots and non-commutable on-site roles off the board. See [docs/SCORING.md](docs/SCORING.md).
- **Read:** after every harvest your AI automatically reads the full advert of each role that could reach the board, after the filters run and within a daily budget, and rescores it. Advert reads can use any OpenAI-compatible API ([advert reading](docs/ADVERT_READING.md)). "Not for me" on any role teaches it what to rank lower next time.
- **Morning digest:** the **Today** page's "New strong matches today" card lists the roles whose full advert was read today and scored at or above your likelihood floor (65% by default), each with its reason. See [the user guide](docs/GUIDE.md#the-today-page).
- **Prepare:** an ATS-friendly CV as DOCX and PDF from a single content model, with the headline and highlights tailored to the advert. It never invents experience. Pick from 12 CV designs and 58 colour combinations ([CV templates](docs/CV_TEMPLATES.md)). Or describe the look you want to your own AI in **CV Studio** and save it as your own template ([CV Studio](docs/CV_STUDIO.md)).
- **Cover letters:** your AI drafts a UK-style letter for the role, then a second pass checks every claim against your CV and the advert. Anything it can't trace is highlighted for you to check, never silently kept. DOCX, PDF in your CV's design, a text copy for application forms and a short version for Easy Apply ([cover letters](docs/COVER_LETTERS.md)).
- **Apply queue:** star a role (**Queue to apply**) and Legwork prepares its tailored CV, cover letter and grounded draft answers in the background, ready on the **Today** page for you to check and submit. Legwork can detect confirmation emails and mark a prepared application applied, while keeping the evidence; you still press Submit yourself. See [the user guide](docs/GUIDE.md#day-2-choose-what-to-apply-for) and [email alerts and application confirmations](docs/ALERTS.md#detect-application-confirmations).
- **Interview prep:** when an application reaches screening or interview, a prep pack is built: a checklist, a brief of the role from the advert, "tell me about yourself", likely questions with answers linked to your real STAR stories, the awkward points handled honestly, and questions to ask. A checker removes phrases your notes ban and flags any number it can't trace back to you. Then practise in a mock interview and log how it went ([interview prep](docs/INTERVIEW_PREP.md)).
- **Learn:** every reply (acknowledgement, screening, interview, rejection) is logged as an event with its source. The Stats page breaks conversion down by role type, pay band, work style, track and channel, and those numbers feed back into the scoring weights.
- **Operate:** an Automations page shows every sweep's last run, health and cadence, with run, queue and pause controls. A scheduled daily run harvests and rescores unattended.
- **Ask your AI:** a collapsible side panel on every page (Ctrl+/) talks to the AI you already use (Claude Code, Codex, Gemini, Antigravity or Ollama). It can read your board, suggest settings changes you confirm with one click (and undo), and draft a redacted bug report you file on GitHub yourself. See [the chat panel](docs/AI_ASSISTANTS.md#chat-panel) and [bug reports](docs/BUG_REPORTS.md).

The chat panel in use (it suggests, you decide):

| Ask a question | A suggested change waiting for Apply | A redacted bug report |
|---|---|---|
| ![Ask AI panel answering "Which 3 jobs should I apply to today?"](docs/screenshots/chat_conversation.png) | ![Ask AI panel showing a settings change card with Apply and Dismiss](docs/screenshots/chat_proposal.png) | ![Ask AI panel showing a drafted bug report to review](docs/screenshots/chat_bug_report.png) |

More on the Profile page ([docs/PROFILE.md](docs/PROFILE.md)): every change is shown as a diff first, and every save can be undone.

| Changes from a new CV | Settings preview and history |
|---|---|
| ![Profile page showing the changes found in an uploaded CV, ready to tick and apply](docs/screenshots/profile_diff.png) | ![Quick settings with a proposed change and the History list](docs/screenshots/profile_settings_history.png) |

More CV Studio designs ([docs/CV_STUDIO.md](docs/CV_STUDIO.md)):

| "Modern two-column with a teal sidebar" | "Classic serif, very ATS-friendly" |
|---|---|
| ![CV Studio with a teal sidebar design](docs/screenshots/cv_studio_teal.png) | ![CV Studio with a classic serif design](docs/screenshots/cv_studio_serif.png) |

Interview prep in more detail ([docs/INTERVIEW_PREP.md](docs/INTERVIEW_PREP.md)):

| Prep hub | Practice (dark theme) | Day-of page |
|---|---|---|
| ![Interview prep hub listing roles with readiness](docs/screenshots/prep_hub.png) | ![Practice page with a typed answer and feedback, in the dark theme](docs/screenshots/prep_practice_dark.png) | ![Day-of page with logistics and a 60-second story](docs/screenshots/prep_day.png) |

The same workspace and practice pages in the other theme: [prep workspace, dark](docs/screenshots/prep_page_dark.png) and [practice, light](docs/screenshots/prep_practice.png).

</details>

<details>
<summary>Everyday commands</summary>

| Command | What it does |
|---|---|
| `legwork run` | Harvest (JobSpy, opt-in), score, store and report. `--no-harvest` just re-scores |
| `legwork board` | Open roles above the bar, best first |
| `legwork job <id>` | One job in full: advert text, score reasons, your reviews |
| `legwork commute [--job <id>]` | What the commute check makes of the open roles (office days, distance, verdict) |
| `legwork review <id> 65 "why" --haves "a;b" --gaps "c"` | Record your read of the full advert; it overrides keyword matching |
| `legwork cv <id>` | Tailored CV as DOCX + PDF, built only from your facts |
| `legwork fill <id> [--tab N]` | Fill the application form in your browser via the companion (stops before Submit) |
| `legwork apply-log <id> --method "company site"` | Record an application you submitted |
| `legwork outcome <app> interview --source gmail --ref <msg id>` | Log a reply, with its evidence |
| `legwork prep <app>` / `legwork mock <app>` | Interview prep pack / practise with your AI as the interviewer |
| `legwork stats` | What is converting |
| `legwork schedule --install` | Run every morning (Task Scheduler, launchd or cron) |
| `legwork doctor` | Check the install, profile, database and connectivity |

Your data lives in `~/.legwork` (set `LEGWORK_HOME` to move it). Every setting is explained in [docs/CONFIG.md](docs/CONFIG.md).

`legwork setup` works with whatever AI you already have (Claude Code, Codex, Gemini CLI, Antigravity, Claude Desktop, Cursor or local Ollama), or none. If an AI reads your CV, every fact it returns is checked against the CV text, and anything it can't trace is dropped or flagged. Prefer no AI? `legwork init` asks the basics instead.

</details>

<details>
<summary>Hook up your AI assistant (MCP)</summary>

`legwork mcp` is an [MCP](https://modelcontextprotocol.io) server, so Claude (or any MCP client) can search, read adverts, record honest fit scores, draft CVs and log outcomes. It has no tool that submits applications or contacts employers.

```bash
claude mcp add legwork -- legwork mcp          # Claude Code
```

For Claude Desktop and example prompts, see [docs/AI_ASSISTANTS.md](docs/AI_ASSISTANTS.md). The working rules the assistant follows are in [AGENTS.md](AGENTS.md).

</details>

<details>
<summary>How scoring works and how it is built</summary>

| Area | Files (`src/legwork/`) |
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
| Setup | `wizard.py` (`legwork init`), `ops.py` (`doctor`, `schedule`), `paths.py` (where files live) |
| Design & brand | `design/design-system.md` (tokens and components), `design/bar.md` (the quality bar each page was reviewed against), `docs/brand/brand.md` (brand guide and logo assets) |

</details>

<details>
<summary>Design choices</summary>

- **Human in the loop.** The engine prepares and the person submits. Auto-apply bots break board terms, spam recruiters and get filtered out.
- **Local-first.** Your CV and outcomes stay on your machine. Harvesting runs from your session at a gentle pace.
- **Evidence over intuition.** Every outcome links back to the email or message that proves it, so the stats can be checked.
- **AI-agnostic.** The engine is plain Python and SQLite. Any assistant can drive it through the CLI or the MCP server. See the roadmap in [PRODUCT_PLAN.md](PRODUCT_PLAN.md).

</details>

<details>
<summary>How this compares to ai-job-search</summary>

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

</details>

<details>
<summary>Results from real use</summary>

- One day's harvest of **168 roles came down to 4 worth applying for** after the adverts were read; keyword scoring alone had put 89 above the bar. That gap is why advert reading overrides keywords.
- Within a few weeks the outcome stats showed which role types and work styles were actually converting, and that roles rated "60%+ likely" were being over-scored. The scoring weights were rebalanced the same day.
- The **Track record** page (`/track-record`, `legwork track-record`) now calibrates read likelihoods against each user's own interview outcomes and learns strongly-shrunk factor offsets. With little history it stays close to the original read and labels the prediction as learning; unread adverts remain capped at 65%.
- Reconciliation checks caught dead and duplicate adverts, applications missing from the board, and a date error in a CV template. Each one became an automated rule.

</details>

<details>
<summary>Testing and CI</summary>

Install for development with `pip install -e ".[dev,mcp,import]"`, then run `pytest`. CI runs on Ubuntu and Windows with Python 3.10–3.12. Tests use a temporary `LEGWORK_HOME`, fake the AI and never touch a real profile.

</details>

<details>
<summary>Contributing and working rules</summary>

Stars, issues and pull requests are welcome. Before you change anything, read [AGENTS.md](AGENTS.md) (the workflow and the hard rules: facts only, never auto-submit, harvest gently, evidence for every outcome) and [CLAUDE.md](CLAUDE.md). Code lives in `src/legwork/`, and `tools.py` is the shared operations layer. Keep examples fictional, and never add a tool that submits applications: that boundary is the product. See [PRODUCT_PLAN.md](PRODUCT_PLAN.md) for the roadmap.

</details>

<details id="responsible-use-and-job-board-terms">
<summary>Responsible use and job-board terms</summary>

Respect each job board's terms. Keep harvesting low-volume and personal, never submit applications automatically, and only put true facts in your profile.

JobSpy harvests Indeed and LinkedIn by scraping, which those sites' terms of service prohibit. It is therefore off until you switch it on: `legwork run` skips it and prints one reminder line, and the Automations page shows it as Off. Read the warning and opt in with `legwork sources jobspy on` (it prints the warning first and asks for a `yes`); `legwork sources jobspy off` turns it back off and `legwork sources jobspy status` shows where you are. Accounts and IP addresses can be rate-limited or blocked, so keep it to a few searches a day - the choice, and the responsibility, are yours.

</details>

<details>
<summary>About this project</summary>

Legwork began as a personal project exploring AI-assisted job search with a person always in control, and it ships with fictional demo data so you can try it in minutes. See **[PRODUCT_PLAN.md](PRODUCT_PLAN.md)** for how it becomes a product.

**Case study:** how it was framed, specified and delivered, and the decisions the evidence changed - [read it](docs/case-study/index.html) or [download the PDF](docs/case-study/case-study.pdf). A hosted GitBook version of the documentation is coming.

</details>

## Licence

MIT. JobSpy is MIT-licensed by its authors. Job-board definitions from ai-job-search-dev/community-portals (MIT).

## Support

Legwork is free and open source. If it saved you time or helped your search, you can [buy me a coffee on Ko-fi](https://ko-fi.com/danielvickery). Stars, issues and pull requests are just as welcome.
