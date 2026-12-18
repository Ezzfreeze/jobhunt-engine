"""Opt-in Indeed reads via JobSpy's Indeed client settings. Network-free: jobspy and HTTP are faked."""
import io
import json
import sys
import types
import urllib.error

import pytest

from legwork import advert_read, indeed_fetch

SECRET = "fake-indeed-key-DO-NOT-LEAK-1234"
LONG = "<p>" + "You will lead the site team, manage subcontractors and keep the programme on track. " * 8 + "</p>"


@pytest.fixture()
def fake_jobspy(monkeypatch):
    constant = types.ModuleType("jobspy.indeed.constant")
    constant.headers = {"content-type": "application/json", "indeed-api-key": SECRET, "user-agent": "Indeed App"}
    pkg, sub = types.ModuleType("jobspy"), types.ModuleType("jobspy.indeed")
    pkg.indeed, sub.constant = sub, constant
    monkeypatch.setitem(sys.modules, "jobspy", pkg)
    monkeypatch.setitem(sys.modules, "jobspy.indeed", sub)
    monkeypatch.setitem(sys.modules, "jobspy.indeed.constant", constant)
    return constant


class _Resp:
    def __init__(self, body, status=200):
        self.body = body if isinstance(body, bytes) else body.encode()
        self.status = status

    def read(self, n=-1):
        return self.body

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _job(key, html=LONG, title="Site Manager", company="Acme Build", expired=False):
    return {"key": key, "title": title, "sourceEmployerName": company, "expired": expired,
            "description": {"html": html}, "employer": {"name": company},
            "recruit": {"viewJobUrl": f"https://uk.indeed.com/viewjob?jk={key}"}}


class Opener:
    """Answers jobData from a key->job table; records every request."""
    def __init__(self, jobs=None, status=None, body=None, search=None):
        self.jobs, self.status, self.body, self.search = jobs or {}, status, body, search
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        if self.status in (401, 403, 429):
            raise urllib.error.HTTPError(req.full_url, self.status, "blocked", {}, io.BytesIO(b"{}"))
        if self.body is not None:
            return _Resp(self.body, self.status or 200)
        q = json.loads(req.data)["query"]
        if "jobSearch" in q:
            return _Resp(json.dumps({"data": {"jobSearch": {"results": [{"job": j} for j in self.search or []]}}}))
        keys = json.loads(q.split("jobKeys:", 1)[1].split("}", 1)[0])
        return _Resp(json.dumps({"data": {"jobData": {"results": [{"job": self.jobs[k]} for k in keys
                                                                    if k in self.jobs]}}}))

    def keys(self, i):
        q = json.loads(self.requests[i].data)["query"]
        return json.loads(q.split("jobKeys:", 1)[1].split("}", 1)[0])


