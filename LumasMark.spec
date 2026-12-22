# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Lumas Mark (Windows x64 standalone desktop bundle)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "build" / "icon.ico"), "build"),
    (str(ROOT / "build" / "icon.png"), "build"),
]
binaries = []
hiddenimports = [
    "PyQt6.QtCore",
    "PyQt6.QtGui",
    "PyQt6.QtWidgets",
    "PyQt6.QtNetwork",
    "edge_tts",
    "miniaudio",
    "sounddevice",
    "speech_recognition",
    "httpx",
    "dotenv",
    "pyautogui",
    "pyperclip",
    "mss",
    "PIL",
    "PIL.Image",
    "numpy",
    "shazamio",
    "shazamio_core",
    "aiohttp",
    "certifi",
]

# Collect native libraries & data files required at runtime on clean Windows machines
for pkg in ("sounddevice", "_sounddevice_data", "speech_recognition", "shazamio", "shazamio_core", "certifi", "edge_tts", "miniaudio"):
    try:
        d, b, h = collect_all(pkg)
        datas.extend(d)
        binaries.extend(b)
        hiddenimports.extend(h)
    except Exception:
        try:
            datas.extend(collect_data_files(pkg))
        except Exception:
            pass
        try:
            binaries.extend(collect_dynamic_libs(pkg))
        except Exception:
            pass

hiddenimports.extend(collect_submodules("lumas"))

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest", "IPython", "jupyter"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LumasMark",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "build" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LumasMark",
)
