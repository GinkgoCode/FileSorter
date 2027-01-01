"""Versioned history reads and Windows v3 writes. Validate before following paths."""

import hashlib
import json
import ntpath
import os
import re
import sys
import time
from pathlib import PurePosixPath, PureWindowsPath

from platforms.base import FilePlatform
from . import integrity
from .organizer import category, check_count


MAX_RECORD_BYTES = 4 * 1024 * 1024
LEGACY_NOTICE = "Windows 旧记录无法验证来源，请仅恢复自己信任的原目录。"
_BATCH_NAME = re.compile(r"batch-([0-9]{20})(-partial|\.v4)?\.(json|pending|restoring)")


def batch_name(path):
    match = _BATCH_NAME.fullmatch(path.name)
    if not match:
        raise ValueError("整理记录文件名或状态异常，请保留原记录。")
    return int(match[1]), match[2]


def plan_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def plan_checksum(batch_id, entries):
    # Detect accidental damage. A local checksum does not authenticate the author.
    return hashlib.sha256(plan_bytes([3, batch_id, entries])).hexdigest()


def check_size(size):
    if size > MAX_RECORD_BYTES:
        raise ValueError(f"整理记录超过 {MAX_RECORD_BYTES // (1024 * 1024)} MiB 上限。"
                         "新整理请分批进行，已有记录请保留原件，切勿删减。")


def save_plan(path, entries, guard):
    check_count(len(entries))
    batch_id = path.stem.removesuffix("-partial")
    checksum = plan_checksum(batch_id, entries)
    raw = plan_bytes({"version": 3, "files": entries, "checksum": checksum})
    check_size(len(raw))
    pending = path.with_suffix(".tmp")
    with pending.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    guard.publish_record(pending, path)


def record(platform: FilePlatform, folder, rows, guard, expected=None, progress=None):
    if platform.history_platform != "windows":
        raise ValueError("仅 Windows 可以创建 v3 整理记录。")
    check_count(len(rows))
    platform.check_folder(folder)
    history = folder / ".filesorter"
    platform.check_directory(history)
    entries = []
    for index, (source, target) in enumerate(rows):
        if progress:
            progress(index, source.name)
        identity = integrity.fingerprint(platform, source)
        if identity is None:
            raise ValueError(f"文件已消失：{source}")
        if expected is not None and identity != expected[index]:
            raise ValueError(f"文件已变化，请重新预览：{source}")
        entry = [source.name, str(PureWindowsPath(*target.relative_to(folder).parts)), identity]
        validate_entry(folder, entry)
        entries.append(entry)
    # Persist the plan before the first rename so partial runs can be reversed.
    guard.verify(folder)
    guard.ensure(history)
    platform.check_directory(history)
    path = history / f"batch-{time.time_ns():020d}.pending"
    save_plan(path, entries, guard)
    if sys.stdout is not None:
        print(f"本次整理记录：{path}")
    return path, entries


def safe_name(name):
    """Legacy records always use Windows filename rules, even on other hosts."""
    if (not isinstance(name, str) or not name or name.startswith(".")
            or re.search(r'[\x00-\x1f\ud800-\udfff<>:"/\\|?*]', name)
            or len(name.encode("utf-16-le")) > 510 or name != PureWindowsPath(name).name
            or name.endswith((" ", ".")) or ":" in name
            or ntpath.isreserved(name)):
        raise ValueError("记录中的文件名无效，已停止撤销。")
    return name


def validate_entry(folder, entry):
    if not isinstance(entry, list) or len(entry) != 3:
        raise ValueError("整理记录损坏，文件条目无效。")
    original, renamed, identity = entry
    target = folder / safe_name(original)
    parts = renamed.split("\\") if isinstance(renamed, str) else []
    if len(parts) != 2 or parts[0] != category(target):
        raise ValueError("整理记录中的分类路径无效，已停止操作。")
    name = safe_name(parts[1])
    numbered = re.escape(target.stem) + r" \([1-9][0-9]*\)" + re.escape(target.suffix)
    if name != original and not re.fullmatch(numbered, name):
        raise ValueError("整理记录中的文件名与原名不匹配。")
    integrity.validate_identity(identity)
    return folder / parts[0] / name, target, identity