class Clock:
    def __init__(self):
        self.t, self.slept = 100.0, []

    def mono(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def _api(limit=10, opener=None, logs=None, clock=None, **kw):
    clock = clock or Clock()
    return indeed_fetch.IndeedApi({"indeed_api_max": limit}, opener=opener or Opener(),
                                  log=(logs.append if logs is not None else (lambda *_: None)),
                                  sleep=clock.sleep, monotonic=clock.mono, **kw)


def _ij(key="abc12345def", **extra):
    return dict({"job_id": "j1", "source": "indeed", "url": f"https://uk.indeed.com/viewjob?jk={key}",
                 "title": "Site Manager", "company": "Acme Build"}, **extra)


# ------------------------------------------------------------------ URLs
def test_jk_extraction_shapes():
    f = indeed_fetch.jk_from_url
    assert f("https://uk.indeed.com/viewjob?jk=0f08d91d6d1b07ed") == "0f08d91d6d1b07ed"
    assert f("https://uk.indeed.com/rc/clk?jk=38e3014134da8d6a&from=alert") == "38e3014134da8d6a"
    assert f("https://www.indeed.co.uk/jobs?q=x&vjk=a33f7b62f741b4ac") == "a33f7b62f741b4ac"
    wrapped = "https://click.mail.example/t?url=https%3A%2F%2Fuk.indeed.com%2Fviewjob%3Fjk%3Ddeadbeef1234"
    assert f(wrapped) == "deadbeef1234"
    assert f("https://uk.indeed.com/jobs?q=Site+Manager&l=Plymouth") is None
    assert f("https://evil.example/viewjob?jk=deadbeef1234") is None
    assert f("") is None and f("not a url") is None
    assert indeed_fetch.country_for("https://uk.indeed.com/viewjob?jk=x") == "GB"
    assert indeed_fetch.country_for("https://www.indeed.com/viewjob?jk=x") == "US"
    assert indeed_fetch.country_for("https://ca.indeed.com/viewjob?jk=x") == "CA"
    for src in ("indeed", "indeed-alert", "jobspy-indeed", "indeed-browser"):
        assert indeed_fetch.is_indeed_job({"source": src, "url": "https://x.example/1"})
    assert not indeed_fetch.is_indeed_job({"source": "reed", "url": "https://www.reed.co.uk/jobs/1"})


# ------------------------------------------------------------------ off by default / jobspy missing
def test_off_by_default_sends_nothing_and_never_loads_headers():
    assert advert_read.DEFAULTS["indeed_api_max"] == 0
    called = []
    opener = Opener({"abc12345def": _job("abc12345def")})
    api = indeed_fetch.IndeedApi(dict(advert_read.DEFAULTS), opener=opener,
                                 headers_loader=lambda: called.append(1) or {"indeed-api-key": "x"})
    assert api.limit == 0 and not called
    api.prefetch([_ij()])
    assert api.fetch(_ij()) is None and opener.requests == []


def test_jobspy_missing_reports_unavailable(monkeypatch):
    for name in ("jobspy", "jobspy.indeed", "jobspy.indeed.constant"):
        monkeypatch.setitem(sys.modules, name, None)        # import -> ImportError, even if already imported
    missing = indeed_fetch.load_headers() is None          # never let pytest's repr print real headers
    assert missing and not indeed_fetch.available()
    logs, opener = [], Opener({"abc12345def": _job("abc12345def")})
    api = indeed_fetch.IndeedApi({"indeed_api_max": 5}, opener=opener, log=logs.append)
    assert api.limit == 0 and api.fetch(_ij()) is None and opener.requests == []
    assert len(logs) == 1 and "unavailable" in logs[0]


def test_jobspy_without_key_is_unavailable(fake_jobspy):
    fake_jobspy.headers = {"indeed-api-key": "  "}
    missing = indeed_fetch.load_headers() is None
    assert missing


def test_headers_come_from_jobspy_copy_and_key_never_logged(fake_jobspy):
    logs = []
    opener = Opener(status=403)
    api = indeed_fetch.IndeedApi({"indeed_api_max": 5}, opener=opener, log=logs.append,
                                 sleep=lambda _: None)
    assert api.fetch(_ij()) is None
    sent = dict(opener.requests[0].header_items())
    assert SECRET in sent.values() and sent.get("Indeed-co") == "GB"
    assert "indeed-co" not in fake_jobspy.headers            # JobSpy's dict is copied, not mutated
    assert logs and all(SECRET not in str(line) for line in logs)
    assert SECRET not in repr(api.__dict__.get("stop_reason"))


# ------------------------------------------------------------------ cap / pacing / batching
def test_cap_and_ceiling(fake_jobspy):
    assert _api(limit=500).limit == 40
    assert _api(limit="nope").limit == 0
    opener = Opener({k: _job(k) for k in ("aaaaa111", "bbbbb222", "ccccc333")})
    api = _api(limit=2, opener=opener)
    got = [api.fetch(_ij(k)) for k in ("aaaaa111", "bbbbb222", "ccccc333")]
    assert len(opener.requests) == 2
    assert got[0]["status"] == "ok" and got[1]["status"] == "ok" and got[2] is None


def test_requests_are_paced_at_least_three_seconds(fake_jobspy):
    clock = Clock()
    opener = Opener({k: _job(k) for k in ("aaaaa111", "bbbbb222", "ccccc333")})
    api = _api(opener=opener, clock=clock)
    for k in ("aaaaa111", "bbbbb222", "ccccc333"):
        api.fetch(_ij(k))
    assert len(opener.requests) == 3 and len(clock.slept) == 2
    assert all(s >= 3.0 for s in clock.slept)


def test_prefetch_batches_keys_and_reuses_results(fake_jobspy):
    keys = [f"key{i:05d}x" for i in range(12)]
    opener = Opener({k: _job(k) for k in keys})
    api = _api(opener=opener)
    api.prefetch([_ij(k) for k in keys] + [{"source": "reed", "url": "https://reed.example/1"}])
    assert len(opener.requests) == 2 and len(opener.keys(0)) == 10 and len(opener.keys(1)) == 2
    assert all(api.fetch(_ij(k))["status"] == "ok" for k in keys)
    assert len(opener.requests) == 2                          # served from the batch
    assert api.read == 12


# ------------------------------------------------------------------ block-stop
@pytest.mark.parametrize("code", [401, 403, 429])
def test_block_status_stops_for_the_run_and_logs_once(fake_jobspy, code):
    logs, opener = [], Opener(status=code)
    api = _api(opener=opener, logs=logs)
    assert api.fetch(_ij("aaaaa111")) is None and api.stopped
    assert api.fetch(_ij("bbbbb222")) is None
    assert len(opener.requests) == 1 and len(logs) == 1 and f"HTTP {code}" in logs[0]


def test_challenge_page_stops(fake_jobspy):
    logs, opener = [], Opener(body="<html><title>Just a moment...</title>verify you are human</html>")
    api = _api(opener=opener, logs=logs)
    assert api.fetch(_ij("aaaaa111")) is None and api.stopped
    api.fetch(_ij("bbbbb222"))
    assert len(opener.requests) == 1 and len(logs) == 1


def test_other_errors_do_not_stop_and_are_not_retried(fake_jobspy):
    opener = Opener(body="{}", status=500)
    api = _api(opener=opener)
    assert api.fetch(_ij("aaaaa111")) is None and not api.stopped
    assert api.fetch(_ij("aaaaa111")) is None and len(opener.requests) == 1   # missing key remembered


# ------------------------------------------------------------------ results
def test_expired_maps_to_closed_and_thin_text(fake_jobspy):
    opener = Opener({"aaaaa111": _job("aaaaa111", expired=True), "bbbbb222": _job("bbbbb222", html="<p>Short</p>"),
                     "ccccc333": _job("ccccc333", html="")})
    api = _api(opener=opener)
    api.prefetch([_ij("aaaaa111"), _ij("bbbbb222"), _ij("ccccc333")])
    assert api.fetch(_ij("aaaaa111"))["status"] == "closed"
    assert api.fetch(_ij("bbbbb222"))["status"] == "thin"
    assert api.fetch(_ij("ccccc333")) is None


def test_title_company_search_needs_a_strong_unique_match(fake_jobspy):
    alert = {"job_id": "a1", "source": "indeed-alert", "title": "Site Manager", "company": "Acme Build",
             "url": "https://uk.indeed.com/jobs?q=Site+Manager+Acme+Build&l=Plymouth"}
    strong = Opener(search=[_job("kkkkk111"), _job("zzzzz999", title="Cleaner", company="Other Ltd")])
    got = _api(opener=strong).fetch(alert)
    assert got["status"] == "ok" and "kkkkk111" in got["final_url"] and len(strong.requests) == 1
    assert "Plymouth" in json.loads(strong.requests[0].data)["query"]
    weak = Opener(search=[_job("kkkkk111", title="Senior Quantity Surveyor", company="Acme Build")])
    assert _api(opener=weak).fetch(alert) is None
    tied = Opener(search=[_job("kkkkk111"), _job("kkkkk222")])
    assert _api(opener=tied).fetch(alert) is None


# ------------------------------------------------------------------ advert_read hook
def test_fetch_advert_uses_indeed_route_first_and_falls_back(fake_jobspy):
    rc = dict(advert_read.DEFAULTS, indeed_api_max=5)
    api = _api(opener=Opener({"aaaaa111": _job("aaaaa111")}))
    got = advert_read.fetch_advert(_ij("aaaaa111"), rc, http=None, indeed_api=api)
    assert got.origin == "indeed-api" and got.status == "ok" and "subcontractors" in got.text
    missing = advert_read.fetch_advert(_ij("nothere11"), rc, http=None, indeed_api=api)
    assert missing.status == "needs_browser"
    off = advert_read.fetch_advert(_ij("aaaaa111"), dict(advert_read.DEFAULTS), http=None)
    assert off.status == "needs_browser"

    class Boom:
        def fetch(self, job):
            raise RuntimeError("bad")
    assert advert_read.fetch_advert(_ij("aaaaa111"), rc, http=None, indeed_api=Boom()).status == "needs_browser"


@pytest.fixture()
def demo(tmp_path, monkeypatch):
    import os
    from legwork import demo as demo_mod
    h = tmp_path / "home"
    old = os.environ.get("LEGWORK_HOME")
    demo_mod.build(h, seed_reads=False)
    if old is None:
        os.environ.pop("LEGWORK_HOME", None)
    else:
        os.environ["LEGWORK_HOME"] = old
    monkeypatch.setenv("LEGWORK_HOME", str(h))
    monkeypatch.setattr(advert_read._Http, "page", lambda self, url: advert_read.Fetched(
        origin="test", status="failed", note="no network in tests"))
    advert_read.FETCHERS.clear()
    yield h
    advert_read.FETCHERS.clear()


def _run_setup(monkeypatch, opener, **review):
    from legwork import ai_runner, score
    p = score.load_prefs()
    p["review"] = dict(p.get("review") or {}, min_chars=100000, **review)
    c = advert_read.conn()
    job = advert_read.candidates(c, p)[0]
    c.execute("UPDATE jobs SET url=?, source='indeed', description='' WHERE job_id=?",
              ("https://uk.indeed.com/viewjob?jk=aaaaa111", job["job_id"]))
    c.commit()
    monkeypatch.setattr(indeed_fetch.urllib.request, "urlopen", opener)
    fake = ai_runner.FakeProvider(fn=lambda prompt: {"likelihood": 60, "haves": ["site team"], "gaps": [],
                                                     "reason": "grounded"})
    monkeypatch.setattr(advert_read, "pick_provider", lambda name=None, rc=None: ("fake", fake))
    return c, p, job


def test_run_reads_indeed_via_api_and_counts_route(demo, fake_jobspy, monkeypatch):
    opener = Opener({"aaaaa111": _job("aaaaa111")})
    c, p, job = _run_setup(monkeypatch, opener, indeed_api_max=5)
    logs = []
    result = advert_read.run(job_id=job["job_id"], prefs=p, log=logs.append)
    assert result["read"] == 1 and result["routes"]["indeed_api"] == 1
    assert "Indeed API 1" in result["note"]
    saved = c.execute("SELECT origin, status FROM adverts WHERE job_id=?", (job["job_id"],)).fetchone()
    assert saved["origin"] == "indeed-api" and saved["status"] == "ok"
    assert len(opener.requests) == 1                          # prefetched once, reused by the fetch
    assert all(SECRET not in str(line) for line in logs) and SECRET not in result["note"]


def test_run_marks_expired_indeed_posting_closed(demo, fake_jobspy, monkeypatch):
    opener = Opener({"aaaaa111": _job("aaaaa111", expired=True)})
    c, p, job = _run_setup(monkeypatch, opener, indeed_api_max=5)
    result = advert_read.run(job_id=job["job_id"], prefs=p, log=lambda *_: None)
    assert result["closed"] == 1 and result["read"] == 0
    status = c.execute("SELECT status FROM jobs WHERE job_id=?", (job["job_id"],)).fetchone()[0]
    assert status == "closed"


def test_run_off_by_default_never_calls_indeed(demo, fake_jobspy, monkeypatch):
    opener = Opener({"aaaaa111": _job("aaaaa111")})
    c, p, job = _run_setup(monkeypatch, opener)
    result = advert_read.run(job_id=job["job_id"], prefs=p, log=lambda *_: None)
    assert opener.requests == [] and result["routes"]["indeed_api"] == 0 and result["needs_browser"] == 1
