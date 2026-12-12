# Product plan: JobHunt Engine

*An AI-agnostic job-search engine that runs on your own machine. Your AI assistant does the legwork; you stay in control of every application.*

Status: working personal tool (Dec 2026), used daily in a real UK job search. This plan describes how it becomes a product.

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

From running it on a real job search.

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
