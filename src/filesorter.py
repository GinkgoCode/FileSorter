"""FileSorter — 在 Windows 上预览或整理指定目录的顶层文件。"""

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import time
from contextlib import contextmanager, ExitStack
from pathlib import Path
from typing import NamedTuple


VERSION = "0.2.0-beta"
AUTHOR = "GinkgoCode"
PROJECT_URL = "https://github.com/GinkgoCode/FileSorter"
LICENSE_STATUS = "MIT（FileSorter）"
MAX_RECORD_BYTES = 4 * 1024 * 1024
MAX_RECORD_FILES = 10_000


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
def guarded_handle(path, *, directory=False):
    """Keep the object in place. Only the source handle requests DELETE for rename."""
    import ctypes
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [w.HANDLE]
    close.restype = w.BOOL
    # Attribute-only handles do not prevent a concurrent directory rename.
    access = 0x81 if directory else 0x80000000 | 0x10000  # LIST | ATTR or READ | DELETE
    share = 3 if directory else 1  # no shared delete, no shared write on files
    flags = 0x00200000 | (0x02000000 if directory else 0)  # open reparse point itself
    handle = create(str(path), access, share, None, 3, flags, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield handle
    finally:
        close(handle)


def directory_id(path):
    info = metadata(path)
    if info is None:
        return None
    if linked(info) or not stat.S_ISDIR(info.st_mode) or not info.st_ino:
        raise ValueError(f"无法确认目录身份，请重新预览：{path}")
    return info.st_dev, info.st_ino


def snapshot(folder, rows):
    paths = {folder, folder / ".filesorter"}
    paths.update(p.parent for pair in rows for p in pair)
    return {p: directory_id(p) for p in paths}


class MoveGuard(ExitStack):
    """Hold the selected directory and each participating subdirectory for the batch."""
    def prepare(self, folder, expected):
        self.expected = expected.copy()
        self.verify(folder)
        for path in expected:
            if path == folder:
                continue
            self.verify(path)
            if self.expected[path] is not None:
                self.enter_context(guarded_handle(path, directory=True))
                self.verify(path)
        check_folder(folder)

    def verify(self, path):
        if directory_id(path) != self.expected[path]:
            raise ValueError(f"目录已变化，请重新预览：{path}")

    def ensure(self, path):
        self.verify(path)
        if self.expected[path] is None:
            path.mkdir(exist_ok=False)
            self.enter_context(guarded_handle(path, directory=True))
            self.expected[path] = directory_id(path)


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
        with MoveGuard() as guard:
            guard.enter_context(guarded_handle(folder, directory=True))
            if directory_id(folder) != (info.st_dev, info.st_ino):
                raise ValueError("整理目录已变化，请重新预览。")
            yield guard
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
        check_count(len(reserved))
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


def fingerprint(path):
    before = file_info(path)
    if before is None:
        return before
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if file_info(path) != before:
        raise ValueError(f"校验期间文件发生变化，请关闭编辑程序后重试：{path}")
    return before + [digest.hexdigest()]


def plan_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def plan_checksum(batch_id, entries):
    # Detect accidental damage. A local checksum does not authenticate the author.
    return hashlib.sha256(plan_bytes([3, batch_id, entries])).hexdigest()


def check_count(count):
    if not 1 <= count <= MAX_RECORD_FILES:
        raise ValueError(f"整理记录必须包含 1 至 {MAX_RECORD_FILES} 个文件，请分批整理。")


def check_size(size):
    if size > MAX_RECORD_BYTES:
        raise ValueError(f"整理记录超过 {MAX_RECORD_BYTES // (1024 * 1024)} MiB 上限。"
                         "新整理请分批进行，已有记录请保留原件，切勿删减。")


def save_plan(path, entries):
    check_count(len(entries))
    batch_id = path.stem.removesuffix("-partial")
    checksum = plan_checksum(batch_id, entries)
    raw = plan_bytes({"version": 3, "files": entries, "checksum": checksum})
    check_size(len(raw))
    pending = path.with_suffix(".tmp")
    with pending.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    pending.rename(path)


def record(folder, rows, guard, expected=None, progress=None):
    check_count(len(rows))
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
        entry = [source.name, str(target.relative_to(folder)), identity]
        validate_entry(folder, entry)
        entries.append(entry)
    # Persist the plan before the first rename so partial runs can be reversed.
    guard.verify(folder)
    guard.ensure(history)
    check_directory(history)
    path = history / f"batch-{time.time_ns():020d}.pending"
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
        # Atomically narrow our pending plan. A crash leaves either valid plan.
        partial = path.with_name(path.stem + "-partial.stage")
        save_plan(partial, entries[:moved])
        partial.replace(path)


def safe_name(name):
    if (not isinstance(name, str) or not name or name.startswith(".")
            or re.search(r'[\x00-\x1f\ud800-\udfff<>:"/\\|?*]', name)
            or len(name.encode("utf-16-le")) > 510 or name != Path(name).name
            or name.endswith((" ", ".")) or ":" in name
            or (os.path.isreserved(name) if hasattr(os.path, "isreserved") else Path(name).is_reserved())):
        raise ValueError("记录中的文件名无效，已停止撤销。")
    return name


def validate_entry(folder, entry):
    if not isinstance(entry, list) or len(entry) != 3:
        raise ValueError("整理记录损坏，文件条目无效。")
    original, renamed, identity = entry
    target = folder / safe_name(original)
    parts = renamed.split("\\") if isinstance(renamed, str) else []
    if len(parts) != 2 or parts[0] != category(target):
        raise ValueError("整理记录中的分类路径无效，已停止操作。")
    name = safe_name(parts[1])
    numbered = re.escape(target.stem) + r" \([1-9][0-9]*\)" + re.escape(target.suffix)
    if name != original and not re.fullmatch(numbered, name):
        raise ValueError("整理记录中的文件名与原名不匹配。")
    if (not isinstance(identity, list) or len(identity) != 5
            or any(type(v) is not int for v in identity[:4])
            or not 0 <= identity[0] < 2**64 or not 0 <= identity[1] < 2**128
            or not 0 <= identity[2] < 2**63 or not -(2**71) <= identity[3] < 2**71
            or not isinstance(identity[4], str)
            or not re.fullmatch("[0-9a-f]{64}", identity[4])):
        raise ValueError("整理记录中的文件标识或内容摘要无效。")
    return folder / parts[0] / name, target, identity


class Batch(NamedTuple):
    path: Path | None = None
    total: int = 0
    settled: Path | None = None
    remaining: int = 0
    digest: bytes = b""
    settled_digest: bytes = b""

    @property
    def recovery(self):
        return self.path is not None and self.path.suffix != ".json"


def review(folder, undo):
    """Read-only reconciliation. Never fall back past an ambiguous file state."""
    check_folder(folder)
    history = folder / ".filesorter"
    check_directory(history)
    if metadata(history) is None:
        return [], [], Batch()
    latest = active = None
    for path in history.iterdir():
        if not path.name.startswith("batch-"):
            continue
        if path.suffix in (".pending", ".restoring"):
            if active is not None:
                raise ValueError("存在多份未完成记录，请先核查文件位置和整理记录。")
            active = path
        elif path.suffix == ".json" and (latest is None or path > latest):
            latest = path
    settled = None
    settled_digest = b""
    if active:
        path = active
        rows, ids, total, digest = read_batch(folder, path)
        if rows or path.suffix == ".restoring":
            return rows, ids, Batch(path, total, remaining=len(rows), digest=digest)
        # No move took place. Keep the previous undo available even in previews.
        settled = path
        settled_digest = digest
    if latest is None or not undo:
        return [], [], Batch(settled=settled, settled_digest=settled_digest)
    rows, ids, total, digest = read_batch(folder, latest)
    return rows, ids, Batch(latest, total, settled, digest=digest, settled_digest=settled_digest)


def begin_batch(batch, undo):
    """Called only under the writer lock after user confirmation."""
    for path, expected in ((batch.path, batch.digest), (batch.settled, batch.settled_digest)):
        if path and hashlib.sha256(read_record(path)).digest() != expected:
            raise ValueError("整理记录已变化，请重新预览。")
    if batch.settled:
        batch.settled.rename(batch.settled.with_suffix(".failed"))
    if not undo:
        if batch.remaining:
            raise ValueError("请先核对待恢复文件。")
        if batch.recovery:
            batch.path.rename(batch.path.with_suffix(".json"))
        return None
    path = batch.path
    if path.suffix == ".restoring":
        return path
    return path.rename(path.with_suffix(".restoring"))


def finish_batch(path):
    try:
        path.rename(path.with_suffix(".json"))
    except OSError as exc:
        raise RuntimeError("文件已移动，但记录未能完成。请重新选择目录核对，勿重复移动。") from exc


def read_record(path):
    before = file_info(path)
    if before is None:
        raise ValueError("找不到整理记录。")
    check_size(before[2])
    with path.open("rb") as stream:
        raw = stream.read(MAX_RECORD_BYTES + 1)
    check_size(len(raw))
    if len(raw) != before[2] or file_info(path) != before:
        raise ValueError("读取期间整理记录发生变化，请重新预览。")
    return raw


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("记录中存在重复字段。")
    return fields


def read_batch(folder, latest):
    try:
        return checked_batch(folder, latest)
    except (ValueError, OSError) as exc:
        raise ValueError(f"{exc}\n请保留现有文件和 .filesorter 记录，"
                         "核对原位置、分类目录和独立备份。请勿手改记录。") from exc


def checked_batch(folder, latest):
    raw = read_record(latest)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"整理记录损坏或格式异常，已停止操作：{latest.name}") from exc
    if (not isinstance(data, dict) or type(data.get("version")) is not int
            or data["version"] not in (1, 2, 3) or not isinstance(data.get("files"), list)):
        raise ValueError(f"无法识别整理记录：{latest}")
    if data["version"] == 1:
        raise ValueError("旧版记录（v1）缺少文件内容摘要，已停止自动撤销。"
                         "请保留原记录，对照备份人工核查文件内容和位置。")
    check_count(len(data["files"]))
    fields = {"version", "files", "checksum"} if data["version"] == 3 else {"version", "files"}
    if set(data) != fields:
        raise ValueError("整理记录字段缺失或多余。")
    rows, identities = [], []
    sources, targets = set(), set()
    validated = []
    for entry in data["files"]:
        source, target, identity = validate_entry(folder, entry)
        if source in sources or target in targets:
            raise ValueError(f"记录中存在重复路径：{latest}")
        sources.add(source)
        targets.add(target)
        validated.append((source, target, identity))
    if data["version"] == 3 and data["checksum"] != plan_checksum(latest.stem, data["files"]):
        raise ValueError("整理记录完整性校验失败，请保留原记录并核查备份。")
    for source, target, identity in validated:
        check_directory(source.parent)
        current = fingerprint(target)
        if current == identity:
            if latest.suffix != ".json" and metadata(source) is not None:
                raise ValueError(f"原位置和分类位置均有文件，无法判断移动状态：{target}")
            continue  # Already restored or never moved.
        if current is not None:
            raise ValueError(f"原位置已被占用：{target}\n请先备份两份文件，确认冲突文件的用途后再另存。")
        if fingerprint(source) != identity:
            raise ValueError(f"文件已修改、替换或丢失，请先核查：{source}")
        rows.append((source, target))
        identities.append(identity)
    return rows, identities, len(data["files"]), hashlib.sha256(raw).digest()


