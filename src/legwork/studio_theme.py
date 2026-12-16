"""Shared Studio colour scheme and responsive shell."""
HEAD = r'''<script>
(()=>{
 const key='jh-appearance', root=document.documentElement, media=matchMedia('(prefers-color-scheme: dark)');
 let mode='system';
 function apply(value){
  mode=['light','dark'].includes(value)?value:'system';
  root.dataset.theme=mode==='system'?(media.matches?'dark':'light'):mode;
  const picker=document.getElementById('jh-theme');if(picker)picker.value=mode;
 }
 function load(){try{apply(localStorage.getItem(key))}catch{apply(mode)}}
 load();media.addEventListener('change',()=>apply(mode));
 addEventListener('storage',e=>{if(!e.key||e.key===key)load()});addEventListener('pageshow',load);
 document.addEventListener('DOMContentLoaded',()=>{
  const picker=document.getElementById('jh-theme'),more=document.getElementById('jh-more');
  picker.value=mode;picker.onchange=()=>{apply(picker.value);try{localStorage.setItem(key,mode)}catch{}};
  function mark(){
   if(location.pathname==='/profile' && location.hash==='#studio'){location.replace('/cv-studio');return}
   const here=location.pathname==='/'?'/'+(location.hash||'#today'):location.pathname.replace(/\/$/,'');
   document.querySelectorAll('.jh-tabs a').forEach(a=>{const on=a.getAttribute('href')===here;
    a.classList.toggle('on',on);if(on)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')});
  }
  mark();addEventListener('hashchange',mark);
  document.addEventListener('click',e=>{if(!more.contains(e.target)||e.target.closest('a'))more.open=false});
  document.addEventListener('focusin',e=>{if(!more.contains(e.target))more.open=false});
  more.addEventListener('keydown',e=>{if(e.key==='Escape'){more.open=false;more.querySelector('summary').focus()}});
 });
})();</script>'''

