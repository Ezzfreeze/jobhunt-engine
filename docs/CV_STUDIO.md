# CV Studio: design your CV with your own AI

Open **http://127.0.0.1:8765/cv-studio**, describe the look you want, and your AI designs it. You get a preview of
*your* CV in the new design, refine it in plain words, then save it as your own template.

![CV Studio](screenshots/cv_studio.png)

| "modern two-column with a teal sidebar" | "classic serif, very ATS-friendly" |
|---|---|
| ![Teal two-column](screenshots/cv_studio_teal.png) | ![Classic serif](screenshots/cv_studio_serif.png) |

Both designs above were made by Claude from those exact prompts, using the fictional demo CV.

## How it works

1. **Describe it.** For example: *"two columns, navy sidebar with skills, compact, serif headings, no photo"*. You can tap
   an idea chip, and pick a ready-made template to **start from**.
2. **Your AI designs the look, never the content.** It returns a layout choice (single column or sidebar, which
   sections go in the sidebar, section order), colours, font families and CSS. Every word on the CV still comes from
   your CV facts (`profile/cv_content.json`), so nothing can be invented.
3. **Check it.** Each version shows:
   - **ATS-safe or not**, worked out from the layout and CSS (single column with no grid, columns or floats). The app
     never takes the AI's word for this.
   - **Contrast** for each colour pair the layout uses, against WCAG AA (4.5:1). A design whose body text fails can't
     be saved.
   - **Removed for safety**: anything the app stripped from the AI's CSS, and why.
4. **Refine it** in plain words (*"narrower sidebar, teal headings"*). Every version is kept, so you can step back to
   v1 at any time.
5. **Save design.** It becomes a template named `my-<name>`. It appears in the layout picker on CV Studio and the
   Profile page, in `jobhunt templates`, and works with every CV build:
   - **PDF** uses the real design.
   - **DOCX** uses the nearest Word style (serif → Executive, sidebar → Modern, otherwise Classic) in your accent colour.
6. **Make it your default** by selecting it in the picker and pressing **Review changes**. Like every settings change,
   it's shown as a diff and saved only when you confirm.

Under **Your designs** you can rename, duplicate, export (a small `.json` file), import someone's exported design,
or delete (with a confirm step) any design you saved. The 12 built-in templates can't be changed or deleted.

## Safety: the AI's CSS is treated as untrusted

The request is yours, but whatever the AI returns is checked on the server before it is previewed or saved.

- **Rejected outright** (the AI gets one chance to fix it, then you see why):
  - `@import`, `url()`, `@font-face`, `expression()`, `javascript:`, `behavior`, `-moz-binding`, `attr()`;
  - CSS escapes (`\`) and `<`;
  - more than 24,000 characters.
- **Dropped and listed:**
  - selectors that aren't the CV's own classes or elements;
  - properties outside the allowlist;
  - `position` other than static or relative. The one exception is `.side-bg`, the empty element that paints a
    sidebar, which may be fixed or absolute because it can't hold text;
  - `display: none` on content;
  - opacity below 0.5 and text below 7pt;
  - `@media` blocks;
  - `content:` anything beyond simple separators such as `·`, so a design can't add words to your CV.
- **Scoping:** every rule is scoped to its own template, so a design can't affect other templates.
- **Sidebar safety net:** sidebar designs always get a baseline that paints the sidebar column, so its light text can
  never end up on a white page.
- **Previews** render in a sandboxed iframe with a Content-Security-Policy that blocks scripts and all network access.
- **Imports** are re-checked exactly as if an AI had written them.
- **Endpoints:** dashboard actions accept same-origin requests carrying the `X-JobHunt` header only, like the Profile
  page.

## Which AI

CV Studio uses `cv.design_provider` in `preferences.json` if you set it. Otherwise it uses your advert-reading AI, or
else your hand-off AI: Claude Code, Codex, Gemini CLI, Antigravity or Ollama. Your CV text isn't sent to the AI, only
the HTML class structure and the starting template's CSS. The preview is built on your computer.

## From the terminal

```bash
jobhunt cv-design "two columns, navy sidebar, serif headings" --from sidebar
jobhunt cv-design "narrower sidebar" --draft <draft id>        # refine
jobhunt cv-design "classic serif, very ATS-friendly" --save "Classic serif"
jobhunt templates --mine
jobhunt cv <job_id> --template my-classic-serif --palette custom
```

Each run prints the ATS and contrast checks, anything removed for safety, and the path of an HTML preview to open in
your browser.

Your AI assistant can call the MCP tool `design_cv_template` to draft a design. It returns a draft id and preview only:
**saving always needs your click in CV Studio.**

## Limits

- **Layouts:** designs choose between the single-column and sidebar layouts the renderer supports, plus section
  order. Brand-new page structures (for example a three-column grid) aren't possible.
- **Fonts:** system fonts only (sans, serif, mono stacks). Web fonts would need `url()`, which is blocked.
- **Screen preview:** single-column designs show edge to edge in the preview. The A4 page margins appear in the PDF.
