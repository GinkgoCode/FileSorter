"""Windows v4 history keys. Importing this module never opens a credential."""

import ctypes as c
import secrets
import sys
from contextlib import contextmanager
from ctypes import wintypes as w


_TARGET = "GinkgoCode.FileSorter.History.v4"
_GENERIC = 1
_LOCAL_MACHINE = 2
_KEY_SIZE = 32
_NOT_FOUND = 1168
_WAIT_ABANDONED = 0x80
_WAIT_TIMEOUT = 0x102


class KeyStoreError(RuntimeError):
    """A credential operation failed. Never include key material in errors."""


class KeyMissing(KeyStoreError):
    """The exact credential was not found."""


class WindowsKeyStore:
    def __init__(self, *, backend=None):
        self._backend = _Win32() if backend is None else backend

    def read(self) -> bytes:
        """Read only. Missing keys must never be regenerated during undo."""
        key = self._backend.read()
        if type(key) is not bytes or len(key) != _KEY_SIZE:
            raise KeyStoreError("本机密钥格式异常，请保留原记录。")
        return key

    def for_new_batch(self, *, allow_create: bool = False) -> bytes:
        """Caller must hold the directory lock and check history before opting in."""
        try:
            return self.read()
        except KeyMissing:
            if allow_create is not True:
                raise

        # CredWriteW is an upsert. All cooperating writers, across directories
        # and sessions, must recheck absence while holding the same user mutex.
        with self._backend.creation_lock():
            try:
                return self.read()
            except KeyMissing:
                pass
            candidate = secrets.token_bytes(_KEY_SIZE)
            self._backend.write(candidate)
            try:
                stored = self.read()
            except KeyMissing:
                raise KeyStoreError("写入后未找到密钥，请停止操作并核查凭据。") from None
            if not secrets.compare_digest(candidate, stored):
                raise KeyStoreError("本机密钥读回不一致，请停止操作并核查凭据。")
            return stored


class _Credential(c.Structure):
    _fields_ = [
        ("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
        ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
        ("CredentialBlobSize", w.DWORD), ("CredentialBlob", c.c_void_p),
        ("Persist", w.DWORD), ("AttributeCount", w.DWORD),
        ("Attributes", c.c_void_p), ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR),
    ]


class _SecurityAttributes(c.Structure):
    _fields_ = [("length", w.DWORD), ("descriptor", c.c_void_p), ("inherit", w.BOOL)]


def _bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = args
    return fn


def _require(ok, action):
    if not ok:
        raise KeyStoreError(f"{action}失败（Windows 错误 {c.get_last_error()}）。")


