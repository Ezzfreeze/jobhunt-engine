# bar.md — the reference: Vercel dashboard (Observability product panels + Geist)
Reference shots (not included in this repo) were Vercel/Linear-style dark dashboards. Each line is checkable by looking.

1. **Hairlines, not fills.** Canvas near-black (#0a0a0a). Panels separated by 1px borders (#1f1f1f–#2e2e2e). No drop shadows, no coloured panel backgrounds.
2. **Colour only in data.** Chrome is greyscale. Colour appears only in chart marks, status chips/dots, and at most one accent per panel.
3. **Three text roles per panel:** 14px near-white title; 13px grey (#a1a1a1) labels/headers; right-aligned tabular numbers. Only large type = page headline (~32–48px, tight tracking).
4. **Panel anatomy:** title top-left, legend/filter/actions top-right in a bordered group, chart/content middle, dense table below (22–28px rows, no row zebra; at most a hairline divider).
5. **Status = small tinted chip or 6–8px dot** (e.g. "Healthy" in green on ~10% green tint). Never solid coloured blocks or big badges.
6. **Charts are thin:** ≤2px lines / slim bars, area fill ≤10%, gridlines barely visible, ≤3 axis ticks.
7. **Hierarchy by fade:** secondary text dims; IDs, timestamps, counts and code-like values in Geist Mono.
