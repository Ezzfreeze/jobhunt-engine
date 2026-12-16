# Track record

Track record is where Legwork learns from **your** results. It compares the likelihoods it gave with what
actually happened to your applications, then adjusts the numbers you see next time.

It is on the **Track record** page (`/track-record`, More → Track record), and in the terminal:

```bash
legwork track-record            # the calibration report
legwork track-record --json     # the same numbers as JSON
legwork track-record --recompute  # fit the model again now
```

Nothing here changes your stored advert reads. It only changes how a likelihood is presented.

## What it learns from

It uses your applications with a **known outcome**:

| Counts as progress | Counts as no | Not counted yet |
|---|---|---|
| Screening, assessment, interview, offer | Rejection, closure, or 21 days of silence | Applications still open and under 21 days old |

Only evidence-logged outcomes count, so keep logging replies with their source and reference. See
[Your first week](GUIDE.md).

## Raw, calibrated and adjusted

When the model is on, a role can carry three likelihood numbers:

- **Read** - the number the advert read gave, before any learning.
- **Calibrated** - the read number corrected by your reliability curve. If your "60%+" roles are really
  converting 45% of the time, this is where that shows.
- **Adjusted** - the calibrated number plus the factor offsets that apply to this role.

On a board row you may see a line like **Your track record: 62% → 48%**, with up to two reasons, such as
*agency roles: 3 replies in 12 for you*. When there is little history it adds **(learning - N outcomes so
far)**.

## Small data stays small

Track record is careful on purpose. It would be easy to over-fit a handful of results, and that would make
the numbers worse, not better.

- **Fewer than 20 positive outcomes** and the model shrinks hard towards your original advert read. It
  labels the prediction as learning.
- **A single factor needs at least 8 applications** before it gets any offset at all. Below that it shows
  `0.00 (learning)`.
- **Confidence** is shown as low (under 20 outcomes), medium (under 50) or high (50 or more).
- **The curve is smoothed and forced to rise** with the likelihood band, so one odd result can't create a
  dip.
- **No data means no change.** With no usable outcomes, the curve is the identity: read in, same number
  out.

So outliers are fine. One surprising interview, or one rejection you didn't expect, will not rewrite your
board. It is the pattern across many outcomes that moves the number.

## The cap that always holds

An **unread advert still caps at 65%**, calibrated or not. Learning can lower a number; it can't make an
unread role look like a sure thing. A read role can move across the full range.

## The two parts of the model

1. **A reliability curve.** It sorts your read likelihoods into ten bands (0-10%, 10-20%, ... 90-100%) and
   fits how often each band really progressed. A Beta-Binomial prior, centred on the read percentage you
   gave, keeps a thin band close to its original estimate. Monotone smoothing (pool-adjacent-violators)
   then makes the curve rise in order.
2. **Factor offsets.** It estimates a small adjustment for factors such as work style, employer type
   (agency or direct), board, track, salary band and apply method. These are fitted with heavy
   regularisation, so they stay near zero until the evidence is really there.

The fitted model lives in a SQLite table (`track_model`), refreshed at most once a day. It is never written
into `preferences.json`.

## Data quality

The page and the CLI also tell you what is limiting the model, for example:

- how many applications are still open and under 21 days, so excluded for now;
- how many were logged with no full advert read at apply time (they are excluded from the curve, but still
  used for factor offsets);
- a reminder to log outcomes in Pipeline if replies are missing.

## Turning it off

Set this in `~/.legwork/preferences.json` (or where `LEGWORK_HOME` points):

```json
"scoring": { "track_record": false }
```

The page then shows that adjustments are disabled, and the board uses the plain advert-read likelihood.

## What you still decide

A calibrated number is still an estimate, not a verdict. It is built from your own history, so it is a
better estimate than a guess - but you know things the data doesn't. Read the advert before you decide, and
record your own read when you disagree. See [How the likelihood percentage works](SCORING.md).
