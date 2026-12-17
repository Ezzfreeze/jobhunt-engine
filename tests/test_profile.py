"""Profile page + `legwork profile`: diff engine, apply-selected, history, settings, uploads, security."""
import json
import shutil
import threading
import time
import types
import urllib.error
import urllib.request

import pytest

from legwork import ai_runner, interview, paths, profile, profile_cli, profile_page


@pytest.fixture()
def prof(in_demo, tmp_path, monkeypatch):
    """A private copy of the demo home (tests write to it) with no AI."""
    h = tmp_path / "home"
    shutil.copytree(in_demo, h)
    monkeypatch.setenv("LEGWORK_HOME", str(h))
    monkeypatch.setattr(profile_page, "PROVIDER", lambda: None)
    return h


def _content():
    return profile.load_content()


def _role(content, title):
    return next(r for r in profile.facts(content)["roles"] if r["title"] == title)


# ------------------------------------------------------------------ diff engine
def test_diff_finds_role_bullet_skill_cert_changes(prof):
    old = _content()
    new = json.loads(json.dumps(old))
    exp = new["variants"]["dream"]["experience"]
    exp.insert(0, ["bullet", "x"])          # malformed leading bullet is ignored
    exp.pop(0)
    exp[0:0] = [["role", "Senior Process Analyst", "Northbrook Distribution", "Jan 2026 - Present"],
                ["bullet", "Leads the process team of four."]]
    first = profile.facts(old)["roles"][0]
    # change dates of the old first role, add and drop a bullet
    for row in exp:
        if row[0] == "role" and row[1] == first["title"]:
            row[3] = "Mar 2023 - Dec 2025"
    i = next(i for i, r in enumerate(exp) if r[0] == "bullet" and r[1] == first["bullets"][0])
    exp[i] = ["bullet", "Rewrote the SOP library."]
    new["skill_groups"]["data"] = [new["skill_groups"]["data"][0], new["skill_groups"]["data"][1] + ", Tableau"]
    new["certs"] = new["certs"] + " | PRINCE2 Foundation"
    ch = profile.cv_diff(old, new)
    kinds = {(c["kind"], c["default"]) for c in ch}
    assert ("role_add", True) in kinds
    assert ("role_dates", True) in kinds
    assert ("bullet_add", True) in kinds and ("bullet_remove", False) in kinds
    assert ("skills_add", True) in kinds and ("certs_add", True) in kinds
    labels = " ".join(c["label"] for c in ch)
    assert "Senior Process Analyst" in labels and "Tableau" in labels and "PRINCE2" in labels


def test_role_removal_is_unticked_by_default(prof):
    old = _content()
    new = json.loads(json.dumps(old))
    exp = new["variants"]["dream"]["experience"]
    rows = profile._role_rows(exp)
    s, e = rows[-1]
    gone = exp[s][1]
    del exp[s:e]
    ch = [c for c in profile.cv_diff(old, new) if c["kind"] == "role_remove"]
    assert len(ch) == 1 and ch[0]["default"] is False and gone in ch[0]["label"]


def test_apply_selected_only_and_keeps_variants_in_step(prof):
    old = _content()
    new = json.loads(json.dumps(old))
    new["variants"]["dream"]["experience"][0:0] = [["role", "Ops Lead", "Acme Ltd", "2026 - Present"], ["bullet", "Runs things."]]
    new["certs"] = new["certs"] + " | Made-up Cert"
    ch = profile.cv_diff(old, new)
    role = next(c for c in ch if c["kind"] == "role_add")
    out = profile.apply_changes(old, ch, [role["id"]])       # cert NOT selected
    for v in ("dream", "stopgap", "allrounder"):
        exp = out["variants"][v]["experience"]
        assert exp[0] == ["role", "Ops Lead", "Acme Ltd", "2026 - Present"]   # newest first
        assert exp[1] == ["bullet", "Runs things."]
    assert "Made-up Cert" not in out["certs"]
    assert old["variants"]["dream"]["experience"][0][1] != "Ops Lead"      # pure: input untouched


def test_apply_removals_and_skills(prof):
    old = _content()
    sk = profile.facts(old)["skills"][0]
    title = profile.facts(old)["roles"][-1]["title"]
    new = json.loads(json.dumps(old))
    for g in new["skill_groups"].values():
        g[1] = ", ".join(x for x in profile._split(g[1], ",") if x != sk)
    for v in new["variants"].values():
        for row in v.get("skills") or []:
            row[2] = ", ".join(x for x in profile._split(row[2], ",") if x != sk)
        exp = v["experience"]
        hit = profile._find_role(exp, profile._role_key(_role(old, title)))
        if hit:
            del exp[hit[0]:hit[1]]
    ch = profile.cv_diff(old, new)
    sel = [c["id"] for c in ch if c["kind"] in ("skills_remove", "role_remove")]
    out = profile.apply_changes(old, ch, sel)
    assert sk not in profile.facts(out)["skills"]
    assert title not in [r["title"] for r in profile.facts(out)["roles"]]


