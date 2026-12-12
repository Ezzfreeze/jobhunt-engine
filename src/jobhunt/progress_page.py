"""/design - live design-loop progress (reads design/progress.json)."""
import json, os
from . import ui
from .ui import e

from . import paths
V = {"pass": ("Pass", "c-green"), "fail": ("Fail", "c-red"), "pending": ("Judging", "c-blue"), None: ("—", "c-gray")}
S = {"passed": ("Passed", "c-green"), "judging": ("Judging", "c-blue"), "building": ("Building", "c-amber"), "waiting": ("Waiting", "c-gray")}


def build():
    p = paths.home() / "design" / "progress.json"
    if not p.exists():
        return '<p class="dim">No design-loop progress recorded (design/progress.json in your JobHunt home).</p>'
    d = json.load(open(p, encoding="utf-8"))
    rows = []
    for p in d["pieces"]:
        v = p.get("verdicts", {})
        cells = "".join(f'<td><span class="chip {V.get(v.get(k))[1]}"><i></i>{V.get(v.get(k))[0]}</span></td>' for k in ("brief", "system", "craft"))
        s = S.get(p["status"], (p["status"], "c-gray"))
        gaps = "".join(f'<li><span class="mono dimmer">R{g["round"]} {e(g["critic"])}</span> {e(g["gap"])}</li>' for g in reversed(p.get("gaps", [])))
        rows.append(f'<tr><td style="font-weight:500">{e(p["name"])}</td><td><span class="chip {s[1]}"><i></i>{s[0]}</span></td>'
                    f'<td class="r num">{p["round"]}</td>{cells}</tr>'
                    + (f'<tr><td colspan=6 style="height:auto;padding:4px 16px 14px;white-space:normal"><ul class="dim" style="margin:0;padding-left:16px;line-height:1.7">{gaps}</ul></td></tr>' if gaps else ""))
    done = sum(1 for p in d["pieces"] if p["status"] == "passed")
    body = f"""<div class="head"><div><h1>Design loop</h1><p class="lede">Builder → three blind critics (brief · system · craft). All three must pass. Reloads every 15s.</p></div></div>
<div class="kpis" style="grid-template-columns:repeat(3,1fr)"><div class="kpi"><div class="l">Pieces passed</div><div class="v">{done} / {len(d['pieces'])}</div></div>
<div class="kpi"><div class="l">Rounds run</div><div class="v">{sum(p['round'] for p in d['pieces'])}</div></div>
<div class="kpi"><div class="l">Started</div><div class="v">{e(ui.ago(d['started']))}</div></div></div>
<section class="panel"><div class="ph"><h2>Pieces</h2></div><table class="t"><thead><tr><th>Piece</th><th>Status</th><th class="r">Round</th><th>Brief</th><th>System</th><th>Craft</th></tr></thead><tbody>{''.join(rows)}</tbody></table></section>"""
    return body
