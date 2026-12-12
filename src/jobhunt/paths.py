"""Where JobHunt keeps its files.

Everything personal lives in one home folder, ``~/.jobhunt`` by default (override with the
``JOBHUNT_HOME`` environment variable)::

    ~/.jobhunt/
      profile/preferences.json   your search settings  (jobhunt init writes it)
      profile/cv_content.json    the facts your CV is built from
      data/jobs.db               jobs, applications, outcomes, runs
      data/seed_*.json           harvested job lists
      cv/                        tailored CVs (DOCX + PDF)
      reports/                   daily reports

Paths are resolved on every call so a test or ``jobhunt demo`` can switch homes at runtime.
"""
from __future__ import annotations

import os
from pathlib import Path

RESOURCES = Path(__file__).resolve().parent / "resources"


def home() -> Path:
    h = os.environ.get("JOBHUNT_HOME")
    return Path(h).expanduser() if h else Path.home() / ".jobhunt"


def _d(*parts: str) -> Path:
    p = home().joinpath(*parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def profile_dir() -> Path:
    return _d("profile")


def data_dir() -> Path:
    return _d("data")


def cv_dir() -> Path:
    return _d("cv")


def tmp_dir() -> Path:
    """Scratch space for AI calls, CV renders and portal installs, inside the JobHunt home.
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