def test_unchanged_cv_gives_no_changes(prof):
    c = _content()
    assert profile.cv_diff(c, json.loads(json.dumps(c))) == []


# ------------------------------------------------------------------ history
def test_restore_removes_profile_file_absent_from_snapshot(prof):
    cv_path = profile.paths.cv_content_path()
    cv_path.unlink(missing_ok=True)
    ts = profile.snapshot("before first CV")
    cv_path.write_text('{"name":"New facts"}', encoding="utf-8")
    preview = profile.restore_preview(ts)
    assert preview["cv"]
    profile.restore(ts)
    assert not cv_path.exists()


def test_legacy_snapshot_without_presence_record_never_deletes(prof):
    cv_path = profile.paths.cv_content_path()
    cv_path.unlink(missing_ok=True)
    ts = profile.snapshot("legacy")
    meta = profile.history_dir() / ts / "meta.json"
    data = json.loads(meta.read_text(encoding="utf-8"))
    data.pop("tracked")
    meta.write_text(json.dumps(data), encoding="utf-8")
    cv_path.write_text('{"name":"New facts"}', encoding="utf-8")
    assert profile.restore_preview(ts)["absent"] == []
    profile.restore(ts)
    assert cv_path.exists()


def test_story_only_change_is_offered_and_restored_by_cli(prof):
    from legwork import profile_cli
    story_path = profile.paths.profile_dir() / "stories.json"
    story_path.write_text('{"stories":[{"title":"A"}]}', encoding="utf-8")
    ts = profile.snapshot("A")
    story_path.write_text('{"stories":[{"title":"B"}]}', encoding="utf-8")
    lines = []
    args = type("A", (), {"ts": ts, "yes": True})()
    rc = profile_cli.restore(args, input_fn=lambda *_: "y", out=lines.append)
    assert rc == 0 and any("Story bank" in line for line in lines)
    assert json.loads(story_path.read_text(encoding="utf-8")) == {"stories": [{"title": "A"}]}


def test_restore_preview_and_restore_include_story_bank(prof):
    story_path = profile.paths.profile_dir() / "stories.json"
    story_path.write_text('{"stories":[{"title":"Earlier"}]}', encoding="utf-8")
    ts = profile.snapshot("story bank A")
    story_path.write_text('{"stories":[{"title":"Later"}]}', encoding="utf-8")
    preview = profile.restore_preview(ts)
    assert preview["stories"] is True
    profile.restore(ts)
    assert json.loads(story_path.read_text(encoding="utf-8")) == {"stories": [{"title": "Earlier"}]}


def test_snapshot_restore_and_prune(prof, monkeypatch):
    old = profile.load_prefs()
    new, errs = profile.apply_settings(old, {"floor": "33000"})
    assert not errs
    ts = profile.save_prefs(new, "test change")
    assert profile.load_prefs()["salary"]["floor"] == 33000
    prev = profile.restore_preview(ts)
    assert any("salary.floor" in x for x in prev["settings"])
    safety = profile.restore(ts)
    assert profile.load_prefs()["salary"]["floor"] == old["salary"]["floor"]
    assert {h["ts"] for h in profile.history()} >= {ts, safety}
    monkeypatch.setattr(profile, "HISTORY_KEEP", 3)
    for i in range(5):
        profile.snapshot(f"n{i}")
    assert len(profile.history()) == 3
    with pytest.raises(ValueError):
        profile.restore_preview("../../etc")


# ------------------------------------------------------------------ settings
def test_settings_validation(prof):
    p = profile.load_prefs()
    _, errs = profile.apply_settings(p, {"floor": "abc"})
    assert errs and "number" in errs[0]
    _, errs = profile.apply_settings(p, {"floor": "40000", "target": "30000"})
    assert any("target" in e for e in errs)
    _, errs = profile.apply_settings(p, {"radius": "999"})
    assert errs
    _, errs = profile.apply_settings(p, {"main_titles": []})
    assert any("at least one" in e for e in errs)
    new, errs = profile.apply_settings(p, {"main_titles": ["Process Lead", "process lead", " Data Analyst "],
                                           "employer_exclude": "Acme, Foo Ltd", "remote_ok": False, "cv_template": "Bad Name!"})
    assert any("cv_template" in e for e in errs)
    new, errs = profile.apply_settings(p, {"main_titles": ["Process Lead", "process lead", " Data Analyst "],
                                           "employer_exclude": "Acme, Foo Ltd", "remote_ok": False})
    assert not errs
    assert new["tracks"]["dream"]["titles"] == ["process lead", "data analyst"]
    assert new["scoring"]["employer_exclude"] == ["acme", "foo ltd"] and new["location"]["remote_ok"] is False
    assert profile.settings_diff(p, new)


