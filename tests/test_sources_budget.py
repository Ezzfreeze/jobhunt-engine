"""API keys from env, Adzuna/Reed call budget, alert-sender labels, portal query args. No real network."""
import datetime
import json

import pytest

PREFS = {"salary": {"floor": 30000}, "location": {"search_town": "Bristol", "search_radius_miles": 20},
         "harvest": {"searches": [["stopgap", "team leader", "local"], ["dream", "business analyst", "remote"],
                                  ["dream", "data analyst", "remote"], ["dream", "process analyst", "local"]]}}
ENVS = ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "REED_API_KEY")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, home):
    for k in ENVS:
        monkeypatch.delenv(k, raising=False)


def fake_get(calls, n=1):
    def _get(url, headers=None, timeout=25):
        calls.append(url)
        return {"results": [{"redirect_url": f"https://x.example/{len(calls)}-{i}", "title": "Analyst",
                             "company": {"display_name": "Acme"}, "location": {"display_name": "Bristol"},
                             "description": "d", "created": "2026-12-10T00:00:00Z"} for i in range(n)]}
    return _get


# ------------------------------------------------------------------ keys
def test_keys_fall_back_to_env_and_prefs_win(monkeypatch):
    from legwork import sources
    monkeypatch.setenv("ADZUNA_APP_ID", "envid"); monkeypatch.setenv("ADZUNA_APP_KEY", "envkey1")
    vals, origin = sources.resolve_keys("adzuna", {"enabled": True, "app_id": "", "app_key": ""})
    assert vals == {"app_id": "envid", "app_key": "envkey1"} and origin == "env"
    vals, origin = sources.resolve_keys("adzuna", {"app_id": "pid", "app_key": "pkey"})
    assert vals["app_id"] == "pid" and origin == "preferences"
    assert sources.key_status("adzuna", {"enabled": True}) == "on (key from env)"
    assert sources.key_status("adzuna", {"enabled": True, "app_id": "a", "app_key": "b"}) == "on (key in preferences)"
    assert sources.key_status("reed", {"enabled": True}) == "enabled but no key"
    assert sources.key_status("reed", {"enabled": False}) == "off"


def test_authenticated_reed_request_refuses_cross_host_redirect():
    from legwork import sources
    import io
    import urllib.error
    import urllib.request

    captured = {}
    class RedirectResponse(io.BytesIO):
        headers = {}
        status = 302
        def geturl(self):
            return "https://api.reed.co.uk/search"
    def fake_build_opener(*handlers):
        handler = next((item for item in handlers if isinstance(item, sources._NoCrossHostRedirect)), None)
        captured["handler"] = handler
        class Opener:
            def open(self, req, timeout=None):
                return handler.redirect_request(req, RedirectResponse(), 302, "Found", {},
                                                "https://attacker.example.test/steal")
        return Opener()
    old = urllib.request.build_opener
    urllib.request.build_opener = fake_build_opener
    try:
        try:
            sources._get_json("https://api.reed.co.uk/search", headers={"Authorization": "Basic secret"})
        except urllib.error.HTTPError as exc:
            assert "cross-origin redirect refused" in str(exc)
        else:
            raise AssertionError("cross-host redirect must fail")
    finally:
        urllib.request.build_opener = old


def test_reed_uses_env_key_and_never_prints_it(monkeypatch, capsys):
    from legwork import sources
    monkeypatch.setenv("REED_API_KEY", "reed-secret-123")
    seen = []

    def boom(url, headers=None, timeout=25):
        seen.append(headers)
        raise RuntimeError("failed for reed-secret-123")
    monkeypatch.setattr(sources, "_get_json", boom)
    sources.fetch_reed(PREFS, {"enabled": True, "api_key": ""})
    assert seen and "Authorization" in seen[0]
    assert "reed-secret-123" not in capsys.readouterr().out


def test_redactor_scrubs_configured_keys(monkeypatch):
    from legwork import redact
    monkeypatch.setenv("ADZUNA_APP_KEY", "abcd1234efgh")
    r = redact.Redactor()
    assert "abcd1234efgh" not in r.scrub("error calling x with abcd1234efgh in it")
    assert redact.leak_scan("token abcd1234efgh") != []


def test_doctor_reports_api_state_without_key(monkeypatch, home):
    from legwork import ops, paths
    paths.prefs_path().parent.mkdir(parents=True, exist_ok=True)
    paths.prefs_path().write_text(json.dumps({"sources": {"adzuna": {"enabled": True}, "reed": {"enabled": False}}}))
    monkeypatch.setenv("ADZUNA_APP_ID", "idvalue1"); monkeypatch.setenv("ADZUNA_APP_KEY", "keyvalue99")
    rows = {c["check"]: c for c in ops.doctor_checks(network=False, cli_connections=False)}
    assert rows["API adzuna"]["msg"].startswith("on (key from env)") and "0 / 4500" in rows["API adzuna"]["msg"]
    assert rows["API reed"]["msg"] == "off"
    assert "keyvalue99" not in json.dumps(rows)


