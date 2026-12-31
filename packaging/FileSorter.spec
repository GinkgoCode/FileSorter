# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path
from runpy import run_path
from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct,
    VarFileInfo, VarStruct,
)

resources = Path(SPECPATH).resolve()
src = resources.parent / "src"
app_icon = str(resources / "FileSorter.ico")
# run_path loads the CLI before Analysis sets up pathex.
sys.path.insert(0, str(src))
try:
    meta = run_path(str(src / "filesorter.py"))
finally:
    sys.path.pop(0)
version = meta["VERSION"]
numbers = tuple(map(int, version.split("-")[0].split("."))) + (0,)
resource = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers, mask=0x3f,
                      flags=2 if "-" in version else 0, OS=0x40004,
                      fileType=1, subtype=0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("080404B0", [
            StringStruct("CompanyName", meta["AUTHOR"]),
            StringStruct("FileDescription", "FileSorter 文件整理助手"),
            StringStruct("FileVersion", version),
            StringStruct("OriginalFilename", "FileSorter.exe"),
            StringStruct("ProductName", "FileSorter"),
            StringStruct("ProductVersion", version),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0804, 1200])]),
    ],
)


a = Analysis(
    [str(src / 'FileSorter.pyw')],
    pathex=[str(src)],
    binaries=[],
    datas=[(app_icon, '.')],
    hiddenimports=[],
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
    a.binaries,
    a.datas,
    [],
    name='FileSorter',
    version=resource,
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
    icon=[app_icon],
)
