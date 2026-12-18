"""CV templates: render the cv_content model to themed HTML, then PDF (headless Chrome/Edge).

One content model (the same one `cvbuild` uses for DOCX), many looks. A template is a folder in
resources/cv_templates/<name>/ holding manifest.json + style.css; colours come from the shared
palettes.json. All content is HTML-escaped; nothing is fetched from the network.

Python API (used by the CLI and, later, the dashboard Profile page):
    list_templates()                         -> [manifest, ...] (palettes resolved)
    preview(content, template, palette, photo=None, ...)          -> HTML string
    render(content, template, palette, photo=None, fmt="pdf", out=...) -> path
"""
from __future__ import annotations

from . import paths
import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

TEMPLATES_DIR = Path(__file__).parent / "resources" / "cv_templates"
UK_PHOTO_NOTE = ("Photo enabled. In the UK many employers prefer CVs without a photo (it can invite bias), "
                 "and applicant tracking systems may not read photo or multi-column layouts. Consider sending "
                 "an ATS-safe template without a photo for online applications.")
_lock = threading.Lock()


class BrowserNotFound(RuntimeError):
    pass


# ---------------------------------------------------------------- templates + palettes
def palettes() -> dict:
    d = json.loads((TEMPLATES_DIR / "palettes.json").read_text(encoding="utf-8"))
    d.pop("_note", None)
    return d


USER_PREFIX = "my-"          # designs saved from CV Studio live in <home>/cv_templates/my-<slug>/
BASE_FOR_USER = ["navy", "slate", "forest", "charcoal"]   # palettes a saved design can also be shown in


def user_dir() -> Path:
    return paths.home() / "cv_templates"


_TEMPLATE_NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,60}")


def _tdir(name: str) -> Path:
    """Folder of a built-in or user template. Names are plain slugs only: anything else (path
    separators, dots, '..') maps to a folder that never exists, so it can't escape the template dirs."""
    name = str(name)
    if not _TEMPLATE_NAME_RE.fullmatch(name):
        return TEMPLATES_DIR / "__invalid__"
    if name.startswith(USER_PREFIX):
        return user_dir() / name
    return TEMPLATES_DIR / name


def _manifest(name: str) -> dict:
    m = json.loads((_tdir(name) / "manifest.json").read_text(encoding="utf-8"))
    m["name"] = name
    if str(name).startswith(USER_PREFIX):
        m["mine"] = True
        m.setdefault("order", 100)
        m["palettes"] = ["custom"] + [p for p in BASE_FOR_USER if p != "custom"]
    return m


def _user_names() -> list[str]:
    d = user_dir()
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if p.name.startswith(USER_PREFIX) and (p / "manifest.json").exists())


def _palette_for(m: dict, name: str, pal: dict) -> dict:
    if name == "custom" and m.get("colours"):
        base = dict(pal.get(m.get("base_palette") or "navy") or pal["navy"])
        base.update(m["colours"])
        base["label"] = "Custom"
        return base
    return pal[name]


def list_templates(include_mine: bool = True) -> list[dict]:
    """Every template's manifest, with its palettes resolved (name -> colours). Saved CV Studio designs
    (`my-*`) are listed after the 12 built-ins."""
    pal = palettes()
    out = []
    names = [p.name for p in TEMPLATES_DIR.iterdir() if (p / "manifest.json").exists()]
    names += _user_names() if include_mine else []
    for n in sorted(names):
        try:
            m = _manifest(n)
            m["palette_colours"] = {p: _palette_for(m, p, pal) for p in m["palettes"] if p == "custom" or p in pal}
        except (OSError, ValueError, KeyError):
            continue   # a broken saved design must not break the picker
        out.append(m)
    out.sort(key=lambda m: (m.get("order", 99), m["name"]))
    return out


def get_template(name: str) -> dict:
    if not (_tdir(str(name)) / "manifest.json").exists():
        raise ValueError(f"unknown template {name!r}. Try: " + ", ".join(m["name"] for m in list_templates()))
    return _manifest(name)


def resolve(template: str | None, palette: str | None, manifest: dict | None = None) -> tuple[dict, str, dict]:
    m = manifest or get_template(template or "classic")
    pal = palettes()
    p = palette or m["palettes"][0]
    if p == "custom" and m.get("colours"):
        return m, p, _palette_for(m, p, pal)
    if p not in pal:
        raise ValueError(f"unknown palette {p!r}. Try: " + ", ".join(m["palettes"]))
    return m, p, pal[p]


FONT_STACKS = {"sans": "var(--sans)", "serif": "var(--serif)", "mono": "var(--mono)"}


