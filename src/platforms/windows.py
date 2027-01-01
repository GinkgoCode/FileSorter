"""Windows file policies, named directory mutex and guarded native renames."""

import hashlib
import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .base import DirectoryBusy, FileIdentity, FilePlatform, WriteSession, metadata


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


def file_info(path):
    info = metadata(path)
    if info is None:
        return None
    if linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError(f"不是普通文件：{path}")
    if protected_file(path, info):
        raise ValueError(f"文件受保护，操作已停止：{path}")
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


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


class WindowsWriteSession(WriteSession):
    """Hold the selected directory and each participating subdirectory for the batch."""
    def __init__(self, folder, stack):
        self.folder = folder
        self.stack = stack
        self.expected = {}
        self.active = True
        stack.callback(self._invalidate)

    def _invalidate(self):
        self.active = False

    def prepare(self, expected):
        folder = self.folder
        if any(path != folder and path.parent != folder for path in expected):
            raise ValueError("目录超出整理范围。")
        self.expected = dict(expected)
        self.verify(folder)
        for path in expected:
            if path == folder:
                continue
            self.verify(path)
            if self.expected[path] is not None:
                self.stack.enter_context(guarded_handle(path, directory=True))
                self.verify(path)
        check_folder(folder)

    def verify(self, path):
        if not self.active or path not in self.expected:
            raise ValueError("写入会话已结束或目录不在预览范围内。")
        if directory_id(path) != self.expected[path]:
            raise ValueError(f"目录已变化，请重新预览：{path}")

    def ensure(self, path):
        self.verify(path)
        if self.expected[path] is None:
            path.mkdir(exist_ok=False)
            self.stack.enter_context(guarded_handle(path, directory=True))
            self.expected[path] = directory_id(path)

    def move_one(self, source: Path, target: Path, identity: FileIdentity) -> None:
        if os.name != "nt":
            raise ValueError("此版本仅支持在 Windows 上移动文件。")
        self.verify(source.parent)
        with guarded_handle(source) as handle:
            expected = list(identity[:4])
            if (file_info(source) != expected
                    or handle_digest(handle) != identity.sha256):
                raise ValueError(f"源文件已变化：{source}")
            self.ensure(target.parent)
            self.verify(source.parent)
            self.verify(target.parent)
            if file_info(source) != expected:
                raise ValueError(f"源文件已变化：{source}")
            rename_handle(handle, target)

    def create_stage(self, path):
        if path.parent != self.folder / ".filesorter" or path.suffix != ".stage":
            raise ValueError("临时记录路径无效。")
        self.verify(path.parent)
        return path.open("xb")

    def publish_record(self, source: Path, target: Path) -> None:
        history = self.folder / ".filesorter"
        if source.parent != history or target.parent != history:
            raise ValueError("记录路径超出整理目录。")
        self.verify(history)
        if os.name != "nt":
            raise ValueError("此版本仅支持在 Windows 上移动文件。")
        # Windows rename refuses an existing destination, including late conflicts.
        source.rename(target)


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
        with ExitStack() as stack:
            stack.enter_context(guarded_handle(folder, directory=True))
            if directory_id(folder) != (info.st_dev, info.st_ino):
                raise ValueError("整理目录已变化，请重新预览。")
            yield WindowsWriteSession(folder, stack)
    finally:
        close(handle)


class WindowsPlatform(FilePlatform):
    history_platform = "windows"
    check_folder = staticmethod(check_folder)
    check_directory = staticmethod(check_directory)
    file_info = staticmethod(file_info)
    protected_file = staticmethod(protected_file)
    linked = staticmethod(linked)
    directory_id = staticmethod(directory_id)
    directory_lock = staticmethod(directory_lock)
