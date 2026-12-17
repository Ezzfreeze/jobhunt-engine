# Configuration reference

All your settings live in **`~/.legwork/profile/preferences.json`**. `legwork init` writes it, and you can edit it in any text editor. Run `legwork where` to see the exact path, and set the `LEGWORK_HOME` environment variable to keep everything in a different folder.

After editing, run `legwork score` to re-score the board with the new settings, and `legwork doctor` to check the file is valid. Until you create a file, Legwork uses the fictional example shipped with the package (`src/legwork/resources/preferences.example.json`).

## `candidate`

Used on your CV filenames and shown in the dashboard. Nothing here is sent anywhere.

| Field | Meaning |
|---|---|
| `name` | Your name (CV files are named `Your_Name_CV_...`) |
| `apply_email`, `phone`, `linkedin` | Contact details for applications |
| `monitored_email` | The inbox your AI assistant watches for replies; shown on the Automations page |
| `base_location` | Home town (informational) |
| `available_from`, `last_salary`, `has_vehicle`, `driving_licence` | Optional notes for you and your assistant |

## `mission`

Free text: `statement` (what you're aiming for), plus optional `runway_weeks_from` and `runway_weeks`. Informational only.

## `salary`

| Field | Meaning |
|---|---|
| `floor` | Lowest acceptable salary (GBP/year). Pay is judged on the **bottom** of an advertised range, so £20k–£40k does not pass a £35k floor |
| `target` | What you're aiming for |
| `strong` | Pay that would make a role stand out |

Hourly and day rates are converted to annual figures (37.5 h × 52 weeks; about 225 working days).

## `location`

| Field | Meaning |
|---|---|
| `commutable` | Lowercase place names counted as "within commute". A job matches if its location contains any of them |
| `search_town` | Centre point for local searches |
| `search_county` | Optional; appended to the search location (e.g. `"England"`) |
| `search_radius_miles` | Radius for local searches |
| `remote_ok`, `hybrid_ok` | Whether you'll consider these work styles |
| `relocate` | Informational. Legwork assumes you won't relocate: **on-site roles outside `commutable` are dropped**, and hybrid roles there are capped below the board bar |
| `commute_check` | Default `true`. Reads the office days an advert names ("2 days a week in Birmingham") and skips roles whose office days are out of reach **before any AI read is spent**; on the board they are capped at 25 with the flag `office days too far`. Set `false` to switch the whole check off. See [Commute check](#commute-check) |
| `country_indeed` | Indeed country for JobSpy (default `"UK"`) |
| `remote_search_location` | Location used for remote searches (default `"United Kingdom"`) |
| `commute_minutes_max` | Informational |

### Commute check

Hybrid adverts often name their office days in the text: "2 days a week in Birmingham", "hybrid (3 days office)", "office-based in Leeds". Those roles pass a title/keyword pre-filter, so they used to be fetched and sent to your AI even though you could never attend them. The commute check reads those office days and classifies each open role:

| Verdict | Meaning |
|---|---|
| `remote` | The advert is remote-only (or the location says remote): no office days to attend |
| `local` | The office place (or the location) matches `commutable` / `search_town` |
| `reachable` | Office days in a named place that is **not** on your list - maybe reachable by train, so it is not skipped |
| `occasional` | Remote/hybrid with rare travel (about one day a month at most), or "occasional travel" wording |
| `too_far` | At least one office day a week somewhere you cannot reach |
| `unknown` | The advert does not say clearly enough - the check never guesses |

- **Before the AI read:** `too_far` roles are dropped from the candidate list, so no fetch and no AI read is spent on them. The run note says `N skipped: office days too far`.
- **On the board:** they stay visible but the pre-score is capped at 25 and the flag `office days too far (2 days/week in Birmingham)` is added. Nothing is ever excluded - a deliberate search still finds them.
- **Where to look:** the **Commute** page (`/commute`, under **More**) shows the counts, the too-far and occasional roles with the reason the check parsed, and how to switch it off. `legwork commute [--job ID]` prints the same verdicts in the terminal.
- `remote_ok: false` makes remote-only roles `too_far`; `hybrid_ok: false` does the same for hybrid; `relocate: true` ignores distance entirely.
- Switch it all off with `"location": {"commute_check": false}`.

## `tracks`

There are two tracks: `dream` (your main target) and `stopgap` (roles you'd take to keep income coming in). The wizard labels them "Main" and "Stop-gap".

| Field | Meaning |
|---|---|
| `label` | Display name |
| `weight_bonus` | Points added to every role on this track (main track default 6) |
| `titles` | Job-title keywords that put a role on this track |
| `skills` | Skills that count towards fit for this track |
| `sectors_bonus` | Sectors that add a little fit |
| `workstyle_pref` | Preferred work styles (`remote`, `hybrid`, `onsite`) |

## `likelihood`

How likely you are to land a role. This is 60% of the score.

| Field | Meaning |
|---|---|
| `base` | Starting likelihood per track (e.g. `{"dream": 50, "stopgap": 56}`). Lower it if the Stats page shows your predictions running optimistic |
| `have_skills` | Skills you can evidence. Each advert's requirements are checked against these (whole-word matching) |
| `sectors_with_years` | Sectors where you have real years of experience |
| `dream_years_ok` | Adverts asking for more years than this on the main track count against you |

A `legwork review` (or an assistant's `record_review`) of the full advert **overrides** the keyword likelihood for that job.

## `scoring`

| Field | Meaning |
|---|---|
| `location_points` | Points for `remote`, `hybrid_local`, `hybrid_far`, `onsite_commutable`, `onsite_far` (out of 25) |
| `money_points` | Points for `below_floor`, `floor_to_target`, `target_to_strong`, `above_strong`, `unknown` (out of 25) |
| `hard_exclude` | Phrases that remove a job outright (e.g. `"commission only"`) |
| `flag_not_exclude` | Phrases that add a warning flag but keep the job |
| `employer_exclude` | Employers never to show (matched case-insensitively within the company name) |
| `title_exclude` | Job-title words or phrases to hide using whole-word/phrase matches; editable on Profile → Titles & filters |
| `suspicious_posters` | Poster names/domains to flag as suspicious (default includes `cv-bridge`) |
| `overqualified_titles_penalty` | Title words for roles above your level |
| `weights` | Kept for reference. The live weighting is likelihood 60, pay 15, location 15, speed 5 |

The score is capped by likelihood: under 20% means at most 30 (off the board), and under 40% means at most 44 (just below the default bar).

## `report`

| Field | Meaning |
|---|---|
| `min_score_to_list` | The board bar (default 45). Roles below it are hidden |
| `top_n` | How many top picks `legwork run` prints |

## `harvest`

`searches` is a list of `[track, search term, mode]` entries, where mode is `"remote"` (country-wide, remote only) or `"local"` (around `search_town` within `search_radius_miles`). For example:

```json
"searches": [["dream", "process analyst", "remote"], ["stopgap", "team leader", "local"]]
```

Keep it to about 10–20 searches. Each one is a request to every site, and the boards rate-limit.

`portal_limit` (default `10`) is how many results each [community-portals job board](JOB_BOARDS.md) returns per search. The same `searches` drive those boards: a `"local"` search passes `location.search_town` (if the board supports `--location`), and a `"remote"` search passes `location.remote_search_location`.

Installed job boards themselves live in `~/.legwork/portals/` with their own registry, `portals.json`. Manage them with `legwork sources`, not by editing this file.

## `sources`

Optional job-board APIs (Adzuna and Reed; DWP Find a Job is not implemented yet). They're disabled by default; JobSpy needs no keys. Reed's API key is free. Adzuna: register for an API key at https://developer.adzuna.com/ - there is a limited free/trial tier; ongoing or heavier use may need a paid plan (check their current terms). If you enable one, its key stays in this file on your machine, so never commit or share your `preferences.json`.

**Keys from environment variables.** Instead of putting a key in the file you can set `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` and `REED_API_KEY`. A value in `preferences.json` wins; if it is empty the environment variable is used. A source still needs `sources.<name>.enabled: true` to run. `legwork doctor` shows each API as `on (key from env)`, `on (key in preferences)`, `enabled but no key` or `off`, and never prints a key. Keys are also scrubbed from logs, run notes and bug reports.

**Call budget.** `sources.<name>.monthly_call_limit` and `daily_call_limit` cap the HTTP requests an API source makes (counted per calendar day in the local database). Adzuna defaults to 4500 a month and 145 a day (its plan allows 5000 a month and 500 a day; higher values are clamped to those); Reed to no monthly limit and 100 a day; other sources have no limit. Roles from every source, API or not, go through the same `employer_exclude` / `hard_exclude` lists when scored. Adzuna issues one exact `what_phrase` request per configured unique title and passes `scoring.title_exclude` as `what_exclude`; the daily call budget and top-priority paging remain in force. When a limit is reached the source stops for the run with a note, not an error. With a daily limit of 100 or more (the Adzuna default) the two top-priority title searches may page to pages 2-3. `legwork doctor` and the Automations page show usage, e.g. `Adzuna: 37 / 4500 calls this month`.

---

## `alerts`: job-alert emails over IMAP

Job boards (Totaljobs, CV-Library, jobs.ac.uk, Indeed, LinkedIn, Reed…) email you alerts you can read straight from your mailbox — **no AI and no API key**, and it works with any provider that speaks IMAP. Legwork logs in, reads **one folder, read-only**, and treats the job links it finds there as a source.

```json
"alerts": {
  "enabled": false,
  "imap_host": "imap.gmail.com",
  "imap_user": "you@example.com",
  "folder": "Legwork/Alerts",
  "since_days": 3
}
```

| Field | Meaning |
|---|---|
| `enabled` | off until you switch it on |
| `imap_host` | e.g. `imap.gmail.com`, `imap.fastmail.com` (Outlook/M365 OAuth is not supported yet) |
| `imap_user` | the mailbox address you log in with |
| `folder` | the **one** folder/label to read. A Gmail label with a slash is fine (`Legwork/Alerts`) |
| `since_days` | only emails newer than this many days are read (default 3) |
| `poll_minutes` | while the dashboard is open it checks the folder this often and scores only roles it hasn't seen (default 15, minimum 5, `0` = only in the daily run) |

**The password never lives in this file.** Create an app password with your provider and put it in the environment variable `LEGWORK_IMAP_PASSWORD` (Windows: `setx LEGWORK_IMAP_PASSWORD "xxxx xxxx xxxx xxxx"`, then open a new terminal; macOS/Linux: `export LEGWORK_IMAP_PASSWORD="xxxx xxxx xxxx xxxx"`, add it to your shell profile to keep it). It is scrubbed from logs, run notes and bug reports the same way job-board API keys are, and `legwork doctor` never prints it.

**What it does, and does not, touch.** It logs in, opens `folder` read-only, searches `SINCE` your `since_days` date, fetches each message with `BODY.PEEK` so nothing is marked as read, and logs out. No other folder is opened and nothing is deleted, flagged, moved or sent. It parses the job links out of the HTML/text with a generic parser (title from the link text, tracking parameters stripped from the URL) and skips anything it cannot read confidently.

Read it now with `legwork alerts imap` (`--dry-run` shows what would be imported and writes nothing). `legwork run` runs it automatically after the harvest when it is on and the password is set. Each run writes `data/seed_imap_<date>.json` and logs an `imap_alerts` row on the Automations page.

---

# Your CV facts: `cv_content.json`

`~/.legwork/profile/cv_content.json` holds **every word** that can appear on your CV. The builder only chooses which facts to show and in what order for a job. It never writes new ones. Create it with `legwork init --from-cv your_cv.pdf` or by copying the example (`src/legwork/resources/cv_content.example.json`).

| Field | Meaning |
|---|---|
| `name`, `contact` | Header lines |
| `headlines.default`, `headlines.stopgap_fallback` | Headline under your name |
| `headlines.rules` | `[{ "words": [...], "headline": "..." }]`: if the job title contains a word, use that headline |
| `skill_groups` | Named skill lines (`process`, `data`, `automation`, `domain`, `ops`): `[label, text]` |
| `rules.skills_order` | Which skill groups to show first for stop-gap roles, data roles and the default |
| `rules.stopgap_words` | Title words that mark a job as stop-gap if it has no track |
| `variants.dream / stopgap / allrounder` | `summary`, optional `skills`, and `experience`: a list of `["role", title, organisation, dates]` and `["bullet", text]` entries |
| `extra_skills` (optional) | more `["kv", label, text]` rows added to Core skills on every variant |
| `extra_sections` (optional) | sections placed after Core skills, e.g. `{"title": "AI & automation", "items": [["bullet", "..."]], "stopgap_max": 1}`; `stopgap_max` limits items on the stop-gap CV |
| `certs`, `education` | One line each |

When the CV builder is called from Python with a job dict that carries `cv_headline` and `cv_highlights`, it adds a short "Relevant to this role" section. Only put your real facts in those.

## `cv` (optional)

Default look for generated CVs. Leave it out to keep the original classic PDF.

| Field | Meaning |
|---|---|
| `template` | Design name from `legwork templates`, e.g. `"modern"` |
| `palette` | Colour palette for that design, e.g. `"teal"` (defaults to the design's first) |
| `photo` | Path to a headshot (`.jpg`/`.png`/`.webp`), or `""` for none (the default; see the UK note in [CV_TEMPLATES.md](CV_TEMPLATES.md)) |
| `photo_shape` | `"round"` or `"square"` |
| `design_provider` | AI for CV Studio designs: `claude`, `codex`, `gemini`, `antigravity` or `ollama` (default: your advert-reading AI, else your hand-off AI) |

Designs you save in CV Studio are templates named `my-...`; use them like any other, with palette `"custom"` for the design's own colours. See [CV_STUDIO.md](CV_STUDIO.md).

## `ai` (optional): task-based AI routing

The AI selected during `legwork setup` is saved as `ai.default` and used for every AI task unless an individual task override is set in `ai.tasks`. Inspect or edit routing with `legwork ai` and `legwork ai set <task|default> <spec>`; dashboard changes are on Profile → AI & models and are previewed and snapshotted.

Provider specs are `claude`, `codex`, `gemini`, `antigravity`, `ollama[:model]`, `rules` / `template` (no AI), or an OpenAI-compatible object with `provider`, `model`, `base_url` and optional `api_key_env`. Task keys: `reads`, `browser_reads`, `cover_letters`, `interview_prep`, `cv_design`, `insights_wording`, `chat` and `handoffs`.

Existing `ai.worker`, `review.provider` and `cover_letter.provider` settings remain read-only legacy fallbacks and are not automatically rewritten.

## `review` (optional): automatic advert reading

After every `legwork run` (and the dashboard's Run buttons), your AI reads the full advert of each role that could reach the board, then rescores it. See [ADVERT_READING.md](ADVERT_READING.md).

| Field | Default | Meaning |
|---|---|---|
| `auto` | `true` | Read automatically at the end of every run. `false` = only when you run `legwork read` or press "Read new adverts now" |
| `provider` | (your hand-off AI) | `claude`, `codex`, `gemini`, `antigravity`, `ollama`, or `rules` (no AI). A local Ollama model is a good choice for bulk reads |
| `model` | | Model name for the provider (e.g. an Ollama model) |
| `pre_bar_offset` | `10` | Roles scoring at least the board bar minus this on title alone get read, so borderline roles get a fair look |
| `daily_cap` | `40` | AI reads per day. Roles over the cap wait until tomorrow and are counted in the run log. Rules reads are free and uncapped |
| `max_concurrency` | `1` | Parallel AI reads (1 or 2) |
| `timeout` | `120` | Seconds per AI read |
| `reread_days` | `30` | Don't re-read (or re-try) the same advert within this many days |
| `min_chars` | `600` | A harvested description at least this long counts as the full advert; shorter ones are fetched from the job page |
| `fetch_pause` | `1.5` | Seconds between page fetches to the same site |
| `essential_cap` | `35` | Likelihood ceiling when an essential requirement is missing (10 lower with two or more) |
| `browser_batch` | `25` | How many blocked adverts one Claude-in-Chrome sweep reads |
| `browser_sweeps_per_day` | `3` | Most browser sweeps handed over per day by the normal schedule. A new one starts only after the last finishes. **Read all unread** ignores this limit |
| `failed_retry_days` | `2` | A failed fetch or read is tried again after this many days (separate from `reread_days`) |
| `indeed_api_max` | `0` | **Off by default.** Indeed adverts (alert, JobSpy and browser sources, or indeed.com links) are read through JobSpy's Indeed client: Legwork borrows the request settings, including the API key, from your installed `python-jobspy` package at run time (it never stores or shows the key). The number is the most Indeed requests per run (at most `40`); several job keys share one request. Requests are at least 3 seconds apart and are never retried; HTTP 401/403/429 or a challenge stops the route for the rest of the run, and anything it cannot read falls back to the browser route. Indeed's terms restrict automated access, so turning this on is your own choice |
| `triage_max` | `300` | Maximum unread titles an AI may triage each day before full advert reads; title-only failures keep roles visible |

The environment variable `LEGWORK_AUTO_READ=0` turns automatic reading off for one shell (the test suite uses it).

## `digest` (optional): the morning card

The **New strong matches today** card on the **Today** page. See [GUIDE.md](GUIDE.md#the-today-page).

| Field | Default | Meaning |
|---|---|---|
| `min_likelihood` | `65` | Lowest likelihood (%) a role read today must reach to appear on the card |

## `apply_queue` (optional): prepare queued roles

When you star a role (**Queue to apply**), Legwork prepares its CV, cover letter and grounded draft answers. See [GUIDE.md](GUIDE.md#day-2-choose-what-to-apply-for).

| Field | Default | Meaning |
|---|---|---|
| `auto_prepare` | `true` | Prepare a queued role straight away. If `false`, it waits until you press **Prepare now** |

## `cover` (optional): cover letters

See [COVER_LETTERS.md](COVER_LETTERS.md).

| Field | Default | Meaning |
|---|---|---|
| `provider` | legacy, replaced by `ai.tasks.cover_letters` / `ai.default` | `claude`, `codex`, `gemini`, `antigravity`, `ollama`, or `template` (no AI) |
| `model` | | Model name for the provider |
| `tone` | `warm` | `warm`, `direct` or `formal` |
| `length` | `standard` | `short` (150-250 words), `standard` (250-400) or `long` (380-550) |
| `max_rounds` | `2` | Reviewer rounds: draft, review, revise, review |
| `timeout` | `180` | Seconds per AI call |
| `cliches` | `[]` | Extra phrases to ban on top of the built-in list |

## `interview_prep` (optional): interview prep packs

Packs are built when an application reaches screening, assessment or interview. See [INTERVIEW_PREP.md](INTERVIEW_PREP.md).

| Field | Default | Meaning |
|---|---|---|
| `auto` | `true` | Build a pack automatically when an outcome moves an application to screening/assessment/interview |
| `provider` | (your advert-reading AI) | `claude`, `codex`, `gemini`, `antigravity`, `ollama`, or `rules` (template, no AI) |
| `daily_cap` | `6` | Automatic packs per day. Building one yourself isn't capped |
| `max_rounds` | `2` | Draft + review/revision rounds (2 = draft, review, one revision) |
| `follow_up_days` | `7` | Days after the interview for the follow-up reminder in the applications list |
| `banned_phrases` | `[]` | Extra phrases never to use, on top of any your `profile/notes.md` bans (e.g. "never say 'made redundant'") |

`candidate.notice` (if set) is used for the notice/availability line. `LEGWORK_AUTO_PREP=0` turns automatic packs off for one shell.
