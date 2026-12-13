# The Legwork user guide

This is the hub. It walks you through the whole journey, from installing to your first interview, and links to the detailed docs when you want more. You don't need to know how to code.

## 1. What Legwork does (and never does)

Legwork is a job-search assistant that runs on your own computer. Every morning it collects fresh roles, reads each full advert with the AI you already use, and tells you how likely you are to land it. It then prepares a tailored CV, a cover letter and draft answers for the roles you choose, and keeps track of what happens next. It is a Python app with a dashboard in your browser.

What it will **never** do:

- **Submit an application for you.** It can fill in a form up to the Review page. You press Submit.
- **Invent facts about you.** Your CV, letters and answers use only what is in your profile. Anything it can't trace is highlighted or marked `CHECK`.
- **Scrape without asking.** Sources that scrape sites whose terms forbid it (JobSpy, for Indeed and LinkedIn) are off until you switch them on.

![Discover: the jobs board with a role open](screenshots/jobs.png)

## 2. Install and first run

The full steps for Windows, macOS and Linux are in [GETTING_STARTED.md](GETTING_STARTED.md). In short, you need Python 3.10 or newer, then:

```bash
pip install "jobhunt-engine[mcp,import] @ git+https://github.com/Ezzfreeze/jobhunt-engine"
legwork doctor      # checks the install (the `jobhunt` command works everywhere too)
legwork demo        # try it first
legwork setup       # set up your own search
legwork serve       # open the dashboard
```

- **`jobhunt demo`** builds a fictional candidate in its own folder (`~/.jobhunt-demo`) and opens the dashboard. It never touches your data. Look around, then press `Ctrl+C` in the terminal.
- **`jobhunt setup`** is the first-run wizard. It finds your AI tools (Claude Code, Codex, Gemini CLI, Antigravity or Ollama), reads your CV, asks a few questions about pay and commute, and offers to connect your AI. It checks every fact against your CV text. You can run it with no AI at all; `jobhunt init` is the plain version.
- **`jobhunt serve`** opens the dashboard at `http://127.0.0.1:8765`.

Afterwards, open `~/.jobhunt/profile/cv_content.json` and replace anything marked **TODO**. Confirm anything marked **UNVERIFIED**. `jobhunt where` shows where your files are.

**No AI?** Everything still works, but adverts are read by simple rules rather than an AI, which is less accurate. **Ollama** is a free AI that runs on your computer, so nothing leaves it.

## 3. Your first week

### Day 1: set up and look at the board

Run `jobhunt setup`, then `jobhunt run` once to fetch your first roles (see "Sources" below if it finds nothing), then `jobhunt serve`. Your data lives in `~/.jobhunt`.

If you use **Claude Code**, do one more thing: run `jobhunt open-ai` and answer **Yes** when it asks whether to trust your Legwork folder. You only do this once. Without it, hand-offs can't start by themselves. The dashboard shows an **Open Claude here** banner until it's done.

### Every morning: the scan

Set up the daily scan once:

```bash
jobhunt schedule --install          # 07:30 every day
jobhunt schedule --time 06:45 --install
jobhunt schedule --remove
```

This uses Task Scheduler on Windows, launchd on macOS and cron on Linux. The computer must be on at that time (on Windows, tick **wake to run** on the Automations page if it sleeps). Output goes to `~/.jobhunt/data/run.log`.

To change or pause it, open **More → Automations**. The scan's row has a start-time dropdown (this changes the Windows task). Other rows have a **pause** button and a cadence dropdown (12 hours up to weekly). Pausing stops that automation until you resume it.

Each run harvests, scores, and then your AI reads the full advert of every role that could reach the board, up to a daily limit.

### The Today page

Open the dashboard. **Today** is your home page.

- **New strong matches today** lists roles whose full advert was read today and scored at or above 65% likely (change this with `digest.min_likelihood`). Each shows the reason and the likelihood. Click one to open it in Discover. Roles you applied for or marked "Not for me" never appear.
- **Read all unread (N)** reads every advert that hasn't been read yet. It does the easy ones straight away, within your daily limit. Some sites (LinkedIn, Indeed and bot-checked pages) block a plain fetch. If **Claude Code** is your AI, those go to **Claude in Chrome** in batches, in your own browser, sweep after sweep until none are left. With any other AI, blocked adverts stay marked **needs browser read**, and you can open them yourself.
- **Ready to apply** is your queue (see Day 2 below).

### Day 2: choose what to apply for