# ------------------------------------------------------------------ inline edit
def test_inline_edit_validates_and_propagates(prof):
    c = _content()
    exp = c["variants"]["dream"]["experience"]
    i = next(i for i, r in enumerate(exp) if r[0] == "bullet")
    old_text = exp[i][1]
    new = profile.edit_everywhere(c, f"variants.dream.experience.{i}.1", "  Rewrote it  ")
    assert new["variants"]["dream"]["experience"][i][1] == "Rewrote it"
    for v in ("stopgap", "allrounder"):   # same line in the other variants follows
        assert old_text not in [r[1] for r in new["variants"][v]["experience"] if r[0] == "bullet"] or \
            "Rewrote it" in [r[1] for r in new["variants"][v]["experience"]]
    for bad in ("rules.x", "variants.dream.experience.0.9", "__class__"):
        with pytest.raises(ValueError):
            profile.edit_field(c, bad, "x")
    with pytest.raises(ValueError):
        profile.edit_field(c, "name", "")
    with pytest.raises(ValueError):
        profile.edit_field(c, "name", "bad\x07name")


# ------------------------------------------------------------------ uploads
def test_upload_sanitising(prof):
    assert profile.safe_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert profile.safe_filename("C:\\Users\\x\\My CV (2026).docx") == "My_CV_2026_.docx"
    for bad in ("cv.exe", "cv", "cv.pdf.exe"):
        with pytest.raises(ValueError):
            profile.safe_filename(bad)
    with pytest.raises(ValueError):
        profile.store_upload("cv.txt", b"")
    with pytest.raises(ValueError):
        profile.store_upload("cv.txt", b"x" * (profile.UPLOAD_MAX_BYTES + 1))
    p = profile.store_upload("..\\..\\evil.txt", b"hello")
    assert p.parent == (paths.profile_dir() / "uploads").resolve() and p.name.endswith("_evil.txt")