CSS = r'''
:root{color-scheme:light;--bg-100:#faf9f5;--bg-200:#fff;--gray-100:#f1f3ec;--gray-200:#e6eee5;--gray-300:#dfe4db;--gray-400:#bbcabc;--gray-500:#7a8d80;--gray-700:#5a6a60;--gray-900:#465a4f;--gray-1000:#20382e;--blue-700:#155540;--blue-900:#155540;--green-700:#197049;--amber-700:#925908;--red-700:#b33838;--orange:#b55221;--ctl:var(--gray-500);--jh-header:#fffefa;--jh-serif:Georgia,serif;--lw-bg:#155540;--lw-fg:#e8f3dc}
@media (prefers-color-scheme:dark){html:not([data-theme=light]){color-scheme:dark;--bg-100:#101916;--bg-200:#192620;--gray-100:#21332b;--gray-200:#294438;--gray-300:#31443c;--gray-400:#496254;--gray-500:#718b7e;--gray-700:#a2b6ac;--gray-900:#bdcec4;--gray-1000:#edf4eb;--blue-700:#afe0b6;--blue-900:#a4dbb9;--green-700:#87d9a6;--amber-700:#f2bd68;--red-700:#ff938b;--orange:#ffa86c;--jh-header:#192620;--lw-bg:#e8f3dc;--lw-fg:#155540}}
html[data-theme=dark]{color-scheme:dark;--bg-100:#101916;--bg-200:#192620;--gray-100:#21332b;--gray-200:#294438;--gray-300:#31443c;--gray-400:#496254;--gray-500:#718b7e;--gray-700:#a2b6ac;--gray-900:#bdcec4;--gray-1000:#edf4eb;--blue-700:#afe0b6;--blue-900:#a4dbb9;--green-700:#87d9a6;--amber-700:#f2bd68;--red-700:#ff938b;--orange:#ffa86c;--jh-header:#192620;--lw-bg:#e8f3dc;--lw-fg:#155540}
.top{background:var(--jh-header);border-bottom:1px solid var(--gray-300);position:relative;z-index:5}
.jh-bar,.content{width:min(1250px,92%);margin:auto}.content{padding:30px 0 70px}
.jh-bar,.jh-tabs,.jh-brand,.jh-actions,.jh-tabs>a,.jh-tabs summary,.jh-menu a{display:flex;align-items:center;gap:10px}
.jh-bar{justify-content:space-between;min-height:74px;flex-wrap:wrap}.jh-brand{font:700 23px var(--sans);letter-spacing:-1px;color:var(--gray-1000)}.lw-mark>rect{fill:var(--lw-bg)}.lw-mark>g{fill:var(--lw-fg)}
.jh-tabs{gap:clamp(15px,2.3vw,32px);align-self:stretch;color:var(--gray-900);font:500 14px var(--sans)}
.jh-tabs>a,.jh-tabs summary{height:100%;border-bottom:3px solid transparent;padding-top:3px;cursor:pointer;gap:6px}
.jh-tabs>a.on,.jh-tabs summary:hover,.jh-tabs>a:hover,#jh-more:has(a.on) summary,#jh-more[open] summary{color:var(--blue-900);border-color:currentColor}
#jh-more{height:100%;position:relative}.jh-tabs summary::-webkit-details-marker{display:none}.jh-tabs summary:after{content:'';width:6px;height:6px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:rotate(45deg);margin:-4px 2px 0}
.jh-menu{position:absolute;top:100%;right:0;min-width:min(304px,88vw);max-height:70dvh;overflow:auto;padding:10px;border:1px solid var(--gray-300);background:var(--bg-200);border-radius:16px;box-shadow:0 14px 42px #102c2421}
.jh-menu a{padding:10px;border-radius:9px}.jh-menu a:hover,.jh-menu a.on{background:var(--gray-200);color:var(--blue-900)}.jh-menu a svg{width:17px;height:17px;stroke:currentColor;fill:none;stroke-width:1.6}
.jh-total,.jh-menu .count{padding:2px 6px;border-radius:9px;color:var(--blue-900);background:var(--gray-200);font:500 11px var(--mono)}.jh-menu .count{margin-left:auto;color:var(--amber-700)}
.jh-menu .right,.sidefoot{display:grid;gap:6px;padding:10px 6px;border-top:1px solid var(--gray-300);margin-top:8px;font:400 12px var(--sans)}.jh-menu .right:empty{display:none}.jh-menu .right a{flex-wrap:wrap;padding:5px}.jh-menu .right button{justify-content:center}.sidefoot .row{display:flex;justify-content:space-between;gap:8px}
#jh-theme,.btn{border-radius:9px}#jh-theme{font:500 13px var(--sans);padding:0 8px;height:35px;cursor:pointer;border:1px solid var(--gray-300);background:var(--bg-200);color:var(--gray-1000)}
.jh-actions .btn,.btn.primary:not(:disabled){background:var(--blue-700);border-color:var(--blue-700);color:var(--bg-200)}.jh-actions .btn{height:35px}.jh-actions .btn:hover,.btn.primary:not(:disabled):hover{filter:brightness(.92)}
.top :focus-visible{outline:2px solid var(--blue-700);outline-offset:2px}.panel,.strip,.kpis{border-radius:15px;background:var(--bg-200)}.sel option{background:var(--bg-200)}#toast,#tip{color:var(--bg-200)}
h1,.ph h2{font:400 clamp(32px,3vw,44px)/1.15 var(--jh-serif);letter-spacing:-.04em}.ph h2{font-size:21px;letter-spacing:-.025em}.ph{min-height:54px;height:auto;padding-block:10px;flex-wrap:wrap}.crumbs{display:flex;gap:8px;color:var(--gray-700);margin-bottom:16px}
@container jhmain (max-width:900px){.jh-bar{padding-top:13px}.jh-tabs{order:3;width:100%;height:48px;justify-content:space-between;gap:6px}.content{padding-top:18px}.head,.ph .tools,.pfoot,.head .tools{flex-wrap:wrap;height:auto;gap:8px}.g2{grid-template-columns:1fr}.kpis,.strip{grid-template-columns:repeat(2,minmax(0,1fr))}.panel:has(table){overflow-x:auto}.jh-actions .kbd{display:none}}
/* audit 2026-12: shared a11y fixes (design/AUDIT-2026-12.md) */
:where(a,button,input,select,textarea,summary,[tabindex]):focus-visible{outline:2px solid var(--blue-700);outline-offset:2px}
input:not([type=checkbox],[type=radio],[type=range],[type=file],[type=hidden]),select:not(.sel),textarea{border-color:var(--ctl)}
.jh-actions .btn .kbd{color:inherit;border-color:currentColor;opacity:.85}
@container jhmain (max-width:640px){.panel .ph .sub{white-space:normal}}
@media (prefers-reduced-motion:reduce){.pulse,.trustbn .pulse,.aq-spin{animation:none!important}}
@container jhmain (max-width:480px){.jh-total{display:none}.jh-brand{font-size:19px;gap:6px}.jh-brand svg{width:28px}.jh-actions{gap:5px}.jh-actions .btn,#jh-theme{font-size:12px;padding:0 6px}.jh-tabs{font-size:13px}}
'''
