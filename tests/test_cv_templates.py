"""CV templates: every layout renders, manifests are valid, palettes pass WCAG AA, JSON Resume export
has the right shape, and the PDF path works (or falls back) whether or not a browser exists."""
import json
import re

import pytest

from legwork import cv_render, cvbuild, jsonresume, paths


def _content():
    return json.loads(paths.resource("cv_content.example.json").read_text(encoding="utf-8"))


def _lum(h):
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    x, y = sorted((_lum(a), _lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def test_at_least_twelve_templates_and_fifty_combinations():
    ts = cv_render.list_templates()
    assert len(ts) >= 12
    assert sum(len(t["palettes"]) for t in ts) >= 50


@pytest.mark.parametrize("t", cv_render.list_templates(), ids=lambda t: t["name"])
def test_manifest_is_valid(t):
    for k in ("title", "description", "structure", "columns", "ats_safe", "photo", "palettes", "recommended_for",
              "docx_style"):
        assert k in t, k
    assert t["structure"] in ("single", "sidebar")
    assert t["docx_style"] in cvbuild.DOCX_STYLES
    assert 4 <= len(t["palettes"]) <= 5
    # ATS-safe only for single-column, real-text layouts
    if t["ats_safe"]:
        assert t["structure"] == "single" and t["columns"] == 1
    if t["structure"] == "sidebar":
        assert not t["ats_safe"] and t.get("sidebar_sections")
    assert (cv_render.TEMPLATES_DIR / t["name"] / "style.css").exists()


@pytest.mark.parametrize("name,p", [(n, p) for n, p in cv_render.palettes().items()])
def test_palettes_meet_wcag_aa(name, p):
    assert contrast(p["ink"], "#ffffff") >= 4.5
    assert contrast(p["muted"], "#ffffff") >= 4.5
    assert contrast(p["ink"], p["tint"]) >= 4.5
    assert contrast(p["muted"], p["tint"]) >= 4.5
    assert contrast(p["accent"], "#ffffff") >= 4.5   # accent is used for headings and some text
    assert contrast(p["accent_text"], p["accent"]) >= 4.5
    assert contrast(p["side_ink"], p["side_bg"]) >= 4.5
    assert contrast(p["side_muted"], p["side_bg"]) >= 4.5


@pytest.mark.parametrize("t", cv_render.list_templates(), ids=lambda t: t["name"])
def test_every_template_and_palette_renders_html(t):
    c = _content()
    for pal in t["palettes"]:
        h = cv_render.preview(c, t["name"], pal)
        assert h.startswith("<!doctype html>") and "Alex Morgan" in h and f"tpl-{t['name']}" in h
        assert "Northbrook Distribution" in h and "no-photo" in h


def test_content_is_escaped():
    c = _content()
    c["name"] = '<script>alert("x")</script> Alex'
    h = cv_render.preview(c, "classic")
    assert "<script>alert" not in h and "&lt;script&gt;" in h


def test_photo_is_embedded_as_data_uri(tmp_path):
    from PIL import Image
    img = tmp_path / "me.png"
    Image.new("RGB", (40, 40), "#888").save(img)
    h = cv_render.preview(_content(), "sidebar", photo=img)
    assert 'class="photo photo-round"' in h and "data:image/png;base64," in h and "has-photo" in h
    with pytest.raises(ValueError):
        cv_render.photo_data_uri(tmp_path / "x.gif")


def test_unknown_template_or_palette_is_a_clear_error():
    with pytest.raises(ValueError, match="unknown template"):
        cv_render.preview(_content(), "nope")
    with pytest.raises(ValueError, match="unknown palette"):
        cv_render.preview(_content(), "classic", "nope")


def test_structure_groups_roles_and_splits_skills_safely():
    s = cv_render.structure(cv_render.model_for(_content()))
    exp = next(x for x in s["sections"] if x["key"] == "experience")
    roles = [i for i in exp["items"] if i["type"] == "role"]
    assert roles and all(r["bullets"] for r in roles)
    assert cv_render._split_top("Excel (Power Query, COM), SQL") == ["Excel (Power Query, COM)", "SQL"]
    assert len(s["contact"]) >= 4


def test_json_resume_export_shape():
    d = jsonresume.export(_content())
    assert set(d) >= {"basics", "work", "skills", "certificates", "education"}
    b = d["basics"]
    assert b["name"] == "Alex Morgan" and b["email"] == "alex.morgan@example.com"
    assert b["location"]["address"].startswith("Bristol")
    assert any(p["network"] == "LinkedIn" for p in b["profiles"])
    w = d["work"][0]
    assert w["position"] and w["name"] and w["highlights"]
    assert re.fullmatch(r"\d{4}-\d{2}", w["startDate"]) and "endDate" not in w   # "Present"
    assert all("keywords" in s for s in d["skills"])
    assert jsonresume._range("Jun 2019 - Mar 2023") == ("2019-06", "2023-03")


def test_docx_styles_build(tmp_path):
    model = cv_render.model_for(_content())
    for style in cvbuild.DOCX_STYLES:
        p = cvbuild.render_docx(model, str(tmp_path / f"{style}.docx"), style=style, accent="#1f3a68")
        assert (tmp_path / f"{style}.docx").stat().st_size > 5000, p


def test_build_with_template_falls_back_without_browser(home, monkeypatch):
    monkeypatch.setattr(cv_render, "find_browser", lambda: None)
    res = cvbuild.build(template="modern", palette="teal")
    assert res["template"] == "modern" and res["palette"] == "teal"
    assert res["pdf"].endswith(".pdf") and any("no Chrome" in n for n in res["notes"])


def test_build_with_template_uses_browser_pdf(home, monkeypatch):
    calls = {}

    def fake_pdf(html_text, out, browser=None, timeout=60):
        calls["html"] = html_text
        open(out, "wb").write(b"%PDF-1.4 fake" + b"0" * 600)
        return str(out)
    monkeypatch.setattr(cv_render, "html_to_pdf", fake_pdf)
    res = cvbuild.build(template="executive")
    assert "tpl-executive" in calls["html"] and res["pdf"].endswith(".pdf") and not res["notes"]


def test_preferences_set_the_default_template(home, monkeypatch):
    monkeypatch.setattr(cvbuild, "cv_prefs", lambda: {"template": "compact", "palette": "slate"})
    monkeypatch.setattr(cv_render, "find_browser", lambda: None)
    assert cvbuild.build()["template"] == "compact"


def test_no_template_keeps_the_original_renderer(home, monkeypatch):
    monkeypatch.setattr(cvbuild, "cv_prefs", lambda: {})
    res = cvbuild.build()
    assert "template" not in res and res["pdf"].endswith(".pdf")


def test_cli_templates_and_export(home, tmp_path, capsys):
    from legwork import cli
    assert cli.main(["templates"]) == 0
    assert "ATS-safe" in capsys.readouterr().out
    out = tmp_path / "r.json"
    assert cli.main(["cv", "--export-jsonresume", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["basics"]["name"] == "Alex Morgan"
