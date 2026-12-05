# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Velvet Storage (Windows onedir windowed executable).

Build with:
    pyinstaller --noconfirm --clean VelvetStorage.spec
"""
import sys
from pathlib import Path

ROOT = Path(SPECPATH)
ICON = str(ROOT / "assets" / "velvet_icon.ico") if sys.platform.startswith("win") else None

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "assets"), "assets"),
    ],
    hiddenimports=[
        "PyQt6.QtMultimedia",
        "pypdf",
        "googleapiclient.discovery",
        "googleapiclient.http",
        "googleapiclient.errors",
        "google_auth_httplib2",
        "google_auth_oauthlib.flow",
        "httplib2",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Velvet Storage",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    icon=ICON,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Velvet Storage",
)
