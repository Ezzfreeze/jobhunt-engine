"""CV Studio: designs from the person's AI - safety, versions, saving, endpoints, CLI and MCP."""
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from legwork import ai_runner, cv_designs, cv_render, profile


TEAL = {"name": "Teal sidebar", "summary": "Two columns with a teal sidebar",
        "layout": {"structure": "sidebar", "sidebar_sections": ["skills", "education"], "contact_in": "sidebar",
                   "header_in_main": True},
        "colours": {"accent": "#0f5e63", "side_bg": "#0f5e63", "side_ink": "#ffffff", "side_muted": "#d9ecec"},
        "fonts": {"heading": "serif", "body": "sans"},
        "css": ".side-bg{display:block;background:var(--side-bg)}.cols{display:grid;grid-template-columns:64mm 1fr}"
               ".side{color:var(--side-ink);padding:12mm 7mm}.main{padding:12mm}.name{font-size:24pt;color:var(--accent)}"}
CLASSIC = {"name": "Plain serif", "summary": "Single column, serif headings",
           "layout": {"structure": "single", "section_order": ["profile", "experience", "skills"]},
           "colours": {"accent": "#1f3a68"}, "fonts": {"heading": "serif", "body": "serif"},
           "css": ".sec-title{border-bottom:1pt solid var(--rule);text-transform:uppercase;letter-spacing:1pt}"
                  ".role-org::before{content:'·'}"}


@pytest.fixture()
def fake_ai(home, monkeypatch):
    prov = ai_runner.FakeProvider(replies=[])
    monkeypatch.setattr(cv_designs, "pick_provider", lambda name=None: ("fake", prov))
    return prov


# ------------------------------------------------------------------ sanitiser
@pytest.mark.parametrize("css", [
    "@import 'evil.css';",
    ".name{background:url(http://evil.example/x.png)}",
    ".name{width:expression(alert(1))}",
    ".name{background:javascript:alert(1)}",
    ".name{behavior:url(x.htc)}",
    ".name{-moz-binding:x}",
    r".name{content:'\41'}",
    ".name{color:red}</style><script>alert(1)</script>",
    ".name::after{content:attr(data-x)}",
    "@font-face{font-family:x;src:local(x)}",
])
def test_sanitiser_rejects_dangerous_css(css):
    with pytest.raises(cv_designs.DesignError):
        cv_designs.sanitise_css(css, "tpl-x")


def test_sanitiser_drops_unknown_selectors_properties_and_text_injection():
    css, notes = cv_designs.sanitise_css(
        ".name{color:var(--accent)}.evil{color:red}.name{transform:rotate(3deg)}"
        ".sec-title::before{content:'HIRE ME'}.role-org::before{content:'·'}.main{position:fixed}"
        ".sec{display:none}.side-bg{display:none}@media print{.name{color:red}}", "tpl-x")
    assert "body.tpl-x .name{color:var(--accent)}" in css
    assert ".evil" not in css and "transform" not in css and "HIRE ME" not in css and "fixed" not in css
    assert "content:'·'" in css and "body.tpl-x .side-bg{display:none}" in css
    assert "body.tpl-x .sec{" not in css                                   # can't hide CV content
    joined = " | ".join(notes)
    for bit in (".evil", "transform", "HIRE ME", "position", "display: none", "@media"):
        assert bit in joined


def test_sanitiser_scopes_body_rules_and_limits_size():
    css, _ = cv_designs.sanitise_css("body{font-size:10pt}.cv .name{color:#000}", "tpl-my-x")
    assert "body.cv.tpl-my-x{font-size:10pt}" in css and "body.cv.tpl-my-x .name" in css
    with pytest.raises(cv_designs.DesignError):
        cv_designs.sanitise_css(".name{color:red}" * 3000, "tpl-x")


# ------------------------------------------------------------------ layout / checks
def test_ats_is_computed_not_claimed():
    lay, _ = cv_designs.validate_layout({"structure": "sidebar", "ats_safe": True})
    assert cv_designs.ats_safe(lay, "") is False                          # AI can't claim ATS-safety
    single, _ = cv_designs.validate_layout({"structure": "single"})
    assert cv_designs.ats_safe(single, ".sec{margin:2pt}") is True
    assert cv_designs.ats_safe(single, ".main{column-count:2}") is False
    assert cv_designs.ats_safe(single, ".cols{grid-template-columns:1fr 1fr}") is False


def test_layout_and_colour_validation():
    lay, notes = cv_designs.validate_layout({"structure": "three-col", "sidebar_sections": ["experience", "nope"]})
    assert lay["structure"] == "single" and notes
    cols, notes = cv_designs.validate_colours({"accent": "red", "ink": "#123456", "evil": "#000"})
    assert cols["ink"] == "#123456" and cols["accent"].startswith("#") and "evil" not in cols and notes


def test_contrast_report_flags_low_contrast():
    rep = cv_designs.contrast_report({"ink": "#bbbbbb", "muted": "#4a5260", "accent": "#1f3a68",
                                      "accent_text": "#ffffff"}, {"structure": "single"})
    body = next(r for r in rep if r["label"] == "Body text")
    assert body["ok"] is False and body["ratio"] < 4.5