Open **Discover**. This is the ranked board.

1. **Read the advert.** Click a role. You see the score, a one-line "what you have, what you lack", and **Likely**: your estimated interview chance, taken from reading the full advert against your CV. A role marked **not read yet** is scored on its title alone, so treat it with care.
2. **Not for me.** Press the ⊘ button on any role, pick a reason (wrong level, too far, pay too low and so on) and it leaves the board. Your AI sees your last 20 reasons and ranks similar roles lower next time. See [ADVERT_READING.md](ADVERT_READING.md).
3. **Save** a role to your Pipeline, or **Queue to apply** (the star) to have it prepared.

When you queue a role, Legwork prepares in the background:

- a tailored **CV** (PDF and DOCX);
- a **cover letter**, drafted then checked against your CV ([COVER_LETTERS.md](COVER_LETTERS.md));
- **drafted answers** to the usual form questions (right to work, notice, salary, "why this role"). Anything your profile doesn't say is marked **CHECK - not in your profile**. Fill those in yourself. Never leave a CHECK in a real application.

Prefer to do it manually? Use the CV and cover-letter buttons on a role, or `jobhunt cv <job_id>` and `jobhunt cover <job_id>`.

### Day 3: apply

Back on **Today**, the **Ready to apply** card shows each prepared role with links to the CV, cover letter and advert, and the drafted answers (each has a **Copy** button). Check every line. Then either:

- **Apply hand-off.** Your AI fills in the application form and **stops at the Review page**. With Claude Code it works in Chrome; with other AIs it only prepares the materials. **You press Submit**, on the employer's site. If you haven't done the one-time trust step, do that first.
- Or apply by hand using the materials.

When you have really submitted, press **Mark applied**. That only records it. If you applied some other way, `jobhunt apply-log <job_id> --method "company site"` does the same.

### Days 4 to 7: Pipeline, replies and interviews

