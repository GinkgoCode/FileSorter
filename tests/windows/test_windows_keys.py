"""No live credentials, tokens, mutexes or random secrets are used here."""

import ctypes as c
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock, local
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from platforms import windows_keys as keys


FIXTURE = bytes(range(32))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.backend = Mock()
        self.lock = Lock()
        self.backend.creation_lock.return_value = self.lock
        self.store = keys.WindowsKeyStore(backend=self.backend)
        self.generate = self.enterContext(patch.object(keys.secrets, "token_bytes", return_value=FIXTURE))

    def test_read_never_creates(self):
        self.backend.read.side_effect = keys.KeyMissing()
        for method in (self.store.read, self.store.for_new_batch):
            with self.assertRaises(keys.KeyMissing):
                method()
        self.backend.creation_lock.assert_not_called()
        self.generate.assert_not_called()
        self.backend.write.assert_not_called()

    def test_reuse_existing(self):
        self.backend.read.return_value = FIXTURE
        self.assertEqual(self.store.for_new_batch(allow_create=True), FIXTURE)
        self.backend.creation_lock.assert_not_called()
        self.backend.write.assert_not_called()

    def test_denied_or_malformed_does_not_create(self):
        for failure in (keys.KeyStoreError(), None, b"", b"x" * 31, "x" * 32):
            for prefix in ([], [keys.KeyMissing()]):
                self.backend.read.side_effect = prefix + [failure]
                with self.assertRaises(keys.KeyStoreError):
                    self.store.for_new_batch(allow_create=True)
        self.generate.assert_not_called()
        self.backend.write.assert_not_called()
        self.assertFalse(self.lock.locked())

    def test_two_concurrent_initializers_write_once(self):
        first_read = Barrier(2, timeout=5)
        state = local()
        stored = []

        def read():
            if not getattr(state, "started", False):
                state.started = True
                first_read.wait()
                raise keys.KeyMissing()
            if not stored:
                raise keys.KeyMissing()
            return stored[0]

        self.backend.read.side_effect = read
        self.backend.write.side_effect = stored.append
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.store.for_new_batch, allow_create=True) for _ in range(2)]
            self.assertEqual([f.result(timeout=8) for f in futures], [FIXTURE, FIXTURE])
        self.generate.assert_called_once_with(32)
        self.backend.write.assert_called_once_with(FIXTURE)
        self.assertFalse(self.lock.locked())

    def test_failed_write_does_not_retry(self):
        self.backend.read.side_effect = keys.KeyMissing()
        self.backend.write.side_effect = keys.KeyStoreError()
        with self.assertRaises(keys.KeyStoreError):
            self.store.for_new_batch(allow_create=True)
        self.backend.write.assert_called_once()
        self.assertFalse(self.lock.locked())

    def test_readback_failure_never_replaces(self):
        for failure in (keys.KeyMissing(), keys.KeyStoreError(), b"z" * 32, b"short"):
            self.backend.write.reset_mock()
            self.backend.read.side_effect = [keys.KeyMissing(), keys.KeyMissing(), failure]
            with self.assertRaises(keys.KeyStoreError) as caught:
                self.store.for_new_batch(allow_create=True)
            self.assertNotIsInstance(caught.exception, keys.KeyMissing)
            self.backend.write.assert_called_once()
            self.assertNotIn(repr(FIXTURE), str(caught.exception))
            self.assertFalse(self.lock.locked())


