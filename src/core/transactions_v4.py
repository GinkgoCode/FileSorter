"""Internal v4 operations. Callers supply a confirmed snapshot and initialized key reader."""

import os
import re
import time

from platforms.base import MoveUncertain, metadata
from . import auth_v4, history, integrity, recovery_v4


_NAME = re.compile(r"batch-([0-9]{20})(\.v4|-partial)?\.(\w+)(\.stage)?")


def _scan(logs):
    """An active plan wins. An undone plan prevents cascading to earlier batches."""
    records, receipts = {}, set()
    active = None
    maximum = -1
    for path in logs.iterdir():
        if not path.name.casefold().startswith("batch-"):
            continue
        match = _NAME.fullmatch(path.name)
        if not match:
            raise ValueError("记录文件名异常，请核查历史目录。")
        number, marker, state, stage = match.groups()
        number = int(number)
        maximum = max(maximum, number)
        if stage:
            if marker != ".v4" or state not in ("pending", "prefix"):
                raise ValueError("临时记录名称异常。")
            continue
        if marker != ".v4" and state in ("tmp", "stage", "interrupted"):
            continue
        if marker == ".v4" and state == "prefix":
            receipts.add(number)
            continue
        if state not in ("json", "pending", "restoring", "failed") and not (
                marker == ".v4" and state == "undone"):
            raise ValueError("未知的整理记录状态。")
        if number in records:
            raise ValueError("同一批次存在多份记录。")
        records[number] = path
        if state in ("pending", "restoring"):
            if active is not None:
                raise ValueError("存在多个未完成批次。")
            active = path
    for number in receipts:
        path = records.get(number)
        if not path or not path.name.endswith((".v4.pending", ".v4.restoring", ".v4.undone")):
            raise ValueError("中断凭据缺少匹配的批次。")
    latest = max((n for n, p in records.items() if p.suffix != ".failed"), default=None)
    return active or records.get(latest), maximum


def selected_record(platform, folder):
    platform.check_folder(folder)
    logs = folder / ".filesorter"
    platform.check_directory(logs)
    if metadata(logs) is None:
        return None
    path, _ = _scan(logs)
    if not path or path.suffix == ".undone":
        return None
    if history.batch_name(path)[1] != ".v4":
        raise ValueError("该批次需要使用 Windows 旧记录恢复流程。")
    return path


def review(platform, folder, *, store):
    path = selected_record(platform, folder)
    return recovery_v4.preview(platform, folder, path.name, store=store) if path else None


def completed_digest(platform, folder, path, store):
    """Check the prior record before sorting. Only undo requires unchanged prior files."""
    root = platform.directory_id(folder)
    logs = platform.directory_id(path.parent)
    if not root or not logs or logs[0] != root[0]:
        raise ValueError("无法确认整理记录所在卷。")
    raw = history.read_record(platform, path, device=root[0])
    plan = auth_v4.verify(raw, filename=path.name, platform=platform.history_platform,
                          root=root, store=store)
    return plan.raw_digest


def _publish(guard, path, raw):
    stage = path.with_name(path.name + ".stage")
    with guard.create_stage(stage) as stream:
        if stream.write(raw) != len(raw):
            raise OSError("整理记录未完整写入。")
        stream.flush()
        os.fsync(stream.fileno())
    guard.publish_record(stage, path)


def _transition(platform, guard, preview, suffix, store):
    path = preview.folder / ".filesorter" / preview.plan.filename
    guard.verify(preview.folder)
    guard.verify(path.parent)
    if _scan(path.parent)[0] != path:
        raise ValueError("当前批次已变化，请重新预览。")
    current = recovery_v4.inspect_batch(platform, preview.folder, path.name, store, preview.plan)
    if current.prefix != preview.prefix:
        raise ValueError("中断凭据已变化，保留现有记录。")
    if suffix == ".json":
        if len(current.moves) != len(current.plan.files):
            raise MoveUncertain("文件未全部到位，请核对完整记录。")
    elif suffix in (".failed", ".undone"):
        if current.moves:
            raise MoveUncertain("仍有文件需要核对，请保留恢复记录。")
    elif suffix != ".restoring" or current != preview:
        raise ValueError("批次状态已变化，保留现有记录。")
    for directory, _ in current.directories:
        guard.verify(directory)
    target = path.with_suffix(suffix)
    guard.publish_record(path, target)
    return target


def _check_moved(platform, guard, source, target, identity):
    try:
        guard.verify(source.parent)
        guard.verify(target.parent)
        if (metadata(source) is not None or
                integrity.fingerprint(platform, target, expected=identity) != list(identity)):
            raise ValueError("移动后的文件身份异常。")
    except (OSError, ValueError) as exc:
        raise MoveUncertain("移动后核对失败，请保留完整记录。") from exc


