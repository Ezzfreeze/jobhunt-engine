"""The collapsible "Ask your AI" side panel that ``ui.shell`` adds to every page.

``render(page, ctx) -> (html, css, js)``. Model output is never inserted as HTML: the markdown-lite
renderer builds DOM nodes with ``textContent`` only (paragraphs, lists, **bold**, `code`, and
http(s) links shown as their full URL). Every ``/chat/*`` request carries the per-server-start
token from ``<meta name="jh-token">``; Apply is only sent from a trusted click.
"""
from __future__ import annotations

import json

from .ui import e

AI_MARK = ('<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3.5h10a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H7.5L4.5 14v-2.5H3a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1z"/>'
           '<path d="M5.5 7.5h.01M8 7.5h.01M10.5 7.5h.01" stroke-width="2" stroke-linecap="round"/></svg>')
DOTS = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8h.01M8 8h.01M12.5 8h.01" stroke-width="2.2" stroke-linecap="round"/></svg>'
CLOSE = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>'
SEND = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3.5M4 7.5l4-4 4 4"/></svg>'
STOP = '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="4.5" y="4.5" width="7" height="7" rx="1"/></svg>'

PAGE_CHIPS = {
    "stats": ["What's working so far?"],
}
ALWAYS = [("help", "Help me set up Claude in Chrome"), ("report", "Something's broken – write a bug report")]

