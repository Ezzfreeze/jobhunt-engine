"""Track-record dashboard page: personal calibration, factors and data quality."""
import html

from . import track_record


def _chart(curve):
    bins = (curve or {}).get("bins") or []
    width, height, left, top, bottom = 640, 300, 56, 20, 48
    plot_w = width - left - 24
    plot_h = height - top - bottom
    x = lambda value: left + plot_w * float(value) / 100.0
    y = lambda value: top + plot_h * (100.0 - float(value)) / 100.0
    grid = []
    for tick in (0, 25, 50, 75, 100):
        grid.append(f'<line x1="{left}" x2="{left + plot_w}" y1="{y(tick):.1f}" y2="{y(tick):.1f}" class="grid"/>')
        grid.append(f'<text x="{left - 10}" y="{y(tick) + 4:.1f}" text-anchor="end">{tick}%</text>')
        grid.append(f'<text x="{x(tick):.1f}" y="{height - 16}" text-anchor="middle">{tick}%</text>')
    ideal = f'<line x1="{x(0):.1f}" y1="{y(0):.1f}" x2="{x(100):.1f}" y2="{y(100):.1f}" class="ideal"/>'
    marks = []
    for b in bins:
        n = int(b.get("n") or 0)
        actual = b.get("actual_rate")
        if n <= 0 or actual is None:
            continue
        predicted = float(b.get("mean_predicted") or b.get("midpoint") or 0)
        cx, cy = x(predicted), y(actual)
        title = html.escape(f"Read {predicted:.0f}%, actual {float(actual):.0f}% ({n} applications)")
        marks.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{min(10, 4 + n ** 0.5):.1f}" class="point"><title>{title}</title></circle>')
        marks.append(f'<text x="{cx:.1f}" y="{cy - 11:.1f}" text-anchor="middle" class="count">{n}</text>')
    xlabel = '<text x="336" y="298" text-anchor="middle" class="axislabel">Read likelihood</text>'
    ylabel = '<text x="14" y="150" text-anchor="middle" class="axislabel" transform="rotate(-90 14 150)">Actual interview rate</text>'
    return (f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Predicted versus actual interview rate by likelihood bin">'
            + "".join(grid) + ideal + "".join(marks) + xlabel + ylabel + "</svg>")


