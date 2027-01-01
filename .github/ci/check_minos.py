"""Read deployment targets from both slices of the exact acceptance build."""
import plistlib
import re
import subprocess
from pathlib import Path

root = Path("dist/FileSorter.app/Contents")
info = plistlib.loads((root / "Info.plist").read_bytes())
for key in ("CFBundleVersion", "CFBundleShortVersionString", "LSMinimumSystemVersion",
            "LSMinimumSystemVersionByArchitecture"):
    print("Metadata", key, info.get(key))
files = [root / "MacOS/FileSorter"]
for path in (root / "Frameworks").rglob("*"):
    if path.is_symlink() or not path.is_file():
        continue
    with path.open("rb") as f:
        if f.read(4).hex() in {"cffaedfe", "feedfacf", "cefaedfe", "feedface",
                              "cafebabe", "bebafeca", "cafebabf", "bfbafeca"}:
            files.append(path)
for arch in ("arm64", "x86_64"):
    versions = {}
    for path in files:
        out = subprocess.check_output(["/usr/bin/otool", "-arch", arch, "-l", path], text=True)
        version = re.search(r"cmd LC_(?:BUILD_VERSION|VERSION_MIN_MACOSX)\s+cmdsize \d+\s+"
                            r"(?:platform \S+\s+minos|version) ([\d.]+)", out)
        if not version:
            raise RuntimeError(f"Unknown minimum for {path} on {arch}")
        key = tuple(map(int, version[1].split(".")))
        versions.setdefault(key, []).append(path.name)
    high = max(versions)
    print("Deployment", arch, len(files), ".".join(map(str, high)), versions[high])
