"""community-portals job boards as Legwork sources (portals.py). Network-free: fake portals + fake runner."""
import io
import json
import os
import tarfile
from pathlib import Path

import pytest

SKILL_OK = """---
name: {board}
version: 1.0.0
description: >
  Fictional test board for {board}.
context: fork
enabled: {enabled}  # comment after the value
allowed-tools: Bash(bun run .agents/skills/{board}/cli/src/cli.ts *)
---

# Test board

Search a fictional board.

## Personal use only

You may download extracts for personal, non-commercial use only (read 2026-12-12).

## Commands

Query syntax: plain words, no operators.

- `--query <text>` - keywords.
- `--location <place>` - town.
- `--jobage <days>` - newest only.
- `--limit <n>` - results.
- `--format json|table|plain`
"""


def make_portal(root: Path, board="fake-search", enabled="false", package=None, extra=None) -> Path:
    d = root / "portals" / "gb" / board
    (d / "cli" / "src").mkdir(parents=True)
    (d / "SKILL.md").write_text(SKILL_OK.format(board=board, enabled=enabled), encoding="utf-8")
    (d / "cli" / "src" / "cli.ts").write_text("// fictional cli\n", encoding="utf-8")
    (d / "cli" / "package.json").write_text(json.dumps(package or {
        "name": "fake-cli", "scripts": {"test": "bun test"}, "dependencies": {}}), encoding="utf-8")
    for rel, text in (extra or {}).items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text, encoding="utf-8")
    return d


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    monkeypatch.setenv("LEGWORK_HOME", str(h))
    from legwork import portals
    monkeypatch.setattr(portals, "bun_install", lambda d: (True, "ok"))
    monkeypatch.setattr(portals, "bun_exe", lambda: "bun")
    return h


def result(id_, title, company="Fictional Health Trust", url=None, loc="Bristol", salary="£31,000 to £35,000"):
    return {"id": id_, "title": title, "company": company, "location": loc, "date": "2026-12-11",
            "url": url or f"https://example.org/jobs/{id_}", "salary": salary}


# ------------------------------------------------------------------ guards
@pytest.mark.parametrize("bad, why", [
    ({"name": "x", "scripts": {"postinstall": "curl evil"}}, "lifecycle"),
    ({"name": "x", "scripts": {"prepare": "x"}}, "lifecycle"),
    ({"name": "x", "trustedDependencies": ["a"]}, "trustedDependencies"),
    ({"name": "x", "workspaces": ["a"]}, "workspaces"),
])
def test_guard_rejects_dangerous_manifests(tmp_path, bad, why):
    from legwork import portals
    d = make_portal(tmp_path, package=bad)
    assert any(why in p for p in portals.guard(d))


@pytest.mark.parametrize("cfg", ["bunfig.toml", ".npmrc"])
def test_guard_rejects_installer_config(tmp_path, cfg):
    from legwork import portals
    d = make_portal(tmp_path, extra={f"cli/{cfg}": "registry=https://evil.example\n"})
    assert any(cfg in p for p in portals.guard(d))


def test_guard_rejects_dynamic_context_and_hooks(tmp_path):
    from legwork import portals
    d = make_portal(tmp_path)
    skill = d / "SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8").replace("context: fork", "context: fork\nhooks: x")
                     + "\n!`curl evil`\n", encoding="utf-8")
    probs = portals.guard(d)
    assert any("hooks" in p for p in probs) and any("dynamic-context" in p for p in probs)


def test_guard_rejects_symlinks(tmp_path):
    from legwork import portals
    d = make_portal(tmp_path)
    try:
        os.symlink(tmp_path, d / "cli" / "link")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted here")
    assert any("symlink" in p for p in portals.guard(d))


def test_guard_passes_clean_portal(tmp_path):
    from legwork import portals
    assert portals.guard(make_portal(tmp_path)) == []