def handle_digest(handle):
    import ctypes
    from ctypes import wintypes as w

    read = ctypes.WinDLL("kernel32", use_last_error=True).ReadFile
    read.argtypes = [w.HANDLE, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID]
    read.restype = w.BOOL
    block = ctypes.create_string_buffer(1024 * 1024)
    count = w.DWORD()
    digest = hashlib.sha256()
    while True:
        if not read(handle, block, len(block), ctypes.byref(count), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if not count.value:
            return digest.hexdigest()
        digest.update(memoryview(block)[:count.value])


def rename_handle(handle, target):
    import ctypes
    from ctypes import wintypes as w

    name = str(target.absolute()).encode("utf-16-le")

    class RenameInfo(ctypes.Structure):
        _fields_ = [("flags", w.DWORD), ("root", w.HANDLE), ("length", w.DWORD),
                    ("name", ctypes.c_ubyte * (len(name) + 2))]

    info = RenameInfo()  # zero flags: never replace an existing destination
    info.length = len(name)
    info.name[:len(name)] = name
    rename = ctypes.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
    rename.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    rename.restype = w.BOOL
    if not rename(handle, 3, ctypes.byref(info), ctypes.sizeof(info)):  # FileRenameInfo
        raise ctypes.WinError(ctypes.get_last_error())


def move_one(source, target, identity, guard):
    if os.name != "nt":
        raise ValueError("此版本仅支持在 Windows 上移动文件。")
    guard.verify(source.parent)
    with guarded_handle(source) as handle:
        if (len(identity) != 5 or file_info(source) != identity[:4]
                or handle_digest(handle) != identity[4]):
            raise ValueError(f"源文件已变化：{source}")
        guard.ensure(target.parent)
        guard.verify(source.parent)
        guard.verify(target.parent)
        if file_info(source) != identity[:4]:
            raise ValueError(f"源文件已变化：{source}")
        rename_handle(handle, target)


def interruption_message(source, target, moved, undo, exc):
    action = "恢复" if undo else "整理"
    if isinstance(exc, FileExistsError):
        advice = "目标位置已有文件。请先核对并备份两份文件，不要覆盖。"
    elif isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (32, 33):
        advice = "文件可能正被占用或缺少访问权限。请保存并关闭相关文档，检查文件夹权限。"
    elif isinstance(exc, FileNotFoundError):
        advice = "找不到文件或目录。请核对当前位置和备份。"
    else:
        advice = "请核对两个位置的文件及备份。"
    if undo:
        recovery = "已恢复的文件留在原位。请重新预览撤销，只确认仍待恢复的文件。"
    elif moved:
        recovery = "请保留 .filesorter，重新选择原文件夹，先核对待恢复清单。"
    else:
        recovery = "请重新预览整理。此时撤销可能指向上一批，请先核对清单。"
    return (f"{action}中止，本次已移动 {moved} 个文件。\n"
            f"源文件：{source}\n目标位置：{target}\n\n{advice}\n{recovery}\n\n详细信息：{exc}")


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
    parser.add_argument("--undo", action="store_true", help="预览最近一批或中断后待恢复的文件。核对后加 --yes 才会移动。仅支持 v2、v3 记录")
    args = parser.parse_args()
    try:
        check_directory(args.folder)
        folder = args.folder.resolve(strict=True)
        if not folder.is_dir():
            parser.error(f"请选择文件夹，当前路径是文件：{folder}")
        if args.yes:
            with directory_lock(folder) as guard:
                run_cli(folder, args, guard)
        else:
            run_cli(folder, args)
    except DirectoryBusy as exc:
        parser.exit(1, f"{exc}\n")
    except (ValueError, RuntimeError) as exc:
        parser.exit(2, f"{exc}\n")
    except OSError as exc:
        parser.exit(2, f"请检查路径和访问权限，关闭占用文件的程序后重新预览。\n{exc}\n")


def run_cli(folder, args, guard=None):
    rows, identities, batch = review(folder, args.undo)
    if batch.recovery and rows:
        print(f"检测到未完成批次，记录 {batch.total} 个文件，待恢复 {len(rows)} 个。")
        if not args.undo:
            raise ValueError("已暂停新整理。请先使用 --undo 预览，核对文件位置后使用 --undo --yes 恢复。")
    elif batch.settled:
        print("上次中断的批次没有待恢复文件，仍可撤销之前的整理。")
    elif batch.recovery:
        print("上次恢复已全部到位，无需重复移动。")
    if not args.undo:
        rows = list(preview(folder))
    if args.yes and rows:
        guard.prepare(folder, snapshot(folder, rows))
        log_path = begin_batch(batch, args.undo)
        if not args.undo:
            log_path, entries = record(folder, rows, guard)
            identities = [entry[2] for entry in entries]

    action = "撤销" if args.undo else "整理"
    print(f"{'执行' if args.yes else '预览'}{action} | {folder}")
    if args.undo and not rows:
        print("没有需要恢复的文件。")
        return
    for moved, (source, target) in enumerate(rows):
        if args.yes:
            try:
                move_one(source, target, identities[moved], guard)
            except (OSError, ValueError) as exc:
                message = interruption_message(source, target, moved, args.undo, exc)
                if not args.undo:
                    try:
                        record_interruption(log_path, entries, moved)
                    except (OSError, ValueError) as log_error:
                        sys.exit(f"{message}\n中断记录写入失败，请勿重复操作。请核对实际文件位置和备份。\n{log_error}")
                flag = " --undo" if args.undo or moved else ""
                sys.exit(f'{message}\n只读预览：py -3.14 src/filesorter.py "{folder}"{flag} --dry-run')
        print(f"{source.relative_to(folder)} -> {target.relative_to(folder)}")
    if args.yes:
        if rows:
            finish_batch(log_path)
        print(f"已移动 {len(rows)} 个文件。")
    else:
        print(f"共 {len(rows)} 个文件，未做任何更改。")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
