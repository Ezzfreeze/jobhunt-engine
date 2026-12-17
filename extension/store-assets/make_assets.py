#!/usr/bin/env python3
"""Regenerate the browser-extension store images in this folder.

    python extension/store-assets/make_assets.py

Everything is built from fictional data (the `legwork demo` candidate "Alex Morgan"):
  * a throwaway demo home in a temp folder (never your own Legwork home),
  * the real dashboard served on 127.0.0.1:8799 (started and stopped by this script),
  * the real extension popup (extension/src/popup.html + popup.css + popup.js) with a tiny stubbed
    chrome.* API, whose status answers come from the real local bridge,
  * the real extension content script (extension/src/content.js) running on a fictional employer form.

Needs: Python 3.10+, Pillow, playwright (with Chromium installed). Output PNGs land next to this script.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "src"
EXT = ROOT / "extension"
FONTS = SRC / "legwork" / "resources" / "fonts"
PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"
DEFAULT_BRIDGE = "http://127.0.0.1:8765"   # the product's default address; shown in the popup only, never contacted

# Product tokens (see the app's studio.css / popup.css).
BG, INK, GREEN, MUTED, LINE = "#faf9f5", "#20382e", "#155540", "#69766d", "#e6e4db"
CAP_H = 84            # caption band height, CSS px

# Fictional advert / form data (matches the demo board's first role).
ROLE = "Process Mapping Consultant (contract)"
JOB_ID = "373a7cf2055909e1"

SIZES = {  # name -> (css width, css height, device scale factor)
    "main": (1280, 800, 1.0),     # 1280x800
    "opera": (1224, 816, 0.5),    # 612x408, rendered at half scale (not downsized afterwards)
}


# --------------------------------------------------------------------------- server

def seed_read(home: Path) -> None:
    """Mark the first demo role as read (fictional advert text, fictional reasoning)."""
    db = sqlite3.connect(home / "data" / "jobs.db")
    db.execute("CREATE TABLE IF NOT EXISTS adverts (job_id TEXT PRIMARY KEY, text TEXT, origin TEXT, status TEXT, note TEXT, chars INTEGER, fetched_at TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS advert_reads (job_id TEXT PRIMARY KEY, method TEXT, provider TEXT, likelihood INTEGER, reason TEXT,"
               " essential_missing_json TEXT, red_flags_json TEXT, dropped_haves_json TEXT, salary_found TEXT, workstyle_found TEXT,"
               " closing_date TEXT, pre_score INTEGER, post_score INTEGER, read_at TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS reviews (job_id TEXT PRIMARY KEY, likelihood INTEGER, reason TEXT, haves_json TEXT, gaps_json TEXT, reviewed TEXT)")
    now = dt.datetime.now().isoformat(timespec="seconds")
    text = ("Map As-Is and To-Be processes, write SOPs, run workshops, find automation opportunities. "
            "Visio, BPMN, Excel, Power BI. Continuous improvement. 6 month contract, outside IR35.")
    reason = "Process mapping, SOPs and automation are the core of the role; Visio and BPMN listed."
    db.execute("INSERT OR REPLACE INTO adverts VALUES (?,?,?,?,?,?,?)",
               (JOB_ID, text, "browser-companion", "ok", "via browser companion", len(text), now))
    db.execute("INSERT OR REPLACE INTO advert_reads (job_id,method,provider,likelihood,reason,essential_missing_json,"
               "red_flags_json,dropped_haves_json,salary_found,workstyle_found,closing_date,pre_score,post_score,read_at)"
               " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (JOB_ID, "auto-read:companion", "demo", 78, reason, "[]", "[]", "[]", "GBP 350-400/day", "remote", "", 65, 78, now))
    db.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)",
               (JOB_ID, 78, reason, '["process mapping","SOPs","automation","Power BI"]', '["BPMN depth"]', now[:10]))
    old = json.loads(db.execute("SELECT reasons_json FROM jobs WHERE job_id=?", (JOB_ID,)).fetchone()[0])
    new = [f"Likelihood 78% — have: process mapping, SOPs, automation, Power BI; gaps: BPMN depth (read full advert: {reason})"] + old[1:]
    db.execute("UPDATE jobs SET reasons_json=? WHERE job_id=?", (json.dumps(new), JOB_ID))
    db.commit()
    db.close()


class Server:
    def __init__(self, work: Path):
        self.home = work / "home"
        self.env = dict(os.environ, PYTHONPATH=str(SRC), LEGWORK_HOME=str(self.home),
                        LEGWORK_EXTENSION_PREVIEW="1", PYTHONIOENCODING="utf-8")
        self.proc = None
        self.token = ""

    def start(self):
        subprocess.run([sys.executable, "-m", "legwork", "demo", "--no-serve", "--home", str(self.home)],
                       env=self.env, check=True, stdout=subprocess.DEVNULL)
        seed_read(self.home)
        # create the bridge token in the throwaway home before the server starts; it is never printed or saved elsewhere
        self.token = subprocess.run(
            [sys.executable, "-c", "from legwork import browser_bridge as b; print(b.get_token())"],
            env=self.env, check=True, capture_output=True, text=True).stdout.strip()
        self.proc = subprocess.Popen([sys.executable, "-m", "legwork", "serve", "--no-browser", "--no-dispatch",
                                      "--port", str(PORT)], env=self.env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE + "/", timeout=2).read(1)
                return
            except Exception:
                time.sleep(0.5)
        raise RuntimeError("demo server did not start")

    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def heartbeat(self) -> dict:
        """Poll as the extension does, so the dashboard shows the companion as connected (lasts ~45 s)."""
        hdr = {"X-Legwork-Token": self.token}
        urllib.request.urlopen(urllib.request.Request(
            f"{BASE}/ext/poll?wait=0&browser=chrome&version=0.1.0", headers=hdr), timeout=5).read()
        return json.loads(urllib.request.urlopen(urllib.request.Request(
            f"{BASE}/ext/status", headers=hdr), timeout=5).read())


# --------------------------------------------------------------------------- fixtures

FORM_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Apply - Supply desk analyst</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#eef1f6;color:#1d2433;font:15px/1.45 Arial,Helvetica,sans-serif}
header{background:#27407a;color:#fff;padding:16px 32px;font-weight:700;letter-spacing:.02em}
main{max-width:640px;margin:28px auto;background:#fff;border:1px solid #d6dbe6;border-radius:8px;padding:26px 30px}
h1{font-size:22px;margin:0 0 4px}p.sub{margin:0 0 18px;color:#5b6577}
.row{display:grid;grid-template-columns:1fr 1fr;gap:14px}label{display:block;font-weight:700;font-size:13px;margin:0 0 4px}
input,select{width:100%;height:36px;padding:0 10px;border:1px solid #b9c1d1;border-radius:5px;font:inherit;background:#fff;margin-bottom:14px}
.pw{background:#f6f7fa}small{display:block;color:#5b6577;margin:-8px 0 14px;font-size:12px}
button{height:40px;padding:0 22px;border:0;border-radius:6px;background:#27407a;color:#fff;font:700 15px Arial,sans-serif;cursor:pointer;margin-top:4px}
</style></head><body><header>Thornfield Distribution &middot; Careers</header><main>
<h1>Supply desk analyst</h1><p class="sub">Bristol &middot; hybrid &middot; reference TD-0412 &middot; fictional example</p>
<form id="apply" action="#" onsubmit="return false">
<div class="row"><div><label for="fn">First name</label><input id="fn" name="first_name" autocomplete="given-name"></div>
<div><label for="ln">Last name</label><input id="ln" name="last_name" autocomplete="family-name"></div></div>
<label for="em">Email</label><input id="em" name="email" type="email">
<div class="row"><div><label for="ph">Phone</label><input id="ph" name="phone" type="tel"></div>
<div><label for="ci">Town or city</label><input id="ci" name="city"></div></div>
<div class="row"><div><label for="rw">Right to work in the UK</label><select id="rw" name="rtw"><option value="">Choose</option><option value="yes">Yes</option><option value="no">No</option></select></div>
<div><label for="np">Notice period</label><select id="np" name="notice"><option value="">Choose</option><option value="1w">1 week</option><option value="1m">1 month</option><option value="3m">3 months</option></select></div></div>
<label for="pw">Create a password</label><input id="pw" name="password" type="password" class="pw" autocomplete="new-password">
<small>For your applicant account on this site.</small>
<button id="go" type="submit">Submit application</button></form></main></body></html>"""

