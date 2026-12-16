#!/usr/bin/env python3
"""Generate a CV as BOTH .docx (editable/ATS) and .pdf (send/view), generic or tailored to a
specific job. One content model, two renderers. All wording comes from your cv_content.json
(~/.legwork/profile/; the shipped fictional example is used until you create one) - this file
only decides WHICH content to show for a job.

  legwork cv                    # generic CV -> ~/.legwork/cv/ (.docx + .pdf)
  legwork cv <job_id>           # tailored to one job on the board
  legwork cv --allrounder       # balanced both-track variant

Importable: build(job=None, out_base=None) -> {"docx": path, "pdf": path}
Facts only: tailoring re-orders and re-heads real experience; it never invents it.
"""
import json, os, re, sys

# ---- docx ----
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
# ---- pdf ----
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable

ACCENT_HEX, GREY_HEX, INK_HEX = "#2F6F4F", "#555B63", "#14181F"
ACCENT = RGBColor(0x2F, 0x6F, 0x4F); GREY = RGBColor(0x55, 0x5B, 0x63); INK = RGBColor(0x14, 0x18, 0x1F)
from . import paths


# ---- content: ALL words live in cv_content.json (falls back to the fictional example) ----
def load_content(path=None):
    path = path or paths.cv_content_file()
    return paths.read_json_cached(path)


C = load_content()


def _items(rows):
    """JSON lists -> the (kind, ...) tuples the renderers expect."""
    return [tuple(r) for r in rows]


def _stem():
    return re.sub(r"[^A-Za-z0-9]+", "_", C["name"]).strip("_") + "_CV"


STOPGAP_WORDS = tuple(C["rules"]["stopgap_words"])


def track_of(job):
    if not job:
        return "dream"
    if job.get("track"):
        return job["track"]
    t = ((job.get("title") or "") + " " + (job.get("description") or "")).lower()
    return "stopgap" if any(w in t for w in STOPGAP_WORDS) else "dream"


def headline_for(job):
    h = C["headlines"]
    if not job:
        return h["default"]
    t = (job.get("title") or "").lower()
    # First matching rule wins: put site/supervisor rules first so they don't fall through to analyst.
    for rule in h["rules"]:
        if any(w in t for w in rule["words"]):
            return rule["headline"]
    return h["stopgap_fallback"] if track_of(job) == "stopgap" else h["default"]


def skills_order(job):
    so = C["rules"]["skills_order"]
    tr = track_of(job)
    t = (job.get("title") or "").lower() if job else ""
    if tr == "stopgap":
        return so["stopgap"]
    if any(w in t for w in so["data_title_words"]):
        return so["data"]
    return so["default"]


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:40] or "role"


def _tail():
    return [("Certifications", [("small", C["certs"])]), ("Education", [("small", C["education"])])]


def _extras(track):
    """Optional extra skill rows and sections after Core skills (e.g. "AI & automation").
    cv_content.json: "extra_skills": [["kv", label, text], ...],
    "extra_sections": [{"title": ..., "items": [["bullet", ...], ...], "stopgap_max": 1}]"""
    sk = _items(C.get("extra_skills", []))
    secs = []
    for s in C.get("extra_sections", []):
        items = _items(s.get("items", []))
        if track == "stopgap" and s.get("stopgap_max") is not None:
            items = items[: int(s["stopgap_max"])]
        if items:
            secs.append((s["title"], items))
    return sk, secs


def build_model(job, variant=None):
    tr = track_of(job)
    V = C["variants"]
    if variant == "allrounder":
        v = V["allrounder"]
        xs, xsec = _extras("allrounder")
        return {
            "name": C["name"], "headline": v["headline"], "contact": C["contact"],
            "sections": [("Profile", [("p", v["summary"])]), ("Core skills", _items(v["skills"]) + xs), *xsec,
                         ("Professional experience", _items(v["experience"])), *_tail()],
        }
    if tr == "stopgap":
        v = V["stopgap"]
        summary, skills, experience = v["summary"], _items(v["skills"]), _items(v["experience"])
    else:
        v = V["dream"]
        summary = v["summary"]
        skills = [("kv", *C["skill_groups"][k]) for k in skills_order(job)]
        experience = _items(v["experience"])
    return {
        "name": C["name"],
        "headline": (job or {}).get("cv_headline") or headline_for(job),
        "contact": C["contact"],
        "sections": [
            ("Profile", [("p", summary)]),
            *([("Relevant to this role", [("bullet", h) for h in job["cv_highlights"]])]
              if job and job.get("cv_highlights") else []),
            ("Core skills", skills + _extras(tr)[0]),
            *_extras(tr)[1],
            ("Professional experience", experience),
            *_tail(),
        ],
    }