def _wait(jid):
    for _ in range(100):
        j = profile.job_get(jid)
        if j["state"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("job never finished")


def test_upload_job_diff_then_apply(prof):
    c = _content()
    f = profile.facts(c)
    text = "\n".join([f["name"], "alex.m2@example.com", "Process Analyst  Acme Ltd  Jan 2026 - Present",
                      "- Ran the weekly KPI pack.", "Skills: Power BI, SQL"])
    code, r = profile_page.handle_upload("new_cv.txt", text.encode())
    assert code == 200 and r["ok"]
    j = _wait(r["job"])
    assert j["state"] == "done", j
    pub = profile_page.public_job(j)
    assert "_new_content" not in pub["result"] and pub["result"]["changes"]
    adds = [c_["id"] for c_ in j["result"]["changes"] if c_["default"]]
    code, out = profile_page.handle_action({"action": "apply_cv", "job": r["job"], "selected": adds})
    assert code == 200 and out["applied"] == len(adds)
    assert profile.history()   # snapshot written before the save
    # removals were not ticked, so every old role survives
    assert {x["title"] for x in f["roles"]} <= {x["title"] for x in profile.facts(_content())["roles"]}


# ------------------------------------------------------------------ interview
def test_interview_remap_diff_and_save(prof):
    qs = [q for _, q in interview.FIXED]
    qa = [{"q": q, "a": ""} for q in qs]
    qa[4]["a"] = "33000 / 39000"
    code, r = profile_page.handle_action({"action": "remap", "answers": qa})
    assert code == 200
    j = _wait(r["job"])
    assert any("salary.floor" in x for x in j["result"]["diff"])
    code, _ = profile_page.handle_action({"action": "save_remap", "job": r["job"]})
    assert code == 200
    assert profile.load_prefs()["salary"]["floor"] == 33000
    assert profile.interview_answers()[4]["a"] == "33000 / 39000"


def test_custom_questions_without_ai_change_nothing(prof):
    code, r = profile_page.handle_action({"action": "remap", "answers": [{"q": "What drives you?", "a": "Data"}]})
    j = _wait(r["job"])
    assert j["result"]["diff"] == [] and "No AI" in j["result"]["note"]


def test_interview_with_fake_ai(prof, monkeypatch):
    fake = ai_runner.FakeProvider(fn=lambda p: {"salary_floor": 36000, "dream_titles": ["process lead"]}
                                  if "INTERVIEW_MAPPING" in p else {"questions": ["Q1?", "Q2?"]})
    monkeypatch.setattr(profile_page, "PROVIDER", lambda: fake)
    code, r = profile_page.handle_action({"action": "questions"})
    assert _wait(r["job"])["result"]["questions"] == ["Q1?", "Q2?"]
    code, r = profile_page.handle_action({"action": "remap", "answers": [{"q": "Q1?", "a": "lead a process team"}]})
    d = _wait(r["job"])["result"]["diff"]
    assert any("salary.floor" in x for x in d) and any("process lead" in x for x in d)


# ------------------------------------------------------------------ nudges
def _stats(remote=(0, 7), hybrid_prog=2, hi=(0, 0)):
    row = lambda cat, n, p, d=0: {"cat": cat, "n": n, "progressed": p, "declined": d, "ghosted": 0, "awaiting": n - p - d}
    return {"dims": {"workstyle": {"rows": [row("remote", remote[1], remote[0]), row("hybrid", 5, hybrid_prog)]},
                     "pay_band": {"rows": [row("£45k+", hi[1], hi[0])] if hi[1] else []},
                     "role_family": {"rows": [row("Supervision & site", 6, 0, 4)]}}}


def test_nudges_logic(prof):
    p = profile.load_prefs()
    ids = {n["id"] for n in profile.nudges(p, stats=_stats())}
    assert "widen_local" in ids and any(i.startswith("family_") for i in ids)
    assert "widen_local" not in {n["id"] for n in profile.nudges(p, stats=_stats(remote=(1, 7)))}
    assert "widen_local" not in {n["id"] for n in profile.nudges(p, stats=_stats(remote=(0, 3)))}
    p["salary"]["target"] = 48000
    assert "pay_target" in {n["id"] for n in profile.nudges(p, stats=_stats(hi=(0, 6)))}
    new = profile.apply_nudge(p, {"widen_local": True, "salary_target": 40000})
    assert new["salary"]["target"] == 40000 and new["location"]["hybrid_ok"] is True
    assert any(s[2] == "local" for s in new["harvest"]["searches"])
    old = paths.cv_content_path()
    import os
    t = time.time() - 100 * 86400
    os.utime(old, (t, t))
    assert "cv_stale" in {n["id"] for n in profile.nudges(p, stats={})}


# ------------------------------------------------------------------ page + HTTP security
def test_page_renders_all_cards(prof):
    body, script = profile_page.build()
    for s in ("Your CV", "What you want", "Quick settings", "History", "Upload a new CV", "Profile"):
        assert s in body
    assert 'href="/cv-studio"' in body and 'id="tplfilter"' not in body
    assert 'name="cv_template"' not in body and 'id="pfdata"' not in body
    studio, studio_script = profile_page.build_studio()
    assert 'templates are coming soon' in studio or 'id="tplfilter"' in studio
    assert 'name="floor"' not in studio and 'id="cvfile"' not in studio
    assert 'fileIn.addEventListener' not in studio_script
    assert "</script" not in studio.split('id="pfdata">')[1].split("</script>")[0]


def test_studio_and_profile_save_independently(prof):
    original = profile.load_prefs()
    settings = profile.settings_view(original)
    layout = 'modern' if settings['cv_template'] != 'modern' else 'classic'
    action = {'action': 'settings_save', 'form': {'cv_template': layout}}
    assert profile_page.handle_action(action)[1]['saved']
    after = profile.load_prefs()
    assert after['cv']['template'] == layout
    assert {k: v for k, v in after.items() if k != 'cv'} == {k: v for k, v in original.items() if k != 'cv'}
    action['form'] = {'town': 'Pembroke'}
    assert profile_page.handle_action(action)[1]['saved']
    assert profile.load_prefs()['cv'] == after['cv']


def test_template_adapter_guard(prof, monkeypatch):
    import sys
    import legwork
    monkeypatch.setitem(sys.modules, "legwork.cv_render", None)   # simulate "not installed"
    monkeypatch.delattr(legwork, "cv_render", raising=False)       # (the real module may already be imported)
    assert profile.templates() is None and profile.template_preview("x") is None
    fake = types.SimpleNamespace(list_templates=lambda: [{"name": "modern", "label": "Modern", "ats_safe": False,
                                                          "palettes": [{"name": "navy"}], "photo": True}],
                                 preview=lambda c, t, p, ph: f"<html>{t}-{p}</html>")
    monkeypatch.setitem(sys.modules, "legwork.cv_render", fake)
    import legwork
    monkeypatch.setattr(legwork, "cv_render", fake, raising=False)
    t = profile.templates()
    assert t == [{"name": "modern", "label": "Modern", "ats_safe": False, "photo": True, "palettes": ["navy"],
                  "description": ""}]
    assert profile.template_preview("modern", "navy") == "<html>modern-navy</html>"


@pytest.fixture()
def server(prof):
    from http.server import ThreadingHTTPServer
    from legwork import app
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    port = srv.server_address[1]
    old = app.PORT
    app.PORT = port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()
    app.PORT = old


def _post(url, body, headers):
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_profile_http_security_and_flow(server):
    body = json.dumps({"action": "settings_preview", "form": {"floor": "31000"}}).encode()
    ok_h = {"Content-Type": "application/json", "X-Legwork": "1"}
    assert _post(server + "/profile/action", body, {**ok_h, "Origin": "http://evil.example"})[0] == 403
    assert _post(server + "/profile/action", body, {"Content-Type": "application/json"})[0] == 403   # no header
    code, r = _post(server + "/profile/action", body, ok_h)
    assert code == 200 and any("salary.floor" in x for x in r["diff"])
    # multipart upload end to end
    b = "----jhtest"
    mp = (f"--{b}\r\nContent-Disposition: form-data; name=\"cv\"; filename=\"../x/cv.txt\"\r\n"
          f"Content-Type: text/plain\r\n\r\nAlex Morgan\r\nSkills: SQL\r\n--{b}--\r\n").encode()
    code, r = _post(server + "/profile/upload", mp, {"Content-Type": f"multipart/form-data; boundary={b}", "X-Legwork": "1"})
    assert code == 200 and r["ok"]
    _wait(r["job"])
    with urllib.request.urlopen(server + "/profile/job/" + r["job"], timeout=10) as resp:
        j = json.loads(resp.read())
    assert j["state"] == "done" and "_new_content" not in j["result"]
    code, r = _post(server + "/profile/upload", mp.replace(b"cv.txt", b"cv.exe"),
                    {"Content-Type": f"multipart/form-data; boundary={b}", "X-Legwork": "1"})
    assert code == 400
    with urllib.request.urlopen(server + "/profile", timeout=10) as resp:
        html = resp.read().decode()
    assert resp.status == 200 and "What you want" in html and 'href="/profile" class="on"' in html


# ------------------------------------------------------------------ CLI
def test_cli_set_history_restore(prof, capsys):
    a = types.SimpleNamespace(pact="set", key="floor", value="34500", yes=True)
    assert profile_cli.run(a) == 0
    assert profile.load_prefs()["salary"]["floor"] == 34500
    ts = profile.history()[0]["ts"]
    assert profile_cli.run(types.SimpleNamespace(pact="history")) == 0
    assert profile_cli.run(types.SimpleNamespace(pact="restore", ts=ts, yes=True)) == 0
    assert profile.load_prefs()["salary"]["floor"] != 34500
    assert profile_cli.run(types.SimpleNamespace(pact="set", key="nope", value="1", yes=True)) == 2
    assert profile_cli.run(types.SimpleNamespace(pact="show")) == 0


def test_cli_setup_update(prof, tmp_path, monkeypatch):
    cv = tmp_path / "cv.txt"
    cv.write_text("Alex Morgan\nalex.morgan@example.com\nProcess Analyst  Acme Ltd  Jan 2026 - Present\n"
                  "- Ran the weekly KPI pack.\nSkills: SQL, Tableau\n", encoding="utf-8")
    from legwork import cli
    rc = cli.main(["setup", "--update", "--cv", str(cv), "--provider", "none", "--yes"])
    assert rc in (0, 1)
    rc = cli.main(["setup", "--update", "--cv", str(tmp_path / "missing.pdf"), "--provider", "none", "--yes"])
    assert rc == 2


def test_todo_placeholders_never_offered(prof):
    old = _content()
    new = json.loads(json.dumps(old))
    new["certs"] = "TODO certifications (or leave empty)"
    new["name"] = "TODO your name"
    new["variants"]["dream"]["experience"][0:0] = [["role", "Analyst", "TODO organisation", "2026 - Present"],
                                                   ["bullet", "TODO what you did - copy from your CV"]]
    ch = profile.cv_diff(old, new)
    assert not any("TODO certifications" in c["label"] or c["kind"] == "name" for c in ch)
    role = next(c for c in ch if c["kind"] == "role_add")
    assert role["default"] is False and role["role"]["bullets"] == []
