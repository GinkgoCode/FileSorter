"""Read-only checks for one selected v4 batch. No record selection or transitions."""

from dataclasses import dataclass
from pathlib import Path

from platforms.base import DirectoryId, FileIdentity, FilePlatform, WriteSession, metadata
from . import auth_v4, history, integrity
from .paths_v4 import name_key


@dataclass(frozen=True, slots=True)
class Preview:
    folder: Path
    plan: auth_v4.AuthenticatedPlan
    prefix: int | None
    directories: tuple[tuple[Path, DirectoryId | None], ...]
    moves: tuple[tuple[Path, Path, FileIdentity], ...]


def _check_names(directory, names):
    # A case-sensitive volume may contain a second spelling of a planned name.
    expected = {name_key(name): name for name in names}
    for item in directory.iterdir():
        wanted = expected.get(name_key(item.name))
        if wanted is not None and wanted != item.name:
            raise ValueError(f"磁盘上存在等价名称，请先核查：{item}")


def _directory(platform, path, device):
    platform.check_directory(path)
    identity = platform.directory_id(path)
    if identity is not None and (identity[0] != device or not identity[1]):
        raise ValueError(f"目录跨卷或身份无效：{path}")
    return identity


def preview(platform: FilePlatform, folder: Path, filename: str, *, store: auth_v4.KeyReader):
    return inspect_batch(platform, folder, filename, store, None)


def inspect_batch(platform, folder, filename, store, previous):
    platform.check_folder(folder)
    root = platform.directory_id(folder)
    if not root or not root[1]:
        raise ValueError("无法确认整理目录身份。")
    logs = folder / ".filesorter"
    record = logs / filename
    if record.name != filename or history.batch_name(record)[1] != ".v4":
        raise ValueError("必须指定单个 v4 记录文件名。")
    directories = {folder: root, logs: _directory(platform, logs, root[0])}
    if directories[logs] is None:
        raise ValueError("找不到记录目录。")
    raw = history.read_record(platform, record, device=root[0])
    context = dict(filename=filename, platform=platform.history_platform, root=root, store=store)
    plan = (auth_v4.verify(raw, **context) if previous is None
            else auth_v4.recheck(raw, previous, **context))
    prefix = None
    receipt = record.with_suffix(".prefix")
    if metadata(receipt) is not None:
        if record.suffix not in (".pending", ".restoring"):
            raise ValueError("已完成批次与中断凭据冲突。")
        proof = history.read_record(platform, receipt, device=root[0])
        prefix = auth_v4.verify_prefix(proof, plan, store)
    rows = history.v4_rows(folder, plan)[:prefix]
    names = {folder: {logs.name}}
    for source, target, _ in rows:
        names[folder].update((source.parent.name, target.name))
        names.setdefault(source.parent, set()).add(source.name)
    for directory, planned in names.items():
        if directory != folder:
            directories[directory] = _directory(platform, directory, root[0])
        if directories[directory] is not None:
            _check_names(directory, planned)

    moves = []
    for source, target, identity in rows:
        original = integrity.fingerprint(platform, target, expected=identity)
        sorted_file = (integrity.fingerprint(platform, source, expected=identity)
                       if directories[source.parent] is not None else None)
        if (original is None) == (sorted_file is None):
            raise ValueError(f"原位置与分类位置均有文件或均无文件，请核查：{target}")
        if (original or sorted_file) != list(identity):
            raise ValueError(f"文件内容已变化，请保留记录并核查备份：{target}")
        if original is None:
            moves.append((source, target, identity))
    for path, expected in directories.items():
        if platform.directory_id(path) != expected:
            raise ValueError(f"预览期间目录已变化：{path}")
    return Preview(folder, plan, prefix, tuple(directories.items()), tuple(moves))


def revalidate(platform: FilePlatform, previous: Preview, guard: WriteSession, *, store):
    """Prepare a fresh locked session and recheck even entries already at home."""
    guard.prepare(dict(previous.directories))
    current = inspect_batch(platform, previous.folder, previous.plan.filename, store, previous.plan)
    if current != previous:
        raise ValueError("预览后记录、文件位置或目录已变化，请重新预览。")
    for path, _ in current.directories:
        guard.verify(path)
    return current.moves