# ----------------------------------------------------------------- DOCX
DOCX_STYLES = {
    # style -> (body font, heading font, body pt, name pt, heading pt, centred header, heading rule, spacing scale)
    "classic":   ("Calibri", "Calibri", 10, 21, 11, False, True, 1.0),
    "modern":    ("Calibri", "Calibri Light", 10, 24, 11, False, False, 1.0),
    "executive": ("Georgia", "Georgia", 10, 22, 11, True, True, 1.1),
    "compact":   ("Calibri", "Calibri", 9, 18, 10, False, True, 0.7),
}


def _rgb(hex_):
    h = hex_.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _bottom_border(p, color="2F6F4F"):
    pPr = p._p.get_or_add_pPr(); pbdr = OxmlElement("w:pBdr"); b = OxmlElement("w:bottom")
    b.set(qn("w:val"), "single"); b.set(qn("w:sz"), "6"); b.set(qn("w:space"), "2"); b.set(qn("w:color"), color)
    pbdr.append(b); pPr.append(pbdr)


def render_docx(model, path, style="classic", accent=None):
    """Single-column, real-text DOCX (ATS-friendly). `style` picks fonts/spacing; `accent` a #hex colour."""
    font, hfont, body, name_pt, head_pt, centred, rule, k = DOCX_STYLES.get(style, DOCX_STYLES["classic"])
    acc = _rgb(accent) if accent else ACCENT
    acc_hex = (accent or ACCENT_HEX).lstrip("#").upper()
    doc = Document()
    doc.styles["Normal"].font.name = font; doc.styles["Normal"].font.size = Pt(body)
    for s in doc.sections:
        s.top_margin = s.bottom_margin = Cm(1.3 * max(k, 0.85)); s.left_margin = s.right_margin = Cm(1.5)

    def para(text, size=body, color=INK, after=2, bold=False, fname=None, center=False):
        p = doc.add_paragraph(); p.paragraph_format.space_after = Pt(after * k)
        if center:
            p.alignment = 1
        r = p.add_run(text); r.font.size = Pt(size); r.font.color.rgb = color; r.bold = bold
        if fname:
            r.font.name = fname

    para(model["name"], size=name_pt, after=0, bold=True, fname=hfont, center=centred,
         color=acc if style == "modern" else INK)
    para(model["headline"], size=body + 1, color=acc, after=2, center=centred)
    para(model["contact"], size=body - 1, color=GREY, after=2, center=centred)
    for heading, blocks in model["sections"]:
        hp = doc.add_paragraph(); hr = hp.add_run(heading.upper())
        hr.bold = True; hr.font.size = Pt(head_pt); hr.font.color.rgb = acc; hr.font.name = hfont
        hp.paragraph_format.space_before = Pt(11 * k); hp.paragraph_format.space_after = Pt(3 * k)
        hp.paragraph_format.keep_with_next = True
        if rule:
            _bottom_border(hp, acc_hex)
        for blk in blocks:
            kind = blk[0]
            if kind == "p":
                para(blk[1])
            elif kind == "small":
                para(blk[1], size=body - 0.5)
            elif kind == "kv":
                p = doc.add_paragraph(); p.paragraph_format.space_after = Pt(2 * k)
                a = p.add_run(blk[1] + ": "); a.bold = True; a.font.size = Pt(body); a.font.color.rgb = INK
                b = p.add_run(blk[2]); b.font.size = Pt(body); b.font.color.rgb = INK
            elif kind == "role":
                p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(7 * k); p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.keep_with_next = True
                a = p.add_run(f"{blk[1]} - {blk[2]}"); a.bold = True; a.font.size = Pt(body + 0.5); a.font.color.rgb = INK
                d = p.add_run("    " + blk[3]); d.italic = True; d.font.size = Pt(body - 0.5); d.font.color.rgb = GREY
            elif kind == "bullet":
                p = doc.add_paragraph(style="List Bullet"); p.paragraph_format.space_after = Pt(2 * k)
                r = p.add_run(blk[1]); r.font.size = Pt(body); r.font.color.rgb = INK
    doc.save(path)
    return path


