"""Assemble the README demo GIF (docs/demo.gif) and its poster (docs/demo_poster.png).

Capturing frames (fictional data only - never your own JobHunt home):

    # 1. Build the demo home inside a throwaway folder
    JOBHUNT_HOME=./.demo-home jobhunt demo --no-serve --home ./.demo-home

    # 2. Serve it read-only, so nothing is handed to an AI
    JOBHUNT_HOME=./.demo-home jobhunt serve --no-browser --no-dispatch --port 8790

    # 3. (optional) a cover letter that needs no AI:
    JOBHUNT_HOME=./.demo-home jobhunt cover <job_id> --provider template

    # 4. Open http://127.0.0.1:8790 at a ~1280x800 viewport and screenshot, in order:
    #    / (Today, dismiss the one-time banners), /#discover with a role selected,
    #    /cv-studio with a layout picked, /cover/<job_id>, /prep, /#pipeline,
    #    /automations, and Today with the Ask AI panel open (empty state).
    #    Don't press Apply / Prepare application / sweeps or send chat messages.

    # 5. Assemble (durations in seconds, default 2.0):
    python tools/make_demo_gif.py today.png:2.4 discover.png:2.4 cv.png ... --out docs/demo.gif

Then delete the demo home and check every frame by eye: no real names, emails or paths.
Needs only the standard library and Pillow.
"""
from __future__ import annotations

import argparse
import os
import sys

from PIL import Image


def parse_frame(arg: str, default: float) -> tuple[str, float]:
    path, sep, dur = arg.rpartition(":")
    if sep and dur and not os.path.exists(arg):
        try:
            return path, float(dur)
        except ValueError:
            pass
    return arg, default


def load(path: str, width: int, crop_right: int) -> Image.Image:
    im = Image.open(path).convert("RGB")
    if crop_right:
        im = im.crop((0, 0, im.width - crop_right, im.height))
    if im.width != width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    return im


def build(frames: list[tuple[str, float]], out: str, poster: str | None, width: int, crop_right: int,
          colors: int, poster_width: int) -> int:
    images = [load(p, width, crop_right) for p, _ in frames]
    h = min(im.height for im in images)
    images = [im.crop((0, 0, width, h)) for im in images]
    pal = [im.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for im in images]
    pal[0].save(out, save_all=True, append_images=pal[1:], duration=[int(d * 1000) for _, d in frames],
                loop=0, optimize=True, disposal=1)
    if poster:
        p = images[0]
        p = p.resize((poster_width, round(p.height * poster_width / p.width)), Image.LANCZOS)
        p.quantize(colors=64, method=Image.Quantize.MEDIANCUT).save(poster, optimize=True)   # keep it small
    return os.path.getsize(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("frames", nargs="+", help="PNG paths, optionally path:seconds")
    ap.add_argument("--out", default="docs/demo.gif")
    ap.add_argument("--poster", default="docs/demo_poster.png", help="'' to skip")
    ap.add_argument("--width", type=int, default=1000, help="output width in px")
    ap.add_argument("--poster-width", type=int, default=640)
    ap.add_argument("--crop-right", type=int, default=0, help="px to trim from the right (e.g. a scrollbar)")
    ap.add_argument("--colors", type=int, default=128)
    ap.add_argument("--duration", type=float, default=2.0, help="default seconds per frame")
    a = ap.parse_args(argv)
    frames = [parse_frame(f, a.duration) for f in a.frames]
    missing = [p for p, _ in frames if not os.path.exists(p)]
    if missing:
        print("missing frames: " + ", ".join(missing), file=sys.stderr)
        return 1
    size = build(frames, a.out, a.poster or None, a.width, a.crop_right, a.colors, a.poster_width)
    print(f"{a.out}: {len(frames)} frames, {size / 1024 / 1024:.2f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
