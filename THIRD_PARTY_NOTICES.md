# Third-party notices

## CV templates

The CV layouts, stylesheets, palettes and preview images in `src/legwork/resources/cv_templates/` and
`docs/templates/` are original work in this repository, released under the project's MIT licence.

**Fonts:** none are bundled. Templates name system font families in CSS (for example Segoe UI, Calibri,
Georgia, Consolas, Carlito, Liberation Sans/Serif/Mono and DejaVu Sans Mono). These fonts are only used if
they are already installed on the computer rendering the CV, and remain under their own licences.

**JSON Resume:** `legwork cv --export-jsonresume` writes data in the open JSON Resume schema
(https://jsonresume.org, MIT). No JSON Resume themes are included; users install and run them themselves.

## Runtime dependencies

These are installed by pip under their own licences: python-docx (MIT), reportlab (BSD), python-jobspy (MIT),
mcp (MIT, optional), pypdf (BSD, optional), pillow (MIT-CMU, development only).
PDFs from templates are printed by the user's own Chrome, Edge or Chromium browser when one is installed.
