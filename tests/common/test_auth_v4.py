"""Deterministic v4 authentication fixtures. Never instantiate a native key store."""

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from core import auth_v4 as auth
    from core.history import plan_bytes
    from core.history_v4 import Entry
    from platforms.base import FileIdentity
    from platforms import macos_keys, windows_keys


BATCH = "batch-00000000000000000001"
ROOT = (7, 42)
KEY = bytes(range(32))
PHOTO = Entry(("照片.jpg",), ("图片", "照片 (1).jpg"),
              FileIdentity(7, 51, 3, 2**60 + 1, "a" * 64))
NOTE = Entry(("笔记.txt",), ("文档", "笔记.txt"),
             FileIdentity(7, 52, 5, -10, "b" * 64))


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.store.read.return_value = KEY
        self.context = dict(filename=BATCH + ".v4.pending", platform="windows",
                            root=ROOT, store=self.store)
        self.raw = self.sign()
        self.store.reset_mock()

    def sign(self, **changes):
        args = dict(batch=BATCH, platform="windows", root=ROOT,
                    files=(PHOTO, NOTE), store=self.store)
        return auth.sign_new(**{**args, **changes})

    def verify(self, raw, **changes):
        return auth.verify(raw, **{**self.context, **changes})

    def tearDown(self):
        self.store.for_new_batch.assert_not_called()
        self.store.write.assert_not_called()
        self.store.add.assert_not_called()

    def test_independent_dotnet_vector(self):
        # .NET HMACSHA256 with UTF-8, a zero separator, and key bytes 0..31.
        data = json.loads(self.sign(files=(PHOTO,)))
        self.assertEqual(data["mac"], "e81248340e545101be2f5b0cb9833dbfb528f7523f1065b559da92bbf3a21a30")

    def test_both_platforms_and_recovery_names(self):
        for platform in ("windows", "macos"):
            raw = self.sign(platform=platform)
            for suffix in ("pending", "restoring", "json"):
                result = self.verify(raw, platform=platform, filename=BATCH + ".v4." + suffix)
                self.assertEqual(result.files, (PHOTO, NOTE))
                self.assertIsInstance(result, auth.AuthenticatedPlan)

    def test_wrong_local_key(self):
        self.store.read.return_value = b"x" * 32
        with self.assertRaises(auth.AuthenticationError):
            self.verify(self.raw)

    def test_missing_or_locked_key_is_not_recreated(self):
        for module in (windows_keys, macos_keys):
            for error in (module.KeyMissing, module.KeyStoreError):
                self.store.read.side_effect = error("unavailable")
                with self.assertRaises(error):
                    self.verify(self.raw)
                with self.assertRaises(error):
                    self.sign()

    def test_invalid_key_fails_closed(self):
        for key in (None, "a" * 32, b"", b"a" * 31, b"a" * 33):
            self.store.read.return_value = key
            with self.assertRaises(auth.AuthenticationError):
                self.verify(self.raw)
            with self.assertRaises(auth.AuthenticationError):
                self.sign()

    def test_context_rejection_precedes_key_access(self):
        for changes in (dict(platform="macos"), dict(root=(7, 99)), dict(root=(7.0, 42)),
                        dict(filename=BATCH + ".json"), dict(filename=BATCH + ".v4.failed"),
                        dict(filename="../" + BATCH + ".v4.pending"),
                        dict(filename=BATCH + ".v4.undone")):
            with self.subTest(changes=changes), self.assertRaises(auth.AuthenticationError):
                self.verify(self.raw, **changes)
        self.store.read.assert_not_called()

    def test_batch_platform_and_root_covered_even_if_context_matches(self):
        for field, value, ctx in (
            ("batch", BATCH[:-1] + "2", {"filename": BATCH[:-1] + "2.v4.pending"}),
            ("root", [7, 43], {"root": (7, 43)}),
            ("platform", "macos", {"platform": "macos"}),
        ):
            data = json.loads(self.raw)
            data[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(auth.AuthenticationError, "认证失败"):
                self.verify(plan_bytes(data), **ctx)

    def test_valid_looking_edits_fail_authentication(self):
        for change in ("remove", "reorder", "rename", "digest", "mtime", "mac"):
            data = json.loads(self.raw)
            rows = data["files"]
            if change == "remove":
                rows.pop()
            elif change == "reorder":
                rows.reverse()
            elif change == "rename":
                rows[0][1][1] = "照片 (2).jpg"
            elif change == "digest":
                rows[0][2][4] = "c" * 64
            elif change == "mtime":
                rows[0][2][3] += 1
            else:
                data["mac"] = "0" * 64
            with self.subTest(change=change), self.assertRaisesRegex(auth.AuthenticationError, "认证失败"):
                self.verify(plan_bytes(data))

    def test_invalid_paths_and_versions_never_reach_store(self):
        with patch.object(Path, "open", side_effect=AssertionError), \
                patch.object(Path, "stat", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                self.sign(files=(replace(PHOTO, original=("../a.jpg",)),))
            for version in (2, 3, 5):
                with self.assertRaises(ValueError):
                    self.verify(plan_bytes(dict(json.loads(self.raw), version=version)))
        self.store.read.assert_not_called()

    def test_recheck_raw_bytes_and_state(self):
        preview = self.verify(self.raw)
        self.assertEqual(auth.recheck(self.raw, preview, **self.context), preview)
        for raw in (self.raw + b" ", self.sign(files=(PHOTO,))):
            self.verify(raw)
            with self.assertRaisesRegex(auth.AuthenticationError, "重新预览"):
                auth.recheck(raw, preview, **self.context)
        self.context["filename"] = BATCH + ".v4.restoring"
        with self.assertRaisesRegex(auth.AuthenticationError, "重新预览"):
            auth.recheck(self.raw, preview, **self.context)

    def test_recheck_rereads_key(self):
        preview = self.verify(self.raw)
        self.store.read.return_value = b"z" * 32
        with self.assertRaises(auth.AuthenticationError):
            auth.recheck(self.raw, preview, **self.context)
