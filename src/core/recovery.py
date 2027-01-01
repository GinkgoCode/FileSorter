"""Reconcile disk state with validated plans and manage recovery transitions."""

import hashlib
from pathlib import Path
from typing import NamedTuple

from platforms.base import FilePlatform, metadata
from . import history, integrity


def record_interruption(path, entries, moved, guard):
    if not moved:
        # Keep diagnostics outside the set of undoable batches.
        guard.publish_record(path, path.with_suffix(".failed"))
    else:
        # Unmoved files must not block undo if edited after the interruption.
        # Atomically narrow our pending plan. A crash leaves either valid plan.
        partial = path.with_name(path.stem + "-partial.stage")
        history.save_plan(partial, entries[:moved], guard)
        partial.replace(path)


class Batch(NamedTuple):
    path: Path | None = None
    total: int = 0
    settled: Path | None = None
    remaining: int = 0
    digest: bytes = b""
    settled_digest: bytes = b""
    previous: Path | None = None
    previous_digest: bytes = b""

    @property
    def recovery(self):
        return self.path is not None and self.path.suffix != ".json"

    @property
    def legacy(self):
        return self.path is not None and ".v4." not in self.path.name


def review(platform: FilePlatform, folder, undo):
    """Read-only reconciliation. Never fall back past an ambiguous file state."""
    platform.check_folder(folder)
    history_dir = folder / ".filesorter"
    platform.check_directory(history_dir)
    if metadata(history_dir) is None:
        return [], [], Batch()
    latest = active = None
    seen = set()
    newest = -1
    for path in history_dir.iterdir():
        if not path.name.casefold().startswith("batch-"):
            continue
        if path.suffix in (".failed", ".interrupted", ".tmp", ".stage"):
            continue
        number, _ = history.batch_name(path)
        if number in seen:
            raise ValueError("存在相同编号的多份整理记录，请核对后再操作。")
        seen.add(number)
        if path.suffix in (".pending", ".restoring"):
            if active is not None:
                raise ValueError("存在多份未完成记录，请先核查文件位置和整理记录。")
            active = path
        elif number > newest:
            latest, newest = path, number
    latest_is_v4 = latest is not None and latest.name.endswith(".v4.json")
    batch = Batch()
    if active:
        path = active
        rows, ids, total, digest = read_batch(platform, folder, path)
        # Only outstanding recovery work takes priority over a completed v4 batch.
        if rows:
            return rows, ids, Batch(path, total, remaining=len(rows), digest=digest)
        if path.suffix == ".restoring":
            batch = Batch(path, total, digest=digest)
        else:
            # A zero-move attempt leaves the previous undo available.
            batch = Batch(settled=path, settled_digest=digest)
    if latest_is_v4:
        raise ValueError("最新批次为 v4，当前版本尚未开放 v4 恢复，请保留原记录。")
    if latest is None:
        return [], [], batch
    if not undo:
        digest = history.check_previous_record(platform, folder, latest)
        return [], [], batch._replace(previous=latest, previous_digest=digest)
    if batch.recovery:
        return [], [], batch
    rows, ids, total, digest = read_batch(platform, folder, latest)
    return rows, ids, batch._replace(path=latest, total=total, digest=digest)


def begin_batch(platform: FilePlatform, batch, undo, guard):
    """Called only under the writer lock after user confirmation."""
    for path, expected in ((batch.path, batch.digest), (batch.settled, batch.settled_digest),
                           (batch.previous, batch.previous_digest)):
        if path and hashlib.sha256(history.read_record(platform, path)).digest() != expected:
            raise ValueError("整理记录已变化，请重新预览。")
    if batch.settled:
        guard.publish_record(batch.settled, batch.settled.with_suffix(".failed"))
    if not undo:
        if batch.remaining:
            raise ValueError("请先核对待恢复文件。")
        if batch.recovery:
            guard.publish_record(batch.path, batch.path.with_suffix(".json"))
        return None
    path = batch.path
    if path.suffix == ".restoring":
        return path
    target = path.with_suffix(".restoring")
    guard.publish_record(path, target)
    return target


def finish_batch(path, guard):
    try:
        guard.publish_record(path, path.with_suffix(".json"))
    except OSError as exc:
        raise RuntimeError("文件已移动，但记录未能完成。请重新选择目录核对，勿重复移动。") from exc


def read_batch(platform: FilePlatform, folder, latest):
    try:
        return checked_batch(platform, folder, latest)
    except (ValueError, OSError) as exc:
        raise ValueError(f"{exc}\n请保留现有文件和 .filesorter 记录，"
                         "核对原位置、分类目录和独立备份。请勿手改记录。") from exc


def checked_batch(platform: FilePlatform, folder, latest):
    validated, digest = history.load_plan(platform, folder, latest)
    rows, identities = [], []
    for source, target, identity in validated:
        platform.check_directory(source.parent)
        current = integrity.fingerprint(platform, target)
        if current == identity:
            if latest.suffix != ".json" and metadata(source) is not None:
                raise ValueError(f"原位置和分类位置均有文件，无法判断移动状态：{target}")
            continue  # Already restored or never moved.
        if current is not None:
            raise ValueError(f"原位置已被占用：{target}\n请先备份两份文件，确认冲突文件的用途后再另存。")
        if integrity.fingerprint(platform, source) != identity:
            raise ValueError(f"文件已修改、替换或丢失，请先核查：{source}")
        rows.append((source, target))
        identities.append(identity)
    return rows, identities, len(validated), digest


def interruption_message(source, target, moved, undo, exc):
    action = "恢复" if undo else "整理"
    if isinstance(exc, FileExistsError):
        advice = "目标位置已有文件。请先核对并备份两份文件，不要覆盖。"
    elif isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (32, 33):
        advice = "文件可能正被占用或缺少访问权限。请保存并关闭相关文档，检查文件夹权限。"
    elif isinstance(exc, FileNotFoundError):
        advice = "找不到文件或目录。请核对当前位置和备份。"
    else:
        advice = "请核对两个位置的文件及备份。"
    if undo:
        recovery = "已恢复的文件留在原位。请重新预览撤销，只确认仍待恢复的文件。"
    elif moved:
        recovery = "请保留 .filesorter，重新选择原文件夹，先核对待恢复清单。"
    else:
        recovery = "请重新预览整理。此时撤销可能指向上一批，请先核对清单。"
    return (f"{action}中止，本次已移动 {moved} 个文件。\n"
            f"源文件：{source}\n目标位置：{target}\n\n{advice}\n{recovery}\n\n详细信息：{exc}")
