"""CV Studio: design CV templates by prompting your own AI.

The AI only ever designs: a layout choice (JSON from a fixed schema), colours, font families and CSS.
It never writes CV content - every word on the CV still comes from profile/cv_content.json.

AI output is untrusted. Before anything is previewed or saved, the CSS goes through `sanitise_css`:
no @import, no url(), no expression()/behaviours/bindings, no attr()/escapes, an allowlist of
properties, selectors limited to the CV's own class names and elements, and `content:` limited to
simple separators (so a design can't inject text). Dangerous output is rejected outright; anything
merely unsupported is dropped and listed for the person. Previews render in a sandboxed iframe with
a CSP that blocks scripts and network.

Drafts:  <home>/cv_templates/_drafts/<id>.json   (every version kept, so you can step back)
Saved:   <home>/cv_templates/my-<slug>/{manifest.json, style.css, design.css, layout.json}
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import uuid
from pathlib import Path

from . import cv_render, paths

MAX_CSS = 24_000            # characters of CSS a design may contain
MAX_PROMPT = 1_500
MAX_VERSIONS = 20
SECTION_KEYS = ["highlights", "profile", "skills", "experience", "certifications", "education"]
SIDEBAR_OK = ["skills", "certifications", "education", "profile", "highlights"]

# ------------------------------------------------------------------ what a design may touch
ELEMENTS = {"body", "header", "main", "aside", "section", "article", "h1", "h2", "h3", "p", "ul", "li", "a",
            "span", "div", "img", "*"}
CLASSES = {"cv", "cv-head", "ident", "name", "headline", "contact", "links", "photo", "photo-round", "photo-square",
           "has-photo", "no-photo", "main", "side", "side-bg", "cols", "cols-left", "cols-right", "sec", "sec-title",
           "sec-body", "text", "bullets", "items", "kv", "k", "v", "tok", "sep", "role", "role-head", "role-title",
           "role-org", "role-dates"} | {f"sec-{k}" for k in SECTION_KEYS + ["contact"]}
PSEUDOS = {"first-child", "last-child", "first-of-type", "last-of-type", "only-child", "before", "after", "marker"}
PROP_ALLOW = re.compile(
    r"^(color|background|background-color|opacity|"
    r"border(-(top|right|bottom|left))?(-(width|style|color|radius))?|border-radius|"
    r"border-(top|bottom)-(left|right)-radius|outline|box-shadow|"
    r"margin(-(top|right|bottom|left))?|padding(-(top|right|bottom|left))?|"
    r"font|font-(family|size|weight|style|variant)|letter-spacing|line-height|word-spacing|text-transform|"
    r"text-align|text-decoration(-(line|color|style|thickness))?|text-underline-offset|text-indent|white-space|"
    r"word-break|overflow-wrap|hyphens|vertical-align|"
    r"display|flex|flex-(direction|wrap|grow|shrink|basis|flow)|gap|row-gap|column-gap|order|"
    r"align-(items|self|content)|justify-(content|items|self)|place-(items|content)|"
    r"grid-template-columns|grid-template-rows|grid-column|grid-row|grid-auto-flow|"
    r"width|min-width|max-width|height|min-height|max-height|box-sizing|aspect-ratio|object-fit|"
    r"list-style|list-style-type|list-style-position|content|position|top|right|bottom|left|"
    r"break-(inside|before|after)|page-break-(inside|before|after)|"
    r"-webkit-print-color-adjust|print-color-adjust|columns|column-count|column-rule|"
    r"overflow|box-decoration-break|-webkit-box-decoration-break|z-index|inset)$")
VAR_ALLOW = {"--accent", "--accent-text", "--ink", "--muted", "--rule", "--tint", "--side-bg", "--side-ink",
             "--side-muted", "--body", "--heading", "--fs", "--lh", "--gap", "--pad-x", "--pad-y"}
FUNC_ALLOW = {"rgb", "rgba", "hsl", "hsla", "var", "calc", "min", "max", "clamp", "repeat", "minmax",
              "linear-gradient", "radial-gradient"}
DANGER = re.compile(r"url\s*\(|expression\s*\(|javascript\s*:|vbscript\s*:|behavior\s*:|-moz-binding|"
                    r"@import|@charset|@namespace|@font-face|@document|\\|<|attr\s*\(|image-set|"
                    r"element\s*\(|src\s*\(|-webkit-image|binding", re.I)
VALUE_CHARS = re.compile(r"^[A-Za-z0-9#%.,()\s\"'+\-/*:!_]*$")
CONTENT_OK = re.compile(r"""^(none|normal|(["'])[\s•·–—|:/›»▪◆\-]{0,4}\2)$""")
PAGE_PROPS = {"margin", "margin-top", "margin-right", "margin-bottom", "margin-left", "size"}

LAYOUT_SCHEMA = {
    "structure": ["single", "sidebar"],
    "sidebar_side": ["left", "right"],
    "contact_in": ["header", "sidebar"],
    "photo_position": ["header", "sidebar"],
    "photo_shape": ["round", "square"],
}
PALETTE_KEYS = ["accent", "accent_text", "ink", "muted", "rule", "tint", "side_bg", "side_ink", "side_muted"]
HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
CHIPS = ["Two columns, skills in a navy sidebar", "Classic serif, very ATS-friendly", "Compact - fit on one page",
         "Bold header band in teal", "Minimal and airy, lots of white space", "Timeline down the left for experience"]


class DesignError(ValueError):
    """The AI's design was unsafe or unusable. `problems` lists why, in plain words."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


# ------------------------------------------------------------------ CSS sanitiser
TPL_CLASS = re.compile(r"\.tpl-[a-z0-9_-]+")


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


_COMPOUND = re.compile(r"^(?P<el>\*|[a-z][a-z0-9]*)?(?P<rest>(?:\.[a-z][a-z0-9_-]*|::?[a-z-]+)*)$")


def _check_selector(sel: str) -> str | None:
    """Return a problem description, or None if the selector only uses the CV's own classes/elements."""
    sel = sel.strip()
    if not sel:
        return "empty selector"
    for part in re.split(r"\s*[>+~]\s*|\s+", sel):
        if not part:
            continue
        m = _COMPOUND.match(part)
        if not m:
            return f"selector '{sel}' uses syntax that isn't allowed"
        el = m.group("el")
        if el and el not in ELEMENTS:
            return f"element '{el}' isn't part of the CV"
        for tok in re.findall(r"\.[a-z][a-z0-9_-]*|::?[a-z-]+", m.group("rest")):
            if tok.startswith("."):
                if tok[1:] not in CLASSES:
                    return f"class '{tok}' isn't part of the CV"
            elif tok.lstrip(":") not in PSEUDOS:
                return f"pseudo-class '{tok}' isn't allowed"
    return None


def _scope(sel: str, scope: str) -> str:
    """Prefix a selector with the template's body class so a design can't leak onto other templates."""
    sel = sel.strip()
    m = re.match(r"^(body)?((?:\.cv)?)(?=[\s.:>+~]|$)", sel)
    if m and (m.group(1) or m.group(2)):
        rest = sel[m.end():]
        return f"body.cv.{scope}{rest}"
    return f"body.{scope} {sel}"


def _decorative(selector: str) -> bool:
    """True when every selector targets only .side-bg - an empty, aria-hidden element that paints the sidebar.
    Only it may be positioned absolute/fixed (it holds no text, so it can't be used to cover or fake content)."""
    parts = [x.strip() for x in selector.split(",") if x.strip()]
    return bool(parts) and all(re.search(r"\.side-bg$", x) for x in parts)


def _check_value(prop: str, value: str, selector: str) -> str | None:
    v = value.strip()
    if not v:
        return f"{prop}: empty value"
    if prop == "content":
        return None if CONTENT_OK.match(v) else f"content: {v[:30]} (only simple separators are allowed)"
    if not VALUE_CHARS.match(v):
        return f"{prop}: unexpected characters in '{v[:40]}'"
    for fn in re.findall(r"([a-z-]+)\s*\(", v, re.I):
        if fn.lower() not in FUNC_ALLOW:
            return f"{prop}: function {fn}() isn't allowed"
    low = v.lower().replace("!important", "").strip()
    if prop == "position" and low not in ("static", "relative") and not (
            low in ("absolute", "fixed") and _decorative(selector)):
        return "position: only static/relative are allowed (no overlays) - except on .side-bg"
    if prop in ("top", "right", "bottom", "left", "inset") and not _decorative(selector) and low not in ("0", "auto"):
        return f"{prop}: offsets are only allowed on .side-bg"
    if prop == "z-index" and not re.fullmatch(r"-?\d{1,2}", low):
        return "z-index: use a small whole number"
    if prop == "display" and low == "none" and not re.search(r"side-bg|\.sep|\.links|\.photo|::?(before|after|marker)",
                                                            selector):
        return f"display: none on '{selector}' would hide CV content"
    if prop == "opacity":
        try:
            if float(low) < 0.5:
                return "opacity below 0.5 would make text hard to read"
        except ValueError:
            return "opacity: not a number"
    if prop in ("font-size",):
        m = re.match(r"^([\d.]+)(pt|px)$", low)
        if m and ((m.group(2) == "pt" and float(m.group(1)) < 7) or (m.group(2) == "px" and float(m.group(1)) < 9)):
            return "font-size below 7pt is too small to read"
    return None


def sanitise_css(css: str, scope: str) -> tuple[str, list[str]]:
    """(clean scoped CSS, notes about dropped bits). Raises DesignError for anything dangerous."""
    if not isinstance(css, str):
        raise DesignError(["the design had no CSS"])
    if len(css) > MAX_CSS:
        raise DesignError([f"the CSS is too long ({len(css)} characters, max {MAX_CSS})"])
    raw = _strip_comments(css)
    bad = sorted({m.group(0).strip().lower() for m in DANGER.finditer(raw)})
    if bad:
        raise DesignError([f"the CSS used something that isn't allowed: {', '.join(bad)}"])
    out, notes, i, n = [], [], 0, len(raw)
    while i < n:
        j = raw.find("{", i)
        if j < 0:
            if raw[i:].strip():
                notes.append("dropped trailing text outside any rule")
            break
        head = raw[i:j].strip()
        k = raw.find("}", j)
        if k < 0:
            raise DesignError(["the CSS has an unclosed { block"])
        body = raw[j + 1:k]
        if "{" in body:
            if head.lower().startswith("@media"):
                depth, q = 1, j + 1
                while q < n and depth:
                    depth += {"{": 1, "}": -1}.get(raw[q], 0)
                    q += 1
                notes.append(f"dropped an {head.split()[0]} block (not supported in CV designs)")
                i = q
                continue
            raise DesignError(["the CSS has nested blocks that aren't allowed"])
        i = k + 1
        if head.startswith("@"):
            if head.lower() != "@page":
                notes.append(f"dropped {head.split()[0]} (not supported)")
                continue
            decls = []
            for d in body.split(";"):
                if ":" not in d:
                    continue
                prop, val = (x.strip() for x in d.split(":", 1))
                if prop.lower() in PAGE_PROPS and VALUE_CHARS.match(val) and "(" not in val:
                    decls.append(f"{prop.lower()}:{val}")
            if decls:
                out.append("@page{" + ";".join(decls) + "}")
            continue
        # template scope classes (".tpl-classic .name", "body.tpl-x") are dropped: every design is re-scoped
        sels = [TPL_CLASS.sub("", s).strip() or "body" for s in head.split(",") if s.strip()]
        head = ",".join(sels)
        kept_sels = []
        for s in sels:
            problem = _check_selector(s)
            if problem:
                notes.append(f"dropped selector: {problem}")
            else:
                kept_sels.append(s)
        if not kept_sels:
            continue
        decls = []
        for d in body.split(";"):
            if not d.strip():
                continue
            if ":" not in d:
                notes.append(f"dropped '{d.strip()[:30]}' (not a property)")
                continue
            prop, val = d.split(":", 1)
            prop = prop.strip().lower()
            if prop.startswith("--"):
                if prop not in VAR_ALLOW:
                    notes.append(f"dropped custom property {prop}")
                    continue
            elif not PROP_ALLOW.match(prop):
                notes.append(f"dropped property {prop} (not in the CV design allowlist)")
                continue
            problem = _check_value(prop, val, head)
            if problem:
                notes.append(f"dropped {problem}")
                continue
            decls.append(f"{prop}:{val.strip()}")
        if decls:
            out.append(",".join(_scope(s, scope) for s in kept_sels) + "{" + ";".join(decls) + "}")
    return "\n".join(out), notes


# ------------------------------------------------------------------ layout, colours, fonts
def validate_layout(d) -> tuple[dict, list[str]]:
    d = d if isinstance(d, dict) else {}
    notes, lay = [], {}
    for k, opts in LAYOUT_SCHEMA.items():
        v = d.get(k, opts[0])
        if v not in opts:
            notes.append(f"layout {k} '{v}' isn't an option - used '{opts[0]}'")
            v = opts[0]
        lay[k] = v
    side = [k for k in (d.get("sidebar_sections") or []) if k in SIDEBAR_OK]
    if lay["structure"] == "sidebar" and not side:
        side = ["skills", "certifications", "education"]
    lay["sidebar_sections"] = side if lay["structure"] == "sidebar" else []
    if lay["structure"] != "sidebar":
        lay["contact_in"] = "header"
        lay["photo_position"] = "header"
    lay["header_in_main"] = bool(d.get("header_in_main", lay["structure"] == "sidebar"))
    lay["photo"] = bool(d.get("photo", False))
    order = [k for k in (d.get("section_order") or []) if k in SECTION_KEYS]
    lay["section_order"] = list(dict.fromkeys(order))
    return lay, notes


def validate_colours(d, base: str = "navy") -> tuple[dict, list[str]]:
    pal = cv_render.palettes()
    out = {k: v for k, v in (pal.get(base) or pal["navy"]).items() if k in PALETTE_KEYS}
    notes = []
    for k, v in (d if isinstance(d, dict) else {}).items():
        if k not in PALETTE_KEYS:
            continue
        if isinstance(v, str) and HEX.match(v.strip()):
            out[k] = v.strip().lower()
        else:
            notes.append(f"colour {k} '{str(v)[:20]}' isn't a #hex colour - kept the default")
    return out, notes


def validate_fonts(d) -> dict:
    d = d if isinstance(d, dict) else {}
    return {k: (d.get(k) if d.get(k) in cv_render.FONT_STACKS else "sans") for k in ("body", "heading")}


def _lum(hexc: str) -> float:
    h = hexc.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return round((la + 0.05) / (lb + 0.05), 2)


def contrast_report(colours: dict, layout: dict) -> list[dict]:
    """WCAG AA checks (4.5:1 for text) on the colour pairs this layout actually uses."""
    pairs = [("Body text", "ink", "#ffffff"), ("Secondary text", "muted", "#ffffff"),
             ("Headings / accent", "accent", "#ffffff"), ("Text on accent", "accent_text", "accent")]
    if layout.get("structure") == "sidebar":
        pairs += [("Sidebar text", "side_ink", "side_bg"), ("Sidebar secondary text", "side_muted", "side_bg")]
    out = []
    for label, fg, bg in pairs:
        f = colours.get(fg, "#000000")
        b = colours.get(bg, bg) if not bg.startswith("#") else bg
        r = contrast(f, b)
        out.append({"label": label, "ratio": r, "ok": r >= 4.5})
    return out


MULTI_COL = re.compile(r"column-count|(?<![-\w])columns\s*:|grid-template-columns|float\s*:|position\s*:\s*(absolute|fixed)",
                       re.I)


def ats_safe(layout: dict, css: str) -> bool:
    """Computed from the layout and CSS - never from what the AI claims."""
    return layout.get("structure") == "single" and not MULTI_COL.search(css or "")


def docx_style(layout: dict, fonts: dict) -> str:
    """Nearest Word style, so DOCX output stays close to the design."""
    if fonts.get("heading") == "serif" or fonts.get("body") == "serif":
        return "executive"
    if layout.get("structure") == "sidebar":
        return "modern"
    return "classic"


# ------------------------------------------------------------------ storage
def user_dir() -> Path:
    d = cv_render.user_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def drafts_dir() -> Path:
    d = user_dir() / "_drafts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _now() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat()


def _draft_path(draft_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", str(draft_id or "")):
        raise ValueError("unknown design draft")
    return drafts_dir() / f"{draft_id}.json"


def load_draft(draft_id: str) -> dict:
    p = _draft_path(draft_id)
    if not p.exists():
        raise ValueError("unknown design draft")
    return json.loads(p.read_text(encoding="utf-8"))


def _save_draft(d: dict) -> dict:
    d["versions"] = d["versions"][-MAX_VERSIONS:]
    d["current"] = min(d.get("current", len(d["versions"]) - 1), len(d["versions"]) - 1)
    _draft_path(d["id"]).write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    return d


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:40] or "design"
    return cv_render.USER_PREFIX + s


def _unique(slug: str) -> str:
    base, n = slug, 2
    while (cv_render.user_dir() / slug).exists() or (cv_render.TEMPLATES_DIR / slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


def manifest_for(version: dict, name: str, title: str, prompts: list[str]) -> dict:
    lay, fonts = version["layout"], version["fonts"]
    return {"title": title, "description": version.get("summary") or "Designed in CV Studio",
            "structure": lay["structure"], "sidebar_side": lay["sidebar_side"], "contact_in": lay["contact_in"],
            "header_in_main": lay["header_in_main"], "sidebar_sections": lay["sidebar_sections"],
            "columns": 2 if lay["structure"] == "sidebar" else 1, "ats_safe": version["ats_safe"],
            "photo": lay["photo"], "photo_position": lay["photo_position"], "photo_shape": lay["photo_shape"],
            "section_order": lay["section_order"], "fonts": fonts, "colours": version["colours"],
            "base_palette": version.get("base_palette") or "navy", "docx_style": docx_style(lay, fonts),
            "created_from": prompts[-5:], "created_at": _now(), "studio": True, "name": name,
            "recommended_for": ["your own design"]}


def draft_design(version: dict) -> dict:
    """The {"manifest", "css"} pair cv_render.preview accepts for an unsaved version."""
    m = manifest_for(version, "my-draft", "Draft", [])
    m["palettes"] = ["custom"]
    return {"manifest": m, "css": scope_css(version["design_css"], "tpl-my-draft", version["layout"])}


SIDEBAR_BASE = (".side{background:var(--side-bg);color:var(--side-ink)}"
                ".side .sec-title,.side .kv .k{color:var(--side-ink)}"
                ".side .contact,.side .contact a,.side .kv .v,.side .items{color:var(--side-muted)}")


def scope_css(clean_unscoped: str, scope: str, layout: dict | None = None) -> str:
    """Re-scope stored CSS (kept unscoped as design.css) for a given template class. Sidebar designs get a
    baseline first that paints the sidebar column, so its light text never ends up on a white page."""
    base = SIDEBAR_BASE if (layout or {}).get("structure") == "sidebar" else ""
    css, _ = sanitise_css(base + chr(10) + clean_unscoped, scope)
    return css


def _unscoped(css_scoped: str, scope: str) -> str:
    return css_scoped.replace(f"body.cv.{scope}", "body.cv").replace(f"body.{scope} ", "")


# ------------------------------------------------------------------ AI
def pick_provider(name=None):
    """(key, provider) using the person's AI: cv.design_provider, else the advert reader's, else hand-off AI."""
    from . import ai_runner, score
    key = name
    if not key:
        try:
            key = ((score.load_prefs().get("cv") or {}).get("design_provider")) or None
        except Exception:
            key = None
    if not key:
        try:
            from . import advert_read
            key = advert_read.cfg().get("provider")
        except Exception:
            key = None
    if not key or key in ("rules", "template"):
        from . import dispatch
        key = dispatch.worker_key()
    if not key:
        raise DesignError(["no AI found - install Claude Code, Codex, Gemini CLI or Ollama to design with your AI"])
    return key, ai_runner.get(key)


def _skeleton() -> str:
    return ('<body class="cv tpl-NAME has-photo|no-photo">\n'
            ' <header class="cv-head"><img class="photo photo-round"><div class="ident"><h1 class="name"></h1>'
            '<p class="headline"></p></div><ul class="contact"><li><a></a></li></ul></header>\n'
            ' (sidebar layouts: <div class="side-bg"></div><div class="cols cols-left|cols-right">'
            '<aside class="side">...sections...</aside><main class="main">...</main></div>)\n'
            ' <main class="main"><section class="sec sec-experience"><h2 class="sec-title"><span>Experience</span></h2>'
            '<div class="sec-body"><article class="role"><div class="role-head"><h3 class="role-title"></h3>'
            '<span class="role-org"></span><span class="role-dates"></span></div>'
            '<ul class="bullets"><li></li></ul></article></div></section>\n'
            '  other sections: sec-profile (p.text), sec-skills (div.kv > span.k + span.v > span.tok + span.sep), '
            'sec-certifications / sec-education (ul.items > li), sec-highlights (ul.bullets)</main>\n</body>')


def build_prompt(request: str, base: dict, base_css: str, current: dict | None, history: list[str]) -> str:
    cur = ""
    if current:
        cur = ("\nCURRENT DESIGN (change it as asked, keep what the person didn't mention):\n"
               + json.dumps({"layout": current["layout"], "colours": current["colours"], "fonts": current["fonts"],
                             "css": current["design_css"]}, ensure_ascii=False))
    earlier = ("\nEARLIER REQUESTS IN THIS DESIGN:\n- " + "\n- ".join(history)) if history else ""
    return f"""You design the LOOK of a CV. You never write CV content: names, jobs and text come from the person's
facts and are inserted by the app. Return ONLY one JSON object, no prose:
{{"name": "<2-4 word name for this design>", "summary": "<one sentence describing the design>",
 "layout": {{"structure": "single|sidebar", "sidebar_side": "left|right",
            "sidebar_sections": [subset of {SIDEBAR_OK}], "contact_in": "header|sidebar",
            "header_in_main": true|false, "photo": false, "photo_position": "header|sidebar",
            "photo_shape": "round|square", "section_order": [order of {SECTION_KEYS}]}},
 "colours": {{{", ".join(f'"{k}": "#hex"' for k in PALETTE_KEYS)}}},
 "fonts": {{"heading": "sans|serif|mono", "body": "sans|serif|mono"}},
 "css": "<CSS>"}}

The CV HTML looks like this (use ONLY these classes and elements in selectors):
{_skeleton()}
Classes: {", ".join(sorted(CLASSES))}  (do not use .tpl-* classes - the app scopes your CSS itself)

CSS rules (anything else is removed or rejected):
- No @import, url(), web fonts, attr(), escapes, @media or scripts. Use system fonts via the fonts field.
- Colours via the palette variables where possible: var(--accent), var(--ink), var(--muted), var(--rule), var(--tint),
  var(--side-bg), var(--side-ink), var(--side-muted), var(--accent-text). Sizes in pt/mm. You may set --fs, --gap, --pad-x.
- position only static/relative; no display:none on content; `content:` only for simple separators like "·".
- A4 print. Keep text readable (body 9-10.5pt, headings larger). Body text colours must meet WCAG AA on white.
- Sidebar layouts: style .side-bg (it paints the sidebar), .cols, .side and .main.
- If the person asks for ATS-friendly / applicant-tracking-safe: use structure "single", no grid/columns/floats.

STARTING POINT (template "{base.get('name')}" - {base.get('description', '')}):
layout: {json.dumps({k: base.get(k) for k in ("structure", "sidebar_side", "sidebar_sections", "contact_in", "header_in_main")})}
css: {TPL_CLASS.sub("", base_css)[:6000]}
{cur}{earlier}

THE PERSON'S REQUEST:
{request.strip()[:MAX_PROMPT]}
"""


def _clip(text: str, limit: int) -> str:
    """Trim, then shorten to the last whole word at or before `limit`, adding an ellipsis if cut."""
    s = str(text or "").strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    head = cut[: cut.rfind(" ")].rstrip() if " " in cut else cut.rstrip()
    return (head or cut.rstrip()) + "…"


def _version_from(raw, base_palette: str, prompt: str) -> dict:
    if not isinstance(raw, dict):
        raise DesignError(["the AI didn't return a design (expected a JSON object)"])
    lay, n1 = validate_layout(raw.get("layout"))
    cols, n2 = validate_colours(raw.get("colours"), base_palette)
    fonts = validate_fonts(raw.get("fonts"))
    scoped, n3 = sanitise_css(str(raw.get("css") or ""), "tpl-my-draft")
    design_css = _unscoped(scoped, "tpl-my-draft")
    v = {"at": _now(), "prompt": prompt, "name": str(raw.get("name") or "My design")[:40],
         "summary": _clip(raw.get("summary"), 280), "layout": lay, "colours": cols, "fonts": fonts,
         "design_css": design_css, "base_palette": base_palette, "notes": n1 + n2 + n3}
    v["ats_safe"] = ats_safe(lay, design_css)
    v["contrast"] = contrast_report(cols, lay)
    return v


def design(request: str, base_template: str | None = None, draft_id: str | None = None, provider=None,
           progress=lambda s: None) -> dict:
    """Ask the person's AI for a design (new draft) or a refinement (existing draft). Returns the draft."""
    request = str(request or "").strip()
    if not request:
        raise DesignError(["describe the design you want first"])
    if len(request) > MAX_PROMPT:
        raise DesignError([f"keep the request under {MAX_PROMPT} characters"])
    if draft_id:
        d = load_draft(draft_id)
        current = d["versions"][d["current"]]
    else:
        d = {"id": uuid.uuid4().hex[:12], "created": _now(), "base": base_template or "classic", "versions": [],
             "current": -1, "provider": None}
        current = None
    base = cv_render.get_template(d["base"])
    base_palette = next((p for p in base["palettes"] if p in cv_render.palettes()), "navy")
    if isinstance(provider, tuple):
        key, prov = provider
    elif provider is not None and hasattr(provider, "json"):
        key, prov = getattr(provider, "key", "ai"), provider
    else:
        key, prov = pick_provider(provider)
    d["provider"] = key
    history = [v["prompt"] for v in d["versions"]]
    prompt = build_prompt(request, base, cv_render.template_css(base), current, history)
    progress(f"asking {getattr(prov, 'name', key)} for a design")
    raw = prov.json(prompt, timeout=240)
    try:
        v = _version_from(raw, base_palette, request)
    except DesignError as e:
        progress("the first design broke the safety rules - asking for a fix")
        raw = prov.json(prompt + "\n\nYOUR LAST ANSWER WAS REJECTED: " + "; ".join(e.problems)
                        + "\nReturn the JSON again without those problems.", timeout=240)
        v = _version_from(raw, base_palette, request)
    d["versions"].append(v)
    d["current"] = len(d["versions"]) - 1
    progress("checking contrast and ATS safety")
    return public_draft(_save_draft(d))


def set_version(draft_id: str, n: int) -> dict:
    d = load_draft(draft_id)
    if not isinstance(n, int) or not 0 <= n < len(d["versions"]):
        raise ValueError("no such version")
    d["current"] = n
    return public_draft(_save_draft(d))


def public_draft(d: dict) -> dict:
    cur = d["versions"][d["current"]] if d["versions"] else None
    return {"id": d["id"], "base": d["base"], "provider": d.get("provider"), "current": d["current"],
            "versions": [{"n": i, "prompt": v["prompt"], "name": v["name"], "summary": v["summary"],
                          "ats_safe": v["ats_safe"], "at": v["at"]} for i, v in enumerate(d["versions"])],
            "now": None if not cur else {k: cur[k] for k in ("name", "summary", "layout", "colours", "fonts",
                                                              "ats_safe", "contrast", "notes")}}


def preview_draft(draft_id: str, n: int | None = None, content=None) -> str:
    d = load_draft(draft_id)
    v = d["versions"][d["current"] if n is None else n]
    return cv_render.preview(content=content if content is not None else _content(), design=draft_design(v))


def _content():
    from . import profile
    c = profile.load_content()
    if c:
        return c
    return json.loads(paths.resource("cv_content.example.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ saved designs
def save(draft_id: str, title: str, n: int | None = None) -> str:
    d = load_draft(draft_id)
    v = d["versions"][d["current"] if n is None else n]
    if not any(c["ok"] for c in v["contrast"] if c["label"] == "Body text"):
        raise DesignError(["body text doesn't meet WCAG AA contrast - refine the colours before saving"])
    title = (str(title or v["name"]).strip() or "My design")[:40]
    name = _unique(slugify(title))
    folder = user_dir() / name
    folder.mkdir(parents=True)
    _write(folder, name, title, v, [x["prompt"] for x in d["versions"][: (d["current"] if n is None else n) + 1]])
    return name


def _write(folder: Path, name: str, title: str, v: dict, prompts: list[str]):
    (folder / "manifest.json").write_text(json.dumps(manifest_for(v, name, title, prompts), indent=1,
                                                     ensure_ascii=False), encoding="utf-8")
    (folder / "design.css").write_text(v["design_css"], encoding="utf-8")
    (folder / "style.css").write_text(scope_css(v["design_css"], f"tpl-{name}", v["layout"]), encoding="utf-8")
    (folder / "layout.json").write_text(json.dumps(v["layout"], indent=1), encoding="utf-8")


def _saved(name: str) -> Path:
    if not (isinstance(name, str) and name.startswith(cv_render.USER_PREFIX)
            and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,60}", name)):
        raise ValueError("only your own saved designs can be changed")
    p = cv_render.user_dir() / name
    if not (p / "manifest.json").exists():
        raise ValueError("no saved design with that name")
    return p


def mine() -> list[dict]:
    return [t for t in cv_render.list_templates() if t.get("mine")]


def rename(name: str, title: str) -> dict:
    p = _saved(name)
    m = json.loads((p / "manifest.json").read_text(encoding="utf-8"))
    m["title"] = (str(title or "").strip() or m.get("title") or name)[:40]
    (p / "manifest.json").write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"name": name, "title": m["title"]}


def duplicate(name: str) -> str:
    p = _saved(name)
    m = json.loads((p / "manifest.json").read_text(encoding="utf-8"))
    new = _unique(slugify((m.get("title") or name) + " copy"))
    dst = cv_render.user_dir() / new
    shutil.copytree(p, dst)
    m.update(name=new, title=((m.get("title") or name) + " (copy)")[:40], created_at=_now())
    (dst / "manifest.json").write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    layout = json.loads((dst / "layout.json").read_text(encoding="utf-8"))
    (dst / "style.css").write_text(scope_css((dst / "design.css").read_text(encoding="utf-8"), f"tpl-{new}", layout),
                                   encoding="utf-8")
    return new


def delete(name: str, confirm: bool = False) -> dict:
    p = _saved(name)
    if confirm is not True:
        raise ValueError("deleting a design needs confirm=true")
    shutil.rmtree(p)
    return {"deleted": name}


def export(name: str) -> dict:
    p = _saved(name)
    m = json.loads((p / "manifest.json").read_text(encoding="utf-8"))
    return {"jobhunt_cv_design": 1, "title": m.get("title"), "summary": m.get("description"),
            "layout": json.loads((p / "layout.json").read_text(encoding="utf-8")), "colours": m.get("colours"),
            "fonts": m.get("fonts"), "base_palette": m.get("base_palette"),
            "css": (p / "design.css").read_text(encoding="utf-8"), "created_from": m.get("created_from") or []}


def import_design(bundle) -> str:
    """Install a design someone exported. Everything is re-validated as if an AI had written it."""
    if isinstance(bundle, (bytes, str)):
        if len(bundle) > 64 * 1024:
            raise DesignError(["that design file is too big"])
        try:
            bundle = json.loads(bundle)
        except ValueError:
            raise DesignError(["that isn't a CV design file (expected JSON)"])
    if not isinstance(bundle, dict) or bundle.get("jobhunt_cv_design") != 1:
        raise DesignError(["that isn't a Legwork CV design file"])
    v = _version_from({"layout": bundle.get("layout"), "colours": bundle.get("colours"), "fonts": bundle.get("fonts"),
                       "css": bundle.get("css"), "name": bundle.get("title"), "summary": bundle.get("summary")},
                      bundle.get("base_palette") if bundle.get("base_palette") in cv_render.palettes() else "navy",
                      "imported")
    title = (str(bundle.get("title") or "Imported design").strip() or "Imported design")[:40]
    name = _unique(slugify(title))
    folder = user_dir() / name
    folder.mkdir(parents=True)
    _write(folder, name, title, v, [str(x)[:300] for x in (bundle.get("created_from") or [])][-5:] + ["imported"])
    return name
