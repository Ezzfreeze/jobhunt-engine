# Getting started

This takes about ten minutes. You don't need to know how to code.

## 1. Install Python (once)

You need **Python 3.10 or newer**.

- **Windows:** install Python from [python.org/downloads](https://www.python.org/downloads/). On the first screen, tick **"Add python.exe to PATH"**. Then open **PowerShell**.
- **macOS:** install from [python.org/downloads](https://www.python.org/downloads/) (or `brew install python`). Then open **Terminal**.
- **Linux:** most distributions already have it. Check with `python3 --version`; if it's missing, `sudo apt install python3 python3-venv` (Debian/Ubuntu).

Check it worked:

```bash
python --version        # Windows
python3 --version       # macOS / Linux
```

## 2. Install Legwork

A virtual environment keeps Legwork's packages separate from everything else on your computer.

**Windows (PowerShell)**
```powershell
python -m venv $HOME\legwork-env
& $HOME\legwork-env\Scripts\Activate.ps1
pip install "legwork-app[mcp,import] @ git+https://github.com/Ezzfreeze/jobhunt-engine"  # REPO-RENAME: update after repository rename
```
If PowerShell refuses to run the activate script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and try again.

**macOS / Linux**
```bash
python3 -m venv ~/legwork-env
source ~/legwork-env/bin/activate
pip install "legwork-app[mcp,import] @ git+https://github.com/Ezzfreeze/jobhunt-engine"  # REPO-RENAME: update after repository rename
```

You need git installed for the `git+https` link. If you don't have it, download the repo as a ZIP from GitHub, unzip it, and run `pip install ".[mcp,import]"` inside the folder.

Check everything is in place:

```bash
legwork doctor
```

Each time you open a new terminal, activate the environment again (the `Activate.ps1` / `source` line) before using `legwork`.

## 3. Look around with the demo

```bash
legwork demo
```

This builds a fictional candidate ("Alex Morgan", Bristol) with invented jobs, applications and outcomes in its own folder (`~/.legwork-demo`), then opens the dashboard in your browser. It never touches your own data. Press `Ctrl+C` in the terminal to stop it.

## 4. Set up your own search (recommended: `legwork setup`)

```bash
legwork setup
```

The setup wizard walks you through seven steps:

1. **Finds your AI tools.** It looks for Claude Code, OpenAI Codex, Gemini CLI, Google Antigravity (`agy`), Claude Desktop, Cursor and Ollama, and shows which can read a CV and which can connect to Legwork. This step only looks; it changes nothing. You don't need any of them; without one, everything still works.
2. **Reads your CV.** Give it your CV (`.pdf`, `.docx` or `.txt`). If you have an AI tool, it reads the CV and pulls out your roles, dates, bullet points, skills, certificates and education. Then Legwork **checks every fact against your CV text**. Anything it can't find in your CV is dropped or marked **UNVERIFIED**, and listed for you. It never invents experience. Without AI, a simpler line-by-line import is used.
3. **The basics:** home town, commute radius, remote or not, lowest salary, and your main and stop-gap tracks (suggested from your CV).
4. **Where to look for jobs.** Two official job-board APIs, Adzuna (many UK boards in one, with salary and location) and Reed. Reed's key is free. Adzuna: register for an API key at https://developer.adzuna.com/ - there is a limited free/trial tier; ongoing or heavier use may need a paid plan (check their current terms). Each key takes about two minutes; paste them in or skip either. The keys stay in your local `preferences.json`. An optional quick test search checks each key. It also points to community job boards (these need Bun) and, last, offers JobSpy (Indeed and LinkedIn directly; their terms forbid scraping, so it is off unless you choose it). If nothing ends up switched on, the wizard tells you the daily scan will find nothing yet and how to fix that.
5. **Optional interview:** up to 10 questions, written by your AI to fit your CV. They cover what you can't or won't do, deal-breakers, your dream job, a realistic next role, pay, commute, shifts, certificates and timing. Skip any you like. Without AI there is a fixed set of 10. You see every resulting change to your settings before it's saved. Your answers are kept in `~/.legwork/profile/interview.json`.
6. **Connects your AI tools** to Legwork (MCP) if you want. For each one it shows exactly what will change and asks first. It backs up any file it edits and keeps your other settings.
7. **Summary and next steps.**

> **Privacy: who sees your CV?** Only the AI tool you pick in step 1, and only if you say yes. Claude Code, Codex, Gemini and Antigravity send it to their online service, the same as if you pasted it into them. **Ollama runs on your own computer, so your CV never leaves it.** Choose `none` to use no AI at all.

Useful options:

```bash
legwork setup --cv my_cv.pdf               # skip the CV question
legwork setup --provider ollama            # read the CV locally (or claude | codex | gemini | antigravity | none)
legwork setup --dry-run                    # show everything it would do, write nothing
legwork setup --connect claude,gemini      # connect only these tools
legwork ai                                 # list AI tools found and whether Legwork is connected
```

Afterwards, open `~/.legwork/profile/cv_content.json` and replace every **TODO**, and confirm anything marked **UNVERIFIED**. The CV builder only ever uses what's written there.

### The plain alternative: `legwork init`

`legwork init` asks the same basics with no AI, and every answer has a flag (for scripts). `legwork init --from-cv my_cv.pdf --force` does the simple line-by-line CV import.

`legwork where` shows where every file lives.

## 5. Daily use

```bash
legwork run        # harvest from the sources you've switched on, score, report
legwork serve      # open the dashboard
```

**A new home harvests nothing until you switch a source on.** Indeed and LinkedIn come from JobSpy, which is **off** by default because those sites' terms forbid scraping. To see roles, switch on at least one source:

- **JobSpy** (Indeed and LinkedIn): `legwork sources jobspy on` prints the terms warning, then you type `yes` to accept it (or pass `--yes`). Keep to a few searches a day. `legwork sources jobspy status` shows where you are, and `legwork sources jobspy off` turns it back off.
- **Community job boards** such as NHS Jobs: `legwork sources list` shows what is installed and whether it is enabled. Add a board with `legwork sources add-portal <url>`, then switch it on with `legwork sources enable <board> --accept-terms`. These need [Bun](https://bun.sh). See [JOB_BOARDS.md](JOB_BOARDS.md).

**Harvest finds nothing?** Check that `harvest.searches` is not empty (`legwork doctor` warns if it is), and that at least one source is switched on (`legwork sources list`). Boards rate-limit, so try again later.

On the dashboard:
- **Today:** your morning view and your apply queue.
- **Discover:** open roles ranked by score. Hover a score for its breakdown. Under each role is one line on what you have and what you lack.
- **Pipeline:** your roles by stage.
- The other pages - **Stats**, **Automations**, **Profile** and so on - are under **More**. **Stats** shows which roles, pay bands and work styles actually get replies. **Automations** shows when each sweep last ran and whether it's healthy. **Profile** keeps things current later - upload a newer CV (you pick which changes to keep), edit your interview answers, tweak pay/commute/titles, and undo any save. See [PROFILE.md](PROFILE.md). Terminal: `legwork profile`, `legwork setup --update --cv new_cv.pdf`.

The habits that make the scores honest:
1. **Read the advert** before applying, and record your read: `legwork review <job_id> 60 "strong match on reporting; no SAP" --haves "excel;power bi" --gaps "sap"`. A read beats keyword matching.
2. **Log what you submit:** `legwork apply-log <job_id> --method "company site"`.
3. **Log every reply with its evidence:** `legwork outcome <app_id> rejected --source gmail --ref <message id>`.

## 6. Run it every morning

```bash
legwork schedule              # shows what it would set up
legwork schedule --install    # Windows Task Scheduler / macOS launchd / Linux cron, 07:30 daily
legwork schedule --time 06:45 --install
legwork schedule --remove
```

The computer has to be on (or asleep with "wake to run" ticked on Windows) at that time. Output is appended to `~/.legwork/data/run.log`.

You can also change the start time on the dashboard: **More → Automations**, then the drop-down on the daily scan's row. That control **only works on Windows** (it changes the scheduled task) and offers **05:30 to 10:30**. On macOS and Linux, change it from the terminal instead - run `legwork schedule --help` to see the options, then reinstall with a new time, for example `legwork schedule --time 06:45 --install`.

## 7. Let your AI assistant help

Pressing **Apply** on the dashboard hands the job straight to your AI (Claude Code prepares it in Chrome and stops
before Submit). With Claude Code there's a one-time step: run `legwork open-ai` and answer **Yes** when Claude asks
whether to trust your Legwork folder. Details: [AI_ASSISTANTS.md](AI_ASSISTANTS.md#hand-off-buttons-start-your-ai).

See [AI_ASSISTANTS.md](AI_ASSISTANTS.md).

## Troubleshooting

| Problem | Fix |
|---|---|
| `legwork: command not found` | Activate the virtual environment (step 2) |
| Harvest finds nothing | Check `harvest.searches` is not empty (`legwork doctor` warns if empty), and that at least one source is switched on: `legwork sources list`. Boards rate-limit, so try again later. See step 5 |
| LinkedIn errors with 429 | Normal rate limiting when JobSpy is on. Indeed results still come through; space your runs out |
| Dashboard port busy | `legwork serve --port 8766` |
| A CV still shows "Alex Morgan" | You haven't created `cv_content.json` yet (see step 4) |
