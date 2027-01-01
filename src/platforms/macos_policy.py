"""Read-only checks for local macOS folders. No implicit permissions or downloads."""

import os
from pathlib import Path, PurePosixPath
import stat
import sys
import unicodedata

from .base import metadata


# Darwin bsd/sys/stat.h. Use Darwin values even when testing on another host.
_HIDDEN = 0x00008000
_DATALESS = 0x40000000
_LOCKED = 0x00000002 | 0x00000004 | 0x00020000 | 0x00040000
_SYSTEM = 0x80 | 0x00080000 | 0x00100000 | 0x00800000  # vault, restricted, nounlink, firmlink
_PACKAGES = (".app", ".bundle", ".framework", ".plugin", ".kext", ".pkg",
             ".photoslibrary", ".photolibrary", ".musiclibrary", ".xcodeproj",
             ".xcworkspace", ".rtfd", ".pages", ".numbers", ".key", ".sparsebundle")
_CLOUD = ("icloud drive", "dropbox", "onedrive", "google drive", "box sync",
          "box drive", "creative cloud files", "synologydrive")
_BLOCKED = {"library", "applications", "system", "cloudstorage", "mobile documents",
            "icloud~com~apple~clouddocs", "com~apple~clouddocs"}


def _name(value):
    return unicodedata.normalize("NFC", value.casefold())


def _unsafe_component(name):
    key = _name(name).rstrip(" ")
    return (not key or key.startswith(".") or key in _BLOCKED or key.endswith(_PACKAGES)
            or any(key == provider or key.startswith((provider + " ", provider + "-"))
                   for provider in _CLOUD)
            or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in name))


def _verify_item(path, expected):
    # FileManager can also return False for a nonexistent item.
    current = metadata(path)
    if (current is None or not expected.st_ino or not os.path.samestat(current, expected)
            or current.st_mode != expected.st_mode or current.st_flags != expected.st_flags
            or current.st_nlink != expected.st_nlink):
        raise ValueError


def _native_flags(path, directory, info):
    """Fetch fresh NSURL resource values. Missing metadata is not a local-file verdict."""
    # Only fixed labels may reach public CI tracebacks. Foundation errors can contain URLs.
    kind = "directory" if directory else "file"
    reason = "foundation-init"
    try:
        import Foundation as ns
        keys = {
            "hidden": ns.NSURLIsHiddenKey,
            "cloud": ns.NSURLIsUbiquitousItemKey,
            "local": ns.NSURLVolumeIsLocalKey,
            "readonly": ns.NSURLVolumeIsReadOnlyKey,
            "special": ns.NSURLIsPackageKey if directory else ns.NSURLIsAliasFileKey,
        }
        reason = "url-create"
        url = ns.NSURL.fileURLWithPath_isDirectory_(str(path), directory)
        reason = "resource-call"
        values, error = url.resourceValuesForKeys_error_(list(keys.values()), None)
        if error is not None:
            reason = "resource-error"
            raise ValueError
        if values is None:
            reason = "no-values"
            raise ValueError
        result = {}
        for name, key in keys.items():
            reason = f"{name}:lookup"
            value = values.get(key)
            if value is None:
                if name == "cloud" and key not in values:
                    continue
                reason = f"{name}:null" if key in values else f"{name}:missing"
                raise ValueError
            reason = f"{name}:invalid"
            if value not in (0, 1):
                raise ValueError
            result[name] = bool(value)
        if "cloud" not in result:
            reason = "cloud:identity"
            _verify_item(path, info)
            reason = "cloud:query"
            cloud = ns.NSFileManager.defaultManager().isUbiquitousItemAtURL_(url)
            if not isinstance(cloud, bool):
                reason = "cloud:unknown"
                raise ValueError
            reason = "cloud:identity"
            _verify_item(path, info)
            result["cloud"] = cloud
        return result
    except Exception:
        raise ValueError(f"无法核实本地、隐藏或云同步状态，已停止操作 [macOS {kind} {reason}]") from None


def _require_access(path, mode):
    if not os.access(path, mode):
        action = "写入" if mode & os.W_OK else "读取"
        raise PermissionError(f"无法{action}所选位置。请核对文件夹权限或改选本地普通文件夹：{path}")


class MacOSPolicy:
    def __init__(self, home):
        if home.parent != PurePosixPath("/Users") or _unsafe_component(home.name):
            raise ValueError("暂只支持 /Users 下当前用户的本地主目录。")
        self.home = home

    @classmethod
    def native(cls):
        if sys.platform != "darwin":
            raise RuntimeError("仅在 macOS 上启用目录检查。")
        import pwd
        return cls(Path(pwd.getpwuid(os.getuid()).pw_dir))

    def check(self, path, *, root=False, write=False):
        """Validate components before following children. Only a final child may be missing."""
        if not path.is_absolute() or not path.is_relative_to(self.home) or path == self.home:
            raise ValueError("请选择主目录下的本地普通文件夹，不能选择主目录本身或系统位置。")
        parts = path.relative_to(self.home).parts
        history = not root and len(parts) > 1 and parts[-1] == ".filesorter"
        if any(_unsafe_component(part) for part in (parts[:-1] if history else parts)):
            raise ValueError("不能整理隐藏、系统、应用包或云同步目录。")
        users = metadata(self.home.parent)
        if users is None or not stat.S_ISDIR(users.st_mode):
            raise ValueError("用户目录缺失或经过链接。")
        device = None
        current = self.home
        for index in range(len(parts) + 1):
            if index:
                current = current / parts[index - 1]
            final = current == path
            info = metadata(current)
            if info is None and final and not root and len(parts) > 1:
                return
            if (info is None or not stat.S_ISDIR(info.st_mode) or not info.st_ino
                    or info.st_flags & (_LOCKED | _DATALESS | _SYSTEM | _HIDDEN)):
                raise ValueError(f"目录缺失、被锁定、经过链接或受保护：{current}")
            if device is None:
                device = info.st_dev
            if info.st_dev != device:
                raise ValueError("不支持跨卷目录。")
            flags = _native_flags(current, True, info)
            if (not flags["local"] or flags["cloud"] or flags["special"]
                    or (flags["hidden"] and not (final and history))):
                raise ValueError(f"无法使用隐藏、云端、网络目录或文件包：{current}")
            mode = os.X_OK
            if final:
                mode |= os.R_OK
                if write:
                    if flags["readonly"]:
                        raise PermissionError("所选位置位于只读卷，无法写入。")
                    mode |= os.W_OK
            _require_access(current, mode)

    def protected(self, path, info):
        if (not stat.S_ISREG(info.st_mode) or not info.st_ino or info.st_nlink != 1
                or info.st_flags & (_HIDDEN | _LOCKED | _DATALESS | _SYSTEM)
                or path.name.startswith(".") or _name(path.name).endswith((".icloud", ".app"))
                or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in path.name)):
            return True
        flags = _native_flags(path, False, info)
        return (not flags["local"] or flags["hidden"] or flags["special"] or flags["cloud"]
                or not os.access(path, os.R_OK))