CSS = r"""
:root{--chat-w:380px}
.chat [hidden]{display:none!important}
.ph{flex-wrap:wrap;min-height:48px;height:auto}.ph h2,.ph .sub{white-space:nowrap}.ph .tools{flex-wrap:wrap;justify-content:flex-end}
.fbtn{white-space:nowrap}
html[data-chat=open] .app{grid-template-columns:minmax(0,1fr) var(--chat-w)}
html:not([data-chat=open]) .app{grid-template-columns:minmax(0,1fr) 44px}
.chat{position:sticky;top:0;height:100vh;border-left:1px solid var(--gray-300);background:var(--bg-200);min-width:0;z-index:12}
.chat-rail{display:flex;flex-direction:column;align-items:center;padding-top:12px;height:100%}
html[data-chat=open] .chat-rail{display:none}
.chat-tog{position:relative;width:32px;height:32px;display:inline-flex;align-items:center;justify-content:center;border:1px solid var(--gray-300);border-radius:6px;background:transparent;color:var(--gray-900);cursor:pointer;transition:background .15s,color .15s}
.chat-tog:hover{background:var(--gray-100);color:var(--gray-1000)}
.chat-tog:focus-visible,.chat button:focus-visible,.chat textarea:focus-visible,.chat input:focus-visible{outline:2px solid var(--blue-700);outline-offset:2px}
.chat svg{width:16px;height:16px;stroke:currentColor;fill:none;stroke-width:1.5}
.chat-tog .sd{position:absolute;top:-3px;right:-3px;width:6px;height:6px;border-radius:50%;background:var(--gray-500);box-shadow:0 0 0 2px var(--bg-200)}
.chat[data-dot=busy] .sd{background:var(--blue-700);animation:pulse 1.6s ease-in-out infinite}
.chat[data-dot=warn] .sd{background:var(--amber-700)}.chat[data-dot=err] .sd{background:var(--red-700)}
.chat-tip{position:absolute;right:6px;top:56px;width:196px;z-index:2;background:var(--gray-1000);color:#000;font-size:12px;padding:8px 10px;border-radius:6px;line-height:1.4;box-shadow:0 6px 18px #11231e33}
.chat-tip:before{content:'';position:absolute;top:-5px;right:12px;width:10px;height:10px;background:inherit;transform:rotate(45deg);border-radius:2px}
.chat-tip button{border:0;background:none;color:#000;text-decoration:underline;cursor:pointer;padding:4px 6px;font:inherit;margin-left:0;min-height:24px}
.chat-panel{display:none;flex-direction:column;height:100%;position:relative;min-width:0}
html[data-chat=open] .chat-panel{display:flex}
.chat-resize{position:absolute;left:-3px;top:0;bottom:0;width:6px;cursor:col-resize;z-index:2}
.chat-resize:hover,.chat-resize.on{background:var(--blue-700);opacity:.5}
.chat-h{height:56px;flex:none;display:flex;align-items:center;gap:8px;padding:0 8px 0 16px;border-bottom:1px solid var(--gray-300)}
.chat-h h2{font-size:14px;font-weight:500;margin:0;white-space:nowrap}
.chat-h .pv{min-width:0;overflow:hidden;text-overflow:ellipsis}
.chat-h .sp{margin-left:auto;display:flex;gap:4px}
.chat-ib{width:28px;height:28px;display:inline-flex;align-items:center;justify-content:center;border:1px solid transparent;border-radius:6px;background:transparent;color:var(--gray-900);cursor:pointer}
.chat-ib:hover{background:var(--gray-100);color:var(--gray-1000)}
.chat-menu{position:absolute;right:8px;top:52px;width:220px;background:var(--bg-100);border:1px solid var(--gray-300);border-radius:8px;padding:4px;z-index:5}
.chat-menu button{display:block;width:100%;text-align:left;height:32px;padding:0 10px;border:0;border-radius:6px;background:transparent;color:var(--gray-1000);font:400 13px var(--sans);cursor:pointer}
.chat-menu button:hover{background:var(--gray-100)}
.chat-menu hr{border:0;border-top:1px solid var(--gray-300);margin:4px 0}
.chat-bg{flex:none;padding:8px 16px;font-size:12px;color:var(--blue-900);border-bottom:1px solid var(--gray-300)}
.chat-log{flex:1;overflow-y:auto;overflow-x:hidden;padding:16px;display:flex;flex-direction:column;gap:12px;min-height:0}
.cm{max-width:100%;font-size:13px;line-height:1.55;overflow-wrap:anywhere}
.cm.u{align-self:flex-end;max-width:85%;background:var(--gray-100);border:1px solid var(--gray-300);border-radius:8px;padding:8px 12px;white-space:pre-wrap}
.cm.a p{margin:0 0 8px}.cm.a p:last-child{margin-bottom:0}.cm.a ul,.cm.a ol{margin:0 0 8px;padding-left:20px}.cm.a li{margin:2px 0}
.cm.a code{font:400 12px var(--mono);background:var(--gray-200);border-radius:4px;padding:1px 4px}
.cm.a a{color:var(--blue-900);text-decoration:underline;text-underline-offset:2px}
.cm.a b{font-weight:600}
.cm.note{color:var(--gray-700);font-size:12px}
.ct{font:400 12px var(--mono);color:var(--gray-700);display:flex;gap:6px;align-items:center}
.ct.denied{color:var(--amber-700)}
.cn{font-size:12px;color:var(--amber-700);display:flex;gap:8px;align-items:flex-start}
.cn::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor;margin-top:6px;flex:none}
.ce{border:1px solid color-mix(in srgb,var(--red-700) 50%,var(--gray-300));border-radius:8px;padding:10px 12px;font-size:13px}
.ce .tt2{color:var(--red-700);font-weight:500}.ce .hint{color:var(--gray-900);font-size:12px;margin-top:2px}
.ce .row,.cc .row{display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap}
.ce .id{font:400 12px var(--mono);color:var(--gray-700)}
.cc{border:1px solid var(--gray-300);border-radius:8px;background:var(--bg-100);padding:12px;font-size:13px;min-width:0}
.cc h3{font-size:13px;font-weight:500;margin:0 0 2px}
.cc .why{color:var(--gray-900);font-size:12px;margin:0 0 8px}
.cc table{width:100%;border-collapse:collapse;font:400 12px var(--mono);table-layout:fixed}
.cc td{padding:4px 0;border-top:1px solid var(--gray-300);vertical-align:top;overflow-wrap:anywhere}
.cc td:first-child{font-family:var(--sans);color:var(--gray-900);width:42%;padding-right:8px}
.cc s{color:var(--gray-700)}.cc .to{color:var(--gray-1000)}.cc .ar{color:var(--gray-500);padding:0 4px}
.cc .imp{font-size:12px;color:var(--gray-900);margin-top:8px}
.cc .ref{font-size:12px;color:var(--amber-700);margin-top:6px}
.cc .taint{font-size:12px;color:var(--amber-700);background:hsla(39,100%,57%,.09);border-radius:6px;padding:6px 8px;margin-top:8px}
.cc .st2{font-size:12px;color:var(--gray-900);margin-top:8px}
.cc.dead{opacity:.55}
.cc label{display:block;font-size:12px;color:var(--gray-900);margin:8px 0 4px}
.cc textarea,.cc input[type=text]{width:100%;box-sizing:border-box;background:var(--bg-200);border:1px solid var(--gray-300);border-radius:6px;color:var(--gray-1000);font:400 13px var(--sans);padding:6px 8px;resize:vertical}
.cc pre{margin:0;max-height:160px;overflow:auto;background:var(--bg-200);border:1px solid var(--gray-300);border-radius:6px;padding:8px;font:400 11px/1.45 var(--mono);color:var(--gray-900);white-space:pre-wrap;overflow-wrap:anywhere}
.cc details{margin-top:8px}.cc summary{font-size:12px;color:var(--gray-900);cursor:pointer}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.rchip{display:inline-flex;height:22px;align-items:center;padding:0 8px;border-radius:6px;font-size:12px;background:var(--gray-200);color:var(--gray-900)}
.rchip.leak{background:hsla(358,75%,59%,.12);color:var(--red-700)}
button.rchip{border:0;font:inherit;font-size:12px;cursor:pointer}button.rchip.leak:hover{background:hsla(358,75%,59%,.2)}
.cc .foot{font-size:12px;color:var(--gray-700);margin-top:8px}
.chk{list-style:none;margin:6px 0 0;padding:0}.chk li{display:flex;gap:8px;font-size:12px;padding:3px 0;color:var(--gray-900)}
.chk li::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--gray-500);margin-top:6px;flex:none}
.chk li.warn::before{background:var(--amber-700)}.chk li.fail::before{background:var(--red-700)}
.chat-empty{color:var(--gray-900);font-size:13px}
.chat-empty p{margin:0 0 12px}
.sug{display:flex;flex-direction:column;gap:6px}
.sug button{text-align:left;min-height:32px;padding:6px 10px;border:1px solid var(--gray-300);border-radius:6px;background:transparent;color:var(--gray-1000);font:400 13px var(--sans);cursor:pointer;line-height:1.35}
.sug button:hover{background:var(--gray-100);border-color:var(--gray-400)}
.sug button.amb{color:var(--amber-700)}
.chat-status{flex:none;min-height:0;padding:0 16px;font-size:12px;color:var(--gray-900)}
.chat-status:not(:empty){padding:6px 16px}
.chat-status .pulse-d{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--blue-700);margin-right:8px;vertical-align:1px;animation:pulse 1.6s ease-in-out infinite}
.chat-comp{flex:none;border-top:1px solid var(--gray-300);padding:12px 16px}
.ctxchip{display:inline-flex;align-items:center;gap:6px;max-width:100%;height:22px;padding:0 4px 0 8px;margin-bottom:8px;border-radius:6px;background:var(--gray-200);color:var(--gray-900);font-size:12px}
.ctxchip span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ctxchip button{width:18px;height:18px;border:0;background:transparent;color:var(--gray-700);cursor:pointer;padding:0;display:inline-flex;align-items:center;justify-content:center}
.ctxchip svg{width:10px;height:10px}
.chat-box{display:flex;gap:8px;align-items:flex-end;border:1px solid var(--gray-300);border-radius:8px;padding:6px 6px 6px 10px;background:var(--bg-100)}
.chat-box:focus-within{border-color:var(--gray-500)}
.chat-box textarea{flex:1;min-width:0;border:0;outline:none;background:transparent;color:var(--gray-1000);font:400 13px/20px var(--sans);resize:none;max-height:120px;padding:4px 0}
.chat-box textarea::placeholder{color:var(--gray-700)}
.chat-send{width:28px;height:28px;flex:none;border-radius:6px;border:0;background:var(--gray-1000);color:#000;display:inline-flex;align-items:center;justify-content:center;cursor:pointer}
.chat-send[disabled]{background:var(--gray-300);color:var(--gray-700);cursor:default}
.chat-send svg{width:14px;height:14px;stroke-width:1.75}
.chat-cnt{font:400 11px var(--mono);color:var(--gray-700);text-align:right;margin-top:4px}
.chat-cnt.over{color:var(--red-700)}
.chat-foot{font-size:11px;color:var(--gray-700);margin-top:8px;line-height:1.4}
.chat-scrim{display:none}
.kbd{font:400 11px var(--mono);color:var(--gray-700);border:1px solid var(--gray-300);border-radius:4px;padding:0 4px;margin-left:2px}
.askrow{opacity:.0}
table.jobs tbody tr:hover .askrow,.askrow:focus-visible{opacity:1}
table.jobs tr.jh-focus td{background:hsla(212,100%,48%,.08)}
@media (max-width:1599px){ /* docked only when the page keeps >= ~980px; else an overlay drawer */
 html[data-chat=open] .app{grid-template-columns:minmax(0,1fr) 44px}
 html[data-chat=open] .chat-rail{display:flex}
 html[data-chat=open] .chat-panel{position:fixed;top:0;right:0;bottom:0;width:min(var(--chat-w),100vw);background:var(--bg-200);border-left:1px solid var(--gray-300);z-index:31}
 html[data-chat=open] .chat-scrim{display:block;position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:30}
 .chat-resize{display:none}
}
.chat{--ask-accent:#155540;--ask-on:#fffefa;--ask-tint:color-mix(in srgb,var(--green-700) 10%,var(--bg-200));font-family:var(--sans);height:100dvh}
html[data-theme=dark] .chat{--ask-accent:#afe0b6;--ask-on:#102d21}
.chat-h h2{font:400 22px/1.2 Georgia,serif;letter-spacing:-.035em}
.chat-h{height:66px}.chat-h .pv{white-space:nowrap}
.chat-menu,.chat-box,.chat .cc,.chat .ce,.chat-tip{border-radius:14px}
.chat-menu{top:58px;box-shadow:0 10px 32px #11231e22}
.chat-tip,.chat-tip button{color:var(--bg-200)}
.chat-tog,.chat-send:not(:disabled){background:var(--ask-accent);color:var(--ask-on);border-color:transparent;border-radius:11px}
.chat-tog:hover,.chat-send:not(:disabled):hover{filter:brightness(1.12)}
.chat-box{padding:9px 9px 9px 14px}.chat-box:focus-within{border-color:var(--green-700)}
.chat .cm,.chat-empty,.chat-box textarea{font:400 14px/1.6 var(--sans)}
.chat .cm.u{background:var(--ask-tint);border-radius:16px 16px 4px 16px;padding:10px 14px}
.chat .sug{gap:9px}.chat .sug button{padding:11px 13px;border-radius:12px}
.chat .sug button:hover,.chat-menu button:hover{background:var(--ask-tint)}
.chat .chat-comp{padding-bottom:max(16px,env(safe-area-inset-bottom))}
.chat .chat-log{gap:18px;overscroll-behavior:contain}
html[data-chat=open] .chat{z-index:100}
@media (hover:none){.askrow{opacity:1}}
@media (max-width:900px){
 .app,html[data-chat=open] .app,html:not([data-chat=open]) .app{grid-template-columns:minmax(0,1fr)}
 .chat{position:fixed;right:16px;bottom:16px;top:auto;height:auto;border:0;background:transparent}
 .chat-rail{padding:0}
 .chat-tog{width:44px;height:44px;border-radius:22px}
 .chat-tip{display:none}
 html[data-chat=open] .chat-panel{height:100dvh}
}
@media (max-width:640px){
 html[data-chat=open] .chat-panel{left:0;width:100vw;border-left:0}
 .chat-h{padding:0 8px 0 16px}.chat-log,.chat-comp{padding-left:16px;padding-right:16px}
}
@media (prefers-reduced-motion:reduce){.chat[data-dot=busy] .sd,.chat-status .pulse-d{animation:none}}
"""

