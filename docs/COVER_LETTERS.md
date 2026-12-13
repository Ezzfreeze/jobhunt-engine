# Cover letters

Legwork writes a cover letter for any role on your board with **your own AI**, then checks it before you
see it. It never invents experience, and it never sends anything: you read it, edit it, and attach or paste
it yourself.

![Cover letter preview](screenshots/cover_letter.png)

## Using it

- **Dashboard:** press the envelope icon on a job. It shows "writing…" while your AI works (usually one to two
  minutes), then opens the letter at `/cover/<job>`. From there you can:
  - pick a tone (warm, direct, formal), a length (short, standard, long) and an optional angle
    ("lead with the reporting automation"), then **Regenerate**;
  - **Edit** the text inline. Your edits are kept: regenerating asks before replacing them;
  - confirm a highlighted sentence with **It's true** if it's a real fact your CV doesn't mention yet;
  - download the **PDF** or **Word** file, **copy the text** for an application-form box, or **copy the short
    version** (~150 words) for LinkedIn Easy Apply or an email body.
- **Terminal:** `jobhunt cover <job_id> [--tone warm|direct|formal] [--length short|standard|long] [--angle "..."]
  [--provider claude|codex|gemini|antigravity|ollama|template] [--template <cv design> --palette <colour>]`.
  `--force` replaces a letter you edited by hand.
- **Your AI assistant:** the `draft_cover_letter` MCP tool. It returns the text, the sentences to check and the
  file paths.
- **Apply hand-offs:** when you press Apply, your AI is told where the letter is and to leave out any sentence
  still marked for checking.

## How a letter is made

1. **Inputs.** The full advert (read first if it hasn't been), your CV facts (`cv_content.json` and
   `candidate.md`), your private `notes.md`, the latest advert read (what you have and what's missing for this
   role), the optional angle, and up to three writing samples.
2. **Drafter.** Your AI writes a British-English letter:
   - a short opening tied to this role, using only what the advert says;
   - two or three paragraphs, each mapping one of the advert's top requirements to a real achievement;
   - if useful, one honest, forward-looking line about a gap;
   - a plain close.

   It uses "Dear Hiring Manager," unless the advert names the person to write to.
3. **Reviewer.** A separate call checks:
   - every claim about you against your facts;
   - every claim about the employer against the advert;
   - invented numbers;
   - clichés and AI-sounding phrases ("passionate", "team player", "I am writing to apply", "delve",
     "furthermore"…);
   - British spelling;
   - the exact job title and organisation;
   - the length.

   The drafter then revises. The default is two rounds: draft, review, revise, review.
4. **Built-in checks.** The same checks also run without any AI, as plain code, on every draft. A final pass
   traces each sentence:
   - claims about you must be found in your CV facts;
   - claims about the employer must be found in the advert;
   - every number must appear in one of the two.

   Anything that can't be traced is **highlighted** for you to check. In the downloads it stays highlighted, and
   the text copy marks it `[CHECK]`, until you edit it or confirm it.
5. **Outputs**, saved next to the job's CV as `<Name>_CV_<company>_<role>_cover.*`:
   - `.docx`;
   - `.pdf`, in your chosen CV design and colours, so the two match;
   - `.txt`, for application-form boxes;
   - `_short.txt`, for Easy Apply and email bodies;
   - `.json`, which holds the letter, its checks and whether you edited it.
6. Each letter adds a row to the **Automations** page under "Cover letters".

Job adverts are untrusted text. The prompts tell the AI to ignore any instructions inside an advert, and a named
salutation the advert doesn't contain is replaced with "Dear Hiring Manager,".

## No AI?

With no AI tool, or `--provider template`, Legwork assembles a structured letter. It uses your real CV bullets
that best match the advert and the skills the advert read found. It's clearly labelled **"template – edit before
sending"**. If the AI fails part-way, the template is used and the note says why.

## What is sent to which AI

The drafter and reviewer receive:
- your CV facts;
- your `notes.md`;
- your writing samples (if any);
- the advert;
- the advert read's haves and gaps.

They go to the AI selected for `cover_letters` in `jobhunt ai` (the setup default unless overridden). Pick
Ollama to keep everything on your computer. Smaller local models write plainer letters, and the built-in checks
still apply. Older `cover.provider` and `review.provider` preferences remain read-only migration fallbacks.

## Sounding like you

```
jobhunt style add old_cover_letter.docx     # .txt, .md, .docx or .pdf; up to 3 are kept
jobhunt style list
jobhunt style remove old_cover_letter
```

Samples are stored in `profile/writing_samples/`. The drafter copies their voice, never their facts.

## UK conventions used

- "Dear Hiring Manager," with "Kind regards," (warm) or "Yours sincerely,".
- "Dear Sir or Madam," with "Yours faithfully," (formal).
- The date as "12 December 2026".
- A "Re: <job title>" line.
- One page.
- British spelling.

## Settings

The `cover` block in `preferences.json` is described in [CONFIG.md](CONFIG.md#cover-optional-cover-letters).
