# Email alerts

Job boards will email you new matching roles for free, and each alert is a role you didn't have to go
looking for. Legwork can set the alerts up for you and then read them back as a source.

There are two ways to get roles out of alert email:

- **Set up the alerts** so the sites send them (the `/alerts-setup` page, or `legwork alerts setup`).
- **Read them** from your mailbox, either with a Gmail filters file or straight over IMAP.

Neither needs an AI. Neither needs an API key.

## Set up the alerts

Open **http://127.0.0.1:8765/alerts-setup**, or run `legwork alerts setup`. You get pre-filled searches for
these boards: Civil Service Jobs, Totaljobs, CV-Library, CharityJob, jobs.ac.uk, Indeed, LinkedIn and Reed.

1. Sign in to each site.
2. Open its link, which carries your search words, town and radius.
3. Press the site's own **Create alert** button.

That is free and within each site's terms - you are using the feature the site already offers. Legwork
builds up to three searches from your main-track titles, with your search town and radius (25 miles by
default). Totaljobs caps you at three alerts and jobs.ac.uk at five; the page tells you where a cap applies.

## File the mail with Gmail filters

The same page has **Download Gmail filters**, or run:

```bash
legwork alerts filters --out gmail-filters.xml
```

Import it in Gmail under **Settings → Filters and Blocked Addresses → Import filters**. Alert mail is then
filed under the label **Legwork/Alerts**, with archiving and no-spam set.

The filters file is deliberately narrow. It matches:

- alert-only senders, such as `jobsbyemail@jbe.jobs.ac.uk`;
- your own `+jobalerts` address, if you set `alerts.plus_address`.

It **never** emits a broad `from:<site domain>` rule, so a real application reply can never be hidden by
mistake. Once the mail is filed, the Automations **Job-alert emails** sweep reads the folder and adds the
roles to your board.

## Read the alerts over IMAP

Your job-board alert emails already land in your mailbox. Legwork can read them directly - **no AI, no API
key, any email provider** - from one folder you nominate, read-only.

1. Make a folder or label for your alerts (for example the Gmail label `Legwork/Alerts`) and point your
   job-board alert emails at it.
2. **Gmail:** turn on 2-step verification (`myaccount.google.com/security`), then create an **app
   password** (`myaccount.google.com/apppasswords`). Your normal password will not work.
   **Outlook/Microsoft 365:** not supported yet. OAuth read-only inbox support is planned; do not use an Outlook/M365 password with the current connector.
3. Put the app password in the environment - never in `preferences.json`:
   - Windows (PowerShell): `setx LEGWORK_IMAP_PASSWORD "xxxx xxxx xxxx xxxx"`, then open a **new** terminal.
   - macOS/Linux: `export LEGWORK_IMAP_PASSWORD="xxxx xxxx xxxx xxxx"` (add it to `~/.zshrc` or
     `~/.bashrc` to keep it).
4. In `~/.legwork/profile/preferences.json`, set:

   ```json
   "alerts": { "enabled": true, "imap_host": "imap.gmail.com",
               "imap_user": "you@example.com", "folder": "Legwork/Alerts", "since_days": 3 }
   ```

5. Try it: `legwork alerts imap --dry-run` shows what it found and imports nothing. `legwork alerts imap`
   imports and scores. `legwork run` runs it after the harvest once it is on.

`legwork doctor` shows `IMAP alerts  on (folder ...)`, `off`, `enabled but no password`, or `login failed`.
It never prints the password.

### What it touches, and what it doesn't

It opens only that one folder, read-only. It fetches with `BODY.PEEK`, so nothing is marked as read. It
never deletes, flags, moves or sends anything, and it never opens another folder. The password is read only
from `LEGWORK_IMAP_PASSWORD`, and it is scrubbed from logs, run notes and bug reports.

See [Privacy](PRIVACY.md) for the full picture.

## Detect application confirmations

Legwork can also scan **INBOX** (separately from the job-alert folder) for clear application confirmation
emails and link them to a recent prepared application. It never submits anything. A unique match changes
`prepared` to `applied` and records the confirmation as an evidence-linked acknowledgement; ambiguous
same-company matches are left for you to resolve. Rejections, interview invitations and job alerts are not
counted as confirmations.

It uses the same `alerts.enabled`, `alerts.imap_host`, `alerts.imap_user` and
`LEGWORK_IMAP_PASSWORD` settings above. `legwork detect-applied --days 14 --dry-run` previews matches;
`legwork detect-applied` records unique matches during the last 14 days. `legwork run` runs the sweep
when IMAP is configured. If you do not use IMAP, your Gmail AI sweep can record a confirmation with
`legwork confirm-applied <app_id> --source gmail --ref <message-id> --date YYYY-MM-DD --note <subject>`.
Every recorded confirmation keeps the source and message ID as evidence.

The scan selects INBOX read-only and fetches only message headers and the opening 2 KiB of message text
using `BODY.PEEK`; it never changes flags, moves, deletes or sends mail. The date window only narrows the
initial inbox search; each candidate is then matched against application dates from 0 through 14 days
before the email.

## Settings

| Key | Meaning |
|---|---|
| `alerts.enabled` | Off until you switch it on |
| `alerts.imap_host` | e.g. `imap.gmail.com`, `imap.fastmail.com` (Outlook/M365 OAuth is not supported yet) |
| `alerts.imap_user` | The mailbox address you log in with |
| `alerts.folder` | The **one** folder or label to read |
| `alerts.since_days` | Only read mail newer than this many days (default 3) |
| `alerts.plus_address` | Your `+jobalerts` alias, so the Gmail filters file can file alert mail without touching replies |

The full reference is in [Configuration](CONFIG.md#alerts-job-alert-emails-over-imap).