def _interrupted(platform, guard, preview, index, source, target, identity, store):
    # Only classify a failed rename if the attempted source is demonstrably intact.
    guard.verify(source.parent)
    guard.verify(target.parent)
    if (metadata(target) is not None or
            integrity.fingerprint(platform, source, expected=identity) != list(identity)):
        raise MoveUncertain("无法确认移动结果，已保留完整计划。")
    if not index:
        _transition(platform, guard, preview, ".failed", store)
        return
    path = preview.folder / ".filesorter" / preview.plan.filename
    guard.verify(path.parent)
    raw = history.read_record(platform, path, device=preview.plan.root[0])
    auth_v4.recheck(raw, preview.plan, filename=path.name, platform=platform.history_platform,
                    root=platform.directory_id(preview.folder), store=store)
    _publish(guard, path.with_suffix(".prefix"), auth_v4.prefix_receipt(preview.plan, index, store))


def organize(platform, folder, entries, directories, *, store, preflight=None, notify=None):
    """Execute validated Entry objects under a fresh writer lock."""
    logs = folder / ".filesorter"
    with platform.directory_lock(folder) as guard:
        guard.prepare(directories)
        platform.check_folder(folder)
        root = platform.directory_id(folder)
        if preflight is not None:
            preflight()
        guard.ensure(logs)
        if platform.directory_id(logs)[0] != root[0]:
            raise ValueError("历史目录跨卷。")
        current, maximum = _scan(logs)
        if current and current.suffix in (".pending", ".restoring"):
            raise ValueError("请先处理未完成批次。")
        if current and current.name.endswith(".v4.json"):
            completed_digest(platform, folder, current, store)
        elif current and current.suffix == ".json":
            history.check_previous_record(platform, folder, current)
        number = max(time.time_ns(), maximum + 1)
        if number >= 10**20:
            raise ValueError("批次编号超出范围。")
        batch = f"batch-{number:020d}"
        raw = auth_v4.sign_new(batch=batch, platform=platform.history_platform,
                               root=root, files=entries, store=store)
        path = logs / (batch + ".v4.pending")
        plan = auth_v4.verify(raw, filename=path.name, platform=platform.history_platform,
                              root=root, store=store)
        rows = history.v4_rows(folder, plan)
        for index, (target, source, identity) in enumerate(rows):
            if notify is not None:
                notify("校验", index, source.name)
            guard.verify(target.parent)
            if (metadata(target) is not None or
                    integrity.fingerprint(platform, source, expected=identity) != list(identity)):
                raise ValueError("文件或目标位置发生变化，请重新预览。")
        _publish(guard, path, raw)
        preview = recovery_v4.inspect_batch(platform, folder, path.name, store, plan)
        if preview.moves or preview.prefix is not None or _scan(logs)[0] != path:
            raise ValueError("新建批次状态异常，已暂停整理。")
        for index, (target, source, identity) in enumerate(rows):
            if notify is not None:
                notify("整理", index, source.name)
            try:
                guard.move_one(source, target, identity)
            except (ValueError, OSError):
                _interrupted(platform, guard, preview, index, source, target, identity, store)
                raise
            _check_moved(platform, guard, source, target, identity)
        return _transition(platform, guard, preview, ".json", store)


def restore(platform, preview, *, store, notify=None):
    """Resume only the current batch, never continue into an older one."""
    folder = preview.folder
    path = folder / ".filesorter" / preview.plan.filename
    with platform.directory_lock(folder) as guard:
        moves = recovery_v4.revalidate(platform, preview, guard, store=store)
        if _scan(path.parent)[0] != path:
            raise ValueError("待恢复批次已变化，请重新预览。")
        if not moves and path.suffix == ".pending" and preview.prefix is None:
            return _transition(platform, guard, preview, ".failed", store)
        if path.suffix != ".restoring":
            path = _transition(platform, guard, preview, ".restoring", store)
        current = recovery_v4.preview(platform, folder, path.name, store=store)
        if (current.plan.raw_digest != preview.plan.raw_digest or current.prefix != preview.prefix
                or current.moves != moves or current.directories != preview.directories):
            raise ValueError("恢复前记录或文件已变化，请重新预览。")
        for index, (source, target, identity) in enumerate(moves):
            if notify is not None:
                notify("恢复", index, source.name)
            guard.move_one(source, target, identity)
            _check_moved(platform, guard, source, target, identity)
        return _transition(platform, guard, current, ".undone", store)
