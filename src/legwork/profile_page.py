"""Profile page (/profile): keep CV facts, interview answers and settings current.

Every change is previewed as a diff and confirmed; every save snapshots the profile first
(legwork.profile). The page talks to /profile/action (JSON) and /profile/upload (multipart),
both same-origin only and requiring the X-Legwork header (blocks cross-site form posts).
"""
from __future__ import annotations

import json
import re

from . import profile, ui
from .ui import e

ICON_EDIT = '<svg viewBox="0 0 16 16"><path d="M10.5 2.5l3 3-8 8H2.5v-3z"/></svg>'
EDIT_BTN = f'<button class="btn xs icon ghost" data-edit title="Edit this line">{ICON_EDIT}</button>'
ICON_UP = ('<svg viewBox="0 0 16 16" style="width:14px;height:14px;stroke:currentColor;fill:none;stroke-width:1.75">'
           '<path d="M8 11V3M4.5 6.5L8 3l3.5 3.5M3 13.5h10"/></svg>')

CSS = r"""
.pf-g{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:16px;align-items:start}
.pf-sec{padding:12px 16px;border-top:1px solid var(--gray-300)}
.ph+.pf-sec{border-top:0}
.pf-lab{font-size:12px;color:var(--gray-900);margin:0 0 6px}
.pf-chips{display:flex;flex-wrap:wrap;gap:6px}
.pf-chips .chip{height:22px}
.pf-contact{font:400 12px var(--mono);color:var(--gray-900);word-break:break-word}
table.t.pf-roles td{height:auto;padding:8px 16px;white-space:normal;vertical-align:top}
table.t.pf-roles td.d{white-space:nowrap;font:400 12px var(--mono);color:var(--gray-900)}
.pf-bl{margin:6px 0 0;padding:0;list-style:none;display:flex;flex-direction:column;gap:4px}
.pf-bl li{display:flex;gap:8px;align-items:flex-start;color:var(--gray-900);font-size:12px;line-height:18px}
.pf-bl li .tx{flex:1;min-width:0}
.pf-bl li .btn{flex:none;opacity:0}.pf-bl li:hover .btn,.pf-bl li .btn:focus-visible{opacity:1}
.pf-edit{display:flex;gap:8px;align-items:center;width:100%}
.pf-in,.pf-ta{width:100%;box-sizing:border-box;background:var(--bg-200);border:1px solid var(--ctl);border-radius:9px;color:var(--gray-1000);font:400 13px var(--sans);padding:6px 10px}
.pf-in{height:36px;padding:0 10px}
.pf-ta{min-height:36px;height:36px;resize:vertical;line-height:18px;padding:8px 10px;overflow:hidden}
.pf-in:focus,.pf-ta:focus,.pf-chipin:focus-within{outline:2px solid var(--blue-700);outline-offset:1px;border-color:var(--blue-700)}
.pf-form{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px 16px;padding:16px}
.pf-form .full{grid-column:1/-1}.pf-form .half{grid-column:span 2}
.pf-sec-lbl{grid-column:1/-1;font-size:12px;font-weight:600;color:var(--gray-700);letter-spacing:.02em;text-transform:uppercase;margin:0}
.pf-sec-lbl.sep{margin-top:4px;padding-top:14px;border-top:1px solid var(--gray-300)}
.pf-togs{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:10px 24px;align-items:center;padding:8px 12px;border-radius:10px;background:var(--bg-100);border:1px solid var(--gray-300)}
.pf-form label{display:flex;flex-direction:column;gap:6px;font-size:12px;font-weight:500;color:var(--gray-900)}
.pf-tog{flex-direction:row !important;align-items:center;gap:8px !important;color:var(--gray-1000) !important;font-size:13px !important;font-weight:400 !important;min-height:32px;cursor:pointer}
.pf-tog input{accent-color:var(--blue-700);width:16px;height:16px;cursor:pointer}
.pf-chipin{display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-height:40px;border:1px solid var(--ctl);border-radius:9px;background:var(--bg-200);padding:5px 7px}
.pf-chipin .chip{background:var(--gray-200);color:var(--gray-1000);min-height:26px;height:auto;padding:1px 2px 1px 10px;border:1px solid var(--gray-300);font-size:12px;gap:2px}
.pf-chipin .chip button{background:none;border:0;color:var(--gray-700);cursor:pointer;font:500 14px/1 var(--sans);padding:0;min-width:32px;min-height:32px;border-radius:99px;display:inline-flex;align-items:center;justify-content:center}
.pf-chipin .chip button:hover{color:var(--gray-1000);background:color-mix(in srgb,var(--gray-700) 14%,transparent)}
.pf-chipin input{flex:1;min-width:120px;background:transparent;border:0;color:var(--gray-1000);font:400 13px var(--sans);min-height:26px;outline:none;padding:0 4px}
.pf-acts{display:flex;gap:8px;align-items:center;justify-content:flex-end;padding:12px 16px;border-top:1px solid var(--gray-300)}
.pf-acts .note{margin-right:auto;color:var(--gray-700);font-size:12px}
.pf-diff{border-top:1px solid var(--gray-300)}
.pf-diff[hidden]{display:none}
.pf-dh{display:flex;align-items:center;gap:8px;padding:12px 16px 4px;font-size:13px;font-weight:500}
.pf-dh .sub{font-weight:400;color:var(--gray-700);font-size:12px}
.pf-ch{display:flex;gap:10px;align-items:flex-start;padding:5px 16px;font-size:12px;line-height:18px;color:var(--gray-1000)}
.pf-ch input{accent-color:var(--blue-700);margin-top:2px;flex:none}
.pf-ch .k{font:400 12px var(--mono);color:var(--gray-700);flex:none;width:64px;padding-top:1px}
.pf-ch.rm{color:var(--gray-900)}
.pf-rmgrp{margin:4px 0 0;border-top:1px solid var(--gray-300)}
.pf-rmgrp summary{cursor:pointer;padding:8px 16px;font-size:12px;color:var(--gray-900);list-style:none}
.pf-rmgrp summary::before{content:"▸  "}.pf-rmgrp[open] summary::before{content:"▾  "}
.pf-rmgrp summary:hover{color:var(--gray-1000)}
.pf-dl{margin:0;padding:4px 16px 8px;list-style:none;font:400 12px/20px var(--mono);color:var(--gray-1000)}
.pf-dl li.add{color:var(--green-700)}.pf-dl li.rm{color:var(--red-700)}
.pf-prog{display:flex;align-items:center;gap:10px;padding:12px 16px;color:var(--gray-900);font-size:12px}
.pf-err{padding:8px 16px;color:var(--red-700);font-size:12px}
.pf-rep{padding:0 16px 8px;color:var(--amber-700);font-size:12px;line-height:18px}
.pf-qa{padding:10px 16px;border-top:1px solid var(--gray-300);display:flex;flex-direction:column;gap:6px}
.ph+.pf-qa{border-top:0}
.pf-qa .q{font-size:12px;color:var(--gray-900);line-height:18px}
.pf-g>div,.pf-form>*{min-width:0}
.pf-g .panel,#history,#settings,#nudges,#ai-models{border-radius:17px;scroll-margin-top:92px}
.pf-g .ph h2,#history h2,#settings h2,#nudges h2,#ai-models h2,#studio h3{font:400 23px/1.2 Georgia,serif;letter-spacing:-.035em;margin:0}
.pf-g .ph .sub,#history .ph .sub,#settings .ph .sub,#nudges .ph .sub,#ai-models .ph .sub{white-space:normal}
.pf-g .panel,#history{overflow-x:auto}
.pf-g .pf-bl li,.pf-qa .q{font-size:13px;line-height:1.5}
.pf-in,.pf-ta,.pf-chipin{border-radius:9px;min-width:0}
.pf-in{min-height:36px}.pf-acts,.pf-dh,.pf-edit{flex-wrap:wrap}
.pf-acts .note,.pf-ch,.pf-dl,.pf-chips .chip{overflow-wrap:anywhere}
.pf-acts .note{color:var(--gray-900)}.pf-acts{padding:16px}
#studio{scroll-margin-top:90px;border-top:1px solid var(--gray-300);margin-top:8px;padding-top:22px}
#studio p{font:400 13px/1.5 var(--sans);color:var(--gray-900);margin:6px 0 16px}
.pf-browse{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:14px}
.pf-browse label{display:flex;flex-direction:row;align-items:center;gap:6px;cursor:pointer}
.pf-browse input{accent-color:var(--blue-700)}
.pf-browse span{margin-left:auto;color:var(--gray-900);font-size:12px}
.pf-palette{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:16px}
.pf-tpl{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(154px,100%),1fr));gap:10px}
.pf-tpl button{text-align:left;border:1px solid var(--gray-300);border-radius:6px;background:transparent;color:var(--gray-1000);padding:8px 10px;cursor:pointer;font:400 12px var(--sans);display:flex;flex-direction:column;gap:2px;min-width:0}
.pf-tpl button:hover{border-color:var(--gray-400);background:var(--gray-100)}
.pf-tpl button{position:relative;padding:12px;gap:10px;min-height:76px;border-radius:13px;overflow-wrap:anywhere;background:var(--bg-100);flex-direction:row;align-items:center}
.pf-tpl button .th{width:34px;height:44px;flex:none;border-radius:4px;border:1px solid var(--gray-300);background:var(--bg-200);color:var(--blue-700);overflow:hidden}
.pf-tpl button .tx{display:flex;flex-direction:column;gap:3px;min-width:0;padding-right:12px}
.pf-tpl button[hidden]{display:none}
.pf-tpl button.on{border-color:var(--green-700);box-shadow:inset 0 0 0 1px var(--green-700);background:color-mix(in srgb,var(--green-700) 8%,var(--bg-200))}
.pf-tpl button.on::after{content:'✓';position:absolute;top:10px;right:10px;font:bold 14px var(--sans);color:var(--green-700)}
.pf-tpl button .n{font:400 16px/1.2 Georgia,serif}.pf-tpl button .m{font:400 12px var(--sans);color:var(--gray-900)}
.pf-swatches{display:flex;flex-wrap:wrap;gap:8px;margin-top:6px;align-items:center}
.pf-sw{width:26px;height:26px;border-radius:50%;border:2px solid var(--bg-200);box-shadow:0 0 0 1px var(--ctl);cursor:pointer;padding:0;transition:transform .1s,box-shadow .1s}
.pf-sw:hover{transform:scale(1.1)}
.pf-sw.on{box-shadow:0 0 0 2px var(--blue-700);transform:scale(1.1)}
#studio .pf-prev{display:block;height:clamp(400px,70vh,820px);border-radius:14px;margin-top:16px;color-scheme:light}#studio .pf-prev[hidden]{display:none}
#studio .pf-preview-title{margin:18px 0 0;font-weight:600;color:var(--green-700)}
@media(hover:none){.pf-bl li .btn{opacity:1}}
@media(max-width:640px){.pf-palette{grid-template-columns:minmax(0,1fr)}.pf-form .half{grid-column:1/-1}.pf-togs{flex-direction:column;align-items:flex-start;gap:6px}.pf-tog{min-height:38px}.pf-chipin .chip{min-height:32px;padding:2px 2px 2px 10px}.pf-chipin .chip button{min-width:32px;min-height:32px}.pf-chipin input{min-height:32px}#settings .btn{min-height:40px}.pf-tpl{grid-template-columns:repeat(2,minmax(0,1fr))}.pf-tpl button{padding:12px 10px}.pf-tpl button .n{font-size:16px}.pf-acts .note{flex-basis:100%}.pf-g .pf-roles{min-width:430px}.pf-g .pf-bl li .btn{opacity:1}}
.pf-chipgroup{grid-column:1/-1;border-top:1px solid var(--gray-300);padding:8px 0}.pf-chipgroup summary{display:flex;justify-content:space-between;gap:10px;cursor:pointer;color:var(--gray-900);font-size:12px}.pf-chipgroup summary span{color:var(--gray-700)}.pf-chipgroup[open] summary{margin-bottom:8px}.pf-chipgroup label{margin:0}.pf-title-hint{grid-column:1/-1;margin:-8px 0 0;color:var(--gray-700);font-size:12px}
@media(max-width:640px){.pf-chipgroup summary{min-height:40px;align-items:center}.pf-chipgroup label{grid-column:1/-1}}
@media(max-width:360px){.pf-tpl{grid-template-columns:1fr}}
.pf-tpl .n{font-weight:500;font-size:13px}.pf-tpl .m{color:var(--gray-700);font:400 12px var(--mono)}
.pf-prev{width:100%;height:420px;border:1px solid var(--gray-300);border-radius:6px;background:#fff;margin-top:8px}
.pf-empty{padding:16px;color:var(--gray-700);font-size:12px}
.ai-route{display:grid;grid-template-columns:minmax(0,1fr) minmax(200px,280px);gap:6px 16px;padding:12px 16px;border-top:1px solid var(--gray-300);align-items:center}
.ai-route .meta{min-width:0}.ai-route .model{font-weight:500}.ai-route .why,.ai-route .rec{font-size:12px;color:var(--gray-700);line-height:1.5;overflow-wrap:anywhere}.ai-route .rec{grid-column:1/-1;color:var(--blue-900)}
.ai-route select{width:100%}
.ai-quick{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:12px 16px;border-top:1px solid var(--gray-300);background:color-mix(in srgb,var(--gray-200) 35%,transparent)}
.ai-quick .ql{font-size:12px;color:var(--gray-900);margin-right:4px}
.ai-provs{padding:12px 16px;border-top:1px solid var(--gray-300);display:flex;flex-direction:column;gap:10px}
.ai-provs-h{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.ai-provs-h h3{margin:0;font-size:13px;font-weight:600;color:var(--gray-1000)}
.ai-prov{display:flex;gap:12px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;padding:10px 12px;border:1px solid var(--gray-300);border-radius:10px;background:var(--bg-100)}
.ai-prov .meta{min-width:0;flex:1}.ai-prov .title{font-weight:500;font-size:13px;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.ai-prov .sub{font:400 12px var(--mono);color:var(--gray-700);margin-top:3px;word-break:break-all}
.ai-prov .acts{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.ai-prov-form{border:1px solid var(--gray-300);border-radius:12px;background:var(--bg-100);padding:14px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px}
.ai-prov-form[hidden]{display:none}
.ai-prov-form .full{grid-column:1/-1}
.ai-prov-form label{display:flex;flex-direction:column;gap:5px;font-size:12px;color:var(--gray-900)}
.ai-prov-form .hint{font-size:12px;color:var(--gray-700);line-height:1.4}
.ai-mwrap{display:flex;gap:6px;align-items:center}.ai-mwrap input{flex:1;min-width:0}
.ai-status{font-size:12px;line-height:1.4;min-height:16px}.ai-status.ok{color:var(--green-700)}.ai-status.err{color:var(--red-700)}
@media(max-width:640px){.ai-route,.ai-prov-form{grid-template-columns:minmax(0,1fr)}}
.pf-more{background:none;border:0;color:var(--gray-700);font:400 12px var(--sans);cursor:pointer;padding:0 4px}
.pf-more:hover{color:var(--gray-1000)}
.pf-chips [hidden]{display:none}
@media (max-width:1100px){.pf-g{grid-template-columns:minmax(0,1fr)}.pf-form{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""


AI_CSS = r"""
#ai-models{border-radius:17px;scroll-margin-top:92px;overflow:visible}
#ai-models .ph{gap:10px}
#ai-models .ph h2{font:400 23px/1.25 Georgia,serif;letter-spacing:-.035em;margin:0}
#ai-models .ph .sub{white-space:normal}
#ai-models .ph .tools{margin-left:auto;display:flex;gap:8px;align-items:center}
#ai-models .pf-in{width:100%;box-sizing:border-box;background:var(--bg-200);border:1px solid var(--ctl);border-radius:9px;color:var(--gray-1000);font:400 13px var(--sans);height:36px;padding:0 10px;min-width:0}
#ai-models .pf-in option{background:var(--bg-200);color:var(--gray-1000)}
#ai-models .pf-in:focus{outline:2px solid var(--blue-700);outline-offset:1px;border-color:var(--blue-700)}
#ai-models .pf-tog{flex-direction:row !important;align-items:center;gap:8px !important;color:var(--gray-1000) !important;font-size:13px !important;min-height:32px;cursor:pointer}
#ai-models .pf-tog input{accent-color:var(--blue-700);width:16px;height:16px}
#ai-models .pf-acts{display:flex;gap:8px;align-items:center;justify-content:flex-end;padding:12px 16px;border-top:1px solid var(--gray-300);flex-wrap:wrap}
#ai-models .pf-acts .note{margin-right:auto;color:var(--gray-700);font-size:12px;overflow-wrap:anywhere}
#ai-models .pf-diff{border-top:1px solid var(--gray-300);background:var(--bg-100);border-radius:0 0 16px 16px}
#ai-models .pf-diff[hidden]{display:none}
#ai-models .pf-dh{display:flex;align-items:center;gap:8px;padding:12px 16px 4px;font-size:13px;font-weight:500;flex-wrap:wrap}
#ai-models .pf-dl{margin:0;padding:4px 16px 10px;list-style:none;font:400 12px/20px var(--mono);color:var(--gray-1000);overflow-wrap:anywhere}
#ai-models .pf-dl li.add{color:var(--green-700)}#ai-models .pf-dl li.rm{color:var(--red-700)}
#ai-models .pf-prog{display:flex;align-items:center;gap:10px;padding:12px 16px;color:var(--gray-900);font-size:12px}
.ai-quick{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:12px 16px;border-top:1px solid var(--gray-300);background:var(--bg-100)}
.ai-quick .ql{font-size:12px;font-weight:500;color:var(--gray-700);margin-right:4px}
.ai-qbtn{display:inline-flex;align-items:center;gap:6px;min-height:30px;padding:0 11px;border-radius:9px;border:1px solid var(--gray-300);background:var(--bg-200);color:var(--gray-1000);font:500 12px var(--sans);cursor:pointer;transition:background .12s,border-color .12s}
.ai-qbtn:hover:not(:disabled){background:var(--gray-100);border-color:var(--gray-400)}
.ai-qbtn.on{border-color:var(--blue-700);background:color-mix(in srgb,var(--blue-700) 11%,var(--bg-200));color:var(--blue-900);cursor:default}
.ai-qbtn .dot{width:6px;height:6px;border-radius:50%;background:var(--green-700);flex:none}
.ai-provs{border-top:1px solid var(--gray-300)}
.ai-provs-empty{padding:14px 16px;font-size:13px;color:var(--gray-700)}
.ai-prov{display:flex;gap:14px;align-items:center;justify-content:space-between;flex-wrap:wrap;padding:12px 16px;border-top:1px solid var(--gray-300);transition:background .12s}
.ai-prov:first-child{border-top:0}
.ai-prov:hover{background:color-mix(in srgb,var(--green-700) 5%,transparent)}
.ai-prov .meta{min-width:0;flex:1 1 280px}
.ai-prov .title{font-weight:500;font-size:13px;color:var(--gray-1000);display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.ai-prov .cap{font-size:12px;color:var(--gray-700);font-weight:400}
.ai-prov .sub{font:400 12px/1.45 var(--mono);color:var(--gray-700);margin-top:3px;word-break:break-word}
.ai-prov .acts{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.ai-prov-form{margin:12px 16px;border:1px solid var(--gray-300);border-radius:13px;background:var(--bg-100);padding:16px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px 16px}
.ai-prov-form[hidden]{display:none}
.ai-prov-form .full{grid-column:1/-1}
.ai-prov-form h3{margin:0;font:400 18px/1.2 Georgia,serif;letter-spacing:-.02em;color:var(--gray-1000)}
.ai-prov-form label{display:flex;flex-direction:column;gap:5px;font-size:12px;font-weight:500;color:var(--gray-900)}
.ai-prov-form .hint{font-size:12px;font-weight:400;color:var(--gray-700);line-height:1.45}
.ai-mwrap{display:flex;gap:8px;align-items:center}.ai-mwrap input{flex:1;min-width:0}
.ai-status{font-size:12px;line-height:1.45;min-height:16px;overflow-wrap:anywhere}.ai-status.ok{color:var(--green-700)}.ai-status.err{color:var(--red-700)}
.ai-route{display:grid;grid-template-columns:minmax(0,1fr) minmax(220px,300px);gap:4px 16px;padding:12px 16px;border-top:1px solid var(--gray-300);align-items:center;transition:background .12s}
.ai-route:hover{background:color-mix(in srgb,var(--green-700) 5%,transparent)}
.ai-route .meta{min-width:0}.ai-route .model{font-weight:500;font-size:13px;color:var(--gray-1000)}.ai-route .why,.ai-route .rec{font-size:12px;color:var(--gray-700);line-height:1.5;overflow-wrap:anywhere}
.ai-route .rec{grid-column:1/-1;margin-top:2px}
.ai-route select{width:100%}
.ai-tasks-wrap{border-top:1px solid var(--gray-300)}
.ai-tasks-wrap>summary{display:flex;align-items:center;gap:8px;padding:12px 16px;cursor:pointer;list-style:none;font-size:13px;font-weight:500;color:var(--gray-1000);user-select:none}
.ai-tasks-wrap>summary::-webkit-details-marker{display:none}
.ai-tasks-wrap>summary::before{content:"▸";color:var(--gray-700);font-size:12px;transition:transform .12s}
.ai-tasks-wrap[open]>summary::before{content:"▾"}
.ai-tasks-wrap>summary:hover{background:color-mix(in srgb,var(--green-700) 5%,transparent)}
.ai-tasks-wrap>summary .sub{font-weight:400;font-size:12px;color:var(--gray-700);margin-left:4px;overflow-wrap:anywhere}
@media(max-width:640px){
 .ai-route,.ai-prov-form{grid-template-columns:minmax(0,1fr)}
 .ai-prov-form{margin:10px 12px;padding:12px}
 .ai-qbtn,#ai-models .btn{min-height:36px}
 .ai-mwrap{flex-direction:column;align-items:stretch}
 .ai-mwrap input{flex:none;height:36px}
}
"""


def _strip(s: dict, hist_n: int) -> str:
    upd = ui.ago(s["updated"]) if s["updated"] else "never"
    todo = s["todo"] + s["unverified"]
    cells = [
        ("CV facts", f"{s['n_roles']} roles", f"{len(s['skills'])} skills · {len(s['certs'])} certs"),
        ("Last updated", upd, (f"{s['age_days']} days old" if s["age_days"] is not None else "no CV facts yet")),
        ("To check", str(todo), f"{s['todo']} TODO · {s['unverified']} unverified"),
        ("History", f"{hist_n} saves", "every change can be undone"),
    ]
    return '<div class="strip">' + "".join(
        f'<div class="st"><span class="l">{e(l)}</span><span class="v">{e(v)}</span><span class="s">{e(x)}</span></div>'
        for l, v, x in cells) + "</div>"


def _nudges(ns: list) -> str:
    if not ns:
        return ""
    rows = []
    for n in ns:
        chip = {"warn": "c-amber", "suggest": "c-blue"}.get(n["level"], "c-gray")
        word = {"warn": "Check", "suggest": "Suggestion"}.get(n["level"], "Note")
        act = ""
        if n.get("action") == "upload":
            act = f'<button class="btn sm" data-upload>{e(n["action_label"])}</button>'
        elif n.get("action") == "edit":
            act = f'<a class="btn sm" href="#cv">{e(n["action_label"])}</a>'
        elif n.get("action") == "patch":
            act = f'<button class="btn sm" data-nudge="{e(n["id"])}">{e(n["action_label"])}</button>'
        rows.append(f'<div class="alert" style="height:auto;min-height:44px"><span class="chip {chip}"><i></i>{word}</span>'
                    f'<span class="aw" style="white-space:normal;padding:10px 0">{e(n["text"])}</span><span class="aa">{act}</span></div>')
    return (f'<section class="panel" id="nudges"><div class="ph"><h2>Suggestions</h2><span class="sub">'
            f'{len(ns)} - nothing changes until you confirm</span></div>{"".join(rows)}'
            f'<div class="pf-diff" id="nudgediff" hidden></div></section>')


def _cv_card(s: dict, content: dict) -> str:
    if not s["exists"]:
        body = ('<div class="pf-empty">No CV facts yet. Upload your CV - it is read by your AI (or the '
                'rule-based importer), checked line by line against the file, and shown to you before anything is saved.</div>')
    else:
        exp = profile._primary(content)
        var = next((k for k in profile.VARIANTS if (content.get("variants") or {}).get(k, {}).get("experience")), "dream")
        trs = []
        for start, end in profile._role_rows(exp):
            r = exp[start]
            bl = "".join(
                f'<li data-path="variants.{var}.experience.{i}.1"><span class="tx">{e(exp[i][1])}</span>'
                f'{EDIT_BTN}</li>'
                for i in range(start + 1, end) if exp[i] and exp[i][0] == "bullet")
            trs.append(f'<tr><td><ul class="pf-bl" style="margin:0"><li data-path="variants.{var}.experience.{start}.1" style="color:var(--gray-1000);font-size:13px">'
                       f'<span class="tx" style="font-weight:500">{e(r[1])}</span>{EDIT_BTN}</li></ul>'
                       f'<div class="sub2">{e(r[2] if len(r) > 2 else "")}</div><ul class="pf-bl">{bl}</ul></td>'
                       f'<td class="d">{e(r[3] if len(r) > 3 else "")}</td></tr>')
        roles = (f'<table class="t pf-roles"><thead><tr><th>Role</th><th>Dates</th></tr></thead><tbody>{"".join(trs)}</tbody></table>'
                 if trs else '<div class="pf-empty">No roles found in your CV facts.</div>')
        sk = [f'<span class="chip c-gray"{" hidden" if i >= 24 else ""}>{e(x)}</span>' for i, x in enumerate(s["skills"])]
        if len(sk) > 24:
            sk.append(f'<button type="button" class="pf-more" data-more>+{len(sk) - 24} more</button>')

        skills = "".join(sk) or '<span class="dimmer">none yet</span>'
        certs = " · ".join(e(x) for x in s["certs"]) or '<span class="dimmer">none</span>'
        edu = " · ".join(e(x) for x in s["education"]) or '<span class="dimmer">none</span>'
        body = (f'<div class="pf-sec"><div class="pf-lab">Name and contact</div>'
                f'<ul class="pf-bl"><li data-path="name" style="color:var(--gray-1000);font-size:13px"><span class="tx" style="font-weight:500">{e(s["name"])}</span>{EDIT_BTN}</li>'
                f'<li data-path="contact"><span class="tx pf-contact">{e(profile.SEP.join(s["contact"]))}</span>{EDIT_BTN}</li></ul></div>'
                f'{roles}'
                f'<div class="pf-sec"><div class="pf-lab">Skills</div><div class="pf-chips">{skills}</div></div>'
                f'<div class="pf-sec"><div class="pf-lab">Certificates</div><div class="dim" style="font-size:12px">{certs}</div></div>'
                f'<div class="pf-sec"><div class="pf-lab">Education</div><div class="dim" style="font-size:12px">{edu}</div></div>')
    return (f'<section class="panel" id="cv"><div class="ph"><h2>Your CV</h2><span class="sub">the facts every tailored CV is built from</span>'
            f'<div class="tools"><input type="file" id="cvfile" accept=".pdf,.docx,.txt" hidden>'
            f'<button class="btn sm" data-upload>{ICON_UP}Upload a new CV</button></div></div>'
            f'<div class="pf-diff" id="cvdiff" hidden></div>{body}</section>')


def _interview_card(qa: list) -> str:
    if qa:
        items = "".join(
            f'<div class="pf-qa"><div class="q">{e(x["q"])}</div>'
            f'<textarea class="pf-ta" data-q="{e(x["q"])}" rows="1">{e(x["a"])}</textarea></div>' for x in qa)
    else:
        items = ('<div class="pf-empty">You haven\'t answered the questions yet. They tell Legwork what you want, '
                 'what you won\'t do and your pay - things a CV can\'t.</div>')
    return (f'<section class="panel" id="want"><div class="ph"><h2>What you want</h2><span class="sub">your interview answers</span>'
            f'<div class="tools"><button class="btn sm" data-retake>Re-take the questions</button></div></div>'
            f'<div id="qalist">{items}</div>'
            f'<div class="pf-acts"><span class="note">Change an answer, then preview what it changes.</span>'
            f'<button class="btn sm" data-remap {"" if qa else "disabled"}>Preview changes</button></div>'
            f'<div class="pf-diff" id="ivdiff" hidden></div></section>')


def _chips_input(name: str, items: list, placeholder: str) -> str:
    chips = "".join(f'<span class="chip" data-v="{e(x)}">{e(x)}<button type="button" aria-label="Remove {e(x)}">&times;</button></span>'
                    for x in items)
    return f'<div class="pf-chipin" data-chips="{name}">{chips}<input placeholder="{e(placeholder)}" aria-label="{e(placeholder)}"></div>'


def _tpl_thumb(t: dict) -> str:
    """Crisp miniature A4 wireframe SVG matching each template's visual silhouette."""
    n = (t.get("name") or "").lower()
    if n == "sidebar" or (t.get("structure") == "sidebar" and n != "creative"):
        inner = '<rect x="0" y="0" width="11" height="44" fill="currentColor" opacity=".82"/><rect x="14" y="5" width="16" height="3" rx="1" fill="currentColor"/><rect x="14" y="11" width="16" height="1.5" fill="currentColor" opacity=".28"/><rect x="14" y="16" width="16" height="1.5" fill="currentColor" opacity=".22"/><rect x="14" y="21" width="14" height="1.5" fill="currentColor" opacity=".22"/><rect x="14" y="28" width="16" height="1.5" fill="currentColor" opacity=".22"/>'
    elif n == "creative":
        inner = '<rect x="22" y="4" width="10" height="36" rx="2" fill="currentColor" opacity=".18"/><rect x="3" y="5" width="16" height="3.5" rx="1" fill="currentColor"/><rect x="3" y="12" width="16" height="1.5" fill="currentColor" opacity=".28"/><rect x="3" y="18" width="15" height="1.5" fill="currentColor" opacity=".22"/><rect x="3" y="25" width="16" height="1.5" fill="currentColor" opacity=".22"/>'
    elif n == "band":
        inner = '<rect x="0" y="0" width="34" height="12" fill="currentColor" opacity=".88"/><rect x="4" y="4" width="16" height="2.5" rx="1" fill="#fff"/><rect x="4" y="16" width="12" height="1.8" fill="currentColor" opacity=".7"/><rect x="4" y="21" width="26" height="1.5" fill="currentColor" opacity=".24"/><rect x="4" y="26" width="24" height="1.5" fill="currentColor" opacity=".24"/><rect x="4" y="33" width="26" height="1.5" fill="currentColor" opacity=".24"/>'
    elif n == "executive":
        inner = '<rect x="9" y="5" width="16" height="2.8" rx="1" fill="currentColor"/><line x1="4" y1="11.5" x2="30" y2="11.5" stroke="currentColor" stroke-width="1.2"/><line x1="4" y1="13.2" x2="30" y2="13.2" stroke="currentColor" stroke-width=".5"/><line x1="4" y1="18" x2="11" y2="18" stroke="currentColor" stroke-width=".6" opacity=".45"/><rect x="13" y="17" width="8" height="2" rx=".8" fill="currentColor" opacity=".75"/><line x1="23" y1="18" x2="30" y2="18" stroke="currentColor" stroke-width=".6" opacity=".45"/><rect x="4" y="23" width="26" height="1.5" fill="currentColor" opacity=".24"/><rect x="4" y="28" width="24" height="1.5" fill="currentColor" opacity=".24"/>'
    elif n == "modern":
        inner = '<rect x="4" y="5" width="2.2" height="8" rx=".8" fill="currentColor"/><rect x="8.5" y="5" width="18" height="3" rx="1" fill="currentColor"/><rect x="8.5" y="10" width="12" height="1.6" fill="currentColor" opacity=".45"/><rect x="4" y="17" width="4" height="4" rx=".8" fill="currentColor"/><rect x="10" y="18" width="14" height="1.8" fill="currentColor" opacity=".6"/><rect x="4" y="24" width="26" height="1.5" fill="currentColor" opacity=".24"/><rect x="4" y="29" width="22" height="1.5" fill="currentColor" opacity=".24"/>'
    elif n == "split":
        inner = '<rect x="4" y="5" width="14" height="3" rx="1" fill="currentColor"/><line x1="21" y1="5" x2="21" y2="12" stroke="currentColor" stroke-width=".7" opacity=".45"/><rect x="23" y="5.5" width="7" height="1.3" fill="currentColor" opacity=".4"/><rect x="23" y="8.5" width="7" height="1.3" fill="currentColor" opacity=".4"/><line x1="4" y1="14" x2="30" y2="14" stroke="currentColor" stroke-width="1"/><rect x="4" y="18" width="26" height="3" rx="1" fill="currentColor" opacity=".15"/><rect x="4" y="24" width="24" height="1.5" fill="currentColor" opacity=".24"/><rect x="4" y="29" width="26" height="1.5" fill="currentColor" opacity=".24"/>'
    elif n == "timeline":
        inner = '<rect x="4" y="5" width="18" height="2.8" rx="1" fill="currentColor"/><line x1="12" y1="13" x2="12" y2="39" stroke="currentColor" stroke-width=".9" opacity=".45"/><circle cx="12" cy="17" r="2" fill="currentColor"/><circle cx="12" cy="28" r="2" fill="currentColor"/><rect x="16" y="16" width="14" height="1.6" fill="currentColor" opacity=".32"/><rect x="16" y="20" width="12" height="1.4" fill="currentColor" opacity=".2"/><rect x="16" y="27" width="14" height="1.6" fill="currentColor" opacity=".32"/>'
    else:
        inner = '<rect x="4" y="5" width="18" height="3" rx="1" fill="currentColor"/><line x1="4" y1="11.5" x2="30" y2="11.5" stroke="currentColor" stroke-width="1"/><rect x="4" y="15" width="26" height="5" rx="1" fill="currentColor" opacity=".1"/><rect x="4" y="23" width="11" height="1.6" fill="currentColor" opacity=".7"/><rect x="4" y="27" width="26" height="1.5" fill="currentColor" opacity=".24"/><rect x="4" y="32" width="24" height="1.5" fill="currentColor" opacity=".24"/>'
    return f'<svg class="th" viewBox="0 0 34 44" aria-hidden="true">{inner}</svg>'


def _template_picker(sv: dict, tpls) -> str:
    if tpls is None:
        return ('<div class="pf-empty" style="padding:0">CV templates are coming soon - your CVs use the standard '
                'ATS-friendly layout meanwhile.</div>')
    if not tpls:
        return '<div class="pf-empty" style="padding:0">No CV templates installed.</div>'
    btns = "".join(
        f'<button type="button" data-tpl="{e(t["name"])}" class="{"on" if t["name"] == sv["cv_template"] else ""}">'
        f'{_tpl_thumb(t)}<span class="tx"><span class="n">{e(t["label"] or t["name"])}</span>'
        f'<span class="m">{"ATS-safe" if t["ats_safe"] else "designed"}{" · photo" if t["photo"] else ""}</span></span></button>'
        for t in tpls)
    return (f'<div class="pf-browse"><label>Show <select class="pf-in" id="tplfilter" aria-label="Filter templates">'
            f'<option value="all">All templates</option><option value="ats_safe">ATS-safe</option>'
            f'<option value="photo">Photo layouts</option></select></label>'
            f'<span id="tplcount" aria-live="polite">{len(tpls)} templates</span></div>'
            f'<div class="pf-tpl">{btns}</div>'
            f'<div class="pf-palette"><label>Colour scheme<select class="pf-in" name="cv_palette" id="palette"></select>'
            f'<div class="pf-swatches" id="pal-swatches" role="group" aria-label="Colour swatches"></div></label>'
            f'<label style="flex:1">Photo (optional, file path)<input class="pf-in" name="cv_photo" value="{e(sv["cv_photo"])}" placeholder="off - recommended in the UK"></label></div>'
            f'<input type="hidden" name="cv_template" value="{e(sv["cv_template"])}">')


def _settings_card(sv: dict) -> str:
    return (f'<section class="panel" id="settings"><div class="ph"><h2>Quick settings</h2><span class="sub">pay, commute, titles and filters used by sweeps</span></div>'
            f'<form class="pf-form" id="setform" autocomplete="off">'
            f'<div class="pf-sec-lbl">Pay &amp; location</div>'
            f'<label>Pay floor (£/year)<input class="pf-in num" name="floor" inputmode="numeric" value="{e(sv["floor"] or "")}"></label>'
            f'<label>Pay target (£/year)<input class="pf-in num" name="target" inputmode="numeric" value="{e(sv["target"] or "")}"></label>'
            f'<label>Home town<input class="pf-in" name="town" value="{e(sv["town"])}"></label>'
            f'<label>Search radius (miles)<input class="pf-in num" name="radius" inputmode="numeric" value="{e(sv["radius"] or "")}"></label>'
            f'<div class="pf-togs">'
            f'<label class="pf-tog"><input type="checkbox" name="remote_ok" {"checked" if sv["remote_ok"] else ""}>Open to remote roles</label>'
            f'<label class="pf-tog"><input type="checkbox" name="hybrid_ok" {"checked" if sv["hybrid_ok"] else ""}>Open to hybrid roles</label>'
            f'</div>'
            f'<div class="pf-sec-lbl sep">Titles &amp; filters</div>'
            f'<p class="hint pf-title-hint">Main titles are your first-choice roles; stop-gap titles are alternatives while you search.</p>'
            f'<details class="pf-chipgroup"><summary>Main job titles <span>{len(sv["main_titles"])}</span></summary>'
            f'<label class="half">{_chips_input("main_titles", sv["main_titles"], "add a title, press Enter")}</label></details>'
            f'<details class="pf-chipgroup"><summary>Stop-gap job titles <span>{len(sv["stopgap_titles"])}</span></summary>'
            f'<label class="half">{_chips_input("stopgap_titles", sv["stopgap_titles"], "add a title, press Enter")}</label></details>'
            f'<details class="pf-chipgroup"><summary>Blocked titles and phrases <span>{len(sv["title_exclude"])}</span></summary>'
            f'<label class="full">Never show me these jobs{_chips_input("title_exclude", sv["title_exclude"], "add a blocked title or phrase, press Enter")}'
            '<span class="hint">Plain title words or phrases only (2-40 characters; no regex). The preview counts roles hidden on your current board.</span></label></details>'
            f'<details class="pf-chipgroup"><summary>Employers to avoid <span>{len(sv["employer_exclude"])}</span></summary>'
            f'<label class="half">{_chips_input("employer_exclude", sv["employer_exclude"], "add an employer, press Enter")}</label></details>'
            f'<details class="pf-chipgroup"><summary>Sectors and words to avoid <span>{len(sv["sector_exclude"])}</span></summary>'
            f'<label class="half">{_chips_input("sector_exclude", sv["sector_exclude"], "e.g. betting, press Enter")}</label></details>'
            f'</form><div class="pf-acts"><span class="note" id="seterr"></span>'
            f'<button class="btn sm" data-setprev>Preview changes</button></div>'
            f'<div class="pf-diff" id="setdiff" hidden></div></section>')


def _spec_json(spec) -> str:
    return json.dumps(spec, ensure_ascii=False, separators=(",", ":"))


def _ai_card(prefs: dict) -> str:
    from . import ai_routing
    try:
        tools = ai_routing.ai_detect.detect(check_versions=False)
    except TypeError:
        tools = ai_routing.ai_detect.detect()
    rows = ai_routing.routing_table(prefs, tools=tools)
    opts = ai_routing.options(prefs, tools=tools)
    saved_provs = ai_routing.configured_providers(prefs)
    default, default_why = ai_routing.resolve("default", prefs, tools=tools)
    default_ident = ai_routing.spec_identity(default)
    no_ai_value = _spec_json("rules")

    def render_task_options(current_spec) -> str:
        is_def = current_spec in (None, "", "default")
        cur_ident = None if is_def else ai_routing.spec_identity(current_spec)
        parts = [f'<option value="default"{" selected" if is_def else ""}>Use default</option>']
        matched = is_def
        for spec, label in opts:
            sel = not is_def and ai_routing.spec_identity(spec) == cur_ident
            if sel:
                matched = True
            parts.append(f'<option value="{e(_spec_json(spec))}"{" selected" if sel else ""}>{e(label)}</option>')
        sel_none = not is_def and cur_ident in ("rules", "template")
        if sel_none:
            matched = True
        parts.append(f'<option value="{e(no_ai_value)}"{" selected" if sel_none else ""}>No AI</option>')
        if not matched and current_spec not in (None, "", "default"):
            parts.append(f'<option value="{e(_spec_json(current_spec))}" selected>'
                         f'{e(ai_routing.provider_name(current_spec))}</option>')
        return "".join(parts)

    task_rows = []
    task_cfg = (prefs.get("ai") or {}).get("tasks") or {}
    for row in rows:
        current = task_cfg.get(row["task"], "default")
        rendered_options = render_task_options(current)
        recommendation = ('<div class="rec">' + e(row["recommended"]) + '</div>') if row["recommended"] else ""
        task_rows.append(
            f'<div class="ai-route" data-ai-task="{e(row["task"])}"><div class="meta">'
            f'<div class="model">{e(row["label"])}: {e(row["model"])}</div>'
            f'<div class="why">{e(row["why"])}</div></div>'
            f'<select class="pf-in ai-choice" aria-label="AI for {e(row["label"])}">{rendered_options}</select>'
            f'{recommendation}</div>')

    default_options = [f'<option value="{e(no_ai_value)}"{" selected" if default_ident in ("rules", "template") else ""}>No AI</option>']
    for spec, label in opts:
        sel = ai_routing.spec_identity(spec) == default_ident
        default_options.append(f'<option value="{e(_spec_json(spec))}"{" selected" if sel else ""}>{e(label)}</option>')

    # Quick-switch pills: detected CLI workers + saved gateways/APIs
    quick_btns = []
    seen_q = set()
    for spec, label in opts:
        ident = ai_routing.spec_identity(spec)
        if ident in seen_q:
            continue
        if isinstance(spec, dict) or spec in ("claude", "codex", "gemini", "antigravity"):
            seen_q.add(ident)
            active = ident == default_ident
            cls = "ai-qbtn on" if active else "ai-qbtn"
            dot_html = '<span class="dot"></span>' if active else ""
            current = ' disabled aria-current="true"' if active else ""
            quick_btns.append(f'<button type="button" class="{cls}" data-aiquick="{e(_spec_json(spec))}"'
                              f'{current}>{dot_html}{e(label)}</button>')
    quick_html = (f'<div class="ai-quick" id="ai-quick"><span class="ql">Quick switch default</span>'
                  f'{"".join(quick_btns)}</div>') if quick_btns else ""

    # Saved custom providers list (Automations quiet aesthetic: dots for healthy, amber chip only for missing key)
    prov_cards = []
    for idx, pspec in enumerate(saved_provs):
        caps = ai_routing.spec_capabilities(pspec)
        kst = ai_routing.env_key_status(pspec["api_key_env"])
        if kst["set"]:
            key_badge = (f'<span class="quiet"><span class="dot" style="background:var(--green-700)"></span>'
                         f'{e(pspec["api_key_env"])} set</span>')
        else:
            key_badge = f'<span class="chip c-amber"><i></i>{e(pspec["api_key_env"])} missing</span>'
        cap_badge = (f'<span class="chip c-green"><i></i>{e(caps["summary"])}</span>'
                     if caps["chrome_handoff"] else f'<span class="cap">{e(caps["summary"])}</span>')
        is_def = ai_routing.spec_identity(pspec) == default_ident
        def_btn = ('<span class="quiet"><span class="dot" style="background:var(--green-700)"></span>Active default</span>'
                   if is_def else
                   f'<button type="button" class="btn sm" data-aiquick="{e(_spec_json(pspec))}">Use as default</button>')
        prov_cards.append(
            f'<div class="ai-prov" data-aiprov-idx="{idx}"><div class="meta">'
            f'<div class="title"><span>{e(ai_routing.provider_name(pspec))}</span>'
            f'{cap_badge}{key_badge}</div>'
            f'<div class="sub">{e(pspec["model"])} · {e(pspec["base_url"])}</div>'
            f'<div class="ai-status" data-aiprov-msg="{idx}"></div></div>'
            f'<div class="acts">'
            f'<button type="button" class="btn sm" data-aiprov-test="{idx}">Test</button>'
            f'{def_btn}'
            f'<button type="button" class="btn sm" data-aiprov-edit="{idx}">Edit</button>'
            f'<button type="button" class="btn sm ghost" data-aiprov-del="{idx}">Remove</button>'
            f'</div></div>')
    if not prov_cards:
        prov_cards.append('<div class="ai-provs-empty">No custom API models or gateways saved yet. '
                          'Use <b>+ Add model / API</b> above to switch off Claude Max whenever your quota runs out.</div>')

    preset_opts = ['<option value="">Choose a preset (optional)…</option>'] + [
        f'<option value="{e(pr["id"])}">{e(pr["name"])}</option>' for pr in ai_routing.PRESETS]
    ai_meta = json.dumps({"presets": list(ai_routing.PRESETS), "providers": saved_provs},
                         ensure_ascii=False).replace("<", r"\u003c")

    prov_form = (
        '<div class="ai-prov-form" id="ai-prov-form" hidden>'
        '<input type="hidden" id="aip-idx" value="">'
        '<div class="full"><h3 id="aip-heading">Add a model or API</h3></div>'
        f'<label class="full">Preset<select class="pf-in" id="aip-preset">{"".join(preset_opts)}</select>'
        '<span class="hint" id="aip-note">Pick a preset to fill the URL and key variable, or enter any OpenAI / Anthropic-compatible endpoint.</span></label>'
        '<label>Provider type<select class="pf-in" id="aip-type">'
        '<option value="claude-gateway">Claude gateway (all tasks + Chrome apply)</option>'
        '<option value="openai-compat">OpenAI-compatible API (reads, cover letters, prep, chat)</option>'
        '</select><span class="hint">Choose Claude gateway to keep Chrome form-filling working when Claude Max runs out.</span></label>'
        '<label>Display name (optional)<input class="pf-in" id="aip-label" maxlength="60" placeholder="e.g. Experiential · gpt-6-luna"></label>'
        '<label>Base URL<input class="pf-in" id="aip-url" placeholder="https://api.experientiallabs.ai">'
        '<span class="hint">Claude gateways usually omit /v1; OpenAI-compatible APIs usually end in /v1.</span></label>'
        '<label>Model ID<div class="ai-mwrap"><input class="pf-in" id="aip-model" list="ai-models-dl" placeholder="e.g. gpt-6-luna or gpt-4o">'
        '<button type="button" class="btn sm" id="aip-fetch">Fetch models</button></div>'
        '<datalist id="ai-models-dl"></datalist></label>'
        '<label>API key env variable<input class="pf-in" id="aip-env" placeholder="EXPLABS_API_KEY">'
        '<span class="hint">Stored in preferences.json by variable name only — never the secret itself.</span></label>'
        '<label>API key value (optional)<input class="pf-in" id="aip-key" type="password" autocomplete="new-password" placeholder="Leave blank if already set">'
        '<span class="hint">If entered, saved in your private local credential store (never written to preferences.json).</span></label>'
        '<label class="pf-tog full"><input type="checkbox" id="aip-setdef">Also set as my default AI</label>'
        '<div class="full" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">'
        '<button type="button" class="btn sm" id="aip-test">Test connection</button>'
        '<button type="button" class="btn sm primary" id="aip-save">Save model</button>'
        '<button type="button" class="btn sm ghost" data-aiprov-cancel>Cancel</button>'
        '<span class="ai-status" id="aip-status" role="status"></span></div>'
        '</div>')

    custom_tasks = [r["label"] for r in rows if task_cfg.get(r["task"]) not in (None, "", "default")]
    if custom_tasks:
        summary_note = f'{len(custom_tasks)} custom ({", ".join(custom_tasks[:3])}{"…" if len(custom_tasks) > 3 else ""}), {len(rows) - len(custom_tasks)} using default'
    else:
        summary_note = f'all {len(rows)} tasks follow default'

    return (f'<section class="panel" id="ai-models"><div class="ph"><h2>AI &amp; models</h2>'
            f'<span class="sub">add APIs or gateways and switch any time Claude runs out</span>'
            f'<div class="tools"><button type="button" class="btn sm" data-aiprov-add>+ Add model / API</button></div></div>'
            f'{quick_html}'
            f'<div class="ai-provs" id="ai-providers">{"".join(prov_cards)}{prov_form}</div>'
            f'<div class="ai-route"><div class="meta"><div class="model">Default: {e(ai_routing.provider_name(default))}</div>'
            f'<div class="why">{e(default_why)}</div></div>'
            f'<select class="pf-in" id="ai-default" aria-label="Default AI">{"".join(default_options)}</select></div>'
            f'<details class="ai-tasks-wrap"><summary>Per-task routing<span class="sub">{e(summary_note)}</span></summary>'
            f'{"".join(task_rows)}</details>'
            f'<div class="pf-acts"><span class="note" id="aierr"></span>'
            f'<button type="button" class="btn sm" data-aiprev>Review AI changes</button></div>'
            f'<div class="pf-diff" id="aidiff" hidden></div>'
            f'<script type="application/json" id="ai-meta">{ai_meta}</script></section>')


def ai_card(prefs: dict) -> str:
    """Public AI & models management panel (rendered on Automations)."""
    return _ai_card(prefs)


def _history_card(hist: list) -> str:
    if not hist:
        rows = '<tr><td colspan="3" class="dimmer" style="height:40px">No saves yet - the first change you confirm will appear here.</td></tr>'
    else:
        rows = "".join(
            f'<tr style="--fade:{max(0.7, 1 - i * 0.07):.2f}"><td class="mono num">{e(ui.when(h["at"]))}</td>'
            f'<td class="trunc" style="max-width:520px">{e(h["reason"] or "-")}</td>'
            f'<td class="r"><button class="btn xs ghost" data-restore="{e(h["ts"])}">Restore</button></td></tr>'
            for i, h in enumerate(hist))
    return (f'<section class="panel" id="history"><div class="ph"><h2>History</h2>'
            f'<span class="sub">last {profile.HISTORY_KEEP} saves · the state just before each change</span></div>'
            f'<table class="t dense jobs"><thead><tr><th style="width:160px">Saved</th><th>What changed next</th>'
            f'<th class="r"></th></tr></thead><tbody>{rows}</tbody></table>'
            f'<div class="pf-diff" id="histdiff" hidden></div></section>')


def build(prefs=None, stats=None) -> tuple[str, str]:
    content = profile.load_content()
    s = profile.summary(content)
    prefs = prefs if prefs is not None else profile.load_prefs()
    sv = profile.settings_view(prefs)
    hist = profile.history()
    ns = profile.nudges(prefs, content, stats)
    qa = profile.interview_answers()
    body = (f'<style>{CSS}</style>'
            f'<div class="head"><div><h1>Profile</h1><p class="lede">Keep your CV facts, what you want and your search '
            f'settings current. Nothing changes until you confirm, and every save can be undone.</p></div>'
            f'<div style="display:flex;gap:8px;flex-wrap:wrap"><a class="btn sm primary" href="/cv-studio">CV Studio</a>'
            f'<a class="btn sm" href="/automations#ai-models">AI &amp; models →</a>'
            f'<a class="btn sm" href="#settings">Search settings</a><a class="btn sm" href="#history">History</a>'
            f'<a class="btn sm" href="/stories" title="STAR stories for interview answers">Story bank</a></div></div>'
            f'{_strip(s, len(hist))}{_nudges(ns)}'
            f'<div class="pf-g"><div>{_cv_card(s, content)}</div><div>{_interview_card(qa)}</div></div>'
            f'{_settings_card(sv)}{_history_card(hist)}')
    return body, COMMON_JS + PROFILE_JS + SETTINGS_JS + HISTORY_JS


def build_studio(prefs=None) -> tuple[str, str]:
    sv = profile.settings_view(prefs if prefs is not None else profile.load_prefs())
    templates = profile.templates()
    try:
        from . import cv_render
        pal_hex = {k: v.get("accent", "#1c3664") for k, v in cv_render.palettes().items()}
    except Exception:
        pal_hex = {}
    data = {'templates': templates or [], 'palette': sv['cv_palette'], 'palHex': pal_hex}
    blob = json.dumps(data, ensure_ascii=False).replace('<', r'\u003c')
    body = (f'<style>{CSS}{STUDIO_CSS}</style>'
            '<div class="head"><div><h1>CV Studio</h1>'
            '<p class="lede">Choose a layout and colour scheme for your tailored CVs.</p></div>'
            '<a class="btn" href="/profile#cv">Edit CV facts →</a></div>'
            '<div id="cv-workspace"><section class="panel"><div class="ph"><h2>Layout &amp; style</h2></div>'
            '<form id="setform" autocomplete="off">'
            f'{_template_picker(sv, templates)}</form>'
            '<div class="pf-acts"><span class="note" id="seterr" role="status"></span>'
            '<button class="btn primary" data-setprev>Review changes</button></div>'
            '<div class="pf-diff" id="setdiff" hidden></div></section>'
            '<section class="panel canvas"><div class="ph"><h2>Preview</h2>'
            '<span class="sub" id="tplheading" aria-live="polite"></span></div>'
            '<details class="pf-preview-details"><summary>Open CV preview</summary>'
            '<p id="tplhint">Select a layout to see your CV.</p>'
            '<iframe class="pf-prev" id="tplprev" title="Template preview" sandbox="" hidden></iframe></details>'
            '<div class="pf-acts" style="justify-content:flex-start"><span class="note">PDF uses this exact visual layout · Word (.docx) uses an editable ATS-safe version.</span></div>'
            '</section></div>'
            f'<script type="application/json" id="pfdata">{blob}</script>')
    return body, COMMON_JS + SETTINGS_JS + STUDIO_JS


STUDIO_CSS = '''
#cv-workspace{display:grid;grid-template-columns:minmax(280px, 40%) minmax(0,1fr);align-items:start;gap:22px}
#cv-workspace #setform{padding:18px}#cv-workspace .pf-palette{grid-template-columns:1fr}
#cv-workspace .pf-palette label{display:grid;gap:6px;color:var(--gray-900);font-size:13px}
#cv-workspace .canvas{position:sticky;top:16px}#cv-workspace .pf-prev{display:block;width:100%;height:76vh;margin:0;border:0;transition:opacity .15s}
#cv-workspace .pf-prev[hidden]{display:none}#tplhint{padding:24px;text-align:center;color:var(--gray-700)}
.pf-preview-details>summary{cursor:pointer;color:var(--gray-700);font-size:12px;padding:8px 16px}
@container jhmain (max-width:740px){#cv-workspace{grid-template-columns:minmax(0,1fr)}#cv-workspace .canvas{position:static;order:1}#cv-workspace .pf-prev{height:42vh;max-height:380px}}
'''


COMMON_JS = r"""
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function pact(action,payload,button=null){return actionRequest('/profile/action',Object.assign({action},payload||{}),{'Content-Type':'application/json','X-Legwork':'1'},button)}
function show(id,html){const b=document.getElementById(id);b.innerHTML=html;b.hidden=!html;if(html)b.scrollIntoView({block:'nearest'})}
function difflist(lines){if(!lines||!lines.length)return '<div class="pf-prog">No changes.</div>';
 return '<ul class="pf-dl">'+lines.map(l=>{const c=l.startsWith('+')?'add':l.startsWith('-')?'rm':'';return `<li class="${c}">${esc(l)}</li>`}).join('')+'</ul>'}
function confirmBar(id,label,attr){return `<div class="pf-acts"><span class="note">Saved changes can be undone from History.</span>
 <button class="btn sm" data-cancel="${id}">Cancel</button><button class="btn sm primary" ${attr}>${esc(label)}</button></div>`}
document.addEventListener('click',e=>{const c=e.target.closest('[data-cancel]');if(c)show(c.dataset.cancel,'')});
async function poll(job,box,step){for(;;){await new Promise(r=>setTimeout(r,900));
 const j=await fetch('/profile/job/'+job,{cache:'no-store'}).then(r=>r.json()).catch(()=>({state:'failed',error:'lost connection'}));
 if(j.state==='running'){show(box,`<div class="pf-prog"><span class="dot pulse" style="background:var(--blue-900)"></span>${esc(j.step||step)}</div>`);continue}
 return j}}
"""

PROFILE_JS = r"""
// ---- CV upload -> diff -> apply selected
const fileIn=document.getElementById('cvfile');
document.querySelectorAll('[data-upload]').forEach(b=>b.addEventListener('click',()=>fileIn.click()));
fileIn.addEventListener('change',async()=>{const f=fileIn.files[0];if(!f)return;
 if(f.size>5*1024*1024){toast('That file is over 5 MB');return}
 show('cvdiff','<div class="pf-prog"><span class="dot pulse" style="background:var(--blue-900)"></span>Uploading…</div>');
 const fd=new FormData();fd.append('cv',f,f.name);
 const r=await fetch('/profile/upload',{method:'POST',headers:{'X-Legwork':'1'},body:fd}).then(r=>r.json()).catch(()=>({ok:false,error:'upload failed'}));
 fileIn.value='';if(!r.ok){show('cvdiff',`<div class="pf-err">${esc(r.error)}</div>`);return}
 const j=await poll(r.job,'cvdiff','Reading your CV…');
 if(j.state!=='done'){show('cvdiff',`<div class="pf-err">Couldn't read that CV: ${esc(j.error)}</div>`);return}
 const res=j.result,ch=res.changes||[];
 let h=`<div class="pf-dh">Changes from ${esc(res.file)}<span class="sub">read with ${esc(res.method)} · additions ticked, removals unticked</span></div>`;
 if(res.error)h+=`<div class="pf-rep">AI read failed (${esc(res.error)}) - used the rule-based importer instead.</div>`;
 if(res.report&&res.report.length)h+=`<div class="pf-rep">Not found in the file, so left out: ${res.report.slice(0,8).map(esc).join(' · ')}</div>`;
 if(!ch.length)h+='<div class="pf-prog">Your CV facts already match this file - nothing to change.</div>'+confirmBar('cvdiff','Close','data-cancel="cvdiff"');
 else{const row=c=>`<label class="pf-ch ${c.kind.endsWith('remove')?'rm':''}"><input type="checkbox" value="${esc(c.id)}" ${c.default?'checked':''}><span>${esc(c.label)}</span></label>`;
  const adds=ch.filter(c=>!c.kind.endsWith('remove')),rms=ch.filter(c=>c.kind.endsWith('remove'));
  h+=adds.length?adds.map(row).join(''):'<div class="pf-prog">Nothing new in this file.</div>';
  if(rms.length)h+=`<details class="pf-rmgrp"><summary>${rms.length} thing(s) in your current CV aren't in this file - kept unless you tick them</summary>${rms.map(row).join('')}</details>`;
  h+=confirmBar('cvdiff','Apply selected',`data-applycv="${esc(r.job)}"`)}
 show('cvdiff',h)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-applycv]');if(!b)return;
 const sel=[...document.querySelectorAll('#cvdiff input[type=checkbox]:checked')].map(x=>x.value);
 b.disabled=true;const r=await pact('apply_cv',{job:b.dataset.applycv,selected:sel},b);
 if(!r.ok){toast(r.error||'Could not save');b.disabled=false;return}toast(`Saved ${r.applied} change(s)`);setTimeout(()=>location.reload(),600)});
document.addEventListener('click',e=>{const b=e.target.closest('[data-more]');if(!b)return;
 b.parentElement.querySelectorAll('[hidden]').forEach(c=>c.hidden=false);b.remove()});
// ---- inline edit of one line
document.addEventListener('click',e=>{const b=e.target.closest('[data-edit]');if(!b)return;const li=b.closest('[data-path]');
 const tx=li.querySelector('.tx');const old=tx.textContent;
 li.innerHTML=`<div class="pf-edit"><input class="pf-in" value="${esc(old)}"><button class="btn xs" data-x>Cancel</button><button class="btn xs primary" data-s>Save</button></div>`;
 const inp=li.querySelector('input');inp.focus();
 li.querySelector('[data-x]').onclick=()=>location.reload();
 li.querySelector('[data-s]').onclick=async()=>{const r=await pact('edit',{path:li.dataset.path,value:inp.value},li.querySelector('[data-s]'));
  if(!r.ok){toast(r.error||'Not saved');return}toast('Saved');setTimeout(()=>location.reload(),400)}});
// ---- interview answers -> remap -> confirm
function answers(){return [...document.querySelectorAll('#qalist textarea')].map(t=>({q:t.dataset.q,a:t.value}))}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-remap]');if(!b)return;b.disabled=true;
 const r=await pact('remap',{answers:answers()},b);b.disabled=false;if(!r.ok){toast(r.error);return}
 const j=await poll(r.job,'ivdiff','Working out what your answers change…');
 if(j.state!=='done'){show('ivdiff',`<div class="pf-err">${esc(j.error)}</div>`);return}
 const res=j.result;let h=`<div class="pf-dh">What your answers change<span class="sub">mapped with ${esc(res.method)}</span></div>`;
 if(res.note)h+=`<div class="pf-rep">${esc(res.note)}</div>`;
 h+=difflist(res.diff)+confirmBar('ivdiff',res.diff.length?'Save answers and changes':'Save answers',`data-saveiv="${esc(r.job)}"`);show('ivdiff',h)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-saveiv]');if(!b)return;b.disabled=true;
 const r=await pact('save_remap',{job:b.dataset.saveiv},b);if(!r.ok){toast(r.error);b.disabled=false;return}toast('Saved');setTimeout(()=>location.reload(),500)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-retake]');if(!b)return;b.disabled=true;
 const r=await pact('questions',{},b);b.disabled=false;if(!r.ok){toast(r.error);return}
 const j=await poll(r.job,'ivdiff','Writing questions for you…');show('ivdiff','');
 if(j.state!=='done'){toast(j.error||'Could not get questions');return}
 document.getElementById('qalist').innerHTML=j.result.questions.map(q=>`<div class="pf-qa"><div class="q">${esc(q)}</div><textarea class="pf-ta" data-q="${esc(q)}" rows="1"></textarea></div>`).join('');
 document.querySelectorAll('#qalist .pf-ta').forEach(t=>t.addEventListener('input',()=>grow(t)));
 document.querySelector('[data-remap]').disabled=false;toast(`${j.result.questions.length} questions from ${j.result.method}`)});
const grow=t=>{t.style.height='32px';t.style.height=Math.max(32,t.scrollHeight+2)+'px'};
document.querySelectorAll('.pf-ta').forEach(t=>{grow(t);t.addEventListener('input',()=>grow(t))});
// ---- quick settings
document.querySelectorAll('[data-chips]').forEach(box=>{const inp=box.querySelector('input');
 const add=v=>{v=v.trim();if(!v)return;if([...box.querySelectorAll('.chip')].some(c=>c.dataset.v.toLowerCase()===v.toLowerCase()))return;
  const c=document.createElement('span');c.className='chip';c.dataset.v=v;c.innerHTML=`${esc(v)}<button type="button" aria-label="Remove ${esc(v)}">&times;</button>`;box.insertBefore(c,inp)};
 inp.addEventListener('keydown',ev=>{if(ev.key==='Enter'||ev.key===','){ev.preventDefault();add(inp.value);inp.value=''}
  else if(ev.key==='Backspace'&&!inp.value){const cs=box.querySelectorAll('.chip');if(cs.length)cs[cs.length-1].remove()}});
 inp.addEventListener('blur',()=>{add(inp.value);inp.value=''});
 box.addEventListener('click',ev=>{const x=ev.target.closest('.chip button');if(x)x.parentElement.remove();else inp.focus()})});
"""

AI_JS = r"""
(()=>{
 const aiDefault=document.getElementById('ai-default');if(!aiDefault)return;
 const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 async function pact(action,payload,button=null){return actionRequest('/profile/action',Object.assign({action},payload||{}),{'Content-Type':'application/json','X-Legwork':'1'},button)}
 function show(id,html){const b=document.getElementById(id);if(!b)return;b.innerHTML=html;b.hidden=!html;if(html)b.scrollIntoView({block:'nearest'})}
 function difflist(lines){if(!lines||!lines.length)return '<div class="pf-prog">No changes.</div>';
  return '<ul class="pf-dl">'+lines.map(l=>{const c=l.startsWith('+')?'add':l.startsWith('-')?'rm':'';return `<li class="${c}">${esc(l)}</li>`}).join('')+'</ul>'}
 function confirmBar(id,label,attr){return `<div class="pf-acts"><span class="note">Saved changes can be undone from Profile → History.</span>
  <button type="button" class="btn sm" data-aidiff-cancel="${id}">Cancel</button><button type="button" class="btn sm primary" ${attr}>${esc(label)}</button></div>`}
 document.addEventListener('click',e=>{const c=e.target.closest('[data-aidiff-cancel]');if(c)show(c.dataset.aidiffCancel,'')});
 const parseSpec=v=>{try{return JSON.parse(v)}catch(err){return v}};
 const readRouting=()=>{const out={default:parseSpec(aiDefault.value),tasks:{}};
  document.querySelectorAll('[data-ai-task]').forEach(r=>{const v=r.querySelector('select').value;out.tasks[r.dataset.aiTask]=v==='default'?'default':parseSpec(v)});return out};
 const previewAi=async()=>{const r=await pact('ai_preview',{routing:readRouting()});document.getElementById('aierr').textContent=(r.errors||[]).join(' · ');
  if(!r.ok){show('aidiff','');return}show('aidiff','<div class="pf-dh">Proposed AI routing changes</div>'+difflist(r.diff)+
  (r.diff.length?confirmBar('aidiff','Save AI routing','data-aisave'):''))};
 document.addEventListener('click',async e=>{const b=e.target.closest('[data-aiprev]');if(!b)return;await previewAi()});
 document.addEventListener('click',async e=>{const b=e.target.closest('[data-aisave]');if(!b)return;b.disabled=true;
  const r=await pact('ai_save',{routing:readRouting()},b);if(!r.ok){toast((r.errors||[r.error]).join(' · '));b.disabled=false;return}
  toast('AI routing saved');setTimeout(()=>location.reload(),500)});
 document.addEventListener('click',async e=>{const b=e.target.closest('[data-aiquick]');if(!b||b.disabled)return;
  b.disabled=true;const chosen=parseSpec(b.dataset.aiquick);
  const r=await pact('ai_save',{routing:{default:chosen}},b);
  if(!r.ok){toast((r.errors||[r.error]).join(' · ')||'Could not switch');b.disabled=false;return}
  toast('Default AI switched to '+b.textContent.trim());setTimeout(()=>location.reload(),350)});
 const metaEl=document.getElementById('ai-meta'),provForm=document.getElementById('ai-prov-form');
 if(metaEl&&provForm){
  const AIM=JSON.parse(metaEl.textContent);
  const g=id=>document.getElementById(id);
  const setStatus=(txt,cls)=>{const s=g('aip-status');s.textContent=txt||'';s.className='ai-status'+(cls?' '+cls:'')};
  const readProv=()=>({provider:g('aip-type').value,label:g('aip-label').value.trim(),base_url:g('aip-url').value.trim(),
   model:g('aip-model').value.trim(),api_key_env:g('aip-env').value.trim()});
  const openForm=(idx,spec)=>{g('aip-idx').value=idx==null?'':String(idx);g('aip-preset').value='';
   const hd=g('aip-heading');if(hd)hd.textContent=idx==null?'Add a model or API':'Edit saved model';
   g('aip-type').value=(spec&&spec.provider)||'claude-gateway';g('aip-label').value=(spec&&spec.label)||'';
   g('aip-url').value=(spec&&spec.base_url)||'';g('aip-model').value=(spec&&spec.model)||'';
   g('aip-env').value=(spec&&spec.api_key_env)||'';g('aip-key').value='';g('aip-setdef').checked=false;
   g('aip-note').textContent='Pick a preset to fill the URL and key variable, or enter any OpenAI / Anthropic-compatible endpoint.';
   setStatus('','');provForm.hidden=false;g('aip-url').focus()};
  g('aip-preset').addEventListener('change',()=>{const pr=(AIM.presets||[]).find(x=>x.id===g('aip-preset').value);if(!pr)return;
   g('aip-type').value=pr.provider;g('aip-url').value=pr.base_url;g('aip-model').value=pr.model;
   g('aip-env').value=pr.api_key_env;g('aip-label').value=pr.label;g('aip-note').textContent=pr.note||''});
  document.addEventListener('click',e=>{if(e.target.closest('[data-aiprov-add]'))openForm(null,null);
   else if(e.target.closest('[data-aiprov-cancel]')){provForm.hidden=true;setStatus('','')}
   else{const ed=e.target.closest('[data-aiprov-edit]');if(ed){const i=+ed.dataset.aiprovEdit;openForm(i,(AIM.providers||[])[i])}}});
  g('aip-fetch').addEventListener('click',async()=>{const b=g('aip-fetch');b.disabled=true;setStatus('Fetching models…','');
   const r=await pact('ai_provider_models',{base_url:g('aip-url').value.trim(),api_key_env:g('aip-env').value.trim(),
    provider:g('aip-type').value,api_key:g('aip-key').value.trim()||null},b);b.disabled=false;
   if(!r.ok){setStatus(r.error||'Could not fetch models','err');return}
   const dl=g('ai-models-dl');dl.innerHTML=(r.models||[]).map(m=>`<option value="${esc(m)}"></option>`).join('');
   setStatus((r.models||[]).length?`Found ${r.models.length} model(s) — pick from the Model ID box`:'Endpoint returned no model IDs','ok')});
  g('aip-test').addEventListener('click',async()=>{const b=g('aip-test');b.disabled=true;setStatus('Testing connection…','');
   const r=await pact('ai_provider_test',{provider:readProv(),api_key:g('aip-key').value.trim()||null},b);b.disabled=false;
   if(!r.ok){setStatus(r.error||'Test failed','err');return}
   setStatus(`Connected (${r.ms}ms): ${r.reply||'OK'}`,'ok')});
  g('aip-save').addEventListener('click',async()=>{const b=g('aip-save');b.disabled=true;setStatus('Saving…','');
   const idxVal=g('aip-idx').value;const payload={provider:readProv(),index:idxVal===''?null:+idxVal,
    api_key:g('aip-key').value.trim()||null,set_default:g('aip-setdef').checked};
   const r=await pact('ai_provider_save',payload,b);
   if(!r.ok){setStatus((r.errors||[r.error]).join(' · ')||'Could not save','err');b.disabled=false;return}
   toast('Model saved');setTimeout(()=>location.reload(),450)});
  document.addEventListener('click',async e=>{
   const tb=e.target.closest('[data-aiprov-test]');if(tb){const i=+tb.dataset.aiprovTest,sp=(AIM.providers||[])[i];if(!sp)return;
    const msg=document.querySelector(`[data-aiprov-msg="${i}"]`);tb.disabled=true;
    if(msg){msg.textContent='Testing…';msg.className='ai-status'}
    const r=await pact('ai_provider_test',{provider:sp},tb);tb.disabled=false;
    if(msg){msg.textContent=r.ok?`Connected (${r.ms}ms): ${r.reply||'OK'}`:(r.error||'Test failed');msg.className='ai-status '+(r.ok?'ok':'err')}return}
   const db=e.target.closest('[data-aiprov-del]');if(db){const i=+db.dataset.aiprovDel;
    if(!confirm('Remove this saved model from Legwork? (You can restore it from Profile → History.)'))return;
    db.disabled=true;const r=await pact('ai_provider_delete',{index:i},db);
    if(!r.ok){toast(r.error||'Could not remove');db.disabled=false;return}
    toast('Model removed');setTimeout(()=>location.reload(),450)}});
 }
})();
"""

SETTINGS_JS = r"""
document.getElementById('setform').addEventListener('submit',e=>e.preventDefault());
function form(){const f=document.getElementById('setform');const o={};
 f.querySelectorAll('input.pf-in,select.pf-in,input[type=hidden]').forEach(i=>{if(i.name)o[i.name]=i.value});
 f.querySelectorAll('input[type=checkbox]').forEach(i=>o[i.name]=i.checked);
 f.querySelectorAll('[data-chips]').forEach(b=>o[b.dataset.chips]=[...b.querySelectorAll('.chip')].map(c=>c.dataset.v));return o}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-setprev]');if(!b)return;
 const r=await pact('settings_preview',{form:form()});document.getElementById('seterr').textContent=(r.errors||[]).join(' · ');
 if(!r.ok){show('setdiff','');return}
 show('setdiff','<div class="pf-dh">Proposed changes</div>'+difflist(r.diff)+(r.diff.length?confirmBar('setdiff','Save settings','data-setsave'):''))});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-setsave]');if(!b)return;b.disabled=true;
 const r=await pact('settings_save',{form:form()},b);if(!r.ok){toast((r.errors||[r.error]).join(' · '));b.disabled=false;return}
 toast('Settings saved');setTimeout(()=>location.reload(),500)});
"""

STUDIO_JS = r"""
const PF=JSON.parse(document.getElementById('pfdata').textContent);
// template picker (only when cv_render is installed)
(function(){const pal=document.getElementById('palette');if(!pal)return;const hid=document.querySelector('input[name=cv_template]');
 const sw=document.getElementById('pal-swatches');
 const renderSwatches=(list)=>{if(!sw)return;
  sw.innerHTML=(list||[]).map(p=>{const c=(PF.palHex&&PF.palHex[p])||'#1c3664';const on=(pal.value||list[0])===p;
   return `<button type="button" class="pf-sw${on?' on':''}" data-sw="${esc(p)}" style="background:${esc(c)}" title="${esc(p)}" aria-label="Colour ${esc(p)}" aria-pressed="${on}"></button>`}).join('');
  sw.querySelectorAll('[data-sw]').forEach(b=>b.addEventListener('click',()=>{pal.value=b.dataset.sw;PF.palette=b.dataset.sw;renderSwatches(list);prev()}));
 };
 const fill=name=>{const t=PF.templates.find(x=>x.name===name);const list=(t&&t.palettes)||[];
  pal.innerHTML='<option value="">default</option>'+list.map(p=>`<option ${p===PF.palette?'selected':''}>${esc(p)}</option>`).join('');
  renderSwatches(list);
 };
 const filter=document.getElementById('tplfilter');
 const buttons=[...document.querySelectorAll('[data-tpl]')];
 const update=()=>{
  for(const b of buttons){const t=PF.templates.find(x=>x.name===b.dataset.tpl);
   b.hidden=filter.value!=='all'&&!t?.[filter.value];
   b.classList.toggle('on',b.dataset.tpl===hid.value);
   b.setAttribute('aria-pressed',String(b.dataset.tpl===hid.value))}
  document.getElementById('tplcount').textContent=`${buttons.filter(b=>!b.hidden).length} of ${buttons.length} templates`;
  const current=PF.templates.find(t=>t.name===hid.value);
  const pName=pal.value||(current&&current.palettes&&current.palettes[0])||'';
  document.getElementById('tplheading').textContent=current?`${current.label||current.name}${pName?' · '+pName:''}`:'';
 };
 filter.addEventListener('change',update);
 if(!hid.value&&buttons.length){hid.value=(PF.templates.find(t=>t.name==='modern')||PF.templates[0]).name}
 update();
 const injectCsp=(html)=>{const tag='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\' data:; img-src data: blob:; font-src data:">';
  return html.includes('<head>')?html.replace('<head>','<head>'+tag):tag+html};
 let previewRequest;
 const prev=async()=>{update();const f=document.getElementById('tplprev');previewRequest?.abort();
  if(!hid.value){f.hidden=true;return}
  f.style.opacity='.45';previewRequest=new AbortController();const {signal}=previewRequest;
  try{const res=await fetch('/profile/template-preview?t='+encodeURIComponent(hid.value)+'&p='+encodeURIComponent(pal.value),{signal,cache:'no-store'});
   if(!res.ok)throw Error('Preview unavailable');const html=await res.text();if(signal.aborted)return;
   document.getElementById('tplhint').hidden=true;
   const details=document.querySelector('.pf-preview-details');if(details&&innerWidth>=640&&!details.dataset.autoOpened){details.open=true;details.dataset.autoOpened='1'}
   f.hidden=false;f.srcdoc=injectCsp(html);f.style.opacity='1';
  }catch(err){if(!signal.aborted){f.style.opacity='1';document.getElementById('tplheading').textContent='Preview unavailable. Try another layout.'}}};
 fill(hid.value);if(hid.value)prev();
 document.querySelectorAll('[data-tpl]').forEach(b=>b.addEventListener('click',()=>{
  hid.value=b.dataset.tpl;fill(b.dataset.tpl);prev()}));
 pal.addEventListener('change',()=>{PF.palette=pal.value;const t=PF.templates.find(x=>x.name===hid.value);renderSwatches((t&&t.palettes)||[]);prev()})})();
"""

HISTORY_JS = r"""
// ---- nudges
document.addEventListener('click',async e=>{const b=e.target.closest('[data-nudge]');if(!b)return;
 const r=await pact('nudge_preview',{id:b.dataset.nudge});if(!r.ok){toast(r.error);return}
 show('nudgediff','<div class="pf-dh">Proposed changes</div>'+difflist(r.diff)+(r.diff.length?confirmBar('nudgediff','Apply suggestion',`data-nudgesave="${esc(b.dataset.nudge)}"`):''))});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-nudgesave]');if(!b)return;b.disabled=true;
 const r=await pact('nudge_save',{id:b.dataset.nudgesave},b);if(!r.ok){toast(r.error);b.disabled=false;return}toast('Applied');setTimeout(()=>location.reload(),500)});
// ---- history restore
document.addEventListener('click',async e=>{const b=e.target.closest('[data-restore]');if(!b)return;
 const r=await pact('restore_preview',{ts:b.dataset.restore});if(!r.ok){toast(r.error);return}
 let h=`<div class="pf-dh">Restore the state saved ${esc(r.when)}<span class="sub">your current state is saved first, so this can be undone too</span></div>`;
 if(r.settings.length)h+='<div class="pf-lab" style="padding:4px 16px 0">Settings</div>'+difflist(r.settings);
 if(r.cv.length)h+='<div class="pf-lab" style="padding:4px 16px 0">CV facts</div>'+difflist(r.cv);
 if(r.interview)h+='<div class="pf-prog">Interview answers will change back too.</div>';
 if(r.stories)h+='<div class="pf-prog">Story bank will change back too.</div>';
 if(r.absent?.length)h+='<div class="pf-prog">Files not present in this save will be removed: '+r.absent.map(esc).join(', ')+'</div>';
 if(!r.settings.length&&!r.cv.length&&!r.interview&&!r.stories&&!r.absent?.length)h+='<div class="pf-prog">That save matches what you have now.</div>';
 h+=confirmBar('histdiff','Restore',`data-restoreok="${esc(b.dataset.restore)}"`);show('histdiff',h)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-restoreok]');if(!b)return;b.disabled=true;
 const r=await pact('restore',{ts:b.dataset.restoreok},b);if(!r.ok){toast(r.error);b.disabled=false;return}toast('Restored');setTimeout(()=>location.reload(),500)});
"""


# ------------------------------------------------------------------ actions (POST /profile/action, /profile/upload)
def public_job(j: dict | None) -> dict:
    """A background job as the page sees it (private payloads - keys starting '_' - stay on the server)."""
    if not j:
        return {"state": "failed", "error": "unknown or expired job"}
    out = {k: v for k, v in j.items() if k != "result"}
    res = j.get("result")
    out["result"] = {k: v for k, v in res.items() if not k.startswith("_")} if isinstance(res, dict) else res
    return out


def _upload_job(path, progress):
    res = profile.parse_cv_job(path, progress, provider_factory=PROVIDER)
    res["_new_content"] = res.pop("new_content")
    return res


def _remap_job(qa, progress):
    from . import interview
    fixed_qs = [q for _, q in interview.FIXED]
    provider = PROVIDER()
    note = ""
    if provider is None and any(x["q"] and x["q"] not in fixed_qs for x in qa):
        # rule mapping works by position on the standard questions only - don't guess
        note = ("No AI is available to read answers to custom questions, so settings were not changed. "
                "Re-take the questions to get the standard set, or connect an AI.")
        prefs = profile.load_prefs()
        return {"diff": [], "method": "no AI", "note": note, "_qa": qa, "_patch": {}, "_prefs": prefs}
    progress(f"mapping your answers with {provider.name if provider else 'simple rules'}")
    r = profile.remap_preview(qa, provider)
    return {"diff": r["diff"], "method": provider.name if provider else "simple rules", "note": note,
            "_qa": qa, "_patch": r["patch"], "_prefs": r["prefs"]}


def _questions_job(progress):
    from . import interview
    provider = PROVIDER()
    progress(f"writing questions with {provider.name if provider else 'the standard set'}")
    g = None
    content = profile.load_content()
    if content:
        f = profile.facts(content)
        g = {"name": f["name"], "roles": f["roles"], "skills": f["skills"], "certs": f["certs"]}
    qs = interview.questions(provider, g)
    return {"questions": qs, "method": provider.name if provider and qs != [q for _, q in interview.FIXED] else "standard questions"}


PROVIDER = profile.worker_provider   # tests swap this for a fake AI


def handle_upload(filename: str, data: bytes) -> tuple[int, dict]:
    try:
        path = profile.store_upload(filename, data)
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    return 200, {"ok": True, "job": profile.start_job("cv", _upload_job, path)}


def handle_action(data: dict) -> tuple[int, dict]:
    a = (data or {}).get("action")
    try:
        if a == "apply_cv":
            j = profile.job_get(str(data.get("job", "")))
            if not j or j.get("state") != "done" or j.get("kind") != "cv":
                return 400, {"ok": False, "error": "that CV read has expired - upload it again"}
            res = j["result"]
            new = profile.apply_changes(profile.load_content(), res["changes"], data.get("selected") or [])
            if not data.get("selected"):
                return 200, {"ok": True, "applied": 0}
            profile.save_content(new, f"CV updated from {res['file']} ({len(data['selected'])} change(s))")
            return 200, {"ok": True, "applied": len(data["selected"])}
        if a == "edit":
            new = profile.edit_everywhere(profile.load_content(), str(data.get("path", "")), data.get("value"))
            profile.save_content(new, f"edited {data.get('path')}")
            return 200, {"ok": True}
        if a == "remap":
            qa = profile.clean_answers(data.get("answers"))
            if not any(x["a"] for x in qa):
                return 400, {"ok": False, "error": "answer at least one question first"}
            return 200, {"ok": True, "job": profile.start_job("remap", _remap_job, qa)}
        if a == "save_remap":
            j = profile.job_get(str(data.get("job", "")))
            if not j or j.get("state") != "done" or j.get("kind") != "remap":
                return 400, {"ok": False, "error": "that preview has expired - preview again"}
            r = j["result"]
            profile.save_interview(r["_qa"], r["_patch"], r["method"], r["_prefs"] if r["diff"] else None)
            return 200, {"ok": True}
        if a == "questions":
            return 200, {"ok": True, "job": profile.start_job("questions", _questions_job)}
        if a == "commute_save":
            import copy
            old = profile.load_prefs()
            new = copy.deepcopy(old)
            f = data.get("form") if isinstance(data.get("form"), dict) else {}
            loc = new.setdefault("location", {})
            errs = []
            town = str(f.get("search_town") or "").strip()
            if town:
                loc["search_town"] = town
            try:
                rad = int(f.get("search_radius_miles", loc.get("search_radius_miles") or 25))
                if not (5 <= rad <= 150):
                    errs.append("radius must be between 5 and 150 miles")
                else:
                    loc["search_radius_miles"] = rad
            except (TypeError, ValueError):
                errs.append("radius must be a whole number")
            if isinstance(f.get("commutable"), list):
                cleaned = []
                for x in f["commutable"]:
                    s = str(x or "").strip().lower()
                    if s and s not in cleaned:
                        cleaned.append(s[:80])
                if town and town.lower() not in cleaned:
                    cleaned.insert(0, town.lower())
                loc["commutable"] = cleaned[:80]
            if isinstance(f.get("commutable_postcodes"), list):
                pcs = []
                for x in f["commutable_postcodes"]:
                    p = re.sub(r"[^A-Za-z]", "", str(x or "")).upper()
                    if 1 <= len(p) <= 2 and p not in pcs:
                        pcs.append(p)
                loc["commutable_postcodes"] = pcs[:30]
            for k in ("commute_check", "remote_ok", "hybrid_ok", "relocate"):
                if k in f:
                    loc[k] = bool(f[k])
            if errs:
                return 400, {"ok": False, "errors": errs, "error": "; ".join(errs)}
            diff = profile.settings_diff(old, new)
            if diff or old.get("location") != new.get("location"):
                profile.save_prefs(new, f"commute zone: {town or 'updated'} ({loc.get('search_radius_miles', 25)} mi)")
            return 200, {"ok": True, "saved": True}
        if a in ("title_block_preview", "title_block_save"):
            old = profile.load_prefs()
            phrase = profile._clean_title_block(str(data.get("phrase") or ""))
            current = list((old.get("scoring") or {}).get("title_exclude") or [])
            if phrase not in [str(item).lower() for item in current]:
                current.append(phrase)
            new, errs = profile.apply_settings(old, {"title_exclude": current})
            if errs:
                return 400, {"ok": False, "errors": errs, "error": "; ".join(errs)}
            from . import db as dbmod
            c = dbmod.init_db()
            try:
                count = profile.title_block_preview(new, current, conn=c)["would_hide"]
            finally:
                c.close()
            diff = profile.settings_diff(old, new)
            if a == "title_block_save":
                if diff:
                    profile.save_prefs(new, "title block: " + phrase)
                    from . import rescore_db
                    rc = rescore_db.conn()
                    try:
                        rescore_db.rescore(rc)
                    finally:
                        rc.close()
                return 200, {"ok": True, "saved": bool(diff), "phrase": phrase, "would_hide": count}
            return 200, {"ok": True, "diff": diff, "phrase": phrase, "would_hide": count}
        if a in ("settings_preview", "settings_save"):
            old = profile.load_prefs()
            new, errs = profile.apply_settings(old, data.get("form") or {})
            if errs:
                return 200 if a == "settings_preview" else 400, {"ok": False, "errors": errs}
            diff = profile.settings_diff(old, new)
            preview_count = 0
            if "title_exclude" in (data.get("form") or {}):
                from . import db as dbmod
                c = dbmod.init_db()
                try:
                    blocked = (new.get("scoring") or {}).get("title_exclude") or []
                    preview_count = profile.title_block_preview(new, blocked, conn=c)["would_hide"] if blocked else 0
                finally:
                    c.close()
            if a == "settings_save":
                if diff:
                    profile.save_prefs(new, "quick settings: " + "; ".join(diff)[:150])
                    if "title_exclude" in (data.get("form") or {}):
                        from . import rescore_db
                        rc = rescore_db.conn()
                        try:
                            rescore_db.rescore(rc)
                        finally:
                            rc.close()
                return 200, {"ok": True, "saved": bool(diff), "would_hide": preview_count}
            return 200, {"ok": True, "diff": diff, "errors": [], "would_hide": preview_count}
        if a in ("ai_preview", "ai_save"):
            routing = data.get("routing") if isinstance(data.get("routing"), dict) else {}
            old = profile.load_prefs()
            task_updates = routing.get("tasks") if "tasks" in routing else None
            new, errs = profile.apply_ai_routing(old, routing.get("default"), task_updates)
            if errs:
                return 200 if a == "ai_preview" else 400, {"ok": False, "errors": errs}
            diff = profile.settings_diff(old, new)
            if a == "ai_save":
                if diff:
                    profile.save_prefs(new, "AI routing: " + "; ".join(diff)[:150])
                return 200, {"ok": True, "saved": bool(diff)}
            return 200, {"ok": True, "diff": diff, "errors": []}
        if a == "ai_provider_save":
            from . import ai_routing
            spec = data.get("provider")
            idx = data.get("index")
            if idx is not None and not isinstance(idx, int):
                return 400, {"ok": False, "error": "bad provider index"}
            old = profile.load_prefs()
            new, errs = ai_routing.upsert_provider(old, spec, index=idx, set_default=bool(data.get("set_default")))
            if errs:
                return 400, {"ok": False, "errors": errs, "error": "; ".join(errs)}
            key_saved = None
            raw_key = data.get("api_key")
            if raw_key and str(raw_key).strip():
                norm_spec = ai_routing.validate_spec(spec)
                key_saved = ai_routing.save_env_key(norm_spec["api_key_env"], str(raw_key))
                if not key_saved.get("persisted"):
                    return 200, {"ok": False, "error": "API key could not be saved to the platform credential store; no changes were made."}
            diff = profile.settings_diff(old, new)
            if diff:
                norm_spec = ai_routing.validate_spec(spec)
                profile.save_prefs(new, f"AI model saved: {ai_routing.provider_name(norm_spec)}")
            return 200, {"ok": True, "saved": bool(diff), "key_saved": key_saved}
        if a == "ai_provider_delete":
            from . import ai_routing
            idx = data.get("index")
            if not isinstance(idx, int):
                return 400, {"ok": False, "error": "bad provider index"}
            old = profile.load_prefs()
            new, errs = ai_routing.delete_provider(old, idx)
            if errs:
                return 400, {"ok": False, "error": "; ".join(errs)}
            diff = profile.settings_diff(old, new)
            if diff:
                profile.save_prefs(new, "AI model removed")
            return 200, {"ok": True, "saved": bool(diff)}
        if a == "ai_provider_test":
            from . import ai_routing
            res = ai_routing.test_provider(data.get("provider"), api_key_override=data.get("api_key"))
            return 200, res
        if a == "ai_provider_models":
            from . import ai_routing
            res = ai_routing.list_models(
                data.get("base_url") or "",
                data.get("api_key_env") or "OPENAI_API_KEY",
                provider=str(data.get("provider") or "openai-compat"),
                api_key_override=data.get("api_key"),
            )
            return 200, res
        if a == "ai_env_save":
            from . import ai_routing
            res = ai_routing.save_env_key(str(data.get("env") or ""), str(data.get("value") or ""))
            if not res.get("persisted"):
                return 200, {"ok": False, "error": "API key could not be saved to the platform credential store."}
            return 200, res
        if a == "imap_test":
            from . import imap_alerts
            old = profile.load_prefs()
            cand, errs = imap_alerts.apply_config(old, data.get("form") or {})
            if errs:
                return 200, {"ok": False, "error": "; ".join(errs)}
            # The saved password is only ever sent to the server it is bound to; any other server needs it
            # re-entered here, and a successful test re-binds it to that server (which lets scans resume).
            bound_host = imap_alerts._saved_password_host(old)
            cand_host = imap_alerts.config(cand)["imap_host"].strip().lower()
            password = str(data.get("password") or "").strip()
            res = imap_alerts.test_connection(cand, password_override=password or None, saved_host=bound_host)
            if res.get("ok") and password and cand_host != bound_host:
                if not imap_alerts.save_password(password, host=cand_host).get("persisted"):
                    return 200, {"ok": False, "error": "Connection succeeded, but the password could not be saved "
                                                       "to your private credential store."}
            return 200, res
        if a == "imap_save":
            from . import imap_alerts
            old = profile.load_prefs()
            form = data.get("form") or {}
            new, errs = imap_alerts.apply_config(old, form)
            if errs:
                return 400, {"ok": False, "errors": errs, "error": "; ".join(errs)}
            pwd_saved = None
            raw_pwd = data.get("password")
            old_host = imap_alerts.config(old)["imap_host"].strip().lower()
            new_host = imap_alerts.config(new)["imap_host"].strip().lower()
            bound_host = imap_alerts._saved_password_host(old)
            if raw_pwd and str(raw_pwd).strip():
                # A changed server is not proven by Save: the new password stays bound to the server it was
                # last tested on until Test succeeds against the new one.
                pwd_saved = imap_alerts.save_password(str(raw_pwd), host=old_host if new_host != old_host
                                                      else new_host)
                if not pwd_saved.get("persisted"):
                    return 200, {"ok": False, "error": "IMAP password could not be saved to your private "
                                                       "credential store."}
            elif new_host != old_host and imap_alerts.password_from_env() and not imap_alerts.password_host():
                # An install from before host binding: pin the existing password to its old server first.
                if not imap_alerts.bind_password_host(bound_host):
                    return 200, {"ok": False, "error": "Could not bind the saved IMAP password to its existing server."}
            diff = profile.settings_diff(old, new)
            if diff:
                profile.save_prefs(new, "Gmail IMAP settings updated")
            return 200, {"ok": True, "saved": bool(diff), "password_saved": pwd_saved}
        if a == "imap_scan_confirmations":
            from . import confirmations
            res = confirmations.scan_imap(days=14, dry_run=bool(data.get("dry_run")), trigger="dashboard")
            return 200, {"ok": True, **res}
        if a in ("nudge_preview", "nudge_save"):
            n = next((x for x in profile.nudges() if x["id"] == data.get("id") and x.get("patch")), None)
            if not n:
                return 400, {"ok": False, "error": "that suggestion no longer applies"}
            old = profile.load_prefs()
            new = profile.apply_nudge(old, n["patch"])
            diff = profile.settings_diff(old, new)
            if a == "nudge_save":
                profile.save_prefs(new, "suggestion: " + n["text"][:120])
                return 200, {"ok": True}
            return 200, {"ok": True, "diff": diff}
        if a == "restore_preview":
            r = profile.restore_preview(str(data.get("ts", "")))
            when = next((ui.when(h["at"]) for h in profile.history() if h["ts"] == r["ts"]), r["ts"])
            return 200, {"ok": True, **r, "when": when}
        if a == "restore":
            safety = profile.restore(str(data.get("ts", "")))
            return 200, {"ok": True, "safety": safety}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    return 400, {"ok": False, "error": "bad action"}
