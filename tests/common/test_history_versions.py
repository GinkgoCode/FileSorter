"""Frozen v2 and v3 samples from save_plan in 46f794a and 7f1e029 respectively."""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest.mock import Mock, patch


HERE = Path(__file__).resolve().parent
with patch.object(sys, "path", [str(HERE.parents[1] / "src"), *sys.path]):
    from core import auth_v4, history, integrity, recovery
    from core.history_v4 import Entry
    from platforms.base import FileIdentity, FilePlatform


BATCH = "batch-00000000000000000001"
IDENTITY = FileIdentity(7, 51, 3, 2**60 + 1, hashlib.sha256(b"abc").hexdigest())


def fixture(version):
    return (HERE / "fixtures" / f"v{version}" / (BATCH + ".json")).read_bytes()


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.platform = Mock(spec=FilePlatform)
        self.platform.history_platform = "windows"
        self.platform.directory_id.return_value = (7, 42)
        self.store = Mock()
        self.store.read.return_value = bytes(range(32))

    def load(self, raw, suffix=".json", root=PureWindowsPath("C:/sample")):
        path = root / ".filesorter" / (BATCH + suffix)
        with patch.object(history, "read_record", return_value=raw):
            return history.load_plan(self.platform, root, path, store=self.store)

    def signed(self, platform="windows", name="旅行.jpg"):
        entry = Entry((name,), ("图片", name), IDENTITY)
        raw = auth_v4.sign_new(batch=BATCH, platform=platform, root=(7, 42),
                               files=(entry,), store=self.store)
        self.store.reset_mock()
        return raw

    def test_frozen_windows_records_and_interrupted_v2(self):
        root = PureWindowsPath("C:/sample")
        for version in (2, 3):
            raw = fixture(version)
            stems = ("", "-partial") if version == 2 else ("",)
            for stem in stems:
                for state in (".json", ".pending", ".restoring"):
                    rows, digest = self.load(raw, stem + state)
                    self.assertEqual(rows, [(root / "图片/旅行 (1).jpg", root / "旅行.jpg", list(IDENTITY))])
                    self.assertEqual(digest, hashlib.sha256(raw).digest())
        self.store.read.assert_not_called()

    def test_macos_refuses_legacy_before_resolving_names(self):
        self.platform.history_platform = "macos"
        with patch.object(history, "validate_entry", side_effect=AssertionError):
            for version in (2, 3):
                with self.assertRaisesRegex(ValueError, "Windows"):
                    self.load(fixture(version), root=PurePosixPath("/sample"))
        self.store.read.assert_not_called()

    def test_v1_and_unknown_versions_stop(self):
        for version in (1, 5, True, 2.0):
            with self.assertRaises(ValueError):
                self.load(history.plan_bytes({"version": version, "files": [[]]}))
        self.store.read.assert_not_called()

    def test_marker_and_version_must_agree(self):
        raw = self.signed()
        with self.assertRaises(ValueError):
            self.load(raw)
        for version in (2, 3):
            with self.assertRaises(ValueError):
                self.load(fixture(version), ".v4.json")
        self.store.read.assert_not_called()

    def test_v4_requires_authentication_and_native_path_flavor(self):
        raw = self.signed()
        rows, digest = self.load(raw, ".v4.pending")
        self.assertEqual(rows[0][0], PureWindowsPath("C:/sample/图片/旅行.jpg"))
        self.assertEqual(digest, hashlib.sha256(raw).digest())
        self.platform.history_platform = "macos"
        raw = self.signed("macos", r"家\旅行.jpg")
        rows, _ = self.load(raw, ".v4.json", PurePosixPath("/sample"))
        self.assertEqual(rows[0][0].parts, ("/", "sample", "图片", r"家\旅行.jpg"))
        with self.assertRaisesRegex(ValueError, "路径规则"):
            self.load(raw, ".v4.json")

    def test_wrong_key_never_enters_legacy_parser(self):
        raw = self.signed()
        self.store.read.return_value = b"x" * 32
        with patch.object(history, "validate_entry", side_effect=AssertionError):
            with self.assertRaises(auth_v4.AuthenticationError):
                self.load(raw, ".v4.json")
        self.store.read.assert_called_once()

    def test_legacy_exact_size_and_count_limits(self):
        for version in (2, 3):
            entries = [[f"{i}.txt", f"文档\\{i}.txt", list(IDENTITY._replace(file_id=i+100))]
                       for i in range(10000)]
            data = dict(version=version, files=entries)
            if version == 3:
                data["checksum"] = history.plan_checksum(BATCH, entries)
            raw = history.plan_bytes(data).ljust(history.MAX_RECORD_BYTES)
            rows, _ = self.load(raw)
            self.assertEqual(len(rows), 10000)
            entries.append(["extra.txt", "文档\\extra.txt", list(IDENTITY)])
            with self.assertRaisesRegex(ValueError, "分批"):
                self.load(history.plan_bytes(data))
        self.store.read.assert_not_called()

    def test_signed_v4_byte_limit_and_rejection_before_key_read(self):
        raw = self.signed().ljust(history.MAX_RECORD_BYTES)
        rows, _ = self.load(raw, ".v4.json")
        self.assertEqual(len(rows), 1)
        self.store.reset_mock()
        with self.assertRaisesRegex(ValueError, "MiB"):
            self.load(raw + b" ", ".v4.json")
        self.store.read.assert_not_called()

    def test_v4_cannot_claim_legacy_version_by_changing_header(self):
        raw = self.signed()
        for version in (b"2", b"3"):
            disguised = raw.replace(b'"version":4', b'"version":' + version)
            for suffix in (".json", ".v4.json"):
                with self.assertRaises(ValueError):
                    self.load(disguised, suffix)
        self.store.read.assert_not_called()

    def test_mixed_history_does_not_skip_newest_or_ambiguous_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / ".filesorter"
            directory.mkdir()
            legacy = directory / (BATCH + ".json")
            legacy.write_bytes(fixture(3))
            self.platform.file_info.side_effect = lambda path: [1, 2, path.stat().st_size, 4]
            for suffix in ("2.v4.json", "2.v4.pending", "2.v4.restoring", "2.v4.unknown",
                           "1.v4.json", "2.json"):
                newer = directory / (BATCH[:-1] + suffix)
                newer.write_bytes(b"{")
                with self.subTest(suffix=suffix), patch.object(
                        integrity, "fingerprint", side_effect=AssertionError):
                    with self.assertRaises(ValueError):
                        recovery.review(self.platform, root, True)
                self.assertEqual(newer.read_bytes(), b"{")
                self.assertEqual(legacy.read_bytes(), fixture(3))
                newer.unlink()
