"""Record manual progress without dispatching any application or AI tasks."""
import secrets
from . import db

TOKEN = secrets.token_urlsafe(32)


def saved_ids(conn):
    return {r[0] for r in conn.execute("SELECT job_id FROM jobs WHERE status='shortlisted'")}


def apply(conn, data):
    conflict = (409, {'ok': False, 'error': 'Stage changed or unavailable. Reload the board.'})
    jid = data.get('job_id')
    stage, target = data.get('from_stage'), data.get('stage')
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        if data['action'] == 'save_job' or stage == 'saved':
            if not isinstance(jid, str):
                return conflict
            job = conn.execute('SELECT * FROM jobs WHERE job_id=?', (jid,)).fetchone()
            if not job or (job['status'] or 'new') not in ('new', 'shortlisted'):
                return conflict
            if data['action'] == 'save_job':
                if not isinstance(data.get('saved'), bool):
                    return conflict
                db.set_status(conn, jid, 'shortlisted' if data['saved'] else 'new')
            else:
                if target != 'applied' or job['status'] != 'shortlisted' or conn.execute(
                        'SELECT 1 FROM applications WHERE job_id=?', (jid,)).fetchone():
                    return conflict
                aid = db.log_application(conn, dict(job), method='manual')
        else:
            aid = data.get('app_id')
            if type(aid) is not int:
                return conflict
            record = conn.execute('SELECT stage FROM applications WHERE app_id=?', (aid,)).fetchone()
            if not record or record[0] != stage:
                return conflict
            if stage == 'prepared':
                allowed = ('applied',)
            elif stage in ('applied', 'ack', 'acknowledged', 'screening', 'assessment', 'progress'):
                allowed = ('interview', 'offer')
            elif stage == 'interview':
                allowed = ('offer',)
            else:
                return conflict
            if target not in allowed:
                return conflict
            if target == 'applied':
                conn.execute("UPDATE applications SET stage='applied', applied_at=?, updated_at=? WHERE app_id=?",
                             (db.now(), db.now(), aid))
                conn.execute("UPDATE jobs SET status='applied' WHERE job_id=(SELECT job_id FROM applications WHERE app_id=?)", (aid,))
            from . import outcomes
            outcomes.log(conn, aid, target, db.now()[:10], 'dashboard', note='Manually confirmed in pipeline')
    if target == 'applied':
        try:
            from . import apply_queue
            app_row = conn.execute('SELECT job_id FROM applications WHERE app_id=?', (aid,)).fetchone()
            apply_queue.on_prepared_application(app_row['job_id'] if app_row else None)
        except Exception:
            pass
        if stage == 'prepared':
            try:
                from . import track_record
                app = conn.execute('SELECT * FROM applications WHERE app_id=?', (aid,)).fetchone()
                job = conn.execute('SELECT * FROM jobs WHERE job_id=?', (app['job_id'],)).fetchone() if app and app['job_id'] else None
                if app and job:
                    from . import score
                    track_record.record_application_snapshot(conn, aid, dict(job), method=app['method'] or '', prefs=score.load_prefs())
                    conn.commit()
            except Exception:
                pass
        try:
            from . import dispatch
            dispatch.on_application_moved(aid)
        except Exception:
            pass
    return 200, {'ok': True}
