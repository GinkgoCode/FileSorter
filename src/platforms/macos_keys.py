"""Local v4 keys for a signed macOS app. No Keychain access at import time.

The Mac build needs pyobjc-framework-Security, pyobjc-framework-Cocoa and
pyobjc-framework-LocalAuthentication. Never silently use the login keychain.
"""

import re
import secrets
import sys
from contextlib import contextmanager


_SERVICE = "GinkgoCode.FileSorter.History"
_ACCOUNT = "v4"
_SIZE = 32


class KeyStoreError(RuntimeError):
    """Do not include native error objects, queries or key data in messages."""


class KeyMissing(KeyStoreError):
    """Only a successful access preflight followed by item-not-found qualifies."""


class MacOSKeyStore:
    def __init__(self, *, team_id: str, access_group: str, backend=None):
        # These values must come from the signed build, never from a history file.
        if (not isinstance(team_id, str) or not re.fullmatch(r"[A-Z0-9]{10}", team_id)
                or not isinstance(access_group, str)
                or not re.fullmatch(re.escape(team_id) + r"\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*",
                                    access_group)):
            raise KeyStoreError("未配置有效的签名团队或钥匙串访问组。")
        self._team = team_id
        self._group = access_group
        self._backend = _Security() if backend is None else backend

    def read(self) -> bytes:
        self._backend.authorize(self._team, self._group)
        key = self._backend.read(self._group)
        if type(key) is not bytes or len(key) != _SIZE:
            raise KeyStoreError("钥匙串密钥格式异常，请保留原记录。")
        return key

    def for_new_batch(self, *, allow_create: bool = False) -> bytes:
        """Only opt in after confirming a new batch and checking existing history."""
        try:
            return self.read()
        except KeyMissing:
            if allow_create is not True:
                raise
        candidate = secrets.token_bytes(_SIZE)
        self._backend.authorize(self._team, self._group)
        created = self._backend.add(self._group, candidate)
        # A concurrent SecItemAdd winner owns the item. Never update or delete it.
        try:
            stored = self.read()
        except KeyMissing:
            raise KeyStoreError("无法读回钥匙串密钥，请停止操作并核查授权。") from None
        if created and not secrets.compare_digest(stored, candidate):
            raise KeyStoreError("钥匙串密钥读回不一致，请停止操作。")
        return stored


@contextmanager
def _native_errors():
    try:
        yield
    except KeyStoreError:
        raise
    except Exception:
        # Bridge exceptions can include an entire NSDictionary, including kSecValueData.
        raise KeyStoreError("无法调用 macOS 安全接口，请检查应用签名、授权及运行环境。") from None


class _Security:
    """PyObjC bridge. Only exact queries and add-if-absent operations are exposed."""

    def __init__(self):
        if sys.platform != "darwin":
            raise KeyStoreError("此钥匙串接口仅支持 macOS。")
        with _native_errors():
            import Security
            from Foundation import NSData
            from LocalAuthentication import LAContext

            self.s = Security
            self.data = NSData
            self.context = LAContext

    def authorize(self, team, group):
        with _native_errors():
            s = self.s
            status, code = s.SecCodeCopySelf(0, None)
            if status or not code or s.SecCodeCheckValidity(code, 0, None):
                raise KeyStoreError("无法验证当前应用的代码签名。")
            status, static = s.SecCodeCopyStaticCode(code, 0, None)
            if status or not static:
                raise KeyStoreError("无法读取应用签名。")
            status, info = s.SecCodeCopySigningInformation(static, s.kSecCSSigningInformation, None)
            if status or not info or info.get(s.kSecCodeInfoTeamIdentifier) != team:
                raise KeyStoreError("签名团队不匹配，已停止访问钥匙串。")
            entitlements = info.get(s.kSecCodeInfoEntitlementsDict) or {}
            groups = entitlements.get("keychain-access-groups", ())
            if isinstance(groups, (str, bytes)) or hasattr(groups, "keys") or group not in groups:
                raise KeyStoreError("应用缺少指定钥匙串访问组授权。")

    def _query(self, group):
        s = self.s
        context = self.context.alloc().init()
        context.setInteractionNotAllowed_(True)
        return {
            s.kSecClass: s.kSecClassGenericPassword,
            s.kSecAttrService: _SERVICE,
            s.kSecAttrAccount: _ACCOUNT,
            s.kSecAttrAccessGroup: group,
            s.kSecUseDataProtectionKeychain: True,
            s.kSecAttrSynchronizable: False,
            s.kSecUseAuthenticationContext: context,
        }

    def _check(self, status):
        if status == 0:
            return
        messages = {
            -25308: "钥匙串已锁定或需要用户交互，请解锁后重试。",
            -25293: "钥匙串认证失败，请检查访问权限。",
            -128: "已取消钥匙串操作。",
            -34018: "应用缺少钥匙串授权，请检查签名。",
        }
        raise KeyStoreError(messages.get(status, "钥匙串操作失败，请保留原记录。"))

    def read(self, group):
        with _native_errors():
            s = self.s
            query = self._query(group)
            query.update({s.kSecReturnData: True, s.kSecReturnAttributes: True,
                          s.kSecMatchLimit: s.kSecMatchLimitOne})
            status, item = s.SecItemCopyMatching(query, None)
            if status == s.errSecItemNotFound:
                raise KeyMissing("未找到本机 v4 密钥，无法认证已有记录。")
            self._check(status)
            if (item.get(s.kSecAttrService) != _SERVICE or item.get(s.kSecAttrAccount) != _ACCOUNT
                    or item.get(s.kSecAttrAccessGroup) != group
                    or item.get(s.kSecAttrAccessible) != s.kSecAttrAccessibleWhenUnlockedThisDeviceOnly
                    or item.get(s.kSecAttrSynchronizable) != False):
                raise KeyStoreError("钥匙串条目的归属或保护范围异常。")
            data = item.get(s.kSecValueData)
            if not isinstance(data, (bytes, self.data)) or len(data) != _SIZE:
                raise KeyStoreError("钥匙串密钥格式异常。")
            return bytes(data)

    def add(self, group, key):
        if type(key) is not bytes or len(key) != _SIZE:
            raise KeyStoreError("拒绝保存无效密钥。")
        with _native_errors():
            s = self.s
            query = self._query(group)
            query[s.kSecAttrAccessible] = s.kSecAttrAccessibleWhenUnlockedThisDeviceOnly
            query[s.kSecValueData] = self.data.dataWithBytes_length_(key, len(key))
            status, _ = s.SecItemAdd(query, None)
            if status == s.errSecDuplicateItem:
                return False
            self._check(status)
            return True