class _Win32:
    def __init__(self):
        if sys.platform != "win32":
            raise KeyStoreError("Windows 凭据管理器仅在 Windows 上可用。")
        adv = c.WinDLL("advapi32.dll", use_last_error=True)
        kernel = c.WinDLL("kernel32.dll", use_last_error=True)
        ptr, uint, handle = c.c_void_p, w.DWORD, w.HANDLE
        cred = c.POINTER(_Credential)
        self._read = _bind(adv, "CredReadW", w.BOOL, w.LPCWSTR, uint, uint, c.POINTER(cred))
        self._write = _bind(adv, "CredWriteW", w.BOOL, cred, uint)
        self._free = _bind(adv, "CredFree", None, ptr)
        self._process = _bind(kernel, "GetCurrentProcess", handle)
        self._token = _bind(adv, "OpenProcessToken", w.BOOL, handle, uint, c.POINTER(handle))
        self._info = _bind(adv, "GetTokenInformation", w.BOOL, handle, c.c_int, ptr, uint,
                           c.POINTER(uint))
        self._sid = _bind(adv, "ConvertSidToStringSidW", w.BOOL, ptr, c.POINTER(w.LPWSTR))
        self._descriptor = _bind(adv, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                                 w.BOOL, w.LPCWSTR, uint, c.POINTER(ptr), c.POINTER(uint))
        self._local_free = _bind(kernel, "LocalFree", ptr, ptr)
        self._mutex = _bind(kernel, "CreateMutexW", handle, c.POINTER(_SecurityAttributes),
                            w.BOOL, w.LPCWSTR)
        self._wait = _bind(kernel, "WaitForSingleObject", uint, handle, uint)
        self._release = _bind(kernel, "ReleaseMutex", w.BOOL, handle)
        self._close = _bind(kernel, "CloseHandle", w.BOOL, handle)

    def read(self):
        result = c.POINTER(_Credential)()
        if not self._read(_TARGET, _GENERIC, 0, c.byref(result)):
            if c.get_last_error() == _NOT_FOUND:
                raise KeyMissing("未找到本机 v4 密钥，无法认证已有记录。")
            _require(False, "读取本机密钥")
        if not result:
            raise KeyStoreError("系统未返回有效凭据。")
        try:
            item = result.contents
            if (item.Type != _GENERIC or item.TargetName != _TARGET
                    or item.Persist != _LOCAL_MACHINE or item.CredentialBlobSize != _KEY_SIZE
                    or not item.CredentialBlob):
                raise KeyStoreError("凭据名称、类型、存储范围或长度异常。")
            try:
                return c.string_at(item.CredentialBlob, _KEY_SIZE)
            finally:
                c.memset(item.CredentialBlob, 0, _KEY_SIZE)
        finally:
            self._free(result)

    def write(self, key):
        if type(key) is not bytes or len(key) != _KEY_SIZE:
            raise KeyStoreError("拒绝写入无效密钥。")
        buf = c.create_string_buffer(key, _KEY_SIZE)
        try:
            item = _Credential(Type=_GENERIC, TargetName=_TARGET, Persist=_LOCAL_MACHINE,
                               CredentialBlobSize=_KEY_SIZE, CredentialBlob=c.addressof(buf))
            _require(self._write(c.byref(item), 0), "保存本机密钥")
        finally:
            c.memset(buf, 0, _KEY_SIZE)

    def _user_sid(self):
        token = w.HANDLE()
        _require(self._token(self._process(), 0x0008, c.byref(token)), "打开用户令牌")
        try:
            size = w.DWORD()
            # TokenUser starts with SID_AND_ATTRIBUTES, whose first member is PSID.
            self._info(token, 1, None, 0, c.byref(size))
            if c.get_last_error() != 122 or not c.sizeof(c.c_void_p) <= size.value <= 65536:
                raise KeyStoreError("无法确定用户标识长度。")
            data = c.create_string_buffer(size.value)
            _require(self._info(token, 1, data, len(data), c.byref(size)), "读取用户令牌")
            text = w.LPWSTR()
            _require(self._sid(c.c_void_p.from_buffer(data), c.byref(text)), "读取用户标识")
            try:
                return text.value
            finally:
                self._local_free(text)
        finally:
            self._close(token)

    @contextmanager
    def creation_lock(self):
        sid = self._user_sid()
        descriptor = c.c_void_p()
        _require(self._descriptor(f"D:P(A;;GA;;;{sid})", 1, c.byref(descriptor), None),
                 "设置密钥创建锁权限")
        try:
            attrs = _SecurityAttributes(c.sizeof(_SecurityAttributes), descriptor, False)
            handle = self._mutex(c.byref(attrs), False, f"Global\\{_TARGET}.{sid}")
            _require(handle, "打开密钥创建锁")
        finally:
            self._local_free(descriptor)
        try:
            status = self._wait(handle, 5000)
            if status == _WAIT_TIMEOUT:
                raise KeyStoreError("等待密钥创建锁超时，请稍后重试。")
            _require(status in (0, _WAIT_ABANDONED), "等待密钥创建锁")
            try:
                if status == _WAIT_ABANDONED:
                    raise KeyStoreError("上次密钥创建异常中断，请重新核查凭据。")
                yield
            finally:
                _require(self._release(handle), "释放密钥创建锁")
        finally:
            self._close(handle)