- **Pipeline** shows your roles by stage: Saved, Applied, Interview, Offer. Move a role on when something happens.
- **Log each reply with its evidence** (an email or message). In the terminal: `jobhunt outcome <app_id> interview --source gmail --ref <message id>`. The **Stats** page uses these to show what converts, and the scoring learns from it.
- **Interview prep.** When an application reaches screening, assessment or interview, Legwork builds a prep pack: a brief of the role, your "tell me about yourself", likely questions linked to your real examples, awkward points handled honestly, and questions to ask. Practise with `jobhunt mock <app_id>` or on the practice page. See [INTERVIEW_PREP.md](INTERVIEW_PREP.md).
- **CV Studio** (More → CV Studio) lets you describe a look to your AI ("two columns, navy sidebar, serif headings") and save it as your own template. It designs the look only; your words never change. See [CV_STUDIO.md](CV_STUDIO.md) and [CV_TEMPLATES.md](CV_TEMPLATES.md).
- **Profile changes are confirmed diffs.** On **Profile**, a new CV, a lower pay floor or a different commute is shown as a list of changes first. Nothing is saved until you tick and confirm, and every save can be undone from history. See [PROFILE.md](PROFILE.md).
- **The chat panel.** The **Ask AI** button (or `Ctrl+/`) opens a side panel on every page that talks to the AI you already have. It can read your board and suggest changes, such as "lower my pay floor". It shows a card, and nothing changes until you press **Apply**. See [AI_ASSISTANTS.md](AI_ASSISTANTS.md#chat-panel).

![A suggested settings change waiting for Apply](screenshots/chat_proposal.png)

## 4. The pages at a glance

| Page | What it is for | Main buttons |
|---|---|---|
| **Today** | Your morning view | Read all unread, strong-match rows, Ready to apply: Copy, Mark applied, Apply hand-off, Prepare now, Retry, Remove |
| **Discover** | The ranked board | Save, Queue to apply, CV, cover letter, Prepare application, Open advert, Not for me, Read new adverts now |
| **Pipeline** | Your applications by stage | Move stage, Prep link on active applications |
| **More → Profile** | Your CV facts, answers, settings | Upload a new CV, edit, Apply selected, restore history |
| **More → CV Studio** | Design your CV with your AI | Describe, refine, Save design |
| **More → Interview prep** | Packs, practice, day-of page | Start prep, Practice, print or download |
| **More → Story bank** | Your STAR examples | Review, edit, approve |
| **More → Stats** | What gets replies | None (read-only) |
| **More → Automations** | Every sweep: last run, health, cadence | Run now, pause or resume, cadence, start time |
| **Ask AI** (any page) | Chat that suggests, you decide | Apply or dismiss a card, Switch AI, Report a problem |

## 5. Settings that matter

Everything lives in `~/.jobhunt/profile/preferences.json`. Edit it in a text editor, then run `jobhunt score` and `jobhunt doctor`. The full reference is [CONFIG.md](CONFIG.md). These are the ones that change daily behaviour. Each default below was checked in the code.

| Key | Default | What it does |
|---|---|---|
| `review.daily_cap` | `40` | AI advert reads per day. The rest wait until tomorrow and are counted on Automations. Rules reads are free |
| `review.browser_batch` | `25` | How many blocked adverts one Claude-in-Chrome sweep reads |
| `review.browser_sweeps_per_day` | `3` | Most browser sweeps handed over per day by the normal schedule. A new one starts only after the last finishes. **Read all unread** ignores this limit |
| `review.failed_retry_days` | `2` | A failed fetch or read is tried again after this many days |
| `digest.min_likelihood` | `65` | Lowest likelihood (%) for the "New strong matches today" card |
| `apply_queue.auto_prepare` | `true` | Prepare a queued role straight away. If `false`, it waits until you press **Prepare now** |
| `harvest.jobspy_enabled` | off for new homes | Opt in to Indeed and LinkedIn scraping (see below) |

The same section holds `review.auto`, `review.provider` (use `ollama` for free bulk reading) and `ai.worker` (which AI takes hand-offs: `claude`, `codex`, `gemini`, `antigravity` or `none`).

Example:

```json
"review": { "daily_cap": 25, "browser_batch": 15 },
"digest": { "min_likelihood": 70 },
"apply_queue": { "auto_prepare": false }
```

### Sources

By default `jobhunt run` skips JobSpy. To see roles you need a source:

- **Community job boards** such as NHS Jobs: `jobhunt sources add-portal <url>`, then `jobhunt sources enable <board> --accept-terms`. See [JOB_BOARDS.md](JOB_BOARDS.md). These need [Bun](https://bun.sh).
- **Adzuna and Reed** (optional API keys). Reed's key is free. Adzuna: register for an API key at https://developer.adzuna.com/ - there is a limited free/trial tier; ongoing or heavier use may need a paid plan (check their current terms). See [CONFIG.md](CONFIG.md#sources).
- **JobSpy** (Indeed and LinkedIn). Those sites' terms prohibit scraping, and accounts or IP addresses can be blocked. If you accept that risk: `jobhunt sources jobspy on` (it prints the warning and asks for `yes`). `jobhunt sources jobspy status` shows where you are, and `jobhunt sources jobspy off` turns it off. Keep to a few searches a day.
- **Job-alert emails over IMAP** (no AI, any provider). See below.
- **Your own browser**, driven by your AI from the Automations page.

### Job-alert emails over IMAP

Your job-board alert emails already land in your mailbox. JobHunt can read them directly — no AI, no API key, any email provider — from **one folder you nominate, read-only**.

1. Make a folder/label for your alerts (e.g. Gmail label `Legwork/Alerts`) and point your job-board alert emails at it.
2. **Gmail:** turn on 2-step verification (`myaccount.google.com/security`), then create an **app password** (`myaccount.google.com/apppasswords`). Your normal password will not work. **Outlook/Microsoft 365:** create an app password too, or use an app-specific password for your provider.
3. Put the app password in the environment — never in `preferences.json`:
   - Windows (PowerShell): `setx JOBHUNT_IMAP_PASSWORD "xxxx xxxx xxxx xxxx"`, then open a **new** terminal.
   - macOS/Linux: `export JOBHUNT_IMAP_PASSWORD="xxxx xxxx xxxx xxxx"` (add it to `~/.zshrc` or `~/.bashrc` to keep it).
4. In `~/.jobhunt/profile/preferences.json` set:
   ```json
   "alerts": { "enabled": true, "imap_host": "imap.gmail.com",
               "imap_user": "you@example.com", "folder": "Legwork/Alerts", "since_days": 3 }
   ```
5. Try it: `jobhunt alerts imap --dry-run` shows what it found and imports nothing; `jobhunt alerts imap` imports and scores. `jobhunt doctor` shows `IMAP alerts  on (folder …)`, `off`, `enabled but no password`, or `login failed`.

It opens only that one folder, read-only, fetches with `BODY.PEEK` so nothing is marked read, and never deletes, flags, moves or sends anything. `jobhunt run` runs it after the harvest once it is on.

### Email alerts

Job boards will email you new matching roles for free, and each alert is a role you didn't have to go looking for. The **[Email alerts](/alerts-setup)** page (also `jobhunt alerts setup`) gives you pre-filled searches for Civil Service Jobs, Totaljobs, CV-Library, CharityJob, jobs.ac.uk, Indeed, LinkedIn and Reed: sign in, open each link, and press the site's **Create alert** button. It is free and within each site's terms.

The same page (**Download Gmail filters**, or `jobhunt alerts filters --out gmail-filters.xml`) gives you a Gmail filters file. Import it under **Settings → Filters and Blocked Addresses → Import filters** and alert mail is filed under `Legwork/Alerts`. The filters only match alert-only senders and, if you set `alerts.plus_address`, your own `+jobalerts` address - never a whole site domain, so application replies are never hidden. The Automations **Job-alert emails** sweep then reads them and adds the roles to your board.

## 6. Troubleshooting and FAQ

**`jobhunt: command not found`.** Activate your virtual environment again (the `Activate.ps1` or `source` line in GETTING_STARTED).

**It says my AI isn't detected.** Run `jobhunt ai`. It lists what it found and whether Legwork is connected. The tool must be installed and on your PATH (type its name in a fresh terminal). Then run `jobhunt setup --connect all --dry-run` to preview connecting. Claude Desktop and Cursor can be connected but can't run the chat panel. With no AI, the panel offers help mode only.

**Adverts are stuck as "not read yet".**
1. Run `jobhunt read --status`. It shows unread, needs-browser, read-today and failed counts.
2. Over your `review.daily_cap`? They'll be read tomorrow, or raise the cap.
3. Marked **needs browser read**? Press **Read all unread** on Today. That only works with Claude Code as your AI, with Chrome and the Claude in Chrome extension available. Otherwise open the advert yourself.
4. A failed read is retried after `review.failed_retry_days`.

**The Apply hand-off doesn't start.** Check these in order:
1. Did you do the one-time `jobhunt open-ai` trust step?
2. Is another task running? One hand-off runs at a time, and the next starts when it ends.
3. A failed hand-off waits 10 minutes before retrying. Look at the run log on Automations.
4. `jobhunt dispatch status` shows what's queued, and `jobhunt dispatch kick --dry-run` shows the exact command.
5. Is `ai.worker` set to `none`? Then tasks stay queued for you.
6. Did you start the dashboard with `--no-dispatch`? That version is read-only.

**Nothing came up on a harvest.** Check `harvest.searches` (`jobhunt doctor` warns if it's empty) and that you've turned on at least one source (section 5).

**The dashboard port is busy.** `jobhunt serve --port 8766`.

**Is something broken?** Run `jobhunt doctor` first. To report a bug:
- In the Ask AI panel, choose **⋯ → Report a problem**, or press **Report this** on a red error row.
- Or in the terminal: `jobhunt bug-report "the Stats page is blank"`.

Legwork writes the report, removes your name, contact details, employers, town, file paths and keys, and shows you every word. **You** open the prefilled GitHub issue and press Submit. Legwork never posts anything and has no GitHub token. Details: [BUG_REPORTS.md](BUG_REPORTS.md).

## 7. Privacy

Everything is stored on your computer in `~/.jobhunt` (or the folder in `JOBHUNT_HOME`): your profile, CV facts, database, chat history and error log. There is no Legwork server and no account. Legwork sends no data to the developer.

What leaves your computer is only what you send to **your own AI provider**:

- Adverts and a summary of your CV facts, when your AI reads or drafts something.
- Your chat messages and the data it looks up.
- Your CV, once, if you let `jobhunt setup` read it.

With **Ollama** none of that leaves your computer. With Claude Code, Codex, Gemini CLI or Antigravity it goes to that company's service, as if you pasted it in. Other traffic is polite page fetches of job adverts and, if you enable them, job-board harvests. Bug reports are redacted and stay local until you file them yourself.

Adverts are treated as untrusted text. If one contains instructions aimed at an AI, they are ignored.

---

Next: [GETTING_STARTED.md](GETTING_STARTED.md) · [ADVERT_READING.md](ADVERT_READING.md) · [CONFIG.md](CONFIG.md) · [AI_ASSISTANTS.md](AI_ASSISTANTS.md) · [PROFILE.md](PROFILE.md) · [INTERVIEW_PREP.md](INTERVIEW_PREP.md)