def _font_vars(m: dict) -> str:
    f = m.get("fonts") or {}
    bits = [f"--{k}:{FONT_STACKS[v]};" for k, v in (("body", f.get("body")), ("heading", f.get("heading")))
            if v in FONT_STACKS]
    return (":root{" + "".join(bits) + "}") if bits else ""


def template_css(m: dict) -> str:
    return (_tdir(m["name"]) / "style.css").read_text(encoding="utf-8")


# ---------------------------------------------------------------- model -> structure
def model_for(content: dict | None = None, job: dict | None = None, variant: str | None = None) -> dict:
    """The same section model cvbuild renders to DOCX, built from `content` (or the profile's)."""
    from . import cvbuild
    with _lock:
        old_c, old_w = cvbuild.C, cvbuild.STOPGAP_WORDS
        try:
            if content is not None:
                cvbuild.C = content
                cvbuild.STOPGAP_WORDS = tuple(content["rules"]["stopgap_words"])
            return cvbuild.build_model(job, variant)
        finally:
            if content is not None:
                cvbuild.C, cvbuild.STOPGAP_WORDS = old_c, old_w


_SEC_KEYS = (("relevant", "highlights"), ("profile", "profile"), ("skill", "skills"), ("experience", "experience"),
             ("certif", "certifications"), ("education", "education"))


def _sec_key(heading: str) -> str:
    h = heading.lower()
    return next((k for w, k in _SEC_KEYS if w in h), re.sub(r"[^a-z]+", "-", h).strip("-") or "section")


def _split_top(text: str, sep: str = ",") -> list[str]:
    """Split on `sep` but not inside parentheses: 'Excel (Power Query, COM), SQL' -> 2 items."""
    out, depth, cur = [], 0, ""
    for ch in text:
        depth += ch == "("
        depth -= ch == ")"
        if ch == sep and depth <= 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return [x for x in out if x]


def structure(model: dict) -> dict:
    """Group the flat block list into sections with roles (title/org/dates + bullets)."""
    contact = [c.strip() for c in re.split(r"\s+\|\s+|\s{2,}\|\s*", model.get("contact") or "") if c.strip()]
    secs = []
    for heading, blocks in model["sections"]:
        items, role = [], None
        for blk in blocks:
            kind = blk[0]
            if kind == "role":
                role = {"type": "role", "title": blk[1], "org": blk[2], "dates": blk[3] if len(blk) > 3 else "",
                        "bullets": []}
                items.append(role)
            elif kind == "bullet":
                if role is not None:
                    role["bullets"].append(blk[1])
                else:
                    if not items or items[-1]["type"] != "bullets":
                        items.append({"type": "bullets", "items": []})
                    items[-1]["items"].append(blk[1])
            elif kind == "kv":
                items.append({"type": "kv", "k": blk[1], "v": blk[2], "tokens": _split_top(blk[2])})
            elif kind == "small":
                items.append({"type": "list", "items": [x.strip() for x in str(blk[1]).split("|") if x.strip()]})
            else:
                items.append({"type": "p", "text": blk[1]})
        secs.append({"key": _sec_key(heading), "heading": heading, "items": items})
    return {"name": model["name"], "headline": model.get("headline", ""), "contact": contact, "sections": secs}


# ---------------------------------------------------------------- HTML
e = html.escape


def _is_link(s: str) -> bool:
    return bool(re.search(r"(https?://|www\.|linkedin\.com|github\.com|\.(dev|io|me)/)", s, re.I))


def _href(s: str) -> str:
    value = str(s or "").strip()
    if "@" in value and " " not in value:
        return "mailto:" + value
    if re.match(r"^https?://", value, re.I):
        return value
    if re.match(r"^(?:javascript|data|vbscript):", value, re.I):
        return ""
    if value.startswith("//") or not re.match(r"^[A-Za-z0-9.-]+(?::\d+)?(?:/|$)", value):
        return ""
    return "https://" + value


def _contact_html(items: list[str], links_row: bool) -> str:
    plain = [c for c in items if not (links_row and _is_link(c))]
    lis = []
    for c in plain:
        if "@" in c and " " not in c:
            lis.append(f'<li><a href="{e(_href(c))}">{e(c)}</a></li>')
        elif _is_link(c):
            lis.append(f'<li><a href="{e(_href(c))}">{e(c)}</a></li>')
        else:
            lis.append(f"<li>{e(c)}</li>")
    out = f'<ul class="contact">{"".join(lis)}</ul>'
    if links_row:
        links = [c for c in items if _is_link(c)]
        if links:
            out += '<p class="links">' + " ".join(f'<a href="{e(_href(c))}">{e(c)}</a>' for c in links) + "</p>"
    return out


_DATA_IMG_RE = re.compile(r"^data:image/(?:jpeg|png|webp);base64,[A-Za-z0-9+/=\s]+$")