# ------------------------------------------------------------------ drafts, refine, save
def test_design_refine_versions_and_retry(fake_ai):
    bad = dict(TEAL, css=".name{background:url(http://x)}")
    fake_ai.replies[:] = [bad, TEAL, dict(TEAL, name="Teal v2", css=TEAL["css"] + ".sec-title{letter-spacing:1pt}")]
    d = cv_designs.design("two columns with a teal sidebar", "sidebar")
    assert len(fake_ai.prompts) == 2 and "REJECTED" in fake_ai.prompts[1]   # one automatic fix-up round
    assert d["now"]["ats_safe"] is False and d["now"]["name"] == "Teal sidebar"
    assert "never write CV content" in fake_ai.prompts[0]
    d = cv_designs.design("more space between headings", draft_id=d["id"])
    assert [v["n"] for v in d["versions"]] == [0, 1] and d["current"] == 1
    assert "two columns with a teal sidebar" in fake_ai.prompts[-1]        # earlier requests are carried along
    d = cv_designs.set_version(d["id"], 0)
    assert d["current"] == 0
    html_ = cv_designs.preview_draft(d["id"])
    assert "tpl-my-draft" in html_ and "letter-spacing:1pt" not in html_
    assert "Alex Morgan" in html_                                            # content from the CV facts, not the AI


def test_design_summary_clips_on_a_word_boundary(fake_ai):
    body = ("widely spaced " * 25)[:300]
    assert len(body) == 300
    cut = cv_designs._clip(body, 280)
    assert cut == body[:279] + "…"                              # cut on a whole word, not mid-word
    assert cv_designs._clip("Two columns, teal sidebar", 280) == "Two columns, teal sidebar"
    # the summary limit is 280 now: a 250-char summary survives where the old 200-char slice truncated it
    medium = ("two column teal sidebar design with roomy spacing " * 6)[:250].rstrip()
    fake_ai.replies[:] = [dict(CLASSIC, summary=medium)]
    d = cv_designs.design("plain serif", "classic")
    assert d["now"]["summary"] == medium and len(medium) > 200


def test_design_rejected_twice_raises(fake_ai):
    bad = dict(TEAL, css="@import 'x';")
    fake_ai.replies[:] = [bad, bad]
    with pytest.raises(cv_designs.DesignError):
        cv_designs.design("anything", "classic")


def test_saved_design_is_a_real_template(fake_ai, monkeypatch):
    fake_ai.replies[:] = [CLASSIC]
    d = cv_designs.design("classic serif, very ATS friendly", "classic")
    name = cv_designs.save(d["id"], "Plain serif")
    assert name == "my-plain-serif"
    t = next(x for x in cv_render.list_templates() if x["name"] == name)
    assert t["mine"] and t["ats_safe"] and "custom" in t["palettes"] and t["docx_style"] == "executive"
    assert any(x["name"] == name for x in profile.templates())               # shows in the Profile picker
    h = cv_render.preview(template=name, palette="custom")
    assert f"tpl-{name}" in h and "#1f3a68" in h and "--heading:var(--serif)" in h
    assert h.index("sec-profile") < h.index("sec-experience") < h.index("sec-skills")   # section order honoured
    monkeypatch.setattr(cv_render, "html_to_pdf", lambda html_text, out, **k: (open(out, "w").write("%PDF"), str(out))[1])
    out = cv_render.render(template=name, palette="custom", fmt="pdf", out=cv_render.paths.tmp_dir() / "x.pdf")
    assert out.endswith("x.pdf")
    docx = cv_render.render(template=name, palette="custom", fmt="docx", out=cv_render.paths.tmp_dir() / "x.docx")
    assert docx.endswith(".docx")


def test_save_blocked_on_unreadable_body_text(fake_ai):
    fake_ai.replies[:] = [dict(CLASSIC, colours={"ink": "#dddddd"})]
    d = cv_designs.design("pale grey text please", "classic")
    with pytest.raises(cv_designs.DesignError):
        cv_designs.save(d["id"], "Pale")


def test_manage_saved_designs(fake_ai):
    fake_ai.replies[:] = [TEAL]
    d = cv_designs.design("teal sidebar", "sidebar")
    name = cv_designs.save(d["id"], "Teal sidebar")
    assert cv_designs.rename(name, "Teal two-column")["title"] == "Teal two-column"
    copy = cv_designs.duplicate(name)
    assert copy != name and f"tpl-{copy}" in (cv_render.user_dir() / copy / "style.css").read_text()
    bundle = cv_designs.export(name)
    imported = cv_designs.import_design(json.dumps(bundle))
    assert imported.startswith("my-") and imported not in (name, copy)
    with pytest.raises(ValueError):
        cv_designs.delete(copy)                                            # needs confirm=True
    cv_designs.delete(copy, confirm=True)
    assert copy not in [t["name"] for t in cv_designs.mine()]
    with pytest.raises(cv_designs.DesignError):
        cv_designs.import_design(json.dumps(dict(bundle, css=".name{background:url(x)}")))
    with pytest.raises(ValueError):
        cv_designs.delete("classic", confirm=True)                         # built-ins are untouchable


