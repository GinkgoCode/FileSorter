"""Per-user macOS history key. Independent of signing and the Keychain."""

import ctypes
import errno
import hashlib
import os
import secrets
import stat
from contextlib import ExitStack
from functools import cache

from .macos import _directory_key, _file_key, _rename_exclusive
from .macos_keys import KeyMissing, KeyStoreError
from .macos_policy import MacOSPolicy


_DIR = "FileSorter"
_NAME = "history.key"
_SIZE = 32
_HEADER = b"FileSorter/key/v1\0"
_FILE_SIZE = len(_HEADER) + _SIZE + hashlib.sha256().digest_size
_RESTORE = "请保留整理记录，核对 Mac 用户账户，并从可信备份恢复原密钥。"


def _encode(key):
    # Detect accidental corruption even before there is history to authenticate.
    # This checksum cannot protect against another process with the same UID.
    body = _HEADER + key
    return body + hashlib.sha256(body).digest()


@cache
def _acl_api():
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    ptr = ctypes.c_void_p
    lib.acl_get_fd.argtypes = (ctypes.c_int,)
    lib.acl_get_fd.restype = ptr
    lib.acl_get_entry.argtypes = (ptr, ctypes.c_int, ctypes.POINTER(ptr))
    lib.acl_get_tag_type.argtypes = (ptr, ctypes.POINTER(ctypes.c_int))
    lib.acl_free.argtypes = (ptr,)
    return lib


def _check_acl(fd):
    # Darwin permits deny-delete entries on standard user directories.
    lib = _acl_api()
    ctypes.set_errno(0)
    acl = lib.acl_get_fd(fd)
    if not acl:
        if ctypes.get_errno() == errno.ENOENT:
            return
        raise KeyStoreError("无法检查本机密钥的访问权限。")
    try:
        entry = ctypes.c_void_p()
        tag = ctypes.c_int()
        cursor = 0  # ACL_FIRST_ENTRY
        while True:
            ctypes.set_errno(0)
            if lib.acl_get_entry(acl, cursor, ctypes.byref(entry)) != 0:
                if ctypes.get_errno() == errno.EINVAL:  # Darwin end of list
                    return
                raise KeyStoreError("无法读取本机密钥的访问权限。")
            if lib.acl_get_tag_type(entry, ctypes.byref(tag)) or tag.value != 2:
                raise KeyStoreError("本机密钥或上级目录存在额外授权。")
            cursor = -1  # ACL_NEXT_ENTRY
    finally:
        lib.acl_free(acl)


def _directory(stack, parent, name, uid, *, private=False):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    mode = stat.S_IMODE(info.st_mode)
    if info.st_uid != uid or mode & 0o022 or (private and mode != 0o700):
        raise KeyStoreError("本机密钥目录归属或权限异常。")
    _check_acl(fd)
    stack.callback(_verify_directory, parent, name, _directory_key(info))
    return fd


def _verify_directory(parent, name, identity):
    if _directory_key(os.stat(name, dir_fd=parent, follow_symlinks=False)) != identity:
        raise KeyStoreError("本机密钥目录已变化。")


def _validate(info, uid, size):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise KeyStoreError("密钥必须是独立的普通文件，不能使用链接。")
    if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o600:
        raise KeyStoreError("密钥文件应归当前用户所有，且仅允许本人读写。")
    if info.st_size != size:
        raise KeyStoreError("密钥文件长度异常。" + _RESTORE)
    return _file_key(info)


def _read(folder, uid):
    before = _validate(os.stat(_NAME, dir_fd=folder, follow_symlinks=False), uid, _FILE_SIZE)
    fd = os.open(_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        if _validate(os.fstat(fd), uid, _FILE_SIZE) != before:
            raise KeyStoreError("本机密钥已变化。")
        _check_acl(fd)
        data = os.read(fd, _FILE_SIZE + 1)
        after = os.stat(_NAME, dir_fd=folder, follow_symlinks=False)
        if (len(data) != _FILE_SIZE or _validate(os.fstat(fd), uid, _FILE_SIZE) != before
                or _validate(after, uid, _FILE_SIZE) != before):
            raise KeyStoreError("本机密钥读取不完整或已变化。")
        key = data[len(_HEADER):len(_HEADER) + _SIZE]
        if not secrets.compare_digest(data, _encode(key)):
            raise KeyStoreError("密钥文件格式或校验值异常。" + _RESTORE)
        return key
    finally:
        os.close(fd)


def _initialize(folder, uid):
    # Only the creator of the private directory can initialize it. Leave an
    # interrupted initialization intact for diagnosis, never replace a key.
    stage = ".history.key.new"
    fd = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=folder)
    try:
        _validate(os.fstat(fd), uid, 0)
        _check_acl(fd)
        candidate = secrets.token_bytes(_SIZE)
        if os.write(fd, _encode(candidate)) != _FILE_SIZE:
            raise KeyStoreError("本机密钥写入不完整。")
        os.fsync(fd)
        expected = _validate(os.fstat(fd), uid, _FILE_SIZE)
        _rename_exclusive(folder, stage, folder, _NAME, expected=expected)
        os.fsync(folder)
    finally:
        os.close(fd)
    stored = _read(folder, uid)
    if not secrets.compare_digest(candidate, stored):
        raise KeyStoreError("本机密钥读回不一致。")
    return stored


class MacOSLocalKeyStore:
    def __init__(self):
        self._fingerprint = None
        self._seen_storage = False

    def read(self) -> bytes:
        return self.for_new_batch()

    def for_new_batch(self, *, allow_create: bool = False) -> bytes:
        """Opt in only after confirming a new batch with no existing history."""
        key = self._load(allow_create is True and not self._seen_storage)
        fingerprint = hashlib.sha256(key).digest()
        if self._fingerprint is not None and not secrets.compare_digest(
                self._fingerprint, fingerprint):
            raise KeyStoreError("本次运行期间密钥已被替换。" + _RESTORE)
        self._fingerprint = fingerprint
        return key

    def _load(self, allow_create):
        try:
            home = MacOSPolicy.native().home
            uid = os.getuid()
            if not uid or uid != os.geteuid():
                raise KeyStoreError("请使用普通用户身份运行。")
            with ExitStack() as stack:
                users = _directory(stack, None, "/Users", 0)
                user = _directory(stack, users, home.name, uid)
                library = _directory(stack, user, "Library", uid)
                support = _directory(stack, library, "Application Support", uid)
                try:
                    folder = _directory(stack, support, _DIR, uid, private=True)
                except FileNotFoundError:
                    if not allow_create:
                        self._seen_storage = True
                        raise KeyMissing("未找到本机密钥目录。" + _RESTORE) from None
                    os.mkdir(_DIR, 0o700, dir_fd=support)
                    self._seen_storage = True
                    folder = _directory(stack, support, _DIR, uid, private=True)
                    stored = _initialize(folder, uid)
                    os.fsync(support)
                    return stored
                self._seen_storage = True
                try:
                    return _read(folder, uid)
                except FileNotFoundError:
                    raise KeyMissing("已有密钥目录中缺少密钥，无法自动重建。" + _RESTORE) from None
        except KeyStoreError:
            raise
        except PermissionError:
            raise KeyStoreError("无法访问本机密钥，请核对当前账户及密钥目录的读写权限。") from None
        except FileExistsError:
            raise KeyStoreError("密钥初始化发生冲突，已停止。请核对其他 FileSorter 窗口的操作。") from None
        except (OSError, ValueError, RuntimeError, AttributeError, KeyError, ctypes.ArgumentError):
            raise KeyStoreError("无法安全访问本机密钥，请保留原记录。") from None