class Win32BoundaryTests(unittest.TestCase):
    def setUp(self):
        # Skip the DLL loader entirely. All calls below use in-memory stand-ins.
        self.api = object.__new__(keys._Win32)
        self.error = self.enterContext(patch.object(c, "get_last_error", return_value=5, create=True))
        self.api._free = Mock()
        self.api._close = Mock()
        self.api._local_free = Mock()

    @unittest.skipUnless(sys.platform == "win32", "Windows ABI")
    def test_bindings_only_no_credential_calls(self):
        api = keys._Win32()
        self.assertEqual(c.sizeof(keys._Credential), 80 if c.sizeof(c.c_void_p) == 8 else 52)
        self.assertEqual(len(api._read.argtypes), 4)
        self.assertEqual(len(api._write.argtypes), 2)

    def test_sid_lookup_uses_token_and_cleans_up(self):
        self.api._process = Mock(return_value=10)
        text = c.create_unicode_buffer("S-1-5-21-123")

        def token(process, access, out):
            self.assertEqual((process, access), (10, 8))
            c.cast(out, c.POINTER(c.c_void_p))[0] = 20
            return True

        def info(handle, kind, data, size, needed):
            self.assertEqual((handle.value, kind), (20, 1))
            c.cast(needed, c.POINTER(keys.w.DWORD))[0] = 64
            if data is None:
                self.error.return_value = 122
                return False
            self.assertEqual(size, 64)
            c.c_void_p.from_buffer(data).value = 30
            return True

        def convert(sid, out):
            self.assertEqual(sid.value, 30)
            c.cast(out, c.POINTER(c.c_void_p))[0] = c.addressof(text)
            return True

        self.api._token, self.api._info, self.api._sid = token, info, convert
        self.assertEqual(self.api._user_sid(), text.value)
        self.api._local_free.assert_called_once()
        self.assertEqual(self.api._close.call_args.args[0].value, 20)

    def test_only_not_found_is_missing(self):
        self.api._read = Mock(return_value=False)
        for code in (5, 1312, 1168):
            self.error.return_value = code
            with self.assertRaises(keys.KeyStoreError) as caught:
                self.api.read()
            self.assertEqual(isinstance(caught.exception, keys.KeyMissing), code == 1168)
        self.api._free.assert_not_called()

    def test_binary_write_and_wipe(self):
        def write(pointer, flags):
            item = c.cast(pointer, c.POINTER(keys._Credential)).contents
            self.assertEqual((item.Type, item.Persist, item.TargetName, flags),
                             (1, 2, "GinkgoCode.FileSorter.History.v4", 0))
            self.assertEqual(c.string_at(item.CredentialBlob, item.CredentialBlobSize), FIXTURE)
            return False

        buffer = c.create_string_buffer(32)
        self.api._write = Mock(side_effect=write)
        with patch.object(c, "create_string_buffer", return_value=buffer) as allocate:
            buffer.raw = FIXTURE
            with self.assertRaises(keys.KeyStoreError):
                self.api.write(FIXTURE)
            allocate.assert_called_once_with(FIXTURE, 32)
        self.assertEqual(buffer.raw, bytes(32))

    def test_read_validates_metadata_and_frees(self):
        buf = c.create_string_buffer(FIXTURE, 32)
        item = keys._Credential(Type=1, TargetName=keys._TARGET, Persist=2,
                                CredentialBlobSize=32, CredentialBlob=c.addressof(buf))

        def read(name, kind, flags, out):
            self.assertEqual((name, kind, flags), (keys._TARGET, 1, 0))
            c.cast(out, c.POINTER(c.POINTER(keys._Credential)))[0] = c.pointer(item)
            return True

        self.api._read = read
        for field, bad in (("Type", 2), ("Persist", 3), ("TargetName", "other"),
                           ("CredentialBlobSize", 33), ("CredentialBlob", None)):
            original = getattr(item, field)
            setattr(item, field, bad)
            with self.assertRaises(keys.KeyStoreError):
                self.api.read()
            setattr(item, field, original)
        self.assertEqual(self.api.read(), FIXTURE)
        self.assertEqual(buf.raw, bytes(32))
        self.assertEqual(self.api._free.call_count, 6)

    def test_mutex_cleanup_and_user_scope(self):
        self.api._user_sid = Mock(return_value="S-1-5-21-123")
        self.api._descriptor = Mock(return_value=True)
        self.api._mutex = Mock(return_value=19)
        self.api._release = Mock(return_value=True)
        for status in (0, 0x80, 0x102, 0xffffffff):
            self.api._wait = Mock(return_value=status)
            self.api._release.reset_mock()
            self.api._close.reset_mock()
            if status == 0:
                with self.api.creation_lock():
                    pass
            else:
                with self.assertRaises(keys.KeyStoreError), self.api.creation_lock():
                    self.fail("failed lock granted")
            self.assertEqual(self.api._release.called, status in (0, 0x80))
            self.api._close.assert_called_once_with(19)
        self.assertEqual(self.api._descriptor.call_args.args[0], "D:P(A;;GA;;;S-1-5-21-123)")
        self.assertEqual(self.api._mutex.call_args.args[2], r"Global\GinkgoCode.FileSorter.History.v4.S-1-5-21-123")
        self.assertEqual(self.api._local_free.call_count, 4)