# ------------------------------------------------------------------ HTTP
@pytest.fixture()
def server(fake_ai):
    from http.server import ThreadingHTTPServer
    from legwork import app
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    old = app.PORT
    app.PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{app.PORT}"
    srv.shutdown()
    app.PORT = old


def _post(url, payload, headers):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_studio_http_flow(server, fake_ai, home):
    from legwork import profile, wizard
    profile.save_prefs(wizard.build_prefs(name="Taylor Example", town="Leeds"), "test profile")
    fake_ai.replies[:] = [TEAL]
    ok_h = {"Content-Type": "application/json", "X-Legwork": "1"}
    act = server + "/cv-studio/action"
    body = {"action": "design", "prompt": "teal sidebar", "base": "sidebar"}
    assert _post(act, body, {**ok_h, "Origin": "http://evil.example"})[0] == 403
    assert _post(act, body, {"Content-Type": "application/json"})[0] == 403
    assert _post(act, {"action": "design", "prompt": " "}, ok_h)[0] == 400
    code, r = _post(act, body, ok_h)
    assert code == 200 and r["ok"]
    for _ in range(200):
        j = profile.job_get(r["job"])
        if j["state"] != "running":
            break
        time.sleep(0.05)
    assert j["state"] == "done", j
    did = j["result"]["id"]
    with urllib.request.urlopen(f"{server}/cv-studio/draft-preview?d={did}&v=0", timeout=10) as resp:
        csp = resp.headers.get("Content-Security-Policy", "")
        page = resp.read().decode()
    assert "sandbox" in csp and "default-src 'none'" in csp and "script" not in page.lower()
    code, r = _post(act, {"action": "save", "draft": did, "title": "Teal"}, ok_h)
    assert code == 200 and r["name"] == "my-teal"
    with urllib.request.urlopen(f"{server}/cv-studio/export/my-teal.json", timeout=10) as resp:
        assert json.loads(resp.read())["legwork_cv_design"] == 1
    with urllib.request.urlopen(server + "/cv-studio", timeout=10) as resp:
        html_ = resp.read().decode()
    assert "Design with your AI" in html_ and "Your designs" in html_ and 'data-tpl="my-teal"' in html_
    assert _post(act, {"action": "delete", "name": "my-teal"}, ok_h)[0] == 400       # confirm required
    assert _post(act, {"action": "delete", "name": "my-teal", "confirm": True}, ok_h)[0] == 200


# ------------------------------------------------------------------ CLI + MCP
def test_cli_cv_design_and_templates_mine(fake_ai, capsys):
    from legwork import cli
    fake_ai.replies[:] = [CLASSIC]
    assert cli.main(["cv-design", "classic serif", "--save", "Serif CLI"]) == 0
    out = capsys.readouterr().out
    assert "ATS-safe" in out and "my-serif-cli" in out and "preview:" in out
    assert cli.main(["templates", "--mine"]) == 0
    assert "my-serif-cli" in capsys.readouterr().out


def test_mcp_tool_drafts_but_never_saves(fake_ai):
    from legwork import tools
    fake_ai.replies[:] = [TEAL]
    r = tools.design_cv_template("teal sidebar", "sidebar")
    assert r["ok"] and r["draft_id"] and r["preview_html"].endswith(".html") and r["ats_safe"] is False
    assert cv_designs.mine() == []


def test_only_the_decorative_sidebar_panel_may_be_positioned():
    css, notes = cv_designs.sanitise_css(
        ".side-bg{display:block;position:fixed;top:0;bottom:0;left:0;width:66mm;z-index:0;background:var(--side-bg)}"
        ".name{position:absolute;top:0}.cols{position:relative;z-index:1}", "tpl-x")
    assert "body.tpl-x .side-bg{display:block;position:fixed;top:0;bottom:0;left:0;width:66mm;z-index:0" in css
    assert "absolute" not in css and any("position" in n for n in notes)   # text can't be positioned over things
    assert "body.tpl-x .cols{position:relative;z-index:1}" in css


def test_sidebar_designs_always_paint_the_sidebar(fake_ai):
    fake_ai.replies[:] = [dict(TEAL, css=".name{color:var(--accent)}")]      # no side-bg painting at all
    d = cv_designs.design("teal sidebar", "sidebar")
    html_ = cv_designs.preview_draft(d["id"])
    assert "body.tpl-my-draft .side{background:var(--side-bg)" in html_


def test_template_scope_classes_are_normalised_not_dropped():
    css, notes = cv_designs.sanitise_css(".tpl-classic .name{color:#000}body.tpl-classic{font-size:10pt}"
                                         ".tpl-classic{line-height:1.4}", "tpl-my-x")
    assert "body.tpl-my-x .name{color:#000}" in css and "body.cv.tpl-my-x{font-size:10pt}" in css
    assert "body.cv.tpl-my-x{line-height:1.4}" in css and not notes
