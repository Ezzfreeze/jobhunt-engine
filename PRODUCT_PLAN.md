# Product plan: Legwork

*An AI-agnostic job-search engine that runs on your own machine. Your AI assistant does the legwork; you stay in control of every application.*

Status: working tool (Dec 2026), tested on real UK job adverts. This plan describes how it becomes a product.

---

## Status - 13 Dec 2026

Where the plan stands, checked against the code on this branch. A **done** area is built and working; **in
progress** is partly built; **next** has not started.

| Area | Status | Progress | What is there |
|---|---|---|---|
| Finding jobs | done | `██████████ 100%` | JobSpy (opt-in), your browser session, job-alert emails over IMAP, community-portals boards, and the Adzuna and Reed APIs. Cross-source dedupe (`dupes.py`), expired-advert reconciliation (`reconcile.py`) and API call budgets (`apibudget.py`) |
| Reading and scoring | in progress | `████████░░ 85%` | Full-advert reads (`advert_read.py`), the 60/15/15/5 score (`score.py`), the unread cap of 65%, the commute gate, the morning digest (`digest.py`), Insights (`holdback.py`) and Track record calibration (`track_record.py`). One headline likelihood and a real commute check are next |
| Preparing applications | done | `██████████ 100%` | One factual CV model, 12 templates and 58 palettes (`cv_render.py`), CV Studio (`cv_designs.py`), checked cover letters (`cover_letter.py`) and the background apply queue (`apply_queue.py`) |
| Applying (manual by design) | done | `██████████ 100%` | The Apply hand-off fills a form and stops at the Review page (`dispatch.py`). `apply-log` and **Mark applied** record what you submitted. No tool can submit, send or contact anyone |
| Tracking and interview prep | done | `██████████ 100%` | Pipeline stages, evidence-logged outcomes (`outcomes.py`), Stats, the STAR story bank (`stories.py`), prep packs, practice, mock interviews and the day-of page (`interview_prep.py`) |
| Onboarding | in progress | `████████░░ 80%` | The setup wizard (`setup.py`), the plain `init` route, the demo home, the Profile page's confirmed diffs and undo history, `doctor` and `schedule`. A one-click installer, auto-update and a pilot with other job seekers are next |
| Trust and privacy | done | `██████████ 100%` | Local-first storage, grounded facts, redacted bug reports (`redact.py`, `bugreport.py`), the local error log, dashboard request guards (`web_guard.py`), read-only IMAP, and no auto-submit or GitHub posting |
| Brand and docs | in progress | `███████░░░ 70%` | The Legwork brand guide and assets, the README and the docs set, the December 2026 design audit (P1 and cheap P2 fixes done), and now a GitBook-ready structure. Screenshots and the demo GIF still show the old name |
| Learning from outcomes | done | `██████████ 100%` | Conversion stats by role type, pay, work style and channel; a reliability curve and shrunk factor offsets fitted from your own outcomes; recurring-gap themes. Small data stays close to the original read |

### Next up

- **One headline likelihood percentage.** Rows show points and a percentage side by side (design audit P2-9).
  Show one number, labelled "(from title only)" when the advert has not been read.
- **Commute check - done (13 Dec).** Office days are read from each advert (`commute.py`, Commute tab, `legwork commute`); roles you can't reach are skipped before reading and flagged. Next: travel-time estimates instead of a town/postcode list.
- **AI routing per task.** Per-task keys exist (`review.provider`, `cover.provider`, `cv.design_provider`,
  `interview_prep.provider`, `insights.provider`, `chat.provider`). Add one place to set them, backed by
  `ai_routing.py` (not on this branch yet).
- **A performance pass.** Keep harvest, advert reading and large boards responsive, and check memory and
  run time on a big database.
- **Re-captured screenshots and a new GIF** showing the Legwork name and brand.

---

## 1. The problem

A serious job search is a part-time operations job. You search five boards, read adverts that turn out to be expired or off-target, tailor a CV for each one, fill in forms, and track replies across email, LinkedIn and recruiter calls. Then you guess at what's working.

The tools on offer fall into two camps:

- **Trackers** (Teal, Huntr) organise the work but leave all of it to you.
- **Auto-appliers** (LazyApply, AIHawk-style bots) fire out hundreds of generic applications. Recruiters increasingly filter these out, they break job-board terms, and they sometimes send CVs with errors.

Neither camp answers the question that matters most: **which of my applications actually convert, and what should I do more of?**

## 2. The product

A local-first engine with three layers.

