"""Progressive dashboard: the original tables remain available in compact mode."""
import json
from .paths import resource


def _ready_to_apply_section():
    """Today's "Ready to apply" block (apply queue): CV, letter and drafted answers to check, then the person submits."""
    try:
        from . import apply_queue_page
        return apply_queue_page.section()
    except Exception:
        return ''


def dashboard(listed, apps, saved, compact_pay, candidate=''):
    def load(name):
        return resource(name).read_text(encoding='utf-8')

    roles = [{**{k: j.get(k) for k in ('title', 'company', 'workstyle', 'location', 'score', 'source')},
              'description': str(j.get('description') or '')[:12000],
              'id': str(j.get('job_id') or ''), 'pay': compact_pay(j),
              'saved': str(j.get('job_id')) in (saved or ()),
              'why': '; '.join((j.get('reasons') or [])[:5])} for j in listed]
    records = [{k: a.get(k) for k in ('app_id', 'stage', 'company', 'title', 'applied_at', 'job_id')} for a in apps]
    first = (str(candidate or '').strip().split() or [''])[0]
    data = json.dumps({'roles': roles, 'records': records, 'first': first}, default=str).replace('<', r'\u003c')
    body = f'''<style>{load('studio.css')}</style>
      <script type="application/json" id="studio-data">{data}</script>
      <div id="studio" hidden>
      <div id="jh-today">
        <div class="coastal">{load('coast.svg')}<div><small id="jh-date"></small>
        <h1 id="greeting">Today</h1><p id="jh-summary"></p>
        <a class="jh-primary" href="#discover">Review matches →</a></div></div>
        <div class="today-grid"><div><div class="jh-line"><h2>Top matches</h2><a href="#discover">View all →</a></div>
        <div class="jh-box" id="top-roles"></div></div>
        <div><div class="jh-line"><h2>Today’s list</h2><a href="/stories">Story bank →</a></div>
        <div class="jh-box" id="next-actions"></div><div class="jh-box mini"><div class="jh-line"><b>My pipeline</b><a href="#pipeline">Open board →</a></div><div id="totals"></div></div></div></div>
      {_ready_to_apply_section()}
      </div>
      <div id="jh-discover" hidden><div class="jh-line"><h1>Discover</h1><button class="btn" id="compact">Table view</button></div>
      <div id="filter-host"></div><div class="jh-box reader"><div id="match-list"></div><div id="job-reader"></div></div></div>
      <div id="jh-pipeline" hidden><div class="jh-line"><h1>My pipeline</h1><a class="jh-primary" href="#discover">+ Discover roles</a></div>
      <p>Move cards to record progress. Nothing is sent to an employer.</p><div id="lanes"></div></div>
      <dialog id="stage-editor"><form method="dialog"><button class="btn" aria-label="Close" style="float:right">×</button></form><div id="stage-body"></div></dialog>
      </div>'''
    return body, load('studio.js')