# ------------------------------------------------------------------ budget
CFG = {"enabled": True, "app_id": "i", "app_key": "k"}


def test_parallel_budget_reservations_never_exceed_limit(home, monkeypatch):
    import concurrent.futures
    import threading
    from legwork import apibudget

    barrier = threading.Barrier(2)
    cfg = {"daily_call_limit": 1, "monthly_call_limit": 10}
    budgets = [apibudget.Budget("reed", cfg) for _ in range(2)]

    def take(budget):
        barrier.wait(timeout=5)
        return budget.take()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(take, budgets))
    assert sorted(outcomes) == [False, True]
    assert apibudget.usage("reed") == (1, 1)


def test_daily_limit_stops_and_priority_order(monkeypatch, capsys):
    from legwork import sources
    calls = []
    monkeypatch.setattr(sources, "_get_json", fake_get(calls))
    out = sources.fetch_adzuna(PREFS, dict(CFG, daily_call_limit=2))
    assert len(calls) == 2
    assert "daily budget of 2 calls used - rest tomorrow" in capsys.readouterr().out
    assert "business+analyst" in calls[0] or "business%20analyst" in calls[0] or "business+analyst" in calls[0].replace("%20", "+")
    assert all("team+leader" not in c for c in calls)         # stop-gap queued last, dropped by the cap
    again = sources.fetch_adzuna(PREFS, dict(CFG, daily_call_limit=2))
    assert len(calls) == 2 and again == []                    # counts persist across runs


def test_monthly_limit_and_rollover(monkeypatch):
    from legwork import sources, apibudget
    calls = []
    monkeypatch.setattr(sources, "_get_json", fake_get(calls))
    day = {"d": datetime.date(2026, 12, 30)}
    monkeypatch.setattr(apibudget, "today", lambda: day["d"])
    cfg = dict(CFG, monthly_call_limit=3, daily_call_limit=2)
    sources.fetch_adzuna(PREFS, cfg)                         # 2 calls on the 30th
    day["d"] = datetime.date(2026, 12, 31)
    sources.fetch_adzuna(PREFS, cfg)                         # 1 more, then the monthly cap
    assert len(calls) == 3 and apibudget.usage("adzuna") == (1, 3)
    sources.fetch_adzuna(PREFS, cfg)
    assert len(calls) == 3
    day["d"] = datetime.date(2027, 1, 1)                     # new month resets
    sources.fetch_adzuna(PREFS, cfg)
    assert len(calls) == 5 and apibudget.usage("adzuna") == (2, 2)
    assert apibudget.summary("adzuna", cfg) == "Adzuna: 2 / 3 calls this month"


def test_max_days_old_small_after_a_recent_run(monkeypatch):
    from legwork import sources
    calls = []
    monkeypatch.setattr(sources, "_get_json", fake_get(calls))
    sources.fetch_adzuna(PREFS, dict(CFG, daily_call_limit=1))
    assert "max_days_old=14" in calls[0]                     # first ever run
    from legwork import apibudget
    apibudget.record("adzuna", 1, datetime.date.today() - datetime.timedelta(days=1))
    calls.clear()
    monkeypatch.setattr(apibudget, "today", lambda: datetime.date.today() + datetime.timedelta(days=1))
    sources.fetch_adzuna(PREFS, dict(CFG, daily_call_limit=5))
    assert "max_days_old=3" in calls[0] and "/search/1?" in calls[0]


def test_paging_only_with_a_big_daily_limit(monkeypatch):
    from legwork import sources
    calls = []
    monkeypatch.setattr(sources, "_get_json", fake_get(calls, n=50))
    sources.fetch_adzuna(PREFS, dict(CFG, daily_call_limit=14))
    assert all("/search/1?" in c for c in calls)
    calls.clear()
    from legwork import apibudget
    monkeypatch.setattr(apibudget, "today", lambda: datetime.date.today() + datetime.timedelta(days=3))
    sources.fetch_adzuna(PREFS, dict(CFG, daily_call_limit=145, monthly_call_limit=4500))
    pages = [c.split("/search/")[1][0] for c in calls]
    assert pages.count("3") == 2 and len(calls) == 2 * 3 + 2    # two priority phrases page; two remaining phrases stay page 1