def _photo_html(photo: str | None, shape: str) -> str:
    if not photo:
        return ""
    ph = str(photo).strip()
    if ph.startswith("data:") and not _DATA_IMG_RE.match(ph):
        raise ValueError("photo data URI must be base64 jpeg, png or webp")
    return f'<img class="photo photo-{e(shape)}" src="{e(ph)}" alt="Photo">'


def photo_data_uri(path: str | os.PathLike) -> str:
    p = Path(path)
    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(
        p.suffix.lower())
    if not mime:
        raise ValueError("photo must be .jpg, .png or .webp")
    if not p.exists():
        raise ValueError(f"photo not found: {p}")
    data = p.read_bytes()
    if len(data) > 5 * 1024 * 1024:
        raise ValueError("photo is larger than 5 MB - use a smaller image")
    # Downscale oversized photos for crisp, lightweight HTML/PDF embedding
    try:
        import io as _io
        from PIL import Image
        with Image.open(_io.BytesIO(data)) as im:
            if max(im.size) > 640:
                im.thumbnail((640, 640))
                buf = _io.BytesIO()
                fmt = "JPEG" if mime == "image/jpeg" else ("WEBP" if mime == "image/webp" else "PNG")
                if fmt == "JPEG" and im.mode not in ("RGB", "L"):
                    im = im.convert("RGB")
                im.save(buf, format=fmt, quality=88)
                data = buf.getvalue()
    except Exception:
        pass
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def _item_html(it: dict) -> str:
    t = it["type"]
    if t == "p":
        return f'<p class="text">{e(it["text"])}</p>'
    if t == "bullets":
        return '<ul class="bullets">' + "".join(f"<li>{e(x)}</li>" for x in it["items"]) + "</ul>"
    if t == "list":
        return '<ul class="items">' + "".join(f"<li>{e(x)}</li>" for x in it["items"]) + "</ul>"
    if t == "kv":
        toks = '<span class="sep">, </span>'.join(f'<span class="tok">{e(x)}</span>' for x in it["tokens"])
        return f'<div class="kv"><span class="k">{e(it["k"])}</span><span class="v">{toks}</span></div>'
    if t == "role":
        bl = ('<ul class="bullets">' + "".join(f"<li>{e(x)}</li>" for x in it["bullets"]) + "</ul>"
              if it["bullets"] else "")
        return (f'<article class="role"><div class="role-head"><h3 class="role-title">{e(it["title"])}</h3>'
                f'<span class="role-org">{e(it["org"])}</span><span class="role-dates">{e(it["dates"])}</span>'
                f"</div>{bl}</article>")
    return ""


def _section_html(sec: dict) -> str:
    body = "".join(_item_html(it) for it in sec["items"])
    return (f'<section class="sec sec-{e(sec["key"])}"><h2 class="sec-title"><span>{e(sec["heading"])}</span></h2>'
            f'<div class="sec-body">{body}</div></section>')


def _vars(p: dict) -> str:
    return ":root{" + "".join(f"--{k.replace('_', '-')}:{v};" for k, v in p.items() if k != "label") + "}"


