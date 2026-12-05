# -*- coding: utf-8 -*-
"""Writable app-data path, PyInstaller resource resolver, and Windows shell helpers.

Qt-free so core modules and automated tests can import it cleanly on any OS.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

APP_NAME = "Velvet Storage"
AUTOSTART_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_REG_VALUE = "VelvetStorage"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Writable directory for settings.json, velvet_index.db, credentials.json, and tokens.

    When packaged with PyInstaller on Windows, stores data alongside the executable so
    portable installs work cleanly (matching Morgana Companion's pattern), falling back to
    `%LOCALAPPDATA%/VelvetStorage` if the executable directory is not writable (e.g. Program Files).
    """
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        if _is_writable_dir(exe_dir):
            return exe_dir
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        target = Path(local_app) / "VelvetStorage"
        target.mkdir(parents=True, exist_ok=True)
        return target
    return Path(__file__).resolve().parent


def bundle_dir() -> Path:
    """Read-only directory containing bundled assets (fonts, icons)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_path(relative: str | Path) -> Path:
    return bundle_dir() / relative


def _is_writable_dir(path: Path) -> bool:
    try:
        probe = path / ".velvet_write_probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def open_with_default_app(path: str | Path) -> tuple[bool, str]:
    """Open a local file or folder with the OS default handler (Windows-first)."""
    target = Path(path)
    if not target.exists():
        return False, f"File not found: {target}"
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return True, ""
    except OSError as exc:
        return False, str(exc)


def reveal_in_explorer(path: str | Path) -> tuple[bool, str]:
    """Highlight `path` in Windows File Explorer (or open parent folder on other OS)."""
    target = Path(path)
    if not target.exists():
        return False, f"Path not found: {target}"
    try:
        if sys.platform.startswith("win"):
            if target.is_dir():
                subprocess.Popen(["explorer", str(target)])
            else:
                subprocess.Popen(["explorer", f"/select,{target}"])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(target)])
        else:
            parent = target if target.is_dir() else target.parent
            subprocess.Popen(["xdg-open", str(parent)])
        return True, ""
    except OSError as exc:
        return False, str(exc)


def is_windows_autostart_enabled() -> bool:
    """Check if Velvet Storage is registered in Windows CurrentVersion\\Run."""
    if not sys.platform.startswith("win"):
        return False
    try:
        import winreg  # type: ignore[import-not-found]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, AUTOSTART_REG_VALUE)
            return bool(str(val).strip())
    except OSError:
        return False


def set_windows_autostart(enabled: bool) -> tuple[bool, str]:
    """Enable or disable start-with-Windows via HKCU Run registry key."""
    if not sys.platform.startswith("win"):
        return False, "Auto-start registry entry is only supported on Windows."
    try:
        import winreg  # type: ignore[import-not-found]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if is_frozen():
                    cmd = f'"{Path(sys.executable).resolve()}"'
                else:
                    pythonw = Path(sys.executable).with_name("pythonw.exe")
                    exe = pythonw if pythonw.is_file() else Path(sys.executable)
                    cmd = f'"{exe}" "{Path(__file__).resolve().with_name("main.py")}"'
                winreg.SetValueEx(key, AUTOSTART_REG_VALUE, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_REG_VALUE)
                except FileNotFoundError:
                    pass
        return True, ""
    except OSError as exc:
        return False, str(exc)