def test_reed_budget_is_optional_but_honoured(monkeypatch):
    from legwork import sources
    calls = []
    monkeypatch.setattr(sources, "_get_json", lambda url, headers=None, timeout=25: (calls.append(url), {"results": []})[1])
    sources.fetch_reed(PREFS, {"enabled": True, "api_key": "k", "daily_call_limit": 2})
    assert len(calls) == 2
    calls.clear()
    from legwork import apibudget
    monkeypatch.setattr(apibudget, "today", lambda: datetime.date.today() + datetime.timedelta(days=1))
    sources.fetch_reed(PREFS, {"enabled": True, "api_key": "k"})
    assert len(calls) == 4                                   # default 145/day is far above this
    from legwork import apibudget as ab
    assert ab.limits("reed", {}) == (None, 100) and ab.limits("adzuna", {}) == (4500, 145)
    assert ab.limits("adzuna", {"daily_call_limit": 900, "monthly_call_limit": 9000}) == (5000, 500)
    assert ab.summary("reed", {}) .startswith("Reed: ")
    assert ab.limits("other", {}) == (None, None)


def test_api_results_pass_through_employer_exclude():
    from legwork import score
    prefs = score.load_prefs()
    prefs["scoring"]["employer_exclude"] = ["Fictional Recruit"]
    job = {"source": "reed", "title": "Trainee Data Analyst", "company": "Fictional Recruit Ltd", "location": "Bristol",
           "description": "", "url": "https://x.example/1"}
    assert score.check_exclude(job, prefs)[0] is True


# ------------------------------------------------------------------ email alerts
@pytest.mark.parametrize("sender,label", [
    ("Civil Service Jobs <noreply@civilservicejobs.service.gov.uk>", "civilservice-alert"),
    ("alerts@mail.totaljobs.com", "totaljobs-alert"),
    ("CV-Library <jobalerts@cv-library.co.uk>", "cvlibrary-alert"),
    ("jobs@charityjob.co.uk", "charityjob-alert"),
    ("no-reply@jobs.ac.uk", "jobsacuk-alert"),
    ("someone@example.org", "email-alert"),
])
def test_alert_sender_labels(sender, label):
    from legwork import email_ingest, jobs_page
    assert email_ingest.source_for_sender(sender) == label
    assert label in jobs_page.SRC and label in jobs_page.FRESH


def test_alert_email_text_ingests_with_label(tmp_path):
    from legwork import email_ingest
    raw = ("Fictional Analyst :: Example Council :: Bristol :: £32,000 :: https://example.org/a/1\n"
           "Records Officer :: Sample University :: Remote :: :: https://example.org/a/2\n")
    rows = email_ingest.parse_lines(raw)
    src = email_ingest.source_for_sender("alerts@totaljobs.com")
    jobs = email_ingest.normalize(rows, src)
    assert [j["source"] for j in jobs] == ["totaljobs-alert"] * 2 and jobs[1]["remote"] == "remote"
    seed = tmp_path / "seed.json"
    assert email_ingest.merge_seed(str(seed), jobs) == (2, 2)


def test_alerts_sweep_prompt_names_new_senders():
    from legwork import dispatch
    p = dispatch.SWEEP_PROMPTS["alerts"]
    for w in ("Civil Service", "Totaljobs", "CV-Library", "CharityJob", "jobs.ac.uk", "civilservice-alert", "jobsacuk-alert"):
        assert w in p


# ------------------------------------------------------------------ portal args
def test_portal_search_args_and_cap(tmp_path, monkeypatch):
    from legwork import portals
    from test_portals import make_portal, result   # tests/ is on sys.path under pytest (no package)
    d = make_portal(tmp_path, board="nhsjobs-search", enabled="true")
    skill = (d / "SKILL.md").read_text(encoding="utf-8") + "\n- `--distance <miles>` - radius.\n- `--pattern <p>` - pattern.\n"
    (d / "SKILL.md").write_text(skill, encoding="utf-8")
    monkeypatch.setattr(portals, "bun_install", lambda d: (True, "ok"))
    monkeypatch.setattr(portals, "bun_exe", lambda: "bun")
    portals.install(str(d), accept_terms=True)
    seen = []

    def runner(argv, cwd, timeout):
        seen.append(argv)
        return 0, json.dumps({"meta": {}, "results": [result("1", "Analyst")]}), ""
    monkeypatch.setattr(portals, "_runner", runner)
    prefs = {"harvest": {"portal_query_cap": 3, "searches": PREFS["harvest"]["searches"] + [["dream", "pmo analyst", "remote"]]},
             "location": {"search_town": "Bristol", "search_radius_miles": 20}}
    portals.harvest(prefs, pause=0)
    qs = [a[a.index("--query") + 1] for a in seen]
    assert qs == ["business analyst", "data analyst", "process analyst"]     # dream first, capped at 3, stop-gap dropped
    assert "--pattern" in seen[0] and seen[0][seen[0].index("--pattern") + 1] == "remote-working"
    local = seen[2]
    assert local[local.index("--location") + 1] == "Bristol" and local[local.index("--distance") + 1] == "20"
    assert "--pattern" not in local


def test_portal_default_cap_is_six():
    from legwork import portals
    s = [["dream", f"t{i}", "local"] for i in range(10)]
    assert len(portals.ordered_searches(s)) == 6
