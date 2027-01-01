"""Fingerprint ordinary files using the caller's platform policy."""

import hashlib
import os
import re
import stat

from platforms.base import FilePlatform


def check_open_file(stream, expected):
    info = os.fstat(stream.fileno())
    actual = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]
    if not stat.S_ISREG(info.st_mode) or actual != expected:
        raise ValueError("打开的文件与预览身份不符，请重新核查。")


def fingerprint(platform: FilePlatform, path, *, expected=None):
    before = platform.file_info(path)
    if before is None:
        return before
    if expected is not None and before != list(expected[:4]):
        raise ValueError(f"文件已修改、替换或跨卷：{path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        if expected is not None:
            check_open_file(stream, before)
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        if expected is not None:
            check_open_file(stream, before)
    if platform.file_info(path) != before:
        raise ValueError(f"校验期间文件发生变化，请关闭编辑程序后重试：{path}")
    return before + [digest.hexdigest()]


def validate_identity(identity):
    if (not isinstance(identity, list) or len(identity) != 5
            or any(type(v) is not int for v in identity[:4])
            or not 0 <= identity[0] < 2**64 or not 0 <= identity[1] < 2**128
            or not 0 <= identity[2] < 2**63 or not -(2**71) <= identity[3] < 2**71
            or not isinstance(identity[4], str)
            or not re.fullmatch("[0-9a-f]{64}", identity[4])):
        raise ValueError("整理记录中的文件标识或内容摘要无效。")