# ----------------------------------------------------------------- PDF
def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_pdf(model, path):
    A, G, I = HexColor(ACCENT_HEX), HexColor(GREY_HEX), HexColor(INK_HEX)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=9.5, textColor=I, leading=13, spaceAfter=3)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=9, textColor=I, leading=12, spaceAfter=2)
    sec = ParagraphStyle("sec", fontName="Helvetica-Bold", fontSize=10.5, textColor=A, leading=13, spaceBefore=10, spaceAfter=2)
    role = ParagraphStyle("role", fontName="Helvetica", fontSize=10, textColor=I, leading=13, spaceBefore=6, spaceAfter=1)
    bullet = ParagraphStyle("bullet", fontName="Helvetica", fontSize=9.5, textColor=I, leading=12.5,
                            leftIndent=12, bulletIndent=2, spaceAfter=2)
    flow = [
        Paragraph(_esc(model["name"]), ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=20, textColor=I, leading=22, spaceAfter=1)),
        Paragraph(_esc(model["headline"]), ParagraphStyle("head", fontName="Helvetica", fontSize=11, textColor=A, leading=14, spaceAfter=2)),
        Paragraph(_esc(model["contact"]), ParagraphStyle("contact", fontName="Helvetica", fontSize=9, textColor=G, leading=12, spaceAfter=2)),
    ]
    for heading, blocks in model["sections"]:
        flow.append(Paragraph(_esc(heading).upper(), sec))
        flow.append(HRFlowable(width="100%", thickness=0.6, color=A, spaceBefore=1, spaceAfter=4))
        for blk in blocks:
            kind = blk[0]
            if kind == "p":
                flow.append(Paragraph(_esc(blk[1]), body))
            elif kind == "small":
                flow.append(Paragraph(_esc(blk[1]), small))
            elif kind == "kv":
                flow.append(Paragraph(f"<b>{_esc(blk[1])}:</b> {_esc(blk[2])}", body))
            elif kind == "role":
                flow.append(Paragraph(f"<b>{_esc(blk[1])} - {_esc(blk[2])}</b>  "
                                      f"<font color='{GREY_HEX}' size=9><i>{_esc(blk[3])}</i></font>", role))
            elif kind == "bullet":
                flow.append(Paragraph(_esc(blk[1]), bullet, bulletText="•"))
    SimpleDocTemplate(path, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                      topMargin=1.3 * cm, bottomMargin=1.3 * cm, title=f"{C['name']} CV").build(flow)
    return path


def reload_content(path=None):
    """Re-read cv_content.json (the profile may change while the app or MCP server runs)."""
    global C, STOPGAP_WORDS
    C = load_content(path)
    STOPGAP_WORDS = tuple(C["rules"]["stopgap_words"])
    return C


def cv_prefs():
    """Template defaults from preferences.json: {"cv": {"template", "palette", "photo", "photo_shape"}}."""
    try:
        from .score import load_prefs
        return dict(load_prefs().get("cv") or {})
    except Exception:
        return {}


def build(job=None, out_base=None, variant=None, content_path=None, template=None, palette=None, photo=None,
          photo_shape=None):
    """Write DOCX + PDF. With a template (argument or preferences `cv.template`) the PDF is rendered from
    that HTML theme via headless Chrome/Edge (falling back to the built-in PDF if no browser), and the DOCX
    uses the theme's ATS-friendly DOCX style. Without one, the original classic renderer is used."""
    reload_content(content_path)
    model = build_model(job, variant)
    prefs = cv_prefs()
    template = template or prefs.get("template")
    palette = palette or prefs.get("palette")
    photo = photo if photo is not None else prefs.get("photo")
    photo_shape = photo_shape or prefs.get("photo_shape")
    cv_dir = str(paths.cv_dir())
    if variant == "allrounder" and not out_base:
        out_base = os.path.join(cv_dir, _stem() + "_AllRounder")
    if not out_base:
        if job:
            out_base = os.path.join(cv_dir, f"{_stem()}_{_slug(job.get('company'))}_{_slug(job.get('title'))}")
        else:
            out_base = os.path.join(cv_dir, _stem() + "_General")
    out_base = out_base[:-5] if out_base.lower().endswith(".docx") else out_base
    os.makedirs(os.path.dirname(out_base), exist_ok=True)
    if not template:
        return {"docx": render_docx(model, out_base + ".docx"), "pdf": render_pdf(model, out_base + ".pdf")}
    from . import cv_render
    m, pname, pal = cv_render.resolve(template, palette)
    res = {"docx": render_docx(model, out_base + ".docx", style=m.get("docx_style", "classic"), accent=pal["accent"]),
           "template": m["name"], "palette": pname, "notes": []}
    try:
        res["pdf"] = cv_render.render(model=model, template=m["name"], palette=pname, photo=photo or None,
                                      photo_shape=photo_shape, fmt="pdf", out=out_base + ".pdf")
    except cv_render.BrowserNotFound as e:
        res["pdf"] = render_pdf(model, out_base + ".pdf")
        res["notes"].append(f"{e} - used the built-in classic PDF instead (visual template not applied)")
    if photo:
        res["notes"].append(cv_render.UK_PHOTO_NOTE)
    return res


def main():
    job = None
    if len(sys.argv) >= 3 and sys.argv[1] == "--from-db":
        from . import db as dbmod
        row = dbmod.init_db().execute("SELECT * FROM jobs WHERE job_id=?", (sys.argv[2],)).fetchone()
        if not row:
            print("job not found:", sys.argv[2]); return
        job = dict(row)
    variant = "allrounder" if "--allrounder" in sys.argv else None
    out = build(job, variant=variant)
    print("docx:", out["docx"])
    print("pdf :", out["pdf"])


if __name__ == "__main__":
    main()