PREPAINT = r"""<script>(function(){var d=document.documentElement,s=null,w=null;try{s=localStorage.getItem('jh-chat');w=localStorage.getItem('jh-chat-w')}catch(e){}
d.setAttribute('data-chat',s==='open'?'open':'closed');if(w&&+w>=320&&+w<=560)d.style.setProperty('--chat-w',(+w)+'px')})();</script>"""

CLIENTLOG = r"""
(function(){var tok=(document.querySelector('meta[name=jh-token]')||{}).content,sent=0;
function send(m,src,l,c,st){if(!tok||sent>=10)return;sent++;try{fetch('/clientlog',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork-Token':tok},
 body:JSON.stringify({message:String(m||'').slice(0,500),source:String(src||'').split('/').pop().split('?')[0].slice(0,80),line:l||0,col:c||0,stack:String(st||'').slice(0,4000),page:location.pathname})}).catch(function(){})}catch(e){}}
window.addEventListener('error',function(ev){send(ev.message,ev.filename,ev.lineno,ev.colno,ev.error&&ev.error.stack)});
window.addEventListener('unhandledrejection',function(ev){var r=ev.reason||{};send('unhandled rejection: '+(r.message||r),'',0,0,r.stack)});})();
"""


def chips_for(page: str, ctx: dict) -> list[tuple[str, str, str]]:
    """[(kind, label, cls)] for the empty state. kind = ask | help | report."""
    out = []
    if page == "jobs":
        out.append(("ask", "Which 3 jobs should I apply to today?", ""))
        top = ctx.get("top")
        if top:
            out.append(("ask", f"Why is {top['title']} {top.get('likelihood_label', '')}?", ""))
        out += [("ask", "Lower my pay floor", ""), ("ask", "Stop showing warehouse jobs", "")]
    elif page == "stats":
        out.append(("ask", "What's working so far?", ""))
    elif page == "automations":
        for name in (ctx.get("failed") or [])[:1]:
            out.append(("ask", f"Why did the {name} sweep fail?", "amb"))
    out += [("help", ALWAYS[0][1], ""), ("report", ALWAYS[1][1], "")]
    return out


def render(page: str, ctx: dict | None = None) -> tuple[str, str, str]:
    ctx = ctx or {}
    name = ctx.get("ai_name") or "AI"
    cfg = {"page": page or "", "read_only": bool(ctx.get("read_only")), "ai_name": name,
           "chips": [{"kind": k, "label": l, "cls": c} for k, l, c in chips_for(page or "", ctx)]}
    cfg_json = json.dumps(cfg).replace("</", "<\\/")   # outside the f-string: Python < 3.12 forbids backslashes there
    html = f"""<aside class="chat" id="jhchat" role="complementary" aria-label="AI assistant" data-dot="idle">
<div class="chat-rail"><button class="chat-tog" id="jhchat-tog" aria-expanded="false" aria-controls="jhchat-panel" title="Ask {e(name)} (Ctrl+/)">{AI_MARK}<span class="sd"></span></button></div>
<div class="chat-panel" id="jhchat-panel">
 <div class="chat-resize" id="jhchat-rs" title="Drag to resize"></div>
 <header class="chat-h"><h2 id="jhchat-title">Ask {e(name)}</h2><span class="chip c-gray pv" id="jhchat-pv"></span>
  <span class="sp"><button class="chat-ib" id="jhchat-more" aria-haspopup="menu" aria-expanded="false" title="More">{DOTS}</button>
  <button class="chat-ib" id="jhchat-close" title="Close (Esc)">{CLOSE}</button></span></header>
 <div class="chat-menu" id="jhchat-menu" role="menu" hidden>
  <button role="menuitem" data-m="new">New chat</button><button role="menuitem" data-m="switch">Switch AI</button>
  <hr><button role="menuitem" data-m="report">Report a problem</button><button role="menuitem" data-m="doctor">Check my setup</button>
  <hr><button role="menuitem" data-m="clear">Clear history</button><button role="menuitem" data-m="privacy">Privacy</button></div>
 <div class="chat-bg" id="jhchat-bg" hidden></div>
 <div class="chat-log" id="jhchat-log" role="log" aria-live="polite" aria-relevant="additions"></div>
 <div class="chat-status" id="jhchat-st" role="status"></div>
 <form class="chat-comp" id="jhchat-form" autocomplete="off">
  <div class="ctxchip" id="jhchat-ctx" hidden><span></span><button type="button" title="Remove">{CLOSE}</button></div>
  <div class="chat-box"><textarea id="jhchat-in" rows="1" maxlength="4000" placeholder="Ask anything about your search…" aria-label="Message"></textarea>
  <button class="chat-send" id="jhchat-send" type="submit" title="Send (Enter)" disabled>{SEND}</button></div>
  <div class="chat-cnt" id="jhchat-cnt" hidden></div>
  <div class="chat-foot">Your AI can suggest changes. Nothing changes until you press Apply.</div>
 </form>
</div></aside><div class="chat-scrim" id="jhchat-scrim"></div>
<script type="application/json" id="jhchat-cfg">{cfg_json}</script>"""
    return html, CSS, JS.replace("__SEND__", SEND).replace("__STOP__", STOP)


