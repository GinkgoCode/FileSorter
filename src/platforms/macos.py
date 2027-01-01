"""macOS file operations. Public access awaits directory policy checks."""

import ctypes
import errno
import hashlib
import os
import stat
import struct
import sys
from contextlib import ExitStack, contextmanager
from functools import cache
from os import stat_result
from pathlib import Path

from .base import DirectoryBusy, FileIdentity, FilePlatform, MoveUncertain, WriteSession, metadata
from .macos_policy import MacOSPolicy


# Darwin sys/stdio.h and sys/attr.h
_RENAME_EXCL = 0x00000004
_ATTR_VOL_INFO = 0x80000000
_ATTR_VOL_CAPABILITIES = 0x00020000
_VOL_CAP_INT_RENAME_EXCL = 0x00080000


@cache
def _native_calls():
    if sys.platform != "darwin":
        raise OSError(errno.ENOSYS, "安全重命名仅适用于 macOS。")
    try:
        system = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        query = system.fgetattrlist
        rename = system.renameatx_np
    except (AttributeError, OSError) as exc:
        raise OSError(errno.ENOSYS, "无法加载 macOS 安全重命名接口。") from exc
    query.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                      ctypes.c_size_t, ctypes.c_ulong)
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint)
    query.restype = rename.restype = ctypes.c_int
    return query, rename


def _check_result(result):
    if result != 0:
        code = ctypes.get_errno() or errno.EIO
        raise OSError(code, os.strerror(code))


def _require_exclusive_rename(query, fd):
    # attrlist has five bitmaps. Request only the volume capability sets.
    request = struct.pack("=HH5I", 5, 0, 0, _ATTR_VOL_INFO | _ATTR_VOL_CAPABILITIES, 0, 0, 0)
    # Byte length, capabilities[4], valid[4]. Interfaces are at index 1 in each set.
    reply = ctypes.create_string_buffer(36)
    _check_result(query(fd, ctypes.create_string_buffer(request), reply, len(reply), 0))
    length, *sets = struct.unpack("=9I", reply.raw)
    if length != len(reply) or not (sets[1] & sets[5] & _VOL_CAP_INT_RENAME_EXCL):
        raise OSError(errno.ENOTSUP, "无法确认此卷支持禁止覆盖的重命名。")


def _component(name: str) -> bytes:
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\0" in name:
        raise ValueError("重命名只接受单个文件名。")
    return name.encode("utf-8")


