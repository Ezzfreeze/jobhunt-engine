# Legwork brand guide

## Name usage

- Always write the product name as **Legwork** (sentence-cased single word).
- Never write **LegWork**, **LEGWORK**, **Leg-work** or **Leg Work**.
- Use lowercase `legwork` only when referring literally to the command-line executable (`legwork setup`, `legwork serve`).
- For backwards compatibility, the Python package (`jobhunt`), the original CLI alias (`jobhunt`), the home folder (`~/.jobhunt`), and the environment variable (`JOBHUNT_HOME`) keep their existing names.

## Tagline

> **Legwork does the legwork. You make the call.**

## Description

Legwork is an open-source, local-first job-search assistant for UK job seekers that does the repetitive legwork — finding fresh roles, reading full adverts, scoring your realistic chance of landing each one, preparing tailored CVs, cover letters and interview packs from your real facts, and learning from your logged outcomes — while keeping you in charge of every decision. Your data stays on your machine, nothing is ever invented, and Legwork never submits an application on your behalf.

## Logo and assets

All brand assets live in `src/jobhunt/resources/brand/` (mirrored in `docs/brand/`):

| File | Variant | Usage |
|---|---|---|
| `logo-mark.svg` | One-colour mark (`#155540`) | Standalone symbol on light backgrounds |
| `logo-mark-mono.svg` | Monochrome mark (`currentColor`) | Single-ink contexts, dark surfaces, print |
| `logo-wordmark.svg` | Badge mark + "Legwork" wordmark | README header, documentation, lockups |
| `favicon.svg` | Rounded-square tile (`#155540` + `#e8f3dc`) | Browser tab favicon and app header badge (16 px upwards) |

**Concept:** A geometric walking-boot profile that doubles as a capital **L**, built from three shapes — a sturdy boot upper, a heel lug and a forefoot tread separated by a crisp welt and arch gap — aligned to a `32×32` grid so horizontal and vertical edges land cleanly on integer pixels at 16 px.

## Colour tokens

| Role | Token | Light | Dark | Purpose |
|---|---|---|---|---|
| **Primary** | `--brand-primary` (`--blue-700`) | `#155540` | `#afe0b6` | Primary actions, active tabs, focus ring, brand emphasis |
| **Primary badge** | `--brand-badge` / `--brand-on-badge` | `#155540` / `#e8f3dc` | `#155540` / `#e8f3dc` | Logo tile and mark foreground |
| **Accent** | `--brand-accent` (`--orange` / `--amber-700`) | `#b55221` / `#925908` | `#ffa86c` / `#f2bd68` | Human decision callouts, review flags, warnings |
| **Success** | `--green-700` | `#197049` | `#87d9a6` | Healthy status, verified facts, progressed outcomes |
| **Danger** | `--red-700` | `#b33838` | `#ff938b` | Failed runs, privacy leak alerts, hard blocks |
| **Ink (primary)** | `--brand-ink` (`--gray-1000`) | `#20382e` | `#edf4eb` | Main copy, headings, high-contrast labels |
| **Ink (secondary)** | `--brand-ink-muted` (`--gray-900` / `--gray-700`) | `#506257` / `#64746a` | `#bdcec4` / `#a2b6ac` | Supporting copy, metadata, captions |
| **Surface (canvas)** | `--brand-surface` (`--bg-100`) | `#faf9f5` | `#101916` | Page background |
| **Surface (elevated)** | `--brand-card` (`--bg-200` / `--jh-header`) | `#ffffff` / `#fffefa` | `#192620` / `#192620` | Panels, cards, navigation bar |
| **Border** | `--brand-border` (`--gray-300`) | `#dfe4db` | `#31443c` | 1 px hairlines between panels and table rows |

## Typography pairing

- **Editorial headings (`--jh-serif`):** `Georgia, "Iowan Old Style", "Times New Roman", serif` — used for page titles and panel headings (`400` weight, tight negative tracking) to feel calm and human rather than clinical.
- **Interface & body (`--sans`):** `"Geist", system-ui, -apple-system, "Segoe UI", sans-serif` — used for body copy, buttons, forms, navigation and labels (`400`–`600` weights; `700` for the header wordmark).
- **Numbers, IDs & code (`--mono`):** `"Geist Mono", ui-monospace, "Cascadia Mono", Consolas, monospace` — used with `font-variant-numeric: tabular-nums` for scores, likelihood percentages, timestamps, diffs and CLI snippets.

## Voice and tone

- **Plain British English.** Use British spelling and conventions (`colour`, `organisation`, `licence` as a noun, `practise` as a verb, `£` salaries, `12 December 2026` dates).
- **Honest and grounded.** Call a 30% match a 30% match. Highlight gaps and unverified lines plainly rather than papering over them.
- **Calm, practical, no hype.** Write short sentences in everyday words. Avoid startup clichés (*supercharge*, *10x*, *magic*, *autopilot*, *land your dream job effortlessly*).
- **Clear about the boundary.** Always state plainly what Legwork prepares and what the person decides. Never imply that Legwork applies to jobs, messages recruiters, or acts behind the user's back.

## Do and don't

### Do
- Write **Legwork** with an initial capital and lowercase remainder.
- Pair automation claims with the human boundary (*"prepares the application and stops at the review page; you press Submit"*).
- Keep every CV, cover letter and screening answer strictly grounded in the user's real profile facts, marking unknowns `CHECK` or `TODO`.
- Render the mark at 16 px or larger with at least 25% of its width as clear space around it.
- Use `logo-mark-mono.svg` (`currentColor`) when placing the mark on dark or single-ink backgrounds without the `#155540` badge tile.

### Don't
- Don't write *LegWork*, *LEGWORK*, or rename `jobhunt` package imports / `JOBHUNT_HOME` paths in code or docs.
- Don't describe Legwork as an "auto-applier", "application bot", or tool that "applies while you sleep".
- Don't use exclamation marks, urgency pressure, or inflated promises in UI copy.
- Don't stretch, rotate, outline, or add drop shadows or gradients to the logo mark.
- Don't place the `#155540` one-colour mark directly on a dark `#101916` / `#192620` surface without switching to the badge tile or a light monochrome fill (`#edf4eb` / `#afe0b6`).
