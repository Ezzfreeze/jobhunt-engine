# What's holding you back

Every time an advert is read in full, the reader records what you have and what you lack. One advert tells
you about that advert. Read fifty and the same few reasons keep coming back: no PMO title, no degree, the
office is too far, no Power BI.

The **Insights** page (`/insights`, More → Insights) gathers those reasons into themes and ranks them. It
shows the gaps that cost you the most roles, with real examples and one concrete next step for each.

```bash
jobhunt insights              # the last 30 days
jobhunt insights --days 90
jobhunt insights --json
```

## It needs real reads first

Insights only counts **full advert reads** - your own review, or the AI reader. A keyword guess from the
title never counts.

Below **10 real reads** the page shows "Not enough reads yet" and tells you how many more it needs. That is
deliberate: two or three reads are not a pattern, and acting on them would send you down the wrong path.

Nothing hidden is counted. Roles you applied to, rejected, skipped, marked not for me, closed, dead or
duplicated are all left out.

## What a theme shows

Each theme card carries facts only:

- **How many roles** hit this gap.
- **The average likelihood** of those roles. That is a plain average, with no trimming of unusual results.
- **Mostly main or stop-gap** - which track the roles came from.
- **Up to three real examples**, as *title @ company*.
- **One next step**, with a chip saying what kind of step it is.

## The four kinds of next step

| Chip | What it means |
|---|---|
| **CV wording** | The evidence may be in your CV, but not in words the advert asked for. Reword the relevant facts so a reader sees them |
| **Short course** | A recognised qualification or course would clear this bar. The suggestion names one |
| **Search change** | This is about what you search for, not you. Tighten your location filters or change the role titles |
| **Accept** | A fixed bar you can't change quickly, such as a security clearance or a degree. Skip roles that demand it and spend your time where it counts |

The themes it knows about are: security clearance, degree, Power BI development, SQL, advanced Excel,
Python, PMO or project experience, office location or commute, years of experience, a second language, a
professional qualification, and sector experience.

The page shows the top **five** ranked themes. The rule is simple: **how many roles hit the gap, and how
low those roles scored**. A gap that appears in many low-likelihood roles ranks above a rare one.

## Facts only

No AI chooses a theme, a count or a ranking. The counts, the averages and the examples all come from your
stored reads. The only optional AI use is **re-wording** the next-step sentences, and that is off by
default. To turn it on:

```json
"insights": { "ai_wording": true, "provider": "ollama" }
```

`insights.provider` chooses the AI, falling back to your advert-reading AI, then your hand-off AI. A
rewrite that invents a number or runs long is rejected.

## On the Today page

When there is enough history, the top theme appears on **Today** as a one-line teaser: *Top thing holding
you back: ... - see Insights*. It does not appear until the reads support it.

## Not the same as Stats

It is easy to mix these up:

- **Insights** is about the **adverts**: the reasons they mark you down.
- **Stats** is about **outcomes**: what is converting, by role type, pay band, work style and channel.
- **Track record** is about **the number**: how well the likelihood predicted your real results.

Together they tell you what to fix, what to do more of, and how much to trust the score. See
[Track record](TRACK_RECORD.md) and [How the likelihood percentage works](SCORING.md).
