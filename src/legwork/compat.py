"""One-release compatibility with previous environment and home names.

Legacy settings are only read as fallbacks. No legacy variable or folder is overwritten;
users can run ``legwork migrate-home`` when they choose to move the default data folder.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil

_LEGACY_ENV_USED: set[str] = set()
_LEGACY_ENV_VALUES: dict[str, str] = {}
_SYNTHESIZED_ENV: set[str] = set()
_LEGACY_HOME: Path | None = None
LEGACY_PREFIX = "JOBHUNT_"
LEGACY_MCP_SERVER = "jobhunt"
LEGACY_DEFAULT_HOME = ".jobhunt"
LEGACY_HOME_ENV = LEGACY_PREFIX + "HOME"
LEGACY_IMAP_PASSWORD_ENV = LEGACY_PREFIX + "IMAP_PASSWORD"
LEGACY_MUTATION_HEADER = "X-JobHunt"
LEGACY_TOKEN_HEADER = "X-JobHunt-Token"
LEGACY_TASK_NAME = "JobHunt Engine Daily"  # previous Windows task identifier; remove during migration
LEGACY_RUN_PREFIX = "JobHunt"  # previous product name in historical run.log lines
LEGACY_REPO_URL = "https://github.com/Ezzfreeze/jobhunt-engine"  # repository before the rename (install.json)
REPO_URL = "https://github.com/Ezzfreeze/legwork-app"


def canonical_repo(url):
    """Map an install recorded against the pre-rename repository URL to the current one."""
    if isinstance(url, str) and url.rstrip("/").lower() == LEGACY_REPO_URL.lower():
        return REPO_URL
    return url


def apply_env_fallbacks(environ=None) -> set[str]:
    """Copy unset LEGWORK_* names from the previous prefix, without changing legacy values."""
    env = os.environ if environ is None else environ
    used = set()
    for old_name, value in tuple(env.items()):
        if not old_name.upper().startswith(LEGACY_PREFIX):
            continue
        new_name = "LEGWORK_" + old_name[len(LEGACY_PREFIX):]
        existing = next((key for key in env if key.upper() == new_name.upper()), None)
        if existing is not None:
            if existing == new_name:
                continue
            del env[existing]
        env[new_name] = value
        used.add(old_name)
    if env is os.environ:
        _LEGACY_ENV_USED.update(used)
        _LEGACY_ENV_VALUES.update({name: env[name] for name in used})
        _SYNTHESIZED_ENV.update("LEGWORK_" + name[len(LEGACY_PREFIX):] for name in used)
    return used


def home() -> Path:
    """Resolve the configured home, keeping an existing default legacy home in place."""
    global _LEGACY_HOME
    apply_env_fallbacks()
    configured = os.environ.get("LEGWORK_HOME")
    if configured:
        configured_path = Path(configured).expanduser()
        legacy_value = _LEGACY_ENV_VALUES.get(LEGACY_HOME_ENV)
        is_fallback = (
            LEGACY_HOME_ENV in _LEGACY_ENV_USED
            and "LEGWORK_HOME" in _SYNTHESIZED_ENV
            and configured == os.environ.get(LEGACY_HOME_ENV) == legacy_value
        )
        if is_fallback:
            legacy_home = Path(legacy_value).expanduser() if legacy_value else Path.home() / LEGACY_DEFAULT_HOME
            if not legacy_home.exists() and legacy_home.with_name(legacy_home.name + ".migrated").exists():
                _LEGACY_HOME = None
                return Path.home() / ".legwork"
            if not configured_path.exists() and legacy_home.exists():
                _LEGACY_HOME = legacy_home
                return legacy_home
        _LEGACY_HOME = None
        return configured_path
    new_home = Path.home() / ".legwork"
    old_home = Path.home() / LEGACY_DEFAULT_HOME
    if not new_home.exists() and old_home.exists():
        _LEGACY_HOME = old_home
        return old_home
    _LEGACY_HOME = None
    return new_home


def compatibility_message() -> str | None:
    """Return one concise diagnostic for ``legwork doctor`` when a legacy fallback is active."""
    apply_env_fallbacks()
    notices = []
    if _LEGACY_ENV_USED:
        notices.append("previous environment-variable names are active")
    home()
    if _LEGACY_HOME is not None:
        notices.append(f"existing data remains at {_LEGACY_HOME}; run `legwork migrate-home` to copy and verify it")
    return "Compatibility: " + "; ".join(notices) if notices else None


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def migrate_home(*, dry_run: bool = False) -> tuple[bool, str]:
    """Copy the old home, verify every file, then rename the source to its .migrated sibling."""
    apply_env_fallbacks()
    old_env = _LEGACY_ENV_VALUES.get(LEGACY_HOME_ENV) or os.environ.get(LEGACY_HOME_ENV)
    source = Path(old_env).expanduser() if old_env else Path.home() / LEGACY_DEFAULT_HOME
    if not source.exists() and _LEGACY_HOME is not None:
        source = _LEGACY_HOME
    if not source.exists() and source.with_name(source.name + ".migrated").exists():
        return False, f"Legacy home has already been migrated: {source.with_name(source.name + '.migrated')}"
    new_env = os.environ.get("LEGWORK_HOME")
    if new_env and new_env != old_env:
        destination = Path(new_env).expanduser()
    else:
        destination = Path.home() / ".legwork"
    backup = source.with_name(source.name + ".migrated")

    if not source.is_dir():
        return False, f"Legacy home not found: {source}"
    try:
        if source.resolve() == destination.resolve():
            return False, "Source and destination homes are the same; choose a distinct LEGWORK_HOME."
    except OSError as exc:
        return False, f"Could not resolve migration paths; nothing changed: {exc}"
    if destination.exists():
        return False, f"Destination already exists; nothing changed: {destination}"
    if backup.exists():
        return False, f"Migration backup already exists; nothing changed: {backup}"

    files = sorted(path for path in source.rglob("*") if path.is_file())
    if dry_run:
        return True, (f"Dry run: would copy {len(files)} file(s) from {source} to {destination}, "
                      f"verify them, then rename source to {backup}.")

    try:
        shutil.copytree(source, destination)
        copied = sorted(path for path in destination.rglob("*") if path.is_file())
        if [p.relative_to(source) for p in files] != [p.relative_to(destination) for p in copied]:
            raise OSError("file list differs after copy")
        if any(_digest(src) != _digest(dst) for src, dst in zip(files, copied)):
            raise OSError("content verification failed")
    except Exception as exc:
        if destination.exists():
            try:
                shutil.rmtree(destination)
            except OSError as cleanup_error:
                return False, (f"Copy or verification failed: {exc}. Cleanup also failed: {cleanup_error}. "
                               f"The old home is unchanged; inspect {destination} before retrying.")
        return False, f"Copy or verification failed; the old home is unchanged: {exc}"

    try:
        source.rename(backup)
    except OSError as exc:
        return False, (f"Copy verified at {destination}, but the old home could not be renamed: {exc}. "
                       "Both folders remain; do not delete either until checked.")
    return True, f"Copied and verified {len(files)} file(s) at {destination}; old home renamed to {backup}."


# Capture legacy process settings at package startup. Calling this again is safe and supports tests
# or embedded callers that populate their environment after importing the package.
apply_env_fallbacks()