def _rename_exclusive(src_fd: int, source: str, dst_fd: int, target: str, *, expected=None) -> None:
    """Caller holds verified parent descriptors and must verify source identity.

    RENAME_EXCL protects the destination, not the source against substitution.
    Never retry an uncertain outcome or fall back to a replacing rename.
    """
    old, new = _component(source), _component(target)
    query, rename = _native_calls()
    for fd in (src_fd, dst_fd):
        if type(fd) is not int or not 0 <= fd <= 0x7fffffff:
            raise ValueError("目录描述符无效。")
    src, dst = os.fstat(src_fd), os.fstat(dst_fd)
    if not stat.S_ISDIR(src.st_mode) or not stat.S_ISDIR(dst.st_mode):
        raise NotADirectoryError(errno.ENOTDIR, "需要已打开的目录。")
    if src.st_dev != dst.st_dev:
        raise OSError(errno.EXDEV, "禁止跨卷移动。")
    _require_exclusive_rename(query, dst_fd)
    info = os.stat(old, dir_fd=src_fd, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_dev != src.st_dev or info.st_nlink != 1:
        raise ValueError("仅允许移动同卷、无其他硬链接的普通文件。")
    if expected is not None and _file_key(info) != expected:
        raise ValueError("重命名前源文件已变化。")
    _check_result(rename(src_fd, old, dst_fd, new, _RENAME_EXCL))


def _file_key(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino:
        raise ValueError("文件身份不明，或不是独立的普通文件。")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _directory_key(info):
    if not stat.S_ISDIR(info.st_mode) or not info.st_ino:
        raise ValueError("目录身份不明或目录为链接。")
    return info.st_dev, info.st_ino


def _directory_id(path):
    info = metadata(path)
    return None if info is None else _directory_key(info)


def _fingerprint_fd(fd):
    before = os.fstat(fd)
    key = _file_key(before)
    os.lseek(fd, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    while chunk := os.read(fd, 1024 * 1024):
        digest.update(chunk)
    after = os.fstat(fd)
    if _file_key(after) != key or before.st_ctime_ns != after.st_ctime_ns:
        raise ValueError("读取期间文件发生变化。")
    return FileIdentity(*key, digest.hexdigest())


def _open_directory(stack, name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


class MacOSWriteSession(WriteSession):
    """Pin the root and its immediate children for a single locked batch."""

    def __init__(self, folder, root_fd, stack, policy=None):
        self.folder = folder
        self.policy = policy
        self.stack = stack
        self.fds = {folder: root_fd}
        self.expected = {}
        self.active = True
        stack.callback(self._invalidate)

    def _invalidate(self):
        self.active = False

    def prepare(self, expected):
        root = self.folder
        if not self.active or self.expected or expected.get(root) is None:
            raise ValueError("写入会话无效或缺少根目录快照。")
        if any(path != root and path.parent != root for path in expected):
            raise ValueError("目录超出整理范围。")
        self.expected = dict(expected)
        self.verify(root)
        for path, key in expected.items():
            if path != root:
                if self.policy:
                    self.policy.check(path, write=True)
                if key is not None:
                    self.fds[path] = _open_directory(self.stack, _component(path.name), self.fds[root])
                self.verify(path)

    def verify(self, directory):
        root = self.folder
        if not self.active or directory not in self.expected:
            raise ValueError("会话已结束或目录不在预览范围内。")
        for path in (root,) if directory == root else (root, directory):
            key = self.expected[path]
            if self.policy:
                self.policy.check(path, root=path == root, write=True)
            if _directory_id(path) != key:
                raise ValueError(f"目录已变化：{path}")
            if key is None:
                continue
            if (key[0] != self.expected[root][0] or path not in self.fds
                    or _directory_key(os.fstat(self.fds[path])) != key):
                raise ValueError(f"目录已变化或跨卷：{path}")

    def ensure(self, directory):
        self.verify(directory)
        if self.expected[directory] is None:
            name = _component(directory.name)
            parent = self.fds[self.folder]
            os.mkdir(name, mode=0o700, dir_fd=parent)
            fd = _open_directory(self.stack, name, parent)
            self.fds[directory] = fd
            self.expected[directory] = _directory_key(os.fstat(fd))
            self.verify(directory)

    def move_one(self, source, target, identity: FileIdentity):
        history = self.folder / ".filesorter"
        if history in (source.parent, target.parent) or identity is None:
            raise ValueError("整理路径或文件身份无效。")
        self._move(source, target, identity)

    def create_stage(self, path):
        if path.parent != self.folder / ".filesorter" or path.suffix != ".stage":
            raise ValueError("临时记录路径无效。")
        self.verify(path.parent)
        def opener(name, flags):
            return os.open(_component(name), flags | os.O_NOFOLLOW, 0o600,
                           dir_fd=self.fds[path.parent])
        return open(path.name, "xb", opener=opener)

    def publish_record(self, source, target):
        if source.parent != self.folder / ".filesorter" or target.parent != source.parent:
            raise ValueError("记录路径超出整理目录。")
        self._move(source, target, None)

    def _move(self, source, target, identity):
        self.verify(source.parent)
        self.verify(target.parent)
        old, new = _component(source.name), _component(target.name)
        if source.parent not in self.fds:
            raise ValueError("源目录不存在。")
        src = self.fds[source.parent]
        info = os.stat(old, dir_fd=src, follow_symlinks=False)
        key = _file_key(info)
        if self.policy and self.policy.protected(source, info):
            raise ValueError("源文件受保护或无法读取。")
        if key[0] != self.expected[self.folder][0] or (identity and key != identity[:4]):
            raise ValueError(f"源文件已变化或跨卷：{source}")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(old, flags, dir_fd=src)
        renamed = False
        try:
            if _file_key(os.fstat(fd)) != key:
                raise ValueError(f"打开时源文件已变化：{source}")
            before = _fingerprint_fd(fd)
            if before[:4] != key or (identity is not None and identity != before):
                raise ValueError(f"源文件已变化：{source}")
            self.ensure(target.parent)
            self.verify(source.parent)
            self.verify(target.parent)
            dst = self.fds[target.parent]
            if self.policy and self.policy.protected(
                    source, os.stat(old, dir_fd=src, follow_symlinks=False)):
                raise ValueError("移动前文件保护状态发生变化。")
            try:
                _rename_exclusive(src, source.name, dst, target.name, expected=key)
            except FileExistsError:
                raise
            except OSError as exc:
                self._invalidate()
                raise MoveUncertain(f"无法确认移动结果，请保留完整记录并核对 {source} 和 {target}。") from exc
            renamed = True
            if (_fingerprint_fd(fd) != before or
                    _file_key(os.stat(new, dir_fd=dst, follow_symlinks=False)) != key):
                raise ValueError("目标身份或内容已变化。")
            try:
                os.stat(old, dir_fd=src, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise ValueError("原位置仍有文件。")
            self.verify(source.parent)
            self.verify(target.parent)
        except (ValueError, OSError) as exc:
            if renamed:
                self._invalidate()
                raise MoveUncertain(f"移动后核验失败，请保留完整记录并核对 {source} 和 {target}。") from exc
            raise
        finally:
            try:
                os.close(fd)
            except OSError as exc:
                self._invalidate()
                raise MoveUncertain("文件句柄关闭失败，请保留完整记录并核对文件位置。") from exc


@contextmanager
def _locked_session(folder, policy=None):
    if sys.platform != "darwin" or not folder.is_absolute():
        raise ValueError("需要 macOS 本地绝对目录。")
    import fcntl

    with ExitStack() as stack:
        if policy:
            policy.check(folder, root=True, write=True)
        root_fd = _open_directory(stack, folder)
        try:
            fcntl.flock(root_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise DirectoryBusy("此目录已有整理或撤销任务，请稍后重试。") from exc
        if _directory_id(folder) != _directory_key(os.fstat(root_fd)):
            raise ValueError("加锁期间目录发生变化。")
        yield MacOSWriteSession(folder, root_fd, stack, policy)


class MacOSPlatform(FilePlatform):
    history_platform = "macos"

    def __init__(self, *, policy=None):
        self.policy = policy

    @classmethod
    def for_native_tests(cls):
        """Exercise real policy without enabling the unfinished desktop/CLI entry points."""
        return cls(policy=MacOSPolicy.native())

    def check_folder(self, folder: Path):
        if self.policy is None:
            raise NotImplementedError("macOS 实机验收尚未完成，暂不支持预览。")
        self.policy.check(folder, root=True)

    def check_directory(self, path: Path):
        if self.policy is None:
            raise NotImplementedError("macOS 目录检查尚未开放，暂不支持预览、整理或撤销。")
        self.policy.check(path)

    def file_info(self, path: Path) -> list[int] | None:
        if self.policy:
            self.check_directory(path.parent)
        info = metadata(path)
        if info is not None and self.policy and self.protected_file(path, info):
            raise ValueError(f"文件受保护或无法读取：{path}")
        return None if info is None else list(_file_key(info))

    def directory_id(self, directory: Path):
        return _directory_id(directory)

    def linked(self, info: stat_result) -> bool:
        return stat.S_ISLNK(info.st_mode)

    def protected_file(self, path: Path, info: stat_result) -> bool:
        return self.policy is None or self.policy.protected(path, info)

    def directory_lock(self, folder: Path):
        self.check_folder(folder)
        return _locked_session(folder, self.policy)


class MacOSPreviewPlatform(MacOSPlatform):
    """The preview bundle must never acquire a write session."""

    def directory_lock(self, folder: Path):
        raise PermissionError("此版本仅支持只读预览。")
