"""Real file digests, simulated Darwin descriptor operations, and native checks."""

import errno
import hashlib
import os
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SRC = Path(__file__).resolve().parents[2] / "src"
with patch.object(sys, "path", [str(SRC), *sys.path]):
    from platforms import macos
    from platforms.base import DirectoryBusy, FileIdentity, MoveUncertain


class IdentityTests(unittest.TestCase):
    def test_digest_detects_same_size_and_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.txt"
            adapter = macos.MacOSPlatform()
            self.assertIsNone(adapter.file_info(path))
            path.write_bytes(b"before")
            info = path.stat()
            with path.open("rb") as stream:
                first = macos._fingerprint_fd(stream.fileno())
            path.write_bytes(b"edited")
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            with path.open("rb") as stream:
                second = macos._fingerprint_fd(stream.fileno())
            self.assertEqual(first[:4], second[:4])
            self.assertNotEqual(first.sha256, second.sha256)
            self.assertEqual(second.sha256, hashlib.sha256(b"edited").hexdigest())
            self.assertEqual(adapter.file_info(path), list(second[:4]))
            with self.assertRaises(ValueError):
                adapter.directory_id(path)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd()
        self.child = self.root / "图片"
        self.source = self.root / "a.jpg"
        self.target = self.child / "a.jpg"
        self.keys = {self.root: (1, 2), self.child: (1, 3)}
        self.enterContext(patch.object(macos, "_directory_id", side_effect=self.keys.get))
        self.fs = self.enterContext(patch.object(macos, "os"))
        self.fs.O_RDONLY = self.fs.O_DIRECTORY = self.fs.O_NOFOLLOW = self.fs.O_NONBLOCK = 0
        self.fs.open.side_effect = lambda path, *a, **kw: {
            self.root: 2, "图片".encode(): 3, b"a.jpg": 4}[path]
        self.info = SimpleNamespace(st_mode=stat.S_IFREG, st_dev=1, st_ino=4,
                                    st_nlink=1, st_size=3, st_mtime_ns=99, st_ctime_ns=77)
        self.fs.fstat.side_effect = lambda fd: self.info if fd == 4 else SimpleNamespace(
            st_mode=stat.S_IFDIR, st_dev=1, st_ino=fd)
        self.fs.stat.side_effect = [self.info, self.info, FileNotFoundError()]
        self.fs.read.side_effect = [b"abc", b"", b"abc", b""]
        self.exclusive = macos._rename_exclusive
        self.rename = self.enterContext(patch.object(macos, "_rename_exclusive"))
        self.identity = FileIdentity(1, 4, 3, 99, hashlib.sha256(b"abc").hexdigest())
        self.stack = self.enterContext(ExitStack())
        self.session = macos.MacOSWriteSession(self.root, 2, self.stack)

    def move(self):
        self.session.prepare(self.keys)
        self.session.move_one(self.source, self.target, self.identity)

    def test_success_rechecks_both_names_and_releases_descriptors(self):
        self.move()
        self.rename.assert_called_once_with(2, "a.jpg", 3, "a.jpg", expected=self.identity[:4])
        self.assertEqual(self.fs.read.call_count, 4)
        self.fs.close.assert_called_once_with(4)
        self.stack.close()
        self.fs.close.assert_called_with(3)
        with self.assertRaises(ValueError):
            self.session.verify(self.root)

    def test_stage_uses_pinned_history_and_exclusive_open(self):
        logs = self.root / ".filesorter"
        self.keys[logs] = (1, 5)
        self.fs.open.side_effect = [5, 6]
        self.session.prepare({self.root: (1, 2), logs: (1, 5)})
        self.fs.O_NOFOLLOW = 64
        with patch.object(macos, "open", create=True) as opened:
            self.session.create_stage(logs / "plan.stage")
            self.assertEqual(opened.call_args.args, ("plan.stage", "xb"))
            opener = opened.call_args.kwargs["opener"]
            self.assertEqual(opener("plan.stage", 2), 6)
            self.fs.open.assert_called_with(b"plan.stage", 66, 0o600, dir_fd=5)
            with self.assertRaises(ValueError):
                self.session.create_stage(self.root / "plan.stage")

    def test_source_replaced(self):
        self.info.st_ino = 8
        with self.assertRaises(ValueError):
            self.move()
        self.rename.assert_not_called()

    def test_policy_revoked_after_prepare(self):
        policy = self.session.policy = Mock()
        self.session.prepare(self.keys)
        policy.check.side_effect = PermissionError("revoked")
        with self.assertRaises(PermissionError):
            self.session.move_one(self.source, self.target, self.identity)
        policy.check.assert_called_with(self.root, root=True, write=True)
        self.fs.read.assert_not_called()
        self.rename.assert_not_called()

    def test_file_protected_after_digest(self):
        policy = self.session.policy = Mock()
        policy.protected.side_effect = [False, True]
        with self.assertRaisesRegex(ValueError, "保护状态"):
            self.move()
        self.assertEqual(policy.protected.call_count, 2)
        self.rename.assert_not_called()

    def test_content_changed_before_move(self):
        self.fs.read.side_effect = [b"xyz", b""]
        with self.assertRaises(ValueError):
            self.move()
        self.rename.assert_not_called()

    def test_content_changed_after_move(self):
        self.fs.read.side_effect = [b"abc", b"", b"xyz", b""]
        with self.assertRaises(MoveUncertain):
            self.move()
        self.rename.assert_called_once()
        with self.assertRaises(ValueError):
            self.session.verify(self.root)

    def test_original_name_reoccupied(self):
        self.fs.stat.side_effect = [self.info] * 3
        with self.assertRaises(MoveUncertain):
            self.move()

    def test_native_error_keeps_uncertain_state(self):
        self.rename.side_effect = OSError("interrupted")
        with self.assertRaises(MoveUncertain):
            self.move()
        self.assertFalse(self.session.active)

    def test_replaced_child(self):
        self.session.prepare(self.keys)
        self.keys[self.child] = (1, 12)
        with self.assertRaises(ValueError):
            self.session.move_one(self.source, self.target, self.identity)
        self.rename.assert_not_called()

    def test_busy_lock_closes_root(self):
        locks = Mock(LOCK_EX=2, LOCK_NB=4)
        locks.flock.side_effect = BlockingIOError()
        with patch.dict(sys.modules, fcntl=locks), patch.object(sys, "platform", "darwin"):
            with self.assertRaises(DirectoryBusy), macos._locked_session(self.root):
                self.fail("unexpected session")
        locks.flock.assert_called_once_with(2, 6)
        self.fs.close.assert_called_once_with(2)

    def test_lock_released_on_exception(self):
        locks = Mock(LOCK_EX=2, LOCK_NB=4)
        with patch.dict(sys.modules, fcntl=locks), patch.object(sys, "platform", "darwin"):
            with self.assertRaises(ArithmeticError), macos._locked_session(self.root) as session:
                raise ArithmeticError()
        self.assertFalse(session.active)
        self.fs.close.assert_called_once_with(2)

    def native_boundary(self):
        # Run the full session and exclusive-rename code up to the Darwin ABI.
        def query(fd, request, reply, size, flags):
            reply.raw = struct.pack("=9I", 36, 0, 0x80000, 0, 0, 0, 0x80000, 0, 0)
            return 0

        native = Mock(return_value=0)
        self.enterContext(patch.object(macos, "_native_calls", return_value=(query, native)))
        self.rename.side_effect = self.exclusive
        return native

    def test_session_through_exclusive_rename(self):
        native = self.native_boundary()
        self.fs.stat.side_effect = [self.info] * 3 + [FileNotFoundError()]
        self.move()
        native.assert_called_once_with(2, b"a.jpg", 3, b"a.jpg", 4)
        self.assertEqual(self.fs.read.call_count, 4)

    def test_late_collision_no_retry(self):
        native = self.native_boundary()
        native.return_value = -1
        self.fs.strerror.return_value = "exists"
        with patch.object(macos.ctypes, "get_errno", return_value=errno.EEXIST):
            with self.assertRaises(FileExistsError):
                self.move()
        native.assert_called_once()
        self.fs.replace.assert_not_called()
        self.fs.unlink.assert_not_called()
        self.fs.close.assert_called_once_with(4)

    def test_last_moment_source_swap(self):
        native = self.native_boundary()
        replacement = SimpleNamespace(**vars(self.info))
        replacement.st_ino += 1
        self.fs.stat.side_effect = [self.info, replacement]
        with self.assertRaises(ValueError):
            self.move()
        native.assert_not_called()
        self.fs.close.assert_called_once_with(4)

    def test_root_replaced_during_lock_acquisition(self):
        locks = Mock(LOCK_EX=2, LOCK_NB=4)
        self.keys[self.root] = (1, 99)
        with patch.dict(sys.modules, fcntl=locks), patch.object(sys, "platform", "darwin"):
            with self.assertRaises(ValueError), macos._locked_session(self.root):
                self.fail("replaced root accepted")
        self.fs.close.assert_called_once_with(2)

    def test_target_directory_appears_after_preview(self):
        self.keys[self.child] = None
        self.session.prepare(self.keys)
        self.keys[self.child] = (1, 3)
        with self.assertRaises(ValueError):
            self.session.move_one(self.source, self.target, self.identity)
        self.fs.mkdir.assert_not_called()
        self.rename.assert_not_called()

    def test_directory_creation_race(self):
        self.keys[self.child] = None
        self.fs.mkdir.side_effect = FileExistsError()
        with self.assertRaises(FileExistsError):
            self.move()
        self.rename.assert_not_called()
        self.fs.close.assert_called_once_with(4)

    def test_close_failure_after_move(self):
        def close(fd):
            if fd == 4:
                raise OSError(errno.EIO, "close failed")

        self.fs.close.side_effect = close
        with self.assertRaises(MoveUncertain):
            self.move()
        self.rename.assert_called_once()
        self.assertFalse(self.session.active)

    def test_no_record_outside_history(self):
        self.session.prepare(self.keys)
        with self.assertRaises(ValueError):
            self.session.publish_record(self.source, self.target)
        self.rename.assert_not_called()

    def test_target_substituted_after_move(self):
        other = SimpleNamespace(**vars(self.info))
        other.st_ino += 1
        self.fs.stat.side_effect = [self.info, other]
        with self.assertRaises(MoveUncertain):
            self.move()
        self.assertFalse(self.session.active)
        self.rename.assert_called_once()


