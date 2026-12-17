"""Build unpacked browser extension folders and store-ready ZIP/XPI packages."""
from __future__ import annotations

import json
import shutil
import struct
import zlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "src"
MANIFESTS = ROOT / "manifests"
DIST = ROOT / "dist"
ICONS = ROOT / "icons"
ASSETS = (
    "background.js", "content.js", "popup.html", "popup.css", "popup.js",
    "pair.html", "pair.js", "pair-content.js",
)
ICON_SIZES = (16, 48, 128)
BUILD_TARGETS = (
    ("chrome", "manifest.chromium.json", "legwork-chrome.zip"),
    ("edge", "manifest.chromium.json", "legwork-edge.zip"),
    ("firefox", "manifest.firefox.json", "legwork-firefox.xpi"),
    ("opera", "manifest.chromium.json", "legwork-opera.zip"),
)


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def _write_icon(path: Path, size: int) -> None:
    """Write a tiny crisp RGBA footprint-mark PNG without Pillow or any dependency."""
    forest = (21, 85, 64, 255)
    pale = (232, 243, 220, 255)
    pixels = bytearray()
    cx, cy = (size - 1) / 2, (size - 1) / 2
    scale = size / 128
    for y in range(size):
        pixels.append(0)  # PNG filter: None
        for x in range(size):
            nx, ny = (x - cx) / scale, (y - cy) / scale
            # Parchment-like pale tile, then a simple five-toe footprint motif.
            inside = 8 <= x < size - 8 and 8 <= y < size - 8
            color = pale if inside else (0, 0, 0, 0)
            shapes = [
                (0, 10, 11), (-17, -16, 7), (-5, -25, 7), (8, -24, 7), (20, -14, 6),
            ]
            if any(((nx - sx) ** 2 / (r * 0.85) ** 2 + (ny - sy) ** 2 / r ** 2) <= 1 for sx, sy, r in shapes):
                color = forest
            pixels.extend(color)
    raw = b"".join(pixels[y * (1 + 4 * size):(y + 1) * (1 + 4 * size)] for y in range(size))
    png = (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">2I5B", size, size, 8, 6, 0, 0, 0))
           + _chunk(b"IDAT", zlib.compress(raw, 9)) + _chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def _ensure_icons() -> None:
    icon_dir = ICONS
    icon_dir.mkdir(parents=True, exist_ok=True)
    for size in ICON_SIZES:
        icon = icon_dir / f"icon-{size}.png"
        if not icon.exists():
            _write_icon(icon, size)


def _copy_build(browser: str, manifest_name: str, archive_name: str) -> None:
    destination = DIST / browser
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    for asset in ASSETS:
        shutil.copy2(SOURCE / asset, destination / asset)
    shutil.copytree(ICONS, destination / "icons")
    manifest = json.loads((MANIFESTS / manifest_name).read_text(encoding="utf-8"))
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    packaged_manifest = dict(manifest)
    packaged_manifest.pop("key", None)   # stores reject "key"; the unpacked dev build keeps its fixed ID
    archive = DIST / archive_name
    archive.unlink(missing_ok=True)
    with ZipFile(archive, "w", ZIP_DEFLATED) as package:
        for file in sorted(destination.rglob("*")):
            if file.is_file():
                member = file.relative_to(destination).as_posix()
                content = (json.dumps(packaged_manifest, indent=2) + "\n").encode("utf-8") if member == "manifest.json" else file.read_bytes()
                info = ZipInfo(member, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                info.external_attr = 0o100644 << 16   # fixed time + mode: same source, same bytes
                package.writestr(info, content)
    print(f"Built {browser}: {destination} and {archive}")


def build() -> None:
    """Build Chrome, Edge, Firefox, and Opera distributions."""
    missing = [str(SOURCE / asset) for asset in ASSETS if not (SOURCE / asset).is_file()]
    if missing:
        raise FileNotFoundError("Missing extension source asset(s): " + ", ".join(missing))
    _ensure_icons()
    DIST.mkdir(parents=True, exist_ok=True)
    for browser, manifest_name, archive_name in BUILD_TARGETS:
        _copy_build(browser, manifest_name, archive_name)


if __name__ == "__main__":
    build()
