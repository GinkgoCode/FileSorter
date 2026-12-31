"""Exercise Darwin call boundaries everywhere and real renames only on macOS."""

import errno
import os
import stat
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SRC = Path(__file__).resolve().parents[2] / "src"
with patch.object(sys, "path", [str(SRC), *sys.path]):
    from platforms import macos


class RenameTests(unittest.TestCase):
    def setUp(self):
        self.fs = self.enterContext(patch.object(macos, "os", wraps=os))
        self.fs.fstat.return_value = SimpleNamespace(st_mode=stat.S_IFDIR, st_dev=7)
        self.file = SimpleNamespace(st_mode=stat.S_IFREG, st_dev=7, st_nlink=1)
        self.fs.stat.return_value = self.file
        self.rename = Mock(return_value=0)
        self.reply = [36, 0, 0x80000, 0, 0, 0, 0x80000, 0, 0]
        self.query = Mock(side_effect=self.capabilities)
        self.enterContext(patch.object(macos, "_native_calls", return_value=(self.query, self.rename)))

    def tearDown(self):
        for operation in (self.fs.rename, self.fs.replace, self.fs.unlink, self.fs.remove):
            operation.assert_not_called()

    def capabilities(self, fd, request, reply, size, flags):
        self.assertEqual((fd, size, flags), (8, 36, 0))
        self.assertEqual(struct.unpack("=HH5I", request.raw[:24]), (5, 0, 0, 0x80020000, 0, 0, 0))
        reply.raw = struct.pack("=9I", *self.reply)
        return 0

    def move(self):
        macos._rename_exclusive(5, "图 片.jpg", 8, "新.jpg")

    def test_exclusive_flag_and_relative_names(self):
        self.move()
        self.fs.stat.assert_called_once_with("图 片.jpg".encode(), dir_fd=5, follow_symlinks=False)
        self.rename.assert_called_once_with(5, "图 片.jpg".encode(), 8, "新.jpg".encode(), 4)

    def test_invalid_names(self):
        for bad in ("", ".", "..", "/a", "../a", "sub/a", "a\0b", b"name"):
            for old, new in ((bad, "ok"), ("ok", bad)):
                with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                    macos._rename_exclusive(5, old, 8, new)
        self.rename.assert_not_called()

    def test_invalid_directory(self):
        for bad in (-2, 2**32 + 5, True):
            with self.assertRaises(ValueError):
                macos._rename_exclusive(bad, "a", 8, "b")
        self.fs.fstat.return_value = self.file
        with self.assertRaises(NotADirectoryError):
            self.move()
        self.rename.assert_not_called()

    def test_cross_volume(self):
        self.fs.fstat.side_effect = [SimpleNamespace(st_mode=stat.S_IFDIR, st_dev=d) for d in (7, 8)]
        with self.assertRaises(OSError) as caught:
            self.move()
        self.assertEqual(caught.exception.errno, errno.EXDEV)
        self.rename.assert_not_called()

    def test_unconfirmed_capability(self):
        for index in (0, 2, 6):
            with self.subTest(index=index), patch.object(self, "reply", self.reply.copy()):
                self.reply[index] = 0
                with self.assertRaises(OSError) as caught:
                    self.move()
                self.assertEqual(caught.exception.errno, errno.ENOTSUP)
        self.rename.assert_not_called()

    def test_query_failed(self):
        self.query.side_effect = None
        self.query.return_value = -1
        with patch.object(macos.ctypes, "get_errno", return_value=errno.EACCES), \
                self.assertRaises(PermissionError):
            self.move()
        self.rename.assert_not_called()

    def test_unsafe_source(self):
        for mode, links, device in ((stat.S_IFLNK, 1, 7), (stat.S_IFDIR, 1, 7),
                                    (stat.S_IFREG, 2, 7), (stat.S_IFREG, 1, 8)):
            self.file.st_mode, self.file.st_nlink, self.file.st_dev = mode, links, device
            with self.assertRaises(ValueError):
                self.move()
        self.rename.assert_not_called()

    def test_conflict_or_native_error_never_retried(self):
        self.rename.return_value = -1
        for code in (errno.EEXIST, errno.EXDEV, errno.ENOTSUP, errno.EIO, errno.EINTR):
            self.rename.reset_mock()
            with patch.object(macos.ctypes, "get_errno", return_value=code), \
                    self.assertRaises(OSError) as caught:
                self.move()
            self.assertEqual(caught.exception.errno, code)
            self.rename.assert_called_once()


@unittest.skipUnless(sys.platform == "darwin", "requires real macOS")
class NativeRenameTests(unittest.TestCase):
    def test_move_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "目标"
            dest.mkdir()
            old, new = root / "音乐.mp3", dest / "音乐.mp3"
            old.write_bytes(b"source")
            new.write_bytes(b"existing")
            src_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                dst_fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    with self.assertRaises(FileExistsError):
                        macos._rename_exclusive(src_fd, old.name, dst_fd, new.name)
                    self.assertEqual(old.read_bytes(), b"source")
                    self.assertEqual(new.read_bytes(), b"existing")
                    macos._rename_exclusive(src_fd, old.name, dst_fd, "other.mp3")
                    self.assertFalse(old.exists())
                    self.assertEqual((dest / "other.mp3").read_bytes(), b"source")
                finally:
                    os.close(dst_fd)
            finally:
                os.close(src_fd)
