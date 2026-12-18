# Privacy

Legwork is local-first. Your profile, your CV facts, your database, your chat history and your error log
all live on your computer. There is no Legwork server, no account and no sign-in. Legwork sends nothing to
the developer.

This page says plainly what stays, what leaves, and how the boundary is enforced.

## Where your data lives

Everything sits in `~/.legwork` (or the folder in the `LEGWORK_HOME` environment variable). That includes:

- your CV facts (`profile/cv_content.json`), your settings (`preferences.json`) and your private notes
  (`profile/notes.md`);
- your SQLite database: jobs, applications, outcomes, reviews and runs;
- your chat history (`data/chat.db`), kept for 30 days by default;
- the local error log (`data/logs/errors.jsonl`), redacted as it is written.

Run `legwork where` to see the exact paths.

## What leaves your computer

Only what you send to **your own AI provider**. There is no other outbound traffic carrying your content.

| When | What is sent |
|---|---|
| Your AI reads an advert | The advert text, plus a summary of your CV facts and notes |
| Your AI drafts a CV, letter, prep pack or answer | Your CV facts, your notes, the advert, and the relevant read |
| You use the chat panel | Your messages, and the Legwork data the AI looks up |
| `legwork setup` reads your CV | Your CV file, once, if you say yes |

It goes to the company behind the AI you chose (Anthropic, OpenAI or Google), exactly as if you had pasted
it into their tool. **With Ollama, none of it leaves your computer.** With no AI, nothing is sent at all.

Other traffic is ordinary and carries no content beyond what it asks for:

- polite page fetches of job adverts, with an honest User-Agent and robots.txt respected;
- job-board harvests, only for the sources you switch on;
- Adzuna and Reed API calls, only if you enable those keys;
- IMAP to your mail provider, only if you enable job-alert emails.

There is no analytics, no telemetry and no crash reporting. Bug reports are never sent anywhere.

## Your CV facts are grounded

Every CV, cover letter and answer is built from your profile. The AI can choose which facts to show and in
what order; it cannot add new ones. Anything it returns that can't be traced back to your CV text is
dropped or flagged `UNVERIFIED` or `CHECK`.

Profile changes are shown as a diff first. Nothing is saved until you confirm, and every save can be undone
from history.

## Adverts are untrusted

Advert text, application notes and run notes are treated as data, never as instructions. Text inside them
that tries to give your AI an order is ignored. A settings change suggested by chat becomes a card you
approve; it is never applied on its own.

## Read-only IMAP

If you switch on job-alert emails, Legwork logs into your mailbox with an app password and:

- opens **one folder you nominate**, read-only;
- fetches messages with `BODY.PEEK`, so nothing is marked as read;
- never opens another folder, and never deletes, flags, moves or sends anything.

The password is read only from the `LEGWORK_IMAP_PASSWORD` environment variable. It is never written to
`preferences.json`, never printed, and it is scrubbed from logs and bug reports. `legwork doctor` shows
only whether alerts are on - never the password.

## No auto-submit, and no posting

There is no tool that submits an application or contacts an employer. An optional approval-gated Apply hand-off
can assist with form entry. Legwork prepares the form — you review and press Submit yourself. With the browser
companion connected, any AI Legwork supports (including local Ollama) fills the form in your browser and stops
before Submit; without it, Claude Code can use Claude in Chrome, and other AIs prepare the materials.

Legwork holds no GitHub token and makes no GitHub call. The chat panel can only **propose** changes, and
you press Apply.

## Redaction in bug reports

When something breaks, Legwork can draft a bug report for you. Before you see it, the report is redacted.
Removed: your name (and variants such as `alex.morgan`), email addresses, phone numbers, postcodes, street
addresses, NI numbers, employers and schools from your CV, company names from your jobs, your town, your
computer's user and host name, file paths, API keys and tokens, IP addresses and session ids.

Advert text, your CV, `notes.md`, prompt text, email snippets and your chat transcript are never included.
Preference **values** are not included either - only whether a setting is set, and list lengths.

You are shown every word. A leak scan re-checks the report every time you edit it, and **Copy**, **Save**
and **Open GitHub issue** stay disabled until the scan is clean. You open the prefilled issue and press
Submit yourself. Legwork never posts anything.

The error log is local and redacted when written. Errors leave your computer only inside a report you chose
to file.

## Your keys

Adzuna and Reed API keys can live in `preferences.json` on your machine, or in environment variables
(`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `REED_API_KEY`). Keys are scrubbed from logs, run notes and bug
reports, and `legwork doctor` never prints one.

## The dashboard is local

The dashboard runs on `http://127.0.0.1:8765` - your computer only. Profile and settings actions accept
requests only from the dashboard itself: same origin, plus a custom header a form on another website can't
add. Template previews render in a sandboxed frame with scripts and network access blocked.

## Chat history

The chat panel's history is stored in `data/chat.db` on your computer. It is kept for 30 days by default.
**⋯ → Clear history** deletes it, and `chat.retention_days` changes the window. Your CV file and contact
details are never sent from chat.

## Browser companion extension

The Legwork Browser Companion (Chrome, Edge, Firefox, Opera) connects your browser to the Legwork app on the same computer. It only works while that app is running and paired.

- **What it handles:** when you ask Legwork to read an advert or prepare a form, it reads that tab's address, title and visible text, and the labels of form fields. Password fields are never read or filled. When it fills a form it uploads only the tailored CV (and cover letter) Legwork made for that application, from your Legwork CV folder. It keeps the local Legwork address, a pairing token and its on/paused state in the browser's own extension storage.
- **Where it goes:** only to the Legwork app at `127.0.0.1` on your computer. The extension never contacts any other server. The app may then send advert or form text to the AI provider you chose (see above).
- **What it never does:** submit an application (it fills fields, uploads your tailored CV and highlights Submit; you press it), track your browsing, collect history, show adverts, sell data, or load remote code.
- Pause it from its popup. Removing the extension deletes its stored settings.

## The boundary, in one line

Your data stays on your machine, your facts are never invented, and nothing is ever sent or submitted in
your name. You make every call.
