# Build from the repository root with a universal2 Python 3.14 environment:
# python -m PyInstaller --clean packaging/FileSorter-macOS.spec
# Append -- --full at build time for the desktop edition with organize/undo.
import ast
import re
import subprocess
import sys
from pathlib import Path

if sys.platform != "darwin" or sys.version_info[:2] != (3, 14):
    raise SystemExit("FileSorter.app requires macOS and Python 3.14.")

import _tkinter


def require_universal(path):
    subprocess.run(["/usr/bin/lipo", str(path), "-verify_arch", "arm64", "x86_64"], check=True)


require_universal(Path(sys.executable).resolve())
require_universal(_tkinter.__file__)
resources = Path(SPECPATH).resolve()
if sys.argv[1:] not in ([], ["--full"]):
    raise SystemExit("Expected no spec arguments (preview) or -- --full.")
full = sys.argv[1:] == ["--full"]
edition = "整理与撤销" if full else "只读预览"
usage = ("预览你选择的{}文件夹，确认后整理或恢复其中的文件。" if full
         else "仅预览你选择的{}文件夹中的文件分类。")
src = resources.parent / "src"
icon = resources / "FileSorter.icns"
if not icon.is_file():
    raise SystemExit(f"Missing icon: {icon}")

# Read metadata without executing the CLI or initializing desktop services.
tree = ast.parse((src / "filesorter.py").read_text(encoding="utf-8"))
version = next(ast.literal_eval(stmt.value) for stmt in tree.body
               if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name)
               and stmt.targets[0].id == "VERSION")
numeric = version.split("-", 1)[0]
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", numeric):
    raise SystemExit(f"Invalid bundle version: {version}")

notice_paths = [
    "LICENSE", "licenses/OpenSSL.txt", "licenses/PyInstaller.txt",
    "licenses/macos/README.md", "licenses/macos/Python.txt",
    "licenses/macos/Python-acknowledgements.txt", "licenses/macos/expat.txt",
    "licenses/macos/Tcl.txt", "licenses/macos/Tk.txt", "licenses/macos/PyObjC.txt",
    "licenses/macos/zstd.txt", "licenses/macos/mpdecimal.txt", "licenses/macos/xz.txt",
]
notices = [(str(resources.parent / name), str(Path("Notices") / Path(name).parent))
           for name in notice_paths]

a = Analysis(
    [str(src / "FileSorter.pyw")], pathex=[str(src)], datas=notices,
    runtime_hooks=[str(resources / "macos_full.py")] if full else [],
    hiddenimports=["objc", "Foundation", "Security", "LocalAuthentication"],
    excludes=["platforms.windows"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="FileSorter",
    console=False, argv_emulation=False, strip=False, upx=False,
    target_arch="universal2", codesign_identity=None, entitlements_file=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="FileSorter")
app = BUNDLE(
    coll, name="FileSorter.app", icon=str(icon), version=numeric,
    bundle_identifier="io.github.ginkgocode.filesorter",
    info_plist={
        "CFBundleDisplayName": "FileSorter",
        "CFBundleVersion": numeric,
        "CFBundleDevelopmentRegion": "zh_CN",
        "CFBundleGetInfoString": f"FileSorter {version} · GinkgoCode · {edition}",
        "NSHighResolutionCapable": True,
        "NSDesktopFolderUsageDescription": usage.format("桌面"),
        "NSDocumentsFolderUsageDescription": usage.format("文稿"),
        "NSDownloadsFolderUsageDescription": usage.format("下载"),
    },
)

# PyInstaller's extension checks alone do not cover every bundled shared library.
contents = Path(app.name) / "Contents"
for name in notice_paths:
    original = (resources.parent / name).read_bytes()
    bundled = contents / "Resources" / "Notices" / name
    if not original.strip() or bundled.read_bytes() != original:
        raise SystemExit(f"Missing or altered notice: {name}")
require_universal(contents / "MacOS" / "FileSorter")
for binary in (contents / "Frameworks").rglob("*"):
    if binary.is_symlink() or not binary.is_file():
        continue
    with binary.open("rb") as stream:
        magic = stream.read(4)
    if magic.hex() in {"cffaedfe", "feedfacf", "cefaedfe", "feedface",
                       "cafebabe", "bebafeca", "cafebabf", "bfbafeca"}:
        require_universal(binary)