def preview(content: dict | None = None, template: str | None = None, palette: str | None = None,
            photo: str | os.PathLike | None = None, photo_shape: str | None = None, links_row: bool = False,
            job: dict | None = None, variant: str | None = None, model: dict | None = None,
            design: dict | None = None) -> str:
    """Self-contained HTML for one CV in one template/palette. `photo` = image path or data: URI.
    `design` = {"manifest": {...}, "css": "..."} renders an unsaved CV Studio draft (CSS already sanitised)."""
    m, _pname, pal = resolve(template, palette, manifest=(design or {}).get("manifest"))
    s = structure(model or model_for(content, job, variant))
    order = [k for k in (m.get("section_order") or []) if isinstance(k, str)]
    if order:
        rank = {k: i for i, k in enumerate(order)}
        s["sections"] = sorted(s["sections"], key=lambda x: rank.get(x["key"], len(rank)))
    shape = photo_shape or m.get("photo_shape", "round")
    ph = None
    if photo:
        ph = str(photo) if str(photo).startswith("data:") else photo_data_uri(photo)
    side_keys = set(m.get("sidebar_sections", [])) if m.get("structure") == "sidebar" else set()
    head_photo = _photo_html(ph, shape) if m.get("photo_position", "header") == "header" else ""
    side_photo = _photo_html(ph, shape) if m.get("photo_position") == "sidebar" else ""
    contact = _contact_html(s["contact"], links_row)
    contact_in_side = m.get("structure") == "sidebar" and m.get("contact_in") == "sidebar"
    head = (f'<header class="cv-head">{head_photo}<div class="ident"><h1 class="name">{e(s["name"])}</h1>'
            f'<p class="headline">{e(s["headline"])}</p></div>'
            f'{"" if contact_in_side else contact}</header>')
    main = "".join(_section_html(x) for x in s["sections"] if x["key"] not in side_keys)
    if m.get("structure") == "sidebar":
        side = "".join(_section_html(x) for x in s["sections"] if x["key"] in side_keys)
        side_contact = (f'<section class="sec sec-contact"><h2 class="sec-title"><span>Contact</span></h2>'
                        f'<div class="sec-body">{contact}</div></section>') if contact_in_side else ""
        body = (f'<div class="side-bg" aria-hidden="true"></div><div class="cols cols-{e(m.get("sidebar_side", "left"))}">'
                f'<aside class="side">{side_photo}{side_contact}{side}</aside>'
                f'<main class="main">{head}{main}</main></div>') if m.get("header_in_main") else (
                f'{head}<div class="side-bg" aria-hidden="true"></div><div class="cols cols-{e(m.get("sidebar_side", "left"))}">'
                f'<aside class="side">{side_photo}{side_contact}{side}</aside><main class="main">{main}</main></div>')
    else:
        body = f'{head}<main class="main">{main}</main>'
    base = (TEMPLATES_DIR / "base.css").read_text(encoding="utf-8")
    css = design["css"] if design else template_css(m)
    cls = f'cv tpl-{e(m["name"])} {"has-photo" if ph else "no-photo"}'
    return (f'<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><title>{e(s["name"])} CV</title>'
            f"<style>{_vars(pal)}{base}{_font_vars(m)}{css}</style></head><body class=\"{cls}\">{body}</body></html>")


# ---------------------------------------------------------------- PDF via headless Chrome/Edge
def find_browser() -> str | None:
    env = os.environ.get("LEGWORK_BROWSER")
    if env and Path(env).exists():
        return env
    cands = []
    if sys.platform.startswith("win"):
        for base in (os.environ.get("PROGRAMFILES", r"C:\Program Files"),
                     os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                     os.environ.get("LOCALAPPDATA", "")):
            if base:
                cands += [Path(base) / "Google/Chrome/Application/chrome.exe",
                          Path(base) / "Microsoft/Edge/Application/msedge.exe",
                          Path(base) / "Chromium/Application/chrome.exe"]
    elif sys.platform == "darwin":
        cands += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                  Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                  Path("/Applications/Chromium.app/Contents/MacOS/Chromium")]
    for c in cands:
        if c.exists():
            return str(c)
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "msedge"):
        w = shutil.which(n)
        if w:
            return w
    return None


def html_to_pdf(html_text: str, out: str | os.PathLike, browser: str | None = None, timeout: int = 60) -> str:
    """Print HTML to an A4 PDF with no browser headers/footers. Raises BrowserNotFound."""
    exe = browser or find_browser()
    if not exe:
        raise BrowserNotFound("no Chrome/Edge/Chromium found (set LEGWORK_BROWSER to its path)")
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="legwork-cv-", dir=paths.tmp_dir(), ignore_cleanup_errors=True) as td:
        src = Path(td) / "cv.html"
        src.write_text(html_text, encoding="utf-8")
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               f"--user-data-dir={Path(td) / 'profile'}",  # never touches the user's running browser profile
               "--no-pdf-header-footer", "--print-to-pdf-no-header", f"--print-to-pdf={out}", src.as_uri()]
        r = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if not out.exists() or out.stat().st_size < 500:
        raise RuntimeError("browser did not produce a PDF: " + (r.stderr or b"").decode("utf-8", "ignore")[-200:])
    return str(out)


def render(content: dict | None = None, template: str | None = None, palette: str | None = None,
           photo=None, fmt: str = "pdf", out: str | os.PathLike | None = None, job: dict | None = None,
           variant: str | None = None, photo_shape: str | None = None, links_row: bool = False,
           model: dict | None = None, design: dict | None = None) -> str:
    """Write the CV as html | pdf | docx and return the path."""
    out = Path(out or (paths.tmp_dir() / f"cv.{fmt}"))
    if fmt == "docx":
        from . import cvbuild
        m, _p, pal = resolve(template, palette, manifest=(design or {}).get("manifest"))
        mod = model or model_for(content, job, variant)
        return cvbuild.render_docx(mod, str(out), style=m.get("docx_style", "classic"), accent=pal["accent"])
    h = preview(content, template, palette, photo, photo_shape, links_row, job, variant, model, design)
    if fmt == "html":
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(h, encoding="utf-8")
        return str(out)
    if fmt == "pdf":
        return html_to_pdf(h, out)
    raise ValueError("fmt must be html, pdf or docx")
