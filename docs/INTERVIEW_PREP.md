# Interview prep

When an application reaches **screening, assessment or interview**, JobHunt builds a prep pack for it: a checklist, a
brief of the role, your "tell me about yourself", likely questions with answers that point at your real examples, the
awkward points handled honestly, and good questions to ask them. You can practise in a mock interview, then log how it
went and get a thank-you email drafted.

![Interview prep hub](screenshots/prep_hub.png)

## Where it lives

| Where | What |
|---|---|
| `/prep` (More → Interview prep, or Today's list) | **The hub:** every screening, assessment and interview, how soon it is ("in 3 days"), a readiness meter, and **Start prep** for any without a pack |
| Jobs page → Applications | A **Prep** link on every application that's in progress (**Prep ✓** once a pack is ready) |
| `/prep/<application id>` | **The workspace:** a section rail with ticks, the pack in the middle, and side cards for readiness, the role, the CV and cover letter you actually sent, the questions you'll ask and your matching stories. Every section can be marked reviewed, edited, regenerated on its own, printed, or downloaded as PDF, DOCX or Markdown |
| `/prep/<application id>/practice` | **Practice:** one question at a time, an optional timer, a big dictation-friendly box, and a 1-5 score with feedback |
| `/prep/<application id>/day` | **Day-of page:** a printable, phone-friendly one-pager |
| `/prep/job/<job id>` | A pack for a job you haven't applied to yet |
| `/stories` (Profile → Story bank) | Your STAR stories: the real examples the answers point at |
| `jobhunt prep <app id>` | Build or rebuild from the terminal (`--section questions` rewrites one section, `--out pack.pdf` saves a copy) |
| `jobhunt prep list` | Every upcoming interview with its readiness |
| `jobhunt practice <app id>` | Practise in the terminal, with a score per answer |
| `jobhunt mock <app id>` | A mock interview in the terminal |
| `jobhunt stories list\|build\|accept\|approve\|edit\|remove` | Manage the story bank |
| MCP `get_interview_prep`, `build_story_bank` | For your AI assistant. Read-mostly: the story bank tool only writes **drafts** you approve on `/stories` |

![Prep workspace](screenshots/prep_page.png)

In the dark theme:

![Prep workspace, dark theme](screenshots/prep_page_dark.png)

## 1. The story bank

Stories use STAR: **S**ituation, **T**ask, **A**ction, **R**esult. Your AI drafts them from your CV facts, and every story
must cite the CV line it comes from. A deterministic check (not the AI) then confirms:

- the role and employer are in your CV;
- every cited line is really in your profile;
- every number in the story (18 people, £2m, 40%, 2019) appears in your profile.

Anything that fails is listed under the story and it's marked **unverified**. You can't approve a story until its flags
clear: edit it to match what really happened. Without an AI, you get one plain story per CV bullet, which is always
grounded. The story bank is saved in your profile history, so changes can be undone from the Profile page.

## 2. The prep pack

| Section | Built from |
|---|---|
| Logistics checklist | The time, format and interviewer you enter, the **CV you actually sent**, and the advert link. No AI |
| Role & organisation | **Only the advert text** and notes you paste in. No web browsing in this version, so if the advert is thin, the brief says so and tells you what to ask |
| Tell me about yourself | Your CV facts, 60–90 seconds, first person |
| Why this role / organisation | The advert and your facts |
| Likely questions (8–12) | The advert's requirements. Each answer points at a story from your bank |
| Awkward points (1–3) | The gaps the advert read found: honest and forward-looking, nothing invented |
| Questions to ask them | 4–6, tied to what the advert leaves open |
| Pay, notice and availability | Your preferences (`salary.target`, `salary.floor`, `candidate.notice`). No AI |
| Before you go in | A short reminder of strengths from your real evidence |

**How it's written:** one AI call drafts it, a second call reviews it (claims about you not in your facts, claims about
the employer not in the advert, clichés, anything inconsistent with the CV you sent), and the draft is revised once.
If the review or revision step fails, the first draft is kept.

**The checks that don't trust the AI**, run after every build:

