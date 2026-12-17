# CV templates

Legwork builds every CV from one factual content model (`cv_content.json`). Templates only change how
it looks: 12 original layouts, each with 4–5 colour palettes (58 combinations), with an optional headshot.

![All 12 templates](templates/gallery.png)

## Pick a design

```bash
legwork templates                                   # list designs, palettes and the ATS flag
legwork cv --template modern --palette teal         # your general CV
legwork cv <job_id> --template executive            # tailored to one job
legwork cv --template sidebar --photo me.jpg        # with a headshot (off by default)
```

To make a design your default, add this to `~/.legwork/profile/preferences.json`:

```json
"cv": { "template": "modern", "palette": "teal", "photo": "", "photo_shape": "round" }
```

Every build writes two files:

- **PDF**, rendered from the HTML template by headless Chrome, Edge or Chromium. If none is installed it
  falls back to the built-in classic PDF and tells you. Set `LEGWORK_BROWSER` to point at a browser in an
  unusual location.
- **DOCX**, always a single-column, real-text document in one of four Word styles (classic, modern,
  executive, compact) matched to the template and its accent colour. Use the DOCX when a job portal asks you
  to upload a Word file.

## The layouts

| Template | ATS-safe | Best for | Preview |
|---|---|---|---|
| Classic | yes | Any role, online applications | [classic](templates/classic.png) |
| Modern | yes | Office and analyst roles, tech | [modern](templates/modern.png) |
| Sidebar | no | Emailing a CV directly, client-facing roles | [sidebar](templates/sidebar.png) |
| Compact | yes | One-page requests (fits a full CV on one page) | [compact](templates/compact.png) |
| Executive | yes | Management, senior and public-sector roles | [executive](templates/executive.png) |
| Technical | yes | IT, data, engineering and automation | [technical](templates/technical.png) |
| Minimal | no | Design-aware employers, short strong histories | [minimal](templates/minimal.png) |
| Header band | yes | Standing out on screen, customer-facing roles | [band](templates/band.png) |
| Timeline | yes | Showing progression, career changers | [timeline](templates/timeline.png) |
| Split header | yes | A neat, professional look | [split](templates/split.png) |
| Creative | no | Creative industries, marketing, events | [creative](templates/creative.png) |
| Long form | yes | Detailed, academic or public-sector CVs | [longform](templates/longform.png) |

**ATS-safe** means a single column of real text in reading order, which applicant tracking systems parse
reliably. Two-column and label-column designs look great when a person opens them but can be read out of
order by some ATS software. When in doubt, use an ATS-safe template for portals and a visual one for
emailing a hiring manager.

## Photos

Photos are **off by default**. In the UK many employers prefer CVs without a photo (it can invite bias),
and ATS software usually ignores or misreads images. Legwork prints this reminder whenever a photo is on.
Photos are embedded in the PDF only (never sent anywhere) and must be `.jpg`, `.png` or `.webp`, up to 5 MB.

## Use community themes (JSON Resume)

If you want even more designs, export your CV to the [JSON Resume](https://jsonresume.org) format and use any
of the community themes with their own tools. Legwork doesn't bundle them, so their licences stay with their
authors.

```bash
legwork cv --export-jsonresume resume.json
npx resume-cli export resume.html --theme even --resume resume.json
```

The export only reshapes your own facts (basics, work, skills, certificates, education). It adds nothing.

## For developers

- `legwork.cv_render` has the Python API: `list_templates()`, `preview(content, template, palette, photo)`,
  which returns an HTML string for live previews, and `render(..., fmt="pdf"|"html"|"docx", out=...)`.
- A template is a folder in `src/legwork/resources/cv_templates/<name>/` with `manifest.json` and
  `style.css`. Shared rules live in `base.css`, and colours in `palettes.json`. Every palette is tested for
  WCAG AA contrast.
- Regenerate the previews with `python scripts/make_template_gallery.py` (needs `pip install pypdfium2 pillow`
  and Chrome/Edge).

## Licences

All templates and styles are original work in this repository (MIT). No fonts are bundled: the templates use
system font stacks (Segoe UI, Calibri, Georgia, Consolas and their open equivalents such as Carlito and
Liberation), so nothing third-party ships with Legwork. See [THIRD_PARTY_NOTICES.md](https://github.com/Ezzfreeze/jobhunt-engine/blob/main/THIRD_PARTY_NOTICES.md) <!-- REPO-RENAME: update after repository rename -->.
