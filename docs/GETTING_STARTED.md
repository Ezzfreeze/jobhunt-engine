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

## 2. Install JobHunt

A virtual environment keeps JobHunt's packages separate from everything else on your computer.

**Windows (PowerShell)**
```powershell
python -m venv $HOME\jobhunt-env
& $HOME\jobhunt-env\Scripts\Activate.ps1
pip install "jobhunt-engine[mcp,import] @ git+https://github.com/Ezzfreeze/jobhunt-engine"
```
If PowerShell refuses to run the activate script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and try again.

**macOS / Linux**
```bash
python3 -m venv ~/jobhunt-env
source ~/jobhunt-env/bin/activate
pip install "jobhunt-engine[mcp,import] @ git+https://github.com/Ezzfreeze/jobhunt-engine"
```

You need git installed for the `git+https` link. If you don't have it, download the repo as a ZIP from GitHub, unzip it, and run `pip install ".[mcp,import]"` inside the folder.

Check everything is in place:

```bash
jobhunt doctor
```

Each time you open a new terminal, activate the environment again (the `Activate.ps1` / `source` line) before using `jobhunt`.

## 3. Look around with the demo

```bash
jobhunt demo
```

This builds a fictional candidate ("Alex Morgan", Bristol) with invented jobs, applications and outcomes in its own folder (`~/.jobhunt-demo`), then opens the dashboard in your browser. It never touches your own data. Press `Ctrl+C` in the terminal to stop it.

## 4. Set up your own search

```bash
jobhunt init
```

The wizard asks for:
- your name and contact details (optional; used on your CV);
- your home town, the towns you'd commute to and a search radius;
- whether you're open to remote work;
- your salary floor and target;
- your **main track** (the kind of role you most want) and a **stop-gap track** (roles you'd take to keep income coming in). Pick from presets (analyst, project, operations, engineering, IT, customer service) or type your own titles;
- employers you never want to see.

### Your CV facts

The CV builder only ever uses facts you've written down. The quickest start is to import your existing CV:

```bash
jobhunt init --from-cv path/to/your_cv.pdf --force
```

This pulls out your contact details, the skills it recognises, and lines that look like jobs with dates (with their bullet points). Everything it can't be sure of is marked **TODO**. Open `~/.jobhunt/profile/cv_content.json` in a text editor and replace each TODO with your own wording. It never invents experience. The full text it read is saved next to it as `cv_import.txt`.

`jobhunt where` shows where every file lives.

## 5. Daily use

```bash
jobhunt run        # harvest new roles (Indeed + LinkedIn via JobSpy), score, report
jobhunt serve      # open the dashboard
```

On the dashboard:
- **Jobs:** open roles ranked by score. Hover a score for its breakdown. Under each role is one line on what you have and what you lack.
- **Stats:** which roles, pay bands and work styles actually get replies.
- **Automations:** when each sweep last ran and whether it's healthy.

The habits that make the scores honest:
1. **Read the advert** before applying, and record your read: `jobhunt review <job_id> 60 "strong match on reporting; no SAP" --haves "excel;power bi" --gaps "sap"`. A read beats keyword matching.
2. **Log what you submit:** `jobhunt apply-log <job_id> --method "company site"`.
3. **Log every reply with its evidence:** `jobhunt outcome <app_id> rejected --source gmail --ref <message id>`.

## 6. Run it every morning

```bash
jobhunt schedule              # shows what it would set up
jobhunt schedule --install    # Windows Task Scheduler / macOS launchd / Linux cron, 07:30 daily
jobhunt schedule --time 06:45 --install
jobhunt schedule --remove
```

The computer has to be on (or asleep with "wake to run" ticked on Windows) at that time. Output is appended to `~/.jobhunt/data/run.log`.

## 7. Let your AI assistant help

See [AI_ASSISTANTS.md](AI_ASSISTANTS.md).

## Troubleshooting

| Problem | Fix |
|---|---|
| `jobhunt: command not found` | Activate the virtual environment (step 2) |
| Harvest finds nothing | Check `harvest.searches` in your preferences (`jobhunt doctor` warns if empty). Boards sometimes rate-limit, so try again later, or use `--sites indeed` |
| LinkedIn errors with 429 | Normal rate limiting. Indeed results still come through; space your runs out |
| Dashboard port busy | `jobhunt serve --port 8766` |
| A CV still shows "Alex Morgan" | You haven't created `cv_content.json` yet (see step 4) |
