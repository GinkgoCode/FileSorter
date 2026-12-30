"""FileSorter — 在 Windows 上预览或整理指定目录的顶层文件。"""

import argparse
import hashlib
import json
import os
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path


VERSION = "0.1.0-beta"
AUTHOR = "GinkgoCode"
PROJECT_URL = None  # Only enable after verifying the public repository.
LICENSE_STATUS = "MIT（FileSorter）"


GROUPS = {
    "图片": "jpg jpeg png gif bmp webp svg tif tiff heic avif",
    "文档": "pdf txt md doc docx xls xlsx csv ppt pptx rtf odt ods odp",
    "视频": "mp4 mkv mov avi webm wmv m4v flv mpg mpeg",
    "音频": "mp3 wav flac aac m4a ogg opus wma",
    "压缩包": "zip rar 7z tar gz bz2 xz tgz zst",
}
CATEGORIES = {
    "." + ext: group
    for group, extensions in GROUPS.items()
    for ext in extensions.split()
}
EXAMPLES = r"""示例
  python src/filesorter.py --version
  python src/filesorter.py .
  python src/filesorter.py "D:\下载" --dry-run
  python src/filesorter.py "D:\下载" --yes
  python src/filesorter.py "D:\下载" --undo
  python src/filesorter.py "D:\下载" --undo --yes"""


def category(path):
    return CATEGORIES.get(path.suffix.lower(), "其他")


def metadata(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def protected_file(path, info):
    flags = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM
    return path.name.startswith(".") or bool(getattr(info, "st_file_attributes", 0) & flags)


def check_folder(folder):
    """Apply the same Windows directory policy before scanning, recording or undoing."""
    check_directory(folder)
    resolved = folder.resolve(strict=True)
    root = Path(resolved.anchor)
    home = Path.home()
    trees = {home / "AppData"}
    for name in ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)",
                 "ProgramW6432", "ProgramData", "APPDATA", "LOCALAPPDATA"):
        if os.environ.get(name):
            trees.add(Path(os.environ[name]))
    trees.update(root / name for name in (
        "System Volume Information", "$Recycle.Bin", "Recovery", "Boot", "EFI",
        "Windows", "Program Files", "Program Files (x86)", "ProgramData"))
    # Compare path components, not string prefixes such as WindowsBackup.
    if (resolved in (root, home.resolve(), root / "Users")
            or any(resolved == d or d in resolved.parents for d in trees)
            or (root / "Users" in resolved.parents and len(resolved.parts) >= 4
                and resolved.parts[3].casefold() == "appdata")):
        raise ValueError(f"受保护的目录，请改选下载或文档等普通文件夹：{folder}")


def check_directory(path):
    info = metadata(path)
    if info and (linked(info) or not stat.S_ISDIR(info.st_mode)):
        raise ValueError(f"分类路径被文件或链接占用，请先检查：{path}")


class DirectoryBusy(RuntimeError):
    pass