def read_record(platform: FilePlatform, path, *, device=None):
    before = platform.file_info(path)
    if before is None:
        raise ValueError("找不到整理记录。")
    check_size(before[2])
    if device is not None and (before[0] != device or not before[1]):
        raise ValueError("记录跨卷或文件身份无效。")
    with path.open("rb") as stream:
        if device is not None:
            integrity.check_open_file(stream, before)
        raw = stream.read(MAX_RECORD_BYTES + 1)
        if device is not None:
            integrity.check_open_file(stream, before)
    check_size(len(raw))
    if len(raw) != before[2] or platform.file_info(path) != before:
        raise ValueError("读取期间整理记录发生变化，请重新预览。")
    return raw


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("记录中存在重复字段。")
    return fields


def v4_rows(folder, plan):
    path_type = PureWindowsPath if plan.platform == "windows" else PurePosixPath
    if not isinstance(folder, path_type):
        raise ValueError("记录与当前文件系统的路径规则不匹配。")
    return [(folder.joinpath(*entry.destination), folder.joinpath(*entry.original),
             entry.identity) for entry in plan.files]


def check_previous_record(platform: FilePlatform, folder, latest):
    """Validate legacy metadata before sorting, without inspecting previously sorted files."""
    try:
        _, digest = load_plan(platform, folder, latest)
    except (ValueError, OSError) as exc:
        raise ValueError(f"无法验证上次整理记录，已暂停新整理。{exc}\n"
                         "请保留文件和 .filesorter 记录，核对独立备份。请勿手改记录。") from exc
    return digest


def load_plan(platform: FilePlatform, folder, latest, *, store=None):
    """Only explicitly configured readers may authenticate v4. Never retry as legacy."""
    _, marker = batch_name(latest)
    raw = read_record(platform, latest)
    if marker == ".v4":
        if store is None:
            raise ValueError("检测到 v4 记录，当前版本尚未开放 v4 恢复。请保留原记录。")
        from .auth_v4 import verify

        plan = verify(raw, filename=latest.name, platform=platform.history_platform,
                      root=platform.directory_id(folder), store=store)
        validated = [(src, dst, list(identity)) for src, dst, identity in v4_rows(folder, plan)]
        return validated, plan.raw_digest

    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"整理记录损坏或格式异常，已停止操作：{latest.name}") from exc
    if not isinstance(data, dict) or type(data.get("version")) is not int:
        raise ValueError(f"无法识别整理记录：{latest}")
    if data["version"] == 4:
        raise ValueError("v4 记录缺少匹配的 .v4 文件名标记，已停止操作。")
    if data["version"] not in (1, 2, 3) or not isinstance(data.get("files"), list):
        raise ValueError(f"无法识别整理记录：{latest}")
    if data["version"] == 1:
        raise ValueError("旧版记录（v1）缺少文件内容摘要，已停止自动撤销。"
                         "请保留原记录，对照备份人工核查文件内容和位置。")
    if platform.history_platform != "windows":
        raise ValueError("此旧版记录仅允许在原 Windows 环境中撤销。")
    if marker == "-partial" and data["version"] != 2:
        raise ValueError("旧版部分整理记录与版本不匹配。")
    check_count(len(data["files"]))
    fields = {"version", "files", "checksum"} if data["version"] == 3 else {"version", "files"}
    if set(data) != fields:
        raise ValueError("整理记录字段缺失或多余。")
    sources, targets = set(), set()
    validated = []
    for entry in data["files"]:
        source, target, identity = validate_entry(folder, entry)
        if source in sources or target in targets:
            raise ValueError(f"记录中存在重复路径：{latest}")
        sources.add(source)
        targets.add(target)
        validated.append((source, target, identity))
    if data["version"] == 3 and data["checksum"] != plan_checksum(latest.stem, data["files"]):
        raise ValueError("整理记录完整性校验失败，请保留原记录并核查备份。")
    return validated, hashlib.sha256(raw).digest()
