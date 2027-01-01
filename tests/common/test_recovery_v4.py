"""Exercise authenticated undo checks on temporary files without system credentials."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from core import auth_v4, integrity, recovery_v4
    from core.history_v4 import Entry
    from platforms.base import FileIdentity, WriteSession
    from platforms.windows import WindowsPlatform


class UndoChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "整理"
        self.group = self.root / "文档"
        self.group.mkdir(parents=True)
        self.original = self.root / "Example.txt"
        self.source = self.group / self.original.name
        self.source.write_bytes(b"abc")
        self.platform = WindowsPlatform()
        if os.name != "nt":
            # Exercise POSIX path semantics only. Native macOS policy remains closed.
            self.platform.history_platform = "macos"
            self.platform.check_folder = self.platform.check_directory
        self.store = Mock()
        self.store.read.return_value = bytes(range(32))
        batch = "batch-00000000000000000001"
        self.log = self.root / ".filesorter" / (batch + ".v4.json")
        self.log.parent.mkdir()
        self.identity = FileIdentity(*integrity.fingerprint(self.platform, self.source))
        entry = Entry((self.original.name,), (self.group.name, self.source.name), self.identity)
        self.log.write_bytes(auth_v4.sign_new(
            batch=batch, platform=self.platform.history_platform,
            root=self.platform.directory_id(self.root), files=(entry,), store=self.store))
        self.store.reset_mock()

    def preview(self, root=None):
        return recovery_v4.preview(self.platform, root or self.root, self.log.name, store=self.store)

    def snapshot(self):
        return {p: (p.stat().st_ino, p.read_bytes() if p.is_file() else None)
                for p in self.root.parent.rglob("*")}

    def reject(self, action=None, error=ValueError):
        before = self.snapshot()
        with self.assertRaises(error):
            (action or self.preview)()
        self.assertEqual(self.snapshot(), before)

    def locked(self, preview):
        if os.name == "nt":
            with self.platform.directory_lock(self.root) as guard:
                return recovery_v4.revalidate(self.platform, preview, guard, store=self.store)
        return recovery_v4.revalidate(self.platform, preview, Mock(spec=WriteSession), store=self.store)

    def test_locked_preview_and_root_rename(self):
        before = self.snapshot()
        self.assertEqual(self.locked(self.preview()), ((self.source, self.original, self.identity),))
        self.assertEqual(self.snapshot(), before)
        renamed = self.root.rename(self.root.with_name("改名"))
        self.assertEqual(len(self.preview(renamed).moves), 1)

    def test_copy_and_replaced_root(self):
        copy = shutil.copytree(self.root, self.root.with_name("副本"))
        with patch.object(integrity, "fingerprint", side_effect=AssertionError):
            self.reject(lambda: self.preview(copy))
            self.root.rename(self.root.with_name("原目录"))
            copy.rename(self.root)
            self.reject()

    def test_foreign_platform_missing_and_wrong_keys(self):
        other = "macos" if os.name == "nt" else "windows"
        with patch.object(integrity, "fingerprint", side_effect=AssertionError):
            with patch.object(self.platform, "history_platform", other):
                self.reject()
            self.store.read.assert_not_called()
            self.store.read.return_value = b"x" * 32
            self.reject(error=auth_v4.AuthenticationError)
            self.store.read.side_effect = PermissionError
            self.reject(error=PermissionError)
            self.store.create.assert_not_called()

    def test_changed_key_and_record_after_preview(self):
        plan = self.preview()
        with patch.object(integrity, "fingerprint", side_effect=AssertionError):
            with patch.object(self.store, "read", return_value=b"y" * 32):
                self.reject(lambda: self.locked(plan))
            self.log.write_bytes(self.log.read_bytes() + b"\n")
            self.reject(lambda: self.locked(plan))

    def test_same_size_and_time_edit(self):
        plan = self.preview()
        info = self.source.stat()
        self.source.write_bytes(b"xyz")
        os.utime(self.source, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(self.platform.file_info(self.source), list(self.identity[:4]))
        self.reject(lambda: self.locked(plan))

    def test_identical_copy_is_not_original(self):
        saved = self.source.rename(self.root / "另存")
        shutil.copy2(saved, self.source)
        self.reject()

    def test_both_missing_both_present_and_already_restored(self):
        plan = self.preview()
        os.link(self.source, self.original)
        self.reject()
        self.source.unlink()
        self.assertEqual(self.preview().moves, ())
        self.reject(lambda: self.locked(plan))
        self.original.unlink()
        self.reject()

    def test_volume_boundary(self):
        original = self.platform.directory_id
        for directory in (self.group, self.log.parent):
            def changed(path):
                device, inode = original(path)
                return (device + 1, inode) if path == directory else (device, inode)
            with patch.object(self.platform, "directory_id", side_effect=changed):
                self.reject()

    def test_replaced_parent_with_same_file(self):
        plan = self.preview()
        old = self.group.rename(self.root / "old")
        self.group.mkdir()
        (old / self.source.name).rename(self.source)
        self.reject(lambda: self.locked(plan))

    def test_equivalent_disk_name(self):
        self.source.rename(self.group / "temp.txt").rename(self.group / "example.txt")
        self.reject()

    def test_traversal_before_file_access(self):
        self.log.write_bytes(self.log.read_bytes().replace(self.source.name.encode(), b"../x.txt"))
        with patch.object(integrity, "fingerprint", side_effect=AssertionError):
            self.reject()