@contextmanager
def directory_lock(folder):
    """Keep an exclusive named Windows object alive for one write transaction."""
    if os.name != "nt":
        raise ValueError("此版本仅支持在 Windows 上移动文件。")
    import ctypes
    from ctypes import wintypes

    check_folder(folder)
    path = folder.resolve(strict=True)
    info = path.stat()
    # Use the volume and directory ID so equivalent local paths share a lock.
    key = (f"{info.st_dev}:{info.st_ino}" if info.st_ino
           else os.path.normcase(str(path)))
    name = "Global\\FileSorter-" + hashlib.sha256(os.fsencode(key)).hexdigest()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    # Only the creator proceeds. Windows closes the last handle even on a crash.
    ctypes.set_last_error(0)
    handle = create(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            raise DirectoryBusy(f"其他 FileSorter 任务正在操作此目录，请等待完成后重新预览：{path}")
        yield
    finally:
        close(handle)


def preview(folder, exclude=()):
    check_folder(folder)
    scripts = {Path(__file__).resolve(), *exclude}
    reserved = set()
    for item in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
        info = item.lstat()
        if (linked(info) or not stat.S_ISREG(info.st_mode) or item in scripts
                or protected_file(item, info)):
            continue
        directory = folder / category(item)
        check_directory(directory)
        target = directory / item.name
        number = 1
        while target in reserved or metadata(target) is not None:
            target = directory / f"{item.stem} ({number}){item.suffix}"
            number += 1
        reserved.add(target)
        yield item, target


def file_info(path):
    info = metadata(path)
    if info is None:
        return None
    if linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError(f"不是普通文件：{path}")
    if protected_file(path, info):
        raise ValueError(f"文件受保护，操作已停止：{path}")
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def fingerprint(path, with_hash=True):
    before = file_info(path)
    if before is None or not with_hash:
        return before
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if file_info(path) != before:
        raise ValueError(f"校验期间文件发生变化，请关闭编辑程序后重试：{path}")
    return before + [digest.hexdigest()]


def save_plan(path, entries):
    pending = path.with_suffix(".tmp")
    with pending.open("x", encoding="utf-8") as stream:
        json.dump({"version": 2, "files": entries}, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    pending.rename(path)


def record(folder, rows, expected=None, progress=None):
    check_folder(folder)
    history = folder / ".filesorter"
    check_directory(history)
    entries = []
    for index, (source, target) in enumerate(rows):
        if progress:
            progress(index, source.name)
        identity = fingerprint(source)
        if identity is None:
            raise ValueError(f"文件已消失：{source}")
        if expected is not None and identity != expected[index]:
            raise ValueError(f"文件已变化，请重新预览：{source}")
        entries.append([source.name, str(target.relative_to(folder)), identity])
    # Persist the plan before the first rename so partial runs can be reversed.
    history.mkdir(exist_ok=True)
    check_directory(history)
    path = history / f"batch-{time.time_ns():020d}.json"
    save_plan(path, entries)
    if sys.stdout is not None:
        print(f"本次整理记录：{path}")
    return path, entries


def record_interruption(path, entries, moved):
    if not moved:
        # Keep diagnostics outside the set of undoable batches.
        path.rename(path.with_suffix(".failed"))
    else:
        # Unmoved files must not block undo if edited after the interruption.
        save_plan(path.with_name(path.stem + "-partial.json"), entries[:moved])
        path.rename(path.with_suffix(".interrupted"))


def safe_name(name):
    if (not isinstance(name, str) or not name or name != Path(name).name
            or name.endswith((" ", ".")) or ":" in name
            or (os.path.isreserved(name) if hasattr(os.path, "isreserved") else Path(name).is_reserved())):
        raise ValueError("记录中的文件名无效，已停止撤销。")
    return name


def undo_plan(folder, allow_legacy=True):
    check_folder(folder)
    history = folder / ".filesorter"
    check_directory(history)
    latest = max(history.glob("batch-*.json"), default=None)
    if latest is None:
        return [], []
    if file_info(latest) is None:
        raise ValueError("找不到整理记录。")
    data = json.loads(latest.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("version") not in (1, 2)
            or not isinstance(data.get("files"), list) or not data["files"]):
        raise ValueError(f"无法识别整理记录：{latest}")
    with_hash = data["version"] == 2
    if not with_hash and not allow_legacy:
        raise ValueError("旧版记录缺少内容摘要，桌面版无法安全校验，已停止撤销。")
    if not with_hash:
        print("旧版记录没有内容摘要，仅校验文件标识、大小和修改时间。", file=sys.stderr)
    rows, identities = [], []
    sources, targets = set(), set()
    for entry in data["files"]:
        if not isinstance(entry, list) or len(entry) != 3:
            raise ValueError(f"整理记录损坏：{latest}")
        original, renamed, identity = entry
        target = folder / safe_name(original)
        if target.name.startswith("."):
            raise ValueError(f"无法恢复到受保护的文件名：{target.name}")
        if not isinstance(renamed, str) or Path(renamed).parent not in [
                Path(group) for group in (*GROUPS, "其他")]:
            raise ValueError(f"分类路径无效：{latest}")
        source = folder / Path(renamed).parent / safe_name(Path(renamed).name)
        check_directory(source.parent)
        if source in sources or target in targets:
            raise ValueError(f"记录中存在重复路径：{latest}")
        sources.add(source)
        targets.add(target)
        if (not isinstance(identity, list) or len(identity) != (5 if with_hash else 4)
                or any(type(v) is not int for v in identity[:4])
                or (with_hash and (not isinstance(identity[4], str) or len(identity[4]) != 64))):
            raise ValueError(f"文件标识无效：{latest}")
        current = fingerprint(target, with_hash)
        if current == identity:
            continue  # Already restored or never moved.
        if current is not None:
            raise ValueError(f"原位置已被占用，请移开冲突文件后重试：{target}")
        if fingerprint(source, with_hash) != identity:
            raise ValueError(f"文件已修改、替换或丢失，请先核查：{source}")
        rows.append((source, target))
        identities.append(identity)
    return rows, identities


def move_one(source, target, identity):
    # Windows rename refuses to replace a destination created after preview.
    if os.name != "nt":
        raise ValueError("此版本仅支持在 Windows 上移动文件。")
    check_directory(source.parent)
    if fingerprint(source, len(identity) == 5) != identity:
        raise ValueError(f"源文件已变化：{source}")
    target.parent.mkdir(exist_ok=True)
    check_directory(target.parent)
    source.rename(target)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error(f"{message}\n{EXAMPLES}")


def main():
    parser = Parser(
        description="默认只预览顶层文件。跳过隐藏、系统、点开头文件、子目录、链接和本脚本。系统目录及盘符根目录不可选。",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"FileSorter v{VERSION}",
                        help="显示版本号并退出")
    parser.add_argument("folder", metavar="目录", type=Path, help="要整理的文件夹")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只读预览（默认行为）")
    mode.add_argument("--yes", action="store_true", help="实际执行整理或撤销。同一目录已有写入任务时退出")
    parser.add_argument("--undo", action="store_true", help="恢复最近一批实际移动的文件，默认只预览。新版记录校验 SHA-256，保留空目录")
    args = parser.parse_args()
    try:
        check_directory(args.folder)
        folder = args.folder.resolve(strict=True)
        if not folder.is_dir():
            parser.error(f"请选择文件夹，当前路径是文件：{folder}")
        if args.yes:
            with directory_lock(folder):
                run_cli(folder, args)
        else:
            run_cli(folder, args)
    except DirectoryBusy as exc:
        parser.exit(1, f"{exc}\n")
    except ValueError as exc:
        parser.error(str(exc))
    except (OSError, RuntimeError) as exc:
        parser.error(f"无法准备操作，请检查路径和访问权限：{exc}")


def run_cli(folder, args):
    if args.undo:
        rows, identities = undo_plan(folder)
    else:
        rows = list(preview(folder))
        if args.yes and rows:
            log_path, entries = record(folder, rows)
            identities = [entry[2] for entry in entries]

    action = "撤销" if args.undo else "整理"
    print(f"{'执行' if args.yes else '预览'}{action} | {folder}")
    if args.undo and not rows:
        print("没有需要恢复的文件。")
        return
    for moved, (source, target) in enumerate(rows):
        if args.yes:
            try:
                move_one(source, target, identities[moved])
            except (OSError, ValueError) as exc:
                if not args.undo:
                    try:
                        record_interruption(log_path, entries, moved)
                    except OSError as log_error:
                        print(f"无法更新中断记录，请核查 {log_path}：{log_error}", file=sys.stderr)
                flag = " --undo" if args.undo or moved else ""
                sys.exit(f'已移动 {moved} 个文件，{action}中止。请检查 {source} 和目标路径。\n{exc}\n'
                         f'重新预览：python src/filesorter.py "{folder}"{flag} --dry-run')
        print(f"{source.relative_to(folder)} -> {target.relative_to(folder)}")
    if args.yes:
        print(f"已移动 {len(rows)} 个文件。")
    else:
        print(f"共 {len(rows)} 个文件，未做任何更改。")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