- **Your rules.** Phrases your notes ban (`profile/notes.md`, e.g. *never say 'made redundant'*) are removed from every
  section and from the thank-you email. Add more under `interview_prep.banned_phrases`.
- **Numbers.** A number that doesn't appear in your profile, the advert or your preferences is marked
  **⚠ UNVERIFIED – check:** rather than silently kept.
- **Story links** that don't exist are dropped and flagged; clichés are flagged.

Everything flagged appears under **Things to check** at the top of the pack.

**Your edits are kept.** Edit any section and Regenerate won't overwrite it, unless you press that section's own
Regenerate.

**Advert text is untrusted.** It's passed to the AI as data, with an instruction to ignore anything in it that looks like
an instruction.

## Readiness

The meter on the hub and the workspace adds up four things:

| Part | Weight | Done when |
|---|---|---|
| Pack read through | 40% | every section is ticked **Reviewed** |
| Stories ready | 20% | 3 or more stories are approved in your story bank |
| Practised out loud | 25% | you've practised at least one answer (or run a mock interview) |
| Questions to ask chosen | 15% | you've picked the ones you'll ask (they go on the day-of page) |

## Practice

Practice is a focused screen, separate from the chat panel. Pick a question (or press **Practise** next to it in the
pack), answer out loud, then type it or use your device's dictation (Windows: Win+H; Mac: press Fn twice; phones: the
mic key). **Get feedback** sends the question and your answer to your own AI, which scores it 1-5 and comments on:

- **Structure** (situation, task, action, result)
- **Specifics** (what *you* did, names, numbers)
- **Length** (about 1.5-2 minutes spoken)
- **One improvement**, the change that would help most

Without an AI, simple rules score it instead, and the feedback says so. Every attempt is saved to the pack. Answers
scoring 2 or less go on a **Revisit these** list. Practice never changes your settings: it's a plain AI call with no
tools, and the person's banned phrases are stripped from the feedback too.

![Practice](screenshots/prep_practice.png)

![Practice, dark theme](screenshots/prep_practice_dark.png)

## Day-of page

`/prep/<id>/day` puts what you need on the day on one page: logistics, your 60-second story, three stories as short
S/T/A/R prompts, the questions you'll ask, your pay/notice lines and the calm-nerves reminder. It prints cleanly, and on a
phone it's a single column. Every line passes through your banned-phrase rules first.

![Day-of page](screenshots/prep_day.png)

## 3. Mock interview

Press **Start mock interview** on the pack. It opens the Ask AI panel in mock mode: your AI plays the interviewer, asks
the pack's questions one at a time, and after each answer gives brief feedback on STAR structure, specificity, length,
and one thing to improve. **Nothing can be changed in mock mode**: every settings or hand-off tool is refused for that
conversation. The transcript is saved with the pack.

`jobhunt mock <id>` does the same in the terminal. Without an AI, it gives rules-based feedback (length, whether you
said what *you* did, whether you finished with a result).

## 4. After the interview

**How did it go?** saves your notes, logs the interview (or the next step: assessment, offer, rejected) as a
**self-reported** outcome on the application, and drafts a short thank-you email. JobHunt **never sends email**: you
copy it, or press **Open in my mail app**, which opens a pre-filled draft in your own mail client. A follow-up date
(default 7 days) appears next to the application on the Jobs page.

## When packs get built

- **Automatically**, when an outcome moves an application to screening, assessment or interview (from Gmail sweeps, the
  CLI, or your AI). In the dashboard it builds in the background. From the CLI or the MCP server it's **queued**, and the
  dashboard builds queued packs when it starts (so a closing terminal never leaves a half-built pack).
- **Daily cap:** `interview_prep.daily_cap` automatic packs a day (default 6). Building one yourself isn't capped.
- Turn automatic packs off with `interview_prep.auto: false`, or `JOBHUNT_AUTO_PREP=0` for one shell.
- Every build is a row on the Automations page (`Interview prep`).

## What's sent to which AI

The same AI as advert reading, unless you set `interview_prep.provider` (for example `ollama` to keep it all local). The
prompt contains your CV facts, your story bank, your notes, the advert text, the advert-read summary, the name of the
CV file you sent, and any notes you pasted for this interview. Nothing else.
