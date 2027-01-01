"""Local history key failures, plus isolated real filesystem checks on Darwin."""

import ctypes
import errno
import os
import stat
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from platforms import macos_local_keys as keys


KEY = bytes(range(32))
RAW = keys._encode(KEY)
Store = keys.MacOSLocalKeyStore
Error = keys.KeyStoreError


def info(**changes):
    fields = dict(st_uid=501, st_mode=stat.S_IFREG | 0o600, st_nlink=1,
                  st_dev=7, st_ino=20, st_size=len(RAW), st_mtime_ns=100)
    fields.update(changes)
    return SimpleNamespace(**fields)


class LocalKeyTests(unittest.TestCase):
    def setUp(self):
        self.fs = self.enterContext(patch.object(keys, "os"))
        for flag in ("O_RDONLY", "O_WRONLY", "O_CREAT", "O_EXCL"):
            setattr(self.fs, flag, getattr(os, flag))
        self.fs.O_NOFOLLOW = 1 << 26
        self.fs.O_NONBLOCK = 1 << 27
        self.fs.O_DIRECTORY = 1 << 28
        self.fs.getuid.return_value = self.fs.geteuid.return_value = 501
        self.fs.open.return_value = 13
        self.fs.stat.return_value = self.fs.fstat.return_value = info()
        self.fs.read.return_value = RAW
        self.acl = self.enterContext(patch.object(keys, "_check_acl"))
        self.rename = self.enterContext(patch.object(keys, "_rename_exclusive"))
        self.enterContext(patch.object(keys.MacOSPolicy, "native",
                                       return_value=SimpleNamespace(home=Path("fixture"))))
        self.directory = self.enterContext(patch.object(keys, "_directory", return_value=9))
        self.store = Store()

    def tearDown(self):
        for method in (self.fs.replace, self.fs.unlink, self.fs.chmod, self.fs.rename):
            method.assert_not_called()

    def create(self):
        return self.store.for_new_batch(allow_create=True)

    def test_read_and_non_boolean_opt_in_cannot_initialize(self):
        self.directory.side_effect = [1, 2, 3, 4, FileNotFoundError] * 2
        with self.assertRaises(keys.KeyMissing):
            self.store.read()
        with self.assertRaises(keys.KeyMissing):
            Store().for_new_batch(allow_create=1)
        self.fs.mkdir.assert_not_called()
        self.fs.write.assert_not_called()

    def test_missing_key_in_existing_directory_never_regenerated(self):
        self.fs.stat.side_effect = FileNotFoundError
        with self.assertRaises(keys.KeyMissing):
            self.create()
        self.fs.mkdir.assert_not_called()
        self.fs.open.assert_not_called()

    def test_directory_loss_after_read_blocks_creation(self):
        self.assertEqual(self.store.read(), KEY)
        self.directory.side_effect = [1, 2, 3, 4, FileNotFoundError]
        with self.assertRaises(keys.KeyMissing):
            self.create()
        self.fs.mkdir.assert_not_called()

    def test_corruption_and_recovery_with_original(self):
        for offset in (0, len(keys._HEADER), len(RAW) - 1):
            damaged = bytearray(RAW)
            damaged[offset] ^= 1
            self.fs.read.return_value = bytes(damaged)
            with self.subTest(offset=offset), self.assertRaises(Error):
                self.create()
        self.fs.read.return_value = RAW
        self.assertEqual(self.create(), KEY)
        self.fs.write.assert_not_called()

    def test_valid_substitution_does_not_reset_pinned_key(self):
        self.fs.read.side_effect = [RAW, keys._encode(KEY[::-1]), RAW]
        self.assertEqual(self.store.read(), KEY)
        with self.assertRaisesRegex(Error, "替换"):
            self.create()
        self.assertEqual(self.store.read(), KEY)

    def test_unsafe_metadata_rejected_before_open(self):
        for item in (info(st_uid=502), info(st_mode=stat.S_IFREG | 0o640),
                     info(st_mode=stat.S_IFLNK), info(st_nlink=2), info(st_mode=stat.S_IFIFO),
                     info(st_size=0), info(st_size=len(RAW) + 1)):
            self.fs.stat.return_value = item
            with self.subTest(item=item), self.assertRaises(Error):
                self.create()
        self.fs.open.assert_not_called()

    def test_file_swapped_before_open_or_during_read(self):
        self.fs.fstat.side_effect = [info(st_ino=21), info(), info()]
        with self.assertRaises(Error):
            self.store.read()
        self.fs.read.assert_not_called()
        self.fs.stat.side_effect = [info(), info(st_ino=21)]
        with self.assertRaises(Error):
            self.store.read()
        self.assertEqual(self.fs.close.call_count, 2)
        self.assertTrue(self.fs.open.call_args.args[1] & self.fs.O_NOFOLLOW)

    def test_permission_error_redacts_native_details(self):
        self.fs.open.side_effect = PermissionError("/Users/private-name")
        with self.assertRaisesRegex(Error, "权限") as caught:
            self.create()
        self.assertNotIn("private-name", str(caught.exception))
        self.fs.write.assert_not_called()

    def test_creation_race_loser_never_writes(self):
        self.directory.side_effect = [1, 2, 3, 4, FileNotFoundError]
        self.fs.mkdir.side_effect = FileExistsError
        with self.assertRaisesRegex(Error, "冲突"):
            self.create()
        self.fs.open.assert_not_called()
        self.rename.assert_not_called()

    def test_short_write_never_publishes_or_retries(self):
        self.directory.side_effect = [1, 2, 3, 4, FileNotFoundError, 5, 1, 2, 3, 4, 5]
        self.fs.fstat.return_value = info(st_size=0)
        self.fs.write.return_value = len(RAW) - 1
        with self.assertRaisesRegex(Error, "写入不完整"):
            self.create()
        self.fs.stat.side_effect = FileNotFoundError
        with self.assertRaises(keys.KeyMissing):
            self.create()
        self.fs.write.assert_called_once()
        self.fs.close.assert_called_once_with(13)
        self.rename.assert_not_called()

    def test_late_collision_never_overwrites_existing_key(self):
        self.directory.side_effect = [1, 2, 3, 4, FileNotFoundError, 5]
        self.fs.fstat.side_effect = [info(st_size=0), info()]
        self.fs.write.return_value = len(RAW)
        self.rename.side_effect = FileExistsError
        with self.assertRaisesRegex(Error, "冲突"):
            self.create()
        flags = self.fs.open.call_args.args[1]
        required = self.fs.O_CREAT | self.fs.O_EXCL | self.fs.O_NOFOLLOW
        self.assertEqual(flags & required, required)
        self.fs.fsync.assert_called_once_with(13)
        self.rename.assert_called_once()
        self.fs.close.assert_called_once_with(13)

    def test_directory_substitution_rejected(self):
        self.fs.stat.return_value = info(st_mode=stat.S_IFDIR | 0o700, st_ino=23)
        with self.assertRaisesRegex(Error, "目录已变化"):
            keys._verify_directory(9, "FileSorter", (7, 22))
        self.fs.stat.assert_called_once_with("FileSorter", dir_fd=9, follow_symlinks=False)


