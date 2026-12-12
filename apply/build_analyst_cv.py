#!/usr/bin/env python3
"""Generate a CV as BOTH .docx (editable/ATS) and .pdf (send/view), generic or tailored to a
specific job. One content model, two renderers. All wording comes from profile/cv_content.json
(see profile/cv_content.example.json) - this file only decides WHICH content to show for a job.

  python apply/build_analyst_cv.py                 # generic -> Downloads (.docx + .pdf)
  python apply/build_analyst_cv.py --from-db <id>  # tailored -> apply/cv/ (.docx + .pdf)
  python apply/build_analyst_cv.py --allrounder    # balanced both-track variant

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
CV_DIR = os.path.join(os.path.dirname(__file__), "cv")
_PROFILE = os.path.join(os.path.dirname(__file__), "..", "profile")

# ---- content: ALL words live in profile/cv_content.json (falls back to the fictional example) ----
def load_content(path=None):
    path = path or next(p for p in (os.path.join(_PROFILE, "cv_content.json"),
                                    os.path.join(_PROFILE, "cv_content.example.json")) if os.path.exists(p))
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


C = load_content()


def _items(rows):
    """JSON lists -> the (kind, ...) tuples the renderers expect."""
    return [tuple(r) for r in rows]


def _stem():
    return re.sub(r"[^A-Za-z0-9]+", "_", C["name"]).strip("_") + "_CV"


DOWNLOADS_BASE = os.path.join(os.path.expanduser("~"), "Downloads", _stem() + "_Analyst")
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


def build_model(job, variant=None):
    tr = track_of(job)
    V = C["variants"]
    if variant == "allrounder":
        v = V["allrounder"]
        return {
            "name": C["name"], "headline": v["headline"], "contact": C["contact"],
            "sections": [("Profile", [("p", v["summary"])]), ("Core skills", _items(v["skills"])),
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
            ("Core skills", skills),
            ("Professional experience", experience),
            *_tail(),
        ],
    }


# ----------------------------------------------------------------- DOCX
def _bottom_border(p):
    pPr = p._p.get_or_add_pPr(); pbdr = OxmlElement("w:pBdr"); b = OxmlElement("w:bottom")
    b.set(qn("w:val"), "single"); b.set(qn("w:sz"), "6"); b.set(qn("w:space"), "2"); b.set(qn("w:color"), "2F6F4F")
    pbdr.append(b); pPr.append(pbdr)


def render_docx(model, path):
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"; doc.styles["Normal"].font.size = Pt(10)
    for s in doc.sections:
        s.top_margin = s.bottom_margin = Cm(1.3); s.left_margin = s.right_margin = Cm(1.5)

    def para(text, size=10, color=INK, after=2, bold=False):
        p = doc.add_paragraph(); p.paragraph_format.space_after = Pt(after)
        r = p.add_run(text); r.font.size = Pt(size); r.font.color.rgb = color; r.bold = bold

    para(model["name"], size=21, after=0, bold=True)
    para(model["headline"], size=11, color=ACCENT, after=2)
    para(model["contact"], size=9, color=GREY, after=2)
    for heading, blocks in model["sections"]:
        hp = doc.add_paragraph(); hr = hp.add_run(heading.upper())
        hr.bold = True; hr.font.size = Pt(11); hr.font.color.rgb = ACCENT
        hp.paragraph_format.space_before = Pt(11); hp.paragraph_format.space_after = Pt(3); _bottom_border(hp)
        for blk in blocks:
            kind = blk[0]
            if kind == "p":
                para(blk[1])
            elif kind == "small":
                para(blk[1], size=9.5)
            elif kind == "kv":
                p = doc.add_paragraph(); p.paragraph_format.space_after = Pt(2)
                a = p.add_run(blk[1] + ": "); a.bold = True; a.font.size = Pt(10); a.font.color.rgb = INK
                b = p.add_run(blk[2]); b.font.size = Pt(10); b.font.color.rgb = INK
            elif kind == "role":
                p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(7); p.paragraph_format.space_after = Pt(0)
                a = p.add_run(f"{blk[1]} - {blk[2]}"); a.bold = True; a.font.size = Pt(10.5); a.font.color.rgb = INK
                d = p.add_run("    " + blk[3]); d.italic = True; d.font.size = Pt(9.5); d.font.color.rgb = GREY
            elif kind == "bullet":
                p = doc.add_paragraph(style="List Bullet"); p.paragraph_format.space_after = Pt(2)
                r = p.add_run(blk[1]); r.font.size = Pt(10); r.font.color.rgb = INK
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


def build(job=None, out_base=None, variant=None):
    model = build_model(job, variant)
    if variant == "allrounder" and not out_base:
        out_base = os.path.join(os.path.expanduser("~"), "Downloads", _stem() + "_AllRounder")
    if not out_base:
        if job:
            os.makedirs(CV_DIR, exist_ok=True)
            out_base = os.path.join(CV_DIR, f"{_stem()}_{_slug(job.get('company'))}_{_slug(job.get('title'))}")
        else:
            out_base = DOWNLOADS_BASE
    out_base = out_base[:-5] if out_base.lower().endswith(".docx") else out_base
    os.makedirs(os.path.dirname(out_base), exist_ok=True)
    return {"docx": render_docx(model, out_base + ".docx"), "pdf": render_pdf(model, out_base + ".pdf")}


def main():
    job = None
    if len(sys.argv) >= 3 and sys.argv[1] == "--from-db":
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrape"))
        import db as dbmod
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
