"""File system adapters. Native libraries belong in the individual adapters."""

import sys

from .base import FilePlatform


def current_platform() -> FilePlatform:
    if sys.platform == "win32":
        from .windows import WindowsPlatform

        return WindowsPlatform()
    if sys.platform == "darwin":
        from .macos import MacOSPlatform

        return MacOSPlatform()
    raise RuntimeError(f"FileSorter 暂不支持此平台：{sys.platform}")
