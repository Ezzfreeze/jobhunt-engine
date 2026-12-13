# How the likelihood percentage works

Legwork gives every role a **likelihood**: its honest estimate of your chance of getting an interview.
It is a percentage, from 0 to 100. It is not a promise, and it is not a rejection. It is the best guess
the evidence supports right now.

There are two kinds of likelihood. One is a guess from the title. The other comes from reading the whole
advert. They are not equal, and Legwork tells you which one you are looking at.

## Read or estimated

- **Estimated (not read yet).** Before the advert is read, Legwork matches the advert's wording against
  your profile: your skills, sectors and years, your track, and your pay and commute rules. A keyword
  estimate is clamped to the range 15–92%. A role scored
  this way carries a **not read yet** chip, and its likelihood is **capped at 65%**. However good the title
  looks, you never see a higher number until someone reads the advert. The reason line says
  *keyword estimate - capped at 65% until the advert is read*.
- **Read.** Once the full advert has been read, by your AI or by your own review, the reading **overrides**
  the keyword guess. The reader returns a likelihood, what you have, what you lack, any essential
  requirement you are missing, and red flags. The board then ranks on that. A read is the only way a
  likelihood can pass 65%.

A rules-based read (no AI available) still counts as a read, is labelled as such, and is far better than
judging the title. See [Reading adverts](ADVERT_READING.md).

## The score is not the same number

The board row shows a **score** in points (0-100). That score is built from the likelihood plus your other
rules:

| Part | Weight |
|---|---|
| Likelihood of landing it | 60 |
| Pay against your floor, target and strong | 15 |
| Location and work style | 15 |
| Time to hire | 5 |

A small track bonus and a freshness bonus are added on top. The likelihood is the number that matters most,
which is why it carries 60 of the 100 points.

You may notice two numbers on screen: the points on the row and the likelihood percentage. A single
headline number is coming in the next release.

## The caps that keep it honest

Hard rules stop a flattering title from overselling a role:

- **Unread adverts cap at 65%.** Only a real read can go above.
- **A missing essential caps at 35%, or 25% with two or more.** A registration, licence, clearance or degree
  you don't have is a hard barrier, however well the rest fits.
- **Likelihood under 20% caps the score at 30.** The role drops off the board.
- **Likelihood under 40% caps the score at 44.** That is just below the default board bar of 45, so pay or
  location can't rescue a long shot.
- **A hybrid role outside your commute caps at 44.** Only a read can lift it.
- **An on-site role outside your commute is excluded outright.** Legwork assumes you won't relocate. If that
  is wrong for you, widen `location.commutable` in your settings.

The board bar is `report.min_score_to_list` (default 45). The morning digest uses a separate likelihood
floor, `digest.min_likelihood` (default 65).

## Commute

Today the commute check is a **place-name match**. A role counts as commutable if its location contains one
of the names in `location.commutable`. On-site roles outside that list are dropped, and hybrid roles outside
it are capped. `location.commute_minutes_max` is stored but only used as a distance hint for some job boards
- it is not yet a real travel-time check.

That means the current check can be too rough: two towns 20 minutes apart can read as far, and a big city's
outskirts can read as close. A proper commute-time check is on the list for the next release.

## Outliers are fine

One surprising result does not break the model, and Legwork does not chase it:

- A single role scoring unusually high or low is kept as it is. The board is allowed to have outliers.
- The track record below **shrinks** its adjustments. With little history it stays close to the original
  read rather than over-reacting to one good or bad outcome.
- A score is a starting point for your judgement, not a verdict. Read the advert before you decide.

## Track record: calibrating against your own outcomes

Over time, Legwork compares the likelihoods it gave with what actually happened to you, and adjusts.
This is the **Track record** page (`/track-record`, or `jobhunt track-record`). Full detail is on
[Track record](TRACK_RECORD.md).

In short:

- It learns from **evidence-logged outcomes**: screening, interview or offer count as progress; rejection,
  closure, or 21 days of silence count as no.
- It fits a **reliability curve** over ten likelihood bands, so if your "60%+" roles are really progressing
  (screening, interview or offer) 45% of the time, the number is nudged down.
- It estimates per-factor offsets (work style, employer type, board, and so on), but only where there is
  enough data.
- **Small data stays small.** Below 20 positive outcomes the model shrinks hard towards your original
  read and labels the prediction **learning**. Any single factor needs at least 8 applications before it
  moves anything.
- **Unread adverts still cap at 65%.** Calibration never invents certainty.
- Turn the whole thing off with `"scoring": {"track_record": false}`.

The line you may see on a role reads like *Your track record: 62% → 48%*, followed by the confidence and
the reason.

## Settings that change the number

These live in `~/.jobhunt/profile/preferences.json`. See [Configuration](CONFIG.md).

| Key | What it does |
|---|---|
| `likelihood.base` | Starting likelihood per track. Lower it if your stats say you are over-optimistic |
| `likelihood.have_skills` | The skills the reader can count in your favour |
| `scoring.*` | Points for location and money, plus hard exclusions and warnings |
| `report.min_score_to_list` | The board bar (default 45) |
| `digest.min_likelihood` | The morning digest floor (default 65) |
| `review.essential_cap` | The cap when an essential is missing (default 35) |
| `scoring.track_record` | `false` turns calibration off |

After changing anything, run `jobhunt score` and `jobhunt doctor`.
