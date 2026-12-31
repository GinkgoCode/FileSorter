"""Read-only classification and destination planning."""

import stat

from platforms.base import FilePlatform, metadata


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


def check_count(count):
    if not 1 <= count <= MAX_RECORD_FILES:
        raise ValueError(f"整理记录必须包含 1 至 {MAX_RECORD_FILES} 个文件，请分批整理。")


def category(path):
    return CATEGORIES.get(path.suffix.lower(), "其他")


def snapshot(platform: FilePlatform, folder, rows):
    paths = {folder, folder / ".filesorter"}
    paths.update(p.parent for pair in rows for p in pair)
    return {p: platform.directory_id(p) for p in paths}


def preview(platform: FilePlatform, folder, exclude=()):
    platform.check_folder(folder)
    scripts = set(exclude)
    reserved = set()
    for item in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
        info = item.lstat()
        if (platform.linked(info) or not stat.S_ISREG(info.st_mode) or item in scripts
                or platform.protected_file(item, info)):
            continue
        directory = folder / category(item)
        platform.check_directory(directory)
        target = directory / item.name
        number = 1
        while target in reserved or metadata(target) is not None:
            target = directory / f"{item.stem} ({number}){item.suffix}"
            number += 1
        reserved.add(target)
        check_count(len(reserved))
        yield item, target
