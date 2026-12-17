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
    """Use the package entry point; Windows shims are native-host launchable command files."""
    return str(Path(shutil.which("legwork") or sys.executable).resolve())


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
            "type": "stdio", "args": ["-m", "legwork", "native-host"],
            "allowed_origins": ids["chromium_origins"], "allowed_extensions": ids["firefox_ids"]}


def _is_windows() -> bool:
    return os.name == "nt"


def _registry_paths() -> list[str]:
    return [rf"Software\{hive}\NativeMessagingHosts\{HOST_NAME}" for hive in (
        "Google\\Chrome", "Microsoft\\Edge", "BraveSoftware\\Brave-Browser", "Vivaldi",
        "Opera Software\\Opera Stable", "Mozilla\\NativeMessagingHosts")]


def register() -> dict:
    path = manifest_path()
    path.parent.mkdir(parents=True, exist_ok=True)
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
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
        if os.environ.get("PYTEST_CURRENT_TEST"):
            config_home = paths.home() / "native-config"
        base = config_home
        targets = [base / "google-chrome/NativeMessagingHosts", base / "chromium/NativeMessagingHosts",
                   base / "microsoft-edge/NativeMessagingHosts", base / "BraveSoftware/Brave-Browser/NativeMessagingHosts",
                   base / "vivaldi/NativeMessagingHosts", base / "opera/NativeMessagingHosts",
                   Path.home() / ".mozilla/native-messaging-hosts"]
        for directory in targets:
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
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
        if os.environ.get("PYTEST_CURRENT_TEST"):
            config_home = paths.home() / "native-config"
        base = config_home
        directories = [base / "google-chrome/NativeMessagingHosts", base / "chromium/NativeMessagingHosts",
                       base / "microsoft-edge/NativeMessagingHosts", base / "BraveSoftware/Brave-Browser/NativeMessagingHosts",
                       base / "vivaldi/NativeMessagingHosts", base / "opera/NativeMessagingHosts",
                       Path.home() / ".mozilla/native-messaging-hosts"]
        for directory in directories:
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
