# JobHunt design system (derived from Geist, dark only for now)
Desktop-first (min 1280px). Phone layout later — keep layout in CSS grid so it can collapse.

## Fonts
- Sans: "Geist", fallback system-ui. Mono: "Geist Mono", fallback ui-monospace. (Google Fonts)
- Sizes: 12 (meta), 13 (body/labels), 14 (panel titles, nav, stat values), 32 (page headline). Nothing else.
- Weights: 400 body, 500 titles/nav active, 600 headline only. Headline letter-spacing -0.04em.
- Numbers: font-variant-numeric: tabular-nums; right-aligned in tables.

## Colour tokens
| token | value | use |
|---|---|---|
| --bg-100 | hsl(0,0%,4%)  #0a0a0a | page canvas |
| --bg-200 | #000 | sidebar, inset wells |
| --gray-100 | hsl(0,0%,10%) | hover row fill |
| --gray-200 | hsl(0,0%,12%) | chip neutral fill |
| --gray-300 | hsl(0,0%,16%) | default borders |
| --gray-400 | hsl(0,0%,18%) | hover borders |
| --gray-500 | hsl(0,0%,27%) | disabled text, strong dividers |
| --gray-700 | hsl(0,0%,56%) | tertiary text |
| --gray-900 | hsl(0,0%,63%) | secondary text / labels |
| --gray-1000 | hsl(0,0%,93%) | primary text |
| --blue-700 | hsl(212,100%,48%) | primary action, focus ring, "progressed" |
| --blue-900 | hsl(210,100%,66%) | blue text on dark |
| --amber-700 | hsl(39,100%,57%) | warning / stale / queued |
| --red-700 | hsl(358,75%,59%) | error / failed |
| --green-700 | hsl(131,41%,46%) | healthy / success |
| --orange (data) | #e76624 | "declined" series only |
Status chips: text in the -700 colour (blue chips use --blue-900 text for contrast on dark), background = same hue at 9–12% alpha, no border. Never solid.

## Space & shape
- 4px grid. Panel padding 16px; page gutter 32px; gap between panels 16px.
- Radius: 6px controls/chips, 8px panels. Borders 1px var(--gray-300). No shadows anywhere.
- Table rows 28px (all data tables, interactive or not), header row 32px; 52px for two-line list rows (name + description). Header 13px --gray-900, no uppercase. Single-line text lists (insights) use 36px rows.

## Components
- **Shell:** fixed 240px left sidebar (--bg-200, right hairline) with product mark, nav items (14px, 32px tall, active = --gray-1000 text + --gray-100 fill), and a footer block showing system status. Top bar 56px: breadcrumb left, global status + one secondary (outlined) action right - primary fills are reserved for in-panel calls to action. Content max-width 1400px.
- **Button:** 32px tall, 6px radius (in-row table actions: 24px ghost icon buttons / 24px ghost selects, border appears on row hover). Primary = --gray-1000 fill, black text. Secondary = transparent, 1px --gray-300 border, --gray-1000 text. Destructive never primary.
- **Chip:** 20–22px tall, 12px text, 6px radius, tinted as above. Dot variant: 8px circle + label.
- **Panel:** --bg-100 fill, 1px border, 8px radius, header row 48px with title left and controls right.
- **Status strip:** one 48px row of cells; each cell = 12px --gray-900 label on top, then 14px Geist Mono --gray-1000 value + 12px --gray-700 context on the line below. No big KPI numerals, nothing truncated.
- **Alert row:** one 44px line inside a 'Needs attention' panel: status chip, automation name (500), one short --gray-900 reason, one 28px small action button right. Full explanation in the row tooltip. Alerts are the only place exceptions are explained.
- **Quiet status:** healthy/success states render as --gray-500 dot + --gray-900 text. Colour is reserved for exceptions (amber/red) and in-flight (blue).
- **Fade (from bar.md #7):** in time-ordered logs rows step down in opacity with age, and in ranked lists by rank (−6 to −8% per row, floor 45-50%, full strength on hover). Faded rows are the one sanctioned exception to exact token values.
- Focus: 2px --blue-700 ring. Motion: 150ms ease for hover only; no decorative animation (a pulsing dot for "running" is allowed).
