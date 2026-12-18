"""Register the restricted native host for installed browser extensions."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from . import extension_status, paths
from .native_host import HOST_NAME

CHROMIUM_ORIGIN = "chrome-extension://gelaolbbjlbojnikfoakapmnddngfgif/"
FIREFOX_ID = "companion@legwork.app"


def executable() -> str:
    """The launcher browsers start. Browsers ignore a manifest "args" key and pass their own arguments
    (the extension origin, and on Windows --parent-window), so point at a small script that runs *this*
    interpreter with ``-m legwork native-host`` and the same LEGWORK_HOME, not whatever `legwork` is on PATH."""
    return str(launcher_path())


def launcher_path() -> Path:
    return paths.data_dir() / "native" / ("legwork-native-host.bat" if _is_windows() else "legwork-native-host.sh")


def write_launcher() -> Path:
    path = launcher_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    python = str(Path(sys.executable).resolve())
    home = str(paths.home())
    if _is_windows():
        if Path(python).name.lower() == "pythonw.exe":
            python = str(Path(python).with_name("python.exe"))
        bad = set('"%^&|<>\r\n')
        if any(ch in bad for ch in python + home):
            raise ValueError("unsupported character in the Python or Legwork home path")
        text = f'@echo off\r\nset "LEGWORK_HOME={home}"\r\n"{python}" -m legwork native-host\r\n'
        path.write_text(text, encoding="utf-8", newline="")
    else:
        import shlex
        text = f"#!/bin/sh\nLEGWORK_HOME={shlex.quote(home)} exec {shlex.quote(python)} -m legwork native-host\n"
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)
    return path


def bridge_url() -> str | None:
    try:
        value = json.loads(bridge_config_path().read_text(encoding="utf-8")).get("base")
    except (OSError, ValueError, AttributeError):
        return None
    from urllib.parse import urlsplit
    parsed = urlsplit(str(value or ""))
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port:
        return None
    return f"http://127.0.0.1:{parsed.port}"


def manifest_path() -> Path:
    return paths.data_dir() / "native" / f"{HOST_NAME}.json"


def bridge_config_path() -> Path:
    return paths.data_dir() / "native" / "bridge.json"


def set_bridge_url(url: str) -> None:
    """Record the active dashboard origin for the one-purpose native host."""
    from urllib.parse import urlsplit
    parsed = urlsplit(str(url))
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port:
        raise ValueError("native host bridge must be an explicit loopback HTTP origin")
    path = bridge_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"base": f"http://127.0.0.1:{parsed.port}"}), encoding="utf-8")


def manifest() -> dict:
    ids = extension_status.extension_ids()
    return {"name": HOST_NAME, "description": "Legwork local browser bridge", "path": executable(),
            "type": "stdio",
            "allowed_origins": ids["chromium_origins"], "allowed_extensions": ids["firefox_ids"]}


def _is_windows() -> bool:
    return os.name == "nt"


def _browser_manifest_dirs() -> list[Path]:
    """Native messaging manifest locations for common Chromium and Firefox installs."""
    home = Path.home()
    if sys.platform == "darwin":
        google = home / "Library" / "Application Support" / "Google" / "Chrome" / "NativeMessagingHosts"
        return [google,
                home / "Library" / "Application Support" / "Chromium" / "NativeMessagingHosts",
                home / "Library" / "Application Support" / "Microsoft Edge" / "NativeMessagingHosts",
                home / "Library" / "Application Support" / "BraveSoftware" / "Brave-Browser" / "NativeMessagingHosts",
                home / "Library" / "Application Support" / "Vivaldi" / "NativeMessagingHosts",
                home / "Library" / "Application Support" / "Mozilla" / "NativeMessagingHosts"]
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config"))
    return [base / "google-chrome/NativeMessagingHosts", base / "chromium/NativeMessagingHosts",
            base / "microsoft-edge/NativeMessagingHosts", base / "BraveSoftware/Brave-Browser/NativeMessagingHosts",
            base / "vivaldi/NativeMessagingHosts", base / "opera/NativeMessagingHosts",
            home / ".mozilla/native-messaging-hosts"]


def _registry_paths() -> list[str]:
    return [rf"Software\{hive}\NativeMessagingHosts\{HOST_NAME}" for hive in (
        "Google\\Chrome", "Microsoft\\Edge", "BraveSoftware\\Brave-Browser", "Vivaldi",
        "Opera Software\\Opera Stable", "Mozilla\\NativeMessagingHosts")]


def register() -> dict:
    path = manifest_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        write_launcher()
    except (OSError, ValueError) as exc:
        return {"ok": False, "registered": False, "error": str(exc)}
    path.write_text(json.dumps(manifest(), indent=2), encoding="utf-8")
    if _is_windows():
        try:
            import winreg
            for key_path in _registry_paths():
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                    winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(path.resolve()))
        except (OSError, ImportError) as exc:
            return {"ok": False, "registered": False, "error": str(exc)}
    else:
        for directory in _browser_manifest_dirs():
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"{HOST_NAME}.json").write_text(json.dumps(manifest(), indent=2), encoding="utf-8")
    return {"ok": True, "registered": True, "manifest": str(path)}


def unregister() -> dict:
    path = manifest_path()
    if _is_windows():
        try:
            import winreg
            for key_path in _registry_paths():
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
                except FileNotFoundError:
                    pass
        except (OSError, ImportError) as exc:
            return {"ok": False, "registered": True, "error": str(exc)}
    else:
        for directory in _browser_manifest_dirs():
            (directory / f"{HOST_NAME}.json").unlink(missing_ok=True)
    path.unlink(missing_ok=True)
    return {"ok": True, "registered": False}


def status() -> dict:
    if _is_windows():
        try:
            import winreg
            registered = False
            for key_path in _registry_paths():
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path):
                        registered = True
                        break
                except (OSError, ImportError):
                    continue
        except (OSError, ImportError):
            registered = False
    else:
        registered = manifest_path().exists() and Path(executable()).is_file()
    return {"registered": registered, "manifest": str(manifest_path())}
