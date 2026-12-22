# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：生成独立 PythonControlCenter.exe（无控制台窗口）。"""
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
ICON = ROOT / "resources" / "icons" / "app.ico"
QSS = ROOT / "resources" / "styles" / "dark_tech.qss"

block_cipher = None

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(QSS), "resources/styles"),
        (str(ICON), "resources/icons"),
        (str(ROOT / "resources" / "icons" / "avatar.jpg"), "resources/icons"),
        (str(ROOT / "resources" / "icons" / "avatar_round.png"), "resources/icons"),
        (str(ROOT / "resources" / "icons" / "combo_down.png"), "resources/icons"),
        (str(ROOT / "resources" / "icons" / "combo_up.png"), "resources/icons"),
    ],
    hiddenimports=[
        "win32com.client",
        "pythoncom",
        "pywintypes",
        "PySide6.QtNetwork",
        "PySide6.QtCore",
        "PySide6.QtGui",
        "PySide6.QtWidgets",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.Qt3DCore",
        "PySide6.QtMultimedia",
        "matplotlib",
        "numpy",
        "pandas",
        "tkinter",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="PythonControlCenter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON),
    onefile=True,
)
