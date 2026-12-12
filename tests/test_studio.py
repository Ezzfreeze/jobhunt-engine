import json
import re

from jobhunt import outcomes


def test_studio_progress(chat_server):
    client = chat_server(chat_on=False)
    status, page = client.get('/')
    assert status == 200
    client.token = re.search(rb'name="pipeline-token" content="([^"]+)"', page)[1].decode()
    data = json.loads(re.search(rb'id="studio-data">(.*?)</script>', page)[1])
    jid = data['roles'][0]['id']
    save = dict(action='save_job', job_id=jid, saved=True)
    assert client.post('/action', save)[0] == 200
    c = outcomes.conn()
    assert c.execute('SELECT status FROM jobs WHERE job_id=?', (jid,)).fetchone()[0] == 'shortlisted'
    assert not c.execute('SELECT 1 FROM applications WHERE job_id=?', (jid,)).fetchone()
    advance = dict(action='pipeline_stage', job_id=jid, from_stage='saved', stage='applied')
    assert client.post('/action', advance)[0] == 200
    assert client.post('/action', advance)[0] == 409
    assert client.post('/action', save)[0] == 409
    aid, = c.execute('SELECT app_id FROM applications WHERE job_id=?', (jid,)).fetchone()
    move = dict(action='pipeline_stage', app_id=aid, from_stage='applied', stage='interview')
    assert client.post('/action', move)[0] == 200
    assert client.post('/action', move)[0] == 409
    assert c.execute('SELECT kind FROM app_events WHERE app_id=?', (aid,)).fetchone()[0] == 'interview'
    assert not c.execute('SELECT 1 FROM agent_tasks WHERE job_id=?', (jid,)).fetchone()
    c.close()


def test_readonly_preview(chat_server):
    client = chat_server(read_only=True)
    client.token = re.search(rb'name="pipeline-token" content="([^"]+)"', client.get('/')[1])[1].decode()
    assert client.post('/action', dict(action='save_job', job_id='demo', saved=True))[0] == 403


def test_advert_is_text():
    from jobhunt.studio import dashboard
    example = '</script><b>example</b>'
    page, _ = dashboard([{'description': example}], [], set(), lambda j: '—')
    assert example not in page
    assert json.loads(re.search(r'id="studio-data">(.*?)</script>', page)[1])['roles'][0]['description'] == example
