"""Confirmed desktop actions for an explicitly configured v4 adapter."""

from pathlib import Path
from typing import NamedTuple

from platforms.base import FileIdentity
from . import history_v4, integrity, organizer, recovery_v4, transactions_v4
from .recovery import Batch
from .recovery_v4 import Preview


class DesktopPlan(NamedTuple):
    pairs: tuple
    entries: tuple
    directories: dict
    batch: Batch
    folder: Path
    undo: bool
    previous: Preview | None
    history_names: tuple[str, ...]
    previous_digest: bytes

    @property
    def finalize_only(self):
        return self.undo and self.batch.recovery and not self.pairs


class DesktopWorkflow:
    def __init__(self, platform, store, exclude=()):
        self.platform = platform
        self.store = store
        self.exclude = frozenset(exclude)

    def inspect(self, folder, undo):
        platform = self.platform
        platform.check_folder(folder)
        root = platform.directory_id(folder)
        if not root:
            raise ValueError("无法确认整理目录。")
        logs = folder / ".filesorter"
        platform.check_directory(logs)
        log_id = platform.directory_id(logs)
        path = transactions_v4.selected_record(platform, folder)
        previous = None
        digest = b""
        names = tuple(sorted(p.name for p in logs.iterdir())) if log_id else ()
        active = path is not None and path.suffix in (".pending", ".restoring")
        if undo or active:
            if path:
                previous = recovery_v4.preview(platform, folder, path.name, store=self.store)
            moves = previous.moves if previous else ()
            pairs = tuple((src, dst) for src, dst, _ in moves)
            entries = ()
            batch = Batch(path, len(previous.plan.files) if previous else 0,
                          remaining=len(moves) if active else 0)
        else:
            if path:
                digest = transactions_v4.completed_digest(platform, folder, path, self.store)
            pairs = tuple(organizer.preview(platform, folder, self.exclude))
            entries = []
            for src, dst in pairs:
                identity = integrity.fingerprint(platform, src)
                if identity is None:
                    raise ValueError("源文件已消失，请重新预览。")
                entries.append(history_v4.Entry((src.name,), (dst.parent.name, dst.name),
                                                FileIdentity(*identity)))
            entries = tuple(entries)
            if entries:
                # Validate names, identities and byte budget without creating a key.
                draft = history_v4.UnverifiedPlan("batch-" + "0" * 20, platform.history_platform,
                                                  root, entries, "0" * 64)
                history_v4.encode(draft)
            batch = Batch()
        directories = organizer.snapshot(platform, folder, pairs)
        if directories[folder] != root or directories[logs] != log_id:
            raise ValueError("预览期间目录发生变化，请重新选择。")
        return DesktopPlan(pairs, entries, directories, batch, folder, undo or active, previous, names, digest)

    def execute(self, plan, *, notify=None):
        if plan.undo:
            if not plan.previous or not (plan.pairs or plan.finalize_only):
                raise ValueError("没有待恢复的批次。")
            transactions_v4.restore(self.platform, plan.previous, store=self.store, notify=notify)
        else:
            if not plan.entries:
                raise ValueError("没有可整理的文件。")

            def recheck():
                # Under the directory lock, before creating history or credentials.
                if self.inspect(plan.folder, False) != plan:
                    raise ValueError("预览后文件、目录或记录已变化，请重新预览。")
                self.store.for_new_batch(allow_create=not plan.history_names)

            transactions_v4.organize(self.platform, plan.folder, plan.entries, plan.directories,
                                     store=self.store, preflight=recheck, notify=notify)
        return len(plan.pairs)
