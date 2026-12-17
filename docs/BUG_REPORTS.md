# Bug reports

When something breaks, Legwork can write the bug report for you. It gathers what a maintainer needs, hides anything personal, and shows you every word. **You** open the GitHub issue and press Submit. Legwork never posts anything, holds no GitHub token and makes no network call to build a report.

![A redacted bug report, ready to review](screenshots/chat_bug_report.png)

## Three ways to report

1. **Ask your AI:** in the Ask AI panel, say *"Something's broken – write a bug report"*. Your AI checks the error log and your setup first, then drafts a report card. Its guess at the cause is labelled as a guess.
2. **No AI needed:** **⋯ → Report a problem** in the panel, or **Report this** on any red error row (that error is included).
3. **Terminal:** `legwork bug-report "the Stats page is blank" [--error-id E-1a2b3c] [--out report.md] [--open]`.

## What a report contains

| Included | Never included |
|---|---|
| What you typed (summary, steps, expected, what happened) | Advert text, your CV or `cv_content.json`, `notes.md` |
| Legwork / Python / OS version, install type, which AI and mode | Preference **values** (only whether a setting is set and list lengths) |
| Up to 10 recent errors from the local log (deduplicated, newest first) | Email snippets, prompts, your chat transcript |
| The last 5 failed automation runs (notes shortened) | URL query strings |
| `legwork doctor` results (offline) | |
| Your AI's summary, if you keep the tick box on | |

Before you see it, the report is redacted: your name (and variants like `alex.morgan`), email addresses, phone numbers, postcodes, street addresses, NI numbers, employers and schools from your CV, company names from your jobs, your town, your computer's user name and host name, file paths, API keys and tokens, IP addresses and session ids. Chips on the card show how many of each were hidden.

Every time you edit the report, Legwork scans it again for anything personal, including spaced-out or dotted versions of your name. **Copy**, **Save** and **Open GitHub issue** stay disabled until the scan is clean. Select any text and press **Hide selected text** to hide more.

## Filing it

**Open GitHub issue** opens a prefilled issue form on [Ezzfreeze/Legwork](https://github.com/Ezzfreeze/jobhunt-engine/issues/new?template=bug_report.yml) <!-- REPO-RENAME --> in your browser. Check it, then press Submit. If the report is too long for a link, the full text is copied to your clipboard and the form's *Error log* box tells you to paste it.

A copy is always saved in your Legwork home: `data/bug_reports/<id>.md` and `.json`.

## The local error log

Errors from the dashboard, the chat panel, AI hand-offs, automations, CV builds, the MCP server, the CLI and the browser all go to one file, `data/logs/errors.jsonl` (rotated at 1 MB, 3 kept). Each line is redacted before it is written. Nothing is uploaded: errors only leave your computer inside a report you submit yourself.

Each line follows schema `legwork-err/1`:

```json
{"schema":"legwork-err/1","id":"E-7f3a2c","ts":"2026-12-12T10:04:11Z","version":"0.4.0",
 "component":"dispatch","kind":"failed_task","where":"dispatch:task#42",
 "exc_type":"failed_task","message":"worker exited with code 1",
 "frames":[{"file":"legwork/dispatch.py","line":231,"func":"_watch"}],
 "ctx":{"exit_code":1,"log":"apply_42.log"},"fingerprint":"9c1e0a4b2d","suppressed":0}
```

- `component`: `app`, `chat`, `dispatch`, `automation`, `cv`, `ai_runner`, `mcp`, `cli` or `client` (the browser).
- `fingerprint`: groups repeats of the same failure (exception type, where, top Legwork frames). The same fingerprint is written at most once a minute per process; `suppressed` counts the skipped ones.
- `frames`: the last 12 stack frames, relative to the package; anything outside it is `<external>`.

If a dashboard page fails, the error page shows its `E-` id; `legwork bug-report --error-id E-…` puts that error first.

## For maintainers

Reports arrive with the labels `bug` and `from-app` (set in `.github/ISSUE_TEMPLATE/bug_report.yml`). The *Error log* field holds the full `legwork-bug/1` JSON: `env`, `errors[]` (with fingerprints and frames), `recent_runs[]`, `doctor[]`, `prefs_shape` and the redaction counts. Group duplicates by `errors[].fingerprint`.