def build(model, prefs=None):
    """Render a fully escaped page body; ui.shell provides the shared application chrome."""
    summary = model.get("summary") or {}
    confidence = html.escape(str(model.get("confidence") or "low"))
    kpis = [
        (int(summary.get("total_applications") or 0), "applications logged"),
        (int(model.get("n") or 0), "known outcomes"),
        (int(summary.get("positives") or 0), "screening or better"),
        (int(summary.get("declined") or 0), "declined / closed"),
        (int(summary.get("no_reply_21d") or 0), "no reply after 21 days"),
    ]
    kpi_html = '<div class="tr-kpis">' + "".join(
        f'<div><b>{value}</b><span>{html.escape(label)}</span></div>' for value, label in kpis) + "</div>"

    factor_rows = []
    facs = sorted((model.get("factors") or {}).values(),
                  key=lambda f: (-abs(float(f.get("offset") or 0)), -int(f.get("n") or 0), str(f.get("label") or "")))
    for f in facs:
        label = html.escape(str(f.get("label") or f.get("key") or ""))
        n = int(f.get("n") or 0)
        positives = int(f.get("positives") or 0)
        rate = round(100 * float(f.get("rate") or 0))
        offset = float(f.get("offset") or 0)
        offset_text = f"{offset:+.2f}" if f.get("active") else "0.00 (learning)"
        factor_rows.append(f"<tr><td>{label}</td><td>{n}</td><td>{positives}/{n}</td><td>{rate}%</td><td>{html.escape(offset_text)}</td></tr>")
    factor_table = ('<div class="tr-scroll"><table><thead><tr><th>Factor</th><th>n</th><th>Replies</th>'
                    '<th>Interview rate</th><th>Log-odds offset</th></tr></thead><tbody>'
                    + "".join(factor_rows) + '</tbody></table></div>')
    if not factor_rows:
        factor_table = '<p class="tr-empty">Factors appear as enough outcomes accumulate.</p>'

    notes = []
    for note in summary.get("notes") or []:
        text = html.escape(str(note.get("text") or ""))
        href = note.get("href")
        link_label = note.get("link_label")
        if isinstance(href, str) and href.startswith("/") and not href.startswith("//") and link_label:
            notes.append(f'<li>{text} <a href="{html.escape(href, quote=True)}">{html.escape(str(link_label))}</a></li>')
        else:
            notes.append(f"<li>{text}</li>")
    if not notes:
        notes.append("<li>Outcome log is up to date. Predictions remain personal estimates, not guarantees.</li>")

    disabled = ""
    if not track_record.enabled(prefs):
        disabled = '<p class="tr-note">Track-record adjustments are disabled in preferences.json (scoring.track_record).</p>'
    body = f"""<style>
.tr-page .panel{{background:var(--bg-200);border:1px solid var(--gray-300);border-radius:16px;padding:20px;margin:18px 0}}
.tr-page h1,.tr-page h2{{font-family:Georgia,serif;font-weight:400;letter-spacing:-.03em}}
.tr-page h2{{font-size:22px;margin:0 0 6px}}.tr-sub,.tr-note,.tr-empty{{color:var(--gray-700);font-size:13px}}
.tr-kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:10px}}
.tr-kpis>div{{border:1px solid var(--gray-300);border-radius:12px;padding:13px}}
.tr-kpis b,.tr-kpis span{{display:block}}.tr-kpis b{{font-size:25px;font-variant-numeric:tabular-nums}}.tr-kpis span{{font-size:12px;color:var(--gray-700)}}
.tr-chart{{max-width:760px}}.tr-chart svg{{width:100%;height:auto;overflow:visible}}.tr-chart text{{fill:var(--gray-700);font:12px system-ui}}
.tr-chart .grid{{stroke:var(--gray-300);stroke-width:1}}.tr-chart .ideal{{stroke:var(--gray-600);stroke-dasharray:5 5;stroke-width:1.5}}
.tr-chart .point{{fill:var(--green-700);stroke:var(--bg-200);stroke-width:2}}.tr-chart .count{{font-weight:600}}.tr-chart .axislabel{{font-weight:600}}
.tr-scroll{{overflow-x:auto}}.tr-page table{{width:100%;border-collapse:collapse;font-size:14px}}.tr-page th,.tr-page td{{text-align:left;padding:9px 10px;border-bottom:1px solid var(--gray-300)}}
.tr-page th{{color:var(--gray-700);font-size:12px}}.tr-page td:not(:first-child),.tr-page th:not(:first-child){{font-variant-numeric:tabular-nums}}
.tr-page ul{{padding-left:20px}}.tr-page li{{margin:8px 0}}.tr-page a{{color:var(--green-700)}}
</style>
<div class="tr-page"><div class="head"><div><h1>Track record</h1><p class="lede">Your past application outcomes calibrate the likelihood estimate. Confidence: {confidence}.</p></div></div>
{disabled}{kpi_html}
<section class="panel"><h2>Calibration</h2><p class="tr-sub">Read likelihood versus observed interview-or-better rate. Counts are shown beside each bin; the dashed line is perfect calibration. Bayesian prior strength: {float(model.get('prior_strength') or 0):g} applications per bin.</p>
<div class="tr-chart">{_chart(model.get('calibration'))}</div></section>
<section class="panel"><h2>Factors</h2><p class="tr-sub">Regularised log-odds offsets; fewer than {int(model.get('min_n') or track_record.MIN_FACTOR_N)} applications receive no offset.</p>{factor_table}</section>
<section class="panel"><h2>Outcomes and data quality</h2><p class="tr-sub">No reply after 21 days counts as a negative. Open applications younger than 21 days are excluded.</p><ul>{''.join(notes)}</ul></section></div>"""
    return body, ""
