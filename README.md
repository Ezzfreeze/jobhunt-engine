# JobHunt Engine

A local-first job-search engine that harvests UK roles, judges which ones you can realistically land, prepares a factual tailored CV, and learns from your outcomes. Your AI assistant does the legwork. You make every decision and press every Submit.

I built it for my own UK job search and use it every day. This repo is a sanitised copy with demo data. See **[PRODUCT_PLAN.md](PRODUCT_PLAN.md)** for how it becomes a product.

![Jobs board](docs/screenshots/jobs.png)

## What it does

```
 Harvest ──► Judge ──► Prepare ──► (you submit) ──► Learn
   │           │          │                          │
 JobSpy      likelihood  CV: DOCX+PDF             outcomes logged
 browser     pay floor   from one factual          with evidence ──► re-weights
 alert mail  commute     content model             conversion stats   scoring
```

- **Harvest:** Indeed and LinkedIn via [JobSpy](https://github.com/speedyapply/JobSpy) (no API keys), the user's own browser session, or job-alert emails. Rows are deduped, and expired or unverifiable adverts are kept off the board.
- **Judge:** each role gets a 0–100 score that is mostly *likelihood of landing it* (60%), plus pay (15), location and work style (15) and time to hire (5). Likelihood starts as requirements-vs-profile matching. When the full advert has been read, that reading overrides it, with the reason, the skills you have and the gaps recorded. Hard rules keep long shots and non-commutable on-site roles off the board.
- **Prepare:** an ATS-friendly CV as DOCX and PDF from a single content model, with the headline and highlights tailored to the advert. It never invents experience.
- **Learn:** every reply (acknowledgement, screening, interview, rejection) is logged as an event with its source. The Stats page breaks conversion down by role type, pay band, work style, track and channel, and those numbers feed back into the scoring weights.
- **Operate:** an Automations page shows every sweep's last run, health and cadence, with run, queue and pause controls. A scheduled daily run harvests and rescores unattended.

| Stats | Automations |
|---|---|
| ![Stats](docs/screenshots/stats.png) | ![Automations](docs/screenshots/automations.png) |

## Results from real use

- One day's harvest of **168 roles came down to 4 worth applying for** after the adverts were read; keyword scoring alone had put 89 above the bar. That gap is why advert reading overrides keywords.
- Within a few weeks the outcome stats showed which role types and work styles were actually converting, and that roles rated "60%+ likely" were being over-scored. The scoring weights were rebalanced the same day.
- Reconciliation checks caught dead and duplicate adverts, applications missing from the board, and a date error in a CV template. Each one became an automated rule.

## Quick start (demo data)

```bash
pip install -r requirements.txt
python scripts/make_demo.py          # builds data/jobs.db from a fictional candidate + jobs
python scrape/app.py                 # http://127.0.0.1:8765
```

Use your own profile:

```bash
cp profile/preferences.example.json profile/preferences.json      # salary floor, commute towns, tracks
cp profile/cv_content.example.json  profile/cv_content.json        # your facts — the CV builder uses only these
python scrape/jobspy_harvest.py --hours 48                         # -> data/seed_jobspy_<date>.json
python scrape/run_daily.py --seed data/seed_jobspy_<date>.json     # score, store, report
python apply/build_analyst_cv.py --from-db <job_id>                # tailored DOCX + PDF
```

## How it's built

| Area | Files |
|---|---|
| Scoring | `scrape/score.py`: likelihood, pay, location and speed, with hard gates |
| Storage | `scrape/db.py`: SQLite with `jobs`, `applications`, `reviews`, `app_events`, `runs`, `agent_tasks` |
| Pipeline | `scrape/run_daily.py`: harvest → dedupe → score → reconcile → rescore → report |
| Advert reads | `scrape/rescore_db.py add <job_id> <likelihood> "<reason>" --haves=… --gaps=…` |
| Outcomes | `scrape/outcomes.py`: evidence-logged events, plus text stats and insights |
| Dashboard | `scrape/app.py` (stdlib HTTP), `ui.py` shell, `jobs_page.py`, `stats_page.py`, `automations_page.py` |
| CV | `apply/build_analyst_cv.py`: python-docx and reportlab from one content model |
| Design | `design/design-system.md` (tokens and components), `design/bar.md` (the quality bar each page was reviewed against) |

**Design choices**
- **Human in the loop.** The engine prepares and the person submits. Auto-apply bots break board terms, spam recruiters and get filtered out.
- **Local-first.** Your CV and outcomes stay on your machine. Harvesting runs from your session at a gentle pace.
- **Evidence over intuition.** Every outcome links back to the email or message that proves it, so the stats can be checked.
- **AI-agnostic.** The engine is plain Python and SQLite. An assistant (Claude, via Claude Code or MCP) drives it through small, scriptable commands. See the roadmap in [PRODUCT_PLAN.md](PRODUCT_PLAN.md).

## Responsible use

Respect each job board's terms. Keep harvesting low-volume and personal, never submit applications automatically, and only put true facts in your profile.

## Licence

MIT. JobSpy is MIT-licensed by its authors.
