"""Developer tool: render every CV template (default palette) for the fictional sample CV, write PDF
page images to docs/templates/<name>.png and a contact sheet docs/templates/gallery.png.

    pip install pypdfium2 pillow   # dev-only, for rasterising PDFs
    python scripts/make_template_gallery.py [--out docs/templates] [--keep-pdf DIR]
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from legwork import cv_render  # noqa: E402


def pdf_pages(pdf, scale=1.3):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(pdf))
    return [doc[i].render(scale=scale).to_pil().convert("RGB") for i in range(len(doc))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "templates"))
    ap.add_argument("--keep-pdf")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    content = json.loads((ROOT / "src/legwork/resources/cv_content.example.json").read_text(encoding="utf-8"))
    tmp = Path(a.keep_pdf or tempfile.mkdtemp(prefix="cvgal-")); tmp.mkdir(parents=True, exist_ok=True)
    thumbs, report = [], []
    for m in cv_render.list_templates():
        pdf = cv_render.render(content, m["name"], m["palettes"][0], fmt="pdf", out=tmp / f"{m['name']}.pdf")
        pages = pdf_pages(pdf)
        report.append((m["name"], len(pages)))
        w = max(p.width for p in pages)
        sheet = Image.new("RGB", (w * len(pages) + 20 * (len(pages) - 1), pages[0].height), "#e5e7eb")
        for i, p in enumerate(pages):
            sheet.paste(p, (i * (w + 20), 0))
        sheet.thumbnail((1400, 1000))
        sheet.save(out / f"{m['name']}.png", optimize=True)
        thumbs.append((m, pages[0]))
    # contact sheet: first page of each, 4 per row, labelled
    tw, th, pad, lab = 300, 424, 24, 34
    cols = 4
    rows = (len(thumbs) + cols - 1) // cols
    g = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + lab + pad) + pad), "#f3f4f6")
    d = ImageDraw.Draw(g)
    try:
        font = ImageFont.truetype("arial.ttf", 17)
    except OSError:
        font = ImageFont.load_default()
    for i, (m, p) in enumerate(thumbs):
        x = pad + (i % cols) * (tw + pad)
        y = pad + (i // cols) * (th + lab + pad)
        im = p.copy(); im.thumbnail((tw, th))
        g.paste(im, (x, y)); d.rectangle([x - 1, y - 1, x + im.width, y + im.height], outline="#d1d5db")
        d.text((x, y + th + 7), f"{m['title']}{'  · ATS-safe' if m['ats_safe'] else ''}", fill="#111827", font=font)
    g.save(out / "gallery.png", optimize=True)
    for n, pages in report:
        print(f"{n:10s} {pages} page(s)")
    print("written to", out)


if __name__ == "__main__":
    main()