JS = r"""
(function(){
const $=id=>document.getElementById(id),root=document.documentElement,box=$('jhchat');if(!box)return;
const CFG=JSON.parse($('jhchat-cfg').textContent),TOK=(document.querySelector('meta[name=jh-token]')||{}).content||'';
const log=$('jhchat-log'),inp=$('jhchat-in'),sendB=$('jhchat-send'),st=$('jhchat-st'),tog=$('jhchat-tog');
const ls={get:k=>{try{return localStorage.getItem(k)}catch(e){return null}},set:(k,v)=>{try{v==null?localStorage.removeItem(k):localStorage.setItem(k,v)}catch(e){}}};
const ss={get:k=>{try{return sessionStorage.getItem(k)}catch(e){return null}},set:(k,v)=>{try{sessionStorage.setItem(k,v)}catch(e){}}};
let S={conv:ls.get('jh-chat-conv'),turn:null,seq:0,streaming:false,ctx:null,state:null,loaded:false,ctrl:null,last:''};
async function post(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-Legwork-Token':TOK},body:JSON.stringify(body||{})});
 let j={};try{j=await r.json()}catch(e){}j._status=r.status;return j}
window.jhChatPost=post;
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!=null)n.textContent=text;return n}
function btn(label,cls,fn){const b=el('button','btn sm'+(cls?' '+cls:''),label);b.type='button';if(fn)b.addEventListener('click',fn);return b}
function scroll(){log.scrollTop=log.scrollHeight}
function dot(s){box.dataset.dot=s}
// ---------- open / close
function isOpen(){return root.getAttribute('data-chat')==='open'}
// below 1600px the panel is an overlay drawer: a real modal dialog (the page behind is inert)
const mq=window.matchMedia('(max-width:1599px)');
function modal(){const on=isOpen()&&mq.matches,pn=$('jhchat-panel');
 if(on){pn.setAttribute('role','dialog');pn.setAttribute('aria-modal','true');pn.setAttribute('aria-labelledby','jhchat-title')}
 else{pn.removeAttribute('role');pn.removeAttribute('aria-modal');pn.removeAttribute('aria-labelledby')}
 document.querySelectorAll('.app>.side,.app>.main,#jhchat>.chat-rail').forEach(n=>{if(on)n.setAttribute('inert','');else n.removeAttribute('inert')})}
if(mq.addEventListener)mq.addEventListener('change',modal);
function setOpen(o,focus){const was=isOpen();if(o&&!was){const a=document.activeElement;S.opener=a&&a!==document.body&&!box.querySelector('.chat-panel').contains(a)?a:null}
 root.setAttribute('data-chat',o?'open':'closed');ls.set('jh-chat',o?'open':'closed');tog.setAttribute('aria-expanded',o);
 document.querySelectorAll('[data-askai]').forEach(b=>b.setAttribute('aria-expanded',o));modal();
 if(o){if(!S.loaded)load();if(focus!==false)setTimeout(()=>inp.focus(),30);hideTip()}
 else if(focus!==false){const b=S.opener&&S.opener.isConnected&&S.opener.offsetParent!==null?S.opener:tog;S.opener=null;b.focus()}}
tog.addEventListener('click',()=>setOpen(!isOpen()));$('jhchat-close').addEventListener('click',()=>setOpen(false));
$('jhchat-scrim').addEventListener('click',()=>setOpen(false));
document.querySelectorAll('[data-askai]').forEach(b=>b.addEventListener('click',()=>setOpen(!isOpen())));
document.addEventListener('keydown',ev=>{if((ev.ctrlKey||ev.metaKey)&&ev.key==='/'){ev.preventDefault();setOpen(!isOpen());return}
 if(ev.key==='Escape'&&isOpen()){if(!$('jhchat-menu').hidden){menu(false);return}if(S.streaming){stop();return}setOpen(false)}});
tog.setAttribute('aria-expanded',isOpen());modal();
// one-time rail tooltip
function hideTip(){const t=box.querySelector('.chat-tip');if(t)t.remove();ls.set('jh-chat-tip','1');ss.set('jh-chat-tip','1');window.__jhTipSeen=true}
const tipSeen=()=>!!(ls.get('jh-chat-tip')||ss.get('jh-chat-tip')||window.__jhTipSeen);
if(!isOpen()&&!tipSeen()&&window.innerWidth>900){const t=el('div','chat-tip','Ask your AI about your search, or get help when something breaks. ');
 t.setAttribute('role','status');t.appendChild(btn('Got it','',hideTip)).className='';box.appendChild(t);
 setTimeout(()=>{if(t.isConnected)hideTip()},20000)}
// ---------- resize
(function(){const h=$('jhchat-rs');let x0,w0;h.addEventListener('pointerdown',ev=>{x0=ev.clientX;w0=box.getBoundingClientRect().width;h.setPointerCapture(ev.pointerId);h.classList.add('on')});
 h.addEventListener('pointermove',ev=>{if(x0==null)return;const w=Math.max(320,Math.min(560,w0+(x0-ev.clientX)));root.style.setProperty('--chat-w',w+'px')});
 h.addEventListener('pointerup',()=>{if(x0==null)return;x0=null;h.classList.remove('on');ls.set('jh-chat-w',parseInt(getComputedStyle(root).getPropertyValue('--chat-w'))||380)})})();
// ---------- menu
function menu(o){$('jhchat-menu').hidden=!o;$('jhchat-more').setAttribute('aria-expanded',o)}
$('jhchat-more').addEventListener('click',()=>menu($('jhchat-menu').hidden));
document.addEventListener('click',ev=>{if(!ev.target.closest('#jhchat-menu,#jhchat-more'))menu(false)});
$('jhchat-menu').addEventListener('click',async ev=>{const m=(ev.target.closest('[data-m]')||{}).dataset;if(!m)return;menu(false);
 if(m.m==='new'){const r=await post('/chat/new');S.conv=r.conv_id;ls.set('jh-chat-conv',S.conv);log.textContent='';empty()}
 if(m.m==='report')reportForm();if(m.m==='doctor')doctor();if(m.m==='switch')switcher();if(m.m==='privacy')privacy();
 if(m.m==='clear'&&confirm('Delete your chat history? Applied changes stay applied.')){await post('/chat/clear',{all:true});S.conv=null;ls.set('jh-chat-conv',null);log.textContent='';empty()}});
// ---------- markdown-lite (textContent only)
function inline(parent,text){const re=/(\*\*[^*]+\*\*|`[^`]+`|https?:\/\/[^\s<>()]+)/g;let i=0,m;
 while((m=re.exec(text))){if(m.index>i)parent.appendChild(document.createTextNode(text.slice(i,m.index)));const t=m[0];
  if(t.startsWith('**'))parent.appendChild(el('b','',t.slice(2,-2)));else if(t.startsWith('`'))parent.appendChild(el('code','',t.slice(1,-1)));
  else{const a=el('a','',t);a.href=t;a.target='_blank';a.rel='noopener noreferrer';parent.appendChild(a)}i=m.index+t.length}
 if(i<text.length)parent.appendChild(document.createTextNode(text.slice(i)))}
function md(node,text){node.textContent='';let list=null;for(const raw of String(text||'').split(/\n/)){const ln=raw.trimEnd();
 const ul=/^\s*[-*•]\s+(.*)/.exec(ln),ol=/^\s*\d+[.)]\s+(.*)/.exec(ln);
 if(ul||ol){const tag=ul?'UL':'OL';if(!list||list.tagName!==tag){list=el(tag.toLowerCase());node.appendChild(list)}const li=el('li');inline(li,(ul||ol)[1]);list.appendChild(li);continue}
 list=null;if(!ln.trim()){node.appendChild(el('p'));continue}let p=node.lastChild;
 if(!p||p.tagName!=='P'||p.dataset.closed){p=el('p');node.appendChild(p)}else p.appendChild(document.createElement('br'));inline(p,ln)}
 [...node.querySelectorAll('p')].forEach(p=>{if(!p.childNodes.length)p.remove()})}
// ---------- rows
function userMsg(t){const n=el('div','cm u',t);log.appendChild(n);scroll();return n}
function aiMsg(t){const n=el('div','cm a');n._t=t||'';md(n,n._t);log.appendChild(n);scroll();return n}
function noteMsg(t){log.appendChild(el('div','cm note',t));scroll()}
const LBL={list_board:'Looked at your board',get_job:'Read the advert',get_settings:'Read your settings',get_profile:'Read your search summary',
 recent_errors:'Checked the error log',doctor_report:'Checked your setup',get_automations:'Checked your automations',list_applications:'Read your applications',
 explain_score:'Looked at how a job was scored',get_insights:'Looked at your stats',ai_status:'Checked your AI tools',get_help:'Opened a help page',
 record_review:'Saved a read of the advert',draft_cv:'Drafted a CV',propose_settings_change:'Suggested a settings change',
 propose_apply_handoff:'Suggested preparing an application',propose_automation:'Suggested an automation change',draft_bug_report:'Drafted a bug report'};
const lbl=n=>LBL[n]||String(n||'a tool').replace(/^mcp__\w+?__/,'').replace(/_/g,' ');
function toolRow(ev){const k=(S.turn||'')+':'+(ev.id||'');let r=log.querySelector('[data-tool="'+CSS.escape(k)+'"]');if(!r){r=el('div','ct');r.dataset.tool=k;log.appendChild(r)}
 r.className='ct'+(ev.status==='denied'?' denied':'');r.textContent='↳ '+lbl(ev.name)+(ev.rows!=null?' · '+ev.rows+' role'+(ev.rows===1?'':'s'):'')
  +(ev.status==='run'?' …':ev.status==='denied'?' – not done: '+(ev.why||'Legwork doesn\'t allow that from chat'):'');scroll()}
function notice(t){log.appendChild(el('div','cn',t));scroll()}
function errRow(ev){const c=el('div','ce');c.appendChild(el('div','tt2',ev.text||'Something went wrong'));if(ev.hint)c.appendChild(el('div','hint',ev.hint));
 const row=el('div','row');if(ev.error_id)row.appendChild(el('span','id',ev.error_id));
 if(ev.retry&&S.last)row.appendChild(btn('Retry','',()=>{c.remove();send(S.last)}));
 row.appendChild(btn('Report this','',()=>reportForm(ev.error_id)));c.appendChild(row);log.appendChild(c);dot('err');scroll()}
// ---------- proposal cards
function fmt(v){if(v===null||v===undefined)return '—';if(typeof v==='boolean')return v?'yes':'no';if(typeof v==='number'&&v>=1000)return '£'+v.toLocaleString('en-GB');return String(v)}
function propCard(p){let c=log.querySelector('[data-prop="'+p.id+'"]');const isNew=!c;if(!c){c=el('div','cc');c.dataset.prop=p.id;c.setAttribute('role','group')}
 if(p.kind==='bug_report'){c.remove();reportCard(p.report_id);return}
 c.textContent='';const h=el('h3','',p.title||'Suggested change');h.id='pt-'+p.id;c.setAttribute('aria-labelledby',h.id);c.appendChild(h);
 if(p.reason)c.appendChild(el('p','why',p.reason));
 if(p.diff&&p.diff.length){const t=el('table');for(const d of p.diff){const tr=el('tr');tr.appendChild(el('td','',d.label));const td=el('td');
  if(d.kind==='set'){td.appendChild(el('s','',fmt(d.before)));td.appendChild(el('span','ar','→'));td.appendChild(el('span','to',fmt(d.after)))}
  else if(d.kind==='add'){td.appendChild(el('span','to','+ '+d.after))}else{td.appendChild(el('s','','− '+d.before))}
  tr.appendChild(td);t.appendChild(tr)}c.appendChild(t)}
 if(p.detail)c.appendChild(el('p','why',p.detail));
 const imp=el('div','imp');imp.dataset.imp=p.id;if(p.impact)impText(imp,p.impact);c.appendChild(imp);
 for(const r of p.refused||[])c.appendChild(el('div','ref','Not included: '+r.why));
 if(p.tainted)c.appendChild(el('div','taint',p.taint_note));
 const row=el('div','row');
 if(p.status==='pending'){if(CFG.read_only)c.appendChild(el('div','st2','Read-only dashboard – apply from the main one.'));
  else{const a=btn('Apply','primary',ev=>decide(ev,p.id,'apply'));row.appendChild(a)}row.appendChild(btn('Dismiss','',ev=>decide(ev,p.id,'dismiss')));dot('warn')}
 else if(p.status==='applied'){const t=new Date(p.decided_at);const s=el('span','st2','Applied '+t.toTimeString().slice(0,5)+(p.kind==='settings'?' · backup saved':''));s.style.marginTop=0;row.appendChild(s);
  if(p.undo_until&&!CFG.read_only)row.appendChild(btn('Undo','',ev=>decide(ev,p.id,'undo')))}
 else{c.classList.add('dead');row.appendChild(el('span','st2',{expired:'Expired',stale:'Your settings changed since',dismissed:'Dismissed',undone:'Undone'}[p.status]||p.status));
  if(p.status!=='dismissed'&&p.status!=='undone')row.appendChild(btn('Ask again','',()=>{inp.value='Please suggest that change again.';inp.focus()}))}
 c.appendChild(row);if(isNew){log.appendChild(c);scroll()}}
function impText(n,i){n.textContent='Board: '+i.board_before+' → '+i.board_after+' roles'+((i.newly_shown||[]).length?' · newly shown: '+i.newly_shown.join(', '):'')+((i.newly_hidden||[]).length?' · newly hidden: '+i.newly_hidden.join(', '):'')}
const UNREACH='Can\'t reach Legwork – is the dashboard still running?';
async function decide(ev,id,d){if(d==='apply'&&!ev.isTrusted)return;const b=ev.target;b.disabled=true;let r;
 try{r=await post('/chat/proposal',{proposal_id:id,decision:d})}catch(e){b.disabled=false;toast(UNREACH);return}
 if(r.proposal)propCard(r.proposal);
 if(!r.ok){toast(r.message||('Not applied: '+(r.error||'error')));b.disabled=false}else{toast(d==='apply'?'Applied - the board updates in a moment':d==='undo'?'Undone':'Dismissed');dot('idle')}}
// ---------- bug report card
// The editable fields are built once and never rewritten: a re-check only updates the chips, the
// buttons, the footer and the read-only preview of exactly what will be shared (already redacted).
async function reportCard(rid,rep){let c=log.querySelector('[data-rep="'+(rep?rep.id:rid)+'"]');if(c){if(rep)repUpdate(c,rep);return}
 if(!rep){try{rep=await post('/chat/report/recheck',{report_id:rid,edited:{}})}catch(e){notice(UNREACH);return}if(rep._status>=400){notice('That report draft has expired.');return}}
 c=el('div','cc');c.dataset.rep=rep.id;c.setAttribute('role','group');c._rep=rep;c._extra=[];c._seq=0;
 const h=el('h3','','Bug report · '+rep.id);h.id='rh-'+rep.id;c.setAttribute('aria-labelledby',h.id);c.appendChild(h);
 c.appendChild(el('p','why','Read it all before you share it. You submit it on GitHub yourself.'));
 if(rep.tainted)c.appendChild(el('div','taint','Drafted after your AI read a job advert. Adverts can ask an AI to copy your details into a report – check every field before you share it.'));
 const f={};c._f=f;const field=(k,l,v,rows)=>{c.appendChild(el('label','',l));const t=el(rows?'textarea':'input');if(!rows)t.type='text';else t.rows=rows;t.value=v||'';t.dataset.f=k;f[k]=t;c.appendChild(t);t.addEventListener('input',()=>recheck(c))};
 field('title','Title',rep.title);field('summary','Summary',rep.summary,2);field('steps','Steps to reproduce',(rep.steps||[]).join('\n'),3);
 field('expected','Expected',rep.expected,2);field('actual','What happened',rep.actual,2);
 if(rep.assistant_summary){const l=el('label');const cb=el('input');cb.type='checkbox';cb.checked=!!rep.include_assistant_summary;cb.dataset.f='include_assistant_summary';f.include_assistant_summary=cb;cb.addEventListener('change',()=>recheck(c,true));l.appendChild(cb);l.appendChild(document.createTextNode(' Include the assistant\'s summary (may be wrong)'));c.appendChild(l)}
 c._chips=el('div','chips');c.appendChild(c._chips);
 const d1=el('details');d1.appendChild(el('summary','','What will be shared (read-only)'));c._pre=el('pre');d1.appendChild(c._pre);c.appendChild(d1);
 const hide=el('div','row');hide.appendChild(btn('Hide selected text','',()=>{const s=selText(c);if(!s){toast('Select the text to hide in a field or in the preview first');return}hideText(c,[s])}));
 c._auto=btn('Hide all marked','',()=>hideText(c,(c._rep.leaks||[]).map(l=>l.text)));hide.appendChild(c._auto);c.appendChild(hide);
 const row=el('div','row');c._gh=btn('Open GitHub issue','primary',ev=>openIssue(ev,c));c._cp=btn('Copy report','',async()=>{await flush(c);copy(c._rep.markdown)});
 c._sv=btn('Save','',async()=>{await flush(c);save(c._rep)});[c._gh,c._cp,c._sv].forEach(b=>row.appendChild(b));c.appendChild(row);
 c._foot=el('div','foot');c.appendChild(c._foot);repUpdate(c,rep);log.appendChild(c);scroll()}
function repUpdate(c,rep){c._rep=rep;const ch=c._chips;ch.textContent='';const R=rep.redactions||{};
 const parts=[['email','emails'],['path','paths'],['name','names'],['company','companies'],['secret','secrets'],['phone','phones'],['place','places']].filter(([k])=>R[k]).map(([k,l])=>R[k]+' '+l);
 ch.appendChild(el('span','rchip',parts.length?parts.join(' · ')+' hidden when shared':'Nothing personal found'));
 for(const L of rep.leaks||[]){const b=el('button','rchip leak','Still visible: '+L.text+' · Hide');b.type='button';b.title='Hide this everywhere in the report';b.addEventListener('click',()=>hideText(c,[L.text]));ch.appendChild(b)}
 const ok=!!rep.leak_ok;c._auto.hidden=!(rep.leaks||[]).length;[c._gh,c._cp,c._sv].forEach(b=>b.disabled=!ok);
 c._foot.textContent=ok?'Nothing is sent until you press Submit on GitHub.':'Hide the items marked “Still visible” above before sharing (press one to hide it).';
 c._pre.textContent=rep.markdown||''}
function selText(c){const a=document.activeElement,fs=[a].concat(Object.values(c._f));
 for(const t of fs)if(t&&c._f[t.dataset&&t.dataset.f]===t&&t.type!=='checkbox'&&t.selectionEnd>t.selectionStart)return t.value.slice(t.selectionStart,t.selectionEnd).trim();
 return String(window.getSelection()||'').trim()}
function hideText(c,list){c._extra=c._extra.concat(list.filter(Boolean).map(s=>s.slice(0,200))).slice(-20);recheck(c,true)}
function recheck(c,now){clearTimeout(c._t);c._pending=true;c._t=setTimeout(()=>doRecheck(c),now?0:600)}
async function doRecheck(c){clearTimeout(c._t);const seq=++c._seq,ed={};for(const k in c._f)ed[k]=c._f[k].type==='checkbox'?c._f[k].checked:c._f[k].value;
 if(ed.steps!=null)ed.steps=ed.steps.split('\n').filter(s=>s.trim());let r;
 try{r=await post('/chat/report/recheck',{report_id:c._rep.id,edited:ed,extra_redactions:c._extra})}
 catch(e){if(seq===c._seq){c._pending=false;[c._gh,c._cp,c._sv].forEach(b=>b.disabled=true);c._foot.textContent=UNREACH}return}
 if(seq!==c._seq)return;c._pending=false;if(r.id)repUpdate(c,r)}   // an older reply than the latest edit is dropped
async function flush(c){if(c._pending)await doRecheck(c)}
async function copy(t){try{await navigator.clipboard.writeText(t);toast('Report copied')}catch(e){const ta=el('textarea');ta.value=t;document.body.appendChild(ta);ta.select();try{document.execCommand('copy');toast('Report copied')}catch(x){toast('Copy failed - use Save')}ta.remove()}}
function save(rep){const a=el('a');a.href=URL.createObjectURL(new Blob([rep.markdown],{type:'text/markdown'}));a.download=rep.id+'.md';document.body.appendChild(a);a.click();a.remove();toast('Saved '+rep.id+'.md (also in data/bug_reports)')}
async function openIssue(ev,c){const w=window.open('about:blank','_blank');if(w)w.opener=null;
 await flush(c);const rep=c._rep;if(!rep.leak_ok){if(w)w.close();toast('Hide the items marked “Still visible” first');return}
 let r;try{r=await post('/chat/report/url',{report_id:rep.id})}catch(e){if(w)w.close();toast(UNREACH);return}
 if(!r.url){if(w)w.close();toast(r.error||'Could not build the link');return}
 if(!r.fits){await copy(r.markdown);toast('Report is long: it is on your clipboard - paste it into the Error log box')}
 if(w)w.location=r.url;else location.href=r.url}
function reportForm(errId){setOpen(true,false);const c=el('div','cc');c.setAttribute('role','group');c.appendChild(el('h3','','Report a problem'));
 c.appendChild(el('p','why','No AI needed. Legwork adds the environment and recent errors, hides personal details, and shows you everything first.'+(errId?' Includes '+errId+'.':'')));
 const f={};for(const [k,l,r] of [['user_text','What went wrong?',3],['steps','What did you do? (one step per line)',3],['expected','What did you expect?',2]]){c.appendChild(el('label','',l));const t=el('textarea');t.rows=r;f[k]=t;c.appendChild(t)}
 const row=el('div','row');row.appendChild(btn('Draft report','primary',async()=>{if(!f.user_text.value.trim()){f.user_text.focus();return}
  let r;try{r=await post('/chat/report/draft',{user_text:f.user_text.value,steps:f.steps.value.split('\n').filter(s=>s.trim()),expected:f.expected.value,error_id:errId||null,conv_id:S.conv,page:location.pathname,include:{errors:true,runs:true,env:true,assistant_summary:false}})}catch(e){toast(UNREACH);return}
  if(r.id){c.remove();reportCard(r.id,r)}else toast(r.error||'Could not draft')}));row.appendChild(btn('Cancel','',()=>c.remove()));c.appendChild(row);log.appendChild(c);scroll();f.user_text.focus()}
// ---------- doctor / help / switch / privacy
function checklist(items){const ul=el('ul','chk');for(const i of items||[]){const li=el('li',i.level==='ok'?'':i.level,'');li.appendChild(el('span','',(i.check||'').replace(/_/g,' ')+': '+i.msg));ul.appendChild(li)}return ul}
async function doctor(){setOpen(true,false);const c=el('div','cc');c.appendChild(el('h3','','Check my setup'));const w=el('div','why','Checking…');c.appendChild(w);log.appendChild(c);scroll();
 const r=await post('/chat/doctor');w.remove();c.appendChild(checklist(r.checks));if((r.chrome||[]).length){c.appendChild(el('label','','Claude in Chrome'));c.appendChild(checklist(r.chrome))}
 const row=el('div','row');row.appendChild(btn('Report a problem','',()=>reportForm()));c.appendChild(row);scroll()}
async function help(topic){setOpen(true,false);const c=el('div','cc');const r=await post('/chat/help',{topic});const m=el('div','cm a');md(m,r.markdown||'');c.appendChild(m);
 if(topic==='claude_in_chrome'){const d=await post('/chat/doctor',{chrome_only:true});c.appendChild(el('label','','Your setup'));c.appendChild(checklist(d.chrome))
  const row=el('div','row');row.appendChild(btn('Open Claude session','',()=>{const b=document.querySelector('.top [data-openai]');if(b)b.click();else toast('Claude Code not found')}));c.appendChild(row)}
 log.appendChild(c);scroll()}
function switcher(){const s=S.state||{};const c=el('div','cc');c.appendChild(el('h3','','Switch AI'));
 for(const p of s.providers||[]){const r=el('div','row');const b=btn(p.name+(s.provider&&s.provider.key===p.key?' (in use)':''),p.ok?'':'',async()=>{await post('/chat/provider',{provider_key:p.key});c.remove();S.loaded=false;load()});b.disabled=!p.ok;r.appendChild(b);
  if(!p.ok)r.appendChild(el('span','why',p.reason));if(p.optin){const l=el('label');const cb=el('input');cb.type='checkbox';cb.addEventListener('change',async()=>{await post('/chat/provider',{provider_key:p.key,optin:cb.checked});c.remove();S.loaded=false;load()});l.appendChild(cb);l.appendChild(document.createTextNode(' '+p.optin));r.appendChild(l)}c.appendChild(r)}
 if(!(s.providers||[]).length)c.appendChild(el('p','why','No AI that can chat was found. See Check my setup.'));c.appendChild(btn('Close','',()=>c.remove()));log.appendChild(c);scroll()}
function privacy(){const c=el('div','cc');const p=(S.state||{}).provider||{};const m=el('div','cm a');
 md(m,'**What goes where**\n- Chat history stays on this computer (data/chat.db, kept 30 days; Clear history deletes it).\n- '+(p.local?'Your AI runs on this computer: nothing leaves it.':'Your messages and the Legwork data your AI looks up go to '+(p.vendor||'your AI provider')+'.')+'\n- Your CV file and contact details are never sent from chat.\n- Bug reports are only shared if you open GitHub and press Submit yourself.');c.appendChild(m);c.appendChild(btn('Close','',()=>c.remove()));log.appendChild(c);scroll()}
// ---------- state + empty states
function empty(){if(log.children.length)return;const s=S.state||{},p=s.provider||{};const w=el('div','chat-empty');
 if(!p.key){w.appendChild(el('p','',p.reason||'No AI that can chat was found on this computer.'));const l=el('ul','chk');
  for(const x of s.providers||[])l.appendChild(el('li',x.ok?'':'warn',x.name+': '+(x.ok?'ready':x.reason)));if(l.children.length)w.appendChild(l);
  w.appendChild(el('p','','You can still get help, check your setup and report a problem. To chat, set up one of these:'));w.appendChild(setupRow())}
 else w.appendChild(el('p','','Ask about your jobs, your settings, or what just went wrong.'));
 const sug=el('div','sug');for(const ch of CFG.chips){if(!p.key&&ch.kind==='ask')continue;const b=el('button',ch.cls||'',ch.label);b.type='button';
  b.addEventListener('click',()=>{if(ch.kind==='help')help('claude_in_chrome');else if(ch.kind==='report'){if(p.key)send('Something is broken. Please check the error log and my setup, then draft a bug report.');else reportForm()}else send(ch.label)});sug.appendChild(b)}
 if(!p.key){const b=el('button','','Check my setup');b.addEventListener('click',doctor);sug.appendChild(b)}
 w.appendChild(sug);log.appendChild(w)}
function setupRow(){const r=el('div','row');for(const [t,l] of [['connect_claude_code','Claude Code'],['codex_setup','Codex'],['gemini_setup','Gemini CLI'],['ollama_setup','Ollama (on this computer)']])r.appendChild(btn(l,'',()=>help(t)));return r}
function noAiCard(){const c=el('div','cc');c.dataset.noai='1';c.appendChild(el('h3','','Chat needs an AI tool'));
 c.appendChild(el('p','why','Legwork has no AI to answer with on this computer yet. Your question is still in the box. Set one up, or report a problem without an AI.'));
 c.appendChild(setupRow());const row=el('div','row');row.appendChild(btn('Check my setup','',doctor));row.appendChild(btn('Report a problem','',()=>{c.remove();reportForm()}));c.appendChild(row);log.appendChild(c);scroll()}
function consentCard(){const p=S.state.provider;const c=el('div','cc');c.dataset.consent='1';c.appendChild(el('h3','','Chat with '+p.name+'?'));
 const m=el('div','cm a');md(m,'Your messages, and the Legwork data '+p.name+' looks up to answer (jobs, likelihoods, ranking factors, settings), go to **'+(p.vendor||p.name)+'**.\n- Your CV file and contact details are never sent.\n- Chat history stays on this computer.');c.appendChild(m);
 const row=el('div','row');row.appendChild(btn('Continue','primary',async()=>{await post('/chat/consent',{provider_key:p.key});S.state.consent.given=true;c.remove();if(S.pending){const t=S.pending;S.pending=null;send(t)}}));
 const ol=(S.state.providers||[]).find(x=>x.key==='ollama'&&x.ok);if(ol)row.appendChild(btn('Use Ollama instead','',async()=>{await post('/chat/provider',{provider_key:'ollama'});c.remove();S.loaded=false;await load();if(S.pending){const t=S.pending;S.pending=null;send(t)}}));
 c.appendChild(row);log.appendChild(c);scroll()}
function header(){const s=S.state,p=s.provider||{};$('jhchat-title').textContent='Ask '+(p.name||'AI');const pv=$('jhchat-pv');
 inp.placeholder=p.key?'Ask anything about your search…':'Chat needs an AI tool – see setup help';
 if(!p.key){pv.textContent='help mode';pv.className='chip c-gray pv'}else if(p.local){pv.textContent='on this computer';pv.className='chip c-green pv'}else{pv.textContent='sends to '+(p.vendor||p.name);pv.className='chip c-gray pv'}
 const bg=$('jhchat-bg');bg.hidden=!s.background;if(s.background)bg.textContent=(p.name||'Your AI')+' is also preparing '+s.background+' application'+(s.background>1?'s':'')+' in the background'}
async function load(){S.loaded=true;let s;try{s=await post('/chat/state',{conv_id:S.conv})}catch(e){S.loaded=false;log.textContent='';noteMsg('Dashboard stopped – run `legwork serve`.');return}
 if(s._status>=400){noteMsg('Chat is unavailable here.');return}S.state=s;S.conv=s.conv_id;ls.set('jh-chat-conv',S.conv);header();log.textContent='';
 const byTurn={};for(const p of s.proposals)(byTurn[p.turn_id]=byTurn[p.turn_id]||[]).push(p);
 const flush=t=>{for(const p of byTurn[t]||[])propCard(p);delete byTurn[t]};let curT=null;
 for(const m of s.messages){if(curT&&m.turn_id!==curT)flush(curT);curT=m.turn_id;
  if(m.role==='user')userMsg(m.text);else if(m.role==='assistant')aiMsg(m.text);else if(m.role==='tool')log.appendChild(el('div','ct','↳ '+(m.meta.tools||[]).map(t=>lbl(t.name)+(t.status==='denied'?' (not done)':'')).join(' · ')));else if(m.role==='system_note')noteMsg(m.text)}
 if(curT)flush(curT);for(const t in byTurn)byTurn[t].forEach(propCard);empty();
 const d=ls.get('jh-chat-draft');if(d&&!inp.value){inp.value=d;grow()}
 if(s.active_turn){S.turn=s.active_turn.turn_id;stream(S.turn,0)}else dot((s.proposals||[]).some(p=>p.status==='pending')?'warn':'idle')}
// ---------- send / stream
function grow(){inp.style.height='auto';inp.style.height=Math.min(inp.scrollHeight,120)+'px';const n=inp.value.length,c=$('jhchat-cnt');c.hidden=n<3500;c.textContent=n+' / 4000';c.classList.toggle('over',n>=4000);
 sendB.disabled=!S.streaming&&!inp.value.trim();ls.set('jh-chat-draft',inp.value||null)}
inp.addEventListener('input',grow);
inp.addEventListener('keydown',ev=>{if(ev.key==='Enter'&&!ev.shiftKey&&!ev.isComposing){ev.preventDefault();$('jhchat-form').requestSubmit()}
 if(ev.key==='ArrowUp'&&!inp.value&&S.last){inp.value=S.last;grow();ev.preventDefault()}});
$('jhchat-form').addEventListener('submit',ev=>{ev.preventDefault();if(S.streaming){stop();return}const t=inp.value.trim();if(t)send(t)});
function busyUI(on){S.streaming=on;log.setAttribute('aria-busy',on?'true':'false');sendB.innerHTML=on?'__STOP__':'__SEND__';sendB.title=on?'Stop (Esc)':'Send (Enter)';sendB.disabled=!on&&!inp.value.trim();dot(on?'busy':'idle');if(!on)st.textContent=''}
function status(label){st.textContent='';const d=el('span','pulse-d');st.appendChild(d);st.appendChild(document.createTextNode(label))}
async function send(text){if(!S.state)await load();if(!S.state)return;const s=S.state;
 if(!(s.provider||{}).key){const n=log.querySelector('[data-noai]');if(n){log.appendChild(n);scroll()}else noAiCard();return}
 if(!s.consent.given){S.pending=text;if(!log.querySelector('[data-consent]'))consentCard();return}
 const e0=log.querySelector('.chat-empty');if(e0)e0.remove();S.last=text;const um=userMsg(text);inp.value='';grow();ls.set('jh-chat-draft',null);
 const page={name:CFG.page||'jobs'};if(S.ctx)page.job_id=S.ctx.job_id;
 let r;try{r=await post('/chat/send',{conv_id:S.conv,text,page})}
 catch(e){um.remove();if(!inp.value){inp.value=text;grow()}errRow({text:UNREACH,hint:'Start it again with `legwork serve`, then press Retry.',retry:true});return}
 if(r._status===202){S.conv=r.conv_id;ls.set('jh-chat-conv',S.conv);S.turn=r.turn_id;stream(r.turn_id,0);return}
 if(r.error==='busy')noteMsg('Your AI is answering another message.');
 else if(r._status===429)noteMsg('Limit reached – try again at '+new Date((r.retry_at||0)*1000).toTimeString().slice(0,5)+'.');
 else if(r.error==='consent_required'){S.state.consent.given=false;S.pending=text;consentCard()}
 else errRow({text:r.message||r.error||'Could not send',retry:true})}
async function stream(turn,after){busyUI(true);S.ctrl=new AbortController();let cur=null,res;S.seq=after||0;
 try{res=await fetch('/chat/stream',{method:'POST',headers:{'Content-Type':'application/json','X-Legwork-Token':TOK},body:JSON.stringify({turn_id:turn,after:S.seq}),signal:S.ctrl.signal})}
 catch(e){busyUI(false);noteMsg('Dashboard stopped – run `legwork serve`.');return}
 const rd=res.body.getReader(),dec=new TextDecoder();let buf='',ended=false;
 const handle=ev=>{if(ev.seq){S.seq=ev.seq;ss.set('jh-chat-seq',turn+':'+ev.seq)}
  switch(ev.e){case 'status':status(ev.label||'Working…');break;
  case 'delta':if(!cur){cur=aiMsg('')}cur._t+=ev.text;md(cur,cur._t);scroll();st.textContent='';break;
  case 'tool':toolRow(ev);cur=null;break;case 'notice':notice(ev.text);break;
  case 'proposal':propCard(ev.proposal);cur=null;break;
  case 'impact':{const n=log.querySelector('[data-imp="'+ev.proposal_id+'"]');if(n)impText(n,ev);break}
  case 'report':break;
  case 'error':ended=true;busyUI(false);if(ev.code!=='gone')errRow(ev);break;
  case 'done':ended=true;busyUI(false);if(ev.cancelled)noteMsg('Stopped.');if(log.querySelector('[data-prop] .btn.primary'))dot('warn');break}};
 try{for(;;){const {value,done}=await rd.read();if(done)break;buf+=dec.decode(value,{stream:true});let i;while((i=buf.indexOf('\n'))>=0){const ln=buf.slice(0,i);buf=buf.slice(i+1);if(ln.trim())try{handle(JSON.parse(ln))}catch(e){}}}}
 catch(e){if(e.name==='AbortError')return}
 if(!ended){setTimeout(()=>stream(turn,S.seq),1000)}}
async function stop(){if(S.turn)await post('/chat/cancel',{turn_id:S.turn})}
// ---------- context chip ("Ask AI about this job")
function setCtx(c){S.ctx=c;const n=$('jhchat-ctx');n.hidden=!c;if(c)n.querySelector('span').textContent=c.label}
$('jhchat-ctx').querySelector('button').addEventListener('click',()=>setCtx(null));
document.addEventListener('click',ev=>{const b=ev.target.closest('[data-askjob]');if(!b)return;setCtx({job_id:b.dataset.askjob,label:(CFG.page==='jobs'?'Jobs · ':'')+b.dataset.label});setOpen(true)});
window.jhChat={open:()=>setOpen(true),setCtx,send,reportForm,doctor,help,
 useConv:async id=>{S.conv=id;ls.set('jh-chat-conv',id);S.state=null;setOpen(true);await load()}};
// background: rail dot for a turn running after a page change, or a pending card
if(isOpen())load();else post('/chat/state',{conv_id:S.conv}).then(s=>{if(s.active_turn)dot('busy');else if((s.proposals||[]).some(p=>p.status==='pending'))dot('warn')}).catch(()=>{});
})();
"""
