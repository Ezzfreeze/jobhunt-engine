# Profile: keep your details current

People's situations change: a new certificate, a new role, a lower pay floor after a quiet month, a change of mind about shifts. The **Profile** page (dashboard → Profile, or `http://127.0.0.1:8765/profile`) keeps your CV facts, your answers and your search settings up to date without starting again.

Two rules hold everywhere:
- **Nothing changes until you confirm.** Every change is shown as a list of differences first.
- **Every save can be undone.** Before any save, Legwork copies `preferences.json`, `cv_content.json` and `interview.json` into `profile/history/<timestamp>/`. The last 30 are kept, and you can restore any of them, which is itself previewed and undoable.

![Profile page](screenshots/profile.png)

## Your CV

The card shows the facts every tailored CV is built from: name and contact, roles with their bullet points, skills, certificates and education, plus how many **TODO** or **UNVERIFIED** items still need checking.

- **Upload a new CV** (`.pdf`, `.docx` or `.txt`, up to 5 MB). Your chosen AI reads it, or the rule-based importer if there's no AI. It then goes through the same fact-check as `legwork setup`: anything that can't be traced back to the file is dropped or flagged.
- You then see **what changed** compared with your current facts:
  - new roles, changed dates, new bullet points, skills, certificates and contact details are **ticked**;
  - anything in your current facts that isn't in the new file is **listed but unticked**, under a folded line, so a sparse CV never wipes out work you corrected by hand;
  - roles the reader couldn't fully fill in (for example "TODO organisation") start unticked, with a note.
- Tick what you want and press **Apply selected**. Every CV variant (main, stop-gap and all-rounder) is updated in step.
- **Edit one line:** hover over a name, contact line, role title or bullet and click the pencil. The same line is updated in the other CV variants too.

![Changes from a new CV](screenshots/profile_diff.png)

## What you want

Your interview answers (from `legwork setup`) are listed as editable answers.
- Change any answer and press **Preview changes**. Your AI (or simple rules for the standard questions) works out what that changes in your settings, for example "pay floor £30,000 → £32,000" or "+ 3 searches". Confirm to save.
- **Re-take the questions** writes a fresh set: tailored to your CV if you have an AI connected, otherwise the standard 10.
- Without an AI, only answers to the standard questions can be mapped. Answers to custom questions are saved, but Legwork won't guess at settings from them.

## Quick settings

The things people tweak most: pay floor and target, home town, search radius, remote and hybrid, main and stop-gap job titles, employers and sectors to avoid, and your CV look (template, colour scheme and an optional photo, once CV templates are installed).

Values are checked: numbers must be in range, and the target can't be below the floor (if you only raise the floor, the target rises with it). Press **Preview changes**, then **Save settings**.

![Settings preview and history](screenshots/profile_settings_history.png)

## Suggestions

The page offers suggestions, never automatic changes:
- **Old CV facts:** your CV facts are older than 90 days.
- **Unchecked items:** TODO or UNVERIFIED items are left.
- **Patterns in your results** (only once there are at least 5 applications in a group):
  - remote roles have 0 progressions while hybrid or on-site ones have some, so widen your local searches;
  - nothing at £40k+ has progressed and your target is above £40k, so aim nearer £40k for now;
  - a role type has 0 progressions and 3 or more declines, so re-read those adverts first.

Suggestions with a change attached open the same preview and confirm step.

## In the terminal

```bash
legwork profile                         # show CV facts, settings, suggestions
legwork profile set floor 32000         # change one setting (shows the change, asks first; --yes to skip)
legwork profile set main-titles "process analyst, data analyst"
legwork profile history                 # list saved versions
legwork profile restore 20261212-171627-123456
legwork setup --update --cv new_cv.pdf  # re-read a CV and pick which changes to keep
```

Setting keys: `floor`, `target`, `town`, `radius`, `remote`, `hybrid`, `main-titles`, `stopgap-titles`, `exclude-employers`, `exclude-sectors`, `template`, `palette`, `photo`.

## Security

- The page's actions only accept requests from the dashboard itself. They must come from the same origin **and** carry a custom `X-Legwork` header, which a form on another website can't add.
- Uploads are limited to 5 MB and `.pdf`, `.docx` or `.txt`. File names are cleaned (no paths), and files are stored under `profile/uploads/` in your Legwork home.
- Template previews are shown in a sandboxed frame with a restrictive content-security policy.