class ACLTests(unittest.TestCase):
    def test_allow_and_unreadable_acl_rejected(self):
        lib = Mock()
        lib.acl_get_fd.return_value = 7
        lib.acl_get_entry.side_effect = [0]

        def allow(entry, tag):
            ctypes.cast(tag, ctypes.POINTER(ctypes.c_int))[0] = 1
            return 0

        lib.acl_get_tag_type.side_effect = allow
        with patch.object(keys, "_acl_api", return_value=lib):
            with self.assertRaises(Error):
                keys._check_acl(1)
            lib.acl_free.assert_called_once_with(7)
            def denied(fd):
                ctypes.set_errno(errno.EACCES)
                return None

            lib.acl_get_fd.side_effect = denied
            previous = ctypes.get_errno()
            try:
                with self.assertRaises(Error):
                    keys._check_acl(1)
            finally:
                ctypes.set_errno(previous)


@unittest.skipUnless(sys.platform == "darwin", "requires real macOS")
class NativeLocalKeyTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        home = root / "fixture"
        support = home / "Library" / "Application Support"
        support.mkdir(parents=True)
        self.private = support / "FileSorter"
        self.file = self.private / "history.key"
        directory = keys._directory

        def isolated(stack, parent, name, uid, **kwargs):
            if parent is None:
                self.assertEqual(name, "/Users")
                return directory(stack, None, str(root), os.getuid())
            return directory(stack, parent, name, uid, **kwargs)

        self.enterContext(patch.object(keys, "_directory", isolated))
        self.enterContext(patch.object(keys.MacOSPolicy, "native",
                                       return_value=SimpleNamespace(home=home)))

    def test_round_trip_permissions_and_links(self):
        key = Store().for_new_batch(allow_create=True)
        self.assertEqual(len(key), 32)
        self.assertEqual(stat.S_IMODE(self.private.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.file.chmod(0o644)
        with self.assertRaises(Error):
            Store().read()
        self.file.chmod(0o600)
        other = self.private / "other"
        os.link(self.file, other)
        with self.assertRaises(Error):
            Store().read()
        self.file.unlink()
        self.file.symlink_to(other)
        with self.assertRaises(Error):
            Store().read()
        self.file.unlink()
        other.rename(self.file)
        self.assertTrue(Store().read() == key)

    def test_simultaneous_initialization(self):
        barrier = Barrier(2, timeout=10)
        mkdir = os.mkdir

        def race(*args, **kwargs):
            barrier.wait()
            return mkdir(*args, **kwargs)

        def attempt():
            try:
                return Store().for_new_batch(allow_create=True)
            except Error as exc:
                self.assertIn("冲突", str(exc))
                return None

        fs = SimpleNamespace(**vars(os))
        fs.mkdir = race
        with patch.object(keys, "os", fs), ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            results = [future.result() for future in futures]
        self.assertEqual(results.count(None), 1)
        self.assertTrue(Store().read() in results)
        self.assertEqual(list(self.private.iterdir()), [self.file])