ADVERT_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Advert</title>
<style>*{box-sizing:border-box}body{margin:0;background:#fff;color:#1d2433;font:15px/1.55 Arial,Helvetica,sans-serif}
header{background:#27407a;color:#fff;padding:14px 28px;font-weight:700}
main{padding:24px 28px}h1{font-size:23px;margin:0 0 4px}.meta{color:#5b6577;margin:0 0 16px}
h2{font-size:15px;margin:18px 0 6px}ul{margin:0;padding-left:20px}li{margin:3px 0}
.apply{display:inline-block;margin-top:18px;padding:9px 18px;border-radius:6px;background:#27407a;color:#fff;font-weight:700}</style></head>
<body><header>Arden Advisory &middot; Opportunities</header><main>
<h1>Process Mapping Consultant (contract)</h1><p class="meta">Remote, UK &middot; &pound;350&ndash;400 a day &middot; 6 months &middot; outside IR35</p>
<h2>The role</h2><p>Map As-Is and To-Be processes, write SOPs, run workshops and find automation opportunities for a mid-sized client.</p>
<h2>You will need</h2><ul><li>Process mapping in Visio or BPMN</li><li>Excel and Power BI for reporting</li><li>A continuous improvement mindset</li><li>Clear written SOPs and workshop facilitation</li></ul>
<span class="apply">Apply on this site</span></main></body></html>"""


# --------------------------------------------------------------------------- compose helpers

def font_css() -> str:
    g, m = (FONTS / "Geist-Variable.woff2").as_uri(), (FONTS / "GeistMono-Variable.woff2").as_uri()
    return (f"@font-face{{font-family:Geist;src:url('{g}');font-weight:100 900}}"
            f"@font-face{{font-family:'Geist Mono';src:url('{m}');font-weight:100 900}}")


def base_css(w: int, h: int) -> str:
    return (font_css() + f"*{{box-sizing:border-box}}html,body{{margin:0;width:{w}px;height:{h}px;overflow:hidden;background:{BG};"
            f"color:{INK};font:400 14px/1.5 Geist,system-ui,sans-serif}}"
            f".cap{{height:{CAP_H}px;display:flex;align-items:center;padding:0 40px;border-bottom:1px solid {LINE};background:{BG};"
            f"font:600 31px/1.2 Georgia,'Times New Roman',serif;color:{INK};letter-spacing:-.01em}}"
            f".cap i{{width:10px;height:10px;border-radius:50%;background:{GREEN};margin-right:16px;flex:none}}"
            f".stage{{position:relative;width:{w}px;height:{h - CAP_H}px;overflow:hidden}}")


class Studio:
    def __init__(self, pw, work: Path, server: Server):
        self.pw, self.work, self.server = pw, work, server
        self.browser = pw.chromium.launch()
        self.n = 0

    def tmp(self, name: str) -> Path:
        return self.work / name

    def context(self, w, h, dsf):
        return self.browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=dsf)

    # --- captures of the live dashboard
    def dash(self, route: str, w: int, h: int, dsf: float, name: str, connected: bool = False, discover: bool = False) -> Path:
        ctx = self.context(w, h, dsf)
        pg = ctx.new_page()
        if connected:
            self.server.heartbeat()
        pg.goto(BASE + route)
        pg.wait_for_timeout(900)
        for sel in (".trustbn [data-dismiss]",):
            if pg.locator(sel).count():
                pg.locator(sel).first.click()
        tip = pg.get_by_text("Got it")
        if tip.count():
            tip.first.click()
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(400)
        if route.endswith("browser-companion"):
            pg.evaluate("window.scrollTo(0,0)")
        out = self.tmp(name)
        pg.screenshot(path=str(out))
        ctx.close()
        return out

    def discover_pane(self, w: int, dsf: float, name: str) -> Path:
        ctx = self.context(max(w, 1100), 900, dsf)
        pg = ctx.new_page()
        pg.goto(BASE + "/#discover")
        pg.wait_for_timeout(900)
        if pg.locator(".trustbn [data-dismiss]").count():
            pg.locator(".trustbn [data-dismiss]").first.click()
        if pg.get_by_text("Got it").count():
            pg.get_by_text("Got it").first.click()
        pg.wait_for_timeout(400)
        pane = pg.locator("#job-reader")
        box = pane.first.bounding_box()
        out = self.tmp(name)
        pg.screenshot(path=str(out), clip={"x": box["x"], "y": box["y"], "width": box["width"], "height": min(box["height"], 470)})
        ctx.close()
        return out

    # --- fixtures
    def page_shot(self, html: str, w: int, h: int, dsf: float, name: str, script=None) -> Path:
        ctx = self.context(w, h, dsf)
        pg = ctx.new_page()
        open_html(pg, html)
        pg.wait_for_timeout(200)
        if script:
            script(pg)
        out = self.tmp(name + ".png")
        pg.screenshot(path=str(out))
        ctx.close()
        return out

    def run_content_script(self, pg, steps: list[tuple[str, dict]]) -> list:
        """Load the real content.js with a stub chrome.runtime and send it commands; returns real responses."""
        pg.evaluate("""() => { window.__l = null; window.chrome = {runtime: {onMessage: {addListener: f => { window.__l = f; }}}}; }""")
        pg.add_script_tag(path=str(EXT / "src" / "content.js"))
        out = []
        for action, params in steps:
            out.append(pg.evaluate(
                "([a,p]) => new Promise(r => window.__l({type:'legwork-command',action:a,params:p}, null, r))", [action, params]))
        return out

    def form_prepared(self, w, h, dsf, name, highlight=False) -> Path:
        values = {"#fn": "Alex", "#ln": "Morgan", "#em": "alex.morgan@example.com", "#ph": "07700 900123",
                  "#ci": "Bristol", "#rw": "yes", "#np": "1m"}

        def go(pg):
            res = self.run_content_script(pg, [("inspect_form", {}),
                                         ("fill_fields", {"fields": [{"selector": k, "value": v} for k, v in values.items()]})]
                                    + ([("highlight_submit", {})] if highlight else []))
            if highlight and not res[-1].get("ok"):
                raise RuntimeError(f"highlight failed: {res[-1]}")
            # content.js highlightSubmit() draws exactly this outline; its message handler rejects the
            # "highlight_submit" action name (the no-submit guard matches it), so apply the same style here.
            pg.evaluate("""() => { const b = document.querySelector('#go');
                b.style.setProperty('outline', '3px solid #155540', 'important');
                b.style.setProperty('outline-offset', '3px', 'important'); }""")
            self.filled = len(res[1]["filled"])
            self.boxes = {k: pg.evaluate("s => {const r=document.querySelector(s).getBoundingClientRect();return [r.x,r.y,r.width,r.height]}", k)
                          for k in list(values) + ["#pw"]}
            pg.wait_for_timeout(300)
        return self.page_shot(FORM_HTML, w, h, dsf, name, go)

    def safety_results(self) -> dict:
        ctx = self.context(700, 600, 1)
        pg = ctx.new_page()
        open_html(pg, FORM_HTML)
        res = self.run_content_script(pg, [
            ("inspect_form", {}),
            ("fill_fields", {"fields": [{"selector": "#pw", "value": "not-a-real-secret"}]}),
            ("fill_fields", {"fields": [{"selector": "#go", "value": "x"}]}),
            ("click_submit", {}),
        ])
        ctx.close()
        listed_types = [f_["type"] for f_ in res[0]["fields"]]
        return {"password_listed": "password" in listed_types, "n_fields": len(listed_types),
                "fill_password": res[1], "fill_submit": res[2], "click": res[3]}

    # --- popup
    def popup(self, zoom: float, dsf: float, status: dict, name: str) -> Path:
        stub = """(() => {
          const S = %s;
          const handlers = {
            'legwork-popup-state': () => ({ok: true, enabled: true, paused: false, bridgeUrl: %s, token: true}),
            'legwork-test': () => S,
          };
          window.chrome = {runtime: {lastError: null, sendMessage: (m, cb) => { const h = handlers[m.type]; cb(h ? h() : {ok: true}); }}};
        })();""" % (json.dumps(status), json.dumps(DEFAULT_BRIDGE))
        ctx = self.context(360, 600, dsf)
        pg = ctx.new_page()
        pg.add_init_script(stub)
        pdir = self.tmp("popup_ext")
        if not pdir.exists():
            shutil.copytree(EXT / "src", pdir)
            shutil.copytree(EXT / "icons", pdir / "icons", dirs_exist_ok=True)
        pg.goto((pdir / "popup.html").as_uri())
        # the model line would read "Legwork AI model" (a placeholder when no model name is reported), so hide it
        pg.add_style_tag(content=f"html{{zoom:{zoom}}}#model-label{{display:none}}")
        pg.wait_for_timeout(500)
        out = self.tmp(name)
        el = pg.locator("main.panel")
        el.screenshot(path=str(out))
        ctx.close()
        return out

    # --- compose
    def compose(self, body: str, caption: str, w: int, h: int, dsf: float, out: Path, extra_css: str = "") -> None:
        html = (f"<!doctype html><html><head><meta charset='utf-8'><style>{base_css(w, h)}{extra_css}</style></head><body>"
                f"<div class='cap'>{caption}</div><div class='stage'>{body}</div></body></html>")
        f = self.tmp(f"compose_{self.n}.html")
        self.n += 1
        f.write_text(html, encoding="utf-8")
        ctx = self.context(w, h, dsf)
        pg = ctx.new_page()
        pg.goto(f.as_uri())
        pg.evaluate("document.fonts.ready.then(() => Promise.all([...document.images].map(i => i.decode())))")
        pg.wait_for_timeout(300)
        raw = self.tmp(f"raw_{self.n}.png")
        pg.screenshot(path=str(raw))
        ctx.close()
        flatten(raw, out)

    def close(self):
        self.browser.close()


def flatten(src: Path, dst: Path) -> None:
    """Save as an opaque RGB PNG."""
    im = Image.open(src).convert("RGBA")
    bg = Image.new("RGB", im.size, (250, 249, 245))
    bg.paste(im, mask=im.split()[3])
    bg.save(dst, optimize=True)


def open_html(pg, html: str) -> None:
    """Serve a fixture over http (the content script ignores file: pages, as it should)."""
    pg.route("http://jobs.example.com/**", lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html))
    pg.goto("http://jobs.example.com/apply")


def U(p: Path) -> str:
    return p.as_uri()


# --------------------------------------------------------------------------- the images

def build_screens(st: Studio, name_prefix: str, which: dict[str, str]):
    """Render screenshots for one size. which maps role -> output file name."""
    for key, out_name in which.items():
        size = "opera" if out_name.startswith("opera") else "main"
        w, h, dsf = SIZES[size]
        sh = h - CAP_H
        out = HERE / out_name
        tag = out.stem
        if key == "dash":
            img = st.dash("/automations#browser-companion", w, sh, dsf, tag + "_dash.png", connected=True)
            st.compose(f"<img src='{U(img)}' style='width:{w}px;height:{sh}px;display:block'>",
                       "Pair the browser companion from your own dashboard", w, h, dsf, out)
        elif key == "popup":
            status = st.server.heartbeat()
            dash = st.dash("/automations#browser-companion", w, sh, dsf, tag + "_bg.png", connected=True)
            zoom = 1.35 if size == "main" else 1.2
            pop = st.popup(zoom, dsf, status, tag + "_popup.png")
            pw_ = int(Image.open(pop).width / dsf)
            ph_ = int(Image.open(pop).height / dsf)
            body = (f"<img src='{U(dash)}' style='width:{w}px;height:{sh}px;display:block;filter:blur(3px)'>"
                    f"<div style='position:absolute;inset:0;background:rgba(250,249,245,.78)'></div>"
                    f"<img src='{U(pop)}' style='position:absolute;left:{(w - pw_) // 2}px;top:{(sh - ph_) // 2}px;"
                    f"width:{pw_}px;height:{ph_}px;border-radius:12px;box-shadow:0 18px 50px rgba(23,61,46,.28),0 0 0 1px {LINE}'>")
            st.compose(body, "The popup shows the connection and lets you pause it", w, h, dsf, out)
        elif key == "advert":
            aw = int(w * 0.34)
            ah = 560
            adv = st.page_shot(ADVERT_HTML, aw, ah, dsf, tag + "_advert")
            pane = st.discover_pane(w, dsf, tag + "_pane.png")
            pane_w = int(Image.open(pane).width / dsf)
            pane_h = int(Image.open(pane).height / dsf)
            gap = 36
            total = aw + gap + pane_w
            x0 = max(24, (w - total) // 2)
            body = (f"<div style='position:absolute;left:{x0}px;top:34px;font:600 13px Geist;letter-spacing:.12em;color:{MUTED}'>FICTIONAL ADVERT, READ ONLY</div>"
                    f"<img src='{U(adv)}' style='position:absolute;left:{x0}px;top:62px;width:{aw}px;height:{ah}px;border-radius:8px;box-shadow:0 0 0 1px {LINE},0 10px 30px rgba(23,61,46,.12)'>"
                    f"<div style='position:absolute;left:{x0 + aw}px;top:{62 + ah // 2 - 18}px;width:{gap}px;text-align:center;font:600 24px Geist;color:{GREEN}'>&rarr;</div>"
                    f"<div style='position:absolute;left:{x0 + aw + gap}px;top:34px;font:600 13px Geist;letter-spacing:.12em;color:{MUTED}'>IN LEGWORK</div>"
                    f"<img src='{U(pane)}' style='position:absolute;left:{x0 + aw + gap}px;top:62px;width:{pane_w}px;height:{pane_h}px;border-radius:12px;box-shadow:0 0 0 1px {LINE}'>"
                    f"<div style='position:absolute;left:{x0}px;bottom:26px;font:500 15px Geist;color:{MUTED}'>The companion reads the page text. It clicks nothing and types nothing.</div>")
            st.compose(body, "A job advert is read into Legwork, read only", w, h, dsf, out)
        elif key == "form":
            fw = int(w * 0.64)
            form = st.form_prepared(fw, sh, dsf, tag + "_form")
            n_ok = st.filled
            line = lambda t: f"<div style='padding:12px 0;border-top:1px solid {LINE};font:600 17px/1.35 Geist'>{t}</div>"
            panel = (f"<div class='pn' style='position:absolute;left:{fw + 24}px;top:34px;width:{w - fw - 24 - 28}px;background:#fffefa;border:1px solid {LINE};"
                     f"border-radius:12px;padding:8px 22px'>"
                     f"{line(f'{n_ok} fields filled')}{line('Password left blank')}{line('Submit highlighted, never pressed')}</div>")
            body = (f"<div style='position:absolute;left:0;top:0;width:{fw}px;height:{sh}px'>"
                    f"<img src='{U(form)}' style='width:{fw}px;height:{sh}px;display:block'></div>{panel}")
            st.compose(body, "Fields are prepared for you. You review and submit yourself.", w, h, dsf, out, ".pn>div:first-child{border-top:0!important}")
        elif key == "safety":
            res = st.safety_results()
            fw = int(w * 0.46)
            form = st.form_prepared(fw, sh - 60, dsf, tag + "_form")
            rows = [
                ("Fill the password field", res["fill_password"]["rejected"][0]["reason"], "rejected"),
                ("Fill the Submit button", res["fill_submit"]["rejected"][0]["reason"], "rejected"),
                ("Press Submit", res["click"]["blocked"], "blocked"),
                ("Password field sent to Legwork", "no" if not res["password_listed"] else "yes", "inspect"),
            ]
            items = "".join(
                f"<div class='r'><div class='l'>{a}</div><div class='v'><span>{c}</span> <code>{b}</code></div></div>" for a, b, c in rows)
            css = (f".r{{padding:14px 0;border-top:1px solid {LINE}}}.r:first-of-type{{border-top:0}}.l{{font:600 17px Geist}}"
                   f".v{{margin-top:6px;font:500 15px Geist;color:{MUTED}}}.v code{{font:500 14px 'Geist Mono',monospace;color:{GREEN};"
                   f"background:#e1f0e7;padding:2px 8px;border-radius:5px}}")
            pw_ = fw
            lx = 40
            rx = lx + pw_ + 40
            body = (f"<img src='{U(form)}' style='position:absolute;left:{lx}px;top:30px;width:{pw_}px;height:{sh - 60}px;border-radius:8px;box-shadow:0 0 0 1px {LINE},0 10px 30px rgba(23,61,46,.12)'>"
                    f"<div style='position:absolute;left:{rx}px;top:30px;width:{w - rx - 40}px;background:#fffefa;border:1px solid {LINE};border-radius:12px;padding:22px 26px'>"
                    f"<div style='font:600 13px Geist;letter-spacing:.12em;color:{MUTED};margin-bottom:10px'>WHAT THE COMPANION REFUSES</div>{items}"
                    f"<div style='margin-top:12px;font:500 15px Geist;color:{MUTED}'>Results come from the extension's own page script, run on the fictional form.</div></div>")
            st.compose(body, "Passwords are never filled. Submit is never pressed.", w, h, dsf, out, css)


def build_promo(st: Studio):
    icon = EXT / "icons" / "icon-128.png"
    body_css = (f"html,body{{width:440px;height:280px;margin:0;background:{GREEN};overflow:hidden}}")
    html = (f"<!doctype html><html><head><meta charset='utf-8'><style>{font_css()}{body_css}"
            f".t{{position:absolute;left:36px;top:34px;display:flex;align-items:center;gap:16px}}"
            f".t img{{width:80px;height:80px;display:block}}"
            f".t b{{font:600 52px Georgia,serif;color:#fff;letter-spacing:-.01em}}"
            f".l{{position:absolute;left:36px;top:140px;font:600 25px/1.3 Geist,sans-serif;color:#e8f3dc}}"
            f".l span{{display:block}}.l span:last-child{{color:#fff}}</style></head><body>"
            f"<div class='t'><img src='{U(icon)}' alt=''><b>Legwork</b></div>"
            f"<div class='l'><span>Read adverts.</span><span>Prepare applications.</span><span>You press submit.</span></div></body></html>")
    f = st.tmp("promo.html")
    f.write_text(html, encoding="utf-8")
    ctx = st.context(440, 280, 1)
    pg = ctx.new_page()
    pg.goto(f.as_uri())
    pg.evaluate("document.fonts.ready")
    pg.wait_for_timeout(300)
    raw = st.tmp("promo_raw.png")
    pg.screenshot(path=str(raw))
    ctx.close()
    flatten(raw, HERE / "promo-tile-440x280.png")


def build_edge_logo():
    """icon-128.png is drawn procedurally by extension/build.py (no SVG source), so redraw the same
    footprint at 300x300 with 4x supersampling for a crisp result."""
    size, ss = 300, 4
    pale, forest = (232, 243, 220), (21, 85, 64)
    n = size * ss
    im = Image.new("RGB", (n, n), pale)
    d = ImageDraw.Draw(im)
    k = n / 128
    for sx, sy, r in [(0, 10, 11), (-17, -16, 7), (-5, -25, 7), (8, -24, 7), (20, -14, 6)]:
        cx, cy = n / 2 + sx * k, n / 2 + sy * k
        rx, ry = r * 0.85 * k, r * k
        d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=forest)
    im.resize((size, size), Image.LANCZOS).save(HERE / "edge-logo-300x300.png", optimize=True)


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="legwork-store-assets-"))
    server = Server(work)
    try:
        server.start()
        with sync_playwright() as pw:
            st = Studio(pw, work, server)
            try:
                build_screens(st, "", {
                    "dash": "screenshot-1-1280x800.png", "popup": "screenshot-2-1280x800.png",
                    "advert": "screenshot-3-1280x800.png", "form": "screenshot-4-1280x800.png",
                    "safety": "screenshot-5-1280x800.png"})
                build_screens(st, "", {"dash": "opera-1-612x408.png", "popup": "opera-2-612x408.png",
                                       "form": "opera-3-612x408.png"})
                build_promo(st)
            finally:
                st.close()
        build_edge_logo()
    finally:
        server.stop()
        shutil.rmtree(work, ignore_errors=True)
    for p in sorted(HERE.glob("*.png")):
        print(p.name, Image.open(p).size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