| Layer | What it does |
|---|---|
| **Harvest** | Pulls fresh roles from Indeed, LinkedIn and Reed (via JobSpy, the user's own browser session, or job-alert emails), then dedupes them and drops expired adverts. |
| **Judge** | Scores each role on *likelihood of landing it* (requirements vs evidence in the user's profile), pay against their floor, commute and work style, and time to hire. An AI reads the full advert, and that reading overrides keyword matching. |
| **Learn** | Logs every outcome (acknowledgement, screening, interview, rejection) with its evidence, such as an email ID. Shows conversion by role type, pay band, work style and channel, then feeds the results back into scoring. |

Around them sits a review dashboard: a ranked board, an applications pipeline, stats and automations. It also includes a CV generator that writes an ATS-friendly DOCX and PDF from one factual content model, tailored per role.

**The human stays in the loop by design.** The engine prepares; the person presses Submit. CVs are generated only from facts in the profile and never invented.

## 3. "Bring your own AI", not a hosted website

The core decision is to ship the engine as an **MCP server plus local app**, not a SaaS website.

| | Hosted website | Bring your own AI (chosen) |
|---|---|---|
| AI cost | Vendor pays per advert read and CV tailored | User's existing Claude or ChatGPT subscription |
| Scraping | Central servers get blocked and carry terms-of-service risk | Each user searches from their own machine and sessions |
| Personal data (CVs, outcomes) | Vendor stores it, with UK GDPR exposure | Stays on the user's machine |
| Build effort | Accounts, billing, hosting, support | Package what already exists |

**MCP tools exposed to the assistant:** `search_jobs`, `read_advert`, `score_job`, `explain_score`, `draft_cv`, `prepare_application`, `log_outcome`, `get_insights`. The assistant chains them; the dashboard is where the person reviews and decides.

## 4. Who it's for, and who pays

1. **Individual job seekers (free and open source).** Distribution and credibility. Individuals churn the day they're hired, so they're a weak paying base.
2. **Outplacement providers and career coaches (paid).** Employers making redundancies pay these firms to support leavers. A coach gives each client the engine and sees a cohort dashboard of applications, conversion and who's stuck. That's repeat business-to-business revenue with a clear buyer.
3. **Later: public employment-support programmes** that need evidence of activity and outcomes.

## 5. What makes it different

- **It learns from outcomes.** Evidence-logged results feed back into scoring. No mainstream tracker does this.
- **Honesty is a feature.** There's no auto-submit, and CVs are built from facts only, which matters as recruiters screen out AI spam.
- **UK-first:** Reed, Indeed UK and public-sector boards, plus UK salary norms such as day rates, hourly pay and FTCs.
- **It runs locally**, so it costs almost nothing to operate.

## 6. Proof so far

From running it against real UK job adverts.

- **Advert reading changed the board.** On one day, 168 harvested roles came down to 4 worth applying for once the adverts were read. Keyword scoring had rated 89 of them as above the bar.
- **Outcome stats changed the strategy.** Evidence-logged replies showed which role types and work styles converted, and that the "60%+ likely" band was over-optimistic. Scoring was re-weighted the same day, with likelihood now 60% of the score.
- **Errors caught in time.** A CV date error and dead or duplicate adverts were found through reconciliation checks, which became rules.

## 7. Roadmap

| Phase | Deliverable | Done when |
|---|---|---|
| **0. Portfolio** (now) | Sanitised public repo, demo data, screenshots, this plan | Anyone can run the demo in 5 minutes |
| **1. De-personalise** | Profile from CV upload, setup wizard, config in one file | A stranger completes setup without help |
| **2. MCP server** | The engine's functions exposed as MCP tools; tested with Claude Desktop | An assistant runs "find, judge, draft" end to end |
| **3. Package** | One-click installer (Windows first), auto-update, local DB migrations | Installs on a clean machine |
| **4. Pilot** | 3–5 job seekers, or 1 coach with a small cohort | Weekly active use for 4 weeks; feedback logged |
| **5. Coach tier** | Cohort dashboard (aggregates only, opt-in sync), billing | First paying coach |

## 8. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Job-board terms and blocking | User-driven, rate-limited harvesting from the user's own session; no central scraping; alert-email ingest as a fallback |
| AI-generated content that isn't true | CVs built only from a factual content model; the human submits; the profile is the single source of truth |
| Personal data | Local-first; the coach tier syncs aggregates only, with consent |
| Board markup changes | Pluggable sources; JobSpy (MIT) maintained upstream; health shown on the Automations page |
| Competition from funded tools | Compete on outcome learning and honesty, not volume |

## 9. Success measures

- Time from "new advert posted" to "reviewed decision": under 24 hours.
- Share of applications above the reviewed-likelihood bar: over 80%.
- Reply rate and progression rate, tracked per user over time.
- For the coach tier: clients landing work faster than the coach's baseline.