@unittest.skipUnless(sys.platform == "darwin", "requires real macOS")
class NativeSessionTests(unittest.TestCase):
    def test_process_contention_and_abrupt_exit(self):
        worker = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from platforms.macos import _locked_session, DirectoryBusy
try:
    with _locked_session(Path(sys.argv[2])):
        os._exit(23)
except DirectoryBusy:
    sys.exit(24)
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            command = [sys.executable, "-I", "-B", "-c", worker, str(SRC), str(root)]
            with macos._locked_session(root):
                self.assertEqual(subprocess.run(command, timeout=10).returncode, 24)
            self.assertEqual(subprocess.run(command, timeout=10).returncode, 23)
            with macos._locked_session(root):
                self.assertEqual(list(root.iterdir()), [])

    def test_lock_contention_and_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "照片.jpg"
            target = root / "图片" / source.name
            source.write_bytes(b"abc")
            with source.open("rb") as stream:
                identity = macos._fingerprint_fd(stream.fileno())
            for old, new in ((source, target), (target, source)):
                with macos._locked_session(root) as session:
                    with self.assertRaises(DirectoryBusy), macos._locked_session(root):
                        self.fail("second writer admitted")
                    session.prepare({p: macos._directory_id(p) for p in (root, target.parent)})
                    session.move_one(old, new, identity)
                    self.assertFalse(old.exists())
                    self.assertEqual(new.read_bytes(), b"abc")