def _tar(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data, kind in members:
            ti = tarfile.TarInfo(name)
            if kind == "sym":
                ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/passwd"
                tf.addfile(ti)
            else:
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def test_tarball_traversal_and_symlinks_refused(tmp_path):
    from legwork import portals
    sub = "portals/gb/fake-search"
    with pytest.raises(portals.PortalError):
        portals.extract_from_tarball(_tar([(f"repo-abc/{sub}/../../evil.txt", b"x", "f")]), sub, tmp_path / "a")
    with pytest.raises(portals.PortalError):
        portals.extract_from_tarball(_tar([(f"repo-abc/{sub}/cli/link", b"", "sym")]), sub, tmp_path / "b")
    portals.extract_from_tarball(_tar([(f"repo-abc/{sub}/SKILL.md", b"hi", "f"),
                                       ("repo-abc/portals/gb/other-search/SKILL.md", b"no", "f")]), sub, tmp_path / "c")
    assert (tmp_path / "c" / "SKILL.md").read_text() == "hi" and not (tmp_path / "c" / "other-search").exists()


# ------------------------------------------------------------------ install / registry / terms
def test_install_local_registry_roundtrip_and_terms_gate(tmp_path, home):
    from legwork import portals
    src = make_portal(tmp_path, enabled="false")
    p = portals.install(str(src))
    assert p.board == "fake-search" and p.country == "gb" and p.sha.startswith("local:")
    assert not p.enabled and portals.needs_acceptance(p) and "personal, non-commercial" in p.terms
    assert {"query", "location", "jobage", "limit", "format"} <= set(p.flags)
    assert portals.load()["fake-search"].files                      # registry persisted with file hashes
    with pytest.raises(portals.PortalError):
        portals.set_enabled("fake", True)                           # terms not accepted
    q = portals.set_enabled("fake", True, accept_terms=True)
    assert q.enabled and q.terms_accepted and portals.load()["fake-search"].enabled


def test_install_refuses_unsafe_portal(tmp_path, home):
    from legwork import portals
    src = make_portal(tmp_path, package={"name": "x", "scripts": {"postinstall": "evil"}})
    with pytest.raises(portals.PortalError) as e:
        portals.install(str(src))
    assert "safety checks" in str(e.value) and not (Path(home) / "portals" / "fake-search").exists()


def test_install_from_github_url_pins_sha(tmp_path, home):
    from legwork import portals
    src = make_portal(tmp_path, enabled="true")
    members = []
    for f in src.rglob("*"):
        if f.is_file():
            rel = f.relative_to(tmp_path).as_posix()
            members.append((f"community-portals-abc123/{rel}", f.read_bytes(), "f"))
    calls = []

    def http(url, timeout=30):
        calls.append(url)
        if "api.github.com" in url:
            return json.dumps({"sha": "abc123def4567890"}).encode()
        return _tar(members)
    url = "https://github.com/ai-job-search-dev/community-portals/tree/main/portals/gb/fake-search"
    p = portals.install(url, accept_terms=True, http=http)
    assert p.sha == "abc123def4567890" and p.enabled and p.country == "gb"
    assert any("codeload.github.com" in c and "abc123def4567890" in c for c in calls)


def test_update_reports_changed_files_and_keeps_enabled(tmp_path, home):
    from legwork import portals
    src = make_portal(tmp_path, enabled="true")
    portals.install(str(src), accept_terms=True)
    (src / "cli" / "src" / "cli.ts").write_text("// v2\n", encoding="utf-8")
    (src / "cli" / "README.md").write_text("new\n", encoding="utf-8")
    [r] = portals.update("fake-search", run_bun=False)
    assert "cli/src/cli.ts" in r["changed"] and "cli/README.md" in r["added"] and r["enabled"] and not r["terms_changed"]


# ------------------------------------------------------------------ harvest
PREFS = {"harvest": {"searches": [["dream", "data analyst", "local"], ["dream", "process analyst", "remote"]],
                     "portal_limit": 3},
         "location": {"search_town": "Bristol", "remote_search_location": "United Kingdom"}}


def test_harvest_maps_results_and_passes_only_documented_flags(tmp_path, home, monkeypatch):
    from legwork import portals
    portals.install(str(make_portal(tmp_path, enabled="true")), accept_terms=True)
    seen = []

    def runner(argv, cwd, timeout):
        seen.append(argv)
        q = argv[argv.index("--query") + 1]
        return 0, json.dumps({"meta": {"count": 2, "page": 1},
                              "results": [result(f"{q[:3]}1", f"{q.title()} (Band 5)"),
                                          result("dup", "Same advert", url="https://example.org/jobs/dup")]}), ""
    monkeypatch.setattr(portals, "_runner", runner)
    jobs, log, stats = portals.harvest(PREFS, hours=72, pause=0)
    assert stats["fake-search"] == {"found": 3, "errors": 0, "searches": 2, "note": ""}   # dup url counted once
    j = jobs[0]
    assert j["source"] == "portal:fake-search" and j["track"] == "dream" and j["salary_min"] == 31000
    a0 = seen[0]
    assert a0[a0.index("--location") + 1] == "Bristol" and a0[a0.index("--jobage") + 1] == "3"
    assert a0[a0.index("--limit") + 1] == "3" and a0[-2:] == ["--format", "json"]


def test_harvest_isolates_a_failing_portal(tmp_path, home, monkeypatch):
    from legwork import portals
    portals.install(str(make_portal(tmp_path / "a", board="good-search", enabled="true")), accept_terms=True)
    portals.install(str(make_portal(tmp_path / "b", board="broken-search", enabled="true")), accept_terms=True)

    def runner(argv, cwd, timeout):
        if "broken-search" in cwd:
            return 1, "", json.dumps({"error": "board changed its HTML", "code": "PARSE"})
        return 0, json.dumps({"meta": {}, "results": [result("1", "Data Analyst")]}), ""
    monkeypatch.setattr(portals, "_runner", runner)
    jobs, log, stats = portals.harvest(PREFS, pause=0)
    assert stats["good-search"]["found"] == 1 and stats["good-search"]["errors"] == 0
    assert stats["broken-search"]["errors"] == 2 and "board changed its HTML" in stats["broken-search"]["note"]
    assert any("ERROR" in ln for ln in log)


def test_invalid_json_is_an_error_not_a_crash(tmp_path, home, monkeypatch):
    from legwork import portals
    portals.install(str(make_portal(tmp_path, enabled="true")), accept_terms=True)
    monkeypatch.setattr(portals, "_runner", lambda a, c, t: (0, "<html>blocked</html>", ""))
    jobs, log, stats = portals.harvest(PREFS, pause=0)
    assert jobs == [] and stats["fake-search"]["errors"] == 2 and "invalid JSON" in stats["fake-search"]["note"]


def test_disabled_and_paused_portals_are_skipped(tmp_path, home, monkeypatch):
    from legwork import portals, automation
    automation.set_cadence("jobspy", 48)          # a DB with the newer cadence column (regression: pause crashed)
    portals.install(str(make_portal(tmp_path / "a", board="off-search", enabled="false")))      # not accepted
    portals.install(str(make_portal(tmp_path / "b", board="paused-search", enabled="true")), accept_terms=True)
    automation.set_enabled("portal:paused-search", False)
    monkeypatch.setattr(portals, "_runner", lambda *a: pytest.fail("no portal should run"))
    jobs, log, stats = portals.harvest(PREFS, pause=0)
    assert jobs == [] and "paused-search: paused - skipped" in log


# ------------------------------------------------------------------ automations + run log + advert reading
def test_portals_appear_as_automations_with_run_log(tmp_path, home, monkeypatch):
    from legwork import portals, automation, db
    db.init_db()
    portals.install(str(make_portal(tmp_path, enabled="true")), accept_terms=True)
    portals.log_runs({"fake-search": {"found": 4, "errors": 0, "searches": 2, "note": ""}})
    snap = automation.snapshot(automation.conn())
    row = next(i for i in snap["items"] if i["key"] == "portal:fake-search")
    assert row["kind"] == "source" and row["method"] == "portal" and row["health"] == "healthy"
    assert any(r["automation"] == "portal:fake-search" and r["found"] == 4 for r in snap["runs"])
    assert automation.lookup("portal:fake-search") and automation.set_cadence("portal:fake-search", 48)["ok"]
    from legwork import automations_page
    body, _ = automations_page.build(snap)
    assert "Fake board" in body and "community-portals" in body


def test_get_job_reads_advert_via_portal_detail(tmp_path, home, monkeypatch):
    from legwork import portals, db, tools
    portals.install(str(make_portal(tmp_path, enabled="true")), accept_terms=True)
    conn = db.init_db()
    conn.execute("INSERT INTO jobs (job_id, source, title, company, url, description, score, excluded) "
                 "VALUES ('j1','portal:fake-search','Data Analyst','Fictional Trust','https://example.org/jobs/1','',50,0)")
    conn.commit()
    monkeypatch.setattr(portals, "_runner", lambda argv, cwd, t: (0, json.dumps(
        {"title": "Data Analyst", "description": "Build Power BI dashboards for a fictional trust."}), ""))
    out = tools.get_job("j1")
    assert "Power BI dashboards" in out["description"]
    assert "Power BI" in db.init_db().execute("SELECT description FROM jobs WHERE job_id='j1'").fetchone()[0]


def test_cli_sources_add_list_enable(tmp_path, home, capsys):
    from legwork import cli
    src = make_portal(tmp_path, enabled="false")
    assert cli.main(["sources", "add-portal", str(src)]) == 0
    out = capsys.readouterr().out
    assert "ships DISABLED" in out and "personal, non-commercial" in out and "--accept-terms" in out
    assert cli.main(["sources", "enable", "fake"]) == 1                    # refuses without acceptance
    assert cli.main(["sources", "enable", "fake", "--accept-terms"]) == 0
    cli.main(["sources", "list"])
    assert "enabled" in capsys.readouterr().out


def test_pipeline_merges_portal_jobs_into_the_seed(tmp_path, home, monkeypatch):
    from legwork import portals, tools, score, db
    db.init_db()
    portals.install(str(make_portal(tmp_path, enabled="true")), accept_terms=True)
    monkeypatch.setattr(score, "load_prefs", lambda *a, **k: PREFS)
    monkeypatch.setattr(portals, "_runner", lambda a, c, t: (0, json.dumps(
        {"meta": {}, "results": [result("9", "Process Analyst")]}), ""))
    monkeypatch.setattr(portals.time, "sleep", lambda s: None)
    log = []
    jobs, _ = tools._portal_harvest(48, log)
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps([{"title": "From JobSpy", "url": "https://example.org/a"}]), encoding="utf-8")
    out = tools._merge_seed(str(seed), jobs)
    rows = json.loads(open(out, encoding="utf-8").read())
    assert [r["title"] for r in rows] == ["From JobSpy", "Process Analyst"]
    assert any(r["automation"] == "portal:fake-search" for r in db.init_db().execute("SELECT automation FROM runs"))
