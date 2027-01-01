"""Validate v4 names as data, without resolving or opening recorded paths."""

import re
import unicodedata
from pathlib import PurePosixPath

from .history import safe_name


# Freeze the classification used by v4. New organizer rules must not reinterpret old batches.
_GROUPS = {
    "图片": "jpg jpeg png gif bmp webp svg tif tiff heic avif",
    "文档": "pdf txt md doc docx xls xlsx csv ppt pptx rtf odt ods odp",
    "视频": "mp4 mkv mov avi webm wmv m4v flv mpg mpeg",
    "音频": "mp3 wav flac aac m4a ogg opus wma",
    "压缩包": "zip rar 7z tar gz bz2 xz tgz zst",
}
_CATEGORIES = {"." + ext: group for group, names in _GROUPS.items() for ext in names.split()}


def _check_name(name, platform):
    if (not name or len(name) > 255 or name.startswith(".") or "/" in name
            or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", name)):
        raise ValueError("v4 路径段无效、隐藏或过长。")
    if platform == "windows":
        safe_name(name)
    elif platform != "macos":
        raise ValueError("v4 平台标识无效。")


def name_key(name):
    # Compare conservatively even on case-sensitive volumes. Never rewrite stored names.
    decomposed = unicodedata.normalize("NFD", name)
    return unicodedata.normalize("NFD", decomposed.casefold())


def validate_paths(platform, entries):
    """Check a complete structurally parsed batch. This does not authorize I/O."""
    originals, destinations, directories = set(), set(), set()
    for entry in entries:
        original, = entry.original
        group, renamed = entry.destination
        for name in (original, group, renamed):
            _check_name(name, platform)

        # Slash is already forbidden. A backslash on macOS is a literal character,
        # even when this record is inspected by a Windows build.
        path = PurePosixPath(original)
        if group != _CATEGORIES.get(path.suffix.lower(), "其他"):
            raise ValueError("v4 分类目录与原文件扩展名不符。")
        if renamed != original:
            candidate = PurePosixPath(renamed)
            if (candidate.suffix != path.suffix or not candidate.stem.startswith(path.stem)
                    or not re.fullmatch(r" \([1-9][0-9]*\)", candidate.stem[len(path.stem):])):
                raise ValueError("v4 目标文件名与原名或重名编号规则不符。")

        src = name_key(original)
        dst = (name_key(group), name_key(renamed))
        if src in originals or dst in destinations:
            raise ValueError("v4 记录中存在重复或等价路径。")
        originals.add(src)
        destinations.add(dst)
        directories.add(dst[0])
    if originals & directories:
        raise ValueError("v4 原文件与分类目录路径冲突。")
