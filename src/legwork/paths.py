"""Where Legwork keeps its files.

Everything personal lives in one home folder, ``~/.legwork`` by default (override with the
``LEGWORK_HOME`` environment variable). An existing previous default home remains in place for one
release and is reused until the user migrates it.

    ~/.legwork/
      profile/preferences.json   your search settings  (legwork init writes it)
      profile/cv_content.json    the facts your CV is built from
      data/jobs.db               jobs, applications, outcomes, runs
      data/seed_*.json           harvested job lists
      cv/                        tailored CVs (DOCX + PDF)
      reports/                   daily reports

Paths are resolved on every call so a test or ``legwork demo`` can switch homes at runtime.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time

RESOURCES = Path(__file__).resolve().parent / "resources"

_FILE_CACHE_LOCK = threading.Lock()
_JSON_CACHE: dict[str, tuple[tuple[int, int, int], object]] = {}
_TEXT_CACHE: dict[str, tuple[tuple[int, int, int], str]] = {}
_BYTES_CACHE: dict[str, tuple[tuple[int, int, int], bytes]] = {}
_RACY_NS = 50_000_000  # 50 ms guard against same-tick NTFS writes of identical size


def _clone_json(obj):
    t = type(obj)
    if t is dict:
        return {k: _clone_json(v) for k, v in obj.items()}
    if t is list:
        return [_clone_json(v) for v in obj]
    return obj


def _stat_sig(p: Path) -> tuple[tuple[int, int, int], bool]:
    st = os.stat(p)
    sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    racy = 0 <= (time.time_ns() - st.st_mtime_ns) < _RACY_NS
    return sig, racy


def invalidate_file_cache(path=None) -> None:
    """Clear cached file reads (for one path or all paths)."""
    with _FILE_CACHE_LOCK:
        if path is None:
            _JSON_CACHE.clear()
            _TEXT_CACHE.clear()
            _BYTES_CACHE.clear()
            return
        key = os.path.abspath(str(path))
        _JSON_CACHE.pop(key, None)
        _TEXT_CACHE.pop(key, None)
        _BYTES_CACHE.pop(key, None)


def read_json_cached(path):
    """Read and parse JSON with mtime+size+ino caching (returns a fresh copy)."""
    p = Path(path)
    key = os.path.abspath(str(p))
    sig, racy = _stat_sig(p)
    if not racy:
        with _FILE_CACHE_LOCK:
            hit = _JSON_CACHE.get(key)
            if hit is not None and hit[0] == sig:
                return _clone_json(hit[1])
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not racy:
        with _FILE_CACHE_LOCK:
            _JSON_CACHE[key] = (sig, data)
    return _clone_json(data)


def read_text_cached(path) -> str:
    """Read UTF-8 text with mtime+size+ino caching."""
    p = Path(path)
    key = os.path.abspath(str(p))
    sig, racy = _stat_sig(p)
    if not racy:
        with _FILE_CACHE_LOCK:
            hit = _TEXT_CACHE.get(key)
            if hit is not None and hit[0] == sig:
                return hit[1]
    text = p.read_text(encoding="utf-8")
    if not racy:
        with _FILE_CACHE_LOCK:
            _TEXT_CACHE[key] = (sig, text)
    return text


def read_bytes_cached(path) -> bytes:
    """Read raw bytes with mtime+size+ino caching."""
    p = Path(path)
    key = os.path.abspath(str(p))
    sig, racy = _stat_sig(p)
    if not racy:
        with _FILE_CACHE_LOCK:
            hit = _BYTES_CACHE.get(key)
            if hit is not None and hit[0] == sig:
                return hit[1]
    data = p.read_bytes()
    if not racy:
        with _FILE_CACHE_LOCK:
            _BYTES_CACHE[key] = (sig, data)
    return data


def read_resource_text(name: str) -> str:
    return read_text_cached(resource(name))


def read_resource_bytes(name: str) -> bytes:
    return read_bytes_cached(resource(name))


def home() -> Path:
    from . import compat
    return compat.home()


def _d(*parts: str) -> Path:
    p = home().joinpath(*parts)
    if not os.path.isdir(p):
        p.mkdir(parents=True, exist_ok=True)
    return p


def profile_dir() -> Path:
    return _d("profile")


def data_dir() -> Path:
    return _d("data")


def cv_dir() -> Path:
    return _d("cv")


def tmp_dir() -> Path:
    """Scratch space for AI calls, CV renders and portal installs, inside the Legwork home.
    The system temp folder can be unwritable (locked-down PCs, sandboxes) - when it was, every AI
    call failed instantly and adverts were scored by the no-AI fallback instead."""
    return _d("data", "tmp")


def reports_dir() -> Path:
    return _d("reports")


def db_path() -> Path:
    return data_dir() / "jobs.db"


def run_log() -> Path:
    return data_dir() / "run.log"


def prefs_path() -> Path:
    return profile_dir() / "preferences.json"


def cv_content_path() -> Path:
    return profile_dir() / "cv_content.json"


def resource(name: str) -> Path:
    return RESOURCES / name


def prefs_file() -> Path:
    """The user's preferences if they exist, else the shipped fictional example."""
    p = prefs_path()
    return p if p.exists() else resource("preferences.example.json")


def cv_content_file() -> Path:
    p = cv_content_path()
    return p if p.exists() else resource("cv_content.example.json")


# ------------------------------------------------------------------ chat, error log, bug reports
def chat_dir() -> Path:
    return _d("data", "chat")


def chat_db() -> Path:
    return data_dir() / "chat.db"


def logs_dir() -> Path:
    return _d("data", "logs")


def errors_log() -> Path:
    return logs_dir() / "errors.jsonl"


def bug_reports_dir() -> Path:
    return _d("data", "bug_reports")


def backups_dir() -> Path:
    return _d("profile", "backups")
