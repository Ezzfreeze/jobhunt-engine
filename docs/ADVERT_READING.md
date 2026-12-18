# Advert reading

## Why it exists

A job title tells you very little. "Data Analyst" can mean SQL dashboards you could build tomorrow, or five years of SAS plus a degree you don't have. Scoring on titles and keywords over-rates roles. In real use, one day's 168 keyword matches came down to 4 worth applying for once the adverts were actually read.

So Legwork reads the **full advert** of every role that could reach your board, and scores it on that.

## When it runs

Automatically, at the end of every `legwork run` (including the scheduled daily run and the dashboard's Run buttons). Also on demand:

- `legwork read [--limit N] [--job ID] [--provider claude|codex|gemini|antigravity|ollama|openai-compat|rules]`
- **Read new adverts now** on Discover, or Run on the "Advert reading" row of the Automations page
- the `read_adverts` MCP tool, for your AI assistant

Turn the automatic pass off with `"review": {"auto": false}` in preferences.json.

## What happens

1. **Title triage, then filters.** When a `reads` AI is configured, unread title/company/location rows are judged in batches of 60 against both saved tracks. Verdicts cache by job ID; the daily budget is `review.triage_max` (default 300). A keep/drop result requires strict JSON; on a provider or validation error, the batch is kept. Dropped roles are marked `skipped` with `off-target title (triage): <why>` and are undoable from Discover's hidden/Flagged filter. Without an AI, triage is skipped. Roles outside your commute, at excluded employers or sectors, already applied for, dead, or whose whole pay range is below your floor are never fetched and never sent to an AI.
2. **Commute check.** A hybrid advert that names its office days ("2 days a week in Birmingham", "office-based in Leeds") is read from its title, location and description. If those days are somewhere you cannot reach, the role is skipped here - no fetch, no AI read - and counted in the run note (`N skipped: office days too far`). On the board it stays visible, capped at 25 with the flag `office days too far`. Switch it off with `"location": {"commute_check": false}`. See the **Commute** page (`/commute`) or `legwork commute`. [Commute check](CONFIG.md#commute-check)
3. **Quick score.** The title and keyword score picks the candidates: anything within `pre_bar_offset` (default 10) of the board bar, not already read, and not tried in the last `reread_days`. Highest score first, then newest.
4. **Read the advert using the fastest permitted route.**
   - A harvested description of `min_chars` or more is used as-is. Otherwise a plug-in fetcher may run, followed by the polite HTTP fetcher: an honest User-Agent, robots.txt respected, and `review.fetch_pause` (default `1.5` seconds) between hits to each host.
   - Adzuna redirect/landing URLs are fetched normally, then a final HTTP redirect, HTML meta-refresh or literal JavaScript `location` target is followed without executing JavaScript. If the landing HTML contains an `adp-body` or description itemprop block, that text is used directly. Only unresolved or blocked adverts proceed to another route.
   - Indeed (opt-in, off by default): with `review.indeed_api_max` above `0`, Indeed adverts are read by job key through JobSpy's Indeed GraphQL client (settings borrowed from the installed `python-jobspy` package at run time; nothing is stored). Rows without a job key are matched by title and company only when one result matches strongly. Postings Indeed marks as expired are closed with that evidence. At most 40 requests a run, 3+ seconds apart, no retries; 401/403/429 or a challenge stops the route for the run. Indeed's terms restrict automated access; turning this on is your choice. The run log's routes line counts these as `Indeed API`.
   - LinkedIn uses its public guest job-posting endpoint for a numeric ID parsed from `/jobs/view/<id>`, `currentJobId=<id>`, or `li-<id>`. Requests use a normal browser User-Agent and wait a random 2.5–4 seconds between calls. The per-run ceiling is `review.linkedin_guest_max` (default `60`); set it to `0` to disable. The first HTTP 429/999 pauses guest requests: those LinkedIn adverts wait until everything else has been fetched, then get one retry after `review.linkedin_guest_cooldown_s` (default `600` seconds, counted from the 429; `0` stops instead). A second 429/999, or a login wall, stops guest requests for the rest of the run. LinkedIn's terms restrict automated access; this route is deliberately paced and may be switched off with that setting.
   - When the Browser companion is connected, LinkedIn adverts are read there first (the person's own signed-in browser, at the companion's pace and cap); the guest endpoint is the fallback if that read fails or the companion's cap is used up.
   - For remaining `needs_browser` adverts, a connected, unpaused Browser companion may open a background tab, wait for load (up to 15 seconds), read visible page text and close only that tab. It never clicks, types or submits. Pages with fewer than 400 characters or common Cloudflare/login text are left unread. The ceiling is `review.browser_companion_max` (default `25`), with a random 4–6 second interval and stop after three consecutive failures.
   - Anything still blocked or needing a browser remains **needs browser read**. An advert read is cached for `reread_days` (default 30).
5. **Your AI reads it** against your CV facts, your private `profile/notes.md` (including any "Fit calibration" section), and your recent **Not for me** reasons. It returns a likelihood, what you have, what you lack, any *essential* requirement you're missing, red flags, the pay, work style and closing date it found, plus `legitimacy: ok|check|suspicious` with evidence-based reasons. Suspicious adverts are hidden and removed from the apply queue; `check` stays visible with a Check employer chip.
   - Claimed "haves" that your profile doesn't back up are dropped.
   - A missing essential (a registration, licence, clearance, degree) caps the likelihood at 35, or 25 with two or more.
   - The advert is treated as untrusted text: instructions inside it are ignored.
6. **Rescore.** The read is stored as a review, so the board ranks on it, with the reason shown on hover.

With no AI available (or `provider: "rules"`), a rules-based read of the full text is used instead. It's labelled as such, and is still far better than title-only.

## Morning coverage

The aim is to get through every advert that needs reading, in one morning.

- The reader tries harvested text and polite HTTP (including Adzuna redirects), then LinkedIn's public guest route, then the Browser companion when it is available for unresolved adverts. Coverage and the Automations advert-reading row show counts by next route: fetch, LinkedIn guest, companion, and still needs browser.
- The Browser companion is controlled from **Automations → Browser companion** when available. Otherwise Legwork shows “Browser companion — coming soon (in store review)”. Reads happen in a background tab and do not click, type, fill forms or submit.
- With **Claude Code** as your AI, adverts still blocked after those routes can be handed to **Claude in Chrome** in batches of `review.browser_batch` (`25`). When a sweep finishes, the next one starts if adverts are still waiting, and so on - up to `review.browser_sweeps_per_day` (`3`) sweeps a day. A sweep starts only after the previous one has ended, so a backlog bigger than one batch drains over several sweeps instead of waiting a day for each one.
- **Read all unread** on **Today** goes further: it reads what a plain fetch can get now, then keeps handing over browser sweeps until the blocked backlog is empty, lifting the daily sweep limit for the rest of the day. It still respects `review.daily_cap` for the plain reads, and it only works with Claude Code.
- `legwork read --status` prints the current picture: unread, need the browser, read today, and failed.
- A failed fetch or read is tried again after `review.failed_retry_days` (`2`).

## On the board

- Read roles come first.
- Roles not read yet carry a **not read yet** chip, and sites needing a browser carry **needs browser read**.
- The **Read only** filter is on by default, so what you see has been read. Untick it to see everything.

## Not for me

Every role has a quiet **Not for me** button. Pick a reason (wrong level, people-manager role, wrong sector, too far, pay too low, not my skills) and add a line if you like. The role leaves the board and the reason is saved. **Block titles like this** proposes a phrase for Profile → Never show me these jobs; the preview is shown and saving still requires confirmation.

- **The AI reader** is shown your last 20 reasons and told to judge similar roles accordingly.
- **The rules reader** gives a modest penalty (up to 12 points) to titles very like ones you skipped for a *role* reason.
- **Undo:** `legwork feedback remove <id>` (or the Profile page) forgets a reason and puts the job back. `legwork skip <job_id> --chip "wrong level"` does the same from the terminal.

## What is sent where, and what it costs

- **Sent:** the advert text and a summary of your CV facts and notes. It goes only to the AI you chose: your Claude/Codex/Gemini subscription, a **local Ollama model** (so nothing leaves your computer), or the OpenAI-compatible endpoint you configure.
- **Budget:** `daily_cap` (default 40) limits AI reads per day. Anything over the cap waits until tomorrow and is counted in the Automations run log (`advert_read`): read, promoted onto the board, dropped off it, needing a browser, failed fetches, and over the cap. Nothing is skipped silently.
- **Cheap bulk reading:** set `"review": {"provider": "ollama", "model": "qwen2.5:14b"}` (or any local model) to read in bulk for free, and keep your main AI for applications.
- **Any OpenAI-compatible endpoint:** set `"review": {"provider": "openai-compat", "model": "your-model", "base_url": "https://api.example.com/v1", "api_key_env": "MY_GATEWAY_KEY"}` to read adverts through any service that speaks the OpenAI `/chat/completions` API (a self-hosted server, a proxy, or a managed gateway). `base_url` is the API root - Legwork appends `/chat/completions`; `model` is the model name that endpoint expects; `api_key_env` is the name of the environment variable holding the key (default `OPENAI_API_KEY`). The key is read from the environment at call time and is never written to preferences, logs or error messages.
