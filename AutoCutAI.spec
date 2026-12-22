# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata

ROOT = Path(SPECPATH).resolve()
datas = [
    (str(ROOT / "prompts"), "prompts"),
    (str(ROOT / "assets"), "assets"),
]
binaries = []
hiddenimports = [
    "keyring.backends.Windows",
]

for package in (
    "faster_whisper",
    "ctranslate2",
    "av",
    "imageio_ffmpeg",
    "onnxruntime",
):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

for name in (
    "faster-whisper",
    "ctranslate2",
    "av",
    "imageio-ffmpeg",
    "onnxruntime",
    "keyring",
    "PySide6",
):
    try:
        datas += copy_metadata(name)
    except Exception:
        pass

a = Analysis(
    [str(ROOT / "app" / "main.py")],
    pathex=[str(ROOT / "app")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="AutoCutAI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "icon.ico"),
    version=str(ROOT / "packaging" / "windows_version.txt"),
)
