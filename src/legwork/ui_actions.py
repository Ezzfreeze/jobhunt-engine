"""Small shared browser-action response and timeout helpers."""
from __future__ import annotations

import datetime as dt


ACTION_TIMEOUT_SECONDS = 20       # local actions (Draft CV): "Taking longer than usual - Retry"
COVER_TIMEOUT_SECONDS = 5 * 60    # AI writes then checks the letter
APPLY_TIMEOUT_SECONDS = 15 * 60   # AI prepares the application in a browser


def is_timed_out(created_at, *, now=None, timeout=ACTION_TIMEOUT_SECONDS) -> bool:
    """Whether a queued action has been running long enough to offer a retry."""
    try:
        created = dt.datetime.fromisoformat(str(created_at)[:19])
        current = now or dt.datetime.now()
        if created.tzinfo and current.tzinfo is None:
            current = current.replace(tzinfo=created.tzinfo)
        elif current.tzinfo and created.tzinfo is None:
            created = created.replace(tzinfo=current.tzinfo)
        return (current - created).total_seconds() >= timeout
    except (TypeError, ValueError):
        return False


def task_in_flight(conn, job_id, action, timeout) -> bool:
    """True when a queued/doing task for this job+action is still fresh (don't start a duplicate).
    A task older than `timeout` is marked failed so the person's Retry can start a new one."""
    row = conn.execute("SELECT task_id, created_at FROM agent_tasks WHERE job_id IS ? AND action=? "
                       "AND status IN ('queued','doing') ORDER BY task_id DESC LIMIT 1", (job_id, action)).fetchone()
    if not row:
        return False
    if not is_timed_out(row["created_at"], timeout=timeout):
        return True
    from . import db
    db.set_task(conn, row["task_id"], "failed", "Took too long - retried")
    return False


JS = r"""
const actionError=(error,fallback='Could not complete that action')=>{
 const message=error&&error.message;
 return /Failed to fetch|NetworkError|Load failed/.test(message||'')
  ?'Connection lost — is the dashboard running?':(message||fallback);
};
function actionRetry(button,label='Retry'){
 if(!button||!button.isConnected||button.tagName!=='BUTTON')return;
 let retry=button.parentElement&&button.parentElement.querySelector('[data-action-retry]');
 if(!retry){retry=document.createElement('button');retry.type='button';retry.className='btn xs';retry.dataset.actionRetry='';button.insertAdjacentElement('afterend',retry)}
 retry.textContent=label;
 retry.onclick=()=>{retry.remove();button.disabled=false;button.click()};
}
function actionClearRetry(button){const r=button&&button.parentElement&&button.parentElement.querySelector('[data-action-retry]');if(r)r.remove()}
// POST JSON and always resolve to {ok, error?, ...}: never throws, never leaves the caller hanging silently.
// After 20 s a "Taking longer than usual — Retry" hint appears next to the button; the request keeps running.
async function actionRequest(url,body,headers={'Content-Type':'application/json'},button=null){
 const timer=setTimeout(()=>{if(window.toast)toast('Taking longer than usual — Retry');actionRetry(button,'Taking longer than usual — Retry')},20000);
 try{
  const response=await fetch(url,{method:'POST',headers,body:JSON.stringify(body)});
  const data=await response.json().catch(()=>({ok:false,error:'The dashboard returned an unreadable response.'}));
  if(!response.ok||data.ok===false){actionRetry(button);return {...data,ok:false,error:data.error||(data.errors||[]).join(' · ')||`Request failed (${response.status})`}}
  actionClearRetry(button);
  return data;
 }catch(error){actionRetry(button);return {ok:false,error:actionError(error)}}
 finally{clearTimeout(timer)}
}
"""
